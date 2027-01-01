"""Consent-aware email campaigns, real waitlist positions and support forwarding."""
from alembic import op
import sqlalchemy as sa
from email_flow_schema import FLOW_TABLES

revision = '0019_email_flows'
down_revision = '0018_waitlist_email'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('waitlist_email_outbox',sa.Column('payload',sa.Text))
    for table in FLOW_TABLES:
        table.create(bind=op.get_bind(), checkfirst=False)
    # Backfill metadata only, ordered by actual recorded signup time. No mail is
    # queued by this migration. UUID randomness is provided by PostgreSQL.
    op.execute(sa.text('''INSERT INTO waitlist_members(email,manage_token,created_at)
        SELECT email,replace(gen_random_uuid()::text,'-','') || replace(gen_random_uuid()::text,'-',''),consented_at
        FROM waitlist_signups ORDER BY consented_at,email'''))


def downgrade():
    for table in reversed(FLOW_TABLES):
        table.drop(bind=op.get_bind(), checkfirst=False)
    op.drop_column('waitlist_email_outbox','payload')
