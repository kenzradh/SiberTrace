import sqlite3
import multiprocessing
from concurrent.futures import ThreadPoolExecutor

import pytest

from sibertrace.ai_budget import reserve_daily_tokens


def test_budget_exact_cap_and_no_refund(tmp_path):
    path = tmp_path / "budget.sqlite3"
    assert reserve_daily_tokens(path, amount=70, limit=100) == 70
    assert reserve_daily_tokens(path, amount=30, limit=100) == 100
    assert reserve_daily_tokens(path, amount=1, limit=100) is None
    # Independent caller/transaction cannot erase committed admission charge.
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT charged FROM daily_budget").fetchone()[0] == 100


def test_budget_concurrent_connections_never_overspend(tmp_path):
    path = tmp_path / "budget.sqlite3"
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: reserve_daily_tokens(path, amount=30, limit=100),
                                range(12)))
    assert sum(result is not None for result in results) == 3
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT charged FROM daily_budget").fetchone()[0] == 90


def _process_reserve(path):
    return reserve_daily_tokens(path, amount=30, limit=100)


def test_budget_multiprocess_and_profile_isolation(tmp_path):
    path = tmp_path / "simulation.sqlite3"
    with multiprocessing.get_context("spawn").Pool(4) as pool:
        results = pool.map(_process_reserve, [path] * 12)
    assert sum(result is not None for result in results) == 3
    assert reserve_daily_tokens(tmp_path / "investigation.sqlite3", amount=100, limit=100) == 100
    assert reserve_daily_tokens(path, amount=10, limit=100) == 100


def test_corrupt_budget_fails_closed(tmp_path):
    path = tmp_path / "budget.sqlite3"
    path.write_bytes(b"not sqlite")
    with pytest.raises(sqlite3.DatabaseError):
        reserve_daily_tokens(path, amount=1, limit=100)


def test_budget_closes_connection_after_reservation(tmp_path, monkeypatch):
    from sibertrace import ai_budget
    connect = sqlite3.connect
    opened = []

    def tracking_connect(*args, **kwargs):
        connection = connect(*args, **kwargs)
        opened.append(connection)
        return connection

    monkeypatch.setattr(ai_budget.sqlite3, "connect", tracking_connect)
    reserve_daily_tokens(tmp_path / "budget.sqlite3", amount=1, limit=100)
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        opened[0].execute("SELECT 1")


@pytest.mark.parametrize("amount,limit", [(0, 100), (-1, 100), (1, -1), (True, 10)])
def test_budget_invalid_inputs_rejected(tmp_path, amount, limit):
    with pytest.raises(ValueError):
        reserve_daily_tokens(tmp_path / "budget.sqlite3", amount=amount, limit=limit)


def test_budget_scope_terpisah(tmp_path):
    from sibertrace.ai_budget import usage_today

    path = tmp_path / "budget.sqlite3"
    assert reserve_daily_tokens(path, amount=5, limit=5, scope="provider:a") == 5
    assert reserve_daily_tokens(path, amount=5, limit=5, scope="provider:b") == 5
    assert reserve_daily_tokens(path, amount=5, limit=10) == 5
    assert usage_today(path, ("global", "provider:a", "provider:b")) == {
        "global": 5, "provider:a": 5, "provider:b": 5}


def test_budget_ledger_lama_migrasi_ke_global(tmp_path):
    from sibertrace.ai_budget import usage_today

    path = tmp_path / "budget.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE daily_budget (day TEXT PRIMARY KEY, charged INTEGER NOT NULL)")
        db.execute("INSERT INTO daily_budget VALUES (date('now'), 7)")
    assert usage_today(path, ("global",)) == {"global": 7}
    assert reserve_daily_tokens(path, amount=2, limit=10) == 9


def test_budget_reserve_many_atomik(tmp_path):
    from sibertrace.ai_budget import reserve_many, usage_today

    path = tmp_path / "budget.sqlite3"
    assert reserve_daily_tokens(path, amount=9, limit=10, scope="provider:a") == 9
    before = usage_today(path, ("global", "provider:a"))
    assert reserve_many(path, [("global", 2, 10), ("provider:a", 2, 10)]) is None
    assert usage_today(path, ("global", "provider:a")) == before
