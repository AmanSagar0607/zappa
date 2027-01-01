"""Tables shared by the email-flow migration and isolated integration tests."""
import sqlalchemy as sa

metadata = sa.MetaData()
sa.Table('waitlist_signups', metadata, sa.Column('email', sa.String(254), primary_key=True))
members = sa.Table('waitlist_members', metadata,
    sa.Column('position', sa.BigInteger().with_variant(sa.Integer, 'sqlite'), primary_key=True, autoincrement=True),
    sa.Column('email', sa.String(254), sa.ForeignKey('waitlist_signups.email'), nullable=False, unique=True),
    sa.Column('manage_token', sa.String(64), nullable=False, unique=True),
    sa.Column('invite_token', sa.String(64), unique=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('invited_at', sa.DateTime(timezone=True)),
    sa.Column('unsubscribed_at', sa.DateTime(timezone=True)))
campaigns = sa.Table('email_campaigns', metadata,
    sa.Column('id', sa.String(36), primary_key=True),
    sa.Column('kind', sa.String(32), nullable=False),
    sa.Column('status', sa.String(16), nullable=False),
    sa.Column('recipient_count', sa.Integer, nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False))
deliveries = sa.Table('email_flow_outbox', metadata,
    sa.Column('id', sa.String(36), primary_key=True),
    sa.Column('email', sa.String(254), nullable=False),
    sa.Column('member_email', sa.String(254), sa.ForeignKey('waitlist_members.email')),
    sa.Column('campaign_id', sa.String(36), sa.ForeignKey('email_campaigns.id')),
    sa.Column('kind', sa.String(32), nullable=False),
    sa.Column('event_key', sa.String(160), nullable=False),
    sa.Column('payload', sa.Text, nullable=False),
    sa.Column('status', sa.String(16), nullable=False),
    sa.Column('attempts', sa.Integer, nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('first_attempt_at', sa.DateTime(timezone=True)),
    sa.Column('sent_at', sa.DateTime(timezone=True)),
    sa.Column('resend_message_id', sa.String(128)),
    sa.Column('last_error', sa.String(48)),
    sa.UniqueConstraint('email', 'event_key', name='uq_email_flow_event'))
sa.Index('ix_email_flow_due', deliveries.c.status, deliveries.c.next_attempt_at)
support = sa.Table('support_enquiries', metadata,
    sa.Column('id', sa.String(36), primary_key=True),
    sa.Column('email', sa.String(254), nullable=False),
    sa.Column('subject', sa.String(120), nullable=False),
    sa.Column('message', sa.Text, nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
receipts = sa.Table('email_webhook_receipts', metadata,
    sa.Column('id', sa.String(160), primary_key=True),
    sa.Column('kind', sa.String(64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
FLOW_TABLES = (members, campaigns, deliveries, support, receipts)
