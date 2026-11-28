"""Katalog penyedia AI (Nalar): kolom provider + tabel model.

Revision ID: 0003_ai_provider_catalog
Revisi sebelumnya: 0002_p0_p1_hardening
"""
from alembic import op
import sqlalchemy as sa

revision = '0003_ai_provider_catalog'
down_revision = '0002_p0_p1_hardening'
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = [
        sa.Column('koneksi', sa.String(length=16), nullable=False, server_default='openai'),
        sa.Column('auth_mode', sa.String(length=16), nullable=False, server_default='bearer'),
        sa.Column('api_key_enc', sa.Text(), nullable=False, server_default=''),
        sa.Column('api_key_env', sa.String(length=64), nullable=False, server_default=''),
        sa.Column('key_fingerprint', sa.String(length=64), nullable=False, server_default=''),
        sa.Column('timeout_s', sa.Float(), nullable=False, server_default='30.0'),
        sa.Column('max_concurrency', sa.Integer(), nullable=False, server_default='2'),
        sa.Column('max_input_tokens', sa.Integer(), nullable=False, server_default='4000'),
        sa.Column('max_output_tokens', sa.Integer(), nullable=False, server_default='256'),
        sa.Column('budget_daily_tokens', sa.Integer(), nullable=False, server_default='200000'),
        sa.Column('budget_monthly_tokens', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_test_at', sa.DateTime(), nullable=True),
        sa.Column('last_test_status', sa.String(length=24), nullable=False, server_default='belum'),
        sa.Column('last_test_latency_ms', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
    ]
    for col in cols:
        op.add_column('ai_providers', col)

    op.create_table(
        'ai_models',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('provider_id', sa.Integer(), nullable=False),
        sa.Column('model_id', sa.String(length=128), nullable=False),
        sa.Column('display_name', sa.String(length=128), nullable=False, server_default=''),
        sa.Column('capabilities', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('context_window', sa.Integer(), nullable=True),
        sa.Column('input_price', sa.Float(), nullable=True),
        sa.Column('output_price', sa.Float(), nullable=True),
        sa.Column('available', sa.Boolean(), nullable=False, server_default='1'),
        sa.Column('source', sa.String(length=16), nullable=False, server_default='discovery'),
        sa.Column('synced_at', sa.DateTime(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['provider_id'], ['ai_providers.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('provider_id', 'model_id', name='uq_ai_model_provider_model'),
    )
    op.create_index('ix_ai_models_provider_id', 'ai_models', ['provider_id'])

    # Baris provider bawaan mengikuti adapter yang benar tanpa menebak endpoint baru.
    op.execute("UPDATE ai_providers SET koneksi='offline', auth_mode='none' WHERE slug='echo'")
    op.execute("UPDATE ai_providers SET koneksi='lokal', auth_mode='none' WHERE slug='ollama'")
    op.execute("UPDATE ai_providers SET koneksi='openai', auth_mode='env', "
               "api_key_env=CASE WHEN api_key_env='' THEN 'DEEPSEEK_API_KEY' ELSE api_key_env END "
               "WHERE slug='deepseek'")


def downgrade() -> None:
    op.drop_index('ix_ai_models_provider_id', table_name='ai_models')
    op.drop_table('ai_models')
    for name in ('deleted_at', 'last_test_latency_ms', 'last_test_status', 'last_test_at',
                 'budget_monthly_tokens', 'budget_daily_tokens', 'max_output_tokens',
                 'max_input_tokens', 'max_concurrency', 'timeout_s', 'key_fingerprint',
                 'api_key_env', 'api_key_enc', 'auth_mode', 'koneksi'):
        op.drop_column('ai_providers', name)
