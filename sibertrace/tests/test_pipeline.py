import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from sibertrace.config import Settings
from sibertrace.db import make_engine, new_session_factory
from sibertrace.models import (Candidate, Job, SystemSetting, utcnow)
from sibertrace.rekam import enable_append_only
from sibertrace.sources import import_urls
from sibertrace.pipeline import start_pipeline, process_jobs_once, recover_orphans


@pytest.fixture
def env(tmp_path):
    settings = Settings(data_dir=str(tmp_path / "data"))
    settings.retry_backoff_s = 0.0
    engine = make_engine(str(settings.db_path))
    enable_append_only(engine)
    from alembic import command
    from sibertrace.app import _alembic_cfg
    command.upgrade(_alembic_cfg(settings), "head")
    factory = new_session_factory(engine)
    db = factory()
    from sibertrace.seed import seed
    seed(db, settings, run_pipeline=False)
    yield settings, db
    db.close()


def _seed_one(db, settings, url="https://gamblax.co.id"):
    src_url = url
    from sqlalchemy import select
    from sibertrace.models import Source
    src = db.scalar(select(Source).where(Source.slug == "fixture"))
    r = import_urls(db, [src_url], source_id=src.id, simulasi=True)
    return r["hasil"][0]["candidate_id"]


def _process_claim(path):
    from sibertrace.pipeline import _claim_next_job
    engine = make_engine(path)
    try:
        with new_session_factory(engine)() as db:
            job = _claim_next_job(db, f"process-{os.getpid()}", 180)
            return job.id if job else None
    finally:
        engine.dispose()


def test_multiprocess_job_claim_has_single_winner(env):
    import multiprocessing
    settings, db = env
    from sqlalchemy import update
    db.execute(update(Job).values(status="selesai"))
    db.commit()
    cid = _seed_one(db, settings)
    start_pipeline(db, [cid])
    db.execute(update(Job).where(Job.stage != "sisir").values(status="selesai"))
    db.commit()
    with multiprocessing.get_context("spawn").Pool(4) as pool:
        results = pool.map(_process_claim, [str(settings.db_path)] * 8)
    assert sum(result is not None for result in results) == 1


def test_stage_heartbeat_prevents_live_job_recovery(env, monkeypatch):
    import time
    from datetime import timedelta
    from sqlalchemy import select
    from sibertrace import pipeline
    settings, db = env
    settings.job_lease_seconds = 1
    cid = _seed_one(db, settings)
    start_pipeline(db, [cid])
    original = pipeline._STAGE_FUNCS["sisir"]
    heartbeats = Path(settings.data_dir) / "heartbeats"
    extended = []

    def slow_stage(db_session, cand, job, settings, fixtures):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            with new_session_factory(db_session.get_bind())() as other:
                state = other.execute(select(Job.lease_until, Job.status).where(
                    Job.id == job.id)).one()
                if state.status == "berjalan" and state.lease_until > utcnow() + timedelta(
                        seconds=settings.job_lease_seconds / 2):
                    extended.append(state.lease_until)
                    break
                pipeline.recover_orphans(other, heartbeat_dir=heartbeats,
                                         lease_s=settings.job_lease_seconds)
            time.sleep(0.05)
        return original(db_session, cand, job, settings, fixtures)

    monkeypatch.setattr(pipeline, "_STAGE_FUNCS",
                        {**pipeline._STAGE_FUNCS, "sisir": slow_stage})
    process_jobs_once(db, settings, limit=1)
    assert extended
    job = db.query(Job).filter_by(candidate_id=cid, stage="sisir").one()
    assert job.status == "selesai", job.error


def test_recovery_requeues_expired_job_with_stale_heartbeat(env):
    from datetime import timedelta
    settings, db = env
    cid = _seed_one(db, settings)
    start_pipeline(db, [cid])
    job = db.query(Job).filter_by(candidate_id=cid, stage="sisir").one()
    job.status = "berjalan"
    job.lease_owner = "dead"
    job.lease_until = utcnow() - timedelta(seconds=5)
    db.commit()
    heartbeats = Path(settings.data_dir) / "heartbeats"
    heartbeats.mkdir(parents=True, exist_ok=True)
    stale = heartbeats / f"job_{job.id}"
    stale.write_text("stale")
    old = (utcnow() - timedelta(minutes=10)).timestamp()
    os.utime(stale, (old, old))
    assert recover_orphans(db, heartbeat_dir=heartbeats, lease_s=1) == 1
    db.expire_all()
    assert db.get(Job, job.id).status == "antrian"


