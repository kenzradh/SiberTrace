import sqlite3

import pytest

from sibertrace.backup import backup_db, restore_db, verify_db
from sibertrace.config import Settings


def source(tmp_path):
    settings = Settings(data_dir=str(tmp_path / "data"))
    with sqlite3.connect(settings.db_path) as db:
        db.execute("CREATE TABLE sample (value TEXT)")
        db.execute("INSERT INTO sample VALUES ('fixture')")
    return settings


def test_backup_never_overwrites_existing_target(tmp_path):
    settings = source(tmp_path)
    target = tmp_path / "existing.db"
    target.write_bytes(b"preserve")
    with pytest.raises(FileExistsError):
        backup_db(settings, str(target))
    assert target.read_bytes() == b"preserve"


def test_empty_database_is_not_valid_backup(tmp_path):
    target = tmp_path / "empty.db"
    target.touch()
    assert verify_db(target)["ok"] is False
    assert target.read_bytes() == b""


def test_restore_never_overwrites_existing_target(tmp_path):
    settings = source(tmp_path)
    backup = backup_db(settings)
    target = tmp_path / "existing.db"
    target.write_bytes(b"preserve")
    with pytest.raises(FileExistsError):
        restore_db(backup, settings, str(target))
    assert target.read_bytes() == b"preserve"


def test_backup_restore_roundtrip(tmp_path):
    settings = source(tmp_path)
    backup = backup_db(settings)
    assert verify_db(backup)["ok"]
    target = restore_db(backup, settings, str(tmp_path / "restored.db"))
    with sqlite3.connect(target) as db:
        assert db.execute("SELECT value FROM sample").fetchone() == ("fixture",)


def test_backup_copy_failure_leaves_no_target_or_partial(tmp_path, monkeypatch):
    settings = source(tmp_path)
    target = tmp_path / "failed.db"

    def boom(*args, **kwargs):
        raise OSError("disk penuh")

    monkeypatch.setattr("sibertrace.backup._copy_sqlite", boom)
    with pytest.raises(OSError, match="disk penuh"):
        backup_db(settings, str(target))
    assert not target.exists()
    assert not list(tmp_path.glob("*.partial"))


def test_restore_copy_failure_leaves_no_target_or_partial(tmp_path, monkeypatch):
    settings = source(tmp_path)
    backup = backup_db(settings)
    target = tmp_path / "failed-restore.db"

    def boom(*args, **kwargs):
        raise OSError("disk penuh")

    monkeypatch.setattr("sibertrace.backup._copy_sqlite", boom)
    with pytest.raises(OSError, match="disk penuh"):
        restore_db(backup, settings, str(target))
    assert not target.exists()
    assert not target.with_suffix(".ai-budget.sqlite3").exists()
    assert not list(tmp_path.glob("*.partial"))


def test_backup_publish_failure_rolls_back_published_sidecar(tmp_path, monkeypatch):
    settings = source(tmp_path)
    _write_ledger(settings)
    target = tmp_path / "publish-fails.db"
    from sibertrace import backup as modul
    asli = modul._publish

    def gagal(temp, final):
        if final == target:
            raise OSError("crash sebelum DB")
        asli(temp, final)

    monkeypatch.setattr(modul, "_publish", gagal)
    with pytest.raises(OSError, match="crash"):
        backup_db(settings, str(target))
    assert not target.exists()
    assert not target.with_suffix(".ai-budget.sqlite3").exists()
    assert not list(tmp_path.glob("*.partial"))


def test_backup_same_path_rejected(tmp_path):
    settings = source(tmp_path)
    with pytest.raises(FileExistsError):
        backup_db(settings, str(settings.db_path))


def _write_ledger(settings, charged=70):
    ledger = settings.db_path.with_suffix(".ai-budget.sqlite3")
    with sqlite3.connect(ledger) as db:
        db.execute("CREATE TABLE daily_budget "
                   "(day TEXT PRIMARY KEY, charged INTEGER NOT NULL)")
        db.execute("INSERT INTO daily_budget VALUES ('2026-11-28', ?)", (charged,))
    return ledger


def test_backup_and_restore_carry_ai_budget_ledger(tmp_path):
    settings = source(tmp_path)
    _write_ledger(settings)
    backup = backup_db(settings)
    assert backup.with_suffix(".ai-budget.sqlite3").exists()
    target = restore_db(backup, settings, str(tmp_path / "restored.db"))
    with sqlite3.connect(target.with_suffix(".ai-budget.sqlite3")) as db:
        assert db.execute("SELECT charged FROM daily_budget").fetchone() == (70,)


def test_restore_without_ledger_sidecar_is_valid(tmp_path):
    settings = source(tmp_path)
    target = restore_db(backup_db(settings), settings, str(tmp_path / "legacy.db"))
    assert not target.with_suffix(".ai-budget.sqlite3").exists()


def test_restore_rejects_corrupt_ledger_sidecar(tmp_path):
    settings = source(tmp_path)
    _write_ledger(settings)
    backup = backup_db(settings)
    backup.with_suffix(".ai-budget.sqlite3").write_bytes(b"not a database")
    target = tmp_path / "rejected.db"
    with pytest.raises(ValueError, match="ledger"):
        restore_db(backup, settings, str(target))
    assert not target.exists()


def test_restore_ledger_never_overwrites_existing_target(tmp_path):
    settings = source(tmp_path)
    _write_ledger(settings)
    backup = backup_db(settings)
    target = tmp_path / "existing.db"
    target.write_bytes(b"preserve")
    target.with_suffix(".ai-budget.sqlite3").write_bytes(b"ledger-preserve")
    with pytest.raises(FileExistsError):
        restore_db(backup, settings, str(target))
    assert target.read_bytes() == b"preserve"
    assert target.with_suffix(".ai-budget.sqlite3").read_bytes() == b"ledger-preserve"


def test_restore_dangling_ledger_symlink_leaves_no_partial_target(tmp_path):
    settings = source(tmp_path)
    _write_ledger(settings)
    backup = backup_db(settings)
    target = tmp_path / "restored.db"
    target.with_suffix(".ai-budget.sqlite3").symlink_to(tmp_path / "missing")
    with pytest.raises(FileExistsError):
        restore_db(backup, settings, str(target))
    assert not target.exists()


def test_backup_dangling_sidebar_leaves_no_partial_backup(tmp_path):
    settings = source(tmp_path)
    _write_ledger(settings)
    target = tmp_path / "snapshot.db"
    target.with_suffix(".ai-budget.sqlite3").symlink_to(tmp_path / "missing")
    with pytest.raises(FileExistsError):
        backup_db(settings, str(target))
    assert not target.exists()


def test_restore_legacy_backup_rejects_stale_target_ledger(tmp_path):
    settings = source(tmp_path)
    backup = backup_db(settings)
    target = tmp_path / "legacy.db"
    target.with_suffix(".ai-budget.sqlite3").write_bytes(b"stale")
    with pytest.raises(FileExistsError):
        restore_db(backup, settings, str(target))
    assert not target.exists()
