"""Cobros y tesoreria 1.6 + producto servicio 1.7.

Revision ID: 20261225180000
Revises: 20261225170000
Create Date: 2026-12-25
"""
from alembic import op

revision = "20261225180000"
down_revision = "20261225170000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        -- 1. Checks (05-06, 05-08, 05-10, 05-12)
        ALTER TABLE checks ADD COLUMN IF NOT EXISTS es_diferido BOOLEAN NOT NULL DEFAULT true;
        ALTER TABLE checks ADD COLUMN IF NOT EXISTS plaza VARCHAR(80);
        ALTER TABLE checks ADD COLUMN IF NOT EXISTS cobrador_id UUID;
        ALTER TABLE checks ADD COLUMN IF NOT EXISTS route_session_id UUID;
        ALTER TABLE checks ADD COLUMN IF NOT EXISTS receivable_payment_id UUID;
        ALTER TABLE checks ADD COLUMN IF NOT EXISTS bank_deposit_id UUID;
        ALTER TABLE checks ADD COLUMN IF NOT EXISTS monto_cobrado NUMERIC(15, 0) NOT NULL DEFAULT 0;

        UPDATE checks
        SET es_diferido = false
        WHERE tipo = 'pagare' OR estado = 'rechazado';

        -- 2. Factura firmada autorizada por cliente (05-03)
        ALTER TABLE customers ADD COLUMN IF NOT EXISTS factura_firmada_autorizada BOOLEAN NOT NULL DEFAULT false;

        -- 3. Cobros AR: sesion de caja y anulacion (05-04, 05-05)
        ALTER TABLE receivable_payments ADD COLUMN IF NOT EXISTS route_session_id UUID;
        ALTER TABLE receivable_payments ADD COLUMN IF NOT EXISTS anulado BOOLEAN NOT NULL DEFAULT false;
        ALTER TABLE receivable_payments ADD COLUMN IF NOT EXISTS anulado_por UUID;
        ALTER TABLE receivable_payments ADD COLUMN IF NOT EXISTS anulado_motivo TEXT;
        ALTER TABLE receivable_payments ADD COLUMN IF NOT EXISTS anulado_at TIMESTAMPTZ;

        -- 4. Sucursal en cajas de ruta y marcas de deposito/cierre global (04-15, 04-16, 04-22, 05-20, 05-22)
        ALTER TABLE route_sessions ADD COLUMN IF NOT EXISTS sucursal VARCHAR(20) NOT NULL DEFAULT '1';
        ALTER TABLE route_liquidations ADD COLUMN IF NOT EXISTS bank_deposit_id UUID;
        ALTER TABLE route_liquidations ADD COLUMN IF NOT EXISTS global_closing_id UUID;

        -- 5. Cuentas bancarias reales Casa Gonzalito (05-25) + deposito bancario enriquecido (05-20)
        ALTER TABLE bank_accounts ADD COLUMN IF NOT EXISTS account_code VARCHAR(30);

        UPDATE bank_accounts SET account_code = '1117'
        WHERE company_id = '00000000-0000-0000-0000-000000000010' AND numero_cuenta = '12911065001' AND account_code IS NULL;
        UPDATE bank_accounts SET account_code = '11115'
        WHERE company_id = '00000000-0000-0000-0000-000000000010' AND numero_cuenta = '38230022656705' AND account_code IS NULL;
        UPDATE bank_accounts SET account_code = '1114'
        WHERE company_id = '00000000-0000-0000-0000-000000000010' AND numero_cuenta = '427772' AND account_code IS NULL;
        UPDATE bank_accounts SET account_code = '11113'
        WHERE company_id = '00000000-0000-0000-0000-000000000010' AND numero_cuenta = '2900025096' AND account_code IS NULL;
        UPDATE bank_accounts SET account_code = '11116'
        WHERE company_id = '00000000-0000-0000-0000-000000000010' AND numero_cuenta = '380032728509' AND account_code IS NULL;

        INSERT INTO bank_accounts (company_id, banco, tipo, numero_cuenta, moneda, saldo_inicial, saldo_actual, titular, activo, account_code)
        SELECT '00000000-0000-0000-0000-000000000010', 'Interfisa Banco', 'corriente', '239049590', 'PYG', 0, 0, 'CASA GONZALITO S.R.L.', true, '11117'
        WHERE NOT EXISTS (
            SELECT 1 FROM bank_accounts
            WHERE company_id = '00000000-0000-0000-0000-000000000010' AND numero_cuenta = '239049590'
        );

        INSERT INTO bank_accounts (company_id, banco, tipo, numero_cuenta, moneda, saldo_inicial, saldo_actual, titular, activo, account_code)
        SELECT '00000000-0000-0000-0000-000000000010', 'Interfisa Banco', 'corriente', '231049591', 'PYG', 0, 0, 'CASA GONZALITO S.R.L.', true, '11118'
        WHERE NOT EXISTS (
            SELECT 1 FROM bank_accounts
            WHERE company_id = '00000000-0000-0000-0000-000000000010' AND numero_cuenta = '231049591'
        );

        ALTER TABLE bank_deposits ADD COLUMN IF NOT EXISTS bank_account_id UUID;
        ALTER TABLE bank_deposits ADD COLUMN IF NOT EXISTS check_ids JSONB NOT NULL DEFAULT '[]'::jsonb;
        ALTER TABLE bank_deposits ADD COLUMN IF NOT EXISTS monto_menudo NUMERIC(18, 0) NOT NULL DEFAULT 0;
        ALTER TABLE bank_deposits ADD COLUMN IF NOT EXISTS global_closing_id UUID;
        ALTER TABLE bank_deposits ADD COLUMN IF NOT EXISTS journal_entry_id UUID;

        -- 6. Cierre global de tesoreria (04-15, 04-17, 05-22)
        CREATE TABLE IF NOT EXISTS treasury_global_closings (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id UUID NOT NULL,
            grupo_numero INTEGER NOT NULL,
            sucursal VARCHAR(20) NOT NULL DEFAULT '1',
            fecha DATE NOT NULL,
            total_efectivo NUMERIC(18, 0) NOT NULL DEFAULT 0,
            total_cheques NUMERIC(18, 0) NOT NULL DEFAULT 0,
            total_depositado NUMERIC(18, 0) NOT NULL DEFAULT 0,
            route_liquidation_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            bank_deposit_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            journal_entry_id UUID,
            estado VARCHAR(20) NOT NULL DEFAULT 'cerrado',
            cerrado_por UUID NOT NULL,
            revertido_por UUID,
            revertido_motivo TEXT,
            revertido_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS idx_tgc_company_suc_grupo
            ON treasury_global_closings(company_id, sucursal, grupo_numero DESC);

        -- 7. Producto servicio libre para facturas de servicio desde caja (1.7 / H7)
        INSERT INTO products (company_id, sku, nombre, tipo, tipo_producto, tipo_venta, unidad_medida, iva_tasa, activo)
        SELECT '00000000-0000-0000-0000-000000000010', 'SERVICIO-CAJA', 'Servicio / Concepto Libre', 'servicio', 'servicio', 'servicio', 'UNI', 10, true
        WHERE NOT EXISTS (
            SELECT 1 FROM products
            WHERE company_id = '00000000-0000-0000-0000-000000000010' AND sku = 'SERVICIO-CAJA'
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS treasury_global_closings;
        ALTER TABLE bank_deposits DROP COLUMN IF EXISTS journal_entry_id;
        ALTER TABLE bank_deposits DROP COLUMN IF EXISTS global_closing_id;
        ALTER TABLE bank_deposits DROP COLUMN IF EXISTS monto_menudo;
        ALTER TABLE bank_deposits DROP COLUMN IF EXISTS check_ids;
        ALTER TABLE bank_deposits DROP COLUMN IF EXISTS bank_account_id;
        ALTER TABLE bank_accounts DROP COLUMN IF EXISTS account_code;
        ALTER TABLE route_liquidations DROP COLUMN IF EXISTS global_closing_id;
        ALTER TABLE route_liquidations DROP COLUMN IF EXISTS bank_deposit_id;
        ALTER TABLE route_sessions DROP COLUMN IF EXISTS sucursal;
        ALTER TABLE receivable_payments DROP COLUMN IF EXISTS anulado_at;
        ALTER TABLE receivable_payments DROP COLUMN IF EXISTS anulado_motivo;
        ALTER TABLE receivable_payments DROP COLUMN IF EXISTS anulado_por;
        ALTER TABLE receivable_payments DROP COLUMN IF EXISTS anulado;
        ALTER TABLE receivable_payments DROP COLUMN IF EXISTS route_session_id;
        ALTER TABLE customers DROP COLUMN IF EXISTS factura_firmada_autorizada;
        ALTER TABLE checks DROP COLUMN IF EXISTS monto_cobrado;
        ALTER TABLE checks DROP COLUMN IF EXISTS bank_deposit_id;
        ALTER TABLE checks DROP COLUMN IF EXISTS receivable_payment_id;
        ALTER TABLE checks DROP COLUMN IF EXISTS route_session_id;
        ALTER TABLE checks DROP COLUMN IF EXISTS cobrador_id;
        ALTER TABLE checks DROP COLUMN IF EXISTS plaza;
        ALTER TABLE checks DROP COLUMN IF EXISTS es_diferido;
        """
    )
