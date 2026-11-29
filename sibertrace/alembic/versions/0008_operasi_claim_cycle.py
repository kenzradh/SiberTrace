"""Klaim siklus Operasi atomik + heartbeat pemilik.

Revision ID: 0008_operasi_claim_cycle
Revisi sebelumnya: 0007_official_block_status

Idempoten terhadap upgrade parsial lama yang sudah menambah `claim_token` atau
`heartbeat_at` pada `operation_runs`.
"""
from alembic import op
import sqlalchemy as sa

revision = "0008_operasi_claim_cycle"
down_revision = "0007_official_block_status"
branch_labels = None
depends_on = None


def _columns() -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(
        "operation_runs")}


def upgrade() -> None:
    columns = _columns()
    if "claim_token" not in columns:
        op.add_column("operation_runs", sa.Column(
            "claim_token", sa.String(length=64), nullable=False,
            server_default=""))
    if "claim_heartbeat_at" not in columns:
        op.add_column("operation_runs", sa.Column(
            "claim_heartbeat_at", sa.DateTime(), nullable=True))
    if "heartbeat_at" in columns:
        op.execute(sa.text(
            "UPDATE operation_runs SET claim_heartbeat_at = heartbeat_at "
            "WHERE claim_heartbeat_at IS NULL AND heartbeat_at IS NOT NULL"))


def downgrade() -> None:
    columns = _columns()
    with op.batch_alter_table("operation_runs") as batch:
        if "claim_heartbeat_at" in columns:
            batch.drop_column("claim_heartbeat_at")
        if "claim_token" in columns:
            batch.drop_column("claim_token")
