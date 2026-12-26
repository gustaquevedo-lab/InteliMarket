"""PARESA TXT generators (rules 08-01..08-10, 11-08)."""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def clean_paresa_text(val: object, max_len: Optional[int] = None) -> str:
    """Regla 08-05: reemplaza ';' por '-' y saltos de línea por '*'."""
    s = "" if val is None else str(val)
    s = s.replace(";", "-").replace("\r\n", "*").replace("\r", "*").replace("\n", "*").replace("\t", " ")
    s = s.strip()
    if max_len is not None:
        s = s[:max_len]
    return s


def format_paresa_txt(rows: list[list], header: Optional[list[str]] = None) -> str:
    """Regla 08-05: texto separado por TAB; sin encabezado salvo ControlCaja_."""
    lines: list[str] = []
    if header:
        lines.append("\t".join(clean_paresa_text(h) for h in header))
    for r in rows:
        lines.append("\t".join(clean_paresa_text(v) for v in r))
    return "\n".join(lines) + ("\n" if lines else "")


def format_paresa_numfac(numero: str, is_nc: bool = False) -> str:
    """Reglas 08-01 / 08-03:
    - Ventas que empiezan con '9' salen como "'11" + resto.
    - Notas de crédito salen como '10' + num[1:].
    """
    n = (numero or "").strip()
    if is_nc:
        return "10" + (n[1:] if len(n) > 1 else n)
    if n.startswith("9"):
        return "'11" + n[1:]
    return n


def build_paresa_filename(prefijo: str, now: Optional[datetime] = None) -> str:
    ts = (now or datetime.now()).strftime("%Y%m%d%H%M%S")
    return f"{prefijo}{ts}.txt"


