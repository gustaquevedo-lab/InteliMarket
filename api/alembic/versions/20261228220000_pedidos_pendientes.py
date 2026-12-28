"""01-09: lo que un pedido no pudo llevar por falta de mercadería queda esperando, para volver a cargarlo."""
from alembic import op

revision = "20261228220000"
down_revision = "20261228210000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS order_backlog (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id UUID NOT NULL,
            order_id UUID REFERENCES sales_orders(id) ON DELETE SET NULL,
            nuevo_order_id UUID REFERENCES sales_orders(id) ON DELETE SET NULL,
            customer_id UUID NOT NULL,
            warehouse_id UUID NOT NULL,
            vendedor_id UUID,
            vendedor_codigo VARCHAR(20),
            condicion VARCHAR(20) NOT NULL DEFAULT 'contado',
            plazo_dias SMALLINT,
            forma_pago VARCHAR(20),
            product_id UUID NOT NULL,
            cantidad NUMERIC(10,3) NOT NULL,
            precio_unitario NUMERIC(15,0) NOT NULL,
            descuento_unitario NUMERIC(15,0) NOT NULL DEFAULT 0,
            actividad_id UUID,
            costo_unitario NUMERIC(15,0),
            iva_tasa NUMERIC(5,2) NOT NULL DEFAULT 10,
            estado VARCHAR(20) NOT NULL DEFAULT 'pendiente',
            fecha TIMESTAMPTZ NOT NULL DEFAULT now(),
            resuelto_por UUID,
            resuelto_en TIMESTAMPTZ
        )""")
    op.execute("CREATE INDEX IF NOT EXISTS ix_order_backlog_abiertos ON order_backlog (company_id, fecha) WHERE estado = 'pendiente'")
    op.execute("CREATE INDEX IF NOT EXISTS ix_order_backlog_order ON order_backlog (order_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS order_backlog")
