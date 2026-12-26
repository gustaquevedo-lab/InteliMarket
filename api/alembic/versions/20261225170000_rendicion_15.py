"""Rendicion 1.5: cuentas contables por linea, autorizacion previa, empleado cta cte y tope 100.000.

Revision ID: 20261225170000
Revises: 20261225160000
Create Date: 2026-12-25
"""
from alembic import op

revision = "20261225170000"
down_revision = "20261225160000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE route_liquidation_items ALTER COLUMN tipo TYPE VARCHAR(30);
        ALTER TABLE route_liquidation_items ADD COLUMN IF NOT EXISTS account_code VARCHAR(30);
        ALTER TABLE route_liquidation_items ADD COLUMN IF NOT EXISTS account_name VARCHAR(150);

        ALTER TABLE route_sessions ADD COLUMN IF NOT EXISTS requiere_autorizacion BOOLEAN NOT NULL DEFAULT false;
        ALTER TABLE route_sessions ADD COLUMN IF NOT EXISTS cierre_virtual_at TIMESTAMPTZ;

        ALTER TABLE route_liquidations ADD COLUMN IF NOT EXISTS diferencia_aprobada_por UUID;
        ALTER TABLE route_liquidations ADD COLUMN IF NOT EXISTS diferencia_aprobada_motivo TEXT;
        ALTER TABLE route_liquidations ADD COLUMN IF NOT EXISTS employee_account_entry_id UUID;

        CREATE TABLE IF NOT EXISTS route_session_authorizations (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id UUID NOT NULL,
            route_session_id UUID NOT NULL REFERENCES route_sessions(id) ON DELETE CASCADE,
            snapshot_hash VARCHAR(64) NOT NULL,
            snapshot_montos JSONB NOT NULL,
            estado VARCHAR(20) NOT NULL DEFAULT 'pendiente',
            solicitado_por UUID NOT NULL,
            autorizado_por UUID,
            autorizado_at TIMESTAMPTZ,
            observaciones TEXT,
            created_at TIMESTAMPTZ DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS idx_rsa_session_estado ON route_session_authorizations(route_session_id, estado);

        CREATE TABLE IF NOT EXISTS employee_account_movements (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id UUID NOT NULL,
            employee_user_id UUID NOT NULL,
            cedula VARCHAR(30),
            tipo VARCHAR(30) NOT NULL,
            signo VARCHAR(10) NOT NULL,
            monto NUMERIC(15, 0) NOT NULL,
            route_session_id UUID,
            liquidation_id UUID,
            concepto TEXT,
            referencia VARCHAR(100),
            tercero_nombre VARCHAR(150),
            sueldok_synced BOOLEAN NOT NULL DEFAULT false,
            created_by UUID,
            created_at TIMESTAMPTZ DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS idx_eam_company_emp ON employee_account_movements(company_id, employee_user_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_eam_liq ON employee_account_movements(liquidation_id);

        UPDATE companies
        SET config = COALESCE(config, '{}'::jsonb) || '{"caja_max_diferencia": 100000}'::jsonb
        WHERE id = '00000000-0000-0000-0000-000000000010';
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS employee_account_movements;
        DROP TABLE IF EXISTS route_session_authorizations;
        ALTER TABLE route_liquidations DROP COLUMN IF EXISTS employee_account_entry_id;
        ALTER TABLE route_liquidations DROP COLUMN IF EXISTS diferencia_aprobada_motivo;
        ALTER TABLE route_liquidations DROP COLUMN IF EXISTS diferencia_aprobada_por;
        ALTER TABLE route_sessions DROP COLUMN IF EXISTS cierre_virtual_at;
        ALTER TABLE route_sessions DROP COLUMN IF EXISTS requiere_autorizacion;
        ALTER TABLE route_liquidation_items DROP COLUMN IF EXISTS account_name;
        ALTER TABLE route_liquidation_items DROP COLUMN IF EXISTS account_code;
        """
    )
