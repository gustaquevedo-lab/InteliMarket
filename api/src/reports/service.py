"""Reports service — async database queries for all report types

Nota: consultas migradas a los nombres reales del esquema (modelos ORM):
  ventas→sales, ventas_items→sale_items, productos→products,
  categorias→product_categories, clientes→customers.
  Columnas: monto_total→total, monto_iva_10→iva_10, monto_iva_5→iva_5,
  monto_base_iva_10→base_gravada_10, monto_base_iva_5→base_gravada_5,
  monto_exento→base_exenta, cliente_id→customer_id, venta_id→sale_id,
  producto_id→product_id, precio_total→total, categoria_id→category_id,
  costo_promedio→costo_unitario, reservada→cantidad_reservada,
  anulado=false → estado <> 'cancelado'.
"""

import json
import uuid
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Optional
from sqlalchemy import text, select, func
from sqlalchemy.ext.asyncio import AsyncSession
from api.src.financial.models import SupplierInvoice


async def _exec(db: AsyncSession, query: str, params: Optional[dict] = None):
    result = await db.execute(text(query), params or {})
    return result.mappings()


def _build_tz_filter(fecha_desde: Optional[date], fecha_hasta: Optional[date], params: dict, col: str = "v.fecha") -> str:
    clause = ""
    if fecha_desde:
        clause += f" AND {col} >= CAST(:fecha_desde AS TIMESTAMP) AT TIME ZONE 'America/Asuncion'"
        params["fecha_desde"] = fecha_desde
    if fecha_hasta:
        clause += f" AND {col} < (CAST(:fecha_hasta AS DATE) + interval '1 day') AT TIME ZONE 'America/Asuncion'"
        params["fecha_hasta"] = fecha_hasta
    return clause


def _reconcile_payment_breakdown(
    neto: float, raw_efectivo: float, raw_otros: float, raw_credito: float
) -> tuple[float, float, float]:
    """Ajusta el desglose de medios de pago (efectivo / otros / crédito) al total neto sin devoluciones."""
    if neto <= 0:
        return 0.0, 0.0, 0.0
    total_raw = raw_efectivo + raw_otros + raw_credito
    if total_raw <= 0:
        return neto, 0.0, 0.0
    if raw_efectivo > 0 and (raw_otros + raw_credito) <= neto:
        otros = round(raw_otros, 0)
        credito = round(raw_credito, 0)
        efectivo = max(0.0, round(neto - otros - credito, 0))
        return efectivo, otros, credito
    factor = neto / total_raw
    otros = round(raw_otros * factor, 0)
    credito = round(raw_credito * factor, 0)
    efectivo = max(0.0, round(neto - otros - credito, 0))
    return efectivo, otros, credito


async def get_sales_summary(db: AsyncSession, company_id: str, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None, branch_id: Optional[str] = None) -> dict:
    params = {"company_id": company_id}
    where = "v.estado NOT IN ('cancelado', 'devuelto') AND v.company_id = :company_id"
    where += _build_tz_filter(fecha_desde, fecha_hasta, params, "v.fecha")
    if branch_id:
        where += " AND v.branch_id = :branch_id"
        params["branch_id"] = branch_id

    query = f"""
        WITH filtered_sales AS MATERIALIZED (
            SELECT v.id, v.total, v.iva_10, v.iva_5, v.condicion
            FROM sales v
            WHERE {where}
        ),
        items_agg AS MATERIALIZED (
            SELECT
                SUM(vi.cantidad) as total_items,
                SUM(COALESCE(NULLIF(vi.costo_unitario, 0), NULLIF(p.costo_promedio, 0), p.ultimo_costo, 0) * vi.cantidad) as costo_total
            FROM sale_items vi
            JOIN filtered_sales fs ON fs.id = vi.sale_id
            LEFT JOIN products p ON p.id = vi.product_id
        ),
        returns_agg AS MATERIALIZED (
            SELECT
                COALESCE(SUM(r.total), 0) as ret_monto
            FROM returns r
            JOIN filtered_sales fs ON fs.id = r.sale_id
            WHERE r.estado = 'aprobado'
        ),
        return_items_agg AS MATERIALIZED (
            SELECT
                COALESCE(SUM(ri.cantidad), 0) as ret_items,
                COALESCE(SUM(COALESCE(NULLIF(si.costo_unitario, 0), NULLIF(p.costo_promedio, 0), p.ultimo_costo, 0) * ri.cantidad), 0) as ret_costo
            FROM return_items ri
            JOIN returns r ON r.id = ri.return_id
            JOIN filtered_sales fs ON fs.id = r.sale_id
            LEFT JOIN sale_items si ON si.id = ri.sale_item_id
            LEFT JOIN products p ON p.id = ri.product_id
            WHERE r.estado = 'aprobado'
        ),
        payments_agg AS MATERIALIZED (
            SELECT
                COALESCE(SUM(CASE
                    WHEN UPPER(COALESCE(sp.forma_pago, '')) LIKE '%EXTRA%CLUB%'
                      OR UPPER(COALESCE(sp.forma_pago, '')) = 'CREDITO'
                      OR fs.condicion = 'credito'
                    THEN COALESCE(sp.monto_pyg, sp.monto) ELSE 0 END), 0) as raw_credito,
                COALESCE(SUM(CASE
                    WHEN NOT (UPPER(COALESCE(sp.forma_pago, '')) LIKE '%EXTRA%CLUB%'
                              OR UPPER(COALESCE(sp.forma_pago, '')) = 'CREDITO'
                              OR fs.condicion = 'credito')
                     AND UPPER(COALESCE(sp.forma_pago, '')) = 'EFECTIVO'
                    THEN COALESCE(sp.monto_pyg, sp.monto) ELSE 0 END), 0) as raw_efectivo,
                COALESCE(SUM(CASE
                    WHEN NOT (UPPER(COALESCE(sp.forma_pago, '')) LIKE '%EXTRA%CLUB%'
                              OR UPPER(COALESCE(sp.forma_pago, '')) = 'CREDITO'
                              OR fs.condicion = 'credito')
                     AND UPPER(COALESCE(sp.forma_pago, '')) <> 'EFECTIVO'
                    THEN COALESCE(sp.monto_pyg, sp.monto) ELSE 0 END), 0) as raw_otros
            FROM sale_payments sp
            JOIN filtered_sales fs ON fs.id = sp.sale_id
        )
        SELECT
            COUNT(fs.id) as total_ventas,
            COALESCE(SUM(fs.total), 0) as monto_bruto,
            COALESCE(SUM(fs.iva_10), 0) as monto_iva_10,
            COALESCE(SUM(fs.iva_5), 0) as monto_iva_5,
            COALESCE(MAX(ia.total_items), 0) as items_bruto,
            COALESCE(MAX(ia.costo_total), 0) as costo_bruto,
            COALESCE(MAX(ra.ret_monto), 0) as ret_monto,
            COALESCE(MAX(ria.ret_items), 0) as ret_items,
            COALESCE(MAX(ria.ret_costo), 0) as ret_costo,
            COALESCE(MAX(pa.raw_efectivo), 0) as raw_efectivo,
            COALESCE(MAX(pa.raw_otros), 0) as raw_otros,
            COALESCE(MAX(pa.raw_credito), 0) as raw_credito
        FROM filtered_sales fs
        CROSS JOIN items_agg ia
        CROSS JOIN returns_agg ra
        CROSS JOIN return_items_agg ria
        CROSS JOIN payments_agg pa
    """
    result = (await _exec(db, query, params)).first()

    monto_bruto = float(result["monto_bruto"] or 0)
    ret_monto = float(result["ret_monto"] or 0)
    monto = max(0.0, monto_bruto - ret_monto)

    costo_bruto = float(result["costo_bruto"] or 0)
    ret_costo = float(result["ret_costo"] or 0)
    costo = max(0.0, costo_bruto - ret_costo)

    iva10 = float(result["monto_iva_10"] or 0)
    iva5 = float(result["monto_iva_5"] or 0)
    margen_gs = max(0.0, monto - costo)
    margen_pct = round((margen_gs / monto * 100), 2) if monto > 0 else 0.0
    tot_ventas = int(result["total_ventas"] or 0)
    tot_items = max(0, int(float(result["items_bruto"] or 0) - float(result["ret_items"] or 0)))

    ventas_efectivo, ventas_otros, ventas_credito = _reconcile_payment_breakdown(
        monto,
        float(result["raw_efectivo"] or 0),
        float(result["raw_otros"] or 0),
        float(result["raw_credito"] or 0),
    )

    return {
        "total_ventas": tot_ventas,
        "monto_total": monto,
        "costo_total": costo,
        "margen_bruto_gs": margen_gs,
        "margen_bruto_pct": margen_pct,
        "monto_iva_10": iva10,
        "monto_iva_5": iva5,
        "monto_exento": float(max(0.0, monto - iva10 - iva5)),
        "ticket_promedio": float(monto / max(tot_ventas, 1)),
        "total_items": tot_items,
        "ventas_contado_efectivo": ventas_efectivo,
        "ventas_otros_medios": ventas_otros,
        "ventas_credito": ventas_credito,
    }


async def get_sales_by_period(db: AsyncSession, company_id: str, agrupar_por: str = "dia", fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None, branch_id: Optional[str] = None) -> list:
    params = {"company_id": company_id}
    where = "v.estado NOT IN ('cancelado', 'devuelto') AND v.company_id = :company_id"
    where += _build_tz_filter(fecha_desde, fecha_hasta, params, "v.fecha")
    if branch_id:
        where += " AND v.branch_id = :branch_id"
        params["branch_id"] = branch_id

    group_expr = {
        "hora": "TO_CHAR(v.fecha AT TIME ZONE 'America/Asuncion', 'HH24:00')",
        "dia": "TO_CHAR(v.fecha AT TIME ZONE 'America/Asuncion', 'YYYY-MM-DD')",
        "semana": "TO_CHAR(v.fecha AT TIME ZONE 'America/Asuncion', 'IYYY-IW')",
        "mes": "TO_CHAR(v.fecha AT TIME ZONE 'America/Asuncion', 'YYYY-MM')",
    }
    if fecha_desde and fecha_hasta and fecha_desde == fecha_hasta and agrupar_por == "dia":
        agrupar_por = "hora"
    expr = group_expr.get(agrupar_por, group_expr["dia"])

    query = f"""
        SELECT
            {expr} as periodo,
            COUNT(*) as cantidad,
            COALESCE(SUM(v.total), 0) as monto,
            COALESCE(SUM(v.iva_10), 0) as iva_10
        FROM sales v
        WHERE {where}
        GROUP BY {expr}
        ORDER BY {expr}
    """
    results = (await _exec(db, query, params)).all()
    return [
        {
            "periodo": str(r["periodo"]),
            "cantidad": r["cantidad"],
            "monto": float(r["monto"]),
            "iva_10": float(r["iva_10"]),
            "items": 0,
        }
        for r in results
    ]


