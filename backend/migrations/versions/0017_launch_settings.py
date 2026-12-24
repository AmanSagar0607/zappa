"""Persistent owner-controlled public waitlist mode."""
from alembic import op
import sqlalchemy as sa

revision = '0017_launch_settings'
down_revision = '0016_admin_profiles'
branch_labels = None
depends_on = None


def upgrade():
    table = op.create_table('platform_launch_settings',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('waitlist_enabled', sa.Boolean(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
    op.bulk_insert(table, [{'id': 'public', 'waitlist_enabled': True}])


def downgrade():
    op.drop_table('platform_launch_settings')
