"""Durable admission accounting; charge reservations, never refund on rollback."""
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def reserve_daily_tokens(path: Path, *, amount: int, limit: int) -> int | None:
    if type(amount) is not int or type(limit) is not int or amount <= 0 or limit < 0:
        raise ValueError("anggaran dan reservasi token tidak valid")
    with closing(sqlite3.connect(str(path), timeout=5, isolation_level=None)) as db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("CREATE TABLE IF NOT EXISTS daily_budget "
                   "(day TEXT PRIMARY KEY, charged INTEGER NOT NULL CHECK(charged >= 0))")
        db.execute("BEGIN IMMEDIATE")
        try:
            day = datetime.now(timezone.utc).date().isoformat()
            row = db.execute("SELECT charged FROM daily_budget WHERE day=?", (day,)).fetchone()
            charged = row[0] if row else 0
            if amount > limit - charged:
                db.rollback()
                return None
            charged += amount
            db.execute("INSERT INTO daily_budget(day,charged) VALUES (?,?) "
                       "ON CONFLICT(day) DO UPDATE SET charged=excluded.charged", (day, charged))
            db.commit()
            return charged
        except Exception:
            db.rollback()
            raise
