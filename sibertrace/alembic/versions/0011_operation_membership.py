"""Operation-scoped membership and version markers.

Revision ID: 0011_operation_membership
Revisi sebelumnya: 0010_rintis_run_heartbeat
"""
from alembic import op
import sqlalchemy as sa

revision = "0011_operation_membership"
down_revision = "0010_rintis_run_heartbeat"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "operation_members",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("operation_id", sa.Integer(),
                  sa.ForeignKey("operation_runs.id"), nullable=False),
        sa.Column("candidate_id", sa.Integer(),
                  sa.ForeignKey("candidates.id"), nullable=False),
        sa.Column("pipeline_version", sa.String(32), nullable=False,
                  server_default=""),
        sa.Column("pipeline_pending_version", sa.String(32), nullable=False,
                  server_default=""),
        sa.Column("lacak_version", sa.String(32), nullable=False,
                  server_default=""),
        sa.Column("lacak_pending_version", sa.String(32), nullable=False,
                  server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False,
                  server_default=sa.func.current_timestamp()),
        sa.Column("updated_at", sa.DateTime(), nullable=False,
                  server_default=sa.func.current_timestamp()),
        sa.UniqueConstraint("operation_id", "candidate_id",
                            name="uq_operation_member"),
    )
    op.create_index("ix_operation_members_operation_id", "operation_members",
                    ["operation_id"])
    op.create_index("ix_operation_members_candidate_id", "operation_members",
                    ["candidate_id"])


def downgrade() -> None:
    op.drop_table("operation_members")
