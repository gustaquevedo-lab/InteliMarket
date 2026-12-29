"""Existencia, lotes, movimientos, traslados y ajustes con hasta tres decimales (03-21). Los enteros que hay quedan iguales."""
from alembic import op

revision = "20261229090000"
down_revision = "20261229085000"
branch_labels = None
depends_on = None

COLUMNAS = {
    "stock": ("cantidad", "cantidad_reservada"),
    "stock_lots": ("cantidad", "cantidad_disponible"),
    "inventory_movements": ("cantidad",),
    "stock_transfer_items": ("cantidad_enviada", "cantidad_recibida"),
    "inventory_adjustment_items": ("cantidad_sistema", "cantidad_fisica", "diferencia"),  # el modelo ya las creía con decimales
}


def _tipo(tipo: str, valor: str) -> None:
    for tabla, columnas in COLUMNAS.items():
        op.execute(f"ALTER TABLE {tabla} " + ", ".join(f"ALTER COLUMN {c} TYPE {tipo} USING {valor.format(c=c)}" for c in columnas))


def upgrade() -> None:
    _tipo("numeric(15,3)", "{c}::numeric(15,3)")


def downgrade() -> None:
    _tipo("integer", "round({c})::integer")
