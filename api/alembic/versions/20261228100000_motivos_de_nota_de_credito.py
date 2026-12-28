"""Motivos de las notas de crédito por empresa, con la marca de mercadería o descuento.

Revision ID: 20261228100000
Revises: 20261227190000
"""
from alembic import op

revision = "20261228100000"
down_revision = "20261227190000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.return_reasons (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id uuid NOT NULL,
            codigo varchar(50) NOT NULL,
            nombre varchar(150) NOT NULL,
            es_descuento boolean NOT NULL DEFAULT false,
            legacy_id integer,
            activo boolean NOT NULL DEFAULT true,
            UNIQUE (company_id, codigo)
        )""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.return_reasons")
