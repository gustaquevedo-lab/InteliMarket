"""Precio especial por cliente: porcentaje sobre el precio de su lista, por producto, linea o proveedor (01-05, precioalt).

Revision ID: 20261227140000
Revises: 20261227130000
"""
from alembic import op

revision = "20261227140000"
down_revision = "20261227130000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.customer_price_rules (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id uuid NOT NULL,
            customer_id uuid NOT NULL REFERENCES public.customers(id) ON DELETE CASCADE,
            product_id uuid REFERENCES public.products(id) ON DELETE CASCADE,
            linea_id uuid REFERENCES public.product_lines(id) ON DELETE CASCADE,
            supplier_id uuid REFERENCES public.suppliers(id) ON DELETE CASCADE,
            porcentaje numeric(6,2) NOT NULL CHECK (porcentaje <> 0 AND porcentaje > -100),
            created_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_customer_price_rules_alcance CHECK (num_nonnulls(product_id, linea_id, supplier_id) = 1)
        )""")
    op.execute("""CREATE UNIQUE INDEX IF NOT EXISTS ux_customer_price_rules_alcance ON public.customer_price_rules
                  (company_id, customer_id, COALESCE(product_id, linea_id, supplier_id))""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.customer_price_rules")