async def get_sales_by_category(db: AsyncSession, company_id: str, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> list:
    params = {"company_id": company_id}
    where = "v.estado <> 'cancelado' AND v.company_id = :company_id"
    where += _build_tz_filter(fecha_desde, fecha_hasta, params, "v.fecha")

    query = f"""
        SELECT
            c.nombre as categoria,
            SUM(vi.cantidad) as cantidad,
            SUM(vi.total) as monto
        FROM sales v
        JOIN sale_items vi ON vi.sale_id = v.id
        JOIN products p ON p.id = vi.product_id
        JOIN product_categories c ON c.id = p.categoria_id
        WHERE {where}
        GROUP BY c.nombre
        ORDER BY monto DESC
    """
    results = (await _exec(db, query, params)).all()
    total = float(sum(r["monto"] for r in results)) or 1
    return [
        {
            "categoria": r["categoria"],
            "cantidad": int(r["cantidad"]),
            "monto": float(r["monto"]),
            "porcentaje": round((float(r["monto"]) / total) * 100, 1),
        }
        for r in results
    ]


async def get_sales_by_section(
    db: AsyncSession,
    company_id: str,
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
) -> list:
    """Agrupa las ventas reales por Sección (nivel superior de taxonomía)."""
    params: dict = {"company_id": company_id}
    where = "v.estado IN ('confirmado', 'completado', 'completada') AND v.company_id = :company_id"
    where += _build_tz_filter(fecha_desde, fecha_hasta, params, "v.fecha")

    query = f"""
        SELECT
            ps.id::text as section_id,
            COALESCE(ps.nombre, 'Sin Sección') as seccion,
            COALESCE(SUM(vi.cantidad), 0) as cantidad,
            COALESCE(SUM(vi.total), 0) as monto
        FROM sales v
        JOIN sale_items vi ON vi.sale_id = v.id
        JOIN products p ON p.id = vi.product_id
        LEFT JOIN product_categories c ON c.id = p.categoria_id
        LEFT JOIN product_sections ps ON ps.id = c.section_id
        WHERE {where}
        GROUP BY ps.id, COALESCE(ps.nombre, 'Sin Sección')
        ORDER BY monto DESC
    """
    results = (await _exec(db, query, params)).all()
    total = float(sum(r["monto"] for r in results)) or 1.0
    return [
        {
            "section_id": r["section_id"] or "sin-seccion",
            "seccion": r["seccion"],
            "cantidad": float(r["cantidad"] or 0),
            "monto": float(r["monto"] or 0),
            "porcentaje": round((float(r["monto"] or 0) / total) * 100, 1),
        }
        for r in results
    ]


async def get_sales_by_section_categories(
    db: AsyncSession,
    company_id: str,
    section_key: str,
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
) -> dict:
    """Retorna el desglose por Categoría / Línea dentro de una Sección."""
    params: dict = {"company_id": company_id}
    where = "v.estado IN ('confirmado', 'completado', 'completada') AND v.company_id = :company_id"
    where += _build_tz_filter(fecha_desde, fecha_hasta, params, "v.fecha")

    if section_key == "sin-seccion":
        where += " AND c.section_id IS NULL"
        sec_name = "Sin Sección"
    else:
        where += " AND ps.id = CAST(:section_id AS uuid)"
        params["section_id"] = section_key
        sec_res = (await _exec(db, "SELECT nombre FROM product_sections WHERE id = CAST(:sid AS uuid)", {"sid": section_key})).first()
        sec_name = sec_res["nombre"] if sec_res else "Sección"

    query = f"""
        SELECT
            c.id::text as categoria_id,
            COALESCE(c.nombre, 'Sin Categoría') as categoria,
            COALESCE(SUM(vi.cantidad), 0) as cantidad,
            COALESCE(SUM(vi.total), 0) as monto
        FROM sales v
        JOIN sale_items vi ON vi.sale_id = v.id
        JOIN products p ON p.id = vi.product_id
        LEFT JOIN product_categories c ON c.id = p.categoria_id
        LEFT JOIN product_sections ps ON ps.id = c.section_id
        WHERE {where}
        GROUP BY c.id, COALESCE(c.nombre, 'Sin Categoría')
        ORDER BY monto DESC
    """
    results = (await _exec(db, query, params)).all()
    total = float(sum(r["monto"] for r in results)) or 0.0
    denom = total or 1.0
    return {
        "section_id": section_key,
        "seccion": sec_name,
        "monto_total": total,
        "categorias": [
            {
                "categoria_id": r["categoria_id"] or "sin-categoria",
                "categoria": r["categoria"],
                "cantidad": float(r["cantidad"] or 0),
                "monto": float(r["monto"] or 0),
                "porcentaje": round((float(r["monto"] or 0) / denom) * 100, 1),
            }
            for r in results
        ],
    }


async def get_sales_by_category_products(
    db: AsyncSession,
    company_id: str,
    category_key: str,
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
) -> dict:
    """Retorna todos los productos vendidos de una Categoría / Línea en el período."""
    params: dict = {"company_id": company_id}
    where = "v.estado IN ('confirmado', 'completado', 'completada') AND v.company_id = :company_id"
    where += _build_tz_filter(fecha_desde, fecha_hasta, params, "v.fecha")

    if category_key == "sin-categoria":
        where += " AND p.categoria_id IS NULL"
        cat_name = "Sin Categoría"
    else:
        where += " AND c.id = CAST(:category_id AS uuid)"
        params["category_id"] = category_key
        cat_res = (await _exec(db, "SELECT nombre FROM product_categories WHERE id = CAST(:cid AS uuid)", {"cid": category_key})).first()
        cat_name = cat_res["nombre"] if cat_res else "Categoría"

    query = f"""
        WITH prod_stock AS (
            SELECT
                s.product_id,
                COALESCE(SUM(s.cantidad), 0) AS stock_actual
            FROM stock s
            JOIN warehouses w ON w.id = s.warehouse_id AND w.company_id = :company_id
            GROUP BY s.product_id
        )
        SELECT
            p.id::text as product_id,
            COALESCE(p.sku, '') as sku,
            COALESCE(p.codigo_barra, '') as codigo_barra,
            p.nombre,
            COALESCE(p.unidad_medida, 'UN') as unidad_medida,
            p.categoria_id::text as categoria_id,
            COALESCE(c.nombre, 'Sin Categoría') as categoria_nombre,
            c.section_id::text as section_id,
            COALESCE(ps.nombre, 'Sin Sección') as section_nombre,
            COALESCE(stk.stock_actual, 0) as stock_actual,
            COALESCE(SUM(vi.cantidad), 0) as cantidad,
            COALESCE(SUM(vi.total), 0) as monto
        FROM sales v
        JOIN sale_items vi ON vi.sale_id = v.id
        JOIN products p ON p.id = vi.product_id
        LEFT JOIN product_categories c ON c.id = p.categoria_id
        LEFT JOIN product_sections ps ON ps.id = c.section_id
        LEFT JOIN prod_stock stk ON stk.product_id = p.id
        WHERE {where}
        GROUP BY p.id, p.sku, p.codigo_barra, p.nombre, p.unidad_medida, p.categoria_id, c.nombre, c.section_id, ps.nombre, stk.stock_actual
        ORDER BY monto DESC
    """
    results = (await _exec(db, query, params)).all()
    total = float(sum(r["monto"] for r in results)) or 0.0
    denom = total or 1.0
    return {
        "categoria_id": category_key,
        "categoria": cat_name,
        "monto_total": total,
        "productos": [
            {
                "product_id": r["product_id"],
                "sku": r["sku"],
                "codigo_barra": r["codigo_barra"],
                "nombre": r["nombre"],
                "unidad_medida": r["unidad_medida"] or "UN",
                "categoria_id": r["categoria_id"],
                "categoria_nombre": r["categoria_nombre"],
                "section_id": r["section_id"],
                "section_nombre": r["section_nombre"],
                "stock_actual": float(r["stock_actual"] or 0),
                "cantidad": float(r["cantidad"] or 0),
                "monto": float(r["monto"] or 0),
                "porcentaje": round((float(r["monto"] or 0) / denom) * 100, 1),
            }
            for r in results
        ],
    }


async def get_sales_by_payment_method(db: AsyncSession, company_id: str, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> list:
    params = {"company_id": company_id}
    where = "sp.company_id = :company_id"
    where += _build_tz_filter(fecha_desde, fecha_hasta, params, "sp.fecha")

    query = f"""
        SELECT
            sp.forma_pago as forma_pago,
            COUNT(*) as cantidad,
            SUM(sp.monto) as monto
        FROM sale_payments sp
        WHERE {where}
        GROUP BY sp.forma_pago
        ORDER BY monto DESC
    """
    results = (await _exec(db, query, params)).all()
    total = float(sum(r["monto"] for r in results)) or 1
    return [
        {
            "forma_pago": r["forma_pago"],
            "cantidad": int(r["cantidad"]),
            "monto": float(r["monto"]),
            "porcentaje": round((float(r["monto"]) / total) * 100, 1),
        }
        for r in results
    ]


async def get_sales_by_product(db: AsyncSession, company_id: str, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None, limit: int = 50) -> list:
    params = {"limit": limit, "company_id": company_id}
    where = "v.estado <> 'cancelado' AND v.company_id = :company_id"
    where += _build_tz_filter(fecha_desde, fecha_hasta, params, "v.fecha")

    query = f"""
        SELECT
            p.nombre as producto,
            p.sku,
            p.unidad_medida,
            SUM(vi.cantidad) as cantidad,
            SUM(vi.total) as monto,
            SUM(vi.costo_unitario * vi.cantidad) as costo
        FROM sales v
        JOIN sale_items vi ON vi.sale_id = v.id
        JOIN products p ON p.id = vi.product_id
        WHERE {where}
        GROUP BY p.nombre, p.sku, p.unidad_medida
        ORDER BY monto DESC
        LIMIT :limit
    """
    results = (await _exec(db, query, params)).all()
    return [
        {
            "producto": r["producto"],
            "sku": r["sku"],
            "unidad_medida": r["unidad_medida"] or "UN",
            # cantidad NO se trunca a int — productos por KG (verdulería, carnicería)
            # tienen cantidades fraccionarias reales (ej. 5.08 kg), truncar a int
            # los muestra mal (perdía la parte decimal).
            "cantidad": float(r["cantidad"]),
            "monto": float(r["monto"]),
            "costo": float(r["costo"] or 0),
            "margen": round(((float(r["monto"]) - float(r["costo"] or 0)) / max(float(r["monto"]), 1)) * 100, 1),
        }
        for r in results
    ]


async def get_sales_by_supplier(
    db: AsyncSession,
    company_id: str,
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
    limit: Optional[int] = None,
    supplier_id: Optional[str] = None,
) -> list:
    params: dict = {"company_id": company_id}
    where = "v.estado <> 'cancelado' AND v.company_id = :company_id"
    where += _build_tz_filter(fecha_desde, fecha_hasta, params, "v.fecha")

    if supplier_id and supplier_id != "todos":
        if supplier_id == "sin_proveedor":
            where += " AND p.supplier_id IS NULL"
        else:
            where += " AND sup.id = :supplier_id"
            params["supplier_id"] = supplier_id

    limit_clause = ""
    if limit and limit > 0:
        limit_clause = "LIMIT :limit"
        params["limit"] = limit

    query = f"""
        SELECT
            COALESCE(sup.id::text, 'sin_proveedor') as supplier_id,
            COALESCE(sup.razon_social, sup.nombre_fantasia, 'Sin Proveedor Asignado') as proveedor,
            COALESCE(sup.ruc, '—') as ruc,
            COUNT(DISTINCT p.id) as skus_vendidos,
            SUM(vi.cantidad) as unidades_vendidas,
            SUM(vi.total) as total_ventas,
            SUM(vi.cantidad * COALESCE(vi.costo_unitario, p.costo_promedio, p.ultimo_costo, 0)) as costo_total
        FROM sales v
        JOIN sale_items vi ON vi.sale_id = v.id
        JOIN products p ON p.id = vi.product_id
        LEFT JOIN suppliers sup ON sup.id = p.supplier_id
        WHERE {where}
        GROUP BY sup.id, sup.razon_social, sup.nombre_fantasia, sup.ruc
        ORDER BY total_ventas DESC
        {limit_clause}
    """
    results = (await _exec(db, query, params)).all()
    total_general = float(sum(r["total_ventas"] or 0 for r in results)) or 1.0

    items = []
    for r in results:
        monto = float(r["total_ventas"] or 0)
        costo = float(r["costo_total"] or 0)
        utilidad = monto - costo
        margen_pct = round((utilidad / max(monto, 1.0)) * 100, 1)
        participacion_pct = round((monto / total_general) * 100, 1)

        items.append({
            "supplier_id": r["supplier_id"],
            "proveedor": r["proveedor"],
            "ruc": r["ruc"],
            "skus_vendidos": int(r["skus_vendidos"] or 0),
            "unidades_vendidas": float(r["unidades_vendidas"] or 0),
            "total_ventas": monto,
            "costo_total": costo,
            "utilidad_bruta": utilidad,
            "margen_pct": margen_pct,
            "participacion_pct": participacion_pct,
        })
    return items


async def get_sales_by_supplier_products(
    db: AsyncSession,
    company_id: str,
    supplier_id: str,
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
    limit: Optional[int] = None,
) -> list[dict]:
    params: dict = {"company_id": company_id}
    where = "v.estado <> 'cancelado' AND v.company_id = :company_id"
    where += _build_tz_filter(fecha_desde, fecha_hasta, params, "v.fecha")

    if supplier_id == "sin_proveedor":
        where += " AND p.supplier_id IS NULL"
    else:
        where += " AND sup.id = :supplier_id"
        params["supplier_id"] = supplier_id

    limit_clause = ""
    if limit and limit > 0:
        limit_clause = "LIMIT :limit"
        params["limit"] = limit

    query = f"""
        SELECT
            p.id::text as product_id,
            p.nombre as producto,
            COALESCE(p.sku, '—') as sku,
            COALESCE(p.codigo_barra, '—') as codigo_barra,
            COALESCE(p.ultimo_costo, p.costo_promedio, 0) as costo_unitario,
            COALESCE(p.precio_venta, 0) as precio_minorista,
            sp_may.may_precio as precio_mayorista,
            sp_may.may_min_qty as mayorista_min_qty,
            SUM(vi.cantidad) as unidades_vendidas,
            SUM(vi.total) as total_ventas,
            SUM(vi.cantidad * COALESCE(vi.costo_unitario, p.costo_promedio, p.ultimo_costo, 0)) as costo_total
        FROM sales v
        JOIN sale_items vi ON vi.sale_id = v.id
        JOIN products p ON p.id = vi.product_id
        LEFT JOIN suppliers sup ON sup.id = p.supplier_id
        LEFT JOIN (
            SELECT DISTINCT ON (product_id)
                product_id,
                min_qty as may_min_qty,
                precio_unitario as may_precio
            FROM sp_tiered_prices
            WHERE activo = true
            ORDER BY product_id, min_qty ASC
        ) sp_may ON sp_may.product_id = p.id
        WHERE {where}
        GROUP BY p.id, p.nombre, p.sku, p.codigo_barra, p.ultimo_costo, p.costo_promedio, p.precio_venta, sp_may.may_precio, sp_may.may_min_qty
        ORDER BY total_ventas DESC
        {limit_clause}
    """
    results = (await _exec(db, query, params)).all()
    total_general = float(sum(r["total_ventas"] or 0 for r in results)) or 1.0

    items = []
    for r in results:
        monto = float(r["total_ventas"] or 0)
        costo_tot = float(r["costo_total"] or 0)
        costo_u = float(r["costo_unitario"] or 0)
        p_min = float(r["precio_minorista"] or 0)
        p_may = float(r["precio_mayorista"]) if r["precio_mayorista"] is not None else None
        may_qty = int(r["mayorista_min_qty"]) if r["mayorista_min_qty"] is not None else None

        # Margen minorista esperado sobre PVP
        mg_min_pct = round(((p_min - costo_u) / p_min * 100), 1) if p_min > 0 else (100.0 if costo_u == 0 and p_min > 0 else 0.0)
        # Margen mayorista esperado sobre PV May
        mg_may_pct = round(((p_may - costo_u) / p_may * 100), 1) if p_may and p_may > 0 else None

        utilidad = monto - costo_tot
        margen_pct = round((utilidad / max(monto, 1.0)) * 100, 1)
        participacion_pct = round((monto / total_general) * 100, 1)

        items.append({
            "product_id": r["product_id"],
            "producto": r["producto"],
            "sku": r["sku"],
            "codigo_barra": r["codigo_barra"],
            "costo_unitario": costo_u,
            "precio_minorista": p_min,
            "margen_minorista_pct": mg_min_pct,
            "precio_mayorista": p_may,
            "mayorista_min_qty": may_qty,
            "margen_mayorista_pct": mg_may_pct,
            "unidades_vendidas": float(r["unidades_vendidas"] or 0),
            "total_ventas": monto,
            "costo_total": costo_tot,
            "utilidad_bruta": utilidad,
            "margen_pct": margen_pct,
            "participacion_pct": participacion_pct,
        })
    return items


async def get_supplier_payments_summary(
    db: AsyncSession,
    company_id: str,
    supplier_id: str,
) -> dict:
    """Retorna resumen de pagos efectuados a un proveedor:
    - monto_pagado_mes: pagos registrados en el mes actual calendario en America/Asuncion.
    - monto_pagado_historico: total histórico acumulado de pagos a este proveedor.
    """
    if not supplier_id or supplier_id in ("sin_proveedor", "todos"):
        return {
            "supplier_id": supplier_id,
            "monto_pagado_mes": 0.0,
            "monto_pagado_historico": 0.0,
        }

    params = {
        "company_id": company_id,
        "supplier_id": supplier_id,
    }

    query = """
        SELECT
            COALESCE(SUM(p.monto), 0) as total_historico,
            COALESCE(SUM(
                CASE 
                    WHEN p.fecha_pago >= DATE_TRUNC('month', (NOW() AT TIME ZONE 'America/Asuncion'))::date
                    THEN p.monto 
                    ELSE 0 
                END
            ), 0) as total_mes
        FROM supplier_invoice_payments p
        JOIN supplier_invoices si ON si.id = p.invoice_id
        WHERE si.company_id = :company_id
          AND si.supplier_id = :supplier_id
          AND COALESCE(p.estado, 'completado') <> 'anulado'
    """
    res = (await _exec(db, query, params)).first()
    return {
        "supplier_id": str(supplier_id),
        "monto_pagado_mes": float(res["total_mes"]) if res and res["total_mes"] is not None else 0.0,
        "monto_pagado_historico": float(res["total_historico"]) if res and res["total_historico"] is not None else 0.0,
    }


async def get_sales_by_client(db: AsyncSession, company_id: str, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> list:
    params = {"company_id": company_id}
    where = "v.estado <> 'cancelado' AND v.company_id = :company_id"
    if fecha_desde:
        where += " AND v.fecha >= :fecha_desde"
        params["fecha_desde"] = fecha_desde
    if fecha_hasta:
        where += " AND v.fecha < CAST(:fecha_hasta AS date) + interval '1 day'"
        params["fecha_hasta"] = fecha_hasta

    query = f"""
        SELECT
            c.razon_social as cliente,
            c.ruc,
            COUNT(*) as cantidad_compras,
            SUM(v.total) as monto_total,
            MAX(v.fecha) as ultima_compra
        FROM sales v
        JOIN customers c ON c.id = v.customer_id
        WHERE {where}
        GROUP BY c.razon_social, c.ruc
        ORDER BY monto_total DESC
    """
    results = (await _exec(db, query, params)).all()
    return [
        {
            "cliente": r["cliente"],
            "ruc": r["ruc"],
            "cantidad_compras": r["cantidad_compras"],
            "monto_total": float(r["monto_total"]),
            "ultima_compra": str(r["ultima_compra"]) if r["ultima_compra"] else None,
        }
        for r in results
    ]


async def get_inventory_summary(db: AsyncSession, company_id: str, warehouse_id: Optional[int] = None) -> dict:
    params = {"company_id": company_id}
    where = "s.cantidad > 0 AND w.company_id = :company_id"
    if warehouse_id:
        where += " AND s.warehouse_id = :warehouse_id"
        params["warehouse_id"] = warehouse_id

    query = f"""
        SELECT
            COUNT(DISTINCT s.product_id) as total_productos,
            COALESCE(SUM(s.cantidad), 0) as total_unidades,
            COALESCE(SUM(s.cantidad * COALESCE(s.costo_unitario, 0)), 0) as valor_total
        FROM stock s
        JOIN warehouses w ON w.id = s.warehouse_id
        WHERE {where}
    """
    result = (await _exec(db, query, params)).first()

    query_bajo = """
        SELECT COUNT(DISTINCT s.product_id) as bajo_stock
        FROM stock s
        JOIN products p ON p.id = s.product_id
        JOIN warehouses w ON w.id = s.warehouse_id
        WHERE s.cantidad - s.cantidad_reservada <= p.stock_minimo AND s.cantidad > 0 AND w.company_id = :company_id
    """
    bajo = (await _exec(db, query_bajo, {"company_id": company_id})).first()

    query_sin = """
        SELECT COUNT(DISTINCT s.product_id) as sin_stock
        FROM stock s
        JOIN warehouses w ON w.id = s.warehouse_id
        WHERE s.cantidad = 0 AND w.company_id = :company_id
    """
    sin = (await _exec(db, query_sin, {"company_id": company_id})).first()

    return {
        "total_productos": result["total_productos"] or 0,
        "total_unidades": int(result["total_unidades"] or 0),
        "valor_total": float(result["valor_total"] or 0),
        "valor_costo": float(result["valor_total"] or 0),
        "bajo_stock": bajo["bajo_stock"] or 0,
        "sin_stock": sin["sin_stock"] or 0,
    }


async def get_inventory_detail(db: AsyncSession, company_id: str, warehouse_id: Optional[int] = None) -> list:
    params = {"company_id": company_id}
    where = "w.company_id = :company_id"
    if warehouse_id:
        where += " AND s.warehouse_id = :warehouse_id"
        params["warehouse_id"] = warehouse_id

    query = f"""
        SELECT
            p.nombre as producto,
            p.sku,
            c.nombre as categoria,
            w.nombre as warehouse,
            s.cantidad,
            s.cantidad_reservada as reservada,
            s.cantidad - s.cantidad_reservada as disponible,
            s.costo_unitario as costo_promedio,
            s.cantidad * COALESCE(s.costo_unitario, 0) as valor_total,
            CASE WHEN s.cantidad - s.cantidad_reservada <= p.stock_minimo THEN true ELSE false END as bajo_stock
        FROM stock s
        JOIN products p ON p.id = s.product_id
        LEFT JOIN product_categories c ON c.id = p.categoria_id
        JOIN warehouses w ON w.id = s.warehouse_id
        WHERE {where}
        ORDER BY p.nombre
    """
    results = (await _exec(db, query, params)).all()
    return [
        {
            "producto": r["producto"],
            "sku": r["sku"],
            "categoria": r["categoria"],
            "warehouse": r["warehouse"],
            "cantidad": r["cantidad"],
            "reservada": r["reservada"],
            "disponible": r["disponible"],
            "costo_unitario": float(r["costo_promedio"]) if r["costo_promedio"] else 0,
            "valor_total": float(r["valor_total"]) if r["valor_total"] else 0,
            "bajo_stock": r["bajo_stock"],
        }
        for r in results
    ]


async def get_inventory_rotation(db: AsyncSession, company_id: str, supplier_id: Optional[str] = None) -> list:
    params = {"company_id": company_id}
    where_extra = ""
    if supplier_id:
        where_extra = " AND p.supplier_id = :supplier_id"
        params["supplier_id"] = supplier_id

    query = f"""
        SELECT
            p.nombre as producto,
            p.sku,
            COALESCE(sup.razon_social, sup.nombre_fantasia, 'Sin Proveedor') as supplier_name,
            COALESCE(SUM(vi.cantidad) FILTER (WHERE v.fecha >= CURRENT_DATE - INTERVAL '30 days'), 0) as ventas_30d,
            COALESCE((SELECT SUM(s.cantidad) FROM stock s WHERE s.product_id = p.id), 0) as stock_actual
        FROM products p
        LEFT JOIN suppliers sup ON sup.id = p.supplier_id
        LEFT JOIN sale_items vi ON vi.product_id = p.id
        LEFT JOIN sales v ON v.id = vi.sale_id AND v.estado <> 'cancelado' AND v.company_id = :company_id
        WHERE p.company_id = :company_id{where_extra}
        GROUP BY p.id, p.nombre, p.sku, sup.razon_social, sup.nombre_fantasia
    """
    results = (await _exec(db, query, params)).all()
    items = []
    for r in results:
        ventas_30d = int(r["ventas_30d"] or 0)
        stock = int(r["stock_actual"] or 0)
        if ventas_30d > 0:
            dias = round((stock / ventas_30d) * 30, 1)
            clasificacion = "A" if ventas_30d > 100 else "B" if ventas_30d > 30 else "C" if ventas_30d > 5 else "D"
        else:
            dias = 0.0
            clasificacion = "D"

        items.append({
            "producto": r["producto"],
            "sku": r["sku"],
            "ventas_30d": ventas_30d,
            "stock_actual": stock,
            "dias_inventario": dias,
            "clasificacion": clasificacion,
        })

    return sorted(items, key=lambda x: x["ventas_30d"], reverse=True)


async def get_fiscal_book(db: AsyncSession, company_id: str, tipo_libro: str = "ventas", fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> list:
    params = {"company_id": company_id}
    where = "v.estado <> 'cancelado' AND v.company_id = :company_id"
    if fecha_desde:
        where += " AND v.fecha >= :fecha_desde"
        params["fecha_desde"] = fecha_desde
    if fecha_hasta:
        where += " AND v.fecha < CAST(:fecha_hasta AS date) + interval '1 day'"
        params["fecha_hasta"] = fecha_hasta

    if tipo_libro == "ventas":
        query = f"""
            SELECT
                v.fecha,
                v.numero as nro_comprobante,
                NULL as ruc_emisor,
                c.ruc as ruc_receptor,
                c.razon_social,
                c.condicion_iva,
                v.base_gravada_5 as monto_5,
                v.base_gravada_10 as monto_10,
                v.base_exenta as monto_exento,
                v.iva_5 as iva_5,
                v.iva_10 as iva_10,
                v.total as total
            FROM sales v
            LEFT JOIN customers c ON c.id = v.customer_id
            WHERE {where}
            ORDER BY v.fecha
        """
    else:
        where_c = where.replace("v.", "po.")
        query = f"""
            SELECT
                po.fecha,
                po.numero as nro_comprobante,
                s.ruc as ruc_emisor,
                NULL as ruc_receptor,
                s.razon_social,
                'Contribuyente' as condicion_iva,
                0 as monto_5,
                po.total as monto_10,
                0 as monto_exento,
                0 as iva_5,
                ROUND(COALESCE(po.total,0) * 0.1 / 1.1, 0) as iva_10,
                po.total
            FROM purchase_orders po
            JOIN suppliers s ON s.id = po.supplier_id
            WHERE {where_c}
            ORDER BY po.fecha
        """

    results = (await _exec(db, query, params)).all()
    return [
        {
            "fecha": str(r["fecha"]) if r["fecha"] else None,
            "nro_comprobante": r["nro_comprobante"],
            "ruc_emisor": r["ruc_emisor"],
            "ruc_receptor": r["ruc_receptor"],
            "razon_social": r["razon_social"],
            "condicion_iva": r["condicion_iva"],
            "monto_5": float(r["monto_5"] or 0),
            "monto_10": float(r["monto_10"] or 0),
            "monto_exento": float(r["monto_exento"] or 0),
            "iva_5": float(r["iva_5"] or 0),
            "iva_10": float(r["iva_10"] or 0),
            "total": float(r["total"] or 0),
        }
        for r in results
    ]


async def get_fiscal_summary(db: AsyncSession, company_id: str, tipo_libro: str = "ventas", fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> dict:
    params = {"company_id": company_id}
    where = "v.estado <> 'cancelado' AND v.company_id = :company_id"
    if fecha_desde:
        where += " AND v.fecha >= :fecha_desde"
        params["fecha_desde"] = fecha_desde
    if fecha_hasta:
        where += " AND v.fecha < CAST(:fecha_hasta AS date) + interval '1 day'"
        params["fecha_hasta"] = fecha_hasta

    query = f"""
        SELECT
            COUNT(*) as total_operaciones,
            COALESCE(SUM(v.base_gravada_5), 0) as total_5,
            COALESCE(SUM(v.base_gravada_10), 0) as total_10,
            COALESCE(SUM(v.base_exenta), 0) as total_exento,
            COALESCE(SUM(v.iva_5), 0) as total_iva_5,
            COALESCE(SUM(v.iva_10), 0) as total_iva_10,
            COALESCE(SUM(v.total), 0) as total_general
        FROM sales v
        WHERE {where}
    """
    result = (await _exec(db, query, params)).first()
    return {
        "total_operaciones": result["total_operaciones"] or 0,
        "total_5": float(result["total_5"] or 0),
        "total_10": float(result["total_10"] or 0),
        "total_exento": float(result["total_exento"] or 0),
        "total_iva_5": float(result["total_iva_5"] or 0),
        "total_iva_10": float(result["total_iva_10"] or 0),
        "total_general": float(result["total_general"] or 0),
    }


async def get_fiscal_rg90_ventas(
    db: AsyncSession,
    company_id: str,
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
    punto_emision: Optional[str] = None,
    exclude_affected_br: bool = False,
    exclude_out_of_range: bool = True,
) -> dict:
    """Libro de Ventas bajo la Resolución General Nº 90/2021 (DNIT / SET Paraguay).

    Genera la estructura reglamentaria oficial de 19 campos para importación masiva
    al Sistema Marangatú y auditoría contable.
    Zona horaria inmutable: America/Asuncion.
    """
    comp_row = (await db.execute(
        text("SELECT razon_social, ruc, timbrado_numero, config FROM companies WHERE id = :cid"),
        {"cid": company_id}
    )).first()

    company_timbrado = "18545636"
    company_ruc = "80150377-9"
    company_razon = "GRUPO SANTA TERESA E.A.S."

    if comp_row:
        company_razon = comp_row.razon_social or company_razon
        company_ruc = comp_row.ruc or company_ruc
        config_dict = comp_row.config if isinstance(comp_row.config, dict) else {}
        company_timbrado = comp_row.timbrado_numero or config_dict.get("timbrado_dnit") or company_timbrado

    params = {"company_id": company_id}
    where = "v.company_id = :company_id AND v.estado IN ('confirmado', 'completada')"
    where += _build_tz_filter(fecha_desde, fecha_hasta, params, "v.fecha")

    if punto_emision and punto_emision != "todos":
        where += " AND COALESCE(v.numero_factura, v.numero) LIKE :punto_emision"
        params["punto_emision"] = f"{punto_emision}%"

    if exclude_out_of_range:
        where += (
            " AND (COALESCE(v.numero_factura, v.numero) !~ '^\\d{3}-\\d{3}-\\d{7}$'"
            " OR split_part(COALESCE(v.numero_factura, v.numero), '-', 3)::bigint BETWEEN 1 AND 40000)"
        )

    if exclude_affected_br:
        where += """ AND v.id NOT IN (
            SELECT DISTINCT vi.sale_id
            FROM sale_items vi
            JOIN sales v_sub ON v_sub.id = vi.sale_id
            JOIN products p ON p.id = vi.product_id
            JOIN suppliers sup ON sup.id = p.supplier_id
            LEFT JOIN customers c_sub ON c_sub.id = v_sub.customer_id
            WHERE (
                c_sub.id IS NULL
                OR UPPER(TRIM(c_sub.razon_social)) IN ('CONSUMIDOR FINAL', 'CLIENTE OCASIONAL', 'SIN NOMBRE', 'CLIENTE')
                OR c_sub.ruc IN ('4444444-3', '44444401-5', '4444444', '44444401')
            )
            AND (
                LOWER(COALESCE(sup.tipo_proveedor, '')) IN ('brasilero', 'br')
                OR LOWER(COALESCE(sup.pais, '')) LIKE '%brasil%'
                OR UPPER(COALESCE(sup.moneda_default, '')) = 'BRL'
                OR sup.razon_social ILIKE '%ANDRES%'
                OR sup.razon_social ILIKE '%LOPES COSMETICOS%'
                OR sup.razon_social ILIKE '%BOCCHI ATACADO%'
                OR (
                    (sup.ruc IS NULL OR TRIM(sup.ruc) IN ('', 'N/A', '0', '—', 'None') OR LENGTH(TRIM(sup.ruc)) < 5)
                    AND (sup.pais = 'Paraguay' OR sup.tipo_proveedor = 'nacional')
                )
            )
        )"""

    query = f"""
        SELECT
            v.id,
            COALESCE(v.numero_factura, v.numero) as nro_comprobante,
            v.timbrado_numero as timbrado_comprobante,
            TO_CHAR(v.fecha AT TIME ZONE 'America/Asuncion', 'DD/MM/YYYY') as fecha_emision_str,
            TO_CHAR(v.fecha AT TIME ZONE 'America/Asuncion', 'YYYY-MM-DD HH24:MI:SS') as fecha_asuncion_full,
            v.tipo_comprobante,
            v.condicion,
            v.estado,
            c.ruc as cliente_ruc,
            c.ci as cliente_ci,
            COALESCE(c.razon_social, c.nombre_fantasia, 'Sin Nombre') as cliente_razon_social,
            v.base_gravada_10 as base_10,
            v.base_gravada_5 as base_5,
            v.base_exenta as base_exenta,
            v.iva_10 as iva_10,
            v.iva_5 as iva_5,
            v.total as total
        FROM sales v
        LEFT JOIN customers c ON c.id = v.customer_id
        WHERE {where}
        ORDER BY v.fecha ASC, v.numero ASC
    """
    rows = (await _exec(db, query, params)).all()

    registros = []
    totales = {
        "cantidad_facturas": 0,
        "cantidad_nc": 0,
        "total_gravada_10": 0,
        "total_iva_10": 0,
        "total_gravada_5": 0,
        "total_iva_5": 0,
        "total_exenta": 0,
        "total_general": 0,
    }

    for r in rows:
        es_nc = (r["tipo_comprobante"] in ("nota_credito", "nc"))
        tipo_comprobante_cod = 110 if es_nc else 109  # 109 = Factura, 110 = Nota de Crédito

        raw_ruc = (r["cliente_ruc"] or "").strip()
        raw_ci = (r["cliente_ci"] or "").strip()
        raw_nombre = (r["cliente_razon_social"] or "Sin Nombre").strip()
        nombre_upper = raw_nombre.upper()

        def _clean_doc_digits(val: str) -> str:
            return re.sub(r"\D", "", val).lstrip("0")

        tipo_ident = 15
        num_ident = "44444401"
        clean_nombre = ""

        es_consumidor_final = nombre_upper in ("CONSUMIDOR FINAL", "SIN NOMBRE", "CLIENTE OCASIONAL", "CLIENTE")
        tiene_dv_ruc = "-" in raw_ruc
        ruc_base_raw = raw_ruc.split("-")[0] if tiene_dv_ruc else raw_ruc
        ruc_base_all_digits = re.sub(r"\D", "", ruc_base_raw)
        ruc_digits = ruc_base_all_digits.lstrip("0")
        raw_ci_digits = re.sub(r"\D", "", raw_ci)
        ci_digits = raw_ci_digits.lstrip("0")

        # 14 = Extranjero (CPF brasileño de 11 dígitos, con o sin -DV)
        es_cpf_en_ruc = len(ruc_base_all_digits) == 11
        es_cpf_en_ci = len(raw_ci_digits) == 11

        # Si el campo ruc NO tiene guion (-DV), es una CI copiada en ruc (no un RUC registrado)
        ci_efectiva = ci_digits or (ruc_digits if not tiene_dv_ruc else "")

        if (
            tiene_dv_ruc
            and ruc_digits
            and not es_consumidor_final
            and not es_cpf_en_ruc
            and ruc_digits not in ("44444401", "4444444")
            and 5 <= len(ruc_digits) <= 8
        ):
            tipo_ident = 11
            num_ident = ruc_digits
            clean_nombre = re.sub(r"[\r\n\t;]", " ", raw_nombre).strip()[:250]
        elif (es_cpf_en_ruc or es_cpf_en_ci) and not es_consumidor_final:
            tipo_ident = 14
            num_ident = ruc_base_all_digits if es_cpf_en_ruc else raw_ci_digits
            clean_nombre = re.sub(r"[\r\n\t;]", " ", raw_nombre).strip()[:250]
        elif (
            ci_efectiva
            and not es_consumidor_final
            and ci_efectiva not in ("44444401", "4444444")
            and 5 <= len(ci_efectiva) <= 8
        ):
            tipo_ident = 12
            num_ident = ci_efectiva
            clean_nombre = re.sub(r"[\r\n\t;]", " ", raw_nombre).strip()[:250]
        else:
            tipo_ident = 15
            num_ident = "44444401"
            clean_nombre = ""

        raw_num = str(r["nro_comprobante"] or "").strip()
        if "-" not in raw_num and len(raw_num) <= 7:
            formatted_num = f"001-011-{int(raw_num):07d}" if raw_num.isdigit() else raw_num
        elif raw_num.count("-") == 2:
            parts = raw_num.split("-")
            formatted_num = f"{parts[0]:0>3}-{parts[1]:0>3}-{int(parts[2]):07d}" if parts[2].isdigit() else raw_num
        else:
            formatted_num = raw_num

        base_10 = round(float(r["base_10"] or 0))
        iva_10 = round(float(r["iva_10"] or 0))
        base_5 = round(float(r["base_5"] or 0))
        iva_5 = round(float(r["iva_5"] or 0))
        exenta = round(float(r["base_exenta"] or 0))
        total_real = round(float(r["total"] or 0))

        # Estándar oficial DNIT (pág 7): montos con IVA INCLUIDO
        # Campo 9: MONTO GRAVADO AL 10% (IVA INCLUIDO)
        monto_gravado_10 = base_10 + iva_10
        # Campo 10: MONTO GRAVADO AL 5% (IVA INCLUIDO)
        monto_gravado_5 = base_5 + iva_5
        # Campo 11: MONTO NO GRAVADO O EXENTO
        monto_exento = exenta
        # Campo 12: MONTO TOTAL = (9) + (10) + (11)
        monto_total_calc = monto_gravado_10 + monto_gravado_5 + monto_exento
        monto_total = monto_total_calc if monto_total_calc > 0 else total_real

        condicion = str(r["condicion"] or "").lower()
        condicion_cod = 2 if condicion in ("credito", "credito_extra_club") else 1

        registro = {
            # 1: CÓDIGO TIPO DE REGISTRO (1 = Ventas)
            "tipo_registro": 1,
            # 2: CÓDIGO TIPO DE IDENTIFICACIÓN DEL COMPRADOR (11=RUC, 12=CI, 15=Sin Nombre)
            "tipo_identificacion": tipo_ident,
            # 3: NÚMERO DE IDENTIFICACIÓN DEL COMPRADOR (Sin DV)
            "numero_identificacion": num_ident,
            # 4: NOMBRE O RAZÓN SOCIAL DEL COMPRADOR
            "nombre_comprador": clean_nombre,
            # 5: CÓDIGO TIPO DE COMPROBANTE (109 = Factura, 110 = Nota de Crédito)
            "tipo_comprobante": tipo_comprobante_cod,
            "tipo_comprobante_label": "Nota de Crédito" if es_nc else "Factura",
            # 6: FECHA DE EMISIÓN DEL COMPROBANTE (dd/mm/aaaa)
            "fecha_emision": r["fecha_emision_str"],
            "fecha_asuncion": r["fecha_asuncion_full"],
            # 7: NÚMERO DE TIMBRADO (8 dígitos)
            "timbrado": r.get("timbrado_comprobante") or company_timbrado,
            # 8: NÚMERO DEL COMPROBANTE (###-###-#######)
            "numero_comprobante": formatted_num,
            # 9: MONTO GRAVADO AL 10% (IVA INCLUIDO)
            "monto_gravado_10": monto_gravado_10,
            "gravada_10": base_10,
            "iva_10": iva_10,
            # 10: MONTO GRAVADO AL 5% (IVA INCLUIDO)
            "monto_gravado_5": monto_gravado_5,
            "gravada_5": base_5,
            "iva_5": iva_5,
            # 11: MONTO NO GRAVADO O EXENTO
            "monto_exento": monto_exento,
            "exenta": exenta,
            # 12: MONTO TOTAL DEL COMPROBANTE
            "monto_total": monto_total,
            "total": monto_total,
            # 13: CÓDIGO CONDICIÓN DE VENTA (1 = Contado, 2 = Crédito)
            "condicion": condicion_cod,
            "condicion_label": "Crédito" if condicion_cod == 2 else "Contado",
            # 14: OPERACIÓN EN MONEDA EXTRANJERA (N / S)
            "moneda_extranjera": "N",
            # 15: IMPUTA AL IVA (S / N)
            "imputa_iva": "S",
            # 16: IMPUTA AL IRE (S / N)
            "imputa_ire": "S",
            # 17: IMPUTA AL IRP-RSP (S / N)
            "imputa_irp": "N",
            # 18: NÚMERO DEL COMPROBANTE DE VENTA ASOCIADO
            "comprobante_asociado_numero": formatted_num if es_nc else "",
            # 19: TIMBRADO DEL COMPROBANTE DE VENTA ASOCIADO
            "comprobante_asociado_timbrado": company_timbrado if es_nc else "",
        }
        registros.append(registro)

        if es_nc:
            totales["cantidad_nc"] += 1
        else:
            totales["cantidad_facturas"] += 1

        totales["total_gravada_10"] += base_10
        totales["total_iva_10"] += iva_10
        totales["total_gravada_5"] += base_5
        totales["total_iva_5"] += iva_5
        totales["total_exenta"] += exenta
        totales["total_general"] += monto_total

    return {
        "company": {
            "razon_social": company_razon,
            "ruc": company_ruc,
            "timbrado": company_timbrado,
        },
        "periodo": {
            "fecha_desde": str(fecha_desde) if fecha_desde else None,
            "fecha_hasta": str(fecha_hasta) if fecha_hasta else None,
            "punto_emision": punto_emision or "todos",
        },
        "totales": totales,
        "registros": registros,
    }



async def get_financial_summary(db: AsyncSession, company_id: str, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> dict:
    params = {"company_id": company_id}
    where = "estado <> 'cancelado' AND company_id = :company_id"
    if fecha_desde:
        where += " AND fecha >= :fecha_desde"
        params["fecha_desde"] = fecha_desde
    if fecha_hasta:
        where += " AND fecha < CAST(:fecha_hasta AS date) + interval '1 day'"
        params["fecha_hasta"] = fecha_hasta

    ingresos = (await _exec(db, f"SELECT COALESCE(SUM(total), 0) as total FROM sales WHERE {where}", params)).first()
    egresos = (await _exec(db, f"SELECT COALESCE(SUM(total), 0) as total FROM purchase_orders WHERE {where}", params)).first()
    # customer_accounts está vacía/huérfana (0 filas) — la fuente real y poblada
    # de cuentas por cobrar es accounts_receivable (saldo_pendiente/estado), la
    # misma que usa el resto del código (ver financial/service.py).
    por_cobrar = (await _exec(
        db, "SELECT COALESCE(SUM(saldo_pendiente), 0) as total FROM accounts_receivable WHERE estado = 'pendiente' AND company_id = :company_id",
        {"company_id": company_id},
    )).first()
    r_ap = await db.execute(
        select(func.coalesce(func.sum(SupplierInvoice.saldo_pendiente), 0))
        .where(SupplierInvoice.estado == "pendiente", SupplierInvoice.company_id == uuid.UUID(company_id))
    )
    por_pagar = {"total": r_ap.scalar()}

    ingresos_total = float(ingresos["total"] or 0)
    egresos_total = float(egresos["total"] or 0)

    return {
        "ingresos": ingresos_total,
        "egresos": egresos_total,
        "saldo": ingresos_total - egresos_total,
        "cuentas_por_cobrar": float(por_cobrar["total"] or 0),
        "cuentas_por_pagar": float(por_pagar["total"] or 0),
        "flujo_caja": ingresos_total - egresos_total,
    }


async def get_financial_by_day(db: AsyncSession, company_id: str, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> list:
    params = {"company_id": company_id}
    where = "estado <> 'cancelado' AND company_id = :company_id"
    if fecha_desde:
        where += " AND fecha >= :fecha_desde"
        params["fecha_desde"] = fecha_desde
    if fecha_hasta:
        where += " AND fecha < CAST(:fecha_hasta AS date) + interval '1 day'"
        params["fecha_hasta"] = fecha_hasta

    query = f"""
        SELECT
            DATE(fecha) as fecha,
            COALESCE(SUM(total), 0) as ingresos,
            0 as egresos,
            COALESCE(SUM(total), 0) as saldo
        FROM sales
        WHERE {where}
        GROUP BY DATE(fecha)
        ORDER BY fecha
    """
    results = (await _exec(db, query, params)).all()
    return [
        {
            "fecha": str(r["fecha"]) if r["fecha"] else None,
            "ingresos": float(r["ingresos"]),
            "egresos": float(r["egresos"]),
            "saldo": float(r["saldo"]),
        }
        for r in results
    ]


async def get_fifo_costing(db: AsyncSession, company_id: str, product_id=None, warehouse_id=None) -> list:
    params = {"company_id": company_id}
    where = "sl.cantidad_disponible > 0 AND sl.company_id = :company_id"
    if product_id:
        where += " AND sl.product_id = :product_id"
        params["product_id"] = product_id
    if warehouse_id:
        where += " AND sl.warehouse_id = :warehouse_id"
        params["warehouse_id"] = warehouse_id

    query = f"""
        SELECT
            sl.product_id,
            p.nombre as producto,
            p.sku,
            c.nombre as categoria,
            w.nombre as warehouse,
            sl.id as lot_id,
            sl.cantidad_disponible,
            sl.costo_unitario,
            sl.costo_total,
            sl.fecha_ingreso,
            sl.referencia,
            sl.fecha_vencimiento
        FROM stock_lots sl
        JOIN products p ON p.id = sl.product_id
        LEFT JOIN product_categories c ON c.id = p.categoria_id
        JOIN warehouses w ON w.id = sl.warehouse_id
        WHERE {where}
        ORDER BY sl.product_id, sl.fecha_ingreso ASC
    """
    results = (await _exec(db, query, params)).all()

    products = {}
    for r in results:
        pid = str(r["product_id"])
        if pid not in products:
            products[pid] = {
                "producto": r["producto"],
                "sku": r["sku"],
                "categoria": r["categoria"],
                "warehouse": r["warehouse"],
                "total_stock": 0,
                "total_costo": 0.0,
                "fifo_costo_unitario": 0.0,
                "lotes": [],
            }

        costo = float(r["costo_unitario"])
        cantidad = int(r["cantidad_disponible"])
        costo_total = float(r["costo_total"])

        products[pid]["total_stock"] += cantidad
        products[pid]["total_costo"] += costo_total
        products[pid]["lotes"].append({
            "lot_id": str(r["lot_id"]),
            "cantidad": cantidad,
            "costo_unitario": costo,
            "costo_total": costo_total,
            "fecha_ingreso": str(r["fecha_ingreso"]),
            "referencia": r["referencia"],
            "fecha_vencimiento": str(r["fecha_vencimiento"]) if r["fecha_vencimiento"] else None,
        })

    if not results:
        fallback_query = f"""
            SELECT s.product_id, p.nombre as producto, p.sku, c.nombre as categoria,
                   w.nombre as warehouse, s.cantidad as total_stock,
                   COALESCE(s.costo_unitario, p.costo_promedio, p.ultimo_costo, 0) as fifo_costo_unitario,
                   s.cantidad * COALESCE(s.costo_unitario, p.costo_promedio, p.ultimo_costo, 0) as total_costo
            FROM stock s
            JOIN products p ON p.id = s.product_id
            LEFT JOIN product_categories c ON c.id = p.categoria_id
            JOIN warehouses w ON w.id = s.warehouse_id
            WHERE s.cantidad > 0 AND w.company_id = :company_id
            ORDER BY s.cantidad DESC
            LIMIT 1000
        """
        stock_res = (await _exec(db, fallback_query, {"company_id": company_id})).all()
        return [
            {
                "producto": r["producto"],
                "sku": r["sku"],
                "categoria": r["categoria"] or "General",
                "warehouse": r["warehouse"] or "Principal",
                "total_stock": int(r["total_stock"]),
                "total_costo": float(r["total_costo"]),
                "fifo_costo_unitario": float(r["fifo_costo_unitario"]),
                "lotes": [],
            }
            for r in stock_res
        ]

    for pid, data in products.items():
        if data["total_stock"] > 0:
            data["fifo_costo_unitario"] = round(data["total_costo"] / data["total_stock"], 0)

    return sorted(products.values(), key=lambda x: x["total_stock"], reverse=True)


async def get_lifo_costing(db: AsyncSession, company_id: str, product_id=None, warehouse_id=None) -> list:
    params = {"company_id": company_id}
    where = "sl.cantidad_disponible > 0 AND sl.company_id = :company_id"
    if product_id:
        where += " AND sl.product_id = :product_id"
        params["product_id"] = product_id
    if warehouse_id:
        where += " AND sl.warehouse_id = :warehouse_id"
        params["warehouse_id"] = warehouse_id

    query = f"""
        SELECT
            sl.product_id,
            p.nombre as producto,
            p.sku,
            c.nombre as categoria,
            w.nombre as warehouse,
            sl.id as lot_id,
            sl.cantidad_disponible,
            sl.costo_unitario,
            sl.costo_total,
            sl.fecha_ingreso,
            sl.referencia,
            sl.fecha_vencimiento
        FROM stock_lots sl
        JOIN products p ON p.id = sl.product_id
        LEFT JOIN product_categories c ON c.id = p.categoria_id
        JOIN warehouses w ON w.id = sl.warehouse_id
        WHERE {where}
        ORDER BY sl.product_id, sl.fecha_ingreso DESC
    """
    results = (await _exec(db, query, params)).all()

    if not results:
        fallback_query = f"""
            SELECT s.product_id, p.nombre as producto, p.sku, c.nombre as categoria,
                   w.nombre as warehouse, s.cantidad as total_stock,
                   COALESCE(p.ultimo_costo, s.costo_unitario, p.costo_promedio, 0) as lifo_costo_unitario,
                   s.cantidad * COALESCE(p.ultimo_costo, s.costo_unitario, p.costo_promedio, 0) as total_costo
            FROM stock s
            JOIN products p ON p.id = s.product_id
            LEFT JOIN product_categories c ON c.id = p.categoria_id
            JOIN warehouses w ON w.id = s.warehouse_id
            WHERE s.cantidad > 0 AND w.company_id = :company_id
            ORDER BY s.cantidad DESC
            LIMIT 1000
        """
        stock_res = (await _exec(db, fallback_query, {"company_id": company_id})).all()
        return [
            {
                "producto": r["producto"],
                "sku": r["sku"],
                "categoria": r["categoria"] or "General",
                "warehouse": r["warehouse"] or "Principal",
                "total_stock": int(r["total_stock"]),
                "total_costo": float(r["total_costo"]),
                "lifo_costo_unitario": float(r["lifo_costo_unitario"]),
                "lotes": [],
            }
            for r in stock_res
        ]

    products = {}
    for r in results:
        pid = str(r["product_id"])
        if pid not in products:
            products[pid] = {
                "producto": r["producto"],
                "sku": r["sku"],
                "categoria": r["categoria"],
                "warehouse": r["warehouse"],
                "total_stock": 0,
                "total_costo": 0.0,
                "lifo_costo_unitario": 0.0,
                "lotes": [],
            }

        costo = float(r["costo_unitario"])
        cantidad = int(r["cantidad_disponible"])
        costo_total = float(r["costo_total"])

        products[pid]["total_stock"] += cantidad
        products[pid]["total_costo"] += costo_total
        products[pid]["lotes"].append({
            "lot_id": str(r["lot_id"]),
            "cantidad": cantidad,
            "costo_unitario": costo,
            "costo_total": costo_total,
            "fecha_ingreso": str(r["fecha_ingreso"]),
            "referencia": r["referencia"],
            "fecha_vencimiento": str(r["fecha_vencimiento"]) if r["fecha_vencimiento"] else None,
        })

    for pid, data in products.items():
        if data["total_stock"] > 0:
            data["lifo_costo_unitario"] = round(data["total_costo"] / data["total_stock"], 0)

    return sorted(products.values(), key=lambda x: x["total_stock"], reverse=True)


async def get_cost_comparison(db: AsyncSession, company_id: str, product_id=None, warehouse_id=None) -> list:
    fifo_data = await get_fifo_costing(db, company_id, product_id, warehouse_id)
    lifo_data = await get_lifo_costing(db, company_id, product_id, warehouse_id)

    lifo_map = {item["producto"]: item for item in lifo_data}

    comparison = []
    for item in fifo_data:
        lifo_item = lifo_map.get(item["producto"], {})
        fifo_unit = item.get("fifo_costo_unitario", 0)
        lifo_unit = lifo_item.get("lifo_costo_unitario", fifo_unit)
        weighted_avg = fifo_unit

        diff = fifo_unit - lifo_unit if lifo_unit > 0 else 0
        diff_pct = round((diff / max(lifo_unit, 1)) * 100, 1) if lifo_unit > 0 else 0

        comparison.append({
            "producto": item["producto"],
            "sku": item["sku"],
            "categoria": item.get("categoria", "General"),
            "warehouse": item.get("warehouse", "Principal"),
            "total_stock": item["total_stock"],
            "fifo_costo": fifo_unit,
            "fifo_valor_total": item["total_costo"],
            "lifo_costo": lifo_unit,
            "lifo_valor_total": lifo_item.get("total_costo", item["total_costo"]),
            "weighted_avg_costo": weighted_avg,
            "diferencia_fifo_lifo": round(diff, 0),
            "diferencia_pct": diff_pct,
        })

    return comparison


async def get_inventory_valuation(
    db: AsyncSession,
    company_id: str,
    warehouse_id: Optional[str] = None,
    supplier_id: Optional[str] = None,
    fecha_corte: Optional[date] = None,
    section_id: Optional[str] = None,
    category_id: Optional[str] = None,
) -> dict:
    """Stock valorizado con soporte para filtro de proveedor, sección, categoría
    y reconstrucción histórica hacia atrás a fecha de corte por delta de inventory_movements."""
    params = {"company_id": company_id}
    where_prod = "p.company_id = :company_id AND w.company_id = :company_id"
    if warehouse_id:
        where_prod += " AND s.warehouse_id = :warehouse_id"
        params["warehouse_id"] = warehouse_id
    if supplier_id:
        where_prod += " AND p.supplier_id = :supplier_id"
        params["supplier_id"] = supplier_id
    if section_id:
        if section_id == "sin-seccion":
            where_prod += " AND pc.section_id IS NULL"
        else:
            where_prod += " AND pc.section_id = CAST(:section_id AS uuid)"
            params["section_id"] = section_id
    if category_id:
        if category_id == "sin-categoria":
            where_prod += " AND p.categoria_id IS NULL"
        else:
            where_prod += " AND p.categoria_id = CAST(:category_id AS uuid)"
            params["category_id"] = category_id

    if fecha_corte:
        # Reconstrucción hacia atrás: Stock(fecha_corte) = Stock(actual) - Movimientos(posteriores)
        params["fecha_corte"] = fecha_corte
        query = f"""
            WITH post_movs AS (
                SELECT
                    im.product_id,
                    im.warehouse_id,
                    SUM(im.cantidad) as delta_post
                FROM inventory_movements im
                WHERE im.company_id = :company_id
                  AND im.created_at >= (CAST(:fecha_corte AS DATE) + interval '1 day') AT TIME ZONE 'America/Asuncion'
                  AND im.tipo NOT IN ('correccion_sistema', 'saldo_inicial')
                GROUP BY im.product_id, im.warehouse_id
            )
            SELECT
                p.id as product_id,
                p.sku,
                p.nombre as producto,
                p.unidad_medida,
                COALESCE(pc.id::text, 'sin-categoria') as category_id,
                COALESCE(pc.nombre, '') as categoria,
                COALESCE(ps.id::text, 'sin-seccion') as section_id,
                COALESCE(ps.nombre, 'Sin Sección') as section_name,
                COALESCE(p.precio_venta, 0) as precio_venta,
                COALESCE(p.stock_minimo, 0) as stock_minimo,
                p.supplier_id,
                COALESCE(sup.razon_social, sup.nombre_fantasia, 'Sin Proveedor Asignado') as supplier_name,
                w.id as warehouse_id,
                w.nombre as warehouse_name,
                COALESCE(s.costo_unitario, p.costo_promedio, p.ultimo_costo, 0) as costo_unitario,
                GREATEST(0, s.cantidad - COALESCE(pm.delta_post, 0)) as stock,
                (GREATEST(0, s.cantidad - COALESCE(pm.delta_post, 0)) * COALESCE(s.costo_unitario, p.costo_promedio, p.ultimo_costo, 0)) as valor_total
            FROM stock s
            JOIN products p ON p.id = s.product_id
            JOIN warehouses w ON w.id = s.warehouse_id
            LEFT JOIN product_categories pc ON pc.id = p.categoria_id
            LEFT JOIN product_sections ps ON ps.id = pc.section_id
            LEFT JOIN suppliers sup ON sup.id = p.supplier_id
            LEFT JOIN post_movs pm ON pm.product_id = s.product_id AND pm.warehouse_id = s.warehouse_id
            WHERE {where_prod}
              AND (s.cantidad - COALESCE(pm.delta_post, 0)) > 0
            ORDER BY valor_total DESC
        """
    else:
        query = f"""
            SELECT
                p.id as product_id,
                p.sku,
                p.nombre as producto,
                p.unidad_medida,
                COALESCE(pc.id::text, 'sin-categoria') as category_id,
                COALESCE(pc.nombre, '') as categoria,
                COALESCE(ps.id::text, 'sin-seccion') as section_id,
                COALESCE(ps.nombre, 'Sin Sección') as section_name,
                COALESCE(p.precio_venta, 0) as precio_venta,
                COALESCE(p.stock_minimo, 0) as stock_minimo,
                p.supplier_id,
                COALESCE(sup.razon_social, sup.nombre_fantasia, 'Sin Proveedor Asignado') as supplier_name,
                w.id as warehouse_id,
                w.nombre as warehouse_name,
                COALESCE(s.costo_unitario, p.costo_promedio, p.ultimo_costo, 0) as costo_unitario,
                s.cantidad as stock,
                (s.cantidad * COALESCE(s.costo_unitario, p.costo_promedio, p.ultimo_costo, 0)) as valor_total
            FROM stock s
            JOIN products p ON p.id = s.product_id
            JOIN warehouses w ON w.id = s.warehouse_id
            LEFT JOIN product_categories pc ON pc.id = p.categoria_id
            LEFT JOIN product_sections ps ON ps.id = pc.section_id
            LEFT JOIN suppliers sup ON sup.id = p.supplier_id
            WHERE {where_prod} AND s.cantidad > 0
            ORDER BY valor_total DESC
        """

    rows = list(await _exec(db, query, params))

    items = []
    by_warehouse_dict: dict[str, dict] = {}
    by_supplier_dict: dict[str, dict] = {}
    by_section_dict: dict[str, dict] = {}

    total_value = 0.0
    total_units = 0.0
    unique_products = set()

    for r in rows:
        val = float(r["valor_total"] or 0)
        stk = float(r["stock"] or 0)
        costo_u = float(r["costo_unitario"] or 0)
        p_venta = float(r["precio_venta"] or 0)
        val_venta = stk * p_venta
        margen_pct = round(((p_venta - costo_u) / p_venta) * 100, 1) if p_venta > 0 else 0.0
        p_id = str(r["product_id"])
        w_id = str(r["warehouse_id"])
        w_name = str(r["warehouse_name"])
        s_id = str(r["supplier_id"] or "none")
        s_name = str(r["supplier_name"])
        sec_id = str(r["section_id"] or "sin-seccion")
        sec_name = str(r["section_name"] or "Sin Sección")

        total_value += val
        total_units += stk
        unique_products.add(p_id)

        items.append({
            "product_id": p_id,
            "sku": r["sku"] or "",
            "producto": r["producto"] or "",
            "unidad_medida": r["unidad_medida"] or "UN",
            "category_id": r["category_id"] or "sin-categoria",
            "categoria": r["categoria"] or "",
            "section_id": sec_id,
            "section_name": sec_name,
            "stock_minimo": float(r["stock_minimo"] or 0),
            "supplier_id": str(r["supplier_id"]) if r["supplier_id"] else None,
            "supplier_name": s_name,
            "warehouse_id": w_id,
            "warehouse_name": w_name,
            "costo_unitario": costo_u,
            "precio_venta": p_venta,
            "margen_pct": margen_pct,
            "valor_venta_potencial": val_venta,
            "stock": stk,
            "valor_total": val,
        })

        # Agrupación por depósito
        if w_id not in by_warehouse_dict:
            by_warehouse_dict[w_id] = {
                "warehouse_id": w_id,
                "warehouse_name": w_name,
                "total_products": 0,
                "total_units": 0.0,
                "total_value": 0.0,
                "_prods": set(),
            }
        by_warehouse_dict[w_id]["total_value"] += val
        by_warehouse_dict[w_id]["total_units"] += stk
        by_warehouse_dict[w_id]["_prods"].add(p_id)

        # Agrupación por proveedor
        if s_id not in by_supplier_dict:
            by_supplier_dict[s_id] = {
                "supplier_id": s_id if s_id != "none" else None,
                "supplier_name": s_name,
                "total_products": 0,
                "total_units": 0.0,
                "total_value": 0.0,
                "_prods": set(),
            }
        by_supplier_dict[s_id]["total_value"] += val
        by_supplier_dict[s_id]["total_units"] += stk
        by_supplier_dict[s_id]["_prods"].add(p_id)

        # Agrupación por sección
        if sec_id not in by_section_dict:
            by_section_dict[sec_id] = {
                "section_id": sec_id,
                "section_name": sec_name,
                "total_products": 0,
                "total_units": 0.0,
                "total_value": 0.0,
                "_prods": set(),
            }
        by_section_dict[sec_id]["total_value"] += val
        by_section_dict[sec_id]["total_units"] += stk
        by_section_dict[sec_id]["_prods"].add(p_id)

    by_warehouse = []
    for w in by_warehouse_dict.values():
        by_warehouse.append({
            "warehouse_id": w["warehouse_id"],
            "warehouse_name": w["warehouse_name"],
            "total_products": len(w["_prods"]),
            "total_units": w["total_units"],
            "total_value": w["total_value"],
            "percentage": round((w["total_value"] / max(total_value, 1)) * 100, 1),
        })

    by_supplier = []
    for s in by_supplier_dict.values():
        by_supplier.append({
            "supplier_id": s["supplier_id"],
            "supplier_name": s["supplier_name"],
            "total_products": len(s["_prods"]),
            "total_units": s["total_units"],
            "total_value": s["total_value"],
            "percentage": round((s["total_value"] / max(total_value, 1)) * 100, 1),
        })
    by_supplier.sort(key=lambda x: x["total_value"], reverse=True)

    by_section = []
    for sec in by_section_dict.values():
        by_section.append({
            "section_id": sec["section_id"],
            "section_name": sec["section_name"],
            "total_products": len(sec["_prods"]),
            "total_units": sec["total_units"],
            "total_value": sec["total_value"],
            "percentage": round((sec["total_value"] / max(total_value, 1)) * 100, 1),
        })
    by_section.sort(key=lambda x: x["total_value"], reverse=True)

    snapshot_oficial = None
    total_value_reconstruido = total_value
    if fecha_corte and not warehouse_id and not supplier_id and not section_id and not category_id:
        snap_rows = list(
            await _exec(
                db,
                """
                SELECT total_valor, origen, nota
                FROM inventory_valuation_snapshots
                WHERE company_id = :company_id AND fecha_corte = :fecha_corte
                LIMIT 1
                """,
                {"company_id": company_id, "fecha_corte": fecha_corte},
            )
        )
        if snap_rows:
            snap = snap_rows[0]
            total_value = float(snap["total_valor"])
            snapshot_oficial = {"origen": snap["origen"], "nota": snap["nota"]}

    return {
        "fecha_corte": str(fecha_corte) if fecha_corte else None,
        "total_value": total_value,
        "total_value_reconstruido_sku": total_value_reconstruido,
        "snapshot_oficial": snapshot_oficial,
        "total_products": len(unique_products),
        "total_units": total_units,
        "by_warehouse": by_warehouse,
        "by_supplier": by_supplier,
        "by_section": by_section,
        "items": items,
    }


async def get_expenses_by_category(db: AsyncSession, company_id: str, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> list:
    params = {"company_id": company_id}
    # anulado=false: un gasto anulado (Caja Chica) no es un gasto real, no
    # tiene que sumar acá — se estaba colando antes de este fix.
    where = "e.estado <> 'rechazado' AND e.anulado = false AND e.company_id = :company_id"
    if fecha_desde:
        where += " AND e.fecha_gasto >= :fecha_desde"
        params["fecha_desde"] = fecha_desde
    if fecha_hasta:
        where += " AND e.fecha_gasto < CAST(:fecha_hasta AS date) + interval '1 day'"
        params["fecha_hasta"] = fecha_hasta

    query = f"""
        SELECT
            COALESCE(ec.nombre, 'Sin categoría') as categoria,
            COUNT(*) as cantidad,
            SUM(e.monto) as monto
        FROM expenses e
        LEFT JOIN expense_categories ec ON ec.id = e.category_id
        WHERE {where}
        GROUP BY ec.nombre
        ORDER BY monto DESC
    """
    results = (await _exec(db, query, params)).all()
    total = float(sum(r["monto"] for r in results)) or 1
    return [
        {
            "categoria": r["categoria"],
            "cantidad": int(r["cantidad"]),
            "monto": float(r["monto"]),
            "porcentaje": round((float(r["monto"]) / total) * 100, 1),
        }
        for r in results
    ]


async def get_chart_comparison(
    db: AsyncSession,
    company_id: str,
    agrupar_por: str = "dia",
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
) -> dict:
    """Tres series de ventas + dos series de rentabilidad en Gs:
       actual | semana_pasada | meta | margen_real | margen_meta
       100% con datos reales sincronizados con el período."""
    import calendar
    import zoneinfo
    from datetime import datetime, timedelta

    tz = zoneinfo.ZoneInfo("America/Asuncion")
    now_py = datetime.now(tz)
    today = now_py.date()

    if fecha_desde is None:
        fecha_desde = today
    if fecha_hasta is None:
        fecha_hasta = today

    # Meta de margen bruto comercial configurada en Gerente IA (22%)
    MARGEN_OBJETIVO_PCT = 0.22

    # Cualquier rango de 1 solo día (Hoy, Ayer o cualquier fecha histórica puntual)
    # debe desglosarse por hora para trazar la curva real intradía en lugar de 1 punto aislado.
    effective_agrupar = "hora" if (agrupar_por == "hora" or fecha_desde == fecha_hasta) else agrupar_por

    if effective_agrupar == "hora":
        d_start = datetime(fecha_desde.year, fecha_desde.month, fecha_desde.day, 0, 0, 0, tzinfo=tz)
        d_end = d_start + timedelta(days=1)

        lw_start = d_start - timedelta(days=7)
        lw_end = lw_start + timedelta(days=1)

        lm_month = fecha_desde.month - 1 if fecha_desde.month > 1 else 12
        lm_year = fecha_desde.year if fecha_desde.month > 1 else fecha_desde.year - 1
        max_d_lm = calendar.monthrange(lm_year, lm_month)[1]
        lm_start = datetime(lm_year, lm_month, min(fecha_desde.day, max_d_lm), 0, 0, 0, tzinfo=tz)
        lm_end = lm_start + timedelta(days=1)

        # Consulta con ventas y costos exactos por hora (misma fuente canónica: neto de devoluciones aprobadas)
        q_hour_cost = text("""
            WITH filtered_sales AS MATERIALIZED (
                SELECT v.id, v.fecha, v.total
                FROM sales v
                WHERE v.company_id = :cid AND v.estado NOT IN ('cancelado', 'devuelto')
                  AND v.fecha >= :start_dt AND v.fecha < :end_dt
            ),
            sale_cost AS (
                SELECT
                    vi.sale_id,
                    SUM(vi.cantidad * COALESCE(NULLIF(vi.costo_unitario, 0), NULLIF(p.costo_promedio, 0), p.ultimo_costo, 0)) as costo_venta
                FROM sale_items vi
                JOIN filtered_sales fs ON fs.id = vi.sale_id
                LEFT JOIN products p ON p.id = vi.product_id
                GROUP BY vi.sale_id
            ),
            sale_ret AS (
                SELECT
                    r.sale_id,
                    COALESCE(SUM(r.total), 0) as ret_monto
                FROM returns r
                JOIN filtered_sales fs ON fs.id = r.sale_id
                WHERE r.estado = 'aprobado'
                GROUP BY r.sale_id
            ),
            sale_ret_cost AS (
                SELECT
                    r.sale_id,
                    COALESCE(SUM(ri.cantidad * COALESCE(NULLIF(si.costo_unitario, 0), NULLIF(p.costo_promedio, 0), p.ultimo_costo, 0)), 0) as ret_costo
                FROM return_items ri
                JOIN returns r ON r.id = ri.return_id
                JOIN filtered_sales fs ON fs.id = r.sale_id
                LEFT JOIN sale_items si ON si.id = ri.sale_item_id
                LEFT JOIN products p ON p.id = ri.product_id
                WHERE r.estado = 'aprobado'
                GROUP BY r.sale_id
            )
            SELECT
                TO_CHAR(fs.fecha AT TIME ZONE 'America/Asuncion', 'HH24:00') as hora,
                COUNT(fs.id) as tickets,
                GREATEST(0, COALESCE(SUM(fs.total), 0) - COALESCE(SUM(sr.ret_monto), 0)) as total_venta,
                GREATEST(0, COALESCE(SUM(sc.costo_venta), 0) - COALESCE(SUM(src.ret_costo), 0)) as total_costo
            FROM filtered_sales fs
            LEFT JOIN sale_cost sc ON sc.sale_id = fs.id
            LEFT JOIN sale_ret sr ON sr.sale_id = fs.id
            LEFT JOIN sale_ret_cost src ON src.sale_id = fs.id
            GROUP BY 1 ORDER BY 1
        """)

        rows_actual = (await db.execute(q_hour_cost, {"cid": company_id, "start_dt": d_start, "end_dt": d_end})).fetchall()
        rows_lw = (await db.execute(q_hour_cost, {"cid": company_id, "start_dt": lw_start, "end_dt": lw_end})).fetchall()
        rows_lm = (await db.execute(q_hour_cost, {"cid": company_id, "start_dt": lm_start, "end_dt": lm_end})).fetchall()

        actual_by_hour = {r[0]: (float(r[2]), float(r[3]), int(r[1])) for r in rows_actual if r[0]}
        lw_by_hour = {r[0]: float(r[2]) for r in rows_lw if r[0]}
        lm_by_hour = {r[0]: float(r[2]) for r in rows_lm if r[0]}

        current_hour_str = now_py.strftime("%H:00")
        is_today = (fecha_desde == today)

        seen_hours = [
            int(hk[:2])
            for hk in (set(actual_by_hour.keys()) | set(lw_by_hour.keys()) | set(lm_by_hour.keys()))
            if len(hk) >= 2 and hk[:2].isdigit()
        ]
        min_hour = min([6] + seen_hours)
        max_hour = max([22] + seen_hours)
        all_hours = [f"{h:02d}:00" for h in range(min_hour, max_hour + 1)]
        series = []
        for h in all_hours:
            has_passed = (not is_today) or (h <= current_hour_str)
            act_val, act_cost, tix = actual_by_hour.get(h, (0.0, 0.0, 0))
            lw_val = lw_by_hour.get(h, 0.0)
            lm_val = lm_by_hour.get(h, 0.0)
            meta_val = round(lm_val * 1.10)

            # Rentabilidad real en Gs y meta de rentabilidad en Gs
            real_margin = max(0.0, act_val - act_cost)
            meta_margin = round(meta_val * MARGEN_OBJETIVO_PCT)

            actual_field = act_val if has_passed else None
            margin_field = real_margin if has_passed else None

            series.append({
                "label": h,
                "actual": actual_field,
                "mes_pasado": lm_val,
                "semana_pasada": lw_val,
                "meta": meta_val,
                "rentabilidad_real": margin_field,
                "rentabilidad_meta": meta_margin,
                "margen_pct": round((real_margin / act_val * 100), 1) if act_val > 0 else 0,
                "tickets": tix if has_passed else 0,
            })

        return {
            "series": series,
            "totales": {
                "actual": sum((s["actual"] or 0) for s in series),
                "mes_pasado": sum(s["mes_pasado"] for s in series),
                "semana_pasada": sum(s["semana_pasada"] for s in series),
                "meta": sum(s["meta"] for s in series),
                "rentabilidad_real": sum((s["rentabilidad_real"] or 0) for s in series),
                "rentabilidad_meta": sum(s["rentabilidad_meta"] for s in series),
            }
        }

    else:
        d_start = datetime(fecha_desde.year, fecha_desde.month, fecha_desde.day, 0, 0, 0, tzinfo=tz)
        d_end = datetime(fecha_hasta.year, fecha_hasta.month, fecha_hasta.day, 0, 0, 0, tzinfo=tz) + timedelta(days=1)

        lw_start = d_start - timedelta(days=7)
        lw_end = d_end - timedelta(days=7)

        lm_month = fecha_desde.month - 1 if fecha_desde.month > 1 else 12
        lm_year = fecha_desde.year if fecha_desde.month > 1 else fecha_desde.year - 1
        max_d_start = calendar.monthrange(lm_year, lm_month)[1]
        lm_start = datetime(lm_year, lm_month, min(fecha_desde.day, max_d_start), 0, 0, 0, tzinfo=tz)

        lm_hasta_m = fecha_hasta.month - 1 if fecha_hasta.month > 1 else 12
        lm_hasta_y = fecha_hasta.year if fecha_hasta.month > 1 else fecha_hasta.year - 1
        max_d_end = calendar.monthrange(lm_hasta_y, lm_hasta_m)[1]
        lm_end = datetime(lm_hasta_y, lm_hasta_m, min(fecha_hasta.day, max_d_end), 0, 0, 0, tzinfo=tz) + timedelta(days=1)

        q_day_cost = text("""
            WITH filtered_sales AS MATERIALIZED (
                SELECT v.id, v.fecha, v.total
                FROM sales v
                WHERE v.company_id = :cid AND v.estado NOT IN ('cancelado', 'devuelto')
                  AND v.fecha >= :start_dt AND v.fecha < :end_dt
            ),
            sale_cost AS (
                SELECT
                    vi.sale_id,
                    SUM(vi.cantidad * COALESCE(NULLIF(vi.costo_unitario, 0), NULLIF(p.costo_promedio, 0), p.ultimo_costo, 0)) as costo_venta
                FROM sale_items vi
                JOIN filtered_sales fs ON fs.id = vi.sale_id
                LEFT JOIN products p ON p.id = vi.product_id
                GROUP BY vi.sale_id
            ),
            sale_ret AS (
                SELECT
                    r.sale_id,
                    COALESCE(SUM(r.total), 0) as ret_monto
                FROM returns r
                JOIN filtered_sales fs ON fs.id = r.sale_id
                WHERE r.estado = 'aprobado'
                GROUP BY r.sale_id
            ),
            sale_ret_cost AS (
                SELECT
                    r.sale_id,
                    COALESCE(SUM(ri.cantidad * COALESCE(NULLIF(si.costo_unitario, 0), NULLIF(p.costo_promedio, 0), p.ultimo_costo, 0)), 0) as ret_costo
                FROM return_items ri
                JOIN returns r ON r.id = ri.return_id
                JOIN filtered_sales fs ON fs.id = r.sale_id
                LEFT JOIN sale_items si ON si.id = ri.sale_item_id
                LEFT JOIN products p ON p.id = ri.product_id
                WHERE r.estado = 'aprobado'
                GROUP BY r.sale_id
            )
            SELECT
                TO_CHAR(fs.fecha AT TIME ZONE 'America/Asuncion', 'YYYY-MM-DD') as dia,
                COUNT(fs.id) as tickets,
                GREATEST(0, COALESCE(SUM(fs.total), 0) - COALESCE(SUM(sr.ret_monto), 0)) as total_venta,
                GREATEST(0, COALESCE(SUM(sc.costo_venta), 0) - COALESCE(SUM(src.ret_costo), 0)) as total_costo
            FROM filtered_sales fs
            LEFT JOIN sale_cost sc ON sc.sale_id = fs.id
            LEFT JOIN sale_ret sr ON sr.sale_id = fs.id
            LEFT JOIN sale_ret_cost src ON src.sale_id = fs.id
            GROUP BY 1 ORDER BY 1
        """)

        rows_actual = (await db.execute(q_day_cost, {"cid": company_id, "start_dt": d_start, "end_dt": d_end})).fetchall()
        rows_lw = (await db.execute(q_day_cost, {"cid": company_id, "start_dt": lw_start, "end_dt": lw_end})).fetchall()
        rows_lm = (await db.execute(q_day_cost, {"cid": company_id, "start_dt": lm_start, "end_dt": lm_end})).fetchall()

        actual_by_day = {r[0]: (float(r[2]), float(r[3]), int(r[1])) for r in rows_actual}
        lw_by_day = {r[0]: float(r[2]) for r in rows_lw}
        lm_by_day = {r[0]: float(r[2]) for r in rows_lm}

        series = []
        cur_day = fecha_desde
        while cur_day <= fecha_hasta:
            d_str = str(cur_day)
            lw_str = str(cur_day - timedelta(days=7))

            lm_m = cur_day.month - 1 if cur_day.month > 1 else 12
            lm_y = cur_day.year if cur_day.month > 1 else cur_day.year - 1
            max_d = calendar.monthrange(lm_y, lm_m)[1]
            lm_str = str(date(lm_y, lm_m, min(cur_day.day, max_d)))

            act_val, act_cost, tix = actual_by_day.get(d_str, (0.0, 0.0, 0))
            lw_val = lw_by_day.get(lw_str, 0.0)
            lm_val = lm_by_day.get(lm_str, 0.0)
            meta_val = round(lm_val * 1.10)

            real_margin = max(0.0, act_val - act_cost)
            meta_margin = round(meta_val * MARGEN_OBJETIVO_PCT)

            label = f"{cur_day.day:02d}/{cur_day.month:02d}"
            series.append({
                "label": label,
                "dia": d_str,
                "actual": act_val,
                "mes_pasado": lm_val,
                "semana_pasada": lw_val,
                "meta": meta_val,
                "rentabilidad_real": real_margin,
                "rentabilidad_meta": meta_margin,
                "margen_pct": round((real_margin / act_val * 100), 1) if act_val > 0 else 0,
                "tickets": tix,
            })
            cur_day += timedelta(days=1)

        return {
            "series": series,
            "totales": {
                "actual": sum(s["actual"] for s in series),
                "mes_pasado": sum(s["mes_pasado"] for s in series),
                "semana_pasada": sum(s["semana_pasada"] for s in series),
                "meta": sum(s["meta"] for s in series),
                "rentabilidad_real": sum(s["rentabilidad_real"] for s in series),
                "rentabilidad_meta": sum(s["rentabilidad_meta"] for s in series),
            }
        }


async def get_executive_sales_profitability(
    db: AsyncSession,
    company_id: str,
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
    branch_id: Optional[str] = None,
) -> dict:
    """Informe ejecutivo de ventas, costos, descuentos y rentabilidad (7 líneas)
    + desglose de medios de pago (incluyendo divisas en gaveta)
    + rendimiento por cajera y turnos de caja.
    """
    params = {"company_id": company_id}
    where_sales = "v.estado NOT IN ('cancelado', 'devuelto') AND v.company_id = :company_id"
    where_sales += _build_tz_filter(fecha_desde, fecha_hasta, params, "v.fecha")
    if branch_id:
        where_sales += " AND v.branch_id = :branch_id"
        params["branch_id"] = branch_id

    # 1. Total ventas, subtotal, descuentos POS y tickets
    q_sales = f"""
        SELECT
            COUNT(v.id) as total_tickets,
            COALESCE(SUM(v.total), 0) as total_vendido,
            COALESCE(SUM(v.subtotal), 0) as subtotal,
            COALESCE(SUM(v.descuento_total), 0) as descuentos_pos
        FROM sales v
        WHERE {where_sales}
    """
    res_sales = (await _exec(db, q_sales, params)).first()
    total_tickets = int(res_sales["total_tickets"] or 0)
    total_vendido = float(res_sales["total_vendido"] or 0)
    subtotal = float(res_sales["subtotal"] or 0)
    descuentos_pos = float(res_sales["descuentos_pos"] or 0)

    # 2. CMV (Costo de Mercadería Vendida)
    q_cmv = f"""
        SELECT
            COALESCE(SUM(vi.cantidad * COALESCE(NULLIF(vi.costo_unitario, 0), NULLIF(p.costo_promedio, 0), p.ultimo_costo, 0)), 0) as cmv,
            COALESCE(SUM(vi.descuento_monto), 0) as descuentos_items
        FROM sale_items vi
        JOIN sales v ON v.id = vi.sale_id
        LEFT JOIN products p ON p.id = vi.product_id
        WHERE {where_sales}
    """
    res_cmv = (await _exec(db, q_cmv, params)).first()
    cmv = float(res_cmv["cmv"] or 0)
    descuentos_items = float(res_cmv["descuentos_items"] or 0)
    if descuentos_pos == 0 and descuentos_items > 0:
        descuentos_pos = descuentos_items

    # 3. Devoluciones & Notas de Crédito
    params_ret = {"company_id": company_id}
    where_ret = "r.company_id = :company_id AND r.estado NOT IN ('cancelado', 'rechazado')"
    where_ret += _build_tz_filter(fecha_desde, fecha_hasta, params_ret, "r.fecha")
    q_ret = f"""
        SELECT COALESCE(SUM(r.total), 0) as devoluciones_nc, COUNT(r.id) as total_returns
        FROM returns r
        WHERE {where_ret}
    """
    try:
        res_ret = (await _exec(db, q_ret, params_ret)).first()
        devoluciones_nc = float(res_ret["devoluciones_nc"] or 0)
        total_returns = int(res_ret["total_returns"] or 0)
    except Exception:
        devoluciones_nc = 0.0
        total_returns = 0

    # 4. Cálculo de las 7 líneas ejecutivas
    utilidad_bruta = max(0.0, total_vendido - cmv)
    margen_bruto_pct = round((utilidad_bruta / total_vendido * 100), 2) if total_vendido > 0 else 0.0
    resultado_neto = utilidad_bruta - devoluciones_nc
    resultado_neto_pct = round((resultado_neto / total_vendido * 100), 2) if total_vendido > 0 else 0.0
    ticket_promedio = round(total_vendido / max(total_tickets, 1), 0)

    lineas_ejecutivas = [
        {"orden": 1, "clave": "total_vendido", "concepto": "1. Facturación Bruta (Total Vendido)", "monto": total_vendido, "tipo": "ingreso", "descripcion": "Ventas brutas acumuladas registradas en cajas POS"},
        {"orden": 2, "clave": "cmv", "concepto": "2. Costo Mercadería Vendida (CMV)", "monto": cmv, "tipo": "costo", "descripcion": "Costo promedio ponderado de reposición de artículos vendidos"},
        {"orden": 3, "clave": "utilidad_bruta", "concepto": "3. Margen / Utilidad Comercial Bruta", "monto": utilidad_bruta, "tipo": "resultado", "descripcion": "Margen comercial antes de devoluciones (Línea 1 - Línea 2)"},
        {"orden": 4, "clave": "margen_bruto_pct", "concepto": "4. % Margen Comercial Bruto", "monto": margen_bruto_pct, "tipo": "porcentaje", "descripcion": "Porcentaje de utilidad bruta sobre el total vendido"},
        {"orden": 5, "clave": "descuentos_pos", "concepto": "5. Descuentos Otorgados en POS", "monto": descuentos_pos, "tipo": "descuento", "descripcion": "Bonificaciones y descuentos promocionales aplicados en ticket"},
        {"orden": 6, "clave": "devoluciones_nc", "concepto": "6. Devoluciones & Notas de Crédito", "monto": devoluciones_nc, "tipo": "devolucion", "descripcion": "Devolución de mercadería por clientes y notas de crédito"},
        {"orden": 7, "clave": "resultado_neto", "concepto": "7. Resultado Comercial Neto", "monto": resultado_neto, "tipo": "resultado_final", "descripcion": "Utilidad neta comercial del período (Línea 3 - Línea 6)"},
    ]

    # 5. Desglose por Medios de Pago (incluyendo divisas en gaveta)
    q_payments = f"""
        SELECT
            sp.forma_pago,
            COALESCE(sp.moneda, 'PYG') as moneda,
            COUNT(*) as cantidad,
            COALESCE(SUM(sp.monto), 0) as monto
        FROM sale_payments sp
        JOIN sales v ON v.id = sp.sale_id
        WHERE {where_sales}
        GROUP BY sp.forma_pago, COALESCE(sp.moneda, 'PYG')
        ORDER BY monto DESC
    """
    res_payments = (await _exec(db, q_payments, params)).all()
    medios_pago = []
    total_recaudado = sum(float(r["monto"]) for r in res_payments) or 1.0

    ETIQUETAS_PAGO = {
        ("EFECTIVO", "BRL"): "💵 Efectivo Reales (R$ cobrado en gaveta)",
        ("EFECTIVO", "USD"): "💵 Efectivo Dólares (US$ cobrado en gaveta)",
        ("EFECTIVO", "PYG"): "🇵🇾 Efectivo Guaraníes (PYG)",
        ("TARJETA_BANCARD", "PYG"): "💳 Tarjetas Bancard (POS)",
        ("TARJETA CREDITO", "PYG"): "💳 Tarjetas Bancard Crédito",
        ("TARJETA DEBITO", "PYG"): "💳 Tarjetas Bancard Débito",
        ("TARJETA_DINELCO", "PYG"): "💳 Tarjetas Dinelco (POS)",
        ("QR", "PYG"): "📱 QR Bancard / Zimple",
        ("QR CODE", "PYG"): "📱 QR Code",
        ("PIX", "BRL"): "🇧🇷 Pix Brasil (Cuentas Cambistas / BRL)",
        ("PIX", "PYG"): "🇧🇷 Pix Brasil (Acreditación Directa)",
        ("EXTRA_CLUB", "PYG"): "⭐ Extra Club (Crédito Interno Fidelidad)",
        ("TRANF. BANCARIA", "PYG"): "🏦 Transferencia Bancaria Directa",
        ("CHEQUES", "PYG"): "🧾 Cheques en Cartera",
        ("VALE COMPRA", "PYG"): "🎟️ Vale de Compra / Gift Card",
    }

    for r in res_payments:
        fp = str(r["forma_pago"] or "").strip().upper()
        mon = str(r["moneda"] or "PYG").strip().upper()
        nombre = ETIQUETAS_PAGO.get((fp, mon)) or f"{fp} ({mon})"
        monto_val = float(r["monto"])
        pct = round((monto_val / total_recaudado) * 100, 2)
        medios_pago.append({
            "forma_pago_raw": fp,
            "moneda": mon,
            "etiqueta": nombre,
            "cantidad": int(r["cantidad"]),
            "monto": monto_val,
            "porcentaje": pct,
        })

    # Si no hay registros en sale_payments, derivar del total vendido
    if not medios_pago and total_vendido > 0:
        medios_pago = [
            {"forma_pago_raw": "EFECTIVO", "moneda": "PYG", "etiqueta": "🇵🇾 Efectivo Guaraníes (PYG)", "cantidad": total_tickets, "monto": total_vendido, "porcentaje": 100.0}
        ]

    # 6. Desempeño y Productividad por Cajera / Turno
    q_cajeras = f"""
        SELECT
            COALESCE(u.nombre, cs.cajero_nombre, 'Caja Salón Central') as cajera,
            COUNT(DISTINCT v.session_id) as turnos,
            COUNT(v.id) as tickets,
            COALESCE(SUM(v.total), 0) as total_ventas,
            COALESCE(SUM(v.descuento_total), 0) as descuentos
        FROM sales v
        LEFT JOIN users u ON u.id = v.user_id
        LEFT JOIN cash_sessions cs ON cs.id = v.session_id
        WHERE {where_sales}
        GROUP BY COALESCE(u.nombre, cs.cajero_nombre, 'Caja Salón Central')
        ORDER BY total_ventas DESC
    """
    res_cajeras = (await _exec(db, q_cajeras, params)).all()
    cajeras = []
    for r in res_cajeras:
        tot_caj = float(r["total_ventas"] or 0)
        tix_caj = int(r["tickets"] or 0)
        cajeras.append({
            "cajera": r["cajera"],
            "turnos": int(r["turnos"] or 1),
            "tickets": tix_caj,
            "total_ventas": tot_caj,
            "descuentos": float(r["descuentos"] or 0),
            "ticket_promedio": round(tot_caj / max(tix_caj, 1), 0),
            "porcentaje_ventas": round((tot_caj / total_vendido * 100), 2) if total_vendido > 0 else 0.0,
        })

    return {
        "periodo": {
            "fecha_desde": str(fecha_desde) if fecha_desde else None,
            "fecha_hasta": str(fecha_hasta) if fecha_hasta else None,
        },
        "resumen": {
            "total_vendido": total_vendido,
            "cmv": cmv,
            "utilidad_bruta": utilidad_bruta,
            "margen_bruto_pct": margen_bruto_pct,
            "descuentos_pos": descuentos_pos,
            "devoluciones_nc": devoluciones_nc,
            "resultado_neto": resultado_neto,
            "resultado_neto_pct": resultado_neto_pct,
            "total_tickets": total_tickets,
            "ticket_promedio": ticket_promedio,
            "total_returns": total_returns,
        },
        "lineas_ejecutivas": lineas_ejecutivas,
        "medios_pago": medios_pago,
        "cajeras": cajeras,
    }


async def get_sales_detailed_day(
    db: AsyncSession,
    company_id: str,
    fecha: date,
    categoria_id: Optional[str] = None,
    search: Optional[str] = None,
    branch_id: Optional[str] = None,
) -> dict:
    """Reporte detallado de ventas por producto para un día específico (hora oficial America/Asuncion).
    Incluye SKU, PVP catálogo, PPP de venta real, último costo, costo promedio,
    costo total, margen Gs., % margen s/ PVP y s/ PPP, y % participación.
    """
    params = {"company_id": company_id, "fecha": fecha}
    where = "v.estado <> 'cancelado' AND v.company_id = :company_id"
    where += " AND v.fecha >= CAST(:fecha AS TIMESTAMP) AT TIME ZONE 'America/Asuncion'"
    where += " AND v.fecha < (CAST(:fecha AS DATE) + interval '1 day') AT TIME ZONE 'America/Asuncion'"

    if branch_id:
        where += " AND v.branch_id = :branch_id"
        params["branch_id"] = branch_id

    if categoria_id and categoria_id != "todas":
        if categoria_id == "sin_categoria":
            where += " AND p.categoria_id IS NULL"
        else:
            where += " AND p.categoria_id = :categoria_id"
            params["categoria_id"] = categoria_id

    if search and search.strip():
        where += " AND (p.nombre ILIKE :search OR p.sku ILIKE :search OR p.codigo_barra ILIKE :search)"
        params["search"] = f"%{search.strip()}%"

    # 1. Resumen global del día
    q_resumen = f"""
        SELECT
            COUNT(DISTINCT v.id) as total_tickets,
            COUNT(DISTINCT vi.product_id) as total_skus,
            COALESCE(SUM(vi.cantidad), 0) as total_unidades,
            COALESCE(SUM(vi.total), 0) as total_venta,
            COALESCE(SUM(COALESCE(vi.descuento_monto, 0)), 0) as total_descuento,
            COALESCE(SUM(vi.cantidad * COALESCE(NULLIF(vi.costo_unitario, 0), NULLIF(p.costo_promedio, 0), p.ultimo_costo, 0)), 0) as total_costo
        FROM sales v
        JOIN sale_items vi ON vi.sale_id = v.id
        LEFT JOIN products p ON p.id = vi.product_id
        LEFT JOIN product_categories c ON c.id = p.categoria_id
        WHERE {where}
    """
    res_summary = (await _exec(db, q_resumen, params)).first()
    total_tickets = int(res_summary["total_tickets"] or 0)
    total_skus = int(res_summary["total_skus"] or 0)
    total_unidades = float(res_summary["total_unidades"] or 0)
    total_venta = float(res_summary["total_venta"] or 0)
    total_costo = float(res_summary["total_costo"] or 0)
    total_descuento = float(res_summary["total_descuento"] or 0)
    margen_bruto_gs = total_venta - total_costo
    margen_bruto_pct = round((margen_bruto_gs / max(total_venta, 1.0)) * 100, 2)
    ticket_promedio = round(total_venta / max(total_tickets, 1), 0)
    ppp_global = round(total_venta / max(total_unidades, 1.0), 2)

    # 2. Detalle de productos
    q_items = f"""
        SELECT
            p.id::text as product_id,
            COALESCE(p.sku, '—') as sku,
            COALESCE(p.codigo_barra, '—') as codigo_barra,
            p.nombre as producto,
            COALESCE(c.nombre, 'Sin Categoría') as categoria,
            COALESCE(p.unidad_medida, 'UN') as unidad_medida,
            COALESCE(p.precio_venta, 0) as pvp,
            COALESCE(p.ultimo_costo, 0) as ultimo_costo,
            COALESCE(p.costo_promedio, 0) as costo_promedio,
            SUM(vi.cantidad) as cantidad,
            SUM(vi.total) as total_venta,
            SUM(COALESCE(vi.descuento_monto, 0)) as total_descuento,
            SUM(vi.cantidad * COALESCE(NULLIF(vi.costo_unitario, 0), NULLIF(p.costo_promedio, 0), p.ultimo_costo, 0)) as total_costo
        FROM sales v
        JOIN sale_items vi ON vi.sale_id = v.id
        LEFT JOIN products p ON p.id = vi.product_id
        LEFT JOIN product_categories c ON c.id = p.categoria_id
        WHERE {where}
        GROUP BY p.id, p.sku, p.codigo_barra, p.nombre, c.nombre, p.unidad_medida, p.precio_venta, p.ultimo_costo, p.costo_promedio
        ORDER BY total_venta DESC
    """
    res_items = (await _exec(db, q_items, params)).all()
    items = []
    base_venta = max(total_venta, 1.0)

    for r in res_items:
        cant = float(r["cantidad"] or 0)
        v_monto = float(r["total_venta"] or 0)
        c_monto = float(r["total_costo"] or 0)
        pvp = float(r["pvp"] or 0)
        ult_c = float(r["ultimo_costo"] or 0)
        c_prom = float(r["costo_promedio"] or 0)
        # PPP = Precio Promedio Ponderado de venta real (efectivamente cobrado por unidad/kg)
        ppp = round(v_monto / cant, 2) if cant > 0 else 0.0
        margen_gs = round(v_monto - c_monto, 2)
        # Margen s/ PVP teórico usando costo promedio (o último costo si no hay prom)
        costo_base = c_prom if c_prom > 0 else ult_c
        margen_pvp_pct = round(((pvp - costo_base) / pvp) * 100, 2) if pvp > 0 else 0.0
        # Margen real promedio s/ lo facturado (PPP vs costo real)
        margen_ppp_pct = round((margen_gs / v_monto) * 100, 2) if v_monto > 0 else 0.0
        participacion = round((v_monto / base_venta) * 100, 2)

        items.append({
            "product_id": r["product_id"],
            "sku": r["sku"],
            "codigo_barra": r["codigo_barra"],
            "producto": r["producto"],
            "categoria": r["categoria"],
            "unidad_medida": r["unidad_medida"],
            "cantidad": cant,
            "pvp": pvp,
            "ppp": ppp,
            "ultimo_costo": ult_c,
            "costo_promedio": c_prom,
            "total_venta": v_monto,
            "total_costo": c_monto,
            "total_descuento": float(r["total_descuento"] or 0),
            "margen_gs": margen_gs,
            "margen_pvp_pct": margen_pvp_pct,
            "margen_ppp_pct": margen_ppp_pct,
            "participacion_pct": participacion,
        })

    return {
        "fecha": str(fecha),
        "resumen": {
            "fecha": str(fecha),
            "total_tickets": total_tickets,
            "total_skus": total_skus,
            "total_unidades": total_unidades,
            "total_venta": total_venta,
            "total_costo": total_costo,
            "total_descuento": total_descuento,
            "margen_bruto_gs": margen_bruto_gs,
            "margen_bruto_pct": margen_bruto_pct,
            "ticket_promedio": ticket_promedio,
            "ppp_global": ppp_global,
        },
        "items": items,
    }


async def get_sales_daily_consolidation(
    db: AsyncSession,
    company_id: str,
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
    branch_id: Optional[str] = None,
) -> dict:
    """Reporte consolidado cronológico día a día con volumen de ventas, costos,
    utilidad bruta, margen promedio, tickets y precio promedio ponderado.
    """
    params = {"company_id": company_id}
    where = "v.estado NOT IN ('cancelado', 'devuelto') AND v.company_id = :company_id"
    where += _build_tz_filter(fecha_desde, fecha_hasta, params, "v.fecha")

    if branch_id:
        where += " AND v.branch_id = :branch_id"
        params["branch_id"] = branch_id

    query = f"""
        WITH filtered_sales AS MATERIALIZED (
            SELECT
                v.id,
                v.total,
                TO_CHAR(v.fecha AT TIME ZONE 'America/Asuncion', 'YYYY-MM-DD') as dia
            FROM sales v
            WHERE {where}
        ),
        daily_sales AS (
            SELECT
                dia,
                COUNT(id) as tickets,
                COALESCE(SUM(total), 0) as monto_bruto
            FROM filtered_sales
            GROUP BY dia
        ),
        daily_items AS (
            SELECT
                fs.dia,
                COUNT(DISTINCT vi.product_id) as total_skus,
                COALESCE(SUM(vi.cantidad), 0) as total_cant,
                COALESCE(SUM(COALESCE(vi.descuento_monto, 0)), 0) as total_descuento,
                COALESCE(SUM(vi.cantidad * COALESCE(NULLIF(vi.costo_unitario, 0), NULLIF(p.costo_promedio, 0), p.ultimo_costo, 0)), 0) as costo_bruto
            FROM sale_items vi
            JOIN filtered_sales fs ON fs.id = vi.sale_id
            LEFT JOIN products p ON p.id = vi.product_id
            GROUP BY fs.dia
        ),
        daily_returns AS (
            SELECT
                fs.dia,
                COALESCE(SUM(r.total), 0) as ret_monto
            FROM returns r
            JOIN filtered_sales fs ON fs.id = r.sale_id
            WHERE r.estado = 'aprobado'
            GROUP BY fs.dia
        ),
        daily_return_items AS (
            SELECT
                fs.dia,
                COALESCE(SUM(ri.cantidad), 0) as ret_cant,
                COALESCE(SUM(COALESCE(NULLIF(si.costo_unitario, 0), NULLIF(p.costo_promedio, 0), p.ultimo_costo, 0) * ri.cantidad), 0) as ret_costo
            FROM return_items ri
            JOIN returns r ON r.id = ri.return_id
            JOIN filtered_sales fs ON fs.id = r.sale_id
            LEFT JOIN sale_items si ON si.id = ri.sale_item_id
            LEFT JOIN products p ON p.id = ri.product_id
            WHERE r.estado = 'aprobado'
            GROUP BY fs.dia
        )
        SELECT
            ds.dia,
            ds.tickets,
            COALESCE(di.total_skus, 0) as total_skus,
            GREATEST(0, COALESCE(di.total_cant, 0) - COALESCE(dri.ret_cant, 0)) as total_cant,
            GREATEST(0, ds.monto_bruto - COALESCE(dr.ret_monto, 0)) as total_venta,
            COALESCE(di.total_descuento, 0) as total_descuento,
            GREATEST(0, COALESCE(di.costo_bruto, 0) - COALESCE(dri.ret_costo, 0)) as total_costo
        FROM daily_sales ds
        LEFT JOIN daily_items di ON di.dia = ds.dia
        LEFT JOIN daily_returns dr ON dr.dia = ds.dia
        LEFT JOIN daily_return_items dri ON dri.dia = ds.dia
        ORDER BY ds.dia DESC
    """
    results = (await _exec(db, query, params)).all()

    dias_list = []
    tot_tickets = 0
    tot_unidades = 0.0
    tot_venta = 0.0
    tot_costo = 0.0
    tot_descuento = 0.0

    DIAS_SEMANA = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

    for r in results:
        d_str = str(r["dia"])
        tickets = int(r["tickets"] or 0)
        cant = float(r["total_cant"] or 0)
        v_monto = float(r["total_venta"] or 0)
        c_monto = float(r["total_costo"] or 0)
        desc = float(r["total_descuento"] or 0)
        margen_gs = round(v_monto - c_monto, 2)
        margen_pct = round((margen_gs / max(v_monto, 1.0)) * 100, 2)
        t_prom = round(v_monto / max(tickets, 1), 0)
        ppp = round(v_monto / max(cant, 1.0), 2)

        # Nombre del día de la semana
        try:
            parsed_d = date.fromisoformat(d_str)
            dia_nombre = f"{DIAS_SEMANA[parsed_d.weekday()]}, {parsed_d.strftime('%d/%m/%Y')}"
        except Exception:
            dia_nombre = d_str

        tot_tickets += tickets
        tot_unidades += cant
        tot_venta += v_monto
        tot_costo += c_monto
        tot_descuento += desc

        dias_list.append({
            "dia": d_str,
            "dia_nombre": dia_nombre,
            "tickets": tickets,
            "total_skus": int(r["total_skus"] or 0),
            "unidades_vendidas": cant,
            "total_venta": v_monto,
            "total_costo": c_monto,
            "total_descuento": desc,
            "margen_bruto_gs": margen_gs,
            "margen_bruto_pct": margen_pct,
            "ticket_promedio": t_prom,
            "ppp_promedio": ppp,
        })

    tot_margen = tot_venta - tot_costo
    tot_margen_pct = round((tot_margen / max(tot_venta, 1.0)) * 100, 2)
    t_prom_global = round(tot_venta / max(tot_tickets, 1), 0)
    ppp_global = round(tot_venta / max(tot_unidades, 1.0), 2)
    cant_dias = len(dias_list)
    prom_venta_diaria = round(tot_venta / max(cant_dias, 1), 0)

    return {
        "periodo": {
            "fecha_desde": str(fecha_desde) if fecha_desde else None,
            "fecha_hasta": str(fecha_hasta) if fecha_hasta else None,
            "total_dias": cant_dias,
        },
        "resumen": {
            "total_dias": cant_dias,
            "total_tickets": tot_tickets,
            "total_unidades": tot_unidades,
            "total_venta": tot_venta,
            "total_costo": tot_costo,
            "total_descuento": tot_descuento,
            "margen_bruto_gs": tot_margen,
            "margen_bruto_pct": tot_margen_pct,
            "ticket_promedio": t_prom_global,
            "ppp_global": ppp_global,
            "promedio_venta_diaria": prom_venta_diaria,
        },
        "dias": dias_list,
    }


async def get_sales_by_br_suppliers(
    db: AsyncSession,
    company_id: str,
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
    solo_consumidor_final: bool = False,
) -> list[dict]:
    """Obtiene el detalle ítem por ítem de productos vendidos pertenecientes a proveedores BR en el rango de fechas."""
    params: dict = {"company_id": company_id}
    where = "v.estado <> 'cancelado' AND v.company_id = :company_id"
    where += _build_tz_filter(fecha_desde, fecha_hasta, params, "v.fecha")

    if solo_consumidor_final:
        where += """ AND (
            c.id IS NULL
            OR UPPER(TRIM(c.razon_social)) IN ('CONSUMIDOR FINAL', 'CLIENTE OCASIONAL', 'SIN NOMBRE', 'CLIENTE')
            OR c.ruc IN ('4444444-3', '44444401-5', '4444444', '44444401')
        )"""

    query = f"""
        SELECT
            v.id as sale_id,
            TO_CHAR(v.fecha AT TIME ZONE 'America/Asuncion', 'DD/MM/YYYY HH24:MI') as fecha_hora,
            DATE(v.fecha AT TIME ZONE 'America/Asuncion') as fecha_emision,
            COALESCE(v.numero, v.numero_interno, 'S/N') as comprobante,
            v.estado,
            -- Cliente
            COALESCE(c.razon_social, c.nombre_fantasia, 'Cliente Ocasional') as cliente_nombre,
            COALESCE(c.ruc, c.ci, '—') as cliente_documento,
            -- Proveedor
            sup.id as supplier_id,
            COALESCE(sup.razon_social, sup.nombre_fantasia, 'Proveedor Sin RUC') as proveedor_nombre,
            COALESCE(NULLIF(TRIM(sup.ruc), ''), 'SIN RUC') as proveedor_ruc,
            CASE 
                WHEN sup.razon_social ILIKE '%LOPES COSMETICOS%' OR sup.razon_social ILIKE '%BOCCHI ATACADO%' THEN 'Brasil'
                WHEN LOWER(COALESCE(sup.tipo_proveedor, '')) IN ('brasilero', 'br') OR LOWER(COALESCE(sup.pais, '')) LIKE '%brasil%' OR UPPER(COALESCE(sup.moneda_default, '')) = 'BRL' THEN 'Brasil'
                ELSE COALESCE(sup.pais, 'Paraguay')
            END as proveedor_pais,
            CASE 
                WHEN sup.razon_social ILIKE '%LOPES COSMETICOS%' OR sup.razon_social ILIKE '%BOCCHI ATACADO%' THEN 'brasilero'
                WHEN LOWER(COALESCE(sup.tipo_proveedor, '')) IN ('brasilero', 'br') OR LOWER(COALESCE(sup.pais, '')) LIKE '%brasil%' OR UPPER(COALESCE(sup.moneda_default, '')) = 'BRL' THEN 'brasilero'
                ELSE 'nacional_sin_ruc'
            END as tipo_proveedor,
            -- Producto
            p.id as product_id,
            COALESCE(p.sku, '—') as sku,
            COALESCE(p.codigo_barra, '—') as codigo_barra,
            COALESCE(vi.descripcion, p.nombre) as producto_descripcion,
            -- Valores ítem
            vi.cantidad,
            vi.precio_unitario,
            vi.total as total_item,
            -- Medios de pago
            COALESCE(sp_agg.medios_pago, UPPER(v.condicion), 'EFECTIVO') as medios_pago
        FROM sales v
        JOIN sale_items vi ON vi.sale_id = v.id
        JOIN products p ON p.id = vi.product_id
        JOIN suppliers sup ON sup.id = p.supplier_id
        LEFT JOIN customers c ON c.id = v.customer_id
        LEFT JOIN (
            SELECT 
                sale_id,
                STRING_AGG(DISTINCT UPPER(forma_pago), ' + ') as medios_pago
            FROM sale_payments
            GROUP BY sale_id
        ) sp_agg ON sp_agg.sale_id = v.id
        WHERE {where}
          AND (
              LOWER(COALESCE(sup.tipo_proveedor, '')) IN ('brasilero', 'br')
              OR LOWER(COALESCE(sup.pais, '')) LIKE '%brasil%'
              OR UPPER(COALESCE(sup.moneda_default, '')) = 'BRL'
              OR sup.razon_social ILIKE '%LOPES COSMETICOS%'
              OR sup.razon_social ILIKE '%BOCCHI ATACADO%'
              OR (
                  (sup.ruc IS NULL OR TRIM(sup.ruc) IN ('', 'N/A', '0', '—', 'None') OR LENGTH(TRIM(sup.ruc)) < 5)
                  AND (sup.pais = 'Paraguay' OR sup.tipo_proveedor = 'nacional')
              )
          )
        ORDER BY v.fecha ASC, v.numero ASC, vi.id ASC
    """
    results = (await _exec(db, query, params)).all()
    return [dict(r) for r in results]


async def get_purchases_vs_sales_report(
    db: AsyncSession,
    company_id: str,
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
    target_ratio_pct: float = 70.0,
    tipo_provision: Optional[str] = "mercaderias",
) -> dict:
    """Reporte Retail de Compras vs. Ventas (Open to Buy / Presupuesto de Compras):
    - Compara las compras facturadas y recibidas en el período con las ventas netas.
    - tipo_provision: 'mercaderias' (bienes y mixtos - valor por defecto), 'todos', 'bienes', 'mixto', 'servicios'.
      Excluye por defecto gastos puros de servicios/insumos (software, honorarios, combustible, etc.).
    - Calcula el Ratio Compras / Ventas y el saldo disponible de presupuesto OTB.
    - Incluye desglose por proveedor y diagnóstico financiero.
    """
    # 1. Ventas del período
    sales_params = {"company_id": company_id}
    sales_where = "v.estado <> 'cancelado' AND v.company_id = :company_id"
    sales_where += _build_tz_filter(fecha_desde, fecha_hasta, sales_params, "v.fecha")

    q_sales = f"""
        SELECT 
            COALESCE(SUM(v.total), 0) as total_ventas,
            COUNT(DISTINCT v.id) as tickets_total
        FROM sales v
        WHERE {sales_where}
    """
    sales_res = (await _exec(db, q_sales, sales_params)).first()
    total_ventas = float(sales_res["total_ventas"]) if sales_res and sales_res["total_ventas"] else 0.0
    total_tickets = int(sales_res["tickets_total"]) if sales_res and sales_res["tickets_total"] else 0

    # 2. Compras del período (facturas comerciales de proveedor recibidas para mercaderías)
    pur_params = {"pur_company_id": company_id}
    pur_where = (
        "si.company_id = :pur_company_id "
        "AND COALESCE(si.estado, 'pendiente') NOT IN ('cancelada', 'cancelado', 'anulada', 'anulado', 'rechazada', 'rechazado') "
        "AND COALESCE(si.tipo_comprobante, 'factura') IN ('factura', 'mercaderia')"
    )
    if fecha_desde:
        pur_where += " AND si.fecha_emision >= :pur_fecha_desde"
        pur_params["pur_fecha_desde"] = fecha_desde
    if fecha_hasta:
        pur_where += " AND si.fecha_emision <= :pur_fecha_hasta"
        pur_params["pur_fecha_hasta"] = fecha_hasta

    # Filtro de tipo_provision (mercaderías = bienes + mixto de proveedores comerciales para reventa)
    prov_subfilter = ""
    if tipo_provision == "mercaderias":
        prov_subfilter = """ AND COALESCE(sup.tipo_provision, 'bienes') IN ('bienes', 'mixto')
                             AND (
                                 EXISTS (SELECT 1 FROM products p WHERE p.supplier_id = sup.id)
                                 OR EXISTS (SELECT 1 FROM sale_items vi JOIN products p ON p.id = vi.product_id WHERE p.supplier_id = sup.id)
                             )"""
    elif tipo_provision == "bienes":
        prov_subfilter = """ AND COALESCE(sup.tipo_provision, 'bienes') = 'bienes'
                             AND (
                                 EXISTS (SELECT 1 FROM products p WHERE p.supplier_id = sup.id)
                                 OR EXISTS (SELECT 1 FROM sale_items vi JOIN products p ON p.id = vi.product_id WHERE p.supplier_id = sup.id)
                             )"""
    elif tipo_provision in ("mixto", "servicios"):
        prov_subfilter = " AND COALESCE(sup.tipo_provision, 'bienes') = :pur_tipo_provision"
        pur_params["pur_tipo_provision"] = tipo_provision

    pur_where += prov_subfilter

    q_purchases = f"""
        SELECT 
            COALESCE(SUM(si.total), 0) as total_compras,
            COUNT(DISTINCT si.id) as facturas_total
        FROM supplier_invoices si
        LEFT JOIN suppliers sup ON sup.id = si.supplier_id
        WHERE {pur_where}
    """
    pur_res = (await _exec(db, q_purchases, pur_params)).first()
    total_compras_brutas = float(pur_res["total_compras"]) if pur_res and pur_res["total_compras"] else 0.0
    total_facturas_compras = int(pur_res["facturas_total"]) if pur_res and pur_res["facturas_total"] else 0

    # 2b. Deducción de Notas de Crédito comerciales de proveedores
    nc_where = "nc.company_id = :pur_company_id AND COALESCE(nc.cancelado, false) = false"
    if fecha_desde:
        nc_where += " AND nc.fecha >= :pur_fecha_desde"
    if fecha_hasta:
        nc_where += " AND nc.fecha <= :pur_fecha_hasta"
    nc_where += prov_subfilter

    q_nc = f"""
        SELECT COALESCE(SUM(nc.monto), 0) as total_nc
        FROM supplier_credit_notes nc
        LEFT JOIN suppliers sup ON sup.id = nc.supplier_id
        WHERE {nc_where}
    """
    nc_res = (await _exec(db, q_nc, pur_params)).first()
    total_nc = float(nc_res["total_nc"]) if nc_res and nc_res["total_nc"] else 0.0
    total_compras = max(0.0, round(total_compras_brutas - total_nc, 0))

    # 3. Métricas de OTB / Presupuesto
    ratio_real_pct = round((total_compras / total_ventas * 100), 2) if total_ventas > 0 else 0.0
    presupuesto_maximo_compras = round(total_ventas * (target_ratio_pct / 100.0), 0)
    saldo_otb_disponible = round(presupuesto_maximo_compras - total_compras, 0)
    porcentaje_presupuesto_consumido = round((total_compras / max(presupuesto_maximo_compras, 1.0)) * 100, 1) if presupuesto_maximo_compras > 0 else 0.0
    esta_sobrecomprado = total_compras > presupuesto_maximo_compras

    # 4. Proyección Estadística y Mismo Período Año Pasado (SPLY)
    # Fechas equivalentes del año pasado
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    import calendar

    py_tz = ZoneInfo("America/Asuncion")
    # Si no se definieron fechas, asumir mes corriente en America/Asuncion
    now_py = datetime.now(py_tz).date()
    effective_desde = fecha_desde or date(now_py.year, now_py.month, 1)
    effective_hasta = fecha_hasta or now_py

    # Días transcurridos en el período evaluado
    dias_periodo = max((effective_hasta - effective_desde).days + 1, 1)
    # Total de días del mes de fecha_hasta
    _, dias_mes_total = calendar.monthrange(effective_hasta.year, effective_hasta.month)

    # Ventas mismo período año anterior (SPLY: Same Period Last Year)
    try:
        ly_desde = date(effective_desde.year - 1, effective_desde.month, min(effective_desde.day, 28))
        ly_hasta = date(effective_hasta.year - 1, effective_hasta.month, min(effective_hasta.day, 28))
        # Mes completo año anterior para medir factor de estacionalidad
        _, ly_dias_mes = calendar.monthrange(ly_hasta.year, ly_hasta.month)
        ly_mes_fin = date(ly_hasta.year, ly_hasta.month, ly_dias_mes)
    except Exception:
        ly_desde = None
        ly_hasta = None
        ly_mes_fin = None

    ly_where = f"v.company_id = :sales_company_id AND v.estado <> 'cancelado' AND v.fecha >= '{ly_desde}' AND v.fecha <= '{ly_hasta} 23:59:59'" if (ly_desde and ly_hasta) else "1=0"
    has_ly = bool(ly_desde and ly_hasta)

    # 5. Desglose comparativo por Proveedor con Proyección
    q_prov = f"""
        WITH v_prov AS (
            SELECT 
                sup.id as supplier_id,
                COALESCE(sup.razon_social, sup.nombre_fantasia, 'Sin Proveedor') as proveedor,
                COALESCE(sup.ruc, '—') as ruc,
                SUM(vi.total) as ventas_prov
            FROM sales v
            JOIN sale_items vi ON vi.sale_id = v.id
            JOIN products p ON p.id = vi.product_id
            LEFT JOIN suppliers sup ON sup.id = p.supplier_id
            WHERE {sales_where}
            GROUP BY sup.id, sup.razon_social, sup.nombre_fantasia, sup.ruc
        ),
        c_prov AS (
            SELECT 
                si.supplier_id,
                COALESCE(sup.razon_social, sup.nombre_fantasia, 'Sin Proveedor') as proveedor,
                COALESCE(sup.ruc, '—') as ruc,
                SUM(si.total) as compras_brutas_prov,
                COUNT(si.id) as facturas_prov
            FROM supplier_invoices si
            LEFT JOIN suppliers sup ON sup.id = si.supplier_id
            WHERE {pur_where}
            GROUP BY si.supplier_id, sup.razon_social, sup.nombre_fantasia, sup.ruc
        ),
        nc_prov AS (
            SELECT 
                nc.supplier_id,
                COALESCE(sup.razon_social, sup.nombre_fantasia, 'Sin Proveedor') as proveedor,
                COALESCE(sup.ruc, '—') as ruc,
                SUM(nc.monto) as nc_prov
            FROM supplier_credit_notes nc
            LEFT JOIN suppliers sup ON sup.id = nc.supplier_id
            WHERE {nc_where}
            GROUP BY nc.supplier_id, sup.razon_social, sup.nombre_fantasia, sup.ruc
        ),
        cp_net AS (
            SELECT
                COALESCE(c.supplier_id, nc.supplier_id) as supplier_id,
                COALESCE(c.proveedor, nc.proveedor) as proveedor,
                COALESCE(c.ruc, nc.ruc) as ruc,
                GREATEST(COALESCE(c.compras_brutas_prov, 0) - COALESCE(nc.nc_prov, 0), 0) as compras_prov,
                COALESCE(c.compras_brutas_prov, 0) as compras_brutas,
                COALESCE(nc.nc_prov, 0) as nc_prov,
                COALESCE(c.facturas_prov, 0) as facturas_prov
            FROM c_prov c
            FULL OUTER JOIN nc_prov nc ON nc.supplier_id = c.supplier_id
        ),
        v_ly AS (
            SELECT 
                sup.id as supplier_id,
                SUM(vi.total) as ventas_ly_periodo
            FROM sales v
            JOIN sale_items vi ON vi.sale_id = v.id
            JOIN products p ON p.id = vi.product_id
            JOIN suppliers sup ON sup.id = p.supplier_id
            WHERE {ly_where}
            GROUP BY sup.id
        ),
        v_ly_mes AS (
            SELECT 
                sup.id as supplier_id,
                SUM(vi.total) as ventas_ly_mes_completo
            FROM sales v
            JOIN sale_items vi ON vi.sale_id = v.id
            JOIN products p ON p.id = vi.product_id
            JOIN suppliers sup ON sup.id = p.supplier_id
            WHERE v.company_id = :sales_company_id AND v.estado <> 'cancelado'
              AND {f"v.fecha >= '{ly_desde}' AND v.fecha <= '{ly_mes_fin} 23:59:59'" if (has_ly and ly_mes_fin) else "1=0"}
            GROUP BY sup.id
        )
        SELECT 
            COALESCE(v.supplier_id::text, c.supplier_id::text, 'sin_id') as supplier_id,
            COALESCE(v.proveedor, c.proveedor) as proveedor,
            COALESCE(v.ruc, c.ruc) as ruc,
            COALESCE(v.ventas_prov, 0) as ventas,
            COALESCE(c.compras_prov, 0) as compras,
            COALESCE(c.compras_brutas, 0) as compras_brutas,
            COALESCE(c.nc_prov, 0) as nc_proveedor,
            COALESCE(c.facturas_prov, 0) as facturas,
            COALESCE(ly.ventas_ly_periodo, 0) as ventas_ly,
            COALESCE(lym.ventas_ly_mes_completo, 0) as ventas_ly_mes
        FROM v_prov v
        FULL OUTER JOIN cp_net c ON c.supplier_id = v.supplier_id
        LEFT JOIN v_ly ly ON ly.supplier_id::text = COALESCE(v.supplier_id::text, c.supplier_id::text)
        LEFT JOIN v_ly_mes lym ON lym.supplier_id::text = COALESCE(v.supplier_id::text, c.supplier_id::text)
        ORDER BY compras DESC, ventas DESC
    """
    # Combinar params sin colisión
    combined_params = {**sales_params, **pur_params, "sales_company_id": company_id}
    prov_rows = (await _exec(db, q_prov, combined_params)).all()

    proveedores = []
    tot_ventas_ly = 0.0
    tot_ventas_proy = 0.0

    for r in prov_rows:
        v_monto = float(r["ventas"] or 0)
        c_monto = float(r["compras"] or 0)
        v_ly_monto = float(r["ventas_ly"] or 0)
        v_ly_mes = float(r["ventas_ly_mes"] or 0)

        # Variación porcentual interanual vs mismo período año pasado
        var_interanual_pct = round(((v_monto - v_ly_monto) / v_ly_monto * 100), 1) if v_ly_monto > 0 else None

        # Proyección de Ventas:
        # 1. Ritmo lineal extrapolado al mes completo:
        proy_lineal = (v_monto / dias_periodo) * dias_mes_total if dias_periodo > 0 else v_monto

        # 2. Factor de avance estacional del año pasado si existe:
        if v_ly_mes > 0 and v_ly_monto > 0:
            avance_estacional = v_ly_monto / v_ly_mes
            proy_estacional = (v_monto / avance_estacional) if avance_estacional > 0 else proy_lineal
            # Ponderación 65% estacionalidad año pasado + 35% ritmo actual
            proy_final = round((proy_estacional * 0.65) + (proy_lineal * 0.35), 0)
        else:
            proy_final = round(proy_lineal, 0)

        ratio_p = round((c_monto / v_monto * 100), 1) if v_monto > 0 else (100.0 if c_monto > 0 else 0.0)
        ratio_proy = round((c_monto / proy_final * 100), 1) if proy_final > 0 else (100.0 if c_monto > 0 else 0.0)

        tot_ventas_ly += v_ly_monto
        tot_ventas_proy += proy_final

        proveedores.append({
            "supplier_id": str(r["supplier_id"]),
            "proveedor": r["proveedor"],
            "ruc": r["ruc"],
            "ventas": v_monto,
            "ventas_ly": v_ly_monto,
            "var_interanual_pct": var_interanual_pct,
            "ventas_proyeccion": proy_final,
            "compras": c_monto,
            "compras_brutas": float(r["compras_brutas"] or 0),
            "nc_monto": float(r["nc_proveedor"] or 0),
            "facturas": int(r["facturas"] or 0),
            "ratio_pct": ratio_p,
            "ratio_proy_pct": ratio_proy,
            "estado": "excedido" if ratio_p > target_ratio_pct else "normal",
        })

    var_global_ly_pct = round(((total_ventas - tot_ventas_ly) / tot_ventas_ly * 100), 1) if tot_ventas_ly > 0 else None
    presupuesto_proyectado_compras = round(tot_ventas_proy * (target_ratio_pct / 100.0), 0)
    saldo_otb_proyectado = round(presupuesto_proyectado_compras - total_compras, 0)

    return {
        "fecha_desde": str(fecha_desde) if fecha_desde else None,
        "fecha_hasta": str(fecha_hasta) if fecha_hasta else None,
        "target_ratio_pct": target_ratio_pct,
        "tipo_provision": tipo_provision,
        "resumen": {
            "total_ventas": total_ventas,
            "total_ventas_ly": tot_ventas_ly,
            "var_interanual_pct": var_global_ly_pct,
            "total_ventas_proyeccion": tot_ventas_proy,
            "total_compras": total_compras,
            "total_compras_brutas": total_compras_brutas,
            "total_nc": total_nc,
            "total_tickets_ventas": total_tickets,
            "total_facturas_compras": total_facturas_compras,
            "ratio_real_pct": ratio_real_pct,
            "ratio_proyectado_pct": round((total_compras / tot_ventas_proy * 100), 2) if tot_ventas_proy > 0 else 0.0,
            "presupuesto_maximo_compras": presupuesto_maximo_compras,
            "presupuesto_proyectado_compras": presupuesto_proyectado_compras,
            "saldo_otb_disponible": saldo_otb_disponible,
            "saldo_otb_proyectado": saldo_otb_proyectado,
            "porcentaje_presupuesto_consumido": porcentaje_presupuesto_consumido,
            "esta_sobrecomprado": esta_sobrecomprado,
        },
        "proveedores": proveedores,
    }


async def get_purchases_vs_sales_by_category(
    db: AsyncSession,
    company_id: str,
    category_ids: Optional[list[str]] = None,
    include_uncategorized: bool = False,
    search: Optional[str] = None,
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
) -> dict:
    """Reporte de Compras vs. Ventas agrupado por Categoría / Línea y detallado por producto.
    Permite seleccionar múltiples categorías (ej. CARNES + POLLOS + CARNICERIA) para consolidar
    líneas dispersas y ver cuánto se compró, cuánto se vendió y cuánto queda en stock.
    """
    params: dict = {"company_id": company_id}
    prod_where = ["p.company_id = :company_id", "p.activo = true"]

    clean_cat_ids = [c.strip() for c in (category_ids or []) if c and c.strip()]
    if clean_cat_ids and include_uncategorized:
        params["cat_ids"] = clean_cat_ids
        prod_where.append("(p.categoria_id = ANY(CAST(:cat_ids AS uuid[])) OR p.categoria_id IS NULL)")
    elif clean_cat_ids:
        params["cat_ids"] = clean_cat_ids
        prod_where.append("p.categoria_id = ANY(CAST(:cat_ids AS uuid[]))")
    elif include_uncategorized:
        prod_where.append("p.categoria_id IS NULL")

    if search and search.strip():
        params["search"] = f"%{search.strip()}%"
        prod_where.append("(p.nombre ILIKE :search OR p.sku ILIKE :search OR COALESCE(p.codigo_barra, '') ILIKE :search)")

    prod_where_sql = " AND ".join(prod_where)

    pur_where = "pr.company_id = :company_id AND COALESCE(pr.estado, 'recibido') <> 'cancelado'"
    pur_where += _build_tz_filter(fecha_desde, fecha_hasta, params, "pr.fecha")

    sal_where = "s.company_id = :company_id AND s.estado <> 'cancelado'"
    sal_where += _build_tz_filter(fecha_desde, fecha_hasta, params, "s.fecha")

    query = f"""
        WITH filtered_products AS MATERIALIZED (
            SELECT
                p.id,
                p.sku,
                p.codigo_barra,
                p.nombre,
                p.categoria_id,
                COALESCE(NULLIF(TRIM(c.nombre), ''), 'SIN CATEGORÍA') AS categoria,
                COALESCE(p.unidad_medida, 'UN') AS unidad_medida,
                COALESCE(p.tipo_venta, 'unidad') AS tipo_venta,
                COALESCE(p.ultimo_costo, p.costo_promedio, 0) AS costo_unitario,
                COALESCE(p.precio_venta, 0) AS precio_venta
            FROM products p
            LEFT JOIN product_categories c ON c.id = p.categoria_id
            WHERE {prod_where_sql}
        ),
        compras AS MATERIALIZED (
            SELECT
                pri.product_id,
                SUM(pri.cantidad_recibida) AS qty_comprada,
                SUM(COALESCE(pri.total, pri.cantidad_recibida * pri.costo_unitario)) AS monto_comprado
            FROM purchase_receipt_items pri
            JOIN purchase_receipts pr ON pr.id = pri.receipt_id
            WHERE {pur_where}
              AND pri.product_id IN (SELECT id FROM filtered_products)
            GROUP BY pri.product_id
        ),
        ventas AS MATERIALIZED (
            SELECT
                si.product_id,
                SUM(si.cantidad) AS qty_vendida,
                SUM(si.total) AS monto_vendido,
                SUM(si.cantidad * COALESCE(si.costo_unitario, fp.costo_unitario, 0)) AS costo_ventas
            FROM sale_items si
            JOIN sales s ON s.id = si.sale_id
            JOIN filtered_products fp ON fp.id = si.product_id
            WHERE {sal_where}
            GROUP BY si.product_id
        ),
        stock_agg AS MATERIALIZED (
            SELECT
                st.product_id,
                COALESCE(SUM(st.cantidad), 0) AS stock_actual
            FROM stock st
            WHERE st.product_id IN (SELECT id FROM filtered_products)
            GROUP BY st.product_id
        )
        SELECT
            fp.id::text AS product_id,
            fp.sku,
            COALESCE(fp.codigo_barra, '—') AS codigo_barra,
            fp.nombre,
            fp.categoria_id::text AS categoria_id,
            fp.categoria,
            fp.unidad_medida,
            fp.tipo_venta,
            fp.costo_unitario,
            fp.precio_venta,
            COALESCE(co.qty_comprada, 0) AS qty_comprada,
            COALESCE(co.monto_comprado, 0) AS monto_comprado,
            COALESCE(v.qty_vendida, 0) AS qty_vendida,
            COALESCE(v.monto_vendido, 0) AS monto_vendido,
            COALESCE(v.costo_ventas, 0) AS costo_ventas,
            COALESCE(sa.stock_actual, 0) AS stock_actual
        FROM filtered_products fp
        LEFT JOIN compras co ON co.product_id = fp.id
        LEFT JOIN ventas v ON v.product_id = fp.id
        LEFT JOIN stock_agg sa ON sa.product_id = fp.id
        ORDER BY COALESCE(v.monto_vendido, 0) DESC, COALESCE(co.monto_comprado, 0) DESC, fp.nombre ASC
    """

    rows = (await _exec(db, query, params)).all()

    productos = []
    cat_map: dict[str, dict] = {}
    tot_qty_comp = 0.0
    tot_monto_comp = 0.0
    tot_qty_vend = 0.0
    tot_monto_vend = 0.0
    tot_costo_ventas = 0.0
    tot_stock = 0.0
    tot_stock_val = 0.0
    skus_con_mov = 0

    for r in rows:
        q_comp = round(float(r["qty_comprada"] or 0), 3)
        m_comp = round(float(r["monto_comprado"] or 0), 0)
        q_vend = round(float(r["qty_vendida"] or 0), 3)
        m_vend = round(float(r["monto_vendido"] or 0), 0)
        c_vent = round(float(r["costo_ventas"] or 0), 0)
        stock_act = round(float(r["stock_actual"] or 0), 3)
        costo_u = round(float(r["costo_unitario"] or 0), 0)
        p_venta = round(float(r["precio_venta"] or 0), 0)
        utilidad = round(m_vend - c_vent, 0)
        margen_pct = round((utilidad / m_vend * 100), 1) if m_vend > 0 else 0.0

        if q_comp > 0 or m_comp > 0 or q_vend > 0 or m_vend > 0:
            skus_con_mov += 1

        tot_qty_comp += q_comp
        tot_monto_comp += m_comp
        tot_qty_vend += q_vend
        tot_monto_vend += m_vend
        tot_costo_ventas += c_vent
        tot_stock += stock_act
        if stock_act > 0:
            tot_stock_val += round(stock_act * costo_u, 0)

        cat_key = r["categoria_id"] or "sin_categoria"
        if cat_key not in cat_map:
            cat_map[cat_key] = {
                "categoria_id": r["categoria_id"],
                "categoria": r["categoria"],
                "skus": 0,
                "skus_con_movimiento": 0,
                "qty_comprada": 0.0,
                "monto_comprado": 0.0,
                "qty_vendida": 0.0,
                "monto_vendido": 0.0,
                "costo_ventas": 0.0,
                "stock_actual": 0.0,
            }
        cm = cat_map[cat_key]
        cm["skus"] += 1
        if q_comp > 0 or m_comp > 0 or q_vend > 0 or m_vend > 0:
            cm["skus_con_movimiento"] += 1
        cm["qty_comprada"] = round(cm["qty_comprada"] + q_comp, 3)
        cm["monto_comprado"] = round(cm["monto_comprado"] + m_comp, 0)
        cm["qty_vendida"] = round(cm["qty_vendida"] + q_vend, 3)
        cm["monto_vendido"] = round(cm["monto_vendido"] + m_vend, 0)
        cm["costo_ventas"] = round(cm["costo_ventas"] + c_vent, 0)
        cm["stock_actual"] = round(cm["stock_actual"] + stock_act, 3)

        productos.append({
            "product_id": r["product_id"],
            "sku": r["sku"],
            "codigo_barra": r["codigo_barra"],
            "nombre": r["nombre"],
            "categoria_id": r["categoria_id"],
            "categoria": r["categoria"],
            "unidad_medida": r["unidad_medida"],
            "tipo_venta": r["tipo_venta"],
            "costo_unitario": costo_u,
            "precio_venta": p_venta,
            "qty_comprada": q_comp,
            "monto_comprado": m_comp,
            "qty_vendida": q_vend,
            "monto_vendido": m_vend,
            "costo_ventas": c_vent,
            "utilidad_bruta": utilidad,
            "margen_pct": margen_pct,
            "stock_actual": stock_act,
        })

    categorias = []
    for cm in cat_map.values():
        util_c = round(cm["monto_vendido"] - cm["costo_ventas"], 0)
        mg_c = round((util_c / cm["monto_vendido"] * 100), 1) if cm["monto_vendido"] > 0 else 0.0
        ratio_c = round((cm["monto_comprado"] / cm["monto_vendido"] * 100), 1) if cm["monto_vendido"] > 0 else 0.0
        categorias.append({
            **cm,
            "utilidad_bruta": util_c,
            "margen_pct": mg_c,
            "ratio_cv_pct": ratio_c,
        })
    categorias.sort(key=lambda x: (x["monto_vendido"], x["monto_comprado"]), reverse=True)

    tot_util = round(tot_monto_vend - tot_costo_ventas, 0)
    tot_margen = round((tot_util / tot_monto_vend * 100), 1) if tot_monto_vend > 0 else 0.0
    tot_ratio = round((tot_monto_comp / tot_monto_vend * 100), 1) if tot_monto_vend > 0 else 0.0

    return {
        "fecha_desde": str(fecha_desde) if fecha_desde else None,
        "fecha_hasta": str(fecha_hasta) if fecha_hasta else None,
        "category_ids": clean_cat_ids,
        "include_uncategorized": include_uncategorized,
        "search": search.strip() if search else None,
        "resumen": {
            "total_skus": len(productos),
            "skus_con_movimiento": skus_con_mov,
            "total_qty_comprada": round(tot_qty_comp, 2),
            "total_compras": round(tot_monto_comp, 0),
            "total_qty_vendida": round(tot_qty_vend, 2),
            "total_ventas": round(tot_monto_vend, 0),
            "costo_ventas": round(tot_costo_ventas, 0),
            "utilidad_bruta": tot_util,
            "margen_pct": tot_margen,
            "ratio_compras_ventas_pct": tot_ratio,
            "stock_actual_total": round(tot_stock, 2),
            "stock_valorizado": round(tot_stock_val, 0),
        },
        "categorias": categorias,
        "productos": productos,
    }


_CARD_ISSUER_PATTERNS: list[tuple[tuple[str, ...], str]] = [
    (("INTERFISA",), "Interfisa Banco"),
    (("FAMILIAR", "FAMILIA"), "Banco Familiar"),
    (("ITAU", "ITAÚ"), "Banco Itaú"),
    (("GNB",), "Banco GNB"),
    (("CONTINENTAL",), "Banco Continental"),
    (("BASA",), "Banco Basa"),
    (("ATLAS",), "Banco Atlas"),
    (("SUDAMERIS",), "Sudameris Bank"),
    (("BNF",), "BNF"),
    (("TU FINANCIERA",), "Tu Financiera"),
    (("UENO",), "Ueno Bank"),
    (("SOLAR",), "Solar Banco"),
    (("ZETA",), "Zeta Banco"),
    (("BANCOP",), "Bancop"),
    (("FIC ", "FIC S.A"), "FIC S.A.E.C.A."),
    (("FINLATINA",), "Finlatina"),
    (("UNIVERSITARIA", "COOP.UNIV"), "Coop. Universitaria"),
    (("COOMECIPAR",), "Coop. Coomecipar"),
    (("8 DE MARZO",), "Coop. 8 de Marzo"),
    (("CAJA MUTUAL",), "Caja Mutual"),
    (("CABAL DIMO", "DIMO"), "Cabal / Dimo"),
    (("TIGO MONEY",), "Tigo Money"),
    (("PERSONAL PAY",), "Personal Pay"),
    (("CREDISIMPLE",), "Credisimple"),
]


def _normalize_card_issuer(nombre_tarjeta: Optional[str]) -> str:
    if not nombre_tarjeta:
        return "Sin Banco Identificado (Internacional / Dinelco)"
    up = " ".join(nombre_tarjeta.upper().split())
    for keywords, label in _CARD_ISSUER_PATTERNS:
        if any(k in up for k in keywords):
            return label
    return "Sin Banco Identificado (Internacional / Dinelco)"


async def get_card_sales_by_issuer(
    db: AsyncSession,
    company_id: str,
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
    modalidad: Optional[str] = None,
    branch_id: Optional[str] = None,
) -> dict:
    """Reporte de ventas con Tarjetas y QR agrupado por Banco / Entidad Emisora
    con desglose por modalidad (Crédito, Débito, QR) y producto de tarjeta."""
    cid = uuid.UUID(str(company_id))
    conditions = [
        "s.company_id = :cid",
        "s.estado <> 'cancelado'",
        "sp.forma_pago IN ('TARJETA CREDITO', 'TARJETA DEBITO', 'QR', 'TARJETA_BANCARD')",
    ]
    params: dict = {"cid": cid}

    if fecha_desde:
        conditions.append("(s.fecha AT TIME ZONE 'America/Asuncion')::date >= :desde")
        params["desde"] = fecha_desde
    if fecha_hasta:
        conditions.append("(s.fecha AT TIME ZONE 'America/Asuncion')::date <= :hasta")
        params["hasta"] = fecha_hasta
    if branch_id:
        conditions.append("s.branch_id = :bid")
        params["bid"] = uuid.UUID(str(branch_id))

    mod_clean = (modalidad or "").strip().lower()
    if mod_clean == "credito":
        conditions.append("sp.forma_pago IN ('TARJETA CREDITO', 'TARJETA_BANCARD')")
    elif mod_clean == "debito":
        conditions.append("sp.forma_pago = 'TARJETA DEBITO'")
    elif mod_clean == "qr":
        conditions.append("sp.forma_pago = 'QR'")

    q = f"""
        SELECT
            sp.forma_pago,
            COALESCE(sp.proveedor, 'manual') AS proveedor,
            COALESCE(sp.monto_pyg, sp.monto, 0) AS monto,
            ptt.nombre_tarjeta,
            ptt.issuer_id
        FROM sale_payments sp
        JOIN sales s ON s.id = sp.sale_id
        LEFT JOIN pos_terminal_transactions ptt ON ptt.id = sp.terminal_transaction_id
        WHERE {' AND '.join(conditions)}
    """
    rows = (await _exec(db, q, params)).all()

    emisores_map: dict[str, dict] = {}
    tot_monto = 0.0
    tot_ops = 0
    tot_credito = 0.0
    tot_debito = 0.0
    tot_qr = 0.0
    tot_identificados = 0.0
    tot_sin_banco = 0.0

    for r in rows:
        fp = r["forma_pago"]
        prov = (r["proveedor"] or "manual").lower()
        monto = float(r["monto"] or 0)
        raw_nt = (r["nombre_tarjeta"] or "").strip()
        emisor = _normalize_card_issuer(raw_nt)
        prod_name = " ".join(raw_nt.split()) if raw_nt else f"{fp} ({prov.upper()})"

        if fp == "QR":
            mod_row = "qr"
            tot_qr += monto
        elif fp == "TARJETA DEBITO":
            mod_row = "debito"
            tot_debito += monto
        else:
            mod_row = "credito"
            tot_credito += monto

        tot_monto += monto
        tot_ops += 1
        if emisor.startswith("Sin Banco"):
            tot_sin_banco += monto
        else:
            tot_identificados += monto

        em_entry = emisores_map.setdefault(emisor, {
            "banco_emisor": emisor,
            "operaciones": 0,
            "total": 0.0,
            "monto_credito": 0.0,
            "monto_debito": 0.0,
            "monto_qr": 0.0,
            "_productos": {},
        })
        em_entry["operaciones"] += 1
        em_entry["total"] += monto
        if mod_row == "credito":
            em_entry["monto_credito"] += monto
        elif mod_row == "debito":
            em_entry["monto_debito"] += monto
        else:
            em_entry["monto_qr"] += monto

        p_key = (prod_name, mod_row, prov)
        p_entry = em_entry["_productos"].setdefault(p_key, {
            "nombre_tarjeta": prod_name,
            "modalidad": mod_row,
            "proveedor": prov,
            "operaciones": 0,
            "total": 0.0,
        })
        p_entry["operaciones"] += 1
        p_entry["total"] += monto

    emisores = []
    for em in emisores_map.values():
        prods = []
        for p in em.pop("_productos").values():
            p["total"] = round(p["total"], 0)
            p["participacion_pct"] = round((p["total"] / em["total"] * 100), 1) if em["total"] > 0 else 0.0
            prods.append(p)
        prods.sort(key=lambda x: x["total"], reverse=True)

        em["total"] = round(em["total"], 0)
        em["monto_credito"] = round(em["monto_credito"], 0)
        em["monto_debito"] = round(em["monto_debito"], 0)
        em["monto_qr"] = round(em["monto_qr"], 0)
        em["ticket_promedio"] = round(em["total"] / em["operaciones"], 0) if em["operaciones"] > 0 else 0.0
        em["participacion_pct"] = round((em["total"] / tot_monto * 100), 1) if tot_monto > 0 else 0.0
        em["productos"] = prods
        emisores.append(em)

    emisores.sort(key=lambda x: x["total"], reverse=True)

    return {
        "fecha_desde": str(fecha_desde) if fecha_desde else None,
        "fecha_hasta": str(fecha_hasta) if fecha_hasta else None,
        "modalidad": mod_clean or "todos",
        "resumen": {
            "total_monto": round(tot_monto, 0),
            "total_operaciones": tot_ops,
            "ticket_promedio": round(tot_monto / tot_ops, 0) if tot_ops > 0 else 0.0,
            "total_credito": round(tot_credito, 0),
            "total_debito": round(tot_debito, 0),
            "total_qr": round(tot_qr, 0),
            "total_bancos_identificados": round(tot_identificados, 0),
            "total_sin_banco": round(tot_sin_banco, 0),
            "cantidad_emisores": len(emisores),
        },
        "emisores": emisores,
    }


async def ask_inventory_audit_gemini(
    question: str,
    history: list[dict] | None = None,
    decision_state: dict | None = None,
    monthly_summary: list[dict] | None = None,
) -> str:
    """Responde preguntas de Dirección sobre la auditoría de stock valorizado Ene-Ago 2026 usando Gemini."""
    from fastapi import HTTPException
    from google import genai
    from google.genai import types
    from api.src.config import settings

    if not settings.gemini_api_key:
        raise HTTPException(status_code=503, detail="GEMINI_API_KEY no configurada en el servidor")

    system_prompt = (
        "Sos el Auditor Financiero & de Inventario IA de Extra Supermercado (InteliMarket ERP, Paraguay). "
        "Asesorás a la Dirección sobre las diferencias de stock valorizado de Enero a Agosto 2026 entre el sistema legacy y el ERP.\n"
        "Hechos verificados en la base de datos:\n"
        "1. De 706.235 movimientos en inventory_movements previos a agosto 2026, solo 1.602 (0,23%) tienen costo_unitario > 0; "
        "por eso el legacy NO puede servir como fuente de verdad por SKU y cualquier reconstrucción hacia atrás usa costos actuales (diciembre).\n"
        "2. La fórmula inicial del ERP usaba Stock(fecha_corte) = Stock(hoy) - SUM(todos los movimientos posteriores) con GREATEST(0, ...), "
        "lo cual inflaba Enero-Julio (+263M a +675M) porque los ajustes negativos posteriores (correccion_sistema, saldo_inicial) se sumaban hacia atrás.\n"
        "3. Se corrigió el SQL (HAVING -> AND), se excluyeron correccion_sistema y saldo_inicial, y se cargaron snapshots oficiales para Ene-Jul 2026.\n"
        "4. En Agosto 2026 hay un salto reconstruido (~2.204M) porque en Septiembre (arranque) las salidas superaron a las entradas registradas.\n"
        "5. Existen SKUs con stock negativo reconstruido (ocultados por GREATEST(0)), SKUs activos con stock 0, y SKUs con costo 0.\n"
        "Respondé en español, con cifras exactas del contexto recibido, sin prefijar 'Gs.' en montos (usar formato paraguayo con punto de miles o símbolo ₲), "
        "y proponé soluciones prácticas y buenas prácticas de saneamiento contable y operativo."
    )
    ctx_json = json.dumps(
        {"decision_state": decision_state or {}, "monthly_summary": monthly_summary or []},
        ensure_ascii=False,
    )
    full_system = f"{system_prompt}\n\nContexto actual del simulador:\n{ctx_json}"

    client = genai.Client(api_key=settings.gemini_api_key)
    contents = []
    for h in (history or [])[-8:]:
        role = "model" if h.get("role") == "assistant" else "user"
        contents.append(types.Content(role=role, parts=[types.Part(text=str(h.get("content", "")))]))
    contents.append(types.Content(role="user", parts=[types.Part(text=question)]))

    resp = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=contents,
        config=types.GenerateContentConfig(system_instruction=full_system),
    )
    return resp.text or "No se recibió respuesta del modelo."


async def get_inventory_supplier_analysis(
    db: AsyncSession,
    company_id: str,
    supplier_id: Optional[str] = None,
    warehouse_id: Optional[str] = None,
    fecha_corte: Optional[date] = None,
) -> dict:
    """Análisis por proveedor en America/Asuncion:
    1) Productos activos con 0 ventas en los últimos 30 días (hasta fecha_corte o hoy).
    2) Productos con stock negativo (< 0) en depósitos."""
    ref_date = fecha_corte or datetime.now(ZoneInfo("America/Asuncion")).date()
    start_30d = ref_date - timedelta(days=30)
    start_90d = ref_date - timedelta(days=90)

    params: dict = {
        "company_id": company_id,
        "ref_date": ref_date,
        "start_30d": start_30d,
        "start_90d": start_90d,
    }
    if supplier_id and supplier_id != "none":
        sup_filter = "p.supplier_id = :supplier_id"
        params["supplier_id"] = supplier_id
    else:
        sup_filter = "p.supplier_id IS NULL"

    wh_filter = ""
    if warehouse_id and warehouse_id != "all":
        wh_filter = " AND s.warehouse_id = :warehouse_id"
        params["warehouse_id"] = warehouse_id

    # 1. Productos con 0 ventas en los últimos 30 días
    q_zero = f"""
        WITH prod_stock AS (
            SELECT
                s.product_id,
                COALESCE(SUM(s.cantidad), 0) AS stock_total,
                MAX(COALESCE(s.costo_unitario, 0)) AS stock_costo,
                STRING_AGG(
                    w.nombre || ': ' || ROUND(s.cantidad::numeric, 1)::text,
                    ', ' ORDER BY s.cantidad DESC
                ) FILTER (WHERE s.cantidad != 0) AS depositos_detalle
            FROM stock s
            JOIN warehouses w ON w.id = s.warehouse_id AND w.company_id = :company_id
            WHERE 1=1 {wh_filter}
            GROUP BY s.product_id
        ),
        sales_stats AS (
            SELECT
                si.product_id,
                COALESCE(SUM(si.cantidad) FILTER (
                    WHERE (v.fecha AT TIME ZONE 'America/Asuncion')::date >= :start_30d
                      AND (v.fecha AT TIME ZONE 'America/Asuncion')::date <= :ref_date
                ), 0) AS qty_30d,
                COALESCE(SUM(si.cantidad) FILTER (
                    WHERE (v.fecha AT TIME ZONE 'America/Asuncion')::date >= :start_90d
                      AND (v.fecha AT TIME ZONE 'America/Asuncion')::date <= :ref_date
                ), 0) AS qty_90d,
                MAX((v.fecha AT TIME ZONE 'America/Asuncion')::date) FILTER (
                    WHERE (v.fecha AT TIME ZONE 'America/Asuncion')::date <= :ref_date
                ) AS ultima_venta
            FROM sale_items si
            JOIN sales v ON v.id = si.sale_id
            WHERE v.company_id = :company_id
              AND v.estado NOT IN ('cancelado', 'cancelada', 'anulado', 'anulada')
            GROUP BY si.product_id
        ),
        last_purchase AS (
            SELECT
                pri.product_id,
                MAX((pr.fecha AT TIME ZONE 'America/Asuncion')::date) AS ultima_compra
            FROM purchase_receipt_items pri
            JOIN purchase_receipts pr ON pr.id = pri.receipt_id
            WHERE pr.company_id = :company_id
              AND COALESCE(pr.estado, '') NOT IN ('anulado', 'anulada', 'cancelado', 'cancelada')
            GROUP BY pri.product_id
        )
        SELECT
            p.id AS product_id,
            p.sku,
            p.nombre AS producto,
            COALESCE(pc.nombre, '') AS categoria,
            COALESCE(p.unidad_medida, 'UN') AS unidad_medida,
            COALESCE(p.precio_venta, 0) AS precio_venta,
            COALESCE(ps.stock_total, 0) AS stock_total,
            COALESCE(ps.depositos_detalle, '') AS depositos_detalle,
            COALESCE(NULLIF(ps.stock_costo, 0), p.costo_promedio, p.ultimo_costo, 0) AS costo_unitario,
            (GREATEST(0, COALESCE(ps.stock_total, 0)) * COALESCE(NULLIF(ps.stock_costo, 0), p.costo_promedio, p.ultimo_costo, 0)) AS valor_inmovilizado,
            ss.ultima_venta,
            COALESCE(ss.qty_90d, 0) AS qty_90d,
            lp.ultima_compra
        FROM products p
        LEFT JOIN product_categories pc ON pc.id = p.categoria_id
        LEFT JOIN prod_stock ps ON ps.product_id = p.id
        LEFT JOIN sales_stats ss ON ss.product_id = p.id
        LEFT JOIN last_purchase lp ON lp.product_id = p.id
        WHERE p.company_id = :company_id
          AND COALESCE(p.activo, true) = true
          AND {sup_filter}
          AND COALESCE(ss.qty_30d, 0) <= 0
        ORDER BY valor_inmovilizado DESC, stock_total DESC, p.nombre ASC
    """
    zero_rows = list(await _exec(db, q_zero, params))

    zero_sales_30d = []
    zero_with_stock_count = 0
    zero_capital = 0.0
    zero_potential_venta = 0.0
    for r in zero_rows:
        stk = float(r["stock_total"] or 0)
        val = float(r["valor_inmovilizado"] or 0)
        costo_u = float(r["costo_unitario"] or 0)
        p_venta = float(r["precio_venta"] or 0)
        val_venta = max(0.0, stk) * p_venta
        margen_pct = round(((p_venta - costo_u) / p_venta) * 100, 1) if p_venta > 0 else 0.0
        ult = r["ultima_venta"]
        ult_compra = r["ultima_compra"]
        dias_sin = (ref_date - ult).days if ult else None
        dias_compra = (ref_date - ult_compra).days if ult_compra else None
        if stk > 0:
            zero_with_stock_count += 1
            zero_capital += val
            zero_potential_venta += val_venta
        zero_sales_30d.append({
            "product_id": str(r["product_id"]),
            "sku": r["sku"] or "",
            "producto": r["producto"] or "",
            "categoria": r["categoria"] or "",
            "unidad_medida": r["unidad_medida"] or "UN",
            "stock_total": stk,
            "depositos_detalle": r["depositos_detalle"] or "",
            "costo_unitario": costo_u,
            "precio_venta": p_venta,
            "margen_pct": margen_pct,
            "valor_venta_potencial": val_venta,
            "valor_inmovilizado": val,
            "ultima_venta": ult.isoformat() if ult else None,
            "dias_sin_venta": dias_sin,
            "qty_90d": float(r["qty_90d"] or 0),
            "ultima_compra": ult_compra.isoformat() if ult_compra else None,
            "dias_desde_compra": dias_compra,
        })

    # 2. Productos con stock negativo (< 0)
    q_neg = f"""
        WITH sales_30 AS (
            SELECT
                si.product_id,
                COALESCE(SUM(si.cantidad) FILTER (
                    WHERE (v.fecha AT TIME ZONE 'America/Asuncion')::date >= :start_30d
                      AND (v.fecha AT TIME ZONE 'America/Asuncion')::date <= :ref_date
                ), 0) AS qty_30d,
                MAX((v.fecha AT TIME ZONE 'America/Asuncion')::date) FILTER (
                    WHERE (v.fecha AT TIME ZONE 'America/Asuncion')::date <= :ref_date
                ) AS ultima_venta
            FROM sale_items si
            JOIN sales v ON v.id = si.sale_id
            WHERE v.company_id = :company_id
              AND v.estado NOT IN ('cancelado', 'cancelada', 'anulado', 'anulada')
            GROUP BY si.product_id
        ),
        other_pos AS (
            SELECT
                s2.product_id,
                COALESCE(SUM(s2.cantidad) FILTER (WHERE s2.cantidad > 0), 0) AS stock_positivo_otros
            FROM stock s2
            JOIN warehouses w2 ON w2.id = s2.warehouse_id AND w2.company_id = :company_id
            GROUP BY s2.product_id
        ),
        last_mov AS (
            SELECT DISTINCT ON (im.product_id, im.warehouse_id)
                im.product_id,
                im.warehouse_id,
                (im.created_at AT TIME ZONE 'America/Asuncion')::date AS ultimo_mov_fecha,
                im.tipo AS ultimo_mov_tipo
            FROM inventory_movements im
            WHERE im.company_id = :company_id
            ORDER BY im.product_id, im.warehouse_id, im.created_at DESC
        )
        SELECT
            p.id AS product_id,
            p.sku,
            p.nombre AS producto,
            COALESCE(pc.nombre, '') AS categoria,
            COALESCE(p.unidad_medida, 'UN') AS unidad_medida,
            COALESCE(p.precio_venta, 0) AS precio_venta,
            w.id AS warehouse_id,
            w.nombre AS warehouse_name,
            s.cantidad AS stock,
            COALESCE(s.costo_unitario, p.costo_promedio, p.ultimo_costo, 0) AS costo_unitario,
            (ABS(s.cantidad) * COALESCE(s.costo_unitario, p.costo_promedio, p.ultimo_costo, 0)) AS valor_deficit,
            COALESCE(s30.qty_30d, 0) AS qty_30d,
            s30.ultima_venta,
            COALESCE(op.stock_positivo_otros, 0) AS stock_positivo_otros,
            lm.ultimo_mov_fecha,
            lm.ultimo_mov_tipo
        FROM stock s
        JOIN products p ON p.id = s.product_id
        JOIN warehouses w ON w.id = s.warehouse_id
        LEFT JOIN product_categories pc ON pc.id = p.categoria_id
        LEFT JOIN sales_30 s30 ON s30.product_id = p.id
        LEFT JOIN other_pos op ON op.product_id = p.id
        LEFT JOIN last_mov lm ON lm.product_id = s.product_id AND lm.warehouse_id = s.warehouse_id
        WHERE p.company_id = :company_id
          AND w.company_id = :company_id
          AND {sup_filter}
          AND s.cantidad < 0
          {wh_filter}
        ORDER BY s.cantidad ASC, valor_deficit DESC
    """
    neg_rows = list(await _exec(db, q_neg, params))
    negative_stock = []
    neg_units = 0.0
    neg_deficit = 0.0
    for r in neg_rows:
        stk = float(r["stock"] or 0)
        deficit = float(r["valor_deficit"] or 0)
        neg_units += abs(stk)
        neg_deficit += deficit
        ult_v = r["ultima_venta"]
        ult_m = r["ultimo_mov_fecha"]
        negative_stock.append({
            "product_id": str(r["product_id"]),
            "sku": r["sku"] or "",
            "producto": r["producto"] or "",
            "categoria": r["categoria"] or "",
            "unidad_medida": r["unidad_medida"] or "UN",
            "precio_venta": float(r["precio_venta"] or 0),
            "warehouse_id": str(r["warehouse_id"]),
            "warehouse_name": r["warehouse_name"] or "",
            "stock": stk,
            "costo_unitario": float(r["costo_unitario"] or 0),
            "valor_deficit": deficit,
            "qty_30d": float(r["qty_30d"] or 0),
            "ultima_venta": ult_v.isoformat() if ult_v else None,
            "stock_positivo_otros": float(r["stock_positivo_otros"] or 0),
            "ultimo_mov_fecha": ult_m.isoformat() if ult_m else None,
            "ultimo_mov_tipo": r["ultimo_mov_tipo"] or "",
        })

    return {
        "supplier_id": supplier_id,
        "ref_date": ref_date.isoformat(),
        "start_30d": start_30d.isoformat(),
        "zero_sales_30d": zero_sales_30d,
        "negative_stock": negative_stock,
        "summary": {
            "zero_sales_count": len(zero_sales_30d),
            "zero_sales_with_stock_count": zero_with_stock_count,
            "zero_sales_capital_inmovilizado": zero_capital,
            "zero_sales_valor_venta_potencial": zero_potential_venta,
            "negative_stock_count": len(negative_stock),
            "negative_stock_units": neg_units,
            "negative_stock_valor_deficit": neg_deficit,
        },
    }
