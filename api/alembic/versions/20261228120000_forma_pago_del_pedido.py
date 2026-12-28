"""Con qué va a pagar el cliente el pedido: efectivo, cheque al día, factura firmada o cheque a plazo.

Revision ID: 20261228120000
Revises: 20261228110000
"""
from alembic import op

revision = "20261228120000"
down_revision = "20261228110000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.sales_orders ADD COLUMN IF NOT EXISTS forma_pago varchar(20)")


def downgrade() -> None:
    op.execute("ALTER TABLE public.sales_orders DROP COLUMN IF EXISTS forma_pago")
