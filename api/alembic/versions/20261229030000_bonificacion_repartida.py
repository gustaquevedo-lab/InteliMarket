"""Actividades de bonificación traídas del legacy: descuento repartido, salvo las que siempre se vendieron como línea regalada

Revision ID: 20261229030000
Revises: 20261229020000
"""
from alembic import op

revision = "20261229030000"
down_revision = "20261229020000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        UPDATE actividades SET valoriza_bonificacion = 'descuento_repartido'
         WHERE tipo = 'bonificacion' AND legacy_id IS NOT NULL AND valoriza_bonificacion = 'lista'
           AND (company_id, nombre) NOT IN (
               SELECT a.company_id, a.nombre FROM actividades a JOIN sale_items si ON si.actividad_id = a.id
                WHERE a.tipo = 'bonificacion' GROUP BY 1, 2
               HAVING bool_and(si.descuento_monto >= si.cantidad * si.precio_unitario))
    """)


def downgrade() -> None:
    op.execute("UPDATE actividades SET valoriza_bonificacion = 'lista' WHERE valoriza_bonificacion = 'descuento_repartido' AND legacy_id IS NOT NULL")
