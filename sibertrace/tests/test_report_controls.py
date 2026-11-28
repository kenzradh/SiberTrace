import hashlib
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from sibertrace.api import router
from sibertrace.db import Base, make_engine, new_session_factory
from sibertrace.models import (Candidate, Evidence, EvidenceCheck, Investigation,
                              Report, ReportItem, Review, Session, User, utcnow)


@pytest.fixture
def reports(tmp_path):
    engine = make_engine(str(tmp_path / "reports.db"))
    Base.metadata.create_all(engine)
    factory = new_session_factory(engine)
    app = FastAPI()
    app.state.session_factory = factory
    app.state.settings = SimpleNamespace(profile="simulasi", data_dir=str(tmp_path))
    app.include_router(router)
    with factory() as db:
        user = User("operator", "test-password", "operator")
        db.add(user)
        db.flush()
        uid = user.id
        db.add(Session(id="test-token", user_id=uid,
                       expires_at=utcnow() + timedelta(hours=1)))
        report = Report(judul="Manual report", dibuat_oleh=uid,
                        claimed_by=uid, claimed_until=utcnow() + timedelta(minutes=5))
        db.add(report)
        db.flush()
        rid = report.id
        for index in range(2):
            url = f"https://fixture.example/{index}"
            cand = Candidate(url_asli=url, url_normatif=url, host="fixture.example",
                             dedupe_key=url, status="disetujui_dilaporkan")
            db.add(cand)
            db.flush()
            db.add(Investigation(candidate_id=cand.id, pipeline_version=1))
            db.add(Evidence(candidate_id=cand.id, jenis="teks", konten_text="original",
                            hash_sha256=hashlib.sha256(b"original").hexdigest(),
                            sumber=url, lengkap=True, pipeline_version=1))
            db.add(ReportItem(report_id=rid, candidate_id=cand.id, url=url,
                              urutan=index + 1))
        db.commit()
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as client:
        yield client, factory, app.state.settings, rid, uid
    engine.dispose()


def operate(reports, operation, **payload):
    client, _, _, rid, _ = reports
    if operation == "export":
        return client.get(f"/api/lapor/reports/{rid}/export?format=json")
    return client.post(f"/api/lapor/reports/{rid}/status",
                       json={"status": "dikirim_manual", **payload})


def test_send_fences_claim_changed_after_validation(reports, monkeypatch):
    from sqlalchemy import update
    from sibertrace import api
    validate = api._validate_report

    def moved_claim(db, report, request, user, **kwargs):
        validate(db, report, request, user, **kwargs)
        db.execute(update(Report).where(Report.id == report.id).values(
            claimed_until=utcnow() - timedelta(seconds=1)
        ).execution_options(synchronize_session=False))

    monkeypatch.setattr(api, "_validate_report", moved_claim)
    assert operate(reports, "send").status_code == 409
    _, factory, _, rid, _ = reports
    with factory() as db:
        report = db.get(Report, rid)
        assert report.status == "draft"
        assert report.dikirim_at is None
        assert all(db.get(Candidate, item.candidate_id).status == "disetujui_dilaporkan"
                   for item in report.items)


@pytest.mark.parametrize("status", ["draft", "siap_kirim"])
def test_sent_report_cannot_downgrade(reports, status):
    assert operate(reports, "send").status_code == 200
    assert operate(reports, "send", status=status).status_code == 409
    assert operate(reports, "export").status_code == 200


@pytest.mark.parametrize("claim", ["absent", "expired", "no_expiry", "other"])
def test_send_requires_own_live_claim(reports, claim):
    _, factory, _, rid, uid = reports
    with factory() as db:
        report = db.get(Report, rid)
        if claim == "absent":
            report.claimed_by = None
        elif claim == "expired":
            report.claimed_until = utcnow() - timedelta(seconds=1)
        elif claim == "no_expiry":
            report.claimed_until = None
        else:
            other = User("other", "test-password", "operator")
            db.add(other)
            db.flush()
            report.claimed_by = other.id
        db.commit()
    assert operate(reports, "send").status_code == 409
    with factory() as db:
        assert db.get(Report, rid).status == "draft"


