"""Clerk directory mirror and sync bookkeeping for read-only platform administration."""
from alembic import op
import sqlalchemy as sa

revision = '0016_admin_profiles'
down_revision = '0015_public_sharing'
branch_labels = None
depends_on = None


def upgrade():
    for column in (
        sa.Column('full_name', sa.String(255), nullable=True),
        sa.Column('email', sa.String(320), nullable=True),
        sa.Column('signup_method', sa.String(64), nullable=True),
        sa.Column('available_methods', sa.JSON(), nullable=True),
        sa.Column('signup_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_sign_in_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_app_activity_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('clerk_updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('synced_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('sync_seen_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('source_event_ms', sa.BigInteger(), nullable=True),
    ):
        op.add_column('clerk_profiles', column)
    op.create_index('clerk_profiles_signup_at', 'clerk_profiles', ['signup_at'])
    op.create_index('clerk_profiles_app_activity', 'clerk_profiles', ['last_app_activity_at'])
    op.create_table('admin_identity_sync',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('status', sa.String(24), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_synced_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('clerk_total', sa.BigInteger(), nullable=True),
        sa.Column('error', sa.String(255), nullable=True))
    op.create_table('clerk_webhook_receipts',
        sa.Column('event_id', sa.String(255), primary_key=True),
        sa.Column('received_at', sa.DateTime(timezone=True), nullable=False))


def downgrade():
    op.drop_table('clerk_webhook_receipts')
    op.drop_table('admin_identity_sync')
    op.drop_index('clerk_profiles_app_activity', table_name='clerk_profiles')
    op.drop_index('clerk_profiles_signup_at', table_name='clerk_profiles')
    for column in ('source_event_ms', 'sync_seen_at', 'synced_at', 'clerk_updated_at',
                   'last_app_activity_at', 'last_sign_in_at', 'signup_at',
                   'available_methods', 'signup_method', 'email', 'full_name'):
        op.drop_column('clerk_profiles', column)
