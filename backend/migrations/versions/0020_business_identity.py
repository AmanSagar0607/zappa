"""Centrally managed public business identity; no invented mailing address."""
from alembic import op
import sqlalchemy as sa
revision='0020_business_identity'
down_revision='0019_email_flows'
branch_labels=None
depends_on=None

def upgrade():
    table=op.create_table('platform_business_settings',sa.Column('id',sa.String(20),primary_key=True),
        sa.Column('brand_name',sa.String(100),nullable=False),sa.Column('legal_operator',sa.String(200),nullable=False),
        sa.Column('postal_address',sa.Text,nullable=False),sa.Column('privacy_email',sa.String(254),nullable=False),sa.Column('support_email',sa.String(254),nullable=False))
    op.bulk_insert(table,[{'id':'public','brand_name':'Zappa','legal_operator':'Aman Sagar','postal_address':'','privacy_email':'hello@zappa.in','support_email':'support@zappa.in'}])

def downgrade():
    op.drop_table('platform_business_settings')
