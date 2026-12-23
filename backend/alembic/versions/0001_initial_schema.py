"""initial schema"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'users',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('email', sa.Text(), nullable=False),
        sa.Column('password_hash', sa.Text(), nullable=False),
        sa.Column('full_name', sa.Text(), nullable=True),
        sa.Column('role', sa.Text(), server_default='user', nullable=False),
        sa.Column('personal_cps_override', sa.Integer(), nullable=True),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("role IN ('user', 'admin')", name='ck_users_role'),
        sa.CheckConstraint('email = lower(email)', name='ck_users_email_normalized'),
        sa.CheckConstraint('personal_cps_override >= 0', name='ck_users_cps'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('email')
    )
    op.create_table(
        'app_settings',
        sa.Column('key', sa.Text(), nullable=False),
        sa.Column('value', sa.Text(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_by', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ),
        sa.PrimaryKeyConstraint('key')
    )
    op.create_table(
        'batches',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('source', sa.Text(), nullable=False),
        sa.Column('file_name', sa.Text(), nullable=True),
        sa.Column('total_rows', sa.Integer(), nullable=False),
        sa.Column('valid_rows', sa.Integer(), nullable=False),
        sa.Column('invalid_rows', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("source IN ('single', 'csv')", name='ck_batches_source'),
        sa.CheckConstraint('valid_rows >= 0 AND invalid_rows >= 0 AND total_rows = valid_rows + invalid_rows', name='ck_batches_counts'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_batches_user_created', 'batches', ['user_id', 'created_at', 'id'], unique=False)
    op.create_table(
        'call_requests',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('batch_id', sa.Integer(), nullable=False),
        sa.Column('phone_number', sa.Text(), nullable=False),
        sa.Column('original_input', sa.Text(), nullable=True),
        sa.Column('status', sa.Text(), server_default='queued', nullable=False),
        sa.Column('invalid_reason', sa.Text(), nullable=True),
        sa.Column('provider_call_id', sa.Text(), nullable=True),
        sa.Column('idempotency_key', sa.Text(), nullable=False),
        sa.Column('attempt_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('queued_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('claimed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('dispatched_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('answered_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('duration_seconds', sa.Integer(), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("status IN ('invalid', 'queued', 'dispatching', 'initiated', 'ringing', 'in_progress', 'completed', 'failed', 'busy', 'no_answer', 'canceled', 'unverified')", name='ck_calls_status'),
        sa.CheckConstraint('attempt_count >= 0 AND (duration_seconds IS NULL OR duration_seconds >= 0)', name='ck_calls_counts'),
        sa.ForeignKeyConstraint(['batch_id'], ['batches.id'], ),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('idempotency_key'),
        sa.UniqueConstraint('provider_call_id')
    )
    op.create_index('ix_calls_batch_status', 'call_requests', ['batch_id', 'status', 'id'], unique=False)
    op.create_index('ix_calls_dispatched', 'call_requests', ['dispatched_at'], unique=False)
    op.create_index('ix_calls_status', 'call_requests', ['status'], unique=False)
    op.create_index('ix_calls_status_user_id', 'call_requests', ['status', 'user_id', 'id'], unique=False)
    op.create_index('ix_calls_user_queued', 'call_requests', ['user_id', 'queued_at', 'id'], unique=False)
    op.create_table(
        'call_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('call_request_id', sa.Integer(), nullable=True),
        sa.Column('provider_call_id', sa.Text(), nullable=True),
        sa.Column('source', sa.Text(), nullable=False),
        sa.Column('event_type', sa.Text(), nullable=False),
        sa.Column('provider_status', sa.Text(), nullable=True),
        sa.Column('mapped_status', sa.Text(), nullable=True),
        sa.Column('provider_event_id', sa.Text(), nullable=True),
        sa.Column('raw_payload', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('received_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['call_request_id'], ['call_requests.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_events_call_received', 'call_events', ['call_request_id', 'received_at', 'id'], unique=False)
    op.create_index('ix_events_orphan', 'call_events', ['provider_call_id'], unique=False, postgresql_where=sa.text('call_request_id IS NULL'))
    op.create_index('uq_events_call_status_second', 'call_events', ['call_request_id', 'provider_status', sa.literal_column("date_trunc('second', timezone('UTC', received_at))")], unique=True, postgresql_where=sa.text('provider_event_id IS NULL'))
    op.create_index('uq_events_provider_event', 'call_events', ['provider_call_id', 'provider_event_id'], unique=True, postgresql_where=sa.text('provider_event_id IS NOT NULL'))
    op.bulk_insert(
        sa.table("app_settings", sa.column("key", sa.Text()), sa.column("value", sa.Text())),
        [
            {"key": "global_cps", "value": "5"},
            {"key": "personal_cps", "value": "2"},
            {"key": "global_concurrency", "value": "10"},
            {"key": "scheduler_enabled", "value": "true"},
            {"key": "provider_mode", "value": "mock"},
            {"key": "mock_min_duration_seconds", "value": "20"},
            {"key": "mock_max_duration_seconds", "value": "300"},
            {"key": "mock_failure_rate_percent", "value": "10"},
            {"key": "stale_call_timeout_seconds", "value": "900"},
            {"key": "dispatch_claim_timeout_seconds", "value": "60"},
        ],
    )


def downgrade() -> None:
    op.drop_table('call_events')
    op.drop_table('call_requests')
    op.drop_table('batches')
    op.drop_table('app_settings')
    op.drop_table('users')

