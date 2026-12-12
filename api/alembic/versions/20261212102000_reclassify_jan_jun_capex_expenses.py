"""Reclassify Jan-Jun 2026 fixed asset investments in expenses to CAPEX_ACTIVO_FIJO.

Revision ID: 20261212102000
Revises: 20261212095500
Create Date: 2026-12-12 10:20:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261212102000"
down_revision = "20261212095500"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("""
        UPDATE expenses
        SET naturaleza_economica = 'CAPEX_ACTIVO_FIJO',
            es_inversion = true
        WHERE id IN (
            'de34cf70-d145-4954-8bbc-931cf4043c67',
            'a81e5cf6-b16e-46aa-8dd5-5c8713bd6b20',
            '1a55a163-b739-4f36-8fe0-409b379490e6',
            '081d4367-45f4-41d0-a8a3-639a04a60d4c',
            '9c52b6b4-f6b5-4669-a5fd-53af122c8d22'
        );
    """))


def downgrade() -> None:
    op.execute(sa.text("""
        UPDATE expenses
        SET naturaleza_economica = 'OPEX_GASTO_OPERATIVO',
            es_inversion = false
        WHERE id IN (
            'de34cf70-d145-4954-8bbc-931cf4043c67',
            'a81e5cf6-b16e-46aa-8dd5-5c8713bd6b20',
            '1a55a163-b739-4f36-8fe0-409b379490e6',
            '081d4367-45f4-41d0-a8a3-639a04a60d4c',
            '9c52b6b4-f6b5-4669-a5fd-53af122c8d22'
        );
    """))
