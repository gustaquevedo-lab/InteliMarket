"""purchase_orders: numero_factura, timbrado y fecha_documento (regla 09-22)

Revision ID: 20261225120000
Revises: 20261225110000
Create Date: 2026-12-25 22:00:00.000000

"""
from alembic import op

revision = "20261225120000"
down_revision = "20261225110000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE purchase_orders
            ADD COLUMN IF NOT EXISTS numero_factura VARCHAR(50),
            ADD COLUMN IF NOT EXISTS timbrado VARCHAR(20),
            ADD COLUMN IF NOT EXISTS fecha_documento DATE
    """)
    op.execute("CREATE INDEX IF NOT EXISTS idx_nc_factura_num ON credit_notes(factura_numero)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_nc_factura_num")
    op.execute("""
        ALTER TABLE purchase_orders
            DROP COLUMN IF EXISTS fecha_documento,
            DROP COLUMN IF EXISTS timbrado,
            DROP COLUMN IF EXISTS numero_factura
    """)
