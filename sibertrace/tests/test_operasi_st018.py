"""ST-018 regression for atomic operation claims and fencing."""
from __future__ import annotations

import os
import selectors
import signal
import subprocess
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path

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


def test_two_concurrent_cycles_exactly_one_runs(env, monkeypatch):
    settings, app, _ = env
    with app.state.session_factory() as db:
        op_id = _op(db, settings, "siklus bersamaan").id
    barrier = threading.Barrier(2)
    outcomes = []
    real_claim = operasi._claim_cycle

    def slow_claim(db, operation_id, stale_seconds=300):
        token = real_claim(db, operation_id, stale_seconds)
        if token:
            # Keep the winner's lease open long enough for the other thread to
            # attempt a claim; an empty cycle otherwise finishes first.
            time.sleep(1)
        return token

    monkeypatch.setattr(operasi, "_claim_cycle", slow_claim)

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


def test_killed_cycle_process_recovery_preserves_checkpoint(env, tmp_path):
    settings, app, _ = env
    with app.state.session_factory() as db:
        op_id = _op(db, settings, "kill recovery").id
        db.commit()

    script = r'''
import os, sys, time
from sibertrace.config import Settings
from sibertrace.db import make_engine, new_session_factory
from sibertrace.models import OperationRun
from sibertrace import operasi
settings = Settings(_env_file=None, data_dir=sys.argv[1], profile="simulasi")
engine = make_engine(str(settings.db_path))
factory = new_session_factory(engine)
with factory() as db:
    token = operasi._claim_cycle(db, int(sys.argv[2]), stale_seconds=1)
    assert token
    db.expire_all()
    row = db.get(OperationRun, int(sys.argv[2]))
    row.checkpoint = '{"siklus": 7}'
    db.commit()
    print("CLAIMED", flush=True)
    time.sleep(30)
'''
    child_env = dict(os.environ)
    child_env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    child = subprocess.Popen(
        [sys.executable, "-c", script, settings.data_dir, str(op_id)],
        env=child_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        selector = selectors.DefaultSelector()
        selector.register(child.stdout, selectors.EVENT_READ)
        assert selector.select(timeout=10), "child did not acquire operation claim"
        line = child.stdout.readline().strip()
        assert line == "CLAIMED", child.stderr.read()
        child.send_signal(signal.SIGKILL)
        child.wait(timeout=10)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=10)

    with app.state.session_factory() as db:
        db.expire_all()
        row = db.get(OperationRun, op_id)
        assert row.checkpoint == '{"siklus": 7}'
        row.claim_heartbeat_at = utcnow() - timedelta(seconds=2)
        db.commit()
        recovered = operasi._claim_cycle(db, op_id, stale_seconds=1)
        assert recovered and recovered != row.claim_token
        assert operasi._finish_cycle(db, op_id, recovered, {"siklus": 8}, {})
        db.commit()
        db.expire_all()
        row = db.get(OperationRun, op_id)
        assert row.checkpoint == '{"siklus": 8}'
        assert row.claim_token == ""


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
