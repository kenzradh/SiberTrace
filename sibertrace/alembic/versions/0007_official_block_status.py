"""Pisahkan pemblokiran resmi dari verifikasi kompetisi dan duplikasi."""
from alembic import op
import sqlalchemy as sa

revision = "0007_official_block_status"
down_revision = "0006_tilik_official_ref_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tilik_official_checks", sa.Column(
        "status_pemblokiran_resmi", sa.String(length=24), nullable=False,
        server_default="belum_diketahui"))
    op.add_column("tilik_records", sa.Column(
        "status_pemblokiran_resmi", sa.String(length=24), nullable=False,
        server_default="belum_diketahui"))


def downgrade() -> None:
    op.drop_column("tilik_official_checks", "status_pemblokiran_resmi")
    op.drop_column("tilik_records", "status_pemblokiran_resmi")
