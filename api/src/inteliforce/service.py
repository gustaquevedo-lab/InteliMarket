"""Inteliforce service — API movil para la app unificada con SueldOK"""

from api.src.common.money import gs
from sqlalchemy import select, text, update, or_, func
from sqlalchemy.ext.asyncio import AsyncSession
from zoneinfo import ZoneInfo
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal
from math import radians, sin, cos, sqrt, atan2
import os
import logging
import json
import re
import uuid
import bcrypt
import httpx

logger = logging.getLogger(__name__)

from api.src.config import settings

SUELDOK_BASE_URL = settings.sueldok_base_url
SUELDOK_API_KEY = settings.sueldok_api_key
_SUELDOK_CACHE: dict = {"data": None, "timestamp": 0}

from api.src.credit_accounts.models import pedidos_abiertos_sql
from api.src.inteliforce.models import (
    InteliforceServiceKey, InteliforceDevice, InteliforceSyncRecord,
    InteliforceVisit, InteliforceIncident, InteliforceMedia, InteliforceLotExpiry,
)
from api.src.inteliforce.schemas import SyncRecord
from api.src.sales_targets.models import SalesRep
from api.src.auth.jwt import create_access_token


async def get_service_key(db: AsyncSession, api_key: str) -> InteliforceServiceKey | None:
    result = await db.execute(
        select(InteliforceServiceKey).where(
            InteliforceServiceKey.api_key == api_key,
            InteliforceServiceKey.activo == True,
        )
    )
    return result.scalar_one_or_none()


async def exchange_auth(db: AsyncSession, api_key: str, cedula: str) -> dict | None:
    """SueldOK ya autentico al empleado (o esta en medio del SSO) y canjea su
    cedula por un JWT de Intelimarket para que la app pueda pegarle directo a
    la API de pedidos/metas/cliente 360. Nunca se comparte contrasena real."""
    key = await get_service_key(db, api_key)
    if not key:
        return None

    clean_c = re.sub(r'[\.\-\s]', '', cedula.strip())
    result = await db.execute(
        select(SalesRep).where(
            SalesRep.company_id == key.company_id,
            SalesRep.activo == True,
            or_(
                SalesRep.cedula == cedula.strip(),
                func.replace(func.replace(SalesRep.cedula, '.', ''), '-', '') == clean_c,
            ),
        )
    )
    rep = result.scalar_one_or_none()
    if not rep or not rep.user_id:
        return None

    token = create_access_token(
        {
            "sub": str(rep.user_id),
            "id": str(rep.user_id),
            "company_id": str(rep.company_id),
            "tenant_id": str(rep.company_id),
            "rol": rep.rol,
            "sales_rep_id": str(rep.id),
        },
        expires_delta=timedelta(hours=12),
    )
    return {
        "access_token": token,
        "sales_rep_id": rep.id,
        "nombre": rep.nombre,
        "rol": rep.rol,
    }


async def get_rep_by_token_claim(db: AsyncSession, sales_rep_id: str) -> SalesRep | None:
    result = await db.execute(select(SalesRep).where(SalesRep.id == uuid.UUID(sales_rep_id)))
    return result.scalar_one_or_none()


def hoy_paraguay() -> date:
    """El servidor corre en UTC: después de las 21:00 su fecha ya es la de mañana."""
    return datetime.now(ZoneInfo("America/Asuncion")).date()


def visita_uuid(rep: SalesRep, visit_id: str) -> uuid.UUID:
    """Una visita abierta sin señal llega con el código que le puso el celular; siempre da el mismo id (01-26)."""
    try:
        return uuid.UUID(visit_id)
    except ValueError:
        return uuid.uuid5(uuid.NAMESPACE_URL, f"inteliforce_visit:{rep.id}:{visit_id}")


async def _clientes_de_rutas(db: AsyncSession, rep: SalesRep, hoy: date, dow: int | None = None) -> list[dict]:
    """Clientes activos de las rutas del vendedor en orden de visita, con los días (0=domingo) que le toca a cada uno.
    Con `dow`, solo los de ese día."""
    query = text(f"""
        SELECT rc.customer_id,
               COALESCE(c.precio_politica, 0) as politica, c.credito_preventa_habilitado as credito,
               ARRAY(SELECT d FROM generate_series(0, 6) d
                     WHERE (sr.dias_semana IS NULL OR sr.dias_semana::jsonb @> to_jsonb(d))
                       AND (rc.dia_semana IS NULL OR rc.dia_semana = d)) as dias,
               sr.id as route_id, sr.nombre as route_nombre,
               c.razon_social, c.nombre_fantasia, c.ruc, c.ci,
               COALESCE(c.codigo_legacy, c.extra_club_numero) as codigo_interno,
               c.direccion, c.telefono,
               c.latitud::float as latitud, c.longitud::float as longitud,
               COALESCE(ca.limite_credito, c.credito_limite, 0)::float as credito_limite,
               COALESCE(ca.saldo_utilizado, c.credito_usado, 0)::float as credito_usado,
               GREATEST(COALESCE(ca.saldo_disponible, 0) - {pedidos_abiertos_sql('ca')}, 0)::float as saldo_disponible,
               COALESCE(NULLIF(ca.dias_plazo, 0), 15) as dias_plazo,
               COALESCE((
                   SELECT COUNT(*) 
                   FROM accounts_receivable ar 
                   WHERE ar.customer_id = c.id 
                     AND ar.estado IN ('pendiente', 'parcial') 
                     AND ar.fecha_vencimiento < :hoy
               ), 0) as documentos_vencidos,
               COALESCE((
                   SELECT SUM(ar.saldo_pendiente)::float 
                   FROM accounts_receivable ar 
                   WHERE ar.customer_id = c.id 
                     AND ar.estado IN ('pendiente', 'parcial')
               ), 0.0) as deuda_pendiente
        FROM sales_routes sr
        JOIN route_customers rc ON rc.route_id = sr.id
        JOIN customers c ON c.id = rc.customer_id
        LEFT JOIN credit_accounts ca ON ca.customer_id = c.id
        WHERE sr.company_id = :company_id
        AND (sr.user_id = CAST(:user_id AS uuid) OR (sr.user_id IS NULL AND sr.funcionario_codigo = :codigo))
        AND sr.estado = 'activo'
        AND (CAST(:dow AS integer) IS NULL OR (
             (sr.dias_semana IS NULL OR sr.dias_semana::jsonb @> to_jsonb(CAST(:dow AS integer)))
             AND (rc.dia_semana IS NULL OR rc.dia_semana = CAST(:dow AS integer))))
        AND c.activo
        ORDER BY rc.orden_visita, c.razon_social
    """)
    result = await db.execute(query, {"company_id": str(rep.company_id), "user_id": str(rep.user_id) if rep.user_id else None,
                                      "codigo": rep.funcionario_codigo, "dow": dow, "hoy": hoy})
    return [dict(row._mapping) for row in result.fetchall()]


def ordenar_visitas(filas: list[dict], dow: int) -> dict:
    """{cliente: orden de visita} de un día. Un cliente en dos rutas del mismo vendedor y día es una sola visita."""
    orden: dict = {}
    for f in filas:
        if dow in f["dias"]:
            orden.setdefault(f["customer_id"], len(orden) + 1)
    return orden


async def get_routes_today(db: AsyncSession, company_id: str, rep: SalesRep) -> list[dict]:
    # SalesRoute usa 0=Domingo..6=Sabado (comentario en el modelo); date.weekday()
    # de Python es 0=Lunes..6=Domingo, hay que convertir.
    hoy = hoy_paraguay()
    dow = (hoy.weekday() + 1) % 7
    filas = await _clientes_de_rutas(db, rep, hoy, dow)
    orden = ordenar_visitas(filas, dow)
    unicos: dict = {}
    for f in filas:
        unicos.setdefault(f["customer_id"], {**f, "orden_visita": orden[f["customer_id"]]})
    return list(unicos.values())


