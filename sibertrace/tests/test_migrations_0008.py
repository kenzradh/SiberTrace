from __future__ import annotations

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

from sibertrace.app import _alembic_cfg
from sibertrace.config import Settings
from sibertrace.models import OperationRun, TilikOfficialCheck, TilikRecord


def _cfg(path):
    settings = Settings(_env_file=None, data_dir=str(path.parent))
    cfg = _alembic_cfg(settings)
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    return cfg


def _columns(engine, table):
    return {column["name"] for column in inspect(engine).get_columns(table)}


def test_migration_graph_has_one_head(tmp_path):
    scripts = ScriptDirectory.from_config(_cfg(tmp_path / "graph.db"))
    assert len(scripts.get_heads()) == 1
    assert scripts.get_current_head() == "0011_operation_membership"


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
        assert "heartbeat_at" in {col["name"] for col in schema.get_columns("rintis_runs")}
        with engine.connect() as conn:
            assert conn.scalar(text("select version_num from alembic_version")) == \
                "0011_operation_membership"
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
                "0011_operation_membership"
    finally:
        engine.dispose()


def test_canonical_0006_upgrade_without_legacy_heartbeat(tmp_path):
    path = tmp_path / "canonical.db"
    command.upgrade(_cfg(path), "0006_tilik_official_ref_unique")
    command.upgrade(_cfg(path), "0007_official_block_status")
    command.upgrade(_cfg(path), "head")
    engine = create_engine(f"sqlite:///{path}")
    try:
        columns = _columns(engine, "operation_runs")
        assert {"claim_token", "claim_heartbeat_at"} <= columns
        with engine.connect() as conn:
            assert conn.scalar(text("select version_num from alembic_version")) == \
                "0011_operation_membership"
            assert conn.scalar(text(
                "select count(*) from operation_runs where claim_heartbeat_at is not null"
            )) == 0
    finally:
        engine.dispose()


def test_0006_upgrade_preserves_historical_rows_and_matches_models(tmp_path):
    path = tmp_path / "historical.db"
    command.upgrade(_cfg(path), "0006_tilik_official_ref_unique")
    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO candidates
                    (url_asli, url_normatif, host, path, dedupe_key, simulasi,
                     status, prioritas, flag_kemiripan, title_hash, catatan,
                     created_at, updated_at)
                VALUES ('https://legacy.example/', 'https://legacy.example/',
                    'legacy.example', '/', 'legacy-key', 1, 'kandidat_baru',
                    0, 0, '', '', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """))
            candidate_id = conn.scalar(text("SELECT id FROM candidates WHERE host='legacy.example'"))
            conn.execute(text("""
                INSERT INTO tilik_records
                    (candidate_id, simulasi, dedupe_key, content_fingerprint,
                     status_investigasi, status_pengiriman, status_duplikasi_internal,
                     status_duplikasi_global, status_verifikasi_resmi, status_review,
                     risk_score, evidence_score, freshness_score, relationship_score,
                     duplicate_risk_score, priority_score, priority_components,
                     priority_version, official_source, catatan, created_at, updated_at)
                VALUES (:cid, 1, 'legacy-key', 'legacy-fp', 'kandidat_baru',
                    'belum_dikirim', 'belum_diperiksa', 'duplikat', 'valid',
                    'disetujui', 0, 0, 0, 0, 0, 0, '{}', 'v1', 'arsip',
                    'row legacy', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """), {"cid": candidate_id})
            tilik_id = conn.scalar(text("SELECT id FROM tilik_records WHERE candidate_id=:cid"),
                                   {"cid": candidate_id})
            conn.execute(text("""
                INSERT INTO tilik_official_checks
                    (tilik_id, candidate_id, url, status_duplikasi_global,
                     status_verifikasi_resmi, alasan, sumber, sumber_jenis,
                     external_ref, data_mentah, diperiksa_at, created_at)
                VALUES (:tid, :cid, 'https://legacy.example/', 'duplikat', 'valid',
                    'arsip', 'fixture', 'manual', '', '{}', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """), {"tid": tilik_id, "cid": candidate_id})
            conn.execute(text("""
                INSERT INTO operation_runs
                    (nama, status, config, checkpoint, updated_at)
                VALUES ('legacy operation', 'berjalan', '{}', '{"siklus": 4}',
                    CURRENT_TIMESTAMP)
            """))
            # Historical partial schema some deployments had before the 0008
            # revision was named; the migration must carry this value forward.
            conn.execute(text(
                "ALTER TABLE operation_runs ADD COLUMN heartbeat_at DATETIME"))
            conn.execute(text(
                "UPDATE operation_runs SET heartbeat_at=CURRENT_TIMESTAMP "
                "WHERE nama='legacy operation'"))
    finally:
        engine.dispose()

    command.upgrade(_cfg(path), "0007_official_block_status")
    with engine.begin() as conn:
        for table in ("tilik_records", "tilik_official_checks"):
            assert conn.scalar(text(f"SELECT status_pemblokiran_resmi FROM {table}")) == "belum_diketahui"
            conn.execute(text(f"UPDATE {table} SET status_pemblokiran_resmi='diblokir'"))
    engine.dispose()

    command.upgrade(_cfg(path), "head")
    engine = create_engine(f"sqlite:///{path}")
    try:
        schema = inspect(engine)
        for model in (TilikRecord, TilikOfficialCheck):
            table = model.__table__
            db_cols = _columns(engine, table.name)
            assert set(table.columns.keys()) <= db_cols
            model_indexes = {idx.name for idx in table.indexes}
            db_indexes = {idx["name"] for idx in schema.get_indexes(table.name)}
            assert model_indexes <= db_indexes
            assert not table.c.status_pemblokiran_resmi.index
        with engine.connect() as conn:
            record = conn.execute(text("""
                SELECT status_duplikasi_global, status_verifikasi_resmi,
                       status_pemblokiran_resmi, catatan
                FROM tilik_records WHERE dedupe_key='legacy-key'
            """)).one()
            assert tuple(record) == ("duplikat", "valid", "diblokir", "row legacy")
            check = conn.execute(text("""
                SELECT status_duplikasi_global, status_verifikasi_resmi,
                       status_pemblokiran_resmi, alasan
                FROM tilik_official_checks WHERE sumber='fixture'
            """)).one()
            assert tuple(check) == ("duplikat", "valid", "diblokir", "arsip")
            operation = conn.execute(text("""
                SELECT checkpoint, claim_token, claim_heartbeat_at
                FROM operation_runs WHERE nama='legacy operation'
            """)).one()
            assert operation.checkpoint == '{"siklus": 4}'
            assert operation.claim_token == ""
            assert operation.claim_heartbeat_at is not None
            assert operation.claim_heartbeat_at == conn.scalar(text(
                "SELECT heartbeat_at FROM operation_runs WHERE nama='legacy operation'"))
            assert set(OperationRun.__table__.columns.keys()) <= _columns(
                engine, OperationRun.__tablename__)
            assert conn.scalar(text("select version_num from alembic_version")) == \
                "0011_operation_membership"
    finally:
        engine.dispose()