def test_import_integrity_conflict_preserves_prior_batch_rows(env, monkeypatch):
    from sqlalchemy import event
    from sqlalchemy.exc import IntegrityError
    settings, db = env

    def conflict(session, flush_context, instances):
        if any(isinstance(row, Candidate) and row.host == "conflict-fixture.example"
               for row in session.new):
            raise IntegrityError("fixture unique conflict", {}, Exception("fixture"))

    event.listen(db, "before_flush", conflict)
    try:
        result = import_urls(db, ["https://kept-fixture.example/",
                                  "https://conflict-fixture.example/",
                                  "https://after-fixture.example/"])
    finally:
        event.remove(db, "before_flush", conflict)
    # Inject only the DB conflict, not the import function. This checks rollback
    # isolation, not real simultaneous writers (tested separately).
    created = [row for row in result["hasil"] if row["status"] == "dibuat"]
    assert len(created) == 2
    for row in created:
        candidate = db.get(Candidate, row["candidate_id"])
        assert candidate is not None
        assert candidate.url_asli == row["url"]


@pytest.mark.parametrize("slug", ["ollama", "deepseek"])
def test_simulation_never_constructs_network_ai_provider(env, monkeypatch, slug):
    from sibertrace import ai, pipeline
    from sibertrace.models import AIProvider, AIAnalysis
    settings, db = env
    cid = _seed_one(db, settings)
    cand = db.get(Candidate, cid)
    pipeline._upsert_scan(db, cand, "sisir", {"teks": "fixture", "status": 200})
    row = db.get(SystemSetting, "ai.provider")
    row.value = slug
    provider = db.query(AIProvider).filter_by(slug=slug).one()
    provider.enabled = provider.available = True
    settings.ai_min_deterministic_score = 0
    settings.ai_max_deterministic_score = 100
    calls = []
    def forbidden(*args):
        calls.append(args[0])
        raise AssertionError("network AI constructed in simulation")
    monkeypatch.setattr(ai, "get_provider", forbidden)
    pipeline.run_nalar(db, cand, None, settings, {})
    assert calls == []
    analysis = db.query(AIAnalysis).filter_by(candidate_id=cid).one()
    assert analysis.status == "diabaikan"


def test_recovery_finalizes_cancelled_orphan(env):
    from datetime import timedelta
    settings, db = env
    cid = _seed_one(db, settings)
    start_pipeline(db, [cid])
    job = db.query(Job).filter_by(candidate_id=cid, stage="sisir").one()
    job.status = "berjalan"
    job.cancel_requested = True
    job.lease_owner = "dead-worker"
    job.lease_until = utcnow() - timedelta(seconds=1)
    db.commit()
    assert recover_orphans(db) == 1
    db.refresh(job)
    assert job.status == "dibatalkan"
    assert job.selesai is not None


def test_recovery_finalizes_cancelled_investigation(env):
    from datetime import timedelta
    from sibertrace.models import Investigation
    settings, db = env
    cid = _seed_one(db, settings)
    start_pipeline(db, [cid])
    jobs = db.query(Job).filter_by(candidate_id=cid).all()
    for job in jobs:
        job.status = "selesai"
    jobs[0].status = "berjalan"
    jobs[0].cancel_requested = True
    jobs[0].lease_until = utcnow() - timedelta(seconds=1)
    db.commit()
    recover_orphans(db)
    db.expire_all()
    investigation = db.query(Investigation).filter_by(candidate_id=cid).one()
    assert investigation.status == "dibatalkan"
    assert investigation.finished_at is not None


def test_ai_call_requires_remaining_full_reservation(env, monkeypatch):
    from sibertrace import ai, pipeline
    from sibertrace.models import AIProvider, AIAnalysis
    settings, db = env
    cid = _seed_one(db, settings)
    cand = db.get(Candidate, cid)
    pipeline._upsert_scan(db, cand, "sisir", {"teks": "fixture", "status": 200})
    db.get(SystemSetting, "ai.provider").value = "echo"
    provider = db.query(AIProvider).filter_by(slug="echo").one()
    provider.enabled = provider.available = True
    settings.ai_min_deterministic_score = 0
    settings.ai_max_deterministic_score = 100
    settings.ai_daily_token_budget = 1
    calls = []
    def forbidden(*args):
        calls.append(args[0])
        raise AssertionError("provider called without reservation")
    monkeypatch.setattr(ai, "get_provider", forbidden)
    pipeline.run_nalar(db, cand, None, settings, {})
    assert calls == []
    assert db.query(AIAnalysis).filter_by(candidate_id=cid).one().status == "diabaikan"


