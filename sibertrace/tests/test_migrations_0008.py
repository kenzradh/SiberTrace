from __future__ import annotations

from alembic import command
from sqlalchemy import create_engine, inspect, text

from sibertrace.app import _alembic_cfg
from sibertrace.config import Settings


def _cfg(path):
    settings = Settings(_env_file=None, data_dir=str(path.parent))
    cfg = _alembic_cfg(settings)
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    return cfg


def test_fresh_migrations_and_partial_0007_reconcile(tmp_path):
    fresh = tmp_path / "fresh.db"
    command.upgrade(_cfg(fresh), "head")
    engine = create_engine(f"sqlite:///{fresh}")
    try:
        schema = inspect(engine)
        for table in ("tilik_official_checks", "tilik_records"):
            assert "status_pemblokiran_resmi" in {
                col["name"] for col in schema.get_columns(table)}
        op_columns = {col["name"] for col in schema.get_columns("operation_runs")}
        assert {"claim_token", "claim_heartbeat_at"} <= op_columns
        with engine.connect() as conn:
            assert conn.scalar(text("select version_num from alembic_version")) == \
                "0008_operasi_claim_cycle"
    finally:
        engine.dispose()

    partial = tmp_path / "partial.db"
    command.upgrade(_cfg(partial), "0006_tilik_official_ref_unique")
    engine = create_engine(f"sqlite:///{partial}")
    try:
        with engine.begin() as conn:
            conn.execute(text(
                "ALTER TABLE tilik_official_checks ADD COLUMN "
                "status_pemblokiran_resmi VARCHAR(32) NOT NULL "
                "DEFAULT 'belum_diketahui'"))
            conn.execute(text(
                "ALTER TABLE operation_runs ADD COLUMN claim_token "
                "VARCHAR(64) NOT NULL DEFAULT ''"))
    finally:
        engine.dispose()
    command.upgrade(_cfg(partial), "head")
    engine = create_engine(f"sqlite:///{partial}")
    try:
        schema = inspect(engine)
        for table in ("tilik_official_checks", "tilik_records"):
            cols = [c["name"] for c in schema.get_columns(table)]
            assert cols.count("status_pemblokiran_resmi") == 1
        op_columns = [c["name"] for c in schema.get_columns("operation_runs")]
        assert op_columns.count("claim_token") == 1
        assert op_columns.count("claim_heartbeat_at") == 1
        with engine.connect() as conn:
            assert conn.scalar(text("select version_num from alembic_version")) == \
                "0008_operasi_claim_cycle"
    finally:
        engine.dispose()
