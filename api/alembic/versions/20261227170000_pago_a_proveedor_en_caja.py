"""El pago a proveedor cargado en la caja apunta a la factura, para bajarle el saldo al autorizar (07-10, 09-10).

Revision ID: 20261227170000
Revises: 20261227160000
"""
from alembic import op

revision = "20261227170000"
down_revision = "20261227160000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.route_liquidation_items ADD COLUMN IF NOT EXISTS supplier_invoice_id uuid REFERENCES public.supplier_invoices(id)")


def downgrade() -> None:
    op.execute("ALTER TABLE public.route_liquidation_items DROP COLUMN IF EXISTS supplier_invoice_id")
