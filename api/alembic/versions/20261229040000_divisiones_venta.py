"""Divisiones de venta (Trebol, PARESA, Z...) y división de cada ruta

Revision ID: 20261229040000
Revises: 20261229030000
"""
from alembic import op

revision = "20261229040000"
down_revision = "20261229030000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS sales_divisions (
            company_id uuid NOT NULL,
            codigo integer NOT NULL,
            nombre varchar(100) NOT NULL,
            PRIMARY KEY (company_id, codigo)
        )
    """)
    op.execute("ALTER TABLE sales_routes ADD COLUMN IF NOT EXISTS division_id integer")
    op.execute("ALTER TABLE sales_routes ADD COLUMN IF NOT EXISTS funcionario_codigo varchar(20)")
    op.execute("ALTER TABLE sales_routes ADD COLUMN IF NOT EXISTS codigo_legacy varchar(20)")
    op.execute("ALTER TABLE customers ADD COLUMN IF NOT EXISTS latitud numeric(10,7)")
    op.execute("ALTER TABLE customers ADD COLUMN IF NOT EXISTS longitud numeric(10,7)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS sales_divisions")
