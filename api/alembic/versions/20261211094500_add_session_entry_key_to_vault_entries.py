"""Add session_entry_key unique partial index to vault_entries

Revision ID: 20261211094500
Revises: 20261205194800
Create Date: 2026-12-11 09:45:00.000000
"""
from alembic import op

revision = "20261211094500"
down_revision = "20261205194800"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE vault_entries ADD COLUMN IF NOT EXISTS session_entry_key VARCHAR(120)"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_vault_entries_company_session_key "
        "ON vault_entries (company_id, session_entry_key) "
        "WHERE session_entry_key IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_vault_entries_company_session_key")
    op.execute("ALTER TABLE vault_entries DROP COLUMN IF EXISTS session_entry_key")
