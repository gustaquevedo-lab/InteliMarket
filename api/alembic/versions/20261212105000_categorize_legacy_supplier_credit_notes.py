"""Categorize legacy supplier_credit_notes where motivo_categoria is NULL.

Revision ID: 20261212105000
Revises: 20261212102000
Create Date: 2026-12-12 10:50:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261212105000"
down_revision = "20261212102000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Devoluciones físicas (no reducen CMV)
    op.execute(sa.text("""
        UPDATE supplier_credit_notes
        SET motivo_categoria = 'devolucion_rotura'
        WHERE motivo_categoria IS NULL
          AND COALESCE(cancelado, false) = false
          AND (
              motivo ILIKE '%devol%'
              OR motivo ILIKE '%aver%'
              OR motivo ILIKE '%venc%'
              OR motivo ILIKE '%rotur%'
          );
    """))

    # 2. Faltantes / diferencias de precio en recepción
    op.execute(sa.text("""
        UPDATE supplier_credit_notes
        SET motivo_categoria = 'faltante_recepcion'
        WHERE motivo_categoria IS NULL
          AND COALESCE(cancelado, false) = false
          AND (
              motivo ILIKE '%faltant%'
              OR motivo ILIKE '%diferencia_precio%'
              OR motivo ILIKE '%diferencia de precio%'
          );
    """))

    # 3. Acuerdos comerciales, acciones promocionales y bonificaciones
    op.execute(sa.text("""
        UPDATE supplier_credit_notes
        SET motivo_categoria = 'descuento_acordado'
        WHERE motivo_categoria IS NULL
          AND COALESCE(cancelado, false) = false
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
    # No-op destructive rollback intentionally omitted to preserve manual/auto classifications
    pass
