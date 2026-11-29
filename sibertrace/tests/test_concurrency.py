"""Real concurrency: multiprocess import/review, threaded report races."""
import hashlib
import multiprocessing
import threading
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from sibertrace.db import Base, begin_immediate, make_engine, new_session_factory
from sibertrace.models import (Candidate, Domain, Evidence, Investigation,
                               Report, ReportItem, Review, Session, TilikRecord,
                               User, utcnow)
from sibertrace.sidik import transition
from sibertrace.sources import import_urls


def _import_worker(db_path, urls, barrier, queue):
    engine = make_engine(db_path)
    try:
        with new_session_factory(engine)() as db:
            barrier.wait(timeout=30)
            try:
                begin_immediate(db)
                result = import_urls(db, urls, simulasi=True)
                queue.put(("ok", result["ringkasan"],
                           [row["status"] for row in result["hasil"]]))
            except Exception as exc:  # noqa: BLE001
                queue.put(("error", f"{type(exc).__name__}: {exc}"))
    finally:
        engine.dispose()


def _review_worker(db_path, barrier, queue):
    engine = make_engine(db_path)
    try:
        with new_session_factory(engine)() as db:
            barrier.wait(timeout=30)
            try:
                begin_immediate(db)
                cand = db.get(Candidate, 1)
                ok, error = transition(db, cand, "sedang_dianalisis", user_id=1)
                if ok:
                    db.commit()
                queue.put(("ok", ok, error))
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                queue.put(("error", f"{type(exc).__name__}: {exc}"))
    finally:
        engine.dispose()


def _run_workers(target, args_list):
    ctx = multiprocessing.get_context("spawn")
    queue = ctx.Queue()
    barrier = ctx.Barrier(len(args_list))
    procs = [ctx.Process(target=target, args=(*args, barrier, queue))
             for args in args_list]
    for proc in procs:
        proc.start()
    results = [queue.get(timeout=60) for _ in procs]
    for proc in procs:
        proc.join(timeout=30)
        assert proc.exitcode == 0
    return results


@pytest.fixture
def plain_db(tmp_path):
    engine = make_engine(str(tmp_path / "concurrent.db"))
    Base.metadata.create_all(engine)
    factory = new_session_factory(engine)
    with factory() as db:
        db.add_all([User("first", "test-only", "reviewer"),
                    User("second", "test-only", "reviewer")])
        db.flush()
        db.add(Candidate(id=1, url_asli="https://example.test/",
                         url_normatif="https://example.test/", host="example.test",
                         dedupe_key="example.test/", status="menunggu_pemeriksaan",
                         claimed_by=1,
                         claimed_until=utcnow() + timedelta(minutes=5)))
        db.commit()
    yield str(tmp_path / "concurrent.db"), factory
    engine.dispose()


def test_multiprocess_import_creates_exactly_one_candidate(plain_db):
    db_path, factory = plain_db
    urls = ["https://race.example/a"] * 5
    results = _run_workers(_import_worker,
                           [(db_path, urls)] * 4)
    assert all(row[0] == "ok" for row in results), results
    statuses = [status for row in results for status in row[2]]
    assert statuses.count("dibuat") == 1, results
    assert statuses.count("duplikat") == len(statuses) - 1, results
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Candidate).where(
            Candidate.host == "race.example")) == 1
        assert db.scalar(select(func.count()).select_from(Domain).where(
            Domain.host == "race.example")) == 1
        race_id = db.scalar(select(Candidate.id).where(
            Candidate.host == "race.example"))
        assert db.scalar(select(func.count()).select_from(TilikRecord).where(
            TilikRecord.candidate_id == race_id)) == 1


