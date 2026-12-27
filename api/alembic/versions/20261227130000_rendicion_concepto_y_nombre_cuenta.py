"""Descripcion de cada linea de la rendicion (04-08) y nombre de las cuentas del plan del cliente (REFERENCIA del legacy).

Revision ID: 20261227130000
Revises: 20261227120000
Create Date: 2026-12-27
"""
from alembic import op

revision = "20261227130000"
down_revision = "20261227120000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.route_liquidation_items ADD COLUMN IF NOT EXISTS concepto VARCHAR(255)")
    op.execute("ALTER TABLE IF EXISTS public.general_ledger_accounts ADD COLUMN IF NOT EXISTS nombre VARCHAR(255)")


def downgrade() -> None:
    op.execute("ALTER TABLE IF EXISTS public.general_ledger_accounts DROP COLUMN IF EXISTS nombre")
    op.execute("ALTER TABLE public.route_liquidation_items DROP COLUMN IF EXISTS concepto")
