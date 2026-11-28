import os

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


def test_stage_result_rejected_after_lease_expiry(env, monkeypatch):
    from datetime import timedelta
    from sibertrace import pipeline
    settings, db = env
    cid = _seed_one(db, settings)
    start_pipeline(db, [cid])
    now = utcnow()
    monkeypatch.setattr(pipeline, "utcnow", lambda: now)

    def stage(session, cand, job, settings, fixtures):
        cand.catatan = "expired-stage-write"
        monkeypatch.setattr(pipeline, "utcnow", lambda: now + timedelta(
            seconds=settings.job_lease_seconds + 1))

    monkeypatch.setitem(pipeline._STAGE_FUNCS, "sisir", stage)
    pipeline._process_one(db, settings, {}, "worker-a")
    db.expire_all()
    job = db.query(Job).filter_by(candidate_id=cid, stage="sisir").one()
    assert job.status == "berjalan"
    assert db.get(Candidate, cid).catatan != "expired-stage-write"
    assert pipeline.recover_orphans(db) == 1
    db.refresh(job)
    assert job.status == "antrian"
