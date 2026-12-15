"""Expand expenses.forma_pago_resumen from VARCHAR(100) to TEXT.

Revision ID: 20261215120000
Revises: 20261214091500
Create Date: 2026-12-15 12:00:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261215120000"
down_revision = "20261214091500"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "expenses",
        "forma_pago_resumen",
        existing_type=sa.String(length=100),
        type_=sa.Text(),
        existing_nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "expenses",
        "forma_pago_resumen",
        existing_type=sa.Text(),
        type_=sa.String(length=100),
        existing_nullable=True,
        postgresql_using="LEFT(forma_pago_resumen, 100)",
    )
