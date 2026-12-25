"""Carga y facturacion 1.3: viajes multiples, chofer/ayudante, romaneo, caja por carga y secuencias fiscales.

Revision ID: 20261225150000
Revises: 20261225140000
Create Date: 2026-12-25
"""
from alembic import op

revision = "20261225150000"
down_revision = "20261225140000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE trips DROP CONSTRAINT IF EXISTS uq_trip_cobrador_fecha;
        ALTER TABLE trips ADD COLUMN IF NOT EXISTS chofer_id UUID;
        ALTER TABLE trips ADD COLUMN IF NOT EXISTS chofer_nombre VARCHAR(150);
        ALTER TABLE trips ADD COLUMN IF NOT EXISTS ayudante_id UUID;
        ALTER TABLE trips ADD COLUMN IF NOT EXISTS ayudante_nombre VARCHAR(150);
        ALTER TABLE trips ADD COLUMN IF NOT EXISTS warehouse_id UUID;
        ALTER TABLE trips ADD COLUMN IF NOT EXISTS punto_emision VARCHAR(10);
        ALTER TABLE trips ADD COLUMN IF NOT EXISTS total_monto NUMERIC(15, 0) DEFAULT 0;
        ALTER TABLE trips ADD COLUMN IF NOT EXISTS orden_carga_impresa BOOLEAN NOT NULL DEFAULT false;
        ALTER TABLE trips ADD COLUMN IF NOT EXISTS facturado_at TIMESTAMPTZ;
        ALTER TABLE trips ADD COLUMN IF NOT EXISTS observaciones TEXT;

        ALTER TABLE route_sessions ADD COLUMN IF NOT EXISTS monto_a_rendir NUMERIC(15, 0) NOT NULL DEFAULT 0;
        ALTER TABLE route_sessions ADD COLUMN IF NOT EXISTS observaciones TEXT;

        ALTER TABLE sales ADD COLUMN IF NOT EXISTS trip_id UUID;
        ALTER TABLE sales ADD COLUMN IF NOT EXISTS route_session_id UUID;
        ALTER TABLE sales ADD COLUMN IF NOT EXISTS fecha_vencimiento DATE;

        -- Seed fiscal idempotente para Casa Gonzalito (03-06)
        INSERT INTO fiscal_config (company_id, modo_emision, timbrado_id, punto_emision, sifen_env)
        SELECT '00000000-0000-0000-0000-000000000010', 'electronico', t.id, '001', 'test'
        FROM sifen_timbrados t
        WHERE t.company_id = '00000000-0000-0000-0000-000000000010' AND t.activo = true
          AND NOT EXISTS (SELECT 1 FROM fiscal_config fc WHERE fc.company_id = '00000000-0000-0000-0000-000000000010')
        ORDER BY t.fecha_fin DESC, t.id
        LIMIT 1;

        INSERT INTO punto_emision_secuencias (company_id, timbrado_id, establecimiento, punto_emision, tipo_documento, numero_actual, numero_final, activo)
        SELECT '00000000-0000-0000-0000-000000000010', t.id, '001', '001', 'factura', 306460, 9999999, true
        FROM sifen_timbrados t
        WHERE t.company_id = '00000000-0000-0000-0000-000000000010' AND t.activo = true
          AND NOT EXISTS (
              SELECT 1 FROM punto_emision_secuencias p
              WHERE p.company_id = '00000000-0000-0000-0000-000000000010'
                AND p.establecimiento = '001' AND p.punto_emision = '001' AND p.tipo_documento = 'factura'
          )
        ORDER BY t.fecha_fin DESC, t.id
        LIMIT 1;

        INSERT INTO punto_emision_secuencias (company_id, timbrado_id, establecimiento, punto_emision, tipo_documento, numero_actual, numero_final, activo)
        SELECT '00000000-0000-0000-0000-000000000010', t.id, '001', '001', 'nota_credito', 53502, 9999999, true
        FROM sifen_timbrados t
        WHERE t.company_id = '00000000-0000-0000-0000-000000000010' AND t.activo = true
          AND NOT EXISTS (
              SELECT 1 FROM punto_emision_secuencias p
              WHERE p.company_id = '00000000-0000-0000-0000-000000000010'
                AND p.establecimiento = '001' AND p.punto_emision = '001' AND p.tipo_documento = 'nota_credito'
          )
        ORDER BY t.fecha_fin DESC, t.id
        LIMIT 1;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE sales DROP COLUMN IF EXISTS fecha_vencimiento;
        ALTER TABLE sales DROP COLUMN IF EXISTS route_session_id;
        ALTER TABLE sales DROP COLUMN IF EXISTS trip_id;
        ALTER TABLE route_sessions DROP COLUMN IF EXISTS observaciones;
        ALTER TABLE route_sessions DROP COLUMN IF EXISTS monto_a_rendir;
        ALTER TABLE trips DROP COLUMN IF EXISTS observaciones;
        ALTER TABLE trips DROP COLUMN IF EXISTS facturado_at;
        ALTER TABLE trips DROP COLUMN IF EXISTS orden_carga_impresa;
        ALTER TABLE trips DROP COLUMN IF EXISTS total_monto;
        ALTER TABLE trips DROP COLUMN IF EXISTS punto_emision;
        ALTER TABLE trips DROP COLUMN IF EXISTS warehouse_id;
        ALTER TABLE trips DROP COLUMN IF EXISTS ayudante_nombre;
        ALTER TABLE trips DROP COLUMN IF EXISTS ayudante_id;
        ALTER TABLE trips DROP COLUMN IF EXISTS chofer_nombre;
        ALTER TABLE trips DROP COLUMN IF EXISTS chofer_id;
        """
    )
