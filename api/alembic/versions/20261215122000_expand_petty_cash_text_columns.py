"""Expand free-text petty_cash and expenses columns to TEXT to prevent truncation errors.

Revision ID: 20261215122000
Revises: 20261215120000
Create Date: 2026-12-15 12:20:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261215122000"
down_revision = "20261215120000"
branch_labels = None
depends_on = None

_COLUMNS = [
    ("petty_cash_rendiciones", "comprobante_pago_ref", 100, True),
    ("expenses", "descripcion", 300, False),
    ("expenses", "proveedor", 100, True),
    ("expenses", "numero_factura", 50, True),
    ("expenses", "categoria_activo", 100, True),
    ("expenses", "employee_nombre", 150, True),
    ("expense_disbursements", "numero_comprobante", 100, True),
]


def upgrade() -> None:
    for table, col, old_len, nullable in _COLUMNS:
        op.alter_column(
            table,
            col,
            existing_type=sa.String(length=old_len),
            type_=sa.Text(),
            existing_nullable=nullable,
        )


def downgrade() -> None:
    for table, col, old_len, nullable in _COLUMNS:
        op.alter_column(
            table,
            col,
            existing_type=sa.Text(),
            type_=sa.String(length=old_len),
            existing_nullable=nullable,
            postgresql_using=f"LEFT({col}, {old_len})",
        )
