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

    # Backfill 2: crear en customers los clientes de cupones que aun no existan en customers
    # y tengan al menos un ticket vinculado a una venta Consumidor Final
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
        WHERE (s.customer_id IS NULL OR s.customer_id = '00000000-0000-0000-0000-000000000001'::uuid)
          AND LENGTH(REGEXP_REPLACE(COALESCE(cc.documento, ''), '[^a-zA-Z0-9]', '', 'g')) >= 4
          AND NOT EXISTS (
              SELECT 1 FROM customers c
              WHERE c.company_id = cc.company_id
                AND (
                    UPPER(REGEXP_REPLACE(COALESCE(c.ci, ''), '[^a-zA-Z0-9]', '', 'g')) = UPPER(REGEXP_REPLACE(cc.documento, '[^a-zA-Z0-9]', '', 'g'))
                    OR UPPER(REGEXP_REPLACE(COALESCE(c.ruc, ''), '[^a-zA-Z0-9]', '', 'g')) LIKE UPPER(REGEXP_REPLACE(cc.documento, '[^a-zA-Z0-9]', '', 'g')) || '%'
                )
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
                c.id AS cust_id
            FROM cupon_tickets ct
            JOIN cupones_clientes cc ON cc.id = ct.cliente_id AND cc.company_id = ct.company_id
            JOIN customers c ON c.company_id = cc.company_id
                AND (
                    UPPER(REGEXP_REPLACE(COALESCE(c.ci, ''), '[^a-zA-Z0-9]', '', 'g')) = UPPER(REGEXP_REPLACE(cc.documento, '[^a-zA-Z0-9]', '', 'g'))
                    OR UPPER(REGEXP_REPLACE(COALESCE(c.ruc, ''), '[^a-zA-Z0-9]', '', 'g')) LIKE UPPER(REGEXP_REPLACE(cc.documento, '[^a-zA-Z0-9]', '', 'g')) || '%'
                )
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
