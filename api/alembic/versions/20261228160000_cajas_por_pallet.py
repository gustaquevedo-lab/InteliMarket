"""Cajas por pallet del producto (CANT_PALETTE del sistema anterior), para la planilla y la carga del conteo (06-08)

Revision ID: 20261228160000
Revises: 20261228150000
"""
from alembic import op

revision = "20261228160000"
down_revision = "20261228150000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE products ADD COLUMN IF NOT EXISTS cajas_por_pallet INTEGER")


def downgrade() -> None:
    op.execute("ALTER TABLE products DROP COLUMN IF EXISTS cajas_por_pallet")
