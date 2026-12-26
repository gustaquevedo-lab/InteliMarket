"""Add WhatsApp fulfillment, 001-020 digital invoicing, and single-use pickup PIN/QR fields to sales_orders.

Revision ID: 20261226130000
Revises: 20261223121500
Create Date: 2026-12-26 13:00:00
"""

from alembic import op

revision = "20261226130000"
down_revision = "20261223121500"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE sales_orders
            ADD COLUMN IF NOT EXISTS canal_origen VARCHAR(40),
            ADD COLUMN IF NOT EXISTS modalidad_entrega VARCHAR(40),
            ADD COLUMN IF NOT EXISTS payment_status VARCHAR(40) DEFAULT 'pendiente',
            ADD COLUMN IF NOT EXISTS payment_method VARCHAR(60),
            ADD COLUMN IF NOT EXISTS payment_ref VARCHAR(120),
            ADD COLUMN IF NOT EXISTS payment_ticket VARCHAR(80),
            ADD COLUMN IF NOT EXISTS sale_id UUID,
            ADD COLUMN IF NOT EXISTS factura_numero VARCHAR(40),
            ADD COLUMN IF NOT EXISTS pickup_pin VARCHAR(12),
            ADD COLUMN IF NOT EXISTS pickup_token VARCHAR(120),
            ADD COLUMN IF NOT EXISTS entregado_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS entregado_por_nombre VARCHAR(150);
    """)
    # Backfill existing WhatsApp orders and link any confirmed Bancard QR transactions
    op.execute("""
        UPDATE sales_orders
        SET canal_origen = 'whatsapp',
            modalidad_entrega = CASE
                WHEN observaciones ILIKE '%DELIVERY%' THEN 'delivery'
                ELSE 'retiro_tienda'
            END,
            payment_status = CASE
                WHEN observaciones ILIKE '%ACREDITADO%' THEN 'pagado'
                WHEN observaciones ILIKE '%Pago al retirar%' THEN 'al_retirar'
                ELSE COALESCE(payment_status, 'pendiente')
            END
        WHERE numero LIKE 'WA-%' AND canal_origen IS NULL;
    """)
    op.execute("""
        UPDATE sales_orders so
        SET payment_status = 'pagado',
            payment_method = 'bancard_qr',
            payment_ref = b.hook_alias,
            payment_ticket = b.ticket_number
        FROM bancard_qr_transactions b
        WHERE so.numero LIKE 'WA-%'
          AND b.status = 'confirmed'
          AND b.description ILIKE ('%' || so.numero || '%');
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE sales_orders
            DROP COLUMN IF EXISTS entregado_por_nombre,
            DROP COLUMN IF EXISTS entregado_at,
            DROP COLUMN IF EXISTS pickup_token,
            DROP COLUMN IF EXISTS pickup_pin,
            DROP COLUMN IF EXISTS factura_numero,
            DROP COLUMN IF EXISTS sale_id,
            DROP COLUMN IF EXISTS payment_ticket,
            DROP COLUMN IF EXISTS payment_ref,
            DROP COLUMN IF EXISTS payment_method,
            DROP COLUMN IF EXISTS payment_status,
            DROP COLUMN IF EXISTS modalidad_entrega,
            DROP COLUMN IF EXISTS canal_origen;
    """)
