"""Backup & restore SQLite (ST P1).

Backup memakai API online sqlite3 (aman saat DB aktif). Restore menyalin
berkas backup ke DB target setelah memvalidasi integritasnya.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .config import Settings


def backup_db(settings: Settings | None = None, target: str | None = None) -> Path:
    settings = settings or Settings()
    src = Path(settings.db_path)
    if not src.exists():
        raise FileNotFoundError(f"DB tidak ditemukan: {src}")
    if target:
        out = Path(target)
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = settings.backup_dir / f"sibertrace-{settings.profile}-{stamp}.db"
    out.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(src)) as s, sqlite3.connect(str(out)) as d:
        s.backup(d)
    check = verify_db(out)
    if not check["ok"]:
        raise ValueError(f"backup tidak valid: {check['errors']}")
    return out


def verify_db(path: str | Path) -> dict:
    p = Path(path)
    if not p.exists():
        return {"ok": False, "errors": ["berkas tidak ada"]}
    try:
        with sqlite3.connect(str(p)) as con:
            res = con.execute("PRAGMA integrity_check").fetchone()
            errors = [] if res and res[0] == "ok" else [str(res)]
            tables = [r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        return {"ok": not errors, "errors": errors, "tabel": len(tables)}
    except sqlite3.DatabaseError as e:
        return {"ok": False, "errors": [str(e)]}


def restore_db(backup: str | Path, settings: Settings | None = None,
               target: str | None = None) -> Path:
    settings = settings or Settings()
    src = Path(backup)
    check = verify_db(src)
    if not check["ok"]:
        raise ValueError(f"backup tidak valid: {check['errors']}")
    dst = Path(target) if target else Path(settings.db_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(src)) as s, sqlite3.connect(str(dst)) as d:
        s.backup(d)
    return dst


def main() -> int:
    import sys
    if len(sys.argv) < 2 or sys.argv[1] not in ("backup", "verify", "restore"):
        print("pemakaian: python -m sibertrace.backup backup|verify <berkas>|restore <berkas>")
        return 2
    cmd = sys.argv[1]
    if cmd == "backup":
        print(backup_db())
    elif cmd == "verify":
        print(verify_db(sys.argv[2]))
    else:
        print(restore_db(sys.argv[2]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