@pytest.mark.parametrize("operation", ["export", "send"])
@pytest.mark.parametrize("status", ["ditolak", "menunggu_validasi_manusia", "kandidat_baru"])
def test_report_rejects_unapproved_candidates(reports, operation, status):
    _, factory, _, rid, _ = reports
    with factory() as db:
        cand = db.get(Candidate, db.get(Report, rid).items[-1].candidate_id)
        cand.status = status
        db.commit()
    assert operate(reports, operation).status_code == 409


@pytest.mark.parametrize("operation", ["export", "send"])
def test_report_rejects_missing_candidate(reports, operation):
    _, factory, _, rid, _ = reports
    # Simulate legacy/damaged DB; normal FK enforcement prevents this state.
    with engine_connection_without_fk(factory) as conn:
        conn.exec_driver_sql("UPDATE report_items SET candidate_id = 999999 WHERE urutan = 2")
        conn.commit()
    assert operate(reports, operation).status_code == 409


def engine_connection_without_fk(factory):
    conn = factory.kw["bind"].connect()
    conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
    conn.commit()
    return conn


@pytest.mark.parametrize("operation", ["export", "send"])
def test_invalid_evidence_revokes_approval_without_partial_send(reports, operation):
    _, factory, _, rid, _ = reports
    with factory() as db:
        evidence = db.scalars(select(Evidence).order_by(Evidence.id)).all()
        for ev in evidence:
            ev.konten_text = "tampered"
        db.commit()
    assert operate(reports, operation).status_code == 409
    with factory() as db:
        report = db.get(Report, rid)
        assert report.status == "draft"
        assert report.dikirim_at is None
        assert all(item.dikirim_manual_at is None for item in report.items)
        assert all(c.status == "menunggu_validasi_manusia"
                   for c in db.scalars(select(Candidate)))
        assert len(db.scalars(select(Review)).all()) == 2
        assert db.scalars(select(EvidenceCheck)).all()
        assert all(ev.hash_sha256 == hashlib.sha256(b"original").hexdigest()
                   for ev in db.scalars(select(Evidence)))


@pytest.mark.parametrize("operation", ["export", "send"])
def test_simulation_cannot_leave_simulation_profile(reports, operation):
    reports[2].profile = "kompetisi"
    assert operate(reports, operation).status_code == 409


@pytest.mark.parametrize("status", ["draft", "siap_kirim", "dikirim_manual"])
def test_closed_report_cannot_reopen(reports, status):
    client, factory, _, rid, _ = reports
    assert client.post(f"/api/lapor/reports/{rid}/status",
                       json={"status": "tutup"}).status_code == 200
    assert operate(reports, "send", status=status).status_code == 409
    with factory() as db:
        report = db.get(Report, rid)
        assert report.status == "tutup"
        assert all(not item.active_claim for item in report.items)


def test_valid_send_persists_timestamp_and_all_candidates(reports):
    assert operate(reports, "send").status_code == 200
    with reports[1]() as db:
        report = db.get(Report, reports[3])
        assert report.dikirim_at is not None
        assert all(item.dikirim_manual_at is not None for item in report.items)
        assert all(c.status == "sudah_dilaporkan" for c in db.scalars(select(Candidate)))
    response = operate(reports, "export")
    assert response.status_code == 200
    assert len(response.json()["items"]) == 2


def test_export_completed_report_allows_reported_candidates(reports):
    with reports[1]() as db:
        db.get(Report, reports[3]).status = "tutup"
        for cand in db.scalars(select(Candidate)):
            cand.status = "sudah_dilaporkan"
        db.commit()
    assert operate(reports, "export").status_code == 200


def test_sent_report_list_exposes_persisted_timestamp(reports):
    assert operate(reports, "send").status_code == 200
    response = reports[0].get("/api/lapor/reports")
    assert response.status_code == 200
    assert response.json()["items"][0]["dikirim_at"] is not None
