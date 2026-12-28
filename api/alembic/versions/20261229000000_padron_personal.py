"""11-07: el padrón del personal guarda cargo, sucursal, depósito, tipo de vínculo, teléfono y fecha de ingreso."""
from alembic import op

revision = "20261229000000"
down_revision = "20261228235000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE employees
            ADD COLUMN IF NOT EXISTS cargo VARCHAR(60),
            ADD COLUMN IF NOT EXISTS sucursal VARCHAR(60),
            ADD COLUMN IF NOT EXISTS warehouse_id UUID,
            ADD COLUMN IF NOT EXISTS vinculo VARCHAR(30),
            ADD COLUMN IF NOT EXISTS telefono VARCHAR(25),
            ADD COLUMN IF NOT EXISTS fecha_ingreso DATE""")


def downgrade() -> None:
    op.execute("""ALTER TABLE employees DROP COLUMN IF EXISTS cargo, DROP COLUMN IF EXISTS sucursal, DROP COLUMN IF EXISTS warehouse_id,
        DROP COLUMN IF EXISTS vinculo, DROP COLUMN IF EXISTS telefono, DROP COLUMN IF EXISTS fecha_ingreso""")
