"""P0/P1 hardening: lease job, integritas bukti, klaim laporan, status per item

Revision ID: 0002_p0_p1_hardening
Revisi sebelumnya: 9102b9a97943
"""
from alembic import op
import sqlalchemy as sa


revision = '0002_p0_p1_hardening'
down_revision = '9102b9a97943'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ST-008: lease/heartbeat job
    op.add_column('jobs', sa.Column('lease_owner', sa.String(length=64), nullable=True))
    op.add_column('jobs', sa.Column('lease_until', sa.DateTime(), nullable=True))
    op.add_column('jobs', sa.Column('heartbeat_at', sa.DateTime(), nullable=True))
    op.create_index('ix_jobs_lease_owner', 'jobs', ['lease_owner'])
    op.create_index('ix_jobs_lease_until', 'jobs', ['lease_until'])

    # ST-004: versi investigasi + status integritas bukti
    op.add_column('evidence', sa.Column('pipeline_version', sa.Integer(),
                                        nullable=False, server_default='1'))
    op.add_column('evidence', sa.Column('integrity_status', sa.String(length=24),
                                        nullable=False, server_default='belum_diperiksa'))
    op.add_column('evidence', sa.Column('integrity_checked_at', sa.DateTime(),
                                        nullable=True))

    op.create_table(
        'evidence_checks',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('evidence_id', sa.Integer(), nullable=False),
        sa.Column('candidate_id', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('hash_expected', sa.String(length=64), nullable=False),
        sa.Column('hash_actual', sa.String(length=64), nullable=False),
        sa.Column('checked_by', sa.Integer(), nullable=True),
        sa.Column('catatan', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['evidence_id'], ['evidence.id']),
        sa.ForeignKeyConstraint(['candidate_id'], ['candidates.id']),
        sa.ForeignKeyConstraint(['checked_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_evidence_checks_evidence_id', 'evidence_checks', ['evidence_id'])
    op.create_index('ix_evidence_checks_candidate_id', 'evidence_checks', ['candidate_id'])
    op.create_index('ix_evidence_checks_created_at', 'evidence_checks', ['created_at'])

    # ST-005: klaim laporan + status resmi per item + constraint satu laporan aktif
    op.add_column('reports', sa.Column('claimed_by', sa.Integer(), nullable=True))
    op.add_column('reports', sa.Column('claimed_until', sa.DateTime(), nullable=True))
    op.add_column('report_items', sa.Column('active_claim', sa.Boolean(),
                                            nullable=False, server_default='1'))
    op.add_column('report_items', sa.Column('status_resmi', sa.String(length=32),
                                            nullable=True))
    op.add_column('report_items', sa.Column('alasan_resmi', sa.Text(), nullable=True))
    op.create_index('ix_report_items_active_claim', 'report_items', ['active_claim'])
    op.create_index('uq_report_item_active_candidate', 'report_items',
                    ['candidate_id'], unique=True,
                    sqlite_where=sa.text('active_claim = 1'))


def downgrade() -> None:
    op.drop_index('uq_report_item_active_candidate', table_name='report_items')
    op.drop_index('ix_report_items_active_claim', table_name='report_items')
    op.drop_column('report_items', 'alasan_resmi')
    op.drop_column('report_items', 'status_resmi')
    op.drop_column('report_items', 'active_claim')
    op.drop_constraint('fk_reports_claimed_by_users', 'reports', type_='foreignkey')
    op.drop_column('reports', 'claimed_until')
    op.drop_column('reports', 'claimed_by')

    op.drop_index('ix_evidence_checks_created_at', table_name='evidence_checks')
    op.drop_index('ix_evidence_checks_candidate_id', table_name='evidence_checks')
    op.drop_index('ix_evidence_checks_evidence_id', table_name='evidence_checks')
    op.drop_table('evidence_checks')
    op.drop_column('evidence', 'integrity_checked_at')
    op.drop_column('evidence', 'integrity_status')
    op.drop_column('evidence', 'pipeline_version')

    op.drop_index('ix_jobs_lease_until', table_name='jobs')
    op.drop_index('ix_jobs_lease_owner', table_name='jobs')
    op.drop_column('jobs', 'heartbeat_at')
    op.drop_column('jobs', 'lease_until')
    op.drop_column('jobs', 'lease_owner')
