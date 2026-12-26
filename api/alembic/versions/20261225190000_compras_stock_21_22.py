"""Compras 2.1 y Stock 2.2: timbrados de proveedor, historial de costos, min/max por deposito y asientos.

Revision ID: 20261225190000
Revises: 20261225180000
Create Date: 2026-12-25
"""
from alembic import op

revision = "20261225190000"
down_revision = "20261225180000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        -- 1. Timbrados por proveedor con vigencia (07-03)
        CREATE TABLE IF NOT EXISTS supplier_timbrados (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id UUID NOT NULL,
            supplier_id UUID NOT NULL,
            timbrado VARCHAR(20) NOT NULL,
            fecha_inicio DATE,
            fecha_fin DATE NOT NULL,
            activo BOOLEAN NOT NULL DEFAULT true,
            legacy_id INTEGER,
            created_at TIMESTAMPTZ DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS idx_sup_timbrados_lookup
            ON supplier_timbrados(company_id, supplier_id, timbrado);

        -- 2. Historial de costo promedio ponderado (07-08, 06-03)
        CREATE TABLE IF NOT EXISTS product_cost_history (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id UUID NOT NULL,
            product_id UUID NOT NULL,
            fecha TIMESTAMPTZ NOT NULL DEFAULT now(),
            existencia_anterior NUMERIC(15, 3) NOT NULL DEFAULT 0,
            costo_promedio_anterior NUMERIC(15, 2) NOT NULL DEFAULT 0,
            cantidad_entrada NUMERIC(15, 3) NOT NULL DEFAULT 0,
            costo_neto_entrada NUMERIC(15, 2) NOT NULL DEFAULT 0,
            costo_promedio_nuevo NUMERIC(15, 2) NOT NULL DEFAULT 0,
            ultimo_costo_nuevo NUMERIC(15, 2) NOT NULL DEFAULT 0,
            referencia_type VARCHAR(30),
            referencia_id UUID,
            user_id UUID
        );
        CREATE INDEX IF NOT EXISTS idx_pch_company_prod_fecha
            ON product_cost_history(company_id, product_id, fecha DESC);

        -- 3. Columnas faltantes en compras, pagos y stock
        ALTER TABLE supplier_invoice_payments ADD COLUMN IF NOT EXISTS route_session_id UUID;
        ALTER TABLE purchase_order_items ADD COLUMN IF NOT EXISTS account_code VARCHAR(30);
        ALTER TABLE supplier_invoices ADD COLUMN IF NOT EXISTS journal_entry_id UUID;
        ALTER TABLE stock ADD COLUMN IF NOT EXISTS stock_minimo INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE stock ADD COLUMN IF NOT EXISTS stock_maximo INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE inventory_adjustments ADD COLUMN IF NOT EXISTS journal_entry_id UUID;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE inventory_adjustments DROP COLUMN IF EXISTS journal_entry_id;
        ALTER TABLE stock DROP COLUMN IF EXISTS stock_maximo;
        ALTER TABLE stock DROP COLUMN IF EXISTS stock_minimo;
        ALTER TABLE supplier_invoices DROP COLUMN IF EXISTS journal_entry_id;
        ALTER TABLE purchase_order_items DROP COLUMN IF EXISTS account_code;
        ALTER TABLE supplier_invoice_payments DROP COLUMN IF EXISTS route_session_id;
        DROP TABLE IF EXISTS product_cost_history;
        DROP TABLE IF EXISTS supplier_timbrados;
        """
    )
