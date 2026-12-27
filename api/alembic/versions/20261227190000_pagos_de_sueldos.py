"""Órdenes de pago de sueldos, aguinaldo, liquidaciones y anticipos aprobados en SueldOK.

Revision ID: 20261227190000
Revises: 20261227180000
"""
from alembic import op

revision = "20261227190000"
down_revision = "20261227180000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.payroll_payment_orders (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id uuid NOT NULL,
            numero varchar(30) NOT NULL,
            tipo varchar(20) NOT NULL CHECK (tipo IN ('sueldos', 'aguinaldo', 'liquidacion', 'anticipo')),
            clave varchar(100) NOT NULL,
            medio varchar(20) NOT NULL CHECK (medio IN ('transferencia', 'efectivo', 'cheque')),
            concepto varchar(300) NOT NULL,
            monto numeric(15, 0) NOT NULL CHECK (monto >= 0),
            personas jsonb NOT NULL,
            lineas jsonb NOT NULL,
            movimientos jsonb NOT NULL DEFAULT '[]',
            sueldok_tipo varchar(20),
            sueldok_id varchar(100),
            sueldok_estado varchar(20) NOT NULL DEFAULT 'sin_avisar',
            sueldok_error varchar(300),
            estado varchar(20) NOT NULL DEFAULT 'registrada' CHECK (estado IN ('registrada', 'pagada', 'anulada')),
            bank_account_id uuid REFERENCES public.bank_accounts(id),
            fecha_pago date,
            referencia varchar(100),
            motivo_anulacion varchar(300),
            created_by uuid,
            paid_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (company_id, numero)
        )""")
    op.execute("""CREATE UNIQUE INDEX IF NOT EXISTS uq_payroll_payment_orders_vigente
                  ON public.payroll_payment_orders (company_id, tipo, clave, medio) WHERE estado <> 'anulada'""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.payroll_payment_orders")