async def update_customer_location(
    db: AsyncSession,
    company_id: str,
    customer_id: str,
    rep: SalesRep,
    lat: float,
    lng: float,
    motivo: str,
    notas: str | None = None,
    accuracy: float | None = None,
) -> dict:
    """Actualiza las coordenadas GPS del cliente en la base de datos con registro
    de auditoría y justificación requerida por el vendedor en campo."""
    await db.execute(
        text("""
            UPDATE customers
            SET latitud = :lat, longitud = :lng, updated_at = now()
            WHERE id = :id AND company_id = :company_id
        """),
        {"lat": lat, "lng": lng, "id": customer_id, "company_id": company_id},
    )

    audit_id = str(uuid.uuid4())
    record = InteliforceSyncRecord(
        company_id=rep.company_id,
        record_type="location_update",
        convex_id=f"loc_{audit_id[:16]}",
        employee_convex_id=str(rep.id),
        recorded_at=datetime.now(timezone.utc),
        payload={
            "customer_id": customer_id,
            "sales_rep_id": str(rep.id),
            "sales_rep_nombre": rep.nombre,
            "coords": {"lat": lat, "lng": lng, "accuracy": accuracy},
            "motivo": motivo,
            "notas": notas,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    db.add(record)
    await db.commit()

    return {
        "ok": True,
        "customer_id": customer_id,
        "lat": lat,
        "lng": lng,
        "mensaje": "Coordenadas GPS actualizadas y auditadas correctamente.",
    }



async def search_products(
    db: AsyncSession,
    company_id: str,
    rama: str | None,
    search: str,
    limit: int = 30,
    offset: int = 0,
    warehouse_id: str | None = None,
    customer_id: str | None = None,
) -> list[dict]:
    """Catálogo filtrado por la rama del vendedor autenticado.
    Regla 01-02: si hay warehouse_id devuelve disponible = cantidad - cantidad_reservada de ese depósito.
    Regla 01-03: si hay customer_id aplica la política de precios del cliente."""
    if warehouse_id:
        query = text("""
            SELECT p.id, p.sku, p.nombre, p.precio_venta, p.unidad_medida,
                   pl.nombre AS linea_nombre,
                   GREATEST(COALESCE(SUM(st.cantidad - COALESCE(st.cantidad_reservada, 0)), 0), 0) AS stock
            FROM products p
            LEFT JOIN product_lines pl ON pl.id = p.linea_id
            LEFT JOIN stock st ON st.product_id = p.id AND st.warehouse_id = :warehouse_id
            WHERE p.company_id = :company_id AND p.activo = true
            AND (pl.rama IS NULL OR pl.rama = :rama OR pl.rama = 'ambas')
            AND (p.nombre ILIKE :search OR p.sku ILIKE :search)
            GROUP BY p.id, p.sku, p.nombre, p.precio_venta, p.unidad_medida, pl.nombre
            ORDER BY p.nombre ASC
            LIMIT :limit OFFSET :offset
        """)
        params = {
            "company_id": company_id, "rama": rama, "search": f"%{search}%",
            "limit": limit, "offset": offset, "warehouse_id": warehouse_id,
        }
    else:
        query = text("""
            SELECT p.id, p.sku, p.nombre, p.precio_venta, p.unidad_medida,
                   pl.nombre AS linea_nombre,
                   GREATEST(COALESCE(SUM(st.cantidad - COALESCE(st.cantidad_reservada, 0)), 0), 0) AS stock
            FROM products p
            LEFT JOIN product_lines pl ON pl.id = p.linea_id
            LEFT JOIN stock st ON st.product_id = p.id
            WHERE p.company_id = :company_id AND p.activo = true
            AND (pl.rama IS NULL OR pl.rama = :rama OR pl.rama = 'ambas')
            AND (p.nombre ILIKE :search OR p.sku ILIKE :search)
            GROUP BY p.id, p.sku, p.nombre, p.precio_venta, p.unidad_medida, pl.nombre
            ORDER BY p.nombre ASC
            LIMIT :limit OFFSET :offset
        """)
        params = {
            "company_id": company_id, "rama": rama, "search": f"%{search}%",
            "limit": limit, "offset": offset,
        }
    result = await db.execute(query, params)
    rows = [dict(row._mapping) for row in result.fetchall()]
    if customer_id and rows:
        from decimal import Decimal
        from api.src.distribuidora.pricing_policy import resolve_customer_product_prices
        qty_map = {r["id"]: Decimal("1") for r in rows}
        prices = await resolve_customer_product_prices(db, company_id, customer_id, qty_map)
        for r in rows:
            if r["id"] in prices:
                r["precio_venta"] = prices[r["id"]]
    return rows


FICHA_CLIENTE = ("razon_social", "nombre_fantasia", "ruc", "ci", "codigo_interno", "direccion", "telefono", "latitud", "longitud",
                 "credito_limite", "credito_usado", "saldo_disponible", "dias_plazo", "documentos_vencidos", "deuda_pendiente")


async def paquete_offline(db: AsyncSession, rep: SalesRep) -> dict:
    """Todo lo que el celular necesita para tomar pedidos sin señal con los mismos totales que el servidor (01-27):
    productos con IVA, disponible y escala de precios por política; política y precios especiales de sus clientes."""
    from api.src.actividades.service import usadas_por_clientes, vigentes
    from api.src.distribuidora.precios_especiales import porcentajes_de_clientes
    from api.src.distribuidora.pricing_policy import cargar_precios, escala_de_precios

    filas_ruta = await _clientes_de_rutas(db, rep, hoy_paraguay())
    clientes = {f["customer_id"]: f for f in reversed(filas_ruta)}
    visitas = {d: ordenar_visitas(filas_ruta, d) for d in range(7)}
    politicas = sorted({0} | {int(c["politica"]) for c in clientes.values()})

    filas = (await db.execute(text("""
        SELECT p.id, p.sku, p.nombre, p.unidad_medida, pl.nombre AS linea_nombre, COALESCE(p.iva_tasa, 10)::float AS iva_tasa,
               GREATEST(COALESCE(st.disponible, 0), 0)::float AS stock
        FROM products p
        LEFT JOIN product_lines pl ON pl.id = p.linea_id
        LEFT JOIN (SELECT product_id, SUM(cantidad - COALESCE(cantidad_reservada, 0)) AS disponible
                   FROM stock WHERE warehouse_id = :wh GROUP BY product_id) st ON st.product_id = p.id
        WHERE p.company_id = :cid AND p.activo = true AND (pl.rama IS NULL OR pl.rama = :rama OR pl.rama = 'ambas')
        ORDER BY p.nombre"""),
        {"cid": str(rep.company_id), "wh": str(rep.warehouse_id) if rep.warehouse_id else None, "rama": rep.rama})).fetchall()
    ids = [f.id for f in filas]
    precios, tramos, info = await cargar_precios(db, rep.company_id, ids)

    productos = []
    for f in filas:
        costo, pv = info.get(f.id, (None, None))
        escalas = {}
        for pol in politicas:
            e = escala_de_precios(pol, precios.get(f.id, {}), tramos.get(f.id, {}), costo, pv)
            if e:
                escalas[str(pol)] = [[desde, int(precio)] for desde, precio in e]
        if escalas:
            productos.append({
                "id": str(f.id), "sku": f.sku, "nombre": f.nombre, "unidad_medida": f.unidad_medida,
                "linea_nombre": f.linea_nombre, "iva_tasa": f.iva_tasa, "stock": f.stock, "escalas": escalas,
            })
    habituales = await suele_llevar(db, rep.company_id, list(clientes), ids, hoy_paraguay())
    actividades = await vigentes(db, rep.company_id, hoy=hoy_paraguay())
    usadas = await usadas_por_clientes(db, rep.company_id, list(clientes), actividades, hoy_paraguay())
    especiales = await porcentajes_de_clientes(db, rep.company_id, list(clientes), ids) if clientes else {}
    return {
        "generado": datetime.now(timezone.utc).isoformat(),
        "productos": productos,
        "clientes": {str(cid): {
            "politica": int(c["politica"]), "credito": bool(c["credito"]), "especiales": especiales.get(str(cid), {}),
            "ficha": {k: c[k] for k in FICHA_CLIENTE},
            "actividades": usadas.get(str(cid), []),
            "habituales": habituales.get(str(cid), []),
            "visitas": {str(d): v[cid] for d, v in visitas.items() if cid in v},
        } for cid, c in clientes.items()},
        "actividades": actividades,
        "motivos_no_venta": await get_motivos_no_venta(db, rep.company_id),
    }


async def get_targets_breakdown(db: AsyncSession, rep, periodo_inicio: date, periodo_fin: date) -> list[dict]:
    """Una fila por cada componente/linea de meta del periodo — el dueño pidio
    especificamente ver el detalle completo, no solo un total agregado."""
    from api.src.sales_targets.service import get_rep_progress
    from api.src.sales_targets.models import SalesTarget
    from sqlalchemy import select as sa_select

    result = await db.execute(
        sa_select(SalesTarget).where(
            SalesTarget.sales_rep_id == rep.id,
            SalesTarget.periodo_inicio == periodo_inicio,
            SalesTarget.periodo_fin == periodo_fin,
            SalesTarget.product_line_id.isnot(None),
        )
    )
    target_rows = result.scalars().all()

    breakdown = []
    for t in target_rows:
        from api.src.sales_targets.models import ProductLine
        line_result = await db.execute(sa_select(ProductLine).where(ProductLine.id == t.product_line_id))
        line = line_result.scalar_one_or_none()
        progress = await get_rep_progress(db, rep, periodo_inicio, periodo_fin, product_line_id=str(t.product_line_id))
        breakdown.append({
            "product_line_id": t.product_line_id,
            "nombre": line.nombre if line else "—",
            "meta_gs": progress["meta_gs"], "venta_gs": progress["venta_gs"], "pct_gs": progress["pct_gs"],
            "meta_unidades": progress["meta_unidades"], "unidades": progress["unidades"],
            "pct_unidades": progress["pct_unidades"], "cumplido": progress["cumplido"],
        })
    return breakdown


async def get_top_products(db: AsyncSession, company_id: str, customer_id: str, limit: int = 8) -> list[dict]:
    # Optimizado: acotar a los últimos 180 días con fallback a histórico si no hay compras recientes
    query = text("""
        SELECT si.product_id, p.nombre, p.sku, SUM((CASE WHEN si.total < 0 OR s.tipo_comprobante = 'notacredito' THEN -si.cantidad ELSE si.cantidad END)) AS cantidad_total, MAX(s.fecha)::date AS ultima_compra
        FROM sale_items si
        JOIN sales s ON s.id = si.sale_id
        JOIN products p ON p.id = si.product_id
        WHERE s.customer_id = :customer_id AND s.company_id = :company_id AND s.estado NOT IN ('anulado', 'cancelado')
          AND s.fecha > now() - interval '180 days'
        GROUP BY si.product_id, p.nombre, p.sku
        ORDER BY cantidad_total DESC
        LIMIT :limit
    """)
    result = await db.execute(query, {"customer_id": customer_id, "company_id": company_id, "limit": limit})
    rows = result.fetchall()
    if not rows:
        query_all = text("""
            SELECT si.product_id, p.nombre, p.sku, SUM((CASE WHEN si.total < 0 OR s.tipo_comprobante = 'notacredito' THEN -si.cantidad ELSE si.cantidad END)) AS cantidad_total, MAX(s.fecha)::date AS ultima_compra
            FROM sale_items si
            JOIN sales s ON s.id = si.sale_id
            JOIN products p ON p.id = si.product_id
            WHERE s.customer_id = :customer_id AND s.company_id = :company_id AND s.estado NOT IN ('anulado', 'cancelado')
            GROUP BY si.product_id, p.nombre, p.sku
            ORDER BY cantidad_total DESC
            LIMIT :limit
        """)
        result = await db.execute(query_all, {"customer_id": customer_id, "company_id": company_id, "limit": limit})
        rows = result.fetchall()
    return [dict(row._mapping) for row in rows]


async def suele_llevar(
    db: AsyncSession, company_id, customer_ids: list, product_ids: list, hoy: date, limite: int = 20,
) -> dict[str, list[dict]]:
    """{cliente: productos que lleva casi siempre}, con su cantidad habitual, lo más habitual primero.

    `veces` de `compras` son los días en que lo llevó en 180 días. Entra si aparece en una de cada cuatro compras y la
    última es de hace 60 días o menos; el +2 frena a los clientes con muy pocas compras. Medido contra ventas reales
    acierta 39 % en diciembre y 42 % en Semana Santa; época del año, promociones y clientes parecidos no lo mejoraban."""
    if not customer_ids or not product_ids:
        return {}
    filas = (await db.execute(text("""
        WITH dia AS (
            SELECT s.customer_id, si.product_id, (s.fecha AT TIME ZONE 'America/Asuncion')::date AS d, SUM(si.cantidad) AS q
            FROM sales s JOIN sale_items si ON si.sale_id = s.id
            WHERE s.company_id = :cid AND s.customer_id = ANY(:clientes) AND s.estado NOT IN ('anulado', 'cancelado')
              AND s.fecha >= CAST(:hoy AS date) - 180 AND si.precio_unitario > 0 AND si.total >= 0 AND s.tipo_comprobante IS DISTINCT FROM 'notacredito' AND si.product_id = ANY(:productos)
            GROUP BY 1, 2, 3),
        compras AS (SELECT customer_id, COUNT(DISTINCT d) AS compras FROM dia WHERE d < CAST(:hoy AS date) GROUP BY 1),
        habito AS (
            SELECT customer_id, product_id, percentile_disc(0.5) WITHIN GROUP (ORDER BY q)::float AS cantidad,
                   COUNT(*) AS veces, CAST(:hoy AS date) - MAX(d) AS dias
            FROM dia WHERE d < CAST(:hoy AS date) GROUP BY 1, 2 HAVING COUNT(*) >= 2),
        orden AS (
            SELECT h.*, c.compras, ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY veces DESC, dias, product_id) AS n
            FROM habito h JOIN compras c USING (customer_id) WHERE dias <= 60 AND veces >= 0.25 * (compras + 2))
        SELECT customer_id, product_id, cantidad, veces, compras, dias FROM orden WHERE n <= :limite ORDER BY customer_id, n"""),
        {"cid": str(company_id), "clientes": [str(c) for c in customer_ids], "productos": [str(p) for p in product_ids],
         "hoy": hoy, "limite": limite})).fetchall()
    out: dict[str, list[dict]] = {}
    for f in filas:
        out.setdefault(str(f.customer_id), []).append({
            "product_id": str(f.product_id), "cantidad": f.cantidad, "veces": f.veces, "compras": f.compras,
            "hace_dias": f.dias})
    return out


async def get_customer_360(db: AsyncSession, company_id: str, customer_id: str) -> dict | None:
    # 1. Datos consolidados de cliente, crédito, cuentas por cobrar y cheques en una sola pasada
    cust_query = text(f"""
        SELECT c.*,
               ca.limite_credito, ca.saldo_utilizado, GREATEST(ca.saldo_disponible - {pedidos_abiertos_sql('ca')}, 0) as saldo_disponible, ca.dias_plazo,
               COALESCE(ar.pendiente, 0) as ar_pendiente,
               COALESCE(ar.vencidos, 0) as ar_vencidos,
               COALESCE(ch.cartera, 0) as checks_cartera,
               COALESCE(ch.rechazados, 0) as checks_rechazados,
               COALESCE(ch.pagares, 0) as pagares
        FROM customers c
        LEFT JOIN credit_accounts ca ON ca.customer_id = c.id
        LEFT JOIN (
            SELECT customer_id,
                   SUM(saldo_pendiente) as pendiente,
                   COUNT(CASE WHEN fecha_vencimiento < CURRENT_DATE THEN 1 END) as vencidos
            FROM accounts_receivable
            WHERE customer_id = :id AND estado IN ('pendiente', 'parcial')
            GROUP BY customer_id
        ) ar ON ar.customer_id = c.id
        LEFT JOIN (
            SELECT customer_id,
                   SUM(CASE WHEN tipo = 'cheque' AND estado IN ('cartera', 'depositado') AND COALESCE(es_diferido, true) = true THEN monto - COALESCE(monto_cobrado, 0) ELSE 0 END) as cartera,
                   SUM(CASE WHEN tipo = 'cheque' AND estado = 'rechazado' THEN monto - COALESCE(monto_cobrado, 0) ELSE 0 END) as rechazados,
                   SUM(CASE WHEN tipo = 'pagare' AND estado IN ('cartera', 'depositado', 'pendiente') THEN monto - COALESCE(monto_cobrado, 0) ELSE 0 END) as pagares
            FROM checks
            WHERE customer_id = :id
            GROUP BY customer_id
        ) ch ON ch.customer_id = c.id
        WHERE c.id = :id AND c.company_id = :company_id
    """)
    cust_result = await db.execute(cust_query, {"id": customer_id, "company_id": company_id})
    row = cust_result.fetchone()
    if not row:
        return None
    c_data = dict(row._mapping)

    # 2. Facturas pendientes detalladas (máximo 15 más urgentes para no demorar la red)
    invoices_result = await db.execute(
        text("""
            SELECT id, numero_documento, fecha_emision::text as fecha_emision,
                   fecha_vencimiento::text as fecha_vencimiento,
                   monto_original, saldo_pendiente,
                   GREATEST(0, (CURRENT_DATE - fecha_vencimiento)::int) as dias_mora,
                   (fecha_vencimiento < CURRENT_DATE) as vencido
            FROM accounts_receivable
            WHERE customer_id = :id AND estado IN ('pendiente', 'parcial')
            ORDER BY fecha_vencimiento ASC
            LIMIT 15
        """),
        {"id": customer_id},
    )
    facturas_pendientes = [
        {
            "id": str(r.id),
            "numero": r.numero_documento or "S/N",
            "fecha_emision": str(r.fecha_emision) if r.fecha_emision else None,
            "fecha_vencimiento": str(r.fecha_vencimiento) if r.fecha_vencimiento else None,
            "monto_total": float(r.monto_original or 0),
            "saldo_pendiente": float(r.saldo_pendiente or 0),
            "dias_atraso": int(r.dias_mora or 0),
            "vencido": bool(r.vencido),
        }
        for r in invoices_result.fetchall()
    ]

    # 3. Ventas recientes
    sales_result = await db.execute(
        text("""
            SELECT numero, fecha, total, estado FROM sales
            WHERE customer_id = :id AND company_id = :company_id
            ORDER BY fecha DESC LIMIT 5
        """),
        {"id": customer_id, "company_id": company_id},
    )
    ultimas = [dict(r._mapping) for r in sales_result.fetchall()]

    # 4. Top productos
    top_productos = await get_top_products(db, company_id, customer_id)

    vencidos_count = int(c_data.get("ar_vencidos") or 0)
    saldo_disp = float(c_data.get("saldo_disponible") or 0)
    cred_lim = float(c_data.get("limite_credito") or c_data.get("credito_limite") or 0)

    estado_credito = "normal"
    if vencidos_count > 0:
        estado_credito = "moroso"
    elif saldo_disp <= 0 and cred_lim > 0:
        estado_credito = "bloqueado"

    ch_cartera = float(c_data.get("checks_cartera") or 0)
    ch_rechazados = float(c_data.get("checks_rechazados") or 0)
    pagares_monto = float(c_data.get("pagares") or 0)
    ar_pend = float(c_data.get("ar_pendiente") or 0)
    deuda_total_consolidada = ar_pend + ch_cartera + ch_rechazados + pagares_monto

    # 5. Avisos para la visita: reglas fijas sobre deuda, crédito y días sin comprar
    dias_sin_compra = None
    if ultimas and ultimas[0].get("fecha"):
        ultima_fecha = ultimas[0]["fecha"]
        if isinstance(ultima_fecha, datetime):
            dias_sin_compra = (datetime.now(timezone.utc) - ultima_fecha).days
        elif isinstance(ultima_fecha, date):
            dias_sin_compra = (hoy_paraguay() - ultima_fecha).days

    avisos = []
    if vencidos_count > 0:
        avisos.append(f"Tiene {vencidos_count} documento{'s' if vencidos_count > 1 else ''} vencido{'s' if vencidos_count > 1 else ''}: gestioná el cobro.")
    if ch_rechazados > 0:
        avisos.append("Tiene cheques rechazados sin canjear.")
    if dias_sin_compra is not None and dias_sin_compra > 25:
        avisos.append(f"No compra hace {dias_sin_compra} días.")

    return {
        "customer_id": c_data["id"],
        "razon_social": c_data["razon_social"],
        "nombre_fantasia": c_data.get("nombre_fantasia"),
        "ruc": c_data.get("ruc"),
        "ci": c_data.get("ci"),
        "codigo_interno": c_data.get("codigo_legacy") or c_data.get("extra_club_numero") or None,
        "direccion": c_data.get("direccion"),
        "telefono": c_data.get("telefono"),
        "email": c_data.get("email"),
        "latitud": float(c_data["latitud"]) if c_data.get("latitud") is not None else None,
        "longitud": float(c_data["longitud"]) if c_data.get("longitud") is not None else None,
        "credito_limite": cred_lim,
        "credito_usado": float(c_data.get("saldo_utilizado") or c_data.get("credito_usado") or 0),
        "saldo_disponible": saldo_disp,
        "dias_plazo": c_data.get("dias_plazo"),
        "cuentas_por_cobrar_pendiente": ar_pend,
        "documentos_vencidos": vencidos_count,
        "cheques_en_cartera": ch_cartera,
        "cheques_rechazados": ch_rechazados,
        "pagares": pagares_monto,
        "deuda_total_consolidada": deuda_total_consolidada,
        "estado_credito": estado_credito,
        "facturas_pendientes": facturas_pendientes,
        "ultimas_compras": ultimas,
        "top_productos": top_productos,
        "avisos": avisos,
        "dias_sin_compra": dias_sin_compra,
    }


# ── Asistencia y Jornada (SueldOK Integration) ──────────────────────────────

async def fetch_sueldok_team_overview() -> dict:
    """Consulta la API de SueldOK con caché ligero en memoria para no saturar la red."""
    global _SUELDOK_CACHE
    import time
    now = time.time()
    if _SUELDOK_CACHE.get("data") and (now - _SUELDOK_CACHE.get("timestamp", 0)) < 15:
        return _SUELDOK_CACHE["data"]

    url = f"{SUELDOK_BASE_URL.rstrip('/')}/http/api/intelimarket/overview?apiKey={SUELDOK_API_KEY}"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            res = await client.get(url, headers={"User-Agent": "Inteliforce/1.0", "Accept": "application/json"})
            if res.status_code == 200:
                data = res.json()
                _SUELDOK_CACHE = {"data": data, "timestamp": now}
                return data
            else:
                logger.warning(f"SueldOK overview returned status {res.status_code}")
    except Exception as e:
        logger.warning(f"Error connecting to SueldOK overview: {e}")
        if _SUELDOK_CACHE.get("data"):
            return _SUELDOK_CACHE["data"]
    return _SUELDOK_CACHE.get("data") or {}


async def record_attendance_punch(
    db: AsyncSession,
    rep: SalesRep,
    tipo: str,
    lat: float | None = None,
    lng: float | None = None,
    accuracy: float | None = None,
    foto_url: str | None = None,
    notas: str | None = None,
    battery_level: float | None = None,
    offline_at: datetime | None = None,
    client_op_id: str | None = None,
) -> dict:
    punch_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"inteliforce_punch:{rep.id}:{client_op_id}") if client_op_id else uuid.uuid4())
    now = offline_at or datetime.now(timezone.utc)

    estado_map = {
        "entrada": "en_jornada",
        "salida": "jornada_cerrada",
        "almuerzo_inicio": "en_pausa",
        "almuerzo_fin": "en_jornada",
    }
    estado_jornada = estado_map.get(tipo, "en_jornada")

    payload = {
        "punch_id": punch_id,
        "tipo": tipo,
        "recorded_at": now.isoformat(),
        "sales_rep_id": str(rep.id),
        "sales_rep_nombre": rep.nombre,
        "cedula": rep.cedula,
        "coords": {"lat": lat, "lng": lng, "accuracy": accuracy} if lat is not None else None,
        "foto_url": foto_url,
        "notas": notas,
        "batteryLevel": battery_level,
        "estado_jornada": estado_jornada,
    }

    convex_id = f"att_{punch_id[:16]}"
    ya = (await db.execute(select(InteliforceSyncRecord.id).where(
        InteliforceSyncRecord.company_id == rep.company_id, InteliforceSyncRecord.convex_id == convex_id,
    ))).first() if client_op_id else None
    if not ya:
        db.add(InteliforceSyncRecord(
            company_id=rep.company_id,
            record_type="attendance",
            convex_id=convex_id,
            employee_convex_id=str(rep.id),
            recorded_at=now,
            payload=payload,
        ))
        await db.commit()

    # Formato hora local Paraguay (UTC-3)
    hora_str = now.astimezone(ZoneInfo("America/Asuncion")).strftime("%H:%M")
    mensajes = {
        "entrada": f"¡Entrada registrada a las {hora_str} hs! Buen inicio de jornada.",
        "salida": f"Salida registrada a las {hora_str} hs. ¡Excelente labor hoy!",
        "almuerzo_inicio": "Pausa de almuerzo iniciada.",
        "almuerzo_fin": "Pausa finalizada. Reanudando jornada de ventas.",
    }

    return {
        "ok": True,
        "punch_id": punch_id,
        "tipo": tipo,
        "recorded_at": now.isoformat(),
        "estado_jornada": estado_jornada,
        "mensaje": mensajes.get(tipo, "Marcación registrada correctamente"),
    }


