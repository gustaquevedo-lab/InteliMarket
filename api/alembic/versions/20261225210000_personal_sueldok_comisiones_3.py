"""Etapa 3.1-3.4: cuenta corriente del personal, periodos de nomina, ajustes de credito en comisiones.

Revision ID: 20261225210000
Revises: 20261225200000
Create Date: 2026-12-25
"""
from alembic import op

revision = "20261225210000"
down_revision = "20261225200000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        -- 1. Periodos de nomina (10-11)
        CREATE TABLE IF NOT EXISTS payroll_periods (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id UUID NOT NULL,
            periodo_ym VARCHAR(7) NOT NULL,
            legacy_periodo_id INTEGER,
            nombre VARCHAR(60),
            fecha_inicio DATE NOT NULL,
            fecha_fin DATE NOT NULL,
            estado VARCHAR(20) NOT NULL DEFAULT 'abierto',
            sueldok_batch_id VARCHAR(100),
            sueldok_sent_at TIMESTAMPTZ,
            sueldok_response JSONB,
            journal_entry_id UUID,
            cerrado_por UUID,
            cerrado_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ DEFAULT now(),
            UNIQUE(company_id, periodo_ym)
        );
        CREATE INDEX IF NOT EXISTS idx_payroll_periods_company_ym ON payroll_periods(company_id, periodo_ym DESC);

        -- 2. Enriquecer employee_account_movements (10-01..10-06, 10-12, 10-23)
        ALTER TABLE employee_account_movements ALTER COLUMN employee_user_id DROP NOT NULL;
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS legacy_id INTEGER;
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS employee_codigo VARCHAR(20);
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS employee_nombre VARCHAR(150);
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS periodo_id UUID REFERENCES payroll_periods(id);
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS periodo_ym VARCHAR(7);
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS fecha DATE NOT NULL DEFAULT CURRENT_DATE;
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS fecha_vencimiento DATE;
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS cuota_numero INTEGER DEFAULT 1;
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS cuota_total INTEGER DEFAULT 1;
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS plan_id UUID;
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS cerrado BOOLEAN NOT NULL DEFAULT false;
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS cerrado_at TIMESTAMPTZ;
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS anulado BOOLEAN NOT NULL DEFAULT false;
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS anulado_por UUID;
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS anulado_motivo TEXT;
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS anulado_at TIMESTAMPTZ;
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS contramovimiento_id UUID;
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS sueldok_sync_status VARCHAR(20) NOT NULL DEFAULT 'pendiente';
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS sueldok_sync_id VARCHAR(100);
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS sueldok_synced_at TIMESTAMPTZ;
        ALTER TABLE employee_account_movements ADD COLUMN IF NOT EXISTS sueldok_error TEXT;

        CREATE UNIQUE INDEX IF NOT EXISTS uq_eam_company_legacy_id
            ON employee_account_movements(company_id, legacy_id) WHERE legacy_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_eam_company_periodo ON employee_account_movements(company_id, periodo_ym);
        CREATE INDEX IF NOT EXISTS idx_eam_company_emp_cod ON employee_account_movements(company_id, employee_codigo);
        CREATE INDEX IF NOT EXISTS idx_eam_company_cedula ON employee_account_movements(company_id, cedula);
        CREATE INDEX IF NOT EXISTS idx_eam_plan_id ON employee_account_movements(plan_id) WHERE plan_id IS NOT NULL;

        -- 3. Ajustes de credito no cobrado / reintegro en comisiones (10-19)
        CREATE TABLE IF NOT EXISTS commission_credit_adjustments (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id UUID NOT NULL,
            settlement_id UUID,
            periodo_ym VARCHAR(7) NOT NULL,
            vendedor_codigo VARCHAR(20) NOT NULL,
            sale_id UUID,
            receivable_id UUID,
            tipo VARCHAR(20) NOT NULL,
            dias_mora INTEGER,
            monto_base_sin_iva NUMERIC(15, 0) NOT NULL,
            monto_ajuste_gs NUMERIC(15, 0) NOT NULL,
            created_at TIMESTAMPTZ DEFAULT now()
        );
        CREATE UNIQUE INDEX IF NOT EXISTS uq_cca_company_rec_tipo
            ON commission_credit_adjustments(company_id, receivable_id, tipo) WHERE receivable_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_cca_company_periodo ON commission_credit_adjustments(company_id, periodo_ym);

        -- 4. Extensiones a monthly_commission_settlements (10-17..10-19)
        ALTER TABLE monthly_commission_settlements ADD COLUMN IF NOT EXISTS modo VARCHAR(30) DEFAULT 'base_neta';
        ALTER TABLE monthly_commission_settlements ADD COLUMN IF NOT EXISTS requiere_aprobacion_dueno BOOLEAN DEFAULT true;
        ALTER TABLE monthly_commission_settlements ADD COLUMN IF NOT EXISTS venta_bruta_sin_iva_gs NUMERIC(15, 0) DEFAULT 0;
        ALTER TABLE monthly_commission_settlements ADD COLUMN IF NOT EXISTS devoluciones_sin_iva_gs NUMERIC(15, 0) DEFAULT 0;
        ALTER TABLE monthly_commission_settlements ADD COLUMN IF NOT EXISTS descuento_credito_mora_gs NUMERIC(15, 0) DEFAULT 0;
        ALTER TABLE monthly_commission_settlements ADD COLUMN IF NOT EXISTS reintegro_credito_cobrado_gs NUMERIC(15, 0) DEFAULT 0;

        -- 5. Marca de NC por descuento en credit_notes (08-03, 10-18)
        ALTER TABLE credit_notes ADD COLUMN IF NOT EXISTS es_descuento BOOLEAN NOT NULL DEFAULT false;
        CREATE INDEX IF NOT EXISTS idx_credit_notes_es_desc ON credit_notes(company_id, fecha) WHERE es_descuento = true;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE monthly_commission_settlements DROP COLUMN IF EXISTS reintegro_credito_cobrado_gs;
        ALTER TABLE monthly_commission_settlements DROP COLUMN IF EXISTS descuento_credito_mora_gs;
        ALTER TABLE monthly_commission_settlements DROP COLUMN IF EXISTS devoluciones_sin_iva_gs;
        ALTER TABLE monthly_commission_settlements DROP COLUMN IF EXISTS venta_bruta_sin_iva_gs;
        ALTER TABLE monthly_commission_settlements DROP COLUMN IF EXISTS requiere_aprobacion_dueno;
        ALTER TABLE monthly_commission_settlements DROP COLUMN IF EXISTS modo;

        DROP TABLE IF EXISTS commission_credit_adjustments;

        DROP INDEX IF EXISTS idx_eam_plan_id;
        DROP INDEX IF EXISTS idx_eam_company_cedula;
        DROP INDEX IF EXISTS idx_eam_company_emp_cod;
        DROP INDEX IF EXISTS idx_eam_company_periodo;
        DROP INDEX IF EXISTS uq_eam_company_legacy_id;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS sueldok_error;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS sueldok_synced_at;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS sueldok_sync_id;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS sueldok_sync_status;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS contramovimiento_id;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS anulado_at;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS anulado_motivo;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS anulado_por;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS anulado;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS cerrado_at;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS cerrado;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS plan_id;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS cuota_total;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS cuota_numero;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS fecha_vencimiento;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS fecha;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS periodo_ym;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS periodo_id;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS employee_nombre;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS employee_codigo;
        ALTER TABLE employee_account_movements DROP COLUMN IF EXISTS legacy_id;

        DROP TABLE IF EXISTS payroll_periods;
        """
    )
