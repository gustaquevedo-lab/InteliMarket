"""Depósitos bancarios anulados al revertir un cierre global (04-17)

Revision ID: 20261229050000
Revises: 20261229040000
"""
from alembic import op

revision = "20261229050000"
down_revision = "20261229040000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE bank_deposits ADD COLUMN IF NOT EXISTS anulado_at timestamptz")
    op.execute("ALTER TABLE bank_deposits ADD COLUMN IF NOT EXISTS anulado_motivo text")


def downgrade() -> None:
    op.execute("ALTER TABLE bank_deposits DROP COLUMN IF EXISTS anulado_motivo")
    op.execute("ALTER TABLE bank_deposits DROP COLUMN IF EXISTS anulado_at")
