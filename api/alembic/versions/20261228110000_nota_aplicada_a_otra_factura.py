"""Nota de crédito que baja la deuda de otra factura del cliente en la caja que la rinde.

Revision ID: 20261228110000
Revises: 20261228100000
"""
from alembic import op

revision = "20261228110000"
down_revision = "20261228100000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.returns ADD COLUMN IF NOT EXISTS aplicar_a_sale_id uuid")


def downgrade() -> None:
    op.execute("ALTER TABLE public.returns DROP COLUMN IF EXISTS aplicar_a_sale_id")
