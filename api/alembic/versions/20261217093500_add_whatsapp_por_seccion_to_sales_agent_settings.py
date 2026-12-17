"""Add whatsapp_por_seccion JSONB column to sales_agent_settings.

Revision ID: 20261217093500
Revises: 20261216180000
Create Date: 2026-12-17 09:35:00
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261217093500"
down_revision = "20261216180000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE sales_agent_settings "
            "ADD COLUMN IF NOT EXISTS whatsapp_por_seccion JSONB DEFAULT '{}'::jsonb"
        )
    )


def downgrade() -> None:
    op.drop_column("sales_agent_settings", "whatsapp_por_seccion")
