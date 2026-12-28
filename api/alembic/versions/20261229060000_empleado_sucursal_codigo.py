"""Código de sucursal del funcionario: la caja nace en la sucursal de quien la abre (04-22)

Revision ID: 20261229060000
Revises: 20261229050000
"""
from alembic import op

revision = "20261229060000"
down_revision = "20261229050000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS sucursal_codigo varchar(20)")
    op.execute("ALTER TABLE bank_deposits ADD COLUMN IF NOT EXISTS sucursal varchar(20) NOT NULL DEFAULT '1'")


def downgrade() -> None:
    op.execute("ALTER TABLE bank_deposits DROP COLUMN IF EXISTS sucursal")
    op.execute("ALTER TABLE employees DROP COLUMN IF EXISTS sucursal_codigo")
