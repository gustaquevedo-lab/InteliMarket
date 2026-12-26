"""Categoría de productos en la columna que lee el sistema, sector de la línea e índices de numeración.

Revision ID: 20261226100000
Revises: 20261225250000
Create Date: 2026-12-26
"""
from alembic import op

revision = "20261226100000"
down_revision = "20261225250000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE product_lines ADD COLUMN IF NOT EXISTS sector VARCHAR(20);

        -- La sincronización llenaba category_id y el sistema lee categoria_id: ningún producto tenía categoría.
        UPDATE products SET categoria_id = category_id
        WHERE company_id = '00000000-0000-0000-0000-000000000010' AND categoria_id IS NULL AND category_id IS NOT NULL;

        -- Cada factura y cada pedido recorrían la tabla entera para sacar el número siguiente.
        CREATE INDEX IF NOT EXISTS ix_sales_company_numero_interno
            ON sales (company_id, (CAST(numero_interno AS INTEGER))) WHERE numero_interno IS NOT NULL;
        CREATE INDEX IF NOT EXISTS ix_sales_orders_pv_seq
            ON sales_orders (company_id, (CAST(split_part(numero, '-', 3) AS BIGINT))) WHERE numero ~ '^PV-[0-9]{8}-[0-9]+$';
        -- Búsquedas de la carga y la rendición que también recorrían tablas enteras.
        CREATE INDEX IF NOT EXISTS ix_sales_trip ON sales (trip_id) WHERE trip_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS ix_trip_stop_items_stop ON trip_stop_items (stop_id);
        CREATE INDEX IF NOT EXISTS ix_trip_stops_order ON trip_stops (sales_order_id);
        CREATE INDEX IF NOT EXISTS ix_returns_route_session ON returns (route_session_id) WHERE route_session_id IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS ix_returns_route_session;
        DROP INDEX IF EXISTS ix_trip_stops_order;
        DROP INDEX IF EXISTS ix_trip_stop_items_stop;
        DROP INDEX IF EXISTS ix_sales_trip;
        DROP INDEX IF EXISTS ix_sales_orders_pv_seq;
        DROP INDEX IF EXISTS ix_sales_company_numero_interno;
        ALTER TABLE product_lines DROP COLUMN IF EXISTS sector;
        """
    )
