"""11-01 y 11-05: los datos de la ficha de cliente y de producto que Columbia tiene y acá faltaban."""
from alembic import op

revision = "20261228235000"
down_revision = "20261228233000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE customers
            ADD COLUMN IF NOT EXISTS barrio VARCHAR(60),
            ADD COLUMN IF NOT EXISTS zona VARCHAR(60),
            ADD COLUMN IF NOT EXISTS canal_venta VARCHAR(40),
            ADD COLUMN IF NOT EXISTS categoria_cliente VARCHAR(10),
            ADD COLUMN IF NOT EXISTS contribuyente VARCHAR(120),
            ADD COLUMN IF NOT EXISTS telefono2 VARCHAR(25),
            ADD COLUMN IF NOT EXISTS observacion TEXT""")
    # el legacy guarda hasta 25: los más largos se cortaban
    op.execute("ALTER TABLE customers ALTER COLUMN telefono TYPE VARCHAR(25)")
    op.execute("""
        ALTER TABLE products
            ADD COLUMN IF NOT EXISTS cajas_por_piso INTEGER,
            ADD COLUMN IF NOT EXISTS peso_bruto_kg NUMERIC(10,3),
            ADD COLUMN IF NOT EXISTS comision NUMERIC(6,2),
            ADD COLUMN IF NOT EXISTS referencia_proveedor VARCHAR(255),
            ADD COLUMN IF NOT EXISTS presentacion VARCHAR(100),
            ADD COLUMN IF NOT EXISTS envase_retornable BOOLEAN NOT NULL DEFAULT false""")


def downgrade() -> None:
    op.execute("""ALTER TABLE customers DROP COLUMN IF EXISTS barrio, DROP COLUMN IF EXISTS zona, DROP COLUMN IF EXISTS canal_venta,
        DROP COLUMN IF EXISTS categoria_cliente, DROP COLUMN IF EXISTS contribuyente, DROP COLUMN IF EXISTS telefono2, DROP COLUMN IF EXISTS observacion""")
    op.execute("""ALTER TABLE products DROP COLUMN IF EXISTS cajas_por_piso, DROP COLUMN IF EXISTS peso_bruto_kg, DROP COLUMN IF EXISTS comision,
        DROP COLUMN IF EXISTS referencia_proveedor, DROP COLUMN IF EXISTS presentacion, DROP COLUMN IF EXISTS envase_retornable""")
