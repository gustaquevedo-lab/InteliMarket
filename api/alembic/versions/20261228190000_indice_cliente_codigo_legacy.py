"""Índice de clientes por código: los archivos de PARESA y los cruces por código recorrían toda la tabla por cada línea (08-01)

Revision ID: 20261228190000
Revises: 20261228180000
"""
from alembic import op

revision = "20261228190000"
down_revision = "20261228180000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE INDEX IF NOT EXISTS ix_customers_company_codigo_legacy ON customers (company_id, codigo_legacy)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_customers_company_codigo_legacy")
