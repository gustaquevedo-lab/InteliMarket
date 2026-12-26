"""Motivo de no venta: columnas en visitas y catálogo PALMCONCEPT por empresa (01-22).

Revision ID: 20261225250000
Revises: 20261225240000
Create Date: 2026-12-25
"""
from alembic import op

revision = "20261225250000"
down_revision = "20261225240000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE inteliforce_visits ADD COLUMN IF NOT EXISTS motivo_no_venta_codigo INTEGER;
        ALTER TABLE inteliforce_visits ADD COLUMN IF NOT EXISTS motivo_no_venta VARCHAR(50);

        -- Catálogo tal cual está en PALMCONCEPT del legacy, solo para Casa Gonzalito.
        UPDATE companies
        SET config = COALESCE(config, '{}'::jsonb) || '{"motivos_no_venta": [
            {"codigo": 0, "concepto": "Sin Dinero"},
            {"codigo": 1, "concepto": "Cerrado por duelo"},
            {"codigo": 2, "concepto": "Cerrado por inventario"},
            {"codigo": 3, "concepto": "Con stock"},
            {"codigo": 4, "concepto": "Duenho no esta"},
            {"codigo": 5, "concepto": "Sin Envase"},
            {"codigo": 6, "concepto": "Tiene deuda pendiente"},
            {"codigo": 7, "concepto": "Tiene cheque devuelto"}
        ]}'::jsonb
        WHERE id = '00000000-0000-0000-0000-000000000010';
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE inteliforce_visits DROP COLUMN IF EXISTS motivo_no_venta_codigo;
        ALTER TABLE inteliforce_visits DROP COLUMN IF EXISTS motivo_no_venta;
        UPDATE companies SET config = config - 'motivos_no_venta'
        WHERE id = '00000000-0000-0000-0000-000000000010';
        """
    )
