"""Apellido del funcionario aparte: el archivo Clientes_ de PARESA lleva el nombre solo y el nombre completo (08-06)

Revision ID: 20261228170000
Revises: 20261228160000
"""
from alembic import op

revision = "20261228170000"
down_revision = "20261228160000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS apellido VARCHAR(100)")


def downgrade() -> None:
    op.execute("ALTER TABLE employees DROP COLUMN IF EXISTS apellido")
