"""Padrón de RUC para completar el nombre legal en las altas (09-23)

Revision ID: 20261229070000
Revises: 20261229060000
"""
from alembic import op

revision = "20261229070000"
down_revision = "20261229060000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE IF NOT EXISTS ruc_padron (ruc varchar(20) PRIMARY KEY, dv varchar(2) NOT NULL, nombre varchar(255) NOT NULL, cargado_at timestamptz NOT NULL DEFAULT now())")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS ruc_padron")
