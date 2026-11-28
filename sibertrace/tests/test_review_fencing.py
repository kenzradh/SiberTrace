"""Review writes must be fenced against persisted status and live ownership."""
from datetime import timedelta
import json

import pytest
from sqlalchemy import select, update

from sibertrace.db import Base, make_engine, new_session_factory
from sibertrace.models import AuditLog, Candidate, Review, User, utcnow
from sibertrace.sidik import transition


@pytest.fixture
def review_db(tmp_path):
    engine = make_engine(str(tmp_path / "review.db"))
    Base.metadata.create_all(engine)
    factory = new_session_factory(engine)
    with factory() as db:
        db.add_all([User("first", "test-only", "reviewer"),
                    User("second", "test-only", "reviewer")])
        db.flush()
        db.add(Candidate(id=1, url_asli="https://example.test/",
                         url_normatif="https://example.test/", host="example.test",
                         dedupe_key="example.test/", status="menunggu_pemeriksaan",
                         claimed_by=1, claimed_until=utcnow() + timedelta(minutes=5)))
        db.commit()
    yield factory
    engine.dispose()


@pytest.mark.parametrize("change", [
    {"claimed_by": 2},
    {"status": "ditolak"},
    {"claimed_by": None, "claimed_until": None},
    {"claimed_until": utcnow() - timedelta(minutes=1)},
])
@pytest.mark.parametrize("dirty", [False, True])
def test_stale_reviewer_cannot_write_after_claim_or_status_changes(review_db, change, dirty):
    with review_db() as stale, review_db() as other:
        cand = stale.get(Candidate, 1)
        stale.commit()  # Retain ORM snapshot, release SQLite read transaction.
        other.execute(update(Candidate).where(Candidate.id == 1).values(**change))
        other.commit()
        if dirty:
            # A pending stale edit must not flush before the conditional write.
            cand.claimed_until += timedelta(minutes=1)
            cand.catatan = "stale edit"
        ok, error = transition(stale, cand, "sedang_dianalisis", user_id=1)
        assert not ok
        assert error
        assert not any(isinstance(obj, (Review, AuditLog)) for obj in stale.new)
        # A caller may still commit unrelated work after a rejected transition.
        stale.commit()
        other.expire_all()
        saved = other.get(Candidate, 1)
        assert saved.status == change.get("status", "menunggu_pemeriksaan")
        assert saved.claimed_by == change.get("claimed_by", 1)
        assert saved.catatan == ""
        if "claimed_until" in change:
            assert saved.claimed_until == change["claimed_until"]
        assert other.scalars(select(Review)).all() == []
        assert other.scalars(select(AuditLog)).all() == []


@pytest.mark.parametrize("claim", [
    {"claimed_by": None}, {"claimed_until": None},
    {"claimed_until": utcnow() - timedelta(minutes=1)},
])
def test_missing_or_expired_claim_rejected(review_db, claim):
    with review_db() as db:
        db.execute(update(Candidate).where(Candidate.id == 1).values(**claim))
        db.commit()
        ok, error = transition(db, db.get(Candidate, 1), "sedang_dianalisis", user_id=1)
        assert not ok
        assert error
        db.commit()
        assert db.scalars(select(Review)).all() == []
        assert db.scalars(select(AuditLog)).all() == []


@pytest.mark.parametrize("status,target,machine,user", [
    ("menunggu_pemeriksaan", "sedang_dianalisis", False, 1),
    ("kandidat_baru", "menunggu_pemeriksaan", True, None),
    ("kandidat_baru", "duplikat", True, None),
    ("menunggu_pemeriksaan", "sedang_dianalisis", True, None),
    ("kandidat_baru", "ditolak", False, None),
])
def test_success_preserves_review_audit_and_machine_semantics(review_db, status, target, machine, user):
    with review_db() as db:
        db.execute(update(Candidate).where(Candidate.id == 1).values(
            status=status, claimed_by=1 if user else None,
            claimed_until=utcnow() + timedelta(minutes=5) if user else None))
        db.commit()
        cand = db.get(Candidate, 1)
        ok, error = transition(db, cand, target, alasan="r" * 1100,
                               catatan="n" * 1100, user_id=user, mesin=machine)
        assert ok, error
        assert cand.status == target
        db.commit()
        review = db.scalars(select(Review)).one()
        assert (review.dari_status, review.ke_status, review.user_id) == (status, target, user)
        assert review.alasan == "r" * 1000
        assert review.catatan == "n" * 1000
        audit = db.scalars(select(AuditLog)).one()
        assert (audit.modul, audit.aksi, audit.user_id) == ("sidik", "transisi", user)
        assert json.loads(audit.detail) == {
            "dari": status, "ke": target, "alasan": "r" * 300, "mesin": machine}


def test_machine_cannot_overwrite_changed_status(review_db):
    with review_db() as stale, review_db() as other:
        cand = stale.get(Candidate, 1)
        stale.commit()
        other.execute(update(Candidate).where(Candidate.id == 1).values(status="ditolak"))
        other.commit()
        ok, error = transition(stale, cand, "sedang_dianalisis", mesin=True)
        assert not ok
        assert error
        stale.commit()
        other.expire_all()
        assert other.get(Candidate, 1).status == "ditolak"
        assert other.scalars(select(Review)).all() == []
        assert other.scalars(select(AuditLog)).all() == []
