"""Padrón de funcionarios, y el anticipo cargado en la caja apunta a la persona y sus cuotas (10-01, 10-02).

Revision ID: 20261227180000
Revises: 20261227170000
"""
from alembic import op

revision = "20261227180000"
down_revision = "20261227170000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.employees (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id uuid NOT NULL,
            codigo varchar(20) NOT NULL,
            nombre varchar(150) NOT NULL,
            cedula varchar(30),
            user_id uuid,
            activo boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (company_id, codigo)
        )""")
    op.execute("CREATE INDEX IF NOT EXISTS idx_employees_user ON public.employees (company_id, user_id)")
    op.execute("ALTER TABLE public.route_liquidation_items ADD COLUMN IF NOT EXISTS employee_codigo varchar(20)")
    op.execute("ALTER TABLE public.route_liquidation_items ADD COLUMN IF NOT EXISTS cuotas integer")


def downgrade() -> None:
    op.execute("ALTER TABLE public.route_liquidation_items DROP COLUMN IF EXISTS cuotas")
    op.execute("ALTER TABLE public.route_liquidation_items DROP COLUMN IF EXISTS employee_codigo")
    op.execute("DROP TABLE IF EXISTS public.employees")
