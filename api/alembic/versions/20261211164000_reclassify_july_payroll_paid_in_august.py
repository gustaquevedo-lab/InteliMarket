"""Reclassify July 2026 payroll and IPS expenses paid in August as PASIVO_PERIODO_ANTERIOR.

Revision ID: 20261211164000
Revises: 20261211101500
Create Date: 2026-12-11 16:40:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261211164000"
down_revision = "20261211101500"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("""
        UPDATE expenses
        SET naturaleza_economica = 'PASIVO_PERIODO_ANTERIOR',
            periodo_devengado = '2026-07'
        WHERE id IN (
            'fd6542a6-0cce-4925-a77a-417cba675fe9',
            '0eb2957a-cd19-4fbe-ae2c-9c2d408943dc',
            '421b09f3-63e8-4321-93ef-399026e95336'
        );
    """))


def downgrade() -> None:
    op.execute(sa.text("""
        UPDATE expenses
        SET naturaleza_economica = 'OPEX_GASTO_OPERATIVO',
            periodo_devengado = NULL
        WHERE id IN (
            'fd6542a6-0cce-4925-a77a-417cba675fe9',
            '0eb2957a-cd19-4fbe-ae2c-9c2d408943dc',
            '421b09f3-63e8-4321-93ef-399026e95336'
        );
    """))
