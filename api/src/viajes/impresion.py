"""03-11: impresión de las facturas de una carga o de una caja, en orden de reparto, con registro de cada impresión.

Como el legacy: avisa si una factura ya se imprimió y si hay un salto en la numeración."""
from __future__ import annotations

import re

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


# las facturas migradas no apuntan a la caja: comparten su número de caja del legacy
_DE_CAJA = "(s.route_session_id = :x OR s.legacy_caja_id = (SELECT rs.legacy_caja_id FROM route_sessions rs WHERE rs.id = :x))"


def numero_visible(numero: str | None, factura_numero: str | None, cdc: str | None) -> str:
    """001-001-0303710. El de la factura electrónica manda; las del legacy traen timbrado + establecimiento + punto + número."""
    if cdc and len(cdc) == 44:
        d = cdc[11:24]
    elif numero and re.fullmatch(r"\d{3}-\d{3}-\d{7}", numero):
        return numero
    else:
        d = re.sub(r"\D", "", factura_numero or "")[-13:]
    return f"{d[:3]}-{d[3:6]}-{d[6:]}" if len(d) == 13 else (numero or factura_numero or "")


def saltos(numeros: list[str]) -> list[dict]:
    """Números que faltan entre el primero y el último de cada punto de emisión."""
    puntos: dict[str, set[int]] = {}
    for n in numeros:
        punto, _, corr = n.rpartition("-")
        if punto and corr.isdigit():
            puntos.setdefault(punto, set()).add(int(corr))
    out = []
    for punto, corr in sorted(puntos.items()):
        orden = sorted(corr)
        out += [{"punto": punto, "desde": a + 1, "hasta": b - 1, "cantidad": b - a - 1} for a, b in zip(orden, orden[1:]) if b - a > 1]
    return out


async def _usados(db: AsyncSession, company_id: str, salto: dict, prefijos: list[str]) -> int:
    """Cuántos números del salto existen en otra factura (de otra carga, de otra caja o anulada). Las migradas guardan el
    número con un prefijo del legacy adelante: se buscan con los prefijos que trae esta misma carga."""
    numeros = [f"{salto['punto']}-{n:07d}" for n in range(salto["desde"], salto["hasta"] + 1)]
    legacy = [p + n.replace("-", "") for p in prefijos for n in numeros]
    return int((await db.execute(text("""
        SELECT count(DISTINCT n) FROM (
            SELECT right(regexp_replace(numero, '[^0-9]', '', 'g'), 13) AS n FROM sales WHERE company_id = :c AND numero = ANY(:n)
            UNION ALL SELECT right(factura_numero, 13) FROM sales WHERE company_id = :c AND factura_numero = ANY(:l)) x"""),
        {"c": company_id, "n": numeros, "l": legacy})).scalar() or 0)


async def facturas_para_imprimir(db: AsyncSession, company_id: str, trip_id: str | None = None, session_id: str | None = None,
                                 sale_id: str | None = None) -> dict:
    if sum(bool(x) for x in (trip_id, session_id, sale_id)) != 1:
        raise HTTPException(status_code=400, detail="Indicá una carga, una caja o una factura")
    filtro = "s.trip_id = :x" if trip_id else _DE_CAJA if session_id else "s.id = :x"
    filas = (await db.execute(text(f"""
        SELECT s.id::text AS id, s.numero, s.factura_numero, s.cdc, s.link_qr, s.fecha, s.fecha_vencimiento, s.condicion, s.estado,
               s.total::bigint AS total, s.iva_5::bigint AS iva_5, s.iva_10::bigint AS iva_10, s.customer_id::text AS customer_id,
               c.razon_social, c.ruc, c.direccion, c.telefono, c.codigo_legacy,
               (SELECT min(ts.orden_visita) FROM trip_stops ts JOIN sales_orders o ON o.id = ts.sales_order_id
                 WHERE o.sale_id = s.id AND ts.trip_id = s.trip_id) AS orden,
               (SELECT count(*) FROM sale_prints p WHERE p.sale_id = s.id) AS impresiones,
               (SELECT max(p.created_at) FROM sale_prints p WHERE p.sale_id = s.id) AS ultima_impresion
        FROM sales s LEFT JOIN customers c ON c.id = s.customer_id
        WHERE s.company_id = :c AND {filtro} AND s.tipo_comprobante = 'factura'"""),
        {"c": company_id, "x": trip_id or session_id or sale_id})).mappings().all()
    # retenidas: todavía no son facturas. Anuladas: no se imprimen, pero su número no es un salto
    vivas = [dict(f) for f in filas if f["estado"] not in ("cancelado", "anulado", "pendiente_aprobacion", "pend_aprob_credito")]
    for f in vivas:
        f["numero"] = numero_visible(f["numero"], f.pop("factura_numero"), f["cdc"])
    vivas.sort(key=lambda f: (f["orden"] is None, f["orden"] or 0, f["numero"]))
    lineas: dict[str, list] = {}
    for i in (await db.execute(text("""
            SELECT i.sale_id::text AS sale_id, COALESCE(NULLIF(i.descripcion, ''), p.nombre, 'Producto') AS descripcion, p.sku AS product_sku,
                   COALESCE(NULLIF(p.codigo_barra, ''), (SELECT b.codigo_barra FROM product_pack_barcodes b WHERE b.product_id = p.id AND b.activo
                                                         ORDER BY b.created_at LIMIT 1)) AS codigo_barra,
                   i.cantidad::float AS cantidad, i.precio_unitario::bigint AS precio_unitario, i.descuento_monto::bigint AS descuento_monto,
                   i.iva_tasa::float AS iva_tasa, i.iva_monto::bigint AS iva_monto, i.total::bigint AS total
            FROM sale_items i LEFT JOIN products p ON p.id = i.product_id WHERE i.sale_id = ANY(CAST(:s AS uuid[])) ORDER BY i.created_at, i.id"""),
            {"s": [f["id"] for f in vivas]})).mappings():
        lineas.setdefault(i["sale_id"], []).append({k: v for k, v in i.items() if k != "sale_id"})
    for f in vivas:
        f["items"] = lineas.get(f["id"], [])
    huecos = [] if sale_id else saltos([numero_visible(f["numero"], f["factura_numero"], f["cdc"]) for f in filas if f["estado"] != "pendiente_aprobacion"])
    prefijos = sorted({f["factura_numero"][:-13] for f in filas if f["factura_numero"] and f["factura_numero"].isdigit() and len(f["factura_numero"]) > 13})
    for h in huecos:
        h["usados"] = await _usados(db, company_id, h, prefijos) if h["cantidad"] <= 500 else None
    return {"facturas": vivas, "saltos": huecos, "anuladas": sum(f["estado"] in ("cancelado", "anulado") for f in filas)}


async def registrar_impresion(db: AsyncSession, company_id: str, user_id: str, sale_ids: list[str], copias: int) -> int:
    n = (await db.execute(text("""
        INSERT INTO sale_prints (company_id, sale_id, user_id, copias)
        SELECT company_id, id, :u, :k FROM sales WHERE company_id = :c AND id = ANY(CAST(:s AS uuid[]))"""),
        {"c": company_id, "u": user_id, "k": copias, "s": sale_ids})).rowcount
    await db.commit()
    return n
