"""Credito 1.2: historial de cambios, autorizaciones previas de cheques y aprobaciones 3 niveles.

Revision ID: 20261225140000
Revises: 20261225130000
Create Date: 2026-12-25
"""
from alembic import op

revision = "20261225140000"
down_revision = "20261225130000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS credit_account_history (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id UUID NOT NULL,
            credit_account_id UUID NOT NULL REFERENCES credit_accounts(id),
            customer_id UUID NOT NULL,
            campo VARCHAR(50) NOT NULL,
            valor_anterior TEXT,
            valor_nuevo TEXT,
            motivo TEXT,
            changed_by UUID,
            created_at TIMESTAMPTZ DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS idx_cah_account ON credit_account_history(credit_account_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_cah_company ON credit_account_history(company_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS cheque_authorizations (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id UUID NOT NULL,
            customer_id UUID NOT NULL REFERENCES customers(id),
            numero VARCHAR(50) NOT NULL,
            banco VARCHAR(100),
            monto NUMERIC(15, 0) NOT NULL,
            fecha_cheque DATE,
            fecha_vencimiento DATE,
            estado VARCHAR(20) NOT NULL DEFAULT 'pendiente',
            check_id UUID REFERENCES checks(id),
            autorizado_por UUID NOT NULL,
            observaciones TEXT,
            created_at TIMESTAMPTZ DEFAULT now(),
            used_at TIMESTAMPTZ
        );
        CREATE INDEX IF NOT EXISTS idx_cheque_auth_lookup ON cheque_authorizations(company_id, customer_id, numero, estado);

        ALTER TABLE credit_approval_requests ALTER COLUMN sale_id DROP NOT NULL;
        ALTER TABLE credit_approval_requests ADD COLUMN IF NOT EXISTS order_id UUID;
        CREATE UNIQUE INDEX IF NOT EXISTS uq_car_order_id ON credit_approval_requests(order_id) WHERE order_id IS NOT NULL;
        ALTER TABLE credit_approval_requests ADD COLUMN IF NOT EXISTS nivel_requerido INTEGER NOT NULL DEFAULT 1;
        ALTER TABLE credit_approval_requests ADD COLUMN IF NOT EXISTS aprobado_por UUID;
        ALTER TABLE credit_approval_requests ADD COLUMN IF NOT EXISTS aprobado_nivel INTEGER;
        ALTER TABLE credit_approval_requests ADD COLUMN IF NOT EXISTS aprobado_at TIMESTAMPTZ;
        ALTER TABLE credit_approval_requests ADD COLUMN IF NOT EXISTS aprobado_motivo TEXT;
        ALTER TABLE credit_approval_requests ADD COLUMN IF NOT EXISTS aprobado_director_id UUID;
        ALTER TABLE credit_approval_requests ADD COLUMN IF NOT EXISTS aprobado_director_at TIMESTAMPTZ;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE credit_approval_requests DROP COLUMN IF EXISTS aprobado_director_at;
        ALTER TABLE credit_approval_requests DROP COLUMN IF EXISTS aprobado_director_id;
        ALTER TABLE credit_approval_requests DROP COLUMN IF EXISTS aprobado_motivo;
        ALTER TABLE credit_approval_requests DROP COLUMN IF EXISTS aprobado_at;
        ALTER TABLE credit_approval_requests DROP COLUMN IF EXISTS aprobado_nivel;
        ALTER TABLE credit_approval_requests DROP COLUMN IF EXISTS aprobado_por;
        ALTER TABLE credit_approval_requests DROP COLUMN IF EXISTS nivel_requerido;
        DROP INDEX IF EXISTS uq_car_order_id;
        ALTER TABLE credit_approval_requests DROP COLUMN IF EXISTS order_id;
        DROP TABLE IF EXISTS cheque_authorizations;
        DROP TABLE IF EXISTS credit_account_history;
        """
    )
