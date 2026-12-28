"""En qué se mide la meta de cada categoría (TON_CAJA del sistema anterior): 0 toneladas, 1 cajas, 2 cajas unitarias (08-23)

Revision ID: 20261228180000
Revises: 20261228170000
"""
from alembic import op

revision = "20261228180000"
down_revision = "20261228170000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE product_categories ADD COLUMN IF NOT EXISTS medida_volumen SMALLINT")


def downgrade() -> None:
    op.execute("ALTER TABLE product_categories DROP COLUMN IF EXISTS medida_volumen")
