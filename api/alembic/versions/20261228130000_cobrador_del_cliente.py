"""Cobrador del cliente y vendedor de cada documento por cobrar (05-18).

Revision ID: 20261228130000
Revises: 20261228120000
"""
from alembic import op

revision = "20261228130000"
down_revision = "20261228120000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.customers ADD COLUMN IF NOT EXISTS cobrador_id uuid")
    op.execute("ALTER TABLE public.accounts_receivable ADD COLUMN IF NOT EXISTS vendedor_id uuid")


def downgrade() -> None:
    op.execute("ALTER TABLE public.accounts_receivable DROP COLUMN IF EXISTS vendedor_id")
    op.execute("ALTER TABLE public.customers DROP COLUMN IF EXISTS cobrador_id")
