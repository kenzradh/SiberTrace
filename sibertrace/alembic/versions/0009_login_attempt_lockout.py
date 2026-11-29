"""Status lockout login per akun + alamat sumber."""
from alembic import op
import sqlalchemy as sa

revision = "0009_login_attempt_lockout"
down_revision = "0008_operasi_claim_cycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "login_attempts",
        sa.Column("username", sa.String(length=64), primary_key=True),
        sa.Column("ip", sa.String(length=64), primary_key=True),
        sa.Column("failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("locked_until", sa.DateTime(), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(), nullable=False,
                  server_default=sa.func.current_timestamp()),
    )


def downgrade() -> None:
    op.drop_table("login_attempts")
