"""credit_accounts: tipo_credito y facturas_permitidas desde limite_de_credito (IDDIVISION=4)

Regla 02-10: sincronizar estado L/C/N/S/D y cantidad de facturas permitidas.

Revision ID: 20261225110000
Revises: 20261225100000
Create Date: 2026-12-25 21:00:00.000000

"""
from alembic import op

revision = "20261225110000"
down_revision = "20261225100000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE credit_accounts
            ADD COLUMN IF NOT EXISTS tipo_credito VARCHAR(2) NOT NULL DEFAULT 'N',
            ADD COLUMN IF NOT EXISTS facturas_permitidas INTEGER NOT NULL DEFAULT 0
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE credit_accounts
            DROP COLUMN IF EXISTS facturas_permitidas,
            DROP COLUMN IF EXISTS tipo_credito
    """)
