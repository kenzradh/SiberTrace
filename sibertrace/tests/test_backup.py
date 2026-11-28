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


def test_backup_same_path_rejected(tmp_path):
    settings = source(tmp_path)
    with pytest.raises(FileExistsError):
        backup_db(settings, str(settings.db_path))
