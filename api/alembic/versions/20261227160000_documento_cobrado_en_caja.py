"""El cobro de un cheque o pagare cargado en la caja apunta al documento, para dejarlo cobrado al autorizar (04-08, 05-12).

Revision ID: 20261227160000
Revises: 20261227150000
"""
from alembic import op

revision = "20261227160000"
down_revision = "20261227150000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.route_liquidation_items ADD COLUMN IF NOT EXISTS check_id uuid REFERENCES public.checks(id)")


def downgrade() -> None:
    op.execute("ALTER TABLE public.route_liquidation_items DROP COLUMN IF EXISTS check_id")
