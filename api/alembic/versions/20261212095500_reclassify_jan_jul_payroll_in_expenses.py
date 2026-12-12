"""Reclassify Jan-Jul 2026 payroll and IPS expenses to PASIVO_PERIODO_ANTERIOR with accrued periodo_devengado.

Revision ID: 20261212095500
Revises: 20261211170500
Create Date: 2026-12-12 09:55:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261212095500"
down_revision = "20261211170500"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("""
        UPDATE expenses e
        SET naturaleza_economica = 'PASIVO_PERIODO_ANTERIOR',
            periodo_devengado = to_char((e.fecha_gasto - interval '1 month')::date, 'YYYY-MM')
        FROM (
            SELECT ex.id
            FROM expenses ex
            LEFT JOIN expense_categories ec ON ec.id = ex.category_id
            WHERE ex.fecha_gasto >= '2026-01-01'
              AND ex.fecha_gasto < '2026-08-01'
              AND COALESCE(ex.anulado, false) = false
              AND COALESCE(ex.es_anticipo_sueldo, false) = false
              AND ex.naturaleza_economica = 'OPEX_GASTO_OPERATIVO'
              AND COALESCE(ex.descripcion, '') NOT ILIKE '%anticipo%'
              AND COALESCE(ex.descripcion, '') NOT ILIKE '%adelanto%'
              AND (
                  COALESCE(ec.nombre, '') ILIKE '%SUELDOS Y JORNALES%'
                  OR COALESCE(ec.nombre, '') ILIKE '%APORTE PATRONAL IPS%'
                  OR COALESCE(ex.descripcion, '') ~* '\y(sueldos?|salarios?|ips)\y'
              )
        ) target
        WHERE e.id = target.id;
    """))


def downgrade() -> None:
    op.execute(sa.text("""
        UPDATE expenses e
        SET naturaleza_economica = 'OPEX_GASTO_OPERATIVO',
            periodo_devengado = NULL
        WHERE e.fecha_gasto >= '2026-01-01'
          AND e.fecha_gasto < '2026-08-01'
          AND e.naturaleza_economica = 'PASIVO_PERIODO_ANTERIOR'
          AND e.periodo_devengado = to_char((e.fecha_gasto - interval '1 month')::date, 'YYYY-MM');
    """))
