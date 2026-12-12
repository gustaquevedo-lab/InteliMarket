"""Add marketing_customer_id and identificacion_origen to sales with coupon backfill.

Revision ID: 20261212190000
Revises: 20261212175200
Create Date: 2026-12-12 19:00:00
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261212190000"
down_revision = "20261212175200"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales", sa.Column("marketing_customer_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("sales", sa.Column("identificacion_origen", sa.String(30), nullable=True))
    op.create_index("ix_sales_marketing_customer_id", "sales", ["marketing_customer_id"])

    # Backfill 1: enlazar cupon_tickets pendientes cuyo nro_ticket coincide con sales.numero
    op.execute(sa.text("""
        UPDATE cupon_tickets ct
        SET sale_id = s.id,
            sincronizado = true
        FROM sales s
        WHERE ct.sale_id IS NULL
          AND ct.company_id = s.company_id
          AND UPPER(TRIM(ct.nro_ticket)) = UPPER(TRIM(s.numero));
    """))

    # Mapa temporal indexado (company_id, doc) para evitar nested-loops con REGEXP_REPLACE/LIKE
    op.execute(sa.text("""
        CREATE TEMP TABLE _tmp_cust_map ON COMMIT DROP AS
        SELECT DISTINCT ON (company_id, doc)
            company_id, doc, id AS cust_id
        FROM (
            SELECT company_id, LEFT(UPPER(REGEXP_REPLACE(ci, '[^a-zA-Z0-9]', '', 'g')), 20) AS doc, id
            FROM customers WHERE ci IS NOT NULL AND ci <> ''
            UNION ALL
            SELECT company_id, LEFT(UPPER(REGEXP_REPLACE(SPLIT_PART(ruc, '-', 1), '[^a-zA-Z0-9]', '', 'g')), 20) AS doc, id
            FROM customers WHERE ruc IS NOT NULL AND ruc <> ''
        ) x
        WHERE doc <> '';
    """))
    op.execute(sa.text("CREATE INDEX idx_tmp_cust_map_comp_doc ON _tmp_cust_map (company_id, doc);"))

    # Backfill 2: crear en customers los clientes de cupones faltantes vinculados a ventas Consumidor Final
    op.execute(sa.text("""
        INSERT INTO customers (
            id, company_id, tipo_persona, tipo, ruc, ci, razon_social,
            direccion, ciudad, telefono, activo, created_at, updated_at
        )
        SELECT DISTINCT ON (cc.company_id, LEFT(UPPER(REGEXP_REPLACE(cc.documento, '[^a-zA-Z0-9]', '', 'g')), 20))
            gen_random_uuid(),
            cc.company_id,
            'fisica',
            'cliente',
            LEFT(UPPER(REGEXP_REPLACE(cc.documento, '[^a-zA-Z0-9]', '', 'g')), 20),
            LEFT(UPPER(REGEXP_REPLACE(cc.documento, '[^a-zA-Z0-9]', '', 'g')), 20),
            LEFT(COALESCE(NULLIF(TRIM(cc.nombre), ''), 'CLIENTE EXTRA'), 255),
            cc.direccion,
            LEFT(COALESCE(NULLIF(TRIM(cc.ciudad), ''), 'Pedro Juan Caballero'), 100),
            LEFT(cc.telefono, 20),
            true,
            NOW(),
            NOW()
        FROM cupones_clientes cc
        JOIN cupon_tickets ct ON ct.cliente_id = cc.id AND ct.company_id = cc.company_id
        JOIN sales s ON s.id = ct.sale_id AND s.company_id = cc.company_id
        LEFT JOIN _tmp_cust_map m
          ON m.company_id = cc.company_id
         AND m.doc = LEFT(UPPER(REGEXP_REPLACE(COALESCE(cc.documento, ''), '[^a-zA-Z0-9]', '', 'g')), 20)
        WHERE (s.customer_id IS NULL OR s.customer_id = '00000000-0000-0000-0000-000000000001'::uuid)
          AND LENGTH(REGEXP_REPLACE(COALESCE(cc.documento, ''), '[^a-zA-Z0-9]', '', 'g')) >= 4
          AND m.cust_id IS NULL;
    """))

    # Incorporar los recien insertados al mapa temporal
    op.execute(sa.text("""
        INSERT INTO _tmp_cust_map (company_id, doc, cust_id)
        SELECT c.company_id, c.ci, c.id
        FROM customers c
        WHERE c.ci IS NOT NULL AND c.ci <> ''
          AND NOT EXISTS (
              SELECT 1 FROM _tmp_cust_map m WHERE m.company_id = c.company_id AND m.doc = c.ci
          );
    """))

    # Backfill 3: poblar marketing_customer_id en ventas Consumidor Final con cupón vinculado
    op.execute(sa.text("""
        UPDATE sales s
        SET marketing_customer_id = sub.cust_id,
            identificacion_origen = 'cupon_fallback'
        FROM (
            SELECT DISTINCT ON (ct.sale_id)
                ct.sale_id,
                m.cust_id
            FROM cupon_tickets ct
            JOIN cupones_clientes cc ON cc.id = ct.cliente_id AND cc.company_id = ct.company_id
            JOIN _tmp_cust_map m
              ON m.company_id = cc.company_id
             AND m.doc = LEFT(UPPER(REGEXP_REPLACE(COALESCE(cc.documento, ''), '[^a-zA-Z0-9]', '', 'g')), 20)
            WHERE ct.sale_id IS NOT NULL
            ORDER BY ct.sale_id, ct.created_at DESC
        ) sub
        WHERE s.id = sub.sale_id
          AND s.marketing_customer_id IS NULL
          AND (s.customer_id IS NULL OR s.customer_id = '00000000-0000-0000-0000-000000000001'::uuid);
    """))


def downgrade() -> None:
    op.drop_index("ix_sales_marketing_customer_id", table_name="sales")
    op.drop_column("sales", "identificacion_origen")
    op.drop_column("sales", "marketing_customer_id")
