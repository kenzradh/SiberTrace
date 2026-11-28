"""Unique external ref untuk hasil resmi Tilik.

Revision ID: 0006_tilik_official_ref_unique
Revisi sebelumnya: 0005_rintis_lacak_pantau_operasi
"""
from alembic import op
import sqlalchemy as sa

revision = "0006_tilik_official_ref_unique"
down_revision = "0005_rintis_lacak_pantau_operasi"
branch_labels = None
depends_on = None

INDEX_NAME = "uq_tilik_official_ref"


def upgrade() -> None:
    # Data lama mungkin sudah berisi duplikat; sisakan baris terbaru per ref.
    op.execute(
        "DELETE FROM tilik_official_checks "
        "WHERE external_ref != '' AND id NOT IN ("
        "  SELECT MAX(id) FROM tilik_official_checks "
        "  WHERE external_ref != '' GROUP BY sumber, external_ref)"
    )
    op.create_index(
        INDEX_NAME, "tilik_official_checks", ["sumber", "external_ref"],
        unique=True, sqlite_where=sa.text("external_ref != ''"),
        postgresql_where=sa.text("external_ref != ''"))


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name="tilik_official_checks")