async def generate_venta_txt(
    db: AsyncSession,
    company_id: str,
    fecha_cierre: date,
    modo: str = "fecha_cierre",
    user_id: Optional[str] = None,
    caja_unitaria: bool = False,
) -> dict:
    """Reglas 08-01, 08-02, 08-03, 08-04, 08-10: genera Venta_ o CajaUnitaria_."""
    if fecha_cierre >= date.today():
        raise ValueError("Solo se puede exportar fechas de cierre anteriores a hoy")

    if modo == "historico":
        batch = (await db.execute(
            text("""
                SELECT route_session_ids, legacy_caja_ids
                FROM paresa_export_batches
                WHERE company_id = :cid AND fecha_cierre = :fec
                  AND tipo_archivo = :tipo
                ORDER BY created_at DESC LIMIT 1
            """),
            {"cid": company_id, "fec": fecha_cierre, "tipo": "caja_unitaria" if caja_unitaria else "venta"},
        )).first()
        if not batch or not batch.route_session_ids:
            return {"filename": build_paresa_filename("Venta_"), "filas": 0, "cajas_total": 0.0, "monto_total": 0, "rows": [], "content": ""}
        sess_ids = [uuid.UUID(str(x)) for x in batch.route_session_ids]
        sess_filter = "rs.id = ANY(:sids)"
        params: dict = {"cid": company_id, "sids": sess_ids}
    else:
        sess_filter = "rs.estado = 'cerrada' AND COALESCE((rs.closed_at AT TIME ZONE 'America/Asuncion')::date, rs.fecha) = :fec"
        params = {"cid": company_id, "fec": fecha_cierre}

    # Ventas (excluye notas de crédito y anuladas)
    sales_sql = text(f"""
        SELECT
            s.numero,
            COALESCE(NULLIF(p.codisap, ''), p.sku) AS codisap,
            COALESCE(NULLIF(c.nombre_fantasia, ''), NULLIF(c.razon_social, ''), 'ND') AS nombre_com,
            COALESCE((rs.closed_at AT TIME ZONE 'America/Asuncion')::date, rs.fecha) AS fecciere,
            si.cantidad,
            p.unidades_por_caja,
            COALESCE(p.caja_unitaria_factor, 1.0) AS caja_unit_factor,
            c.cod_subramo,
            c.paresa_parclie,
            c.codigo_legacy,
            c.razon_social,
            si.precio_unitario,
            COALESCE(si.descuento_monto, 0) AS descuento_monto,
            si.total AS linea_total,
            rs.id AS route_session_id,
            rs.legacy_caja_id,
            COALESCE(pc.nombre, '') AS categoria,
            COALESCE(pl.nombre, '') AS linea
        FROM route_sessions rs
        JOIN sales s ON (s.route_session_id = rs.id OR EXISTS (
            SELECT 1 FROM trip_stops ts JOIN sales_orders so ON so.id = ts.sales_order_id
            WHERE ts.route_session_id = rs.id AND so.sale_id = s.id
        ))
        JOIN sale_items si ON si.sale_id = s.id
        JOIN products p ON p.id = si.product_id
        LEFT JOIN suppliers sup ON sup.id = p.supplier_id
        LEFT JOIN customers c ON c.id = s.customer_id
        LEFT JOIN product_categories pc ON pc.id = COALESCE(p.category_id, p.categoria_id)
        LEFT JOIN product_lines pl ON pl.id = p.linea_id
        WHERE rs.company_id = :cid
          AND {sess_filter}
          AND s.estado <> 'anulado'
          AND LOWER(COALESCE(s.tipo_comprobante, '')) NOT IN ('notacredito', 'nota_credito')
          AND COALESCE(p.unidades_por_caja, 0) > 0
          AND COALESCE(p.tipo, 'producto') <> 'servicio'
          AND (sup.razon_social ILIKE '%PAR%REFRE%' OR p.codisap IS NOT NULL)
        ORDER BY s.numero, p.sku
    """)
    sale_rows = (await db.execute(sales_sql, params)).fetchall()

    # Notas de crédito (08-03: solo devoluciones de mercadería, NO notas por descuento)
    nc_sql = text(f"""
        SELECT
            s.numero,
            COALESCE(NULLIF(p.codisap, ''), p.sku) AS codisap,
            COALESCE(NULLIF(c.nombre_fantasia, ''), NULLIF(c.razon_social, ''), 'ND') AS nombre_com,
            COALESCE((rs.closed_at AT TIME ZONE 'America/Asuncion')::date, rs.fecha) AS fecciere,
            si.cantidad,
            p.unidades_por_caja,
            COALESCE(p.caja_unitaria_factor, 1.0) AS caja_unit_factor,
            c.cod_subramo,
            c.paresa_parclie,
            c.codigo_legacy,
            c.razon_social,
            si.precio_unitario,
            COALESCE(si.descuento_monto, 0) AS descuento_monto,
            si.total AS linea_total,
            rs.id AS route_session_id,
            rs.legacy_caja_id,
            COALESCE(pc.nombre, '') AS categoria,
            COALESCE(pl.nombre, '') AS linea
        FROM route_sessions rs
        JOIN sales s ON (
            s.route_session_id = rs.id
            OR EXISTS (
                SELECT 1 FROM trip_stops ts JOIN sales_orders so ON so.id = ts.sales_order_id
                WHERE ts.route_session_id = rs.id AND so.sale_id = s.id
            )
        )
        JOIN sale_items si ON si.sale_id = s.id
        JOIN products p ON p.id = si.product_id
        LEFT JOIN suppliers sup ON sup.id = p.supplier_id
        LEFT JOIN customers c ON c.id = s.customer_id
        LEFT JOIN product_categories pc ON pc.id = COALESCE(p.category_id, p.categoria_id)
        LEFT JOIN product_lines pl ON pl.id = p.linea_id
        WHERE rs.company_id = :cid
          AND {sess_filter}
          AND s.estado <> 'anulado'
          AND LOWER(COALESCE(s.tipo_comprobante, '')) IN ('notacredito', 'nota_credito')
          AND NOT EXISTS (
              SELECT 1 FROM notas_credito_debito nc
              WHERE nc.numero = s.numero AND COALESCE(nc.es_descuento, false) = true
          )
          AND NOT EXISTS (
              SELECT 1 FROM credit_notes cn
              WHERE cn.company_id = s.company_id
                AND cn.es_descuento = true
                AND (cn.numero = s.numero OR (s.numero LIKE 'NC%' AND cn.numero = substr(s.numero, 3)))
          )
          AND COALESCE(p.unidades_por_caja, 0) > 0
          AND COALESCE(p.tipo, 'producto') <> 'servicio'
          AND (sup.razon_social ILIKE '%PAR%REFRE%' OR p.codisap IS NOT NULL)
        ORDER BY s.numero, p.sku
    """)
    nc_rows = (await db.execute(nc_sql, params)).fetchall()

    out_rows: list[list] = []
    cajas_total = Decimal("0")
    monto_total = Decimal("0")
    session_ids: set[str] = set()
    legacy_cajas: set[int] = set()

    def _append_rows(db_rows, is_nc: bool):
        nonlocal cajas_total, monto_total
        sign = Decimal("-1") if is_nc else Decimal("1")
        for r in db_rows:
            qty = abs(Decimal(str(r.cantidad or 0)))
            upc = Decimal(str(r.unidades_por_caja or 1))
            cajas = (qty / upc).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) * sign
            desc_total = abs(Decimal(str(r.descuento_monto or 0)))
            prec_lista = Decimal(str(r.precio_unitario or 0))
            desc_unit = (desc_total / qty) if qty > 0 else Decimal("0")
            prec_neto = (prec_lista - desc_unit).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            monto = (abs(Decimal(str(r.linea_total or 0))) * sign).quantize(Decimal("1"), rounding=ROUND_HALF_UP)

            has_sub = bool(r.cod_subramo and str(r.cod_subramo).strip() not in ("", "0"))
            parclie = (r.paresa_parclie or r.codigo_legacy or "9999") if (is_nc or has_sub) else "9999"
            razon = "VENTAS MOSTRADOR" if (not is_nc and parclie == "9999") else clean_paresa_text(r.razon_social or "ND", 40)
            row = [
                format_paresa_numfac(r.numero, is_nc=is_nc),
                r.codisap or "",
                clean_paresa_text(r.nombre_com or "ND", 40),
                r.fecciere.isoformat() if r.fecciere else fecha_cierre.isoformat(),
                f"{cajas:.2f}",
                parclie,
                razon,
                int(monto),
                int(prec_lista),
                int(prec_neto),
                0,
                int(desc_total * sign),
            ]
            if caja_unitaria:
                cu = (cajas * Decimal(str(r.caja_unit_factor or 1))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                row.extend([f"{cu:.2f}", r.categoria or "", r.linea or ""])
            out_rows.append(row)
            cajas_total += cajas
            monto_total += monto
            if r.route_session_id:
                session_ids.add(str(r.route_session_id))
            if r.legacy_caja_id is not None:
                legacy_cajas.add(int(r.legacy_caja_id))

    _append_rows(sale_rows, is_nc=False)
    _append_rows(nc_rows, is_nc=True)

    prefijo = "CajaUnitaria_" if caja_unitaria else "Venta_"
    filename = build_paresa_filename(prefijo)
    content = format_paresa_txt(out_rows)

    # Registrar lote (idempotente por fecha + tipo)
    tipo_archivo = "caja_unitaria" if caja_unitaria else "venta"
    existing = (await db.execute(
        text("""
            SELECT id FROM paresa_export_batches
            WHERE company_id = :cid AND fecha_cierre = :fec AND tipo_archivo = :tipo
            LIMIT 1
        """),
        {"cid": company_id, "fec": fecha_cierre, "tipo": tipo_archivo},
    )).scalar()
    if not existing and out_rows:
        await db.execute(
            text("""
                INSERT INTO paresa_export_batches
                    (company_id, fecha_cierre, tipo_archivo, nombre_archivo, route_session_ids, legacy_caja_ids,
                     filas, monto_total, cajas_total, created_by)
                VALUES
                    (:cid, :fec, :tipo, :nom, CAST(:sids AS jsonb), CAST(:lcajas AS jsonb),
                     :filas, :monto, :cajas, :uid)
            """),
            {
                "cid": company_id,
                "fec": fecha_cierre,
                "tipo": tipo_archivo,
                "nom": filename,
                "sids": json.dumps(sorted(session_ids)),
                "lcajas": json.dumps(sorted(legacy_cajas)),
                "filas": len(out_rows),
                "monto": int(monto_total),
                "cajas": float(cajas_total),
                "uid": user_id,
            },
        )
        await db.commit()

    return {
        "filename": filename,
        "fecha_cierre": fecha_cierre.isoformat(),
        "filas": len(out_rows),
        "ventas_filas": len(sale_rows),
        "nc_filas": len(nc_rows),
        "cajas_total": float(cajas_total),
        "monto_total": int(monto_total),
        "content": content,
    }


async def generate_clientes_txt(db: AsyncSession, company_id: str) -> dict:
    """Regla 08-06: Clientes_ de rutas división 2 con CODSUB > 0."""
    rows_db = (await db.execute(
        text("""
            SELECT COALESCE(c.paresa_parclie, c.codigo_legacy, '') AS nrocuenta,
                   c.razon_social, COALESCE(NULLIF(c.nombre_fantasia, ''), c.razon_social) AS nombrecuenta,
                   c.direccion, COALESCE(c.paresa_vendedor_cod, '') AS codvendedor,
                   COALESCE(sr.nombre, '') AS nombrevendedor,
                   COALESCE(c.cod_ramo, '') AS codramo, COALESCE(c.ramo_nombre, '') AS ramoa,
                   COALESCE(c.cod_subramo, '') AS codsubramo, COALESCE(c.subramo_nombre, '') AS subramoa,
                   COALESCE(c.paresa_zona_cod, '') AS codzona, COALESCE(c.paresa_zona, '') AS zonaa,
                   COALESCE(c.paresa_localidad_cod, '') AS codloc, COALESCE(c.paresa_localidad, c.ciudad, '') AS localidad,
                   COALESCE(c.lat::text, '') AS lat, COALESCE(c.lng::text, '') AS lon
            FROM customers c
            LEFT JOIN sales_reps sr ON sr.company_id = c.company_id AND sr.funcionario_codigo = c.paresa_vendedor_cod
            WHERE c.company_id = :cid
              AND COALESCE(NULLIF(c.cod_subramo, ''), '0') <> '0'
              AND COALESCE(NULLIF(c.paresa_parclie, ''), '') <> ''
            ORDER BY c.paresa_parclie
        """),
        {"cid": company_id},
    )).fetchall()
    rows = [[
        r.nrocuenta, clean_paresa_text(r.razon_social, 60), clean_paresa_text(r.nombrecuenta, 60),
        clean_paresa_text(r.direccion, 80), r.codvendedor, r.nombrevendedor,
        r.codramo, r.ramoa, r.codsubramo, r.subramoa, r.codzona, r.zonaa,
        r.codloc, r.localidad, r.lat, r.lon,
    ] for r in rows_db]
    return {"filename": build_paresa_filename("Clientes_"), "filas": len(rows), "content": format_paresa_txt(rows)}


async def generate_articulos_txt(db: AsyncSession, company_id: str) -> dict:
    """Regla 08-07: Articulos_ PARESA activos con existencia total de todos los depósitos."""
    rows_db = (await db.execute(
        text("""
            SELECT COALESCE(NULLIF(p.codisap, ''), p.sku) AS codisap,
                   p.nombre,
                   COALESCE(p.costo_promedio, 0) AS precio,
                   COALESCE(p.unidades_por_caja, 1) AS unidad,
                   COALESCE((SELECT SUM(s.cantidad) FROM stock s WHERE s.product_id = p.id), 0) AS existencia
            FROM products p
            LEFT JOIN suppliers sup ON sup.id = p.supplier_id
            WHERE p.company_id = :cid
              AND p.activo = true
              AND (sup.razon_social ILIKE '%PAR%REFRE%' OR p.codisap IS NOT NULL)
            ORDER BY codisap
        """),
        {"cid": company_id},
    )).fetchall()
    rows = [[r.codisap, clean_paresa_text(r.nombre, 60), int(r.precio or 0), int(r.unidad or 1), int(r.existencia or 0), "N/D"] for r in rows_db]
    return {"filename": build_paresa_filename("Articulos_"), "filas": len(rows), "content": format_paresa_txt(rows)}


async def generate_vendedores_txt(db: AsyncSession, company_id: str) -> dict:
    """Regla 08-08: Vendedores_ distintos en rutas división 2."""
    rows_db = (await db.execute(
        text("""
            SELECT DISTINCT COALESCE(c.paresa_vendedor_cod, '') AS codigo,
                   COALESCE(sr.nombre, '') AS nombre
            FROM customers c
            LEFT JOIN sales_reps sr ON sr.company_id = c.company_id AND sr.funcionario_codigo = c.paresa_vendedor_cod
            WHERE c.company_id = :cid AND COALESCE(NULLIF(c.paresa_vendedor_cod, ''), '') <> ''
            ORDER BY codigo
        """),
        {"cid": company_id},
    )).fetchall()
    rows = [[r.codigo, r.nombre, ""] for r in rows_db]
    return {"filename": build_paresa_filename("Vendedores_"), "filas": len(rows), "content": format_paresa_txt(rows)}


async def generate_equipos_frio_txt(db: AsyncSession, company_id: str) -> dict:
    """Regla 08-09: EquipoFrio_ desde customer_cold_equipment."""
    rows_db = (await db.execute(
        text("""
            SELECT COALESCE(e.codigo_interno, '') AS codinterno,
                   COALESCE(c.codigo_legacy, c.paresa_parclie, '') AS cliente,
                   COALESCE(c.razon_social, '') AS razon_social,
                   COALESCE(e.tipo_equipo, '') AS tipo,
                   COALESCE(e.marca, '') AS marca,
                   'N/D' AS nd,
                   COALESCE(e.localidad, c.paresa_localidad, c.ciudad, '') AS localidad,
                   COALESCE(e.logo, '') AS logo
            FROM customer_cold_equipment e
            LEFT JOIN customers c ON c.id = e.customer_id
            WHERE e.company_id = :cid AND e.activo = true
            ORDER BY e.legacy_id NULLS LAST, e.created_at
        """),
        {"cid": company_id},
    )).fetchall()
    rows = [[r.codinterno, r.cliente, clean_paresa_text(r.razon_social, 60), r.tipo, r.marca, r.nd, r.localidad, r.logo] for r in rows_db]
    return {"filename": build_paresa_filename("EquipoFrio_"), "filas": len(rows), "content": format_paresa_txt(rows)}
