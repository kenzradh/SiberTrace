from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

from sibertrace.tests.test_migrations_0008 import _cfg


def test_login_lockout_migration_preserves_single_prime_lineage(tmp_path):
    cfg = _cfg(tmp_path / "auth.db")
    scripts = ScriptDirectory.from_config(cfg)
    assert scripts.get_heads() == ["0009_login_attempt_lockout"]
    script = scripts.get_revision("0009_login_attempt_lockout")
    assert script.down_revision == "0008_operasi_claim_cycle"

    command.upgrade(cfg, "head")
    engine = create_engine(cfg.get_main_option("sqlalchemy.url"))
    try:
        columns = {column["name"] for column in inspect(engine).get_columns("login_attempts")}
        assert columns == {"username", "ip", "failures", "locked_until", "last_attempt_at"}
        with engine.connect() as conn:
            assert conn.scalar(text("select version_num from alembic_version")) == \
                "0009_login_attempt_lockout"
    finally:
        engine.dispose()
