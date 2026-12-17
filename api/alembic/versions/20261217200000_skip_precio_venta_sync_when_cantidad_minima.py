"""Skip overwriting products.precio_venta in sync_promo_precio_fijo when cantidad_minima > 1.

Revision ID: 20261217200000
Revises: 20261214091500
Create Date: 2026-12-17 20:00:00
"""

from alembic import op

revision = "20261217200000"
down_revision = "20261217093500"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
CREATE OR REPLACE FUNCTION public.sync_promo_precio_fijo()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
  prod_id text;
  promo_val numeric;
  today_date date;
  today_dow int;
  is_valid_today boolean;
  affected_pid uuid;
  other_promo_price numeric;
BEGIN
  today_date := (CURRENT_TIMESTAMP AT TIME ZONE 'America/Asuncion')::date;
  today_dow := EXTRACT(DOW FROM (CURRENT_TIMESTAMP AT TIME ZONE 'America/Asuncion'))::int;

  IF TG_OP = 'DELETE' THEN
    is_valid_today := false;
  ELSE
    is_valid_today := (
      NEW.activo = true AND NEW.estado = 'activa'
      AND (NEW.cantidad_minima IS NULL OR NEW.cantidad_minima <= 1)
      AND (NEW.valido_desde IS NULL OR today_date >= NEW.valido_desde)
      AND (NEW.valido_hasta IS NULL OR today_date <= NEW.valido_hasta)
      AND (NEW.dias_semana IS NULL OR array_length(NEW.dias_semana, 1) IS NULL OR today_dow = ANY(NEW.dias_semana))
    );
  END IF;

  IF TG_OP = 'DELETE' THEN
    IF OLD.tipo = 'precio_fijo_oferta' AND OLD.producto_ids IS NOT NULL THEN
      FOREACH affected_pid IN ARRAY OLD.producto_ids
      LOOP
        SELECT
          COALESCE(
            CASE
              WHEN pr.precios_por_producto IS NOT NULL AND pr.precios_por_producto::jsonb ? affected_pid::text
              THEN (pr.precios_por_producto->>affected_pid::text)::numeric
              ELSE NULL
            END,
            pr.precio_fijo_promocional
          ) INTO other_promo_price
        FROM promotions pr
        WHERE pr.id != OLD.id
          AND pr.activo = true AND pr.estado = 'activa'
          AND pr.tipo = 'precio_fijo_oferta'
          AND (pr.cantidad_minima IS NULL OR pr.cantidad_minima <= 1)
          AND (pr.valido_desde IS NULL OR today_date >= pr.valido_desde)
          AND (pr.valido_hasta IS NULL OR today_date <= pr.valido_hasta)
          AND (pr.dias_semana IS NULL OR array_length(pr.dias_semana, 1) IS NULL OR today_dow = ANY(pr.dias_semana))
          AND (affected_pid = ANY(pr.producto_ids) OR (pr.precios_por_producto IS NOT NULL AND pr.precios_por_producto::jsonb ? affected_pid::text))
        ORDER BY pr.updated_at DESC
        LIMIT 1;

        IF other_promo_price IS NOT NULL AND other_promo_price > 0 THEN
          UPDATE products
          SET precio_venta = other_promo_price,
              updated_at = NOW()
          WHERE id = affected_pid
            AND precio_venta != other_promo_price;
        ELSE
          UPDATE products
          SET precio_venta = COALESCE(precio_regular, precio_venta),
              precio_regular = NULL,
              updated_at = NOW()
          WHERE id = affected_pid
            AND precio_regular IS NOT NULL;
        END IF;
      END LOOP;
    END IF;
    RETURN OLD;
  END IF;

  IF NEW.tipo = 'precio_fijo_oferta' AND is_valid_today THEN
    IF NEW.precios_por_producto IS NOT NULL AND jsonb_typeof(NEW.precios_por_producto::jsonb) = 'object' THEN
      FOR prod_id, promo_val IN
        SELECT key, value::text::numeric FROM jsonb_each_text(NEW.precios_por_producto::jsonb)
      LOOP
        IF promo_val > 0 THEN
          UPDATE products
          SET precio_regular = COALESCE(precio_regular, precio_venta),
              precio_venta = promo_val,
              updated_at = NOW()
          WHERE id = prod_id::uuid
            AND precio_venta != promo_val;
        END IF;
      END LOOP;
    ELSIF NEW.precio_fijo_promocional IS NOT NULL AND NEW.precio_fijo_promocional > 0 AND NEW.producto_ids IS NOT NULL THEN
      UPDATE products
      SET precio_regular = COALESCE(precio_regular, precio_venta),
          precio_venta = NEW.precio_fijo_promocional,
          updated_at = NOW()
      WHERE id = ANY(NEW.producto_ids)
        AND precio_venta != NEW.precio_fijo_promocional;
    END IF;

    IF TG_OP = 'UPDATE' AND OLD.producto_ids IS NOT NULL THEN
      FOREACH affected_pid IN ARRAY OLD.producto_ids
      LOOP
        IF (NEW.producto_ids IS NULL OR NOT (affected_pid = ANY(NEW.producto_ids)))
           OR (NEW.precios_por_producto IS NOT NULL AND NOT (NEW.precios_por_producto::jsonb ? affected_pid::text))
        THEN
          SELECT
            COALESCE(
              CASE
                WHEN pr.precios_por_producto IS NOT NULL AND pr.precios_por_producto::jsonb ? affected_pid::text
                THEN (pr.precios_por_producto->>affected_pid::text)::numeric
                ELSE NULL
              END,
              pr.precio_fijo_promocional
            ) INTO other_promo_price
          FROM promotions pr
          WHERE pr.id != NEW.id
            AND pr.activo = true AND pr.estado = 'activa'
            AND pr.tipo = 'precio_fijo_oferta'
            AND (pr.cantidad_minima IS NULL OR pr.cantidad_minima <= 1)
            AND (pr.valido_desde IS NULL OR today_date >= pr.valido_desde)
            AND (pr.valido_hasta IS NULL OR today_date <= pr.valido_hasta)
            AND (pr.dias_semana IS NULL OR array_length(pr.dias_semana, 1) IS NULL OR today_dow = ANY(pr.dias_semana))
            AND (affected_pid = ANY(pr.producto_ids) OR (pr.precios_por_producto IS NOT NULL AND pr.precios_por_producto::jsonb ? affected_pid::text))
          ORDER BY pr.updated_at DESC
          LIMIT 1;

          IF other_promo_price IS NOT NULL AND other_promo_price > 0 THEN
            UPDATE products
            SET precio_venta = other_promo_price,
                updated_at = NOW()
            WHERE id = affected_pid
              AND precio_venta != other_promo_price;
          ELSE
            UPDATE products
            SET precio_venta = COALESCE(precio_regular, precio_venta),
                precio_regular = NULL,
                updated_at = NOW()
            WHERE id = affected_pid
              AND precio_regular IS NOT NULL;
          END IF;
        END IF;
      END LOOP;
    END IF;

  ELSIF TG_OP = 'UPDATE'
    AND OLD.tipo = 'precio_fijo_oferta'
    AND OLD.producto_ids IS NOT NULL
    AND (
      (OLD.activo = true AND OLD.estado = 'activa' AND NOT is_valid_today)
      OR NEW.tipo != 'precio_fijo_oferta'
    )
  THEN
    FOREACH affected_pid IN ARRAY OLD.producto_ids
    LOOP
      SELECT
        COALESCE(
          CASE
            WHEN pr.precios_por_producto IS NOT NULL AND pr.precios_por_producto::jsonb ? affected_pid::text
            THEN (pr.precios_por_producto->>affected_pid::text)::numeric
            ELSE NULL
          END,
          pr.precio_fijo_promocional
        ) INTO other_promo_price
      FROM promotions pr
      WHERE pr.id != OLD.id
        AND pr.activo = true AND pr.estado = 'activa'
        AND pr.tipo = 'precio_fijo_oferta'
        AND (pr.cantidad_minima IS NULL OR pr.cantidad_minima <= 1)
        AND (pr.valido_desde IS NULL OR today_date >= pr.valido_desde)
        AND (pr.valido_hasta IS NULL OR today_date <= pr.valido_hasta)
        AND (pr.dias_semana IS NULL OR array_length(pr.dias_semana, 1) IS NULL OR today_dow = ANY(pr.dias_semana))
        AND (affected_pid = ANY(pr.producto_ids) OR (pr.precios_por_producto IS NOT NULL AND pr.precios_por_producto::jsonb ? affected_pid::text))
      ORDER BY pr.updated_at DESC
      LIMIT 1;

      IF other_promo_price IS NOT NULL AND other_promo_price > 0 THEN
        UPDATE products
        SET precio_venta = other_promo_price,
            updated_at = NOW()
        WHERE id = affected_pid
          AND precio_venta != other_promo_price;
      ELSE
        UPDATE products
        SET precio_venta = COALESCE(precio_regular, precio_venta),
            precio_regular = NULL,
            updated_at = NOW()
        WHERE id = affected_pid
          AND precio_regular IS NOT NULL;
      END IF;
    END LOOP;
  END IF;

  RETURN NEW;
END;
$function$;
    """)


def downgrade() -> None:
    pass
