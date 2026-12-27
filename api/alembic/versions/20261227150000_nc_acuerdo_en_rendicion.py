"""Las notas de credito por acuerdo se reclaman al proveedor en la rendicion de actividades (08-18).

Revision ID: 20261227150000
Revises: 20261227140000
"""
from alembic import op

revision = "20261227150000"
down_revision = "20261227140000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.credit_notes ADD COLUMN IF NOT EXISTS actividad_rendicion_id uuid REFERENCES public.actividad_rendiciones(id)")


def downgrade() -> None:
    op.execute("ALTER TABLE public.credit_notes DROP COLUMN IF EXISTS actividad_rendicion_id")
