"""customers: precio_politica y credito_preventa_habilitado; products: caja_unitaria_factor a 6 decimales

Reglas 11-02 (politica de lista de precios), 02-05 (LIMAUT habilita credito en preventa)
y 08-11 (CAJAUNIT / CANT_CAJA exacto para cajas unitarias PARESA).

Revision ID: 20261225100000
Revises: 20261102120000
Create Date: 2026-12-25 20:00:00.000000

"""
from alembic import op

revision = "20261225100000"
down_revision = "20261102120000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE customers
            ADD COLUMN IF NOT EXISTS precio_politica SMALLINT NOT NULL DEFAULT 0,
            ADD COLUMN IF NOT EXISTS credito_preventa_habilitado BOOLEAN NOT NULL DEFAULT FALSE
    """)
    op.execute("""
        ALTER TABLE products
            ALTER COLUMN caja_unitaria_factor TYPE NUMERIC(10, 6)
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE products
            ALTER COLUMN caja_unitaria_factor TYPE NUMERIC(10, 4)
    """)
    op.execute("""
        ALTER TABLE customers
            DROP COLUMN IF EXISTS credito_preventa_habilitado,
            DROP COLUMN IF EXISTS precio_politica
    """)
