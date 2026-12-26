"""Un solo libro: las operaciones propias asientan en general_ledger_entries

Revision ID: 20261225240000
Revises: 20261225230000
"""
from alembic import op

revision = "20261225240000"
down_revision = "20261225230000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE general_ledger_entries ADD COLUMN IF NOT EXISTS doc_tipo VARCHAR(40)")
    op.execute("ALTER TABLE general_ledger_entries ADD COLUMN IF NOT EXISTS doc_id UUID")
    op.execute("ALTER TABLE general_ledger_entries ADD COLUMN IF NOT EXISTS doc_linea INTEGER")
    # lineas contables de la factura directa (sin recepcion)
    op.execute("ALTER TABLE supplier_invoices ADD COLUMN IF NOT EXISTS asiento_lineas JSONB")
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS uq_gle_documento
            ON general_ledger_entries(company_id, doc_tipo, doc_id, doc_linea) WHERE doc_id IS NOT NULL;
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS accounting_pending (
            company_id UUID NOT NULL,
            doc_tipo VARCHAR(40) NOT NULL,
            doc_id UUID NOT NULL,
            motivo VARCHAR(500),
            created_at TIMESTAMPTZ DEFAULT now(),
            PRIMARY KEY (company_id, doc_tipo, doc_id)
        );
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS accounting_pending")
    op.execute("ALTER TABLE supplier_invoices DROP COLUMN IF EXISTS asiento_lineas")
    op.execute("DROP INDEX IF EXISTS uq_gle_documento")
    op.execute("""
        ALTER TABLE general_ledger_entries DROP COLUMN IF EXISTS doc_linea;
        ALTER TABLE general_ledger_entries DROP COLUMN IF EXISTS doc_id;
        ALTER TABLE general_ledger_entries DROP COLUMN IF EXISTS doc_tipo;
    """)
