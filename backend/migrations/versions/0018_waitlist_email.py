"""Durable waitlist confirmation outbox (new signups only)."""
from alembic import op
import sqlalchemy as sa

revision = '0018_waitlist_email'
down_revision = '0017_launch_settings'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('waitlist_email_outbox',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('email', sa.String(254), sa.ForeignKey('waitlist_signups.email'), nullable=False, unique=True),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('first_attempt_at', sa.DateTime(timezone=True)),
        sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('sent_at', sa.DateTime(timezone=True)),
        sa.Column('resend_message_id', sa.String(128)),
        sa.Column('last_error', sa.String(48)))
    op.create_index('ix_waitlist_email_pending', 'waitlist_email_outbox', ['status', 'next_attempt_at'])


def downgrade():
    op.drop_index('ix_waitlist_email_pending', table_name='waitlist_email_outbox')
    op.drop_table('waitlist_email_outbox')
