"""Durable admission accounting; charge reservations, never refund on rollback."""
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _open(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(str(path), timeout=5, isolation_level=None)
    try:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS daily_budget "
                   "(scope TEXT NOT NULL, day TEXT NOT NULL, charged INTEGER NOT NULL "
                   "CHECK(charged >= 0), PRIMARY KEY(scope,day))")
        columns = {row[1] for row in db.execute("PRAGMA table_info(daily_budget)")}
        if "scope" not in columns:
            db.execute("ALTER TABLE daily_budget RENAME TO daily_budget_legacy")
            db.execute("CREATE TABLE daily_budget "
                       "(scope TEXT NOT NULL, day TEXT NOT NULL, charged INTEGER NOT NULL "
                       "CHECK(charged >= 0), PRIMARY KEY(scope,day))")
            db.execute("INSERT INTO daily_budget(scope,day,charged) "
                       "SELECT 'global',day,charged FROM daily_budget_legacy")
            db.execute("DROP TABLE daily_budget_legacy")
        db.commit()
        return db
    except Exception:
        db.rollback()
        db.close()
        raise


def usage_today(path: Path, scopes: tuple[str, ...]) -> dict[str, int]:
    with closing(_open(path)) as db:
        today = _today()
        return {scope: (db.execute(
            "SELECT charged FROM daily_budget WHERE scope=? AND day=?",
            (scope, today)).fetchone() or (0,))[0] for scope in scopes}


def reserve_many(path: Path, reservations: list[tuple[str, int, int]]) \
        -> dict[str, int] | None:
    if any(not isinstance(scope, str) or not scope.strip()
           or type(amount) is not int or type(limit) is not int
           or amount <= 0 or limit < 0 for scope, amount, limit in reservations):
        raise ValueError("anggaran dan reservasi token tidak valid")
    with closing(_open(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            today = _today()
            totals: dict[str, int] = {}
            for scope, amount, limit in reservations:
                old = db.execute("SELECT charged FROM daily_budget WHERE scope=? AND day=?",
                                 (scope, today)).fetchone()
                charged = totals.get(scope, old[0] if old else 0)
                if amount > limit - charged:
                    db.rollback()
                    return None
                totals[scope] = charged + amount
            for scope, charged in totals.items():
                db.execute("INSERT INTO daily_budget(scope,day,charged) VALUES (?,?,?) "
                           "ON CONFLICT(scope,day) DO UPDATE SET charged=excluded.charged",
                           (scope, today, charged))
            db.commit()
            return totals
        except Exception:
            db.rollback()
            raise


def reserve_daily_tokens(path: Path, *, amount: int, limit: int,
                         scope: str = "global") -> int | None:
    result = reserve_many(path, [(scope, amount, limit)])
    return result.get(scope) if result is not None else None
