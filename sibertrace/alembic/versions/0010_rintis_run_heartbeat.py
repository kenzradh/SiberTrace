"""Heartbeat pemulihan run Rintis.

Revision ID: 0010_rintis_run_heartbeat
Revisi sebelumnya: 0009_login_attempt_lockout
"""
from alembic import op
import sqlalchemy as sa

revision = "0010_rintis_run_heartbeat"
down_revision = "0009_login_attempt_lockout"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns(
        "rintis_runs")}
    if "heartbeat_at" not in columns:
        op.add_column("rintis_runs", sa.Column("heartbeat_at", sa.DateTime(), nullable=True))
    op.execute(sa.text(
        "UPDATE rintis_runs SET heartbeat_at = started_at WHERE heartbeat_at IS NULL"))
    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(
        "rintis_runs")}
    if "ix_rintis_runs_heartbeat_at" not in indexes:
        op.create_index("ix_rintis_runs_heartbeat_at", "rintis_runs", ["heartbeat_at"])


def downgrade() -> None:
    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(
        "rintis_runs")}
    if "ix_rintis_runs_heartbeat_at" in indexes:
        op.drop_index("ix_rintis_runs_heartbeat_at", table_name="rintis_runs")
    with op.batch_alter_table("rintis_runs") as batch:
        batch.drop_column("heartbeat_at")
