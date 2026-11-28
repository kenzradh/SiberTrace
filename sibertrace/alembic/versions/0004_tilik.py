"""Tilik: rekaman dedup/prioritas, observasi anggota, verifikasi resmi, klaim kirim.

Revision ID: 0004_tilik
Revisi sebelumnya: 0003_ai_provider_catalog
"""
from alembic import op
import sqlalchemy as sa

revision = '0004_tilik'
down_revision = '0003_ai_provider_catalog'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'tilik_records',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('candidate_id', sa.Integer(), nullable=False),
        sa.Column('simulasi', sa.Boolean(), nullable=False, server_default='1'),
        sa.Column('dedupe_key', sa.String(length=768), nullable=False, server_default=''),
        sa.Column('content_fingerprint', sa.String(length=32), nullable=False,
                  server_default=''),
        sa.Column('status_investigasi', sa.String(length=32), nullable=False,
                  server_default='kandidat_baru'),
        sa.Column('status_pengiriman', sa.String(length=32), nullable=False,
                  server_default='belum_dikirim'),
        sa.Column('status_duplikasi_internal', sa.String(length=32), nullable=False,
                  server_default='belum_diperiksa'),
        sa.Column('status_duplikasi_global', sa.String(length=32), nullable=False,
                  server_default='belum_diketahui'),
        sa.Column('status_verifikasi_resmi', sa.String(length=32), nullable=False,
                  server_default='belum_diketahui'),
        sa.Column('status_review', sa.String(length=32), nullable=False,
                  server_default='belum_direview'),
        sa.Column('risk_score', sa.Float(), nullable=False, server_default='0'),
        sa.Column('evidence_score', sa.Float(), nullable=False, server_default='0'),
        sa.Column('freshness_score', sa.Float(), nullable=False, server_default='0'),
        sa.Column('relationship_score', sa.Float(), nullable=False, server_default='0'),
        sa.Column('duplicate_risk_score', sa.Float(), nullable=False, server_default='0'),
        sa.Column('priority_score', sa.Float(), nullable=False, server_default='0'),
        sa.Column('priority_components', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('priority_version', sa.String(length=16), nullable=False,
                  server_default='v1'),
        sa.Column('last_internal_check_at', sa.DateTime(), nullable=True),
        sa.Column('last_official_check_at', sa.DateTime(), nullable=True),
        sa.Column('official_source', sa.String(length=256), nullable=False,
                  server_default=''),
        sa.Column('official_checked_by', sa.Integer(), nullable=True),
        sa.Column('claimed_by', sa.Integer(), nullable=True),
        sa.Column('claimed_until', sa.DateTime(), nullable=True),
        sa.Column('catatan', sa.Text(), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['candidate_id'], ['candidates.id']),
        sa.ForeignKeyConstraint(['official_checked_by'], ['users.id']),
        sa.ForeignKeyConstraint(['claimed_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_tilik_records_candidate_id', 'tilik_records',
                    ['candidate_id'], unique=True)
    op.create_index('ix_tilik_records_simulasi', 'tilik_records', ['simulasi'])
    op.create_index('ix_tilik_records_dedupe_key', 'tilik_records', ['dedupe_key'])
    op.create_index('ix_tilik_records_status_investigasi', 'tilik_records',
                    ['status_investigasi'])
    op.create_index('ix_tilik_records_status_pengiriman', 'tilik_records',
                    ['status_pengiriman'])
    op.create_index('ix_tilik_records_status_duplikasi_internal', 'tilik_records',
                    ['status_duplikasi_internal'])
    op.create_index('ix_tilik_records_status_duplikasi_global', 'tilik_records',
                    ['status_duplikasi_global'])
    op.create_index('ix_tilik_records_status_verifikasi_resmi', 'tilik_records',
                    ['status_verifikasi_resmi'])
    op.create_index('ix_tilik_records_priority_score', 'tilik_records',
                    ['priority_score'])
    op.create_index('ix_tilik_records_created_at', 'tilik_records', ['created_at'])

    op.create_table(
        'tilik_observations',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('candidate_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('url_asli', sa.String(length=512), nullable=False, server_default=''),
        sa.Column('sumber', sa.String(length=64), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['candidate_id'], ['candidates.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('candidate_id', 'user_id',
                            name='uq_tilik_observation_member'),
    )
    op.create_index('ix_tilik_observations_candidate_id', 'tilik_observations',
                    ['candidate_id'])

    op.create_table(
        'tilik_official_checks',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('tilik_id', sa.Integer(), nullable=True),
        sa.Column('candidate_id', sa.Integer(), nullable=True),
        sa.Column('url', sa.String(length=512), nullable=False, server_default=''),
        sa.Column('status_duplikasi_global', sa.String(length=32), nullable=False,
                  server_default='belum_diketahui'),
        sa.Column('status_verifikasi_resmi', sa.String(length=32), nullable=False,
                  server_default='belum_diketahui'),
        sa.Column('alasan', sa.Text(), nullable=False, server_default=''),
        sa.Column('sumber', sa.String(length=256), nullable=False, server_default=''),
        sa.Column('sumber_jenis', sa.String(length=16), nullable=False,
                  server_default='manual'),
        sa.Column('external_ref', sa.String(length=128), nullable=False,
                  server_default=''),
        sa.Column('data_mentah', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('diperiksa_at', sa.DateTime(), nullable=False),
        sa.Column('diimpor_oleh', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['tilik_id'], ['tilik_records.id']),
        sa.ForeignKeyConstraint(['candidate_id'], ['candidates.id']),
        sa.ForeignKeyConstraint(['diimpor_oleh'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_tilik_official_checks_tilik_id', 'tilik_official_checks',
                    ['tilik_id'])
    op.create_index('ix_tilik_official_checks_candidate_id', 'tilik_official_checks',
                    ['candidate_id'])
    op.create_index('ix_tilik_official_checks_diperiksa_at', 'tilik_official_checks',
                    ['diperiksa_at'])

    op.create_table(
        'tilik_submission_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('tilik_id', sa.Integer(), nullable=False),
        sa.Column('candidate_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('aksi', sa.String(length=24), nullable=False),
        sa.Column('status', sa.String(length=24), nullable=False, server_default='info'),
        sa.Column('idempotency_key', sa.String(length=64), nullable=True),
        sa.Column('catatan', sa.Text(), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['tilik_id'], ['tilik_records.id']),
        sa.ForeignKeyConstraint(['candidate_id'], ['candidates.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_tilik_submission_events_tilik_id', 'tilik_submission_events',
                    ['tilik_id'])
    op.create_index('ix_tilik_submission_events_candidate_id',
                    'tilik_submission_events', ['candidate_id'])
    op.create_index('ix_tilik_submission_events_status', 'tilik_submission_events',
                    ['status'])
    op.create_index('ix_tilik_submission_events_idempotency_key',
                    'tilik_submission_events', ['idempotency_key'], unique=True)
    op.create_index('ix_tilik_submission_events_created_at',
                    'tilik_submission_events', ['created_at'])
    op.create_index('uq_tilik_successful_send', 'tilik_submission_events',
                    ['candidate_id'], unique=True,
                    sqlite_where=sa.text("aksi = 'kirim' AND status = 'terkirim'"))


def downgrade() -> None:
    op.drop_index('uq_tilik_successful_send', table_name='tilik_submission_events')
    op.drop_table('tilik_submission_events')
    op.drop_table('tilik_official_checks')
    op.drop_table('tilik_observations')
    op.drop_table('tilik_records')