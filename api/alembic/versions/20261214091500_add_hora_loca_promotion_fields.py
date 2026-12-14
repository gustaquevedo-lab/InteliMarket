"""Add Hora Loca exclusion and flag fields to promotions.

Revision ID: 20261214091500
Revises: 20261212190000
Create Date: 2026-12-14 09:15:00
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261214091500"
down_revision = "20261212190000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("promotions", sa.Column("excluir_producto_ids", postgresql.ARRAY(postgresql.UUID(as_uuid=True)), nullable=True))
    op.add_column("promotions", sa.Column("excluir_en_promocion", sa.Boolean(), server_default="true", nullable=True))
    op.add_column("promotions", sa.Column("es_hora_loca", sa.Boolean(), server_default="false", nullable=True))
    op.add_column("promotions", sa.Column("excluir_fechas", postgresql.ARRAY(sa.Date()), nullable=True))


def downgrade() -> None:
    op.drop_column("promotions", "excluir_fechas")
    op.drop_column("promotions", "es_hora_loca")
    op.drop_column("promotions", "excluir_en_promocion")
    op.drop_column("promotions", "excluir_producto_ids")
