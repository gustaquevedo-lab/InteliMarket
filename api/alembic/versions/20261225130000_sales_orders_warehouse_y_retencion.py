"""sales_orders: warehouse_id, client_op_id, retencion_motivo/detalle; items: descuento_unitario, actividad_id, costo_unitario

Reglas 01-01, 01-02, 01-18, 01-26.

Revision ID: 20261225130000
Revises: 20261225120000
Create Date: 2026-12-25 22:30:00.000000

"""
from alembic import op

revision = "20261225130000"
down_revision = "20261225120000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE sales_orders
            ADD COLUMN IF NOT EXISTS warehouse_id UUID,
            ADD COLUMN IF NOT EXISTS client_op_id VARCHAR(100),
            ADD COLUMN IF NOT EXISTS retencion_motivo VARCHAR(100),
            ADD COLUMN IF NOT EXISTS retencion_detalle JSONB
    """)
    op.execute("""
        ALTER TABLE sales_order_items
            ADD COLUMN IF NOT EXISTS descuento_unitario NUMERIC(15, 0) NOT NULL DEFAULT 0,
            ADD COLUMN IF NOT EXISTS actividad_id UUID,
            ADD COLUMN IF NOT EXISTS costo_unitario NUMERIC(15, 0)
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE sales_order_items
            DROP COLUMN IF EXISTS costo_unitario,
            DROP COLUMN IF EXISTS actividad_id,
            DROP COLUMN IF EXISTS descuento_unitario
    """)
    op.execute("""
        ALTER TABLE sales_orders
            DROP COLUMN IF EXISTS retencion_detalle,
            DROP COLUMN IF EXISTS retencion_motivo,
            DROP COLUMN IF EXISTS client_op_id,
            DROP COLUMN IF EXISTS warehouse_id
    """)
