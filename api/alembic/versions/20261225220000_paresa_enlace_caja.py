"""PARESA V1: enlace de facturas y notas migradas con su caja legacy.

Revision ID: 20261225220000
Revises: 20261225210000
Create Date: 2026-12-25
"""
from alembic import op

revision = "20261225220000"
down_revision = "20261225210000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE sales ADD COLUMN IF NOT EXISTS legacy_caja_id INTEGER;
        ALTER TABLE sales ADD COLUMN IF NOT EXISTS es_descuento BOOLEAN;
        CREATE INDEX IF NOT EXISTS ix_sales_legacy_caja ON sales (legacy_caja_id) WHERE legacy_caja_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS ix_sales_route_session ON sales (route_session_id) WHERE route_session_id IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS ix_sales_route_session;
        DROP INDEX IF EXISTS ix_sales_legacy_caja;
        ALTER TABLE sales DROP COLUMN IF EXISTS es_descuento;
        ALTER TABLE sales DROP COLUMN IF EXISTS legacy_caja_id;
        """
    )
