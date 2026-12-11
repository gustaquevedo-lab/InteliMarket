"""Add clasificacion_pasivo to supplier_invoices and tag special liabilities.

Revision ID: 20261211101500
Revises: 20261211094500
Create Date: 2026-12-11 10:15:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261211101500"
down_revision = "20261211094500"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("""
        ALTER TABLE supplier_invoices
        ADD COLUMN IF NOT EXISTS clasificacion_pasivo VARCHAR(30) NOT NULL DEFAULT 'comercial';
    """))

    # Clasificar pasivos especiales sin modificar ni borrar montos ni comprobantes
    op.execute(sa.text("""
        UPDATE supplier_invoices si
        SET clasificacion_pasivo = 'prestamo'
        FROM suppliers s
        WHERE si.supplier_id = s.id
          AND UPPER(COALESCE(s.razon_social, '')) LIKE '%PRÉSTAMO BANCARIO%GONZALITO%';
    """))

    op.execute(sa.text("""
        UPDATE supplier_invoices si
        SET clasificacion_pasivo = 'gasto_operativo'
        FROM suppliers s
        WHERE si.supplier_id = s.id
          AND UPPER(COALESCE(s.razon_social, '')) LIKE '%GASTOS-CASA GONZALITO%';
    """))

    op.execute(sa.text("""
        UPDATE supplier_invoices si
        SET clasificacion_pasivo = 'inversion'
        FROM suppliers s
        WHERE si.supplier_id = s.id
          AND UPPER(COALESCE(s.razon_social, '')) LIKE '%CHACOMER%'
          AND si.numero_factura = '016-001-0000448';
    """))


def downgrade() -> None:
    op.execute(sa.text("""
        ALTER TABLE supplier_invoices DROP COLUMN IF EXISTS clasificacion_pasivo;
    """))
