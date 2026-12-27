"""El tipo de las plantillas de WhatsApp era de 12 letras y las plantillas oficiales usan nombres mas largos.

Revision ID: 20261227100000
Revises: 20261226100000
Create Date: 2026-12-27
"""
from alembic import op

revision = "20261227100000"
down_revision = "20261226100000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE whatsapp_templates ALTER COLUMN tipo TYPE VARCHAR(50)")


def downgrade() -> None:
    op.execute("ALTER TABLE whatsapp_templates ALTER COLUMN tipo TYPE VARCHAR(12) USING left(tipo, 12)")
