"""Add numero_factura and timbrado_numero to sales for legacy Nemuha invoice lookup.

Revision ID: 20261216090000
Revises: 20261215184500
Create Date: 2026-12-16 09:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = "20261216090000"
down_revision = "20261215184500"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales", sa.Column("numero_factura", sa.String(length=25), nullable=True))
    op.add_column("sales", sa.Column("timbrado_numero", sa.String(length=20), nullable=True))
    op.create_index("ix_sales_numero_factura", "sales", ["numero_factura"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_sales_numero_factura", table_name="sales")
    op.drop_column("sales", "timbrado_numero")
    op.drop_column("sales", "numero_factura")
