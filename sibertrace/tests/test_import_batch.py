from datetime import timedelta

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError

from alembic import command

from sibertrace.app import _alembic_cfg
from sibertrace.config import Settings
from sibertrace.db import make_engine, new_session_factory
from sibertrace.models import (AuditLog, Candidate, Domain, Source, TilikObservation,
                               TilikRecord, User, utcnow)
from sibertrace.sources import import_urls


def _db(tmp_path):
    settings = Settings(_env_file=None, data_dir=str(tmp_path), profile="simulasi")
    engine = make_engine(str(settings.db_path))
    command.upgrade(_alembic_cfg(settings), "head")
    return engine, new_session_factory(engine)


def test_batch_preserves_output_provenance_and_rollback(tmp_path):
    engine, factory = _db(tmp_path)
    statements = []

    @event.listens_for(engine, "before_cursor_execute")
    def count(conn, cursor, statement, params, context, many):
        statements.append(statement)

    with factory() as db:
        src = Source(slug="test", nama="Test", enabled=True, kuota_harian=32,
                     tanggal_reset=utcnow() + timedelta(days=1))
        user = User("analyst", "test-secret")
        db.add_all([src, user])
        db.commit()
        urls = [f"https://batch.example/item{i}" for i in range(32)]
        statements.clear()
        result = import_urls(db, urls + [urls[0] + "?x=1", "invalid", "https://other.example/"],
                             source_id=src.id, user_id=user.id, ip="127.0.0.1", commit=False)
        statement_count = len(statements)
        assert result["ringkasan"] == dict(dibuat=32, duplikat=1, invalid=1, kuota_tercapai=1)
        assert result["hasil"][32]["candidate_id"] == result["hasil"][0]["candidate_id"]
        assert src.used_today == 32
        assert db.scalar(select(func.count(TilikRecord.id))) == 32
        assert db.scalar(select(func.count(TilikObservation.id)).where(
            TilikObservation.user_id == user.id, TilikObservation.sumber == "jelajah")) == 32
        assert db.scalar(select(func.count(AuditLog.id)).where(
            AuditLog.user_id == user.id, AuditLog.ip == "127.0.0.1")) == 32
        db.rollback()
        for model in (Candidate, Domain, TilikRecord, TilikObservation, AuditLog):
            assert db.scalar(select(func.count()).select_from(model)) == 0, model.__name__
        assert src.used_today == 0
        assert statement_count < 160
        assert sum("SAVEPOINT" in statement.upper() for statement in statements) <= 2


def test_bulk_integrity_failure_retries_without_losing_existing_and_new_candidates(tmp_path):
    engine, factory = _db(tmp_path)
    with factory() as db:
        fired = False

        def fail_candidate_flush(session, flush_context, instances):
            nonlocal fired
            if not fired and any(isinstance(row, Candidate) and row.host == "fail.example"
                                 for row in session.new):
                fired = True
                raise IntegrityError("injected flush failure", {}, RuntimeError())

        event.listen(db, "before_flush", fail_candidate_flush)
        try:
            result = import_urls(db, ["https://first.example/", "https://fail.example/",
                                      "https://last.example/"], commit=False)
        finally:
            event.remove(db, "before_flush", fail_candidate_flush)
        assert fired
        assert result["ringkasan"] == dict(dibuat=3, duplikat=0, invalid=0, kuota_tercapai=0)
        for row in result["hasil"]:
            candidate = db.get(Candidate, row["candidate_id"])
            assert candidate is not None
            assert candidate.url_asli == row["url"]
        assert db.scalar(select(func.count(TilikRecord.id))) == 3
        assert db.scalar(select(func.count(AuditLog.id))) == 3


def test_failure_in_later_chunk_leaves_no_partial_rows(tmp_path):
    engine, factory = _db(tmp_path)
    with factory() as db:
        def fail_last_chunk(session, flush_context, instances):
            if any(isinstance(row, Candidate) and row.host == "last.example"
                   for row in session.new):
                raise RuntimeError("injected non-integrity failure")

        event.listen(db, "before_flush", fail_last_chunk)
        try:
            with pytest.raises(RuntimeError):
                import_urls(db, [f"https://ok-{i}.example/" for i in range(500)]
                            + ["https://last.example/"], commit=False)
        finally:
            event.remove(db, "before_flush", fail_last_chunk)
        db.rollback()
        assert db.scalar(select(func.count(Candidate.id))) == 0
        assert db.scalar(select(func.count(Domain.id))) == 0
        assert db.scalar(select(func.count(TilikRecord.id))) == 0
        assert db.scalar(select(func.count(AuditLog.id))) == 0


def test_pending_session_changes_survive_import_rollback(tmp_path):
    engine, factory = _db(tmp_path)
    with factory() as db:
        source = Source(slug="pending", nama="Pending", enabled=False)
        db.add(source)
        import_urls(db, ["https://candidate.example/"], commit=False)
        db.rollback()
        assert db.scalar(select(func.count(Source.id)).where(Source.slug == "pending")) == 0
        assert db.scalar(select(func.count(Candidate.id))) == 0
