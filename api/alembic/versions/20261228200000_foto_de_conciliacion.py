"""Foto diaria de contabilidad contra documentos pendientes (09-20, 05-23)

Revision ID: 20261228200000
Revises: 20261228190000
"""
from alembic import op

revision = "20261228200000"
down_revision = "20261228190000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE IF NOT EXISTS conciliacion_fotos (
        company_id UUID NOT NULL,
        fecha DATE NOT NULL,
        cuenta VARCHAR(20) NOT NULL,
        contable NUMERIC(18,0) NOT NULL,
        documentos NUMERIC(18,0) NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (company_id, fecha, cuenta))""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS conciliacion_fotos")
