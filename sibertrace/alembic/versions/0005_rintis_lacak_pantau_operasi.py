"""Rintis, Lacak, Pantau, Jaring, dan pusat operasi.

Revision ID: 0005_rintis_lacak_pantau_operasi
Revisi sebelumnya: 0004_tilik
"""
from alembic import op
import sqlalchemy as sa

revision = '0005_rintis_lacak_pantau_operasi'
down_revision = '0004_tilik'
branch_labels = None
depends_on = None

def _timestamps():
    return [
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
    ]

def upgrade() -> None:
    op.create_table(
        'rintis_runs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('adapter', sa.String(length=32), nullable=False),
        sa.Column('mode', sa.String(length=16), nullable=False, server_default='simulasi'),
        sa.Column('status', sa.String(length=16), nullable=False, server_default='berjalan'),
        sa.Column('params', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('cursor', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('total', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('diterima', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('ditolak', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('duplikat', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('candidate_ids', sa.Text(), nullable=False, server_default='[]'),
        sa.Column('checkpoint', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('started_at', sa.DateTime(), nullable=False),
        sa.Column('finished_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_rintis_runs_adapter', 'rintis_runs', ['adapter'])
    op.create_index('ix_rintis_runs_status', 'rintis_runs', ['status'])
    op.create_index('ix_rintis_runs_started_at', 'rintis_runs', ['started_at'])

    op.create_table(
        'rintis_domains',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('host', sa.String(length=255), nullable=False),
        sa.Column('registrable', sa.String(length=255), nullable=False, server_default=''),
        sa.Column('tld', sa.String(length=32), nullable=False, server_default=''),
        sa.Column('registration_date', sa.String(length=10), nullable=True),
        sa.Column('first_seen', sa.DateTime(), nullable=False),
        sa.Column('last_seen', sa.DateTime(), nullable=False),
        sa.Column('status', sa.String(length=24), nullable=False, server_default='baru'),
        sa.Column('candidate_id', sa.Integer(), nullable=True),
        sa.Column('provenance_source', sa.String(length=128), nullable=False, server_default=''),
        sa.Column('provenance_ref', sa.String(length=512), nullable=False, server_default=''),
        sa.Column('provenance_license', sa.String(length=256), nullable=False, server_default=''),
        sa.Column('last_run_id', sa.Integer(), nullable=True),
        sa.Column('catatan', sa.Text(), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['candidate_id'], ['candidates.id']),
        sa.ForeignKeyConstraint(['last_run_id'], ['rintis_runs.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_rintis_domains_host', 'rintis_domains', ['host'], unique=True)
    op.create_index('ix_rintis_domains_registrable', 'rintis_domains', ['registrable'])
    op.create_index('ix_rintis_domains_first_seen', 'rintis_domains', ['first_seen'])
    op.create_index('ix_rintis_domains_status', 'rintis_domains', ['status'])
    op.create_index('ix_rintis_domains_candidate_id', 'rintis_domains', ['candidate_id'])

    op.create_table(
        'rintis_checks',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('run_id', sa.Integer(), nullable=False),
        sa.Column('domain_id', sa.Integer(), nullable=True),
        sa.Column('host', sa.String(length=255), nullable=False),
        sa.Column('status', sa.String(length=24), nullable=False),
        sa.Column('reason', sa.String(length=512), nullable=False, server_default=''),
        sa.Column('registration_date', sa.String(length=10), nullable=True),
        sa.Column('provenance_source', sa.String(length=128), nullable=False, server_default=''),
        sa.Column('provenance_ref', sa.String(length=512), nullable=False, server_default=''),
        sa.Column('raw', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('observed_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['run_id'], ['rintis_runs.id']),
        sa.ForeignKeyConstraint(['domain_id'], ['rintis_domains.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_rintis_checks_run_id', 'rintis_checks', ['run_id'])
    op.create_index('ix_rintis_checks_domain_id', 'rintis_checks', ['domain_id'])
    op.create_index('ix_rintis_checks_host', 'rintis_checks', ['host'])
    op.create_index('ix_rintis_checks_status', 'rintis_checks', ['status'])
    op.create_index('ix_rintis_checks_observed_at', 'rintis_checks', ['observed_at'])

    op.create_table(
        'lacak_relations',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('candidate_id', sa.Integer(), nullable=False),
        sa.Column('blocked_candidate_id', sa.Integer(), nullable=False),
        sa.Column('verdict', sa.String(length=24), nullable=False,
                  server_default='tidak_terkait'),
        sa.Column('relationship_score', sa.Float(), nullable=False, server_default='0'),
        sa.Column('risk_score', sa.Float(), nullable=False, server_default='0'),
        sa.Column('evidence_score', sa.Float(), nullable=False, server_default='0'),
        sa.Column('signal_groups', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('signals', sa.Text(), nullable=False, server_default='[]'),
        sa.Column('explanation', sa.Text(), nullable=False, server_default='[]'),
        sa.Column('review_status', sa.String(length=24), nullable=False,
                  server_default='belum_direview'),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['candidate_id'], ['candidates.id']),
        sa.ForeignKeyConstraint(['blocked_candidate_id'], ['candidates.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('candidate_id', 'blocked_candidate_id', name='uq_lacak_pair'),
    )
    op.create_index('ix_lacak_relations_candidate_id', 'lacak_relations', ['candidate_id'])
    op.create_index('ix_lacak_relations_blocked_candidate_id', 'lacak_relations',
                    ['blocked_candidate_id'])
    op.create_index('ix_lacak_relations_verdict', 'lacak_relations', ['verdict'])
    op.create_index('ix_lacak_relations_created_at', 'lacak_relations', ['created_at'])

    op.create_table(
        'lacak_evidence',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('relation_id', sa.Integer(), nullable=False),
        sa.Column('jenis', sa.String(length=32), nullable=False),
        sa.Column('rujukan', sa.String(length=512), nullable=False, server_default=''),
        sa.Column('detail', sa.Text(), nullable=False, server_default=''),
        sa.Column('hash_sha256', sa.String(length=64), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['relation_id'], ['lacak_relations.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_lacak_evidence_relation_id', 'lacak_evidence', ['relation_id'])

    op.create_table(
        'pantau_cases',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('judul', sa.String(length=256), nullable=False),
        sa.Column('deskripsi', sa.Text(), nullable=False, server_default=''),
        sa.Column('status', sa.String(length=16), nullable=False, server_default='terbuka'),
        sa.Column('prioritas', sa.Integer(), nullable=False, server_default='2'),
        sa.Column('owner_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('archived_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['owner_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_pantau_cases_status', 'pantau_cases', ['status'])

    op.create_table(
        'pantau_watches',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('case_id', sa.Integer(), nullable=True),
        sa.Column('candidate_id', sa.Integer(), nullable=True),
        sa.Column('host', sa.String(length=255), nullable=False, server_default=''),
        sa.Column('target_type', sa.String(length=16), nullable=False,
                  server_default='kandidat'),
        sa.Column('alasan', sa.Text(), nullable=False, server_default=''),
        sa.Column('status', sa.String(length=16), nullable=False, server_default='aktif'),
        sa.Column('interval_hours', sa.Integer(), nullable=False, server_default='24'),
        sa.Column('next_check_at', sa.DateTime(), nullable=True),
        sa.Column('last_check_at', sa.DateTime(), nullable=True),
        sa.Column('official_block_status', sa.String(length=24), nullable=False,
                  server_default='belum_diketahui'),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['case_id'], ['pantau_cases.id']),
        sa.ForeignKeyConstraint(['candidate_id'], ['candidates.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('candidate_id', 'case_id', name='uq_pantau_watch_target'),
    )
    op.create_index('ix_pantau_watches_case_id', 'pantau_watches', ['case_id'])
    op.create_index('ix_pantau_watches_candidate_id', 'pantau_watches', ['candidate_id'])
    op.create_index('ix_pantau_watches_host', 'pantau_watches', ['host'])
    op.create_index('ix_pantau_watches_status', 'pantau_watches', ['status'])
    op.create_index('ix_pantau_watches_next_check_at', 'pantau_watches', ['next_check_at'])

    op.create_table(
        'pantau_checks',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('watch_id', sa.Integer(), nullable=False),
        sa.Column('checked_at', sa.DateTime(), nullable=False),
        sa.Column('mode', sa.String(length=16), nullable=False, server_default='simulasi'),
        sa.Column('status', sa.String(length=24), nullable=False, server_default='selesai'),
        sa.Column('official_block_status', sa.String(length=24), nullable=False,
                  server_default='belum_diketahui'),
        sa.Column('result', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('next_check_at', sa.DateTime(), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['watch_id'], ['pantau_watches.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_pantau_checks_watch_id', 'pantau_checks', ['watch_id'])
    op.create_index('ix_pantau_checks_checked_at', 'pantau_checks', ['checked_at'])
    op.create_index('ix_pantau_checks_status', 'pantau_checks', ['status'])

    op.create_table(
        'pantau_notifications',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('case_id', sa.Integer(), nullable=True),
        sa.Column('watch_id', sa.Integer(), nullable=True),
        sa.Column('level', sa.String(length=16), nullable=False, server_default='info'),
        sa.Column('judul', sa.String(length=256), nullable=False, server_default=''),
        sa.Column('pesan', sa.Text(), nullable=False, server_default=''),
        sa.Column('status', sa.String(length=16), nullable=False, server_default='baru'),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['case_id'], ['pantau_cases.id']),
        sa.ForeignKeyConstraint(['watch_id'], ['pantau_watches.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_pantau_notifications_case_id', 'pantau_notifications', ['case_id'])
    op.create_index('ix_pantau_notifications_watch_id', 'pantau_notifications',
                    ['watch_id'])
    op.create_index('ix_pantau_notifications_status', 'pantau_notifications', ['status'])
    op.create_index('ix_pantau_notifications_created_at', 'pantau_notifications',
                    ['created_at'])

    op.create_table(
        'operation_runs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('nama', sa.String(length=128), nullable=False),
        sa.Column('profile', sa.String(length=16), nullable=False, server_default='simulasi'),
        sa.Column('mode', sa.String(length=16), nullable=False, server_default='simulasi'),
        sa.Column('status', sa.String(length=16), nullable=False, server_default='draf'),
        sa.Column('current_stage', sa.String(length=24), nullable=False, server_default=''),
        sa.Column('config', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('limits', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('checkpoint', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('stats', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('started_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('finished_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_operation_runs_status', 'operation_runs', ['status'])

    op.create_table(
        'operation_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('operation_id', sa.Integer(), nullable=False),
        sa.Column('stage', sa.String(length=24), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False, server_default='info'),
        sa.Column('detail', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['operation_id'], ['operation_runs.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_operation_events_operation_id', 'operation_events',
                    ['operation_id'])
    op.create_index('ix_operation_events_stage', 'operation_events', ['stage'])
    op.create_index('ix_operation_events_created_at', 'operation_events', ['created_at'])

def downgrade() -> None:
    op.drop_table('operation_events')
    op.drop_table('operation_runs')
    op.drop_table('pantau_notifications')
    op.drop_table('pantau_checks')
    op.drop_table('pantau_watches')
    op.drop_table('pantau_cases')
    op.drop_table('lacak_evidence')
    op.drop_table('lacak_relations')
    op.drop_table('rintis_checks')
    op.drop_table('rintis_domains')
    op.drop_table('rintis_runs')