def minutos_trabajados(marcaciones: list[tuple[datetime, str]], ahora: datetime) -> int:
    """Suma los tramos trabajados: corta en la pausa y en la salida."""
    desde, total = None, timedelta()
    for cuando, tipo in marcaciones:
        if tipo in ("entrada", "almuerzo_fin"):
            desde = desde or cuando
        elif desde:
            total += cuando - desde
            desde = None
    if desde:
        total += max(ahora - desde, timedelta())
    return int(total.total_seconds() // 60)


async def get_attendance_today(db: AsyncSession, rep: SalesRep) -> dict:
    today_start = datetime.now(ZoneInfo("America/Asuncion")).replace(hour=0, minute=0, second=0, microsecond=0)

    result = await db.execute(
        text("""
            SELECT id, recorded_at, payload
            FROM inteliforce_sync_records
            WHERE company_id = :cid
              AND record_type = 'attendance'
              AND employee_convex_id = :rep_id
              AND recorded_at >= :today_start
            ORDER BY recorded_at ASC
        """),
        {"cid": rep.company_id, "rep_id": str(rep.id), "today_start": today_start},
    )
    rows = result.fetchall()
    marcaciones = []
    hora_entrada = None
    hora_salida = None
    estado_jornada = "sin_marcar"

    for r in rows:
        p = r.payload or {}
        tipo = p.get("tipo")
        hora_py = r.recorded_at.astimezone(ZoneInfo("America/Asuncion")).strftime("%H:%M") if r.recorded_at else ""
        marcaciones.append({
            "id": str(r.id),
            "tipo": tipo,
            "hora": hora_py,
            "recorded_at": r.recorded_at.isoformat() if r.recorded_at else "",
            "coords": p.get("coords"),
            "foto_url": p.get("foto_url"),
            "notas": p.get("notas"),
        })
        if tipo == "entrada" and not hora_entrada:
            hora_entrada = hora_py
            estado_jornada = "en_jornada"
        elif tipo == "almuerzo_inicio":
            estado_jornada = "en_pausa"
        elif tipo == "almuerzo_fin":
            estado_jornada = "en_jornada"
        elif tipo == "salida":
            hora_salida = hora_py
            estado_jornada = "jornada_cerrada"

    sueldok_data = await fetch_sueldok_team_overview()
    employees = sueldok_data.get("employees", [])

    colaborador_sueldok = None
    for emp in employees:
        ci_str = str(emp.get("ci") or "").strip().replace(".", "").replace("-", "")
        rep_ci = str(rep.cedula or "").strip().replace(".", "").replace("-", "")
        if ci_str and ci_str == rep_ci:
            colaborador_sueldok = emp
            break

    if colaborador_sueldok and not hora_entrada:
        if colaborador_sueldok.get("entrada") and colaborador_sueldok.get("entrada") != "—":
            hora_entrada = colaborador_sueldok.get("entrada")
            estado_jornada = "en_jornada"

    minutos = minutos_trabajados([(r.recorded_at, (r.payload or {}).get("tipo")) for r in rows], datetime.now(timezone.utc))

    colaborador_info = {
        "nombre": rep.nombre,
        "cedula": rep.cedula,
        "cargo": colaborador_sueldok.get("cargo") if colaborador_sueldok else (rep.rol.upper() if rep.rol else "VENDEDOR"),
        "departamento": colaborador_sueldok.get("depto") if colaborador_sueldok else (rep.rama.upper() if rep.rama else ""),
        "empresa": colaborador_sueldok.get("empresa") if colaborador_sueldok else "",
        "salario": colaborador_sueldok.get("salario") if colaborador_sueldok else 0,
        # Solo dice que la cédula figura en SueldOK: las marcaciones se guardan acá, no se envían.
        "sueldok_sync": colaborador_sueldok is not None,
    }

    return {
        "estado_jornada": estado_jornada,
        "hora_entrada": hora_entrada,
        "hora_salida": hora_salida,
        "minutos_trabajados": minutos,
        "marcaciones": marcaciones,
        "colaborador": colaborador_info,
        "metricas_empresa": sueldok_data.get("metrics") or {},
    }


async def get_team_attendance(db: AsyncSession, rep: SalesRep) -> dict:
    sueldok_data = await fetch_sueldok_team_overview()
    employees = sueldok_data.get("employees", [])
    today_attendance = sueldok_data.get("todayAttendance", [])
    metrics = sueldok_data.get("metrics", {})
    company = sueldok_data.get("company", {})

    att_map = {att.get("employeeId"): att for att in today_attendance if isinstance(att, dict)}

    team_list = []
    for emp in employees:
        emp_id = emp.get("id")
        att = att_map.get(emp_id)
        team_list.append({
            "id": emp_id,
            "nombre": emp.get("nombre"),
            "ci": emp.get("ci"),
            "cargo": emp.get("cargo"),
            "depto": emp.get("depto"),
            "estado": emp.get("estado"),
            "hoy": emp.get("hoy"),
            "entrada": att.get("horaEntrada") if att else emp.get("entrada"),
            "salida": att.get("horaSalida") if att else None,
            "status": att.get("status") if att else ("Present" if emp.get("hoy") == "presente" else "Absent"),
            "checkInPhotoUrl": att.get("checkInPhotoUrl") if att else None,
            "checkOutPhotoUrl": att.get("checkOutPhotoUrl") if att else None,
        })

    return {
        "colaboradores": team_list,
        "metricas": metrics,
        "empresa": company,
    }


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Distancia en metros entre dos coordenadas (fórmula haversine)."""
    R = 6_371_000
    φ1, φ2 = radians(lat1), radians(lat2)
    dφ = radians(lat2 - lat1)
    dλ = radians(lng2 - lng1)
    a = sin(dφ / 2) ** 2 + cos(φ1) * cos(φ2) * sin(dλ / 2) ** 2
    return R * 2 * atan2(sqrt(a), sqrt(1 - a))


# ── Auth directa (PIN) ────────────────────────────────────────────────────────

async def set_pin(db: AsyncSession, api_key: str, cedula: str, pin: str) -> bool:
    """Bootstrap: usa la service key para autorizar el seteo inicial del PIN.
    La app llama esto una sola vez cuando el supervisor le entrega el dispositivo."""
    key = await get_service_key(db, api_key)
    if not key:
        return False
    clean_c = re.sub(r'[\.\-\s]', '', cedula.strip())
    result = await db.execute(
        select(SalesRep).where(
            SalesRep.company_id == key.company_id,
            SalesRep.activo == True,
            or_(
                SalesRep.cedula == cedula.strip(),
                func.replace(func.replace(SalesRep.cedula, '.', ''), '-', '') == clean_c,
            ),
        )
    )
    rep = result.scalar_one_or_none()
    if not rep:
        return False
    pin_hash = bcrypt.hashpw(pin.encode(), bcrypt.gensalt()).decode()
    await db.execute(
        text("UPDATE sales_reps SET pin_hash = :h WHERE id = :id"),
        {"h": pin_hash, "id": str(rep.id)},
    )
    await db.commit()
    return True


async def direct_login(db: AsyncSession, company_id: str, cedula: str, pin: str) -> dict | None:
    """Login directo desde la app Inteliforce sin intermediario SueldOK."""
    clean_c = re.sub(r'[\.\-\s]', '', cedula.strip())
    result = await db.execute(
        select(SalesRep).where(
            SalesRep.company_id == uuid.UUID(company_id),
            SalesRep.activo == True,
            or_(
                SalesRep.cedula == cedula.strip(),
                func.replace(func.replace(SalesRep.cedula, '.', ''), '-', '') == clean_c,
            ),
        )
    )
    rep = result.scalar_one_or_none()
    if not rep:
        return None
    pin_hash_row = await db.execute(
        text("SELECT pin_hash FROM sales_reps WHERE id = :id"), {"id": str(rep.id)}
    )
    row = pin_hash_row.fetchone()
    if not row or not row.pin_hash:
        return None
    if not bcrypt.checkpw(pin.encode(), row.pin_hash.encode()):
        return None
    token = create_access_token(
        {
            "sub": str(rep.user_id or rep.id),
            "id": str(rep.user_id or rep.id),
            "company_id": str(rep.company_id),
            "tenant_id": str(rep.company_id),
            "rol": rep.rol,
            "sales_rep_id": str(rep.id),
        },
        expires_delta=timedelta(hours=12),
    )
    return {"access_token": token, "sales_rep_id": rep.id, "nombre": rep.nombre, "rol": rep.rol}


# ── Dispositivos FCM ──────────────────────────────────────────────────────────

async def register_device(db: AsyncSession, rep: SalesRep, fcm_token: str, platform: str, app_version: str | None) -> None:
    existing = await db.execute(
        select(InteliforceDevice).where(
            InteliforceDevice.sales_rep_id == rep.id,
            InteliforceDevice.fcm_token == fcm_token,
        )
    )
    device = existing.scalar_one_or_none()
    if device:
        device.activo = True
        device.last_seen = datetime.now(timezone.utc)
        if app_version:
            device.app_version = app_version
    else:
        db.add(InteliforceDevice(
            sales_rep_id=rep.id,
            company_id=rep.company_id,
            fcm_token=fcm_token,
            platform=platform,
            app_version=app_version,
        ))
    await db.commit()


# ── Visitas ───────────────────────────────────────────────────────────────────

async def _get_poi_range(db: AsyncSession, customer_id: str) -> float:
    """Rango en metros configurado para el POI. Default 150m si no hay config."""
    r = await db.execute(
        text("SELECT inteliforce_rango_m FROM customers WHERE id = :id"),
        {"id": customer_id},
    )
    row = r.fetchone()
    if row and row.inteliforce_rango_m:
        return float(row.inteliforce_rango_m)
    return 150.0


async def _get_customer_coords(db: AsyncSession, customer_id: str) -> tuple[float, float] | None:
    r = await db.execute(
        text("SELECT latitud, longitud FROM customers WHERE id = :id"),
        {"id": customer_id},
    )
    row = r.fetchone()
    if row and row.latitud is not None and row.longitud is not None:
        return float(row.latitud), float(row.longitud)
    return None


PRECISION_PARA_UBICAR_M = 100


async def ubicar_pedido(db: AsyncSession, company_id, customer_id, lat: float | None, lng: float | None, accuracy: float | None) -> int | None:
    """Regla 01-24: metros entre el pedido y el cliente; solo informa. El cliente sin ubicación toma la del pedido, como en el legacy."""
    if lat is None or lng is None:
        return None
    coords = await _get_customer_coords(db, str(customer_id))
    if coords:
        return round(_haversine_m(lat, lng, *coords))
    if (accuracy or 0) <= PRECISION_PARA_UBICAR_M:
        await db.execute(
            text("UPDATE customers SET latitud = :lat, longitud = :lng, updated_at = now() WHERE id = :id AND company_id = :cid"),
            {"lat": lat, "lng": lng, "id": str(customer_id), "cid": str(company_id)})
    return None


async def checkin(
    db: AsyncSession, company_id: str, rep: SalesRep,
    customer_id: str, lat: float | None, lng: float | None, accuracy: float | None,
    offline_at: datetime | None = None,
    client_op_id: str | None = None,
    fuera_de_rango: bool = False,
) -> dict:
    visit_id = visita_uuid(rep, client_op_id) if client_op_id else uuid.uuid4()
    if client_op_id and await db.get(InteliforceVisit, visit_id):
        return {"ok": True, "visit_id": str(visit_id)}
    sin_gps = lat is None or lng is None
    nota = "Llegada sin GPS" if sin_gps else None
    coords = None if sin_gps else await _get_customer_coords(db, customer_id)
    if coords:
        rango = await _get_poi_range(db, customer_id)
        distancia = _haversine_m(lat, lng, coords[0], coords[1])
        umbral = rango + max(accuracy or 0, 0)
        if distancia > umbral and fuera_de_rango:
            nota = f"Llegada fuera de rango: {round(distancia)} m del cliente (límite {round(umbral)} m)"
        elif distancia > umbral:
            return {
                "ok": False,
                "error": "fuera_de_rango",
                "distancia_m": round(distancia, 1),
                "umbral_m": round(umbral, 1),
                "rango_poi_m": rango,
                "accuracy_m": accuracy,
            }

    visit = InteliforceVisit(
        id=visit_id,
        notas=nota,
        company_id=uuid.UUID(company_id),
        sales_rep_id=rep.id,
        customer_id=uuid.UUID(customer_id),
        rol=rep.rol,
        checkin_lat=lat,
        checkin_lng=lng,
        checkin_accuracy=accuracy,
        checkin_at=offline_at or datetime.now(timezone.utc),
    )
    db.add(visit)
    await db.commit()
    await db.refresh(visit)
    return {"ok": True, "visit_id": str(visit.id)}


async def get_motivos_no_venta(db: AsyncSession, company_id) -> list[dict]:
    """Catálogo por empresa (companies.config.motivos_no_venta). Sin catálogo no se exige motivo."""
    r = await db.execute(
        text("SELECT config->'motivos_no_venta' FROM companies WHERE id = :id"), {"id": str(company_id)},
    )
    return r.scalar_one_or_none() or []


def resolver_motivo(catalogo: list[dict], codigo: int | None, notas: str | None) -> dict:
    """El motivo llega por código; la app ya instalada solo manda notas, así que
    también vale escribir allí el número o el nombre del motivo."""
    escrito = (notas or "").strip().lower()
    for m in catalogo:
        if codigo is not None:
            if int(m["codigo"]) == codigo:
                return m
        elif escrito in (str(m["codigo"]), m["concepto"].lower()):
            return m
    opciones = ", ".join(f"{m['codigo']} {m['concepto']}" for m in catalogo)
    raise ValueError(f"Falta el motivo de no venta. Elija uno o escriba su número en las notas: {opciones}.")


_RUTA_DEL_DIA = """
    ruta AS (
        SELECT sales_rep_id AS rid, customer_ids AS clientes FROM inteliforce_route_days WHERE company_id = :cid AND fecha = :f
        UNION ALL
        SELECT r.id, array_agg(DISTINCT rc.customer_id)
        FROM sales_reps r
        JOIN sales_routes sr ON sr.company_id = r.company_id AND sr.estado = 'activo'
             AND (sr.user_id = r.user_id OR (sr.user_id IS NULL AND sr.funcionario_codigo = r.funcionario_codigo))
             AND (sr.dias_semana IS NULL OR sr.dias_semana::jsonb @> to_jsonb(CAST(:dow AS integer)))
        JOIN route_customers rc ON rc.route_id = sr.id AND (rc.dia_semana IS NULL OR rc.dia_semana = CAST(:dow AS integer))
        JOIN customers c ON c.id = rc.customer_id AND c.activo
        WHERE r.company_id = :cid AND r.activo
          AND NOT EXISTS (SELECT 1 FROM inteliforce_route_days d WHERE d.sales_rep_id = r.id AND d.fecha = :f)
        GROUP BY 1
    ), atendido AS (
        SELECT rid, cliente, bool_or(pedido) AS pedido FROM (
            SELECT sales_rep_id AS rid, customer_id AS cliente, false AS pedido FROM inteliforce_visits
            WHERE company_id = :cid AND (checkin_at AT TIME ZONE 'America/Asuncion')::date = :f
            UNION ALL
            SELECT r.id, o.customer_id, true FROM sales_orders o
            JOIN sales_reps r ON r.company_id = o.company_id AND r.funcionario_codigo = o.vendedor_codigo
            WHERE o.company_id = :cid AND o.origen IN ('inteliforce', 'app_movil') AND o.estado <> 'cancelado' AND o.customer_id IS NOT NULL
              AND (o.fecha AT TIME ZONE 'America/Asuncion')::date = :f
        ) t GROUP BY 1, 2
    )"""


def _dow(fecha: date) -> int:
    return (fecha.weekday() + 1) % 7  # las rutas usan 0=domingo


async def guardar_ruta_del_dia(db: AsyncSession, company_id, fecha: date) -> int:
    """Regla 01-23: deja fijo a quién le tocaba visita ese día; después la ruta puede cambiar."""
    r = await db.execute(text(f"""
        WITH {_RUTA_DEL_DIA}
        INSERT INTO inteliforce_route_days (sales_rep_id, fecha, company_id, customer_ids)
        SELECT rid, :f, :cid, clientes FROM ruta ON CONFLICT DO NOTHING"""), {"cid": str(company_id), "f": fecha, "dow": _dow(fecha)})
    return r.rowcount


async def reporte_diario_clientes(db: AsyncSession, company_id: str, sales_rep_id: uuid.UUID, fecha: date) -> list[dict]:
    """Regla 01-25: cliente por cliente, qué pasó ese día con un vendedor: pedido, visita sin pedido o no visitado."""
    r = await db.execute(text(f"""
        WITH {_RUTA_DEL_DIA}, p AS (
            SELECT o.customer_id, SUM(o.total) AS total, MIN(o.fecha) AS hora, MAX(o.distancia_m) AS distancia_m, bool_or(o.latitud IS NOT NULL) AS con_gps
            FROM sales_orders o JOIN sales_reps r ON r.company_id = o.company_id AND r.funcionario_codigo = o.vendedor_codigo
            WHERE o.company_id = :cid AND r.id = :rid AND o.origen IN ('inteliforce', 'app_movil') AND o.estado <> 'cancelado'
              AND (o.fecha AT TIME ZONE 'America/Asuncion')::date = :f GROUP BY 1
        ), v AS (
            SELECT customer_id, MIN(checkin_at) AS entrada, MAX(checkout_at) AS salida, MAX(motivo_no_venta) AS motivo
            FROM inteliforce_visits WHERE company_id = :cid AND sales_rep_id = :rid
              AND (checkin_at AT TIME ZONE 'America/Asuncion')::date = :f GROUP BY 1
        ), todos AS (
            SELECT unnest(clientes) AS cliente, true AS en_ruta FROM ruta WHERE rid = :rid
            UNION ALL SELECT cliente, false FROM atendido WHERE rid = :rid
        )
        SELECT c.codigo_legacy AS codigo, c.razon_social AS cliente, bool_or(t.en_ruta) AS en_ruta,
               CASE WHEN p.customer_id IS NOT NULL THEN 'pedido' WHEN v.customer_id IS NOT NULL THEN 'sin_pedido' ELSE 'no_visitado' END AS estado,
               COALESCE(p.total, 0)::float AS total_gs, COALESCE(v.entrada, p.hora) AS entrada, v.salida, v.motivo, p.distancia_m, COALESCE(p.con_gps, false) AS con_gps
        FROM todos t JOIN customers c ON c.id = t.cliente LEFT JOIN p ON p.customer_id = c.id LEFT JOIN v ON v.customer_id = c.id
        GROUP BY c.id, p.customer_id, p.total, p.hora, p.distancia_m, p.con_gps, v.customer_id, v.entrada, v.salida, v.motivo
        ORDER BY COALESCE(v.entrada, p.hora) NULLS LAST, c.razon_social"""),
        {"cid": str(company_id), "rid": str(sales_rep_id), "f": fecha, "dow": _dow(fecha)})
    return [dict(f) for f in r.mappings().all()]


async def reporte_diario(db: AsyncSession, company_id: str, fecha: date) -> list[dict]:
    """Reglas 01-23 y 01-25: visitas, pedidos y cobertura de la ruta por vendedor en un día (America/Asuncion)."""
    r = await db.execute(
        text(f"""
            WITH {_RUTA_DEL_DIA}, cob AS (
                SELECT rid, COUNT(*) AS clientes_dia, COUNT(*) FILTER (WHERE NOT atendido) AS no_visitados
                FROM (SELECT rid, cliente, bool_or(atendido) AS atendido FROM (
                        SELECT rid, unnest(clientes) AS cliente, false AS atendido FROM ruta
                        UNION ALL SELECT rid, cliente, true FROM atendido) x GROUP BY 1, 2) y
                GROUP BY 1
            ), v AS (
                SELECT sales_rep_id AS rid,
                       COUNT(*) AS visitas,
                       COUNT(*) FILTER (WHERE estado = 'sin_pedido') AS sin_pedido,
                       MIN(checkin_at) AS primera, MAX(COALESCE(checkout_at, checkin_at)) AS ultima,
                       array_remove(array_agg(motivo_no_venta), NULL) AS motivos
                FROM inteliforce_visits
                WHERE company_id = :cid AND (checkin_at AT TIME ZONE 'America/Asuncion')::date = :f
                GROUP BY 1
            ), p AS (
                SELECT vendedor_codigo AS cod, COUNT(*) AS pedidos, MIN(fecha) AS primera, MAX(fecha) AS ultima,
                       COUNT(DISTINCT customer_id) AS clientes_con_pedido, SUM(total) AS total_gs
                FROM sales_orders
                WHERE company_id = :cid AND origen IN ('inteliforce', 'app_movil') AND estado <> 'cancelado'
                  AND (fecha AT TIME ZONE 'America/Asuncion')::date = :f
                GROUP BY 1
            )
            SELECT sr.id::text AS sales_rep_id, sr.funcionario_codigo AS vendedor_codigo, sr.nombre,
                   COALESCE(cob.clientes_dia, 0) AS clientes_dia, COALESCE(cob.no_visitados, 0) AS no_visitados,
                   COALESCE(v.visitas, 0) AS visitas, COALESCE(v.sin_pedido, 0) AS sin_pedido,
                   LEAST(v.primera, p.primera) AS primera, GREATEST(v.ultima, p.ultima) AS ultima, v.motivos,
                   COALESCE(p.pedidos, 0) AS pedidos, COALESCE(p.clientes_con_pedido, 0) AS clientes_con_pedido,
                   COALESCE(p.total_gs, 0) AS total_gs
            FROM sales_reps sr
            LEFT JOIN cob ON cob.rid = sr.id
            LEFT JOIN v ON v.rid = sr.id
            LEFT JOIN p ON p.cod = sr.funcionario_codigo
            WHERE sr.company_id = :cid AND (cob.rid IS NOT NULL OR v.rid IS NOT NULL OR p.cod IS NOT NULL)
            ORDER BY sr.nombre
        """),
        {"cid": company_id, "f": fecha, "dow": _dow(fecha)},
    )
    out = []
    for row in r.mappings().all():
        d = dict(row)
        motivos = d.pop("motivos") or []
        d["motivos"] = {m: motivos.count(m) for m in motivos}
        d["total_gs"] = int(gs(d["total_gs"]))
        d["efectividad"] = round(100 * d["clientes_con_pedido"] / d["clientes_dia"], 1) if d["clientes_dia"] else 0
        out.append(d)
    return out


async def checkout(
    db: AsyncSession, visit_id: str, rep: SalesRep,
    lat: float | None, lng: float | None, notas: str | None, estado: str,
    sale_id: str | None = None,
    motivo_codigo: int | None = None,
    offline_at: datetime | None = None,
) -> bool:
    r = await db.execute(
        select(InteliforceVisit).where(
            InteliforceVisit.id == visita_uuid(rep, visit_id),
            InteliforceVisit.sales_rep_id == rep.id,
        )
    )
    visit = r.scalar_one_or_none()
    if not visit:
        return False
    if visit.estado != "abierta":
        return visit.estado == estado  # reenvío del mismo cierre
    if estado == "sin_pedido" and visit.rol != "merchandiser":
        catalogo = await get_motivos_no_venta(db, visit.company_id)
        if catalogo:
            motivo = resolver_motivo(catalogo, motivo_codigo, notas)
            visit.motivo_no_venta_codigo = int(motivo["codigo"])
            visit.motivo_no_venta = motivo["concepto"]
    visit.checkout_at = offline_at or datetime.now(timezone.utc)
    visit.checkout_lat = lat
    visit.checkout_lng = lng
    visit.notas = "\n".join(n for n in (visit.notas, notas) if n) or None
    visit.estado = estado
    if sale_id:
        visit.sale_id = uuid.UUID(sale_id)
    await db.commit()
    return True


async def get_visits_today(db: AsyncSession, company_id: str, rep: SalesRep) -> list[dict]:
    today = hoy_paraguay()
    r = await db.execute(
        text("""
            SELECT v.id, v.customer_id, c.razon_social, v.estado,
                   v.checkin_at, v.checkout_at, v.notas, v.sale_id
            FROM inteliforce_visits v
            JOIN customers c ON c.id = v.customer_id
            WHERE v.company_id = :cid AND v.sales_rep_id = :rid
            AND (v.checkin_at AT TIME ZONE 'America/Asuncion')::date = :today
            UNION ALL
            -- El pedido tomado sin marcar llegada también cuenta como cliente atendido.
            SELECT DISTINCT ON (o.customer_id) o.id, o.customer_id, c.razon_social, 'cerrada', o.fecha, o.fecha, NULL, o.id
            FROM sales_orders o JOIN customers c ON c.id = o.customer_id
            WHERE o.company_id = :cid AND o.vendedor_codigo = :cod AND o.origen = 'inteliforce' AND o.estado <> 'cancelado'
              AND (o.fecha AT TIME ZONE 'America/Asuncion')::date = :today
              AND NOT EXISTS (SELECT 1 FROM inteliforce_visits x WHERE x.sales_rep_id = :rid AND x.customer_id = o.customer_id
                              AND (x.checkin_at AT TIME ZONE 'America/Asuncion')::date = :today)
            ORDER BY checkin_at DESC
        """),
        {"cid": company_id, "rid": str(rep.id), "today": today, "cod": rep.funcionario_codigo},
    )
    return [dict(row._mapping) for row in r.fetchall()]


# ── Incidencias ───────────────────────────────────────────────────────────────

async def create_incident(
    db: AsyncSession, visit_id: str, rep: SalesRep,
    tipo: str, descripcion: str, urgencia: str, producto_id: str | None,
) -> InteliforceIncident:
    r = await db.execute(
        select(InteliforceVisit).where(InteliforceVisit.id == visita_uuid(rep, visit_id))
    )
    visit = r.scalar_one_or_none()
    if not visit:
        raise ValueError("Visita no encontrada")

    incident = InteliforceIncident(
        visit_id=visit.id,
        company_id=visit.company_id,
        sales_rep_id=rep.id,
        customer_id=visit.customer_id,
        tipo=tipo,
        descripcion=descripcion,
        urgencia=urgencia,
        producto_id=uuid.UUID(producto_id) if producto_id else None,
    )
    db.add(incident)
    await db.commit()
    await db.refresh(incident)
    return incident


# ── Lotes y vencimientos ──────────────────────────────────────────────────────

async def upsert_lot_expiry(
    db: AsyncSession, company_id: str, customer_id: str, visit_id: str,
    rep: SalesRep, product_id: str, lote: str | None,
    fecha_vencimiento: date, cantidad_unidades: int | None,
) -> InteliforceLotExpiry:
    lote_val = lote if lote else None
    lote_filter = (
        InteliforceLotExpiry.lote.is_(None) if lote_val is None
        else InteliforceLotExpiry.lote == lote_val
    )
    r = await db.execute(
        select(InteliforceLotExpiry).where(
            InteliforceLotExpiry.customer_id == uuid.UUID(customer_id),
            InteliforceLotExpiry.product_id == uuid.UUID(product_id),
            lote_filter,
        )
    )
    existing = r.scalar_one_or_none()
    if existing:
        existing.fecha_vencimiento = fecha_vencimiento
        existing.cantidad_unidades = cantidad_unidades
        existing.visit_id = visita_uuid(rep, visit_id)
        existing.sales_rep_id = rep.id
        existing.alerta_enviada = False
        existing.updated_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(existing)
        return existing

    entry = InteliforceLotExpiry(
        company_id=uuid.UUID(company_id),
        customer_id=uuid.UUID(customer_id),
        product_id=uuid.UUID(product_id),
        visit_id=visita_uuid(rep, visit_id),
        sales_rep_id=rep.id,
        lote=lote if lote else None,
        fecha_vencimiento=fecha_vencimiento,
        cantidad_unidades=cantidad_unidades,
    )
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return entry


async def get_lot_expiry_for_customer(db: AsyncSession, company_id: str, customer_id: str) -> list[dict]:
    r = await db.execute(
        text("""
            SELECT le.id, le.product_id, p.nombre as product_nombre,
                   le.lote, le.fecha_vencimiento, le.cantidad_unidades,
                   le.updated_at,
                   (le.fecha_vencimiento - CURRENT_DATE) as dias_para_vencer
            FROM inteliforce_lot_expiry le
            JOIN products p ON p.id = le.product_id
            WHERE le.company_id = :cid AND le.customer_id = :kid AND le.activo = true
            ORDER BY le.fecha_vencimiento ASC
        """),
        {"cid": company_id, "kid": customer_id},
    )
    return [dict(row._mapping) for row in r.fetchall()]


async def check_expiry_alerts(db: AsyncSession, dias_alerta: int = 30) -> list[dict]:
    """Devuelve registros próximos a vencer que no han sido notificados aún.
    El cron llama esto diariamente y dispara las notificaciones FCM."""
    r = await db.execute(
        text("""
            SELECT le.id, le.company_id, le.customer_id, le.product_id,
                   le.lote, le.fecha_vencimiento,
                   (le.fecha_vencimiento - CURRENT_DATE) as dias_para_vencer,
                   c.razon_social as customer_nombre,
                   p.nombre as producto_nombre,
                   sr.supervisor_id
            FROM inteliforce_lot_expiry le
            JOIN customers c ON c.id = le.customer_id
            JOIN products p ON p.id = le.product_id
            JOIN sales_reps sr ON sr.id = le.sales_rep_id
            WHERE le.activo = true AND le.alerta_enviada = false
            AND (le.fecha_vencimiento - CURRENT_DATE) <= :dias
            AND (le.fecha_vencimiento - CURRENT_DATE) >= 0
        """),
        {"dias": dias_alerta},
    )
    return [dict(row._mapping) for row in r.fetchall()]


async def mark_alert_sent(db: AsyncSession, lot_expiry_id: str) -> None:
    await db.execute(
        text("UPDATE inteliforce_lot_expiry SET alerta_enviada = true WHERE id = :id"),
        {"id": lot_expiry_id},
    )
    await db.commit()


async def sync_records(db: AsyncSession, company_id: str, records: list[SyncRecord]) -> dict:
    """Upsert idempotente por (record_type, convex_id) — SueldOK puede
    reenviar el mismo evento sin duplicar (ej. si un sync nocturno se corta
    a la mitad y se reintenta). Ver convex/intelimarketSync.js del lado
    SueldOK, que es quien llama esto via el cron nuevo."""
    upserted = 0
    for r in records:
        result = await db.execute(
            text("""
                INSERT INTO inteliforce_sync_records
                    (company_id, record_type, convex_id, employee_convex_id, recorded_at, payload)
                VALUES (:company_id, :record_type, :convex_id, :employee_convex_id, :recorded_at, :payload)
                ON CONFLICT (record_type, convex_id)
                DO UPDATE SET payload = EXCLUDED.payload, synced_at = now()
            """),
            {
                "company_id": company_id,
                "record_type": r.record_type,
                "convex_id": r.convex_id,
                "employee_convex_id": r.employee_convex_id,
                "recorded_at": r.recorded_at,
                "payload": json.dumps(r.payload),
            },
        )
        upserted += 1
    await db.commit()
    return {"received": len(records), "upserted": upserted}
