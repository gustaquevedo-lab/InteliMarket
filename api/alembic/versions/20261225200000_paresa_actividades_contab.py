"""Etapa 2.3-2.5: PARESA, equipos de frio, actividades participacion/attrib, y contabilidad.

Revision ID: 20261225200000
Revises: 20261225190000
Create Date: 2026-12-25
"""
from alembic import op

revision = "20261225200000"
down_revision = "20261225190000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        -- 1. PARESA (2.3)
        ALTER TABLE products ADD COLUMN IF NOT EXISTS codisap VARCHAR(40);
        ALTER TABLE products ADD COLUMN IF NOT EXISTS cuenta_servicio VARCHAR(30);

        ALTER TABLE customers ADD COLUMN IF NOT EXISTS codigo_legacy VARCHAR(20);
        ALTER TABLE customers ADD COLUMN IF NOT EXISTS cod_ramo VARCHAR(20);
        ALTER TABLE customers ADD COLUMN IF NOT EXISTS ramo_nombre VARCHAR(120);
        ALTER TABLE customers ADD COLUMN IF NOT EXISTS cod_subramo VARCHAR(20);
        ALTER TABLE customers ADD COLUMN IF NOT EXISTS subramo_nombre VARCHAR(120);
        ALTER TABLE customers ADD COLUMN IF NOT EXISTS paresa_localidad_cod VARCHAR(20);
        ALTER TABLE customers ADD COLUMN IF NOT EXISTS paresa_localidad VARCHAR(120);
        ALTER TABLE customers ADD COLUMN IF NOT EXISTS paresa_parclie VARCHAR(20);
        ALTER TABLE customers ADD COLUMN IF NOT EXISTS paresa_vendedor_cod VARCHAR(20);
        ALTER TABLE customers ADD COLUMN IF NOT EXISTS paresa_zona_cod VARCHAR(20);
        ALTER TABLE customers ADD COLUMN IF NOT EXISTS paresa_zona VARCHAR(120);

        ALTER TABLE sales_routes ADD COLUMN IF NOT EXISTS division_id INTEGER;

        CREATE TABLE IF NOT EXISTS customer_cold_equipment (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id UUID NOT NULL,
            legacy_id INTEGER UNIQUE,
            customer_id UUID,
            codigo_interno VARCHAR(80),
            codigo_barra VARCHAR(80),
            numero_serie VARCHAR(80),
            tipo_equipo VARCHAR(80),
            marca VARCHAR(80),
            logo VARCHAR(80),
            localidad VARCHAR(120),
            fecha_entrega DATE,
            funcionario_codigo VARCHAR(20),
            activo BOOLEAN NOT NULL DEFAULT true,
            created_at TIMESTAMPTZ DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS idx_cce_company_cust ON customer_cold_equipment(company_id, customer_id);

        CREATE TABLE IF NOT EXISTS paresa_export_batches (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id UUID NOT NULL,
            fecha_cierre DATE NOT NULL,
            tipo_archivo VARCHAR(40) NOT NULL,
            nombre_archivo VARCHAR(120) NOT NULL,
            route_session_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            legacy_caja_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            filas INTEGER NOT NULL DEFAULT 0,
            monto_total NUMERIC(18, 0) NOT NULL DEFAULT 0,
            cajas_total NUMERIC(14, 2) NOT NULL DEFAULT 0,
            created_by UUID,
            created_at TIMESTAMPTZ DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS idx_peb_company_fecha ON paresa_export_batches(company_id, fecha_cierre DESC);

        -- 2. Actividades (2.4)
        ALTER TABLE actividades ADD COLUMN IF NOT EXISTS participacion NUMERIC(5, 2) NOT NULL DEFAULT 100;
        ALTER TABLE actividades ADD COLUMN IF NOT EXISTS attrib INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE actividades ADD COLUMN IF NOT EXISTS referencia_proveedor VARCHAR(80);

        -- 3. Contabilidad (2.5)
        ALTER TABLE suppliers ADD COLUMN IF NOT EXISTS cuenta_contable VARCHAR(30);

        CREATE TABLE IF NOT EXISTS accounting_role_mappings (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id UUID NOT NULL,
            role_key VARCHAR(80) NOT NULL,
            descripcion VARCHAR(150),
            account_code VARCHAR(30) NOT NULL,
            legacy_id INTEGER,
            UNIQUE(company_id, role_key)
        );

        ALTER TABLE general_ledger_entries ADD COLUMN IF NOT EXISTS grupo_comprobante INTEGER;
        ALTER TABLE general_ledger_entries ADD COLUMN IF NOT EXISTS fecha_doc DATE;
        ALTER TABLE general_ledger_entries ADD COLUMN IF NOT EXISTS legacy_caja_id INTEGER;
        ALTER TABLE general_ledger_entries ADD COLUMN IF NOT EXISTS legacy_id INTEGER;
        CREATE INDEX IF NOT EXISTS idx_gle_company_fechadoc ON general_ledger_entries(company_id, fecha_doc);
        CREATE INDEX IF NOT EXISTS idx_gle_company_grupo ON general_ledger_entries(company_id, grupo_comprobante);
        CREATE UNIQUE INDEX IF NOT EXISTS uq_gle_company_legacy_id
            ON general_ledger_entries(company_id, legacy_id) WHERE legacy_id IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS uq_gle_company_legacy_id;
        DROP INDEX IF EXISTS idx_gle_company_grupo;
        DROP INDEX IF EXISTS idx_gle_company_fechadoc;
        ALTER TABLE general_ledger_entries DROP COLUMN IF EXISTS legacy_id;
        ALTER TABLE general_ledger_entries DROP COLUMN IF EXISTS legacy_caja_id;
        ALTER TABLE general_ledger_entries DROP COLUMN IF EXISTS fecha_doc;
        ALTER TABLE general_ledger_entries DROP COLUMN IF EXISTS grupo_comprobante;
        DROP TABLE IF EXISTS accounting_role_mappings;
        ALTER TABLE suppliers DROP COLUMN IF EXISTS cuenta_contable;
        ALTER TABLE actividades DROP COLUMN IF EXISTS referencia_proveedor;
        ALTER TABLE actividades DROP COLUMN IF EXISTS attrib;
        ALTER TABLE actividades DROP COLUMN IF EXISTS participacion;
        DROP TABLE IF EXISTS paresa_export_batches;
        DROP TABLE IF EXISTS customer_cold_equipment;
        ALTER TABLE sales_routes DROP COLUMN IF EXISTS division_id;
        ALTER TABLE customers DROP COLUMN IF EXISTS paresa_zona;
        ALTER TABLE customers DROP COLUMN IF EXISTS paresa_zona_cod;
        ALTER TABLE customers DROP COLUMN IF EXISTS paresa_vendedor_cod;
        ALTER TABLE customers DROP COLUMN IF EXISTS paresa_parclie;
        ALTER TABLE customers DROP COLUMN IF EXISTS paresa_localidad;
        ALTER TABLE customers DROP COLUMN IF EXISTS paresa_localidad_cod;
        ALTER TABLE customers DROP COLUMN IF EXISTS subramo_nombre;
        ALTER TABLE customers DROP COLUMN IF EXISTS cod_subramo;
        ALTER TABLE customers DROP COLUMN IF EXISTS ramo_nombre;
        ALTER TABLE customers DROP COLUMN IF EXISTS cod_ramo;
        ALTER TABLE customers DROP COLUMN IF EXISTS codigo_legacy;
        ALTER TABLE products DROP COLUMN IF EXISTS cuenta_servicio;
        ALTER TABLE products DROP COLUMN IF EXISTS codisap;
        """
    )
