"""Lo que una nota de credito cambio al aprobarse, para poder anularla (03-22)

Revision ID: 20261228140000
Revises: 20261228130000
"""
from alembic import op

revision = "20261228140000"
down_revision = "20261228130000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE returns ADD COLUMN IF NOT EXISTS deshacer JSONB")


def downgrade() -> None:
    op.execute("ALTER TABLE returns DROP COLUMN IF EXISTS deshacer")
