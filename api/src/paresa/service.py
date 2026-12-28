"""PARESA TXT generators (rules 08-01..08-10, 11-08)."""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_EVEN, ROUND_HALF_UP
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.common.money import gs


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


# Regla 08-01: igual que el legacy, el filtro es por proveedor y no por tener CODISAP (casi todo el catálogo tiene).
# El legacy toma '%PAR%REFRE%' con SERVICIO=0; la ficha "... S.A." es de servicios y acá no hay esa marca.
PROVEEDOR_PARESA = "UPPER(TRIM(sup.razon_social)) = 'PARAGUAY REFRESCOS'"


# 08-10. ControlCaja_ es CajaUnitaria_ con encabezado; Notas_de_Credito_ lleva las cajas sin redondear y la nota al cliente PARESA.
# "Guardar Ventas" por fecha de factura no se hizo: es la versión vieja de Venta_, con un descuento de 384 cambiado a mano por 400.
VARIANTES_VENTA = {"venta": "Venta_", "caja_unitaria": "CajaUnitaria_", "control_caja": "ControlCaja_", "notas_credito": "Notas_de_Credito_"}
ENCABEZADO_CONTROL = ["NUMFAC", "CODISAP", "NOMBRE", "FECCIERE", "CANT_CAJA", "PARCLIE", "RAZONSOCIAL", "MONTO", "PRECVENTA",
                      "PRECVENTAA", "PORDES", "DESCUENTO", "CAJAUNIT", "NOMBREA", "NOMBREB"]


