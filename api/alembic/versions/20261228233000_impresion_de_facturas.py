"""03-11: cada impresión de una factura queda registrada (quién, cuándo, cuántas copias)."""
from alembic import op

revision = "20261228233000"
down_revision = "20261228230000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS sale_prints (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id UUID NOT NULL,
            sale_id UUID NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
            user_id UUID,
            copias INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )""")
    # la usaba la emisión electrónica pero ninguna migración la creaba
    op.execute("ALTER TABLE sales ADD COLUMN IF NOT EXISTS link_qr TEXT")
    op.execute("CREATE INDEX IF NOT EXISTS ix_sale_prints_sale ON sale_prints (sale_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS sale_prints")
