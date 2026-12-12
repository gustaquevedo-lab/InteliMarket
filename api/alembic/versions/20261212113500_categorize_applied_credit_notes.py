"""Categorize applied (cancelado=true) supplier_credit_notes where motivo_categoria is NULL.

Revision ID: 20261212113500
Revises: 20261212105000
Create Date: 2026-12-12 11:35:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261212113500"
down_revision = "20261212111500"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("""
        UPDATE supplier_credit_notes
        SET motivo_categoria = 'devolucion_rotura'
        WHERE motivo_categoria IS NULL
          AND (
              motivo ILIKE '%devol%'
              OR motivo ILIKE '%aver%'
              OR motivo ILIKE '%venc%'
              OR motivo ILIKE '%rotur%'
          );
    """))

    op.execute(sa.text("""
        UPDATE supplier_credit_notes
        SET motivo_categoria = 'faltante_recepcion'
        WHERE motivo_categoria IS NULL
          AND (
              motivo ILIKE '%faltant%'
              OR motivo ILIKE '%diferencia_precio%'
              OR motivo ILIKE '%diferencia de precio%'
          );
    """))

    op.execute(sa.text("""
        UPDATE supplier_credit_notes
        SET motivo_categoria = 'descuento_acordado'
        WHERE motivo_categoria IS NULL
          AND (
              motivo ILIKE '%accion%'
              OR motivo ILIKE '%promoc%'
              OR motivo ILIKE '%acuerdo%'
              OR motivo ILIKE '%rebate%'
              OR motivo ILIKE '%bonific%'
              OR motivo ILIKE '%descuento%'
          );
    """))


def downgrade() -> None:
    pass