def test_pipeline_uses_selected_db_model_without_restart(env, monkeypatch):
    from sibertrace import ai, pipeline
    from sibertrace.models import AIProvider, AIAnalysis
    settings, db = env
    cid = _seed_one(db, settings)
    cand = db.get(Candidate, cid)
    cand.simulasi = False
    pipeline._upsert_scan(db, cand, "sisir", {"teks": "fixture", "status": 200})
    db.get(SystemSetting, "ai.provider").value = "uji-pilih"
    db.add(AIProvider(slug="uji-pilih", nama="Uji Pilih", tipe="api",
                      koneksi="openai", auth_mode="bearer",
                      endpoint="https://gateway.example/v1",
                      api_key_enc="ciphertext", enabled=True, available=True,
                      model="model-cadangan"))
    db.get(SystemSetting, "ai.model").value = "model-dipilih"
    settings.ai_min_deterministic_score = 0
    settings.ai_max_deterministic_score = 100
    captured = {}

    def fake_from_row(row, model_id, runtime_settings):
        captured["slug"] = row.slug
        captured["model"] = model_id
        return SimpleNamespace(
            available=lambda: True,
            classify=lambda *a, **k: ai.AIResult(
                status="sukses", provider=row.slug, model=model_id,
                kategori="netral", keyakinan=0.5, alasan="fixture",
                evidence=[], token_in=1, token_out=1, durasi_ms=1))

    monkeypatch.setattr(pipeline.mode_lock, "effective_mode", lambda *a: "investigasi")
    monkeypatch.setattr(pipeline.mode_lock, "network_allowed", lambda *a: True)
    monkeypatch.setattr(ai, "provider_from_row", fake_from_row)
    pipeline.run_nalar(db, cand, None, settings, {})
    db.commit()
    assert captured == {"slug": "uji-pilih", "model": "model-dipilih"}
    row = db.query(AIAnalysis).filter_by(candidate_id=cid).one()
    assert row.provider == "uji-pilih" and row.model == "model-dipilih"


def test_ai_route_fallback_on_provider_error(env, monkeypatch):
    from sibertrace import ai, ai_providers, pipeline
    from sibertrace.models import AIAnalysis, AIProvider
    settings, db = env
    cid = _seed_one(db, settings)
    cand = db.get(Candidate, cid)
    pipeline._upsert_scan(db, cand, "sisir", {
        "teks": "slot gacor deposit withdraw", "status": 200})
    db.add_all([
        AIProvider(slug="fb-satu", nama="Fallback Satu", tipe="offline",
                   koneksi="offline", enabled=True, available=True),
        AIProvider(slug="fb-dua", nama="Fallback Dua", tipe="offline",
                   koneksi="offline", enabled=True, available=True),
    ])
    db.commit()
    ai_providers.save_route(db, {
        "task": "klasifikasi", "provider_slug": "fb-satu",
        "fallback_provider_slug": "fb-dua"})
    db.get(SystemSetting, "ai.provider").value = "fb-satu"
    db.commit()
    settings.ai_min_deterministic_score = 0
    settings.ai_max_deterministic_score = 100
    calls = []

    def fake_from_row(row, model_id, runtime_settings):
        calls.append(row.slug)

        def classify(*_args, **_kwargs):
            if row.slug == "fb-satu":
                return ai.AIResult(status="error", provider=row.slug,
                                   alasan="provider mati", durasi_ms=1)
            return ai.AIResult(status="sukses", provider=row.slug, model="m",
                               kategori="judol", keyakinan=0.9, alasan="ok",
                               evidence=[], token_in=1, token_out=1, durasi_ms=1)

        return SimpleNamespace(available=lambda: True, classify=classify)

    monkeypatch.setattr(ai, "provider_from_row", fake_from_row)
    pipeline.run_nalar(db, cand, None, settings, {})
    db.commit()
    assert calls == ["fb-satu", "fb-dua"]
    analysis = db.query(AIAnalysis).filter_by(candidate_id=cid).one()
    assert analysis.provider == "fb-dua"
    assert analysis.status == "sukses"


