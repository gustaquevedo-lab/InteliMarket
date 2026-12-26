"""Add billing_mode, billing_ruc, and billing_razon_social to sales_orders.

Revision ID: 20261226173000
Revises: 20261226163000
Create Date: 2026-12-26 17:30:00
"""

from alembic import op
import sqlalchemy as sa


revision = "20261226173000"
down_revision = "20261226163000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_orders", sa.Column("billing_mode", sa.String(30), nullable=True))
    op.add_column("sales_orders", sa.Column("billing_ruc", sa.String(40), nullable=True))
    op.add_column("sales_orders", sa.Column("billing_razon_social", sa.String(200), nullable=True))


def downgrade() -> None:
    op.drop_column("sales_orders", "billing_razon_social")
    op.drop_column("sales_orders", "billing_ruc")
    op.drop_column("sales_orders", "billing_mode")
