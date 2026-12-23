"""Owner-selected public analytics permissions and revocation state."""
from alembic import op
import sqlalchemy as sa

revision = '0015_public_sharing'
down_revision = '0014_api_keys'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('project_public_sharing',
        sa.Column('project_id', sa.String(36), sa.ForeignKey('projects.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('owner_id', sa.String(255), nullable=False),
        sa.Column('share_id', sa.String(36), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('permissions', sa.JSON(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False))


def downgrade():
    op.drop_table('project_public_sharing')
