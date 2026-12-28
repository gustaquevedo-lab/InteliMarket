"""Cada ingreso al sistema con su equipo e IP (11-17)

Revision ID: 20261229080000
Revises: 20261229070000
"""
from alembic import op

revision = "20261229080000"
down_revision = "20261229070000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE IF NOT EXISTS user_ingresos (id bigserial PRIMARY KEY, user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
               "cuando timestamptz NOT NULL DEFAULT now(), ip varchar(45), equipo varchar(300))")
    op.execute("CREATE INDEX IF NOT EXISTS ix_user_ingresos_user ON user_ingresos (user_id, cuando DESC)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_ingresos")
