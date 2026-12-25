"""Devoluciones y notas 1.4: campos vendedor/descuento/sesion, QR NC y sin tope 48h en Distribuidora.

Revision ID: 20261225160000
Revises: 20261225150000
Create Date: 2026-12-25
"""
from alembic import op

revision = "20261225160000"
down_revision = "20261225150000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE returns ADD COLUMN IF NOT EXISTS vendedor_codigo VARCHAR(20);
        ALTER TABLE returns ADD COLUMN IF NOT EXISTS vendedor_nombre VARCHAR(150);
        ALTER TABLE returns ADD COLUMN IF NOT EXISTS es_descuento BOOLEAN NOT NULL DEFAULT false;
        ALTER TABLE returns ADD COLUMN IF NOT EXISTS route_session_id UUID;

        ALTER TABLE notas_credito_debito ADD COLUMN IF NOT EXISTS link_qr TEXT;
        ALTER TABLE notas_credito_debito ADD COLUMN IF NOT EXISTS vendedor_codigo VARCHAR(20);
        ALTER TABLE notas_credito_debito ADD COLUMN IF NOT EXISTS es_descuento BOOLEAN NOT NULL DEFAULT false;

        -- Regla 03-17: quitar tope 48h SOLO en Distribuidora Casa Gonzalito (Supermercado sigue con 48h default).
        UPDATE companies
        SET config = COALESCE(config, '{}'::jsonb) || '{"returns_max_hours": 0}'::jsonb
        WHERE id = '00000000-0000-0000-0000-000000000010';
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE notas_credito_debito DROP COLUMN IF EXISTS es_descuento;
        ALTER TABLE notas_credito_debito DROP COLUMN IF EXISTS vendedor_codigo;
        ALTER TABLE notas_credito_debito DROP COLUMN IF EXISTS link_qr;
        ALTER TABLE returns DROP COLUMN IF EXISTS route_session_id;
        ALTER TABLE returns DROP COLUMN IF EXISTS es_descuento;
        ALTER TABLE returns DROP COLUMN IF EXISTS vendedor_nombre;
        ALTER TABLE returns DROP COLUMN IF EXISTS vendedor_codigo;
        """
    )
