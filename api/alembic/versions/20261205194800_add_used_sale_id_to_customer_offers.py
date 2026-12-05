"""Add used_sale_id to marketing_customer_offers

Revision ID: 20261205194800
Revises: 20261203131500
Create Date: 2026-12-05 19:48:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '20261205194800'
down_revision = '20261203131500'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("""
        ALTER TABLE marketing_customer_offers
        ADD COLUMN IF NOT EXISTS used_sale_id UUID NULL
    """))
    op.execute(sa.text("""
        CREATE INDEX IF NOT EXISTS ix_marketing_customer_offers_used_sale_id
        ON marketing_customer_offers (used_sale_id)
    """))


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS ix_marketing_customer_offers_used_sale_id"))
    op.execute(sa.text("ALTER TABLE marketing_customer_offers DROP COLUMN IF EXISTS used_sale_id"))
