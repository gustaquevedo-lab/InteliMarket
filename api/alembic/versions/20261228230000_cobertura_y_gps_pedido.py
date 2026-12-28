"""01-23: a quién le tocaba visita cada día (la ruta puede cambiar después). 01-24: ubicación del pedido y distancia al cliente."""
from alembic import op

revision = "20261228230000"
down_revision = "20261228220000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS inteliforce_route_days (
            sales_rep_id UUID NOT NULL REFERENCES sales_reps(id) ON DELETE CASCADE,
            fecha DATE NOT NULL,
            company_id UUID NOT NULL,
            customer_ids UUID[] NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (sales_rep_id, fecha)
        )""")
    for col in ("latitud NUMERIC(10,7)", "longitud NUMERIC(10,7)", "precision_gps NUMERIC(8,2)", "distancia_m INTEGER"):
        op.execute(f"ALTER TABLE sales_orders ADD COLUMN IF NOT EXISTS {col}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS inteliforce_route_days")
    for col in ("latitud", "longitud", "precision_gps", "distancia_m"):
        op.execute(f"ALTER TABLE sales_orders DROP COLUMN IF EXISTS {col}")
