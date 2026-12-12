"""Fix banco_emisor on 5 issued cheques linked to BANCO CONTINENTAL-CTE that had BANCO ITAU PARAGUAY.

Revision ID: 20261212175200
Revises: 20261212113500
Create Date: 2026-12-12 17:52:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261212175200"
down_revision = "20261212113500"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("""
        UPDATE cheques c
        SET banco_emisor = ba.banco
        FROM bank_accounts ba
        WHERE c.bank_account_id = ba.id
          AND c.company_id = '00000000-0000-0000-0000-000000000010'::uuid
          AND c.tipo_cheque = 'emitido'
          AND c.numero IN ('808353', '808354', '808355', '808356', '353750')
          AND c.banco_emisor LIKE '%ITA%';
    """))


def downgrade() -> None:
    pass