def test_multiprocess_review_has_single_winner(plain_db):
    db_path, factory = plain_db
    results = _run_workers(_review_worker, [(db_path,)] * 2)
    assert all(row[0] == "ok" for row in results), results
    winners = [row for row in results if row[1]]
    assert len(winners) == 1, results
    losers = [row for row in results if not row[1]]
    assert all(row[2] for row in losers)
    with factory() as db:
        assert db.get(Candidate, 1).status == "sedang_dianalisis"
        assert db.scalar(select(func.count()).select_from(Review)) == 1


def _report_app(tmp_path):
    engine = make_engine(str(tmp_path / "reports.db"))
    Base.metadata.create_all(engine)
    factory = new_session_factory(engine)
    app = FastAPI()
    app.state.session_factory = factory
    app.state.settings = SimpleNamespace(profile="simulasi", data_dir=str(tmp_path))
    from sibertrace.api import router
    app.include_router(router)
    with factory() as db:
        user = User("operator", "test-password", "operator")
        db.add(user)
        db.flush()
        uid = user.id
        db.add(Session(id="test-token", user_id=uid,
                       expires_at=utcnow() + timedelta(hours=1)))
        report = Report(judul="Race report", dibuat_oleh=uid,
                        claimed_by=uid,
                        claimed_until=utcnow() + timedelta(minutes=5))
        db.add(report)
        db.flush()
        rid = report.id
        for index in range(2):
            url = f"https://fixture.example/{index}"
            cand = Candidate(url_asli=url, url_normatif=url,
                             host="fixture.example", dedupe_key=url,
                             status="disetujui_dilaporkan")
            db.add(cand)
            db.flush()
            db.add(Investigation(candidate_id=cand.id, pipeline_version=1))
            db.add(Evidence(candidate_id=cand.id, jenis="teks",
                            konten_text="original",
                            hash_sha256=hashlib.sha256(b"original").hexdigest(),
                            sumber=url, lengkap=True, pipeline_version=1))
            db.add(ReportItem(report_id=rid, candidate_id=cand.id, url=url,
                              urutan=index + 1))
        db.commit()
    return app, factory, rid


def _post_status(app, rid, status):
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as client:
        return client.post(f"/api/lapor/reports/{rid}/status",
                           json={"status": status})


def test_concurrent_sends_have_single_winner(tmp_path):
    app, factory, rid = _report_app(tmp_path)
    statuses = []
    gate = threading.Barrier(2)

    def send():
        gate.wait(timeout=30)
        statuses.append(_post_status(app, rid, "dikirim_manual").status_code)

    threads = [threading.Thread(target=send) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert sorted(statuses) == [200, 409], statuses
    with factory() as db:
        report = db.get(Report, rid)
        assert report.status == "dikirim_manual"
        assert report.dikirim_at is not None
        assert all(item.active_claim for item in report.items)
        assert all(item.dikirim_manual_at is not None for item in report.items)
        assert all(c.status == "sudah_dilaporkan"
                   for c in db.scalars(select(Candidate)))


def test_concurrent_send_and_close_converge_to_closed(tmp_path):
    app, factory, rid = _report_app(tmp_path)
    results = {}

    def post(key, status):
        gate.wait(timeout=30)
        results[key] = _post_status(app, rid, status).status_code

    gate = threading.Barrier(2)
    threads = [threading.Thread(target=post, args=("send", "dikirim_manual")),
               threading.Thread(target=post, args=("close", "tutup"))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert results["close"] == 200, results
    assert results["send"] in (200, 409), results
    with factory() as db:
        report = db.get(Report, rid)
        assert report.status == "tutup"
        assert report.claimed_by is None
        assert all(not item.active_claim for item in report.items)
        candidates = db.scalars(select(Candidate)).all()
        if results["send"] == 200:
            assert report.dikirim_at is not None
            assert all(item.dikirim_manual_at is not None
                       for item in report.items)
            assert all(c.status == "sudah_dilaporkan" for c in candidates)
        else:
            assert report.dikirim_at is None
            assert all(item.dikirim_manual_at is None
                       for item in report.items)
            assert all(c.status == "disetujui_dilaporkan" for c in candidates)

