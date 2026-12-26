"""Add costo_delivery to sales_orders for WhatsApp Delivery invoicing on 001-020.

Revision ID: 20261226150000
Revises: 20261226130000
Create Date: 2026-12-26 15:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = "20261226150000"
down_revision = "20261226130000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sales_orders",
        sa.Column("costo_delivery", sa.Numeric(15, 0), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("sales_orders", "costo_delivery")
