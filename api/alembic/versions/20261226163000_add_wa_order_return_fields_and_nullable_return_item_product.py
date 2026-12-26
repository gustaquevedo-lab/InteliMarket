"""Add return_id and nota_credito_numero to sales_orders and allow nullable product_id on return_items.

Revision ID: 20261226163000
Revises: 20261226150000
Create Date: 2026-12-26 16:30:00
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261226163000"
down_revision = "20261226150000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_orders", sa.Column("return_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("sales_orders", sa.Column("nota_credito_numero", sa.String(40), nullable=True))
    op.alter_column(
        "return_items",
        "product_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )


def downgrade() -> None:
    op.drop_column("sales_orders", "nota_credito_numero")
    op.drop_column("sales_orders", "return_id")
