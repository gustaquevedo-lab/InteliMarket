"""Add excluir_categoria_ids to promotions for category exclusions in POS.

Revision ID: 20261201100000
Revises: 20261201064000
Create Date: 2026-12-01 10:00:00
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261201100000"
down_revision = "20261201064000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "promotions",
        sa.Column("excluir_categoria_ids", postgresql.ARRAY(postgresql.UUID(as_uuid=True)), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("promotions", "excluir_categoria_ids")