async def generate_venta_txt(
    db: AsyncSession,
    company_id: str,
    fecha_cierre: date,
    modo: str = "fecha_cierre",
    user_id: Optional[str] = None,
    tipo_archivo: str = "venta",
) -> dict:
    """Reglas 08-01, 08-02, 08-03, 08-04, 08-10: genera Venta_ o una de sus variantes (VARIANTES_VENTA)."""
    prefijo = VARIANTES_VENTA[tipo_archivo]
    caja_unitaria = tipo_archivo in ("caja_unitaria", "control_caja")
    con_notas = tipo_archivo == "notas_credito"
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
            {"cid": company_id, "fec": fecha_cierre, "tipo": tipo_archivo},
        )).first()
        if not batch or not batch.route_session_ids:
            return {"filename": build_paresa_filename(prefijo), "filas": 0, "cajas_total": 0.0, "monto_total": 0, "rows": [], "content": ""}
        sess_ids = [uuid.UUID(str(x)) for x in batch.route_session_ids]
        sess_filter = "rs.id = ANY(:sids)"
        params: dict = {"cid": company_id, "sids": sess_ids}
    else:
        sess_filter = "rs.estado = 'cerrada' AND COALESCE((rs.closed_at AT TIME ZONE 'America/Asuncion')::date, rs.fecha) = :fec"
        params = {"cid": company_id, "fec": fecha_cierre}

    # Documentos de cada caja: las migradas se enlazan por sales.legacy_caja_id (fac_ventas/notacredito.ID_CAJA);
    # las propias por sales.route_session_id o por las paradas del viaje.
    def _docs_sql(es_nc: bool):
        tipo = "IN" if es_nc else "NOT IN"
        sin_descuento = """
          AND COALESCE(s.es_descuento, false) = false
          AND NOT EXISTS (
              SELECT 1 FROM notas_credito_debito nc
              WHERE nc.numero = s.numero AND COALESCE(nc.es_descuento, false) = true
          )
          AND NOT EXISTS (
              SELECT 1 FROM credit_notes cn
              WHERE cn.company_id = s.company_id
                AND cn.es_descuento = true
                AND (cn.numero = s.numero OR (s.numero LIKE 'NC%' AND cn.numero = substr(s.numero, 3)))
          )""" if es_nc else ""
        return text(f"""
        WITH ses AS MATERIALIZED (
            SELECT rs.id, rs.legacy_caja_id,
                   COALESCE((rs.closed_at AT TIME ZONE 'America/Asuncion')::date, rs.fecha) AS fecciere
            FROM route_sessions rs
            WHERE rs.company_id = :cid AND {sess_filter}
        ), docs AS MATERIALIZED (
            SELECT ses.id AS sid, s.id AS sale_id FROM ses
            JOIN sales s ON s.legacy_caja_id = ses.legacy_caja_id
            UNION
            SELECT ses.id, s.id FROM ses
            JOIN sales s ON s.route_session_id = ses.id AND s.legacy_caja_id IS NULL
            UNION
            SELECT ses.id, s.id FROM ses
            JOIN trip_stops ts ON ts.route_session_id = ses.id
            JOIN sales_orders so ON so.id = ts.sales_order_id
            JOIN sales s ON s.id = so.sale_id AND s.legacy_caja_id IS NULL
            UNION
            -- notas propias: en la caja que las rindió o, si no tiene, en la de su factura
            SELECT ses.id, r.id FROM ses
            JOIN returns r ON r.route_session_id = ses.id AND r.estado = 'aprobado'
            UNION
            SELECT ses.id, r.id FROM ses
            JOIN sales v ON v.route_session_id = ses.id
            JOIN returns r ON r.sale_id = v.id AND r.route_session_id IS NULL AND r.estado = 'aprobado'
        )
        SELECT
            -- numero fiscal (NUMFAC / NUMNOTACRED); en las migradas s.numero es el id interno del legacy
            COALESCE(NULLIF(s.factura_numero, ''), s.numero) AS numero,
            COALESCE(NULLIF(p.codisap, ''), p.sku) AS codisap,
            COALESCE(NULLIF(pn.nombre_fantasia, ''), NULLIF(pn.razon_social, ''),
                     NULLIF(c.nombre_fantasia, ''), NULLIF(c.razon_social, ''), 'ND') AS nombre_com,
            ses.fecciere,
            si.cantidad,
            p.unidades_por_caja,
            COALESCE(p.caja_unitaria_factor, 1.0) AS caja_unit_factor,
            c.cod_subramo,
            c.paresa_parclie,
            c.codigo_legacy,
            COALESCE(pn.razon_social, c.razon_social) AS razon_social,
            si.precio_unitario,
            si.total AS linea_total,
            ses.id AS route_session_id,
            ses.legacy_caja_id,
            COALESCE(pc.nombre, '') AS categoria,
            COALESCE(pl.nombre, '') AS linea
        FROM docs d
        JOIN ses ON ses.id = d.sid
        JOIN sales s ON s.id = d.sale_id
        JOIN sale_items si ON si.sale_id = s.id
        JOIN products p ON p.id = si.product_id
        JOIN suppliers sup ON sup.id = p.supplier_id
        LEFT JOIN customers c ON c.id = s.customer_id
        -- nombre y razón social salen del cliente PARCLIE (9999 = mostrador), como en el legacy
        LEFT JOIN customers pn ON pn.company_id = :cid AND pn.codigo_legacy = COALESCE(c.paresa_parclie, '9999')
        LEFT JOIN product_categories pc ON pc.id = COALESCE(p.category_id, p.categoria_id)
        LEFT JOIN product_lines pl ON pl.id = p.linea_id
        WHERE s.estado NOT IN ('anulado', 'cancelado')
          AND LOWER(COALESCE(s.tipo_comprobante, '')) {tipo} ('notacredito', 'nota_credito'){sin_descuento}
          AND COALESCE(p.unidades_por_caja, 0) > 0
          AND COALESCE(p.tipo, 'producto') <> 'servicio'
          AND {PROVEEDOR_PARESA}
        ORDER BY 1, p.sku, si.id
    """)

    sale_rows = (await db.execute(_docs_sql(False), params)).fetchall()
    # Notas de crédito (08-03: solo devoluciones de mercadería, NO notas por descuento)
    nc_rows = (await db.execute(_docs_sql(True), params)).fetchall()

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
            # ROUND() de MySQL sobre double redondea el medio al par (0.625 -> 0.62): igual que el legacy
            cajas = (qty / upc).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN) * sign
            prec_lista = Decimal(str(r.precio_unitario or 0))
            total = abs(Decimal(str(r.linea_total or 0)))
            monto = gs(total) * sign
            # El descuento sale de precio x cantidad - total (las líneas migradas no traen descuento_monto).
            # PRECVENTA y DESCUENTO son unitarios, como en el legacy.
            desc_total = prec_lista * qty - total
            desc_unit = gs(desc_total / qty) if qty > 0 and desc_total >= 1 else Decimal("0")
            prec_neto = prec_lista - desc_unit

            has_sub = bool(r.cod_subramo and str(r.cod_subramo).strip() not in ("", "0"))
            # 08-03/08-04: la nota lleva su propio cliente; la venta, el PARCLIE de zparruta division 2
            parclie = (r.codigo_legacy if is_nc and not con_notas else r.paresa_parclie if has_sub else None) or "9999"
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
                int(desc_unit),
            ]
            if con_notas:
                row[4] = f"{(qty / upc * sign):.4f}"
            if caja_unitaria:
                # 08-10: como el legacy, número sin apóstrofo, cajas sin redondear y CAJAUNIT del producto (cajas unitarias de UNA caja)
                row[0] = row[0].lstrip("'")
                row[4] = f"{(qty / upc * sign):.4f}"
                cu = (Decimal(str(1 if r.caja_unit_factor is None else r.caja_unit_factor)) * upc).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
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

    filename = build_paresa_filename(prefijo)
    content = format_paresa_txt(out_rows, ENCABEZADO_CONTROL if tipo_archivo == "control_caja" else None)

    # Registrar lote (idempotente por fecha + tipo)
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