def test_pipeline_provider_budget_menolak_reservasi(env, monkeypatch):
    from sibertrace import ai, pipeline
    from sibertrace.models import AIAnalysis, AIProvider

    settings, db = env
    cid = _seed_one(db, settings)
    cand = db.get(Candidate, cid)
    cand.simulasi = False
    pipeline._upsert_scan(db, cand, "sisir", {"teks": "fixture", "status": 200})
    provider = db.query(AIProvider).filter_by(slug="echo").one()
    provider.enabled = provider.available = True
    provider.budget_daily_tokens = 1
    db.get(SystemSetting, "ai.provider").value = "echo"
    settings.ai_min_deterministic_score = 0
    settings.ai_max_deterministic_score = 100
    settings.ai_daily_token_budget = 1_000_000
    calls = []
    monkeypatch.setattr(ai, "provider_from_row",
                        lambda *args: calls.append(args) or None)
    pipeline.run_nalar(db, cand, None, settings, {})
    analysis = db.query(AIAnalysis).filter_by(candidate_id=cid).one()
    assert calls == []
    assert analysis.status == "diabaikan"
    assert "anggaran harian provider" in analysis.alasan


def test_ai_reservation_does_not_double_charge_reported_usage(env):
    from sibertrace import pipeline
    from sibertrace.models import AIProvider, AIAnalysis
    settings, db = env
    cid = _seed_one(db, settings)
    cand = db.get(Candidate, cid)
    pipeline._upsert_scan(db, cand, "sisir", {"teks": "fixture", "status": 200})
    db.get(SystemSetting, "ai.provider").value = "echo"
    provider = db.query(AIProvider).filter_by(slug="echo").one()
    provider.enabled = provider.available = True
    settings.ai_min_deterministic_score = 0
    settings.ai_max_deterministic_score = 100
    reservation = 2 * settings.ai_max_chars * 4 + 4096 + settings.ai_max_output_tokens
    settings.ai_daily_token_budget = 2 * reservation
    pipeline.run_nalar(db, cand, None, settings, {})
    db.commit()
    pipeline.run_nalar(db, cand, None, settings, {})
    db.commit()
    rows = db.query(AIAnalysis).filter_by(candidate_id=cid).order_by(AIAnalysis.id).all()
    assert [row.status for row in rows] == ["sukses", "sukses"]


def test_pipeline_selesai(env):
    settings, db = env
    cid = _seed_one(db, settings)
    start_pipeline(db, [cid])
    for _ in range(80):
        if process_jobs_once(db, settings, limit=5) == 0:
            break
    from sqlalchemy import select
    from sibertrace.models import Investigation
    inv = db.scalar(select(Investigation).where(Investigation.candidate_id == cid))
    assert inv is not None
    assert inv.status == "selesai"


def test_idempotency_rerun(env):
    settings, db = env
    cid = _seed_one(db, settings)
    start_pipeline(db, [cid])
    for _ in range(80):
        if process_jobs_once(db, settings, limit=5) == 0:
            break
    n_jobs_before = len(db.query(Job).all())
    n_evidence_before = len(db.query(__import__("sibertrace.models", fromlist=["Evidence"]).Evidence).all())
    # rerun yang sama (idempoten): job sudah selesai
    start_pipeline(db, [cid])
    for _ in range(20):
        if process_jobs_once(db, settings, limit=5) == 0:
            break
    assert len(db.query(Job).all()) == n_jobs_before
    assert len(db.query(__import__("sibertrace.models", fromlist=["Evidence"]).Evidence).all()) == n_evidence_before


def test_bukti_hash_valid(env):
    settings, db = env
    cid = _seed_one(db, settings)
    start_pipeline(db, [cid])
    for _ in range(80):
        if process_jobs_once(db, settings, limit=5) == 0:
            break
    from sibertrace.models import Evidence
    evs = db.query(Evidence).filter(Evidence.candidate_id == cid).all()
    assert len(evs) >= 1
    import hashlib
    for e in evs:
        if e.konten_text:
            assert hashlib.sha256(e.konten_text.encode()).hexdigest() == e.hash_sha256


def test_kandidat_sudah_dilaporkan_tidak_diimpor_ulang(env):
    settings, db = env
    from sibertrace.models import Candidate
    cid = _seed_one(db, settings)
    c = db.get(Candidate, cid)
    c.status = "sudah_dilaporkan"
    db.commit()
    start_pipeline(db, [cid])
    assert len(db.query(Job).filter(Job.candidate_id == cid).all()) == 0


def test_recover_orphans(env):
    settings, db = env
    from sibertrace.models import Investigation
    cid = _seed_one(db, settings)
    start_pipeline(db, [cid])
    # paksa satu job yatim
    from sibertrace.models import Job
    job = db.query(Job).filter(Job.candidate_id == cid).first()
    job.status = "berjalan"
    job.cancel_requested = False
    db.commit()
    n = recover_orphans(db)
    assert n >= 1


