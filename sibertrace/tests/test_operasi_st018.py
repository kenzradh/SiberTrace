"""ST-018 regression for atomic operation claims and fencing."""
from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from sqlalchemy import select

from sibertrace import operasi
from sibertrace.models import OperationEvent, OperationRun, utcnow

OFF = {"rintis": False, "impor": False, "pipeline": False,
       "mata": False, "lacak": False, "pantau": False}


def _op(db, settings, name):
    return operasi.create(db, {"nama": name, "config": {"mesin": OFF}}, settings)


def test_claim_is_atomic_and_stale_claims_can_be_recovered(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        op_id = _op(db, settings, "klaim atomik").id
        first = operasi._claim_cycle(db, op_id, stale_seconds=300)
        assert first
        assert operasi._claim_cycle(db, op_id, stale_seconds=300) is None
        db.expire_all()
        row = db.get(OperationRun, op_id)
        assert row.claim_token == first
        row.claim_heartbeat_at = utcnow() - timedelta(seconds=301)
        db.commit()
        second = operasi._claim_cycle(db, op_id, stale_seconds=300)
        assert second and second != first
        db.expire_all()
        assert db.get(OperationRun, op_id).claim_token == second


def test_two_concurrent_cycles_exactly_one_runs(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        op_id = _op(db, settings, "siklus bersamaan").id
    barrier = threading.Barrier(2)
    outcomes = []

    def run():
        with app.state.session_factory() as db:
            barrier.wait(timeout=10)
            try:
                outcomes.append(("ok", operasi.run_cycle(db, settings, op_id)))
            except operasi.OperationError as exc:
                outcomes.append(("error", str(exc)))

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert all(not thread.is_alive() for thread in threads)
    assert sorted(kind for kind, _ in outcomes) == ["error", "ok"]
    with app.state.session_factory() as db:
        db.expire_all()
        row = db.get(OperationRun, op_id)
        assert row.claim_token == ""
        assert '"siklus": 1' in row.checkpoint
        events = db.scalars(select(OperationEvent).where(
            OperationEvent.operation_id == op_id,
            OperationEvent.stage == "siklus")).all()
        assert len(events) == 1


def test_stale_owner_cannot_commit_results(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        op_id = _op(db, settings, "fencing").id
        old = operasi._claim_cycle(db, op_id, stale_seconds=300)
        db.expire_all()
        row = db.get(OperationRun, op_id)
        row.claim_heartbeat_at = utcnow() - timedelta(seconds=301)
        db.commit()
        current = operasi._claim_cycle(db, op_id, stale_seconds=300)
        assert current and current != old
        assert not operasi._finish_cycle(db, op_id, old, {}, {})
        db.expire_all()
        assert db.get(OperationRun, op_id).claim_token == current


def test_set_status_rejected_while_cycle_claimed(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        op_id = _op(db, settings, "kendali saat klaim").id
        assert operasi._claim_cycle(db, op_id, stale_seconds=300)
        db.expire_all()
        with pytest.raises(operasi.OperationError, match="sedang berjalan"):
            operasi.set_status(db, op_id, "berjalan")


def test_crash_recovery_reclaims_abandoned_cycle(env):
    settings, app, _ = env
    with app.state.session_factory() as db:
        op_id = _op(db, settings, "pemulihan").id
        token = operasi._claim_cycle(db, op_id, stale_seconds=300)
        db.expire_all()
        row = db.get(OperationRun, op_id)
        row.claim_heartbeat_at = utcnow() - timedelta(seconds=301)
        db.commit()
        recovered = operasi._claim_cycle(db, op_id, stale_seconds=300)
        assert recovered and recovered != token
        assert operasi._finish_cycle(db, op_id, recovered, {"siklus": 1}, {})
        db.expire_all()
        assert not db.get(OperationRun, op_id).claim_token


def test_operation_cycle_limits_are_honored(env, monkeypatch):
    settings, app, _ = env
    with app.state.session_factory() as db:
        op = operasi.create(db, {
            "nama": "zero rintis", "config": {"mesin": {**OFF, "rintis": True}},
            "limits": {"max_rintis_per_siklus": 0}}, settings)
        def unexpected(*args, **kwargs):
            pytest.fail("Rintis called despite zero limit")
        monkeypatch.setattr(operasi.rintis, "start_run", unexpected)
        result = operasi.run_cycle(db, settings, op.id)
        assert result["operation"]["status"] == "berjalan"