def _coord(v: object) -> str:
    """Cuatro decimales sin ceros de relleno, como sale de GEOFIX en el legacy; 0 si el cliente no tiene ubicación."""
    return f"{float(v):.4f}".rstrip("0").rstrip(".") if v is not None else "0"


async def generate_clientes_txt(db: AsyncSession, company_id: str) -> dict:
    """Regla 08-06: Clientes_ de rutas división 2 con CODSUB > 0."""
    rows_db = (await db.execute(
        text("""
            SELECT COALESCE(c.paresa_parclie, c.codigo_legacy, '') AS nrocuenta,
                   c.razon_social,
                   c.direccion, COALESCE(c.paresa_vendedor_cod, '') AS codvendedor,
                   COALESCE(TRIM(CASE WHEN COALESCE(e.apellido, '') <> '' AND right(e.nombre, length(e.apellido)) = e.apellido
                                      THEN left(e.nombre, -length(e.apellido)) ELSE e.nombre END), 'ND') AS nombrevendedor,
                   COALESCE(c.cod_ramo, '') AS codramo, COALESCE(regexp_replace(replace(c.ramo_nombre, '|', '/'), ' ?/ ?', '/', 'g'), '') AS ramoa,
                   COALESCE(c.cod_subramo, '') AS codsubramo, COALESCE(c.subramo_nombre, '') AS subramoa,
                   COALESCE(c.paresa_zona_cod, '') AS codzona, COALESCE(e.nombre, '') AS zonaa,
                   COALESCE(c.paresa_localidad_cod, '') AS codloc, COALESCE(c.paresa_localidad, '') AS localidad,
                   COALESCE(c.lat, c.latitud) AS lat, COALESCE(c.lng, c.longitud) AS lon
            FROM customers c
            LEFT JOIN employees e ON e.company_id = c.company_id AND e.codigo = c.paresa_vendedor_cod
            WHERE c.company_id = :cid
              AND COALESCE(NULLIF(c.cod_subramo, ''), '0') <> '0'
              AND COALESCE(NULLIF(c.paresa_parclie, ''), '') <> ''
            ORDER BY c.paresa_parclie
        """),
        {"cid": company_id},
    )).fetchall()
    rows = [[
        # el legacy descarta el nombre comercial (lo compara con 0) y repite la razón social como nombre de cuenta
        r.nrocuenta, clean_paresa_text(r.razon_social, 40), clean_paresa_text(r.razon_social, 40),
        clean_paresa_text(r.direccion or "ND", 40), r.codvendedor, clean_paresa_text(r.nombrevendedor, 40),
        r.codramo, r.ramoa, r.codsubramo, r.subramoa, r.codzona, r.zonaa,
        r.codloc, r.localidad, _coord(r.lat), _coord(r.lon),
    ] for r in rows_db]
    return {"filename": build_paresa_filename("Clientes_"), "filas": len(rows), "content": format_paresa_txt(rows)}