def test_integritas_teks_lebih_10k_hash_valid(env):
    from sibertrace.pipeline import run_bukti, _upsert_scan
    from sibertrace.models import Evidence
    from sibertrace.integritas import verify_evidence
    settings, db = env
    cid = _seed_one(db, settings)
    cand = db.get(Candidate, cid)
    _upsert_scan(db, cand, "sisir", {"teks": "x" * 12000, "judul": "Panjang"})
    run_bukti(db, cand, None, settings, {})
    db.commit()
    evidence = db.query(Evidence).filter_by(candidate_id=cid, jenis="teks").one()
    assert len(evidence.konten_text) == 10000
    assert verify_evidence(db, evidence, data_dir=settings.data_dir)["status"] == "valid"


def test_integritas_data_dir_relatif(env, tmp_path, monkeypatch):
    from sibertrace.pipeline import run_bukti
    from sibertrace.models import Evidence
    from sibertrace.integritas import verify_evidence
    settings, db = env
    cid = _seed_one(db, settings)
    cand = db.get(Candidate, cid)
    monkeypatch.chdir(tmp_path)
    settings.data_dir = "relative-data"
    run_bukti(db, cand, None, settings, {cand.url_normatif: {"html": "<p>fixture</p>"}})
    db.commit()
    evidence = db.query(Evidence).filter_by(candidate_id=cid, jenis="snapshot_html").one()
    assert verify_evidence(db, evidence, data_dir=settings.data_dir)["status"] == "valid"


def test_import_batch_same_dedupe_key_consistent(env):
    settings, db = env
    result = import_urls(db, ["https://batch-fixture.example/path?a=1",
                              "https://batch-fixture.example/path?a=2"])
    assert result["ringkasan"]["dibuat"] == 1
    assert result["ringkasan"]["duplikat"] == 1
    first, second = result["hasil"]
    assert first["candidate_id"] == second["candidate_id"]
    assert db.get(Candidate, first["candidate_id"]) is not None


@pytest.mark.parametrize("stage_fails", [False, True])
def test_cancel_during_stage_marks_dibatalkan(env, monkeypatch, stage_fails):
    from sqlalchemy.orm import Session
    from sibertrace import pipeline
    settings, db = env
    cid = _seed_one(db, settings)
    start_pipeline(db, [cid])

    original_claim = pipeline._claim_next_job

    def claim(*args):
        job = original_claim(*args)
        with Session(db.bind) as other:
            pipeline.cancel_pipeline(other, cid)
        return job

    def stage(session, cand, job, settings, fixtures):
        if stage_fails:
            raise RuntimeError("fixture failure after cancel")

    monkeypatch.setitem(pipeline._STAGE_FUNCS, "sisir", stage)
    monkeypatch.setattr(pipeline, "_claim_next_job", claim)
    pipeline._process_one(db, settings, {}, "worker-a")
    db.expire_all()
    job = db.query(Job).filter_by(candidate_id=cid, stage="sisir").one()
    assert job.status == "dibatalkan"
    assert job.lease_owner is None
    assert job.next_retry_at is None


@pytest.mark.parametrize("stage_fails", [False, True])
@pytest.mark.parametrize("new_status", ["selesai", "berjalan"])
def test_stale_worker_cannot_overwrite_new_owner(env, monkeypatch, stage_fails, new_status):
    from datetime import timedelta
    from sqlalchemy import update
    from sqlalchemy.orm import Session
    from sibertrace import pipeline
    settings, db = env
    cid = _seed_one(db, settings)
    start_pipeline(db, [cid])

    original_claim = pipeline._claim_next_job

    def claim(*args):
        job = original_claim(*args)
        with Session(db.bind) as other:
            other.execute(update(Job).where(Job.id == job.id).values(
                status=new_status,
                lease_owner="worker-b" if new_status == "berjalan" else None,
                lease_until=utcnow() + timedelta(seconds=300) if new_status == "berjalan" else None,
                error="new-worker-result", attempts=2))
            other.commit()
        return job

    def stage(session, cand, job, settings, fixtures):
        # Old worker must not commit stage data after ownership was lost.
        cand.catatan = "stale-stage-write"
        if stage_fails:
            raise RuntimeError("old worker failure")

    monkeypatch.setitem(pipeline._STAGE_FUNCS, "sisir", stage)
    monkeypatch.setattr(pipeline, "_claim_next_job", claim)
    pipeline._process_one(db, settings, {}, "worker-a")
    db.expire_all()
    job = db.query(Job).filter_by(candidate_id=cid, stage="sisir").one()
    assert job.status == new_status
    assert job.lease_owner == ("worker-b" if new_status == "berjalan" else None)
    assert job.error == "new-worker-result"
    assert job.attempts == 2
    assert db.get(Candidate, cid).catatan != "stale-stage-write"
