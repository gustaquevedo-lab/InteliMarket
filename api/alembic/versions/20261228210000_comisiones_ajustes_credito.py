"""10-19: cada liquidación guarda qué facturas descontó o devolvió, para registrarlas al aprobarla."""
from alembic import op

revision = "20261228210000"
down_revision = "20261228200000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE monthly_commission_settlements ADD COLUMN IF NOT EXISTS ajustes_credito JSONB NOT NULL DEFAULT '[]'::jsonb")


def downgrade() -> None:
    op.execute("ALTER TABLE monthly_commission_settlements DROP COLUMN IF EXISTS ajustes_credito")
