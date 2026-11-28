"""Backup & restore SQLite (ST P1).

Backup memakai API online sqlite3 (aman saat DB aktif). Restore menyalin
berkas backup ke DB target setelah memvalidasi integritasnya.
"""
from __future__ import annotations

import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .config import Settings


def _budget_path(db_path: Path) -> Path:
    return db_path.with_suffix(".ai-budget.sqlite3")


def _copy_sqlite(src: Path, dst: Path) -> None:
    with sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True) as s:
        with sqlite3.connect(str(dst)) as d:
            s.backup(d)


def _fsync_file(path: Path) -> None:
    with path.open("rb+") as fh:
        os.fsync(fh.fileno())


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _partial(final: Path) -> Path:
    """Temp unik di direktori yang sama agar publish bisa atomik via hard link."""
    fd, name = tempfile.mkstemp(prefix=final.name + ".",
                                suffix=".partial", dir=final.parent)
    os.close(fd)
    return Path(name)


def _stage(src: Path, final: Path) -> Path:
    temp = _partial(final)
    try:
        _copy_sqlite(src, temp)
        _fsync_file(temp)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return temp


def _publish(temp: Path, final: Path) -> None:
    """Link tanpa menimpa; crash sebelum link meninggalkan target tidak ada."""
    try:
        os.link(temp, final)
    except FileExistsError as exc:
        raise FileExistsError(f"target sudah ada: {final}") from exc
    finally:
        temp.unlink(missing_ok=True)
    _fsync_dir(final.parent)


def backup_db(settings: Settings | None = None, target: str | None = None) -> Path:
    settings = settings or Settings()
    src = Path(settings.db_path)
    if not src.exists():
        raise FileNotFoundError(f"DB tidak ditemukan: {src}")
    if target:
        out = Path(target)
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        out = settings.backup_dir / f"sibertrace-{settings.profile}-{stamp}.db"
    out.parent.mkdir(parents=True, exist_ok=True)
    ledger = _budget_path(src)
    sidecar = _budget_path(out)
    # Reserve both targets before any write: a sidecar clash must not leave a
    # partial backup behind. lexists also catches dangling symlinks.
    if os.path.lexists(out):
        raise FileExistsError(f"target backup sudah ada: {out}")
    if ledger.exists() and os.path.lexists(sidecar):
        raise FileExistsError(f"target ledger sudah ada: {sidecar}")
    # Stage outside the final names; only verified files are published.
    # If the process dies before publish, the final path never exists.
    staged_db = staged_side = None
    published: list[Path] = []
    try:
        staged_db = _stage(src, out)
        check = verify_db(staged_db)
        if not check["ok"]:
            raise ValueError(f"backup tidak valid: {check['errors']}")
        if ledger.exists():
            staged_side = _stage(ledger, sidecar)
            side_check = verify_db(staged_side)
            if not side_check["ok"]:
                raise ValueError(f"ledger AI tidak valid: {side_check['errors']}")
            # Publish ledger first: a DB backup never appears without its sidecar.
            _publish(staged_side, sidecar)
            staged_side = None
            published.append(sidecar)
        _publish(staged_db, out)
        staged_db = None
        published.append(out)
        return out
    except BaseException:
        for temp in (staged_db, staged_side):
            if temp is not None:
                temp.unlink(missing_ok=True)
        for final in published:
            final.unlink(missing_ok=True)
        raise


def verify_db(path: str | Path) -> dict:
    p = Path(path)
    if not p.exists():
        return {"ok": False, "errors": ["berkas tidak ada"]}
    try:
        with sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True) as con:
            res = con.execute("PRAGMA integrity_check").fetchone()
            errors = [] if res and res[0] == "ok" else [str(res)]
            tables = [r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
            if not tables:
                errors.append("database kosong; bukan backup yang dapat dipulihkan")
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
    src_ledger = _budget_path(src)
    if src_ledger.exists():
        ledger_check = verify_db(src_ledger)
        if not ledger_check["ok"]:
            raise ValueError(f"ledger AI tidak valid: {ledger_check['errors']}")
    dst = Path(target) if target else Path(settings.db_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst_ledger = _budget_path(dst)
    # Restore only to a fresh path; replacing live DB requires manual maintenance.
    # Preflight both targets before writing so a ledger clash cannot leave a
    # half restore. A stale target ledger is refused even for legacy backups:
    # pairing it with the restored DB would silently mix budget counters.
    if os.path.lexists(dst):
        raise FileExistsError(f"target DB sudah ada: {dst}")
    if os.path.lexists(dst_ledger):
        raise FileExistsError(f"target ledger sudah ada: {dst_ledger}")
    staged_db = staged_side = None
    published: list[Path] = []
    try:
        staged_db = _stage(src, dst)
        if src_ledger.exists():
            staged_side = _stage(src_ledger, dst_ledger)
            side_check = verify_db(staged_side)
            if not side_check["ok"]:
                raise ValueError(f"ledger AI tidak valid: {side_check['errors']}")
            # Ledger first, same ordering as backup.
            _publish(staged_side, dst_ledger)
            staged_side = None
            published.append(dst_ledger)
        _publish(staged_db, dst)
        staged_db = None
        published.append(dst)
        return dst
    except BaseException:
        for temp in (staged_db, staged_side):
            if temp is not None:
                temp.unlink(missing_ok=True)
        for final in published:
            final.unlink(missing_ok=True)
        raise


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
