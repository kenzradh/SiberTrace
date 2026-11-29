"""Independent regression tests for RV-007 baseline; offline fixtures only."""
from __future__ import annotations

import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from sibertrace import lacak, mata, operasi, pantau, pipeline
from sibertrace.app import create_app
from sibertrace.config import Settings
from sibertrace.models import (Candidate, Evidence, OperationEvent, OperationRun,
                               TilikOfficialCheck, utcnow)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "worker_loop", lambda app: None)
    settings = Settings(_env_file=None, data_dir=str(tmp_path / "data"),
                        profile="simulasi", rate_limit_per_min=100_000)
    app = create_app(settings, run_seed=False)
    with TestClient(app):
        yield settings, app, None
    app.state.session_factory.kw["bind"].dispose()


def test_st009_rejection_and_duplicate_are_not_blocking_evidence(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        cand = Candidate(url_asli="https://st009-fixture.example/",
                         url_normatif="https://st009-fixture.example/",
                         host="st009-fixture.example", path="/",
                         dedupe_key="st009:synthetic-fixture", simulasi=True)
        db.add(cand)
        db.flush()
        for status in ("ditolak", "duplikat"):
            check = TilikOfficialCheck(
                candidate_id=cand.id, url=cand.url_asli,
                status_verifikasi_resmi=status,
                status_duplikasi_global="tidak_duplikat",
                sumber="panitia-fixture", external_ref=f"st009-{status}",
                diperiksa_at=utcnow())
            db.add(check)
            db.flush()
            assert cand.id not in lacak.blocked_ids(db)
            assert pantau.official_block_status(db, cand.id) == "belum_diketahui"
            db.delete(check)
            db.flush()

            check = TilikOfficialCheck(
                candidate_id=cand.id, url=cand.url_asli,
                status_verifikasi_resmi="belum_diketahui",
                status_duplikasi_global="duplikat",
                sumber="panitia-fixture", external_ref=f"st009-dup-{status}",
                diperiksa_at=utcnow())
            db.add(check)
            db.flush()
            assert cand.id not in lacak.blocked_ids(db)
            assert pantau.official_block_status(db, cand.id) == "belum_diketahui"
            db.delete(check)
            db.flush()

        unknown = TilikOfficialCheck(
            candidate_id=cand.id, url=cand.url_asli,
            status_verifikasi_resmi="belum_diketahui",
            status_duplikasi_global="tidak_duplikat",
            sumber="panitia-fixture", external_ref="st009-unknown",
            diperiksa_at=utcnow())
        db.add(unknown)
        db.flush()
        assert cand.id not in lacak.blocked_ids(db)
        assert pantau.official_block_status(db, cand.id) == "belum_diketahui"


def test_st010_mata_stored_payload_hash_matches_complete_content(env):
    settings, app, _ = env
    html = "<html><head><title>Fixture</title></head><body>" + "".join(
        f'<img src="/{("p" * 295)}-{i:03}.png" alt="{("x" * 200)}-{i:03}">' for i in range(40)
    ) + "</body></html>"
    with app.state.session_factory() as db:
        cand = Candidate(url_asli="https://mata-fixture.example/",
                         url_normatif="https://mata-fixture.example/",
                         host="mata-fixture.example", path="/",
                         dedupe_key="st010:fixture", simulasi=True)
        db.add(cand)
        db.flush()
        db.add(Evidence(candidate_id=cand.id, jenis="snapshot_html",
                        konten_text=html,
                        hash_sha256=hashlib.sha256(html.encode()).hexdigest(),
                        sumber=cand.url_normatif, metode="fixture"))
        db.commit()

        result = mata.analyze_candidate(db, cand, store=True)
        db.flush()
        evidence = db.scalar(select(Evidence).where(
            Evidence.candidate_id == cand.id, Evidence.jenis == "mata"))
        assert evidence is not None
        assert len(evidence.konten_text) > 12000
        assert hashlib.sha256(evidence.konten_text.encode()).hexdigest() == evidence.hash_sha256
        json.loads(evidence.konten_text)
        from sibertrace.integritas import verify_evidence
        integrity = verify_evidence(db, evidence, data_dir=settings.data_dir)
        assert integrity["status"] == "valid"
        assert result["status"] == "selesai"


def test_st011_failed_rintis_result_does_not_mark_stage_success(env, monkeypatch):
    settings, app, _ = env
    with app.state.session_factory() as db:
        op = operasi.create(db, {
            "nama": "ST-011 failure fixture",
            "config": {"mesin": {"rintis": True, "impor": False,
                                  "pipeline": True, "mata": False,
                                  "lacak": False, "pantau": False},
                       "rintis_adapter": "fixture_domain"},
            "limits": {"max_rintis_per_siklus": 2},
        }, settings)
        monkeypatch.setattr(operasi.rintis, "start_run", lambda *args, **kwargs: {
            "run_id": 77, "status": "gagal", "cursor": 1,
            "error": "fixture failure", "diterima": 0})
        monkeypatch.setattr(operasi, "start_pipeline", lambda *args, **kwargs: None)
        monkeypatch.setattr(operasi, "process_jobs_once", lambda *args, **kwargs: 0)

        with pytest.raises(operasi.OperationError, match="Rintis gagal"):
            operasi.run_cycle(db, settings, op.id)
        result = {"operation": operasi.detail(db, op.id)}
        rintis_events = db.scalars(select(OperationEvent).where(
            OperationEvent.operation_id == op.id,
            OperationEvent.stage == "rintis").order_by(OperationEvent.id)).all()
        assert [event.status for event in rintis_events] == ["berjalan", "gagal"]
        assert result["operation"]["checkpoint"].get("rintis_terakhir", 0) == 0
        assert result["operation"]["status"] == "gagal"
        assert result["operation"]["stats"]["rintis_diterima"] == 0
        assert db.scalar(select(OperationEvent.id).where(
            OperationEvent.operation_id == op.id,
            OperationEvent.stage == "saring_sisir_nalar_jejak_bukti")) is None


def test_st011_paused_rintis_result_does_not_mark_stage_success(env, monkeypatch):
    settings, app, _ = env
    with app.state.session_factory() as db:
        op = operasi.create(db, {
            "nama": "ST-011 paused fixture",
            "config": {"mesin": {"rintis": True, "impor": False,
                                  "pipeline": False, "mata": False,
                                  "lacak": False, "pantau": False},
                       "rintis_adapter": "fixture_domain"},
            "limits": {"max_rintis_per_siklus": 2},
        }, settings)

        def paused(*args, **kwargs):
            row = db.get(OperationRun, op.id)
            row.status = "dijeda"
            db.commit()
            return {"run_id": 78, "status": "dijeda", "cursor": 1,
                    "diterima": 0}

        monkeypatch.setattr(operasi.rintis, "start_run", paused)
        result = operasi.run_cycle(db, settings, op.id)
        events = db.scalars(select(OperationEvent).where(
            OperationEvent.operation_id == op.id,
            OperationEvent.stage == "rintis").order_by(OperationEvent.id)).all()
        assert [event.status for event in events] == ["berjalan", "dijeda"]
        assert result["operation"]["status"] == "dijeda"
        assert result["operation"]["checkpoint"]["rintis_terakhir"] == 1
        assert db.scalar(select(OperationEvent.id).where(
            OperationEvent.operation_id == op.id,
            OperationEvent.stage == "saring_sisir_nalar_jejak_bukti")) is None
