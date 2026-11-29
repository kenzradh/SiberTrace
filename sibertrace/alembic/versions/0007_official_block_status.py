"""Status pemblokiran resmi terpisah dari status kompetisi dan duplikasi.

Revision ID: 0007_official_block_status
Revisi sebelumnya: 0006_tilik_official_ref_unique

Database yang sempat memakai revisi percobaan `0007_recovery_and_claims` bisa
sudah memiliki kolom ini walau alembic masih mencatat 0006. Karena itu kolom
ditambahkan hanya jika belum ada; fresh install, upgrade dari 0006, dan upgrade
parsial berakhir pada skema yang sama.
"""
from alembic import op
import sqlalchemy as sa

revision = "0007_official_block_status"
down_revision = "0006_tilik_official_ref_unique"
branch_labels = None
depends_on = None

TABLES = ("tilik_official_checks", "tilik_records")


def _has_column(table: str, name: str) -> bool:
    columns = sa.inspect(op.get_bind()).get_columns(table)
    return any(column["name"] == name for column in columns)


def upgrade() -> None:
    for table in TABLES:
        if _has_column(table, "status_pemblokiran_resmi"):
            continue
        op.add_column(table, sa.Column(
            "status_pemblokiran_resmi", sa.String(length=32), nullable=False,
            server_default="belum_diketahui"))


def downgrade() -> None:
    for table in TABLES:
        if _has_column(table, "status_pemblokiran_resmi"):
            with op.batch_alter_table(table) as batch:
                batch.drop_column("status_pemblokiran_resmi")
