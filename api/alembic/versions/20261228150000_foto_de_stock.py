"""Foto diaria de existencia y costo por producto y deposito (06-16)

Revision ID: 20261228150000
Revises: 20261228140000
"""
from alembic import op

revision = "20261228150000"
down_revision = "20261228140000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE IF NOT EXISTS stock_fotos (
        company_id UUID NOT NULL,
        fecha DATE NOT NULL,
        warehouse_id UUID NOT NULL,
        product_id UUID NOT NULL,
        cantidad NUMERIC(14,2) NOT NULL,
        costo NUMERIC(15,0) NOT NULL DEFAULT 0,
        origen VARCHAR(10) NOT NULL DEFAULT 'sistema',
        PRIMARY KEY (company_id, fecha, warehouse_id, product_id))""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS stock_fotos")
