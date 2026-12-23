"""Add clasificacion_pasivo to cheques for separating financial debt from commercial suppliers.

Revision ID: 20261223121500
Revises: 20261217200000
Create Date: 2026-12-23 12:15:00
"""

from alembic import op

revision = "20261223121500"
down_revision = "20261217200000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE cheques ADD COLUMN IF NOT EXISTS clasificacion_pasivo VARCHAR(30) NOT NULL DEFAULT 'comercial';"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE cheques DROP COLUMN IF EXISTS clasificacion_pasivo;")
