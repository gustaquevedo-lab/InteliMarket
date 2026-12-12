"""Add reactions and quoted reply columns to whatsapp_messages.

Revision ID: 20261212111500
Revises: 20261212105000
Create Date: 20261212 11:15:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261212111500"
down_revision = "20261212105000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("""
        ALTER TABLE whatsapp_messages
        ADD COLUMN IF NOT EXISTS reactions JSONB DEFAULT '{}'::jsonb,
        ADD COLUMN IF NOT EXISTS reply_to_message_id VARCHAR(100),
        ADD COLUMN IF NOT EXISTS reply_to_content TEXT;
    """))


def downgrade() -> None:
    op.execute(sa.text("""
        ALTER TABLE whatsapp_messages
        DROP COLUMN IF EXISTS reactions,
        DROP COLUMN IF EXISTS reply_to_message_id,
        DROP COLUMN IF EXISTS reply_to_content;
    """))