async def generate_articulos_txt(db: AsyncSession, company_id: str) -> dict:
    """Regla 08-07: Articulos_ PARESA activos con existencia total de todos los depósitos."""
    rows_db = (await db.execute(
        text(f"""
            SELECT COALESCE(NULLIF(p.codisap, ''), p.sku) AS codisap,
                   p.nombre,
                   COALESCE(p.costo_promedio, 0) AS precio,
                   COALESCE(p.unidades_por_caja, 1) AS unidad,
                   COALESCE((SELECT SUM(s.cantidad) FROM stock s WHERE s.product_id = p.id), 0) AS existencia
            FROM products p
            JOIN suppliers sup ON sup.id = p.supplier_id
            WHERE p.company_id = :cid
              AND p.activo = true
              AND {PROVEEDOR_PARESA}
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
                   COALESCE(e.nombre, '') AS nombre
            FROM customers c
            LEFT JOIN employees e ON e.company_id = c.company_id AND e.codigo = c.paresa_vendedor_cod
            WHERE c.company_id = :cid AND COALESCE(NULLIF(c.paresa_vendedor_cod, ''), '') <> ''
            ORDER BY codigo
        """),
        {"cid": company_id},
    )).fetchall()
    rows = [[r.codigo, r.nombre] for r in rows_db]
    return {"filename": build_paresa_filename("Vendedores_"), "filas": len(rows), "content": format_paresa_txt(rows)}


async def generate_equipos_frio_txt(db: AsyncSession, company_id: str) -> dict:
    """Regla 08-09: EquipoFrio_ desde customer_cold_equipment."""
    rows_db = (await db.execute(
        text("""
            SELECT COALESCE(e.codigo_interno, '') AS codinterno,
                   COALESCE(c.codigo_legacy, '9999') AS cliente,
                   COALESCE(c.razon_social, '') AS razon_social,
                   COALESCE(e.tipo_equipo, '') AS tipo,
                   COALESCE(e.marca, 'N/D') AS marca,
                   'N/D' AS nd,
                   COALESCE(c.ciudad, '') AS localidad,
                   COALESCE(e.logo, '') AS logo
            FROM customer_cold_equipment e
            LEFT JOIN customers d ON d.id = e.customer_id
            -- va el cliente PARESA; el que no está en sus rutas se informa como mostrador (9999)
            LEFT JOIN customers c ON c.company_id = e.company_id AND c.codigo_legacy = COALESCE(d.paresa_parclie, '9999')
            WHERE e.company_id = :cid AND e.activo = true
            ORDER BY e.legacy_id NULLS LAST, e.created_at
        """),
        {"cid": company_id},
    )).fetchall()
    rows = [[r.codinterno, r.cliente, r.razon_social, r.tipo, r.marca, r.nd, r.localidad, r.logo] for r in rows_db]
    return {"filename": build_paresa_filename("EquipoFrio_"), "filas": len(rows), "content": format_paresa_txt(rows)}
