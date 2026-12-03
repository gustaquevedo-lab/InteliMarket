"""Add detalles JSONB column to supplier_payment_order_disbursements.

Revision ID: 20261203131500
Revises: 20261202101500
Create Date: 2026-12-03 13:15:00
"""

from alembic import op

revision = "20261203131500"
down_revision = "20261202101500"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE supplier_payment_order_disbursements ADD COLUMN IF NOT EXISTS detalles JSONB"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE supplier_payment_order_disbursements DROP COLUMN IF EXISTS detalles"
    )
