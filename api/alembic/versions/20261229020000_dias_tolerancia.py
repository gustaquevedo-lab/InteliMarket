"""02-03: días de atraso que se toleran a cada cliente antes de retenerle un pedido a crédito.

En Columbia es `clientes.DIASCRED`, aparte del plazo de la factura. 0 = lo general (5 días). Vacío = se usa el plazo."""
from alembic import op

revision = "20261229020000"
down_revision = "20261229010000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE credit_accounts ADD COLUMN IF NOT EXISTS dias_tolerancia INTEGER")


def downgrade() -> None:
    op.execute("ALTER TABLE credit_accounts DROP COLUMN IF EXISTS dias_tolerancia")
