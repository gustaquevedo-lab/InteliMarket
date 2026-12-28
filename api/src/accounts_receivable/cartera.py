"""Cartera pendiente por cobrador, vendedor o ruta y cambio de cobrador (regla 05-18, Document.Exe).

La persona se identifica por employees.user_id, la misma clave que usan las cajas y los viajes. El cobrador de un documento nuevo
es el de la ficha del cliente. Por persona se listan facturas, cheques devueltos y pagarés; el cheque a plazo todavía no se cobra y
se suma solo si se pide (02-20, Deudas.exe)."""

import io
import uuid
from datetime import date

from openpyxl import Workbook
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.accounts_receivable.export_service import _auto_width, _write_data, _write_title
from api.src.inteliforce.service import hoy_paraguay

TIPOS = {"factura": "Factura", "devuelto": "Cheque devuelto", "pagare": "Pagaré", "plazo": "Cheque a plazo"}
MODOS = ("cobrador", "vendedor", "ruta")

_DOCUMENTOS = """
    SELECT a.id, 'factura' AS tipo, a.numero_documento AS numero, a.customer_id, (a.fecha_emision AT TIME ZONE 'America/Asuncion')::date AS fecha,
           a.fecha_vencimiento AS vence, a.monto_original::bigint AS monto, a.saldo_pendiente::bigint AS saldo, a.cobrador_id, a.vendedor_id
    FROM accounts_receivable a WHERE a.company_id = :c AND a.estado IN ('pendiente', 'parcial') AND a.saldo_pendiente <> 0
    UNION ALL
    SELECT k.id, CASE WHEN k.tipo = 'pagare' THEN 'pagare' ELSE 'devuelto' END, k.numero, k.customer_id, k.fecha_emision::date, k.fecha_vencimiento::date,
           k.monto::bigint, (k.monto - COALESCE(k.monto_cobrado, 0))::bigint, k.cobrador_id, k.cobrador_id
    FROM checks k WHERE k.company_id = :c AND COALESCE(k.es_emitido, false) = false AND k.monto <> COALESCE(k.monto_cobrado, 0)
      AND ((k.tipo = 'cheque' AND k.estado = 'rechazado') OR (k.tipo = 'pagare' AND k.estado IN ('cartera', 'depositado', 'pendiente')))"""

_A_PLAZO = """
    UNION ALL
    SELECT k.id, 'plazo', k.numero, k.customer_id, k.fecha_emision::date, k.fecha_vencimiento::date, k.monto::bigint,
           (k.monto - COALESCE(k.monto_cobrado, 0))::bigint, COALESCE(k.cobrador_id, c.cobrador_id), COALESCE(k.cobrador_id, c.cobrador_id)
    FROM checks k LEFT JOIN customers c ON c.id = k.customer_id WHERE k.company_id = :c AND COALESCE(k.es_emitido, false) = false
      AND k.tipo = 'cheque' AND k.estado = 'cartera' AND k.es_diferido AND k.monto <> COALESCE(k.monto_cobrado, 0)"""

_GRUPO = {
    "cobrador": ("d.cobrador_id", ""),
    "vendedor": ("d.vendedor_id", ""),
    "ruta": ("r.route_id", "LEFT JOIN (SELECT DISTINCT rc.customer_id, rc.route_id FROM route_customers rc JOIN sales_routes sr ON sr.id = rc.route_id "
                           "WHERE sr.company_id = :c) r ON r.customer_id = d.customer_id"),
}


async def _documentos(db: AsyncSession, company_id: str, por: str, plazo: bool = False) -> list[dict]:
    clave, union = _GRUPO[por]
    filas = await db.execute(text(f"""
        SELECT d.id::text, d.tipo, d.numero, d.customer_id::text, c.razon_social AS cliente, c.codigo_legacy AS cliente_codigo, c.telefono,
               d.fecha, d.vence, d.monto, d.saldo, d.cobrador_id::text, {clave}::text AS grupo
        FROM ({_DOCUMENTOS}{_A_PLAZO if plazo else ''}) d LEFT JOIN customers c ON c.id = d.customer_id {union}
        ORDER BY c.razon_social, d.vence NULLS LAST, d.numero"""), {"c": str(company_id)})
    return [dict(f._mapping) for f in filas.fetchall()]


async def _nombres(db: AsyncSession, company_id: str, ids: set[str], por: str) -> dict[str, dict]:
    if not ids:
        return {}
    if por == "ruta":
        sql = "SELECT id::text, NULL AS codigo, nombre, true AS activo FROM sales_routes WHERE company_id = :c AND id = ANY(CAST(:ids AS uuid[]))"
    else:
        sql = """SELECT i::text AS id, e.codigo, COALESCE(e.nombre, u.nombre) AS nombre, COALESCE(e.activo, u.activo, false) AS activo
                 FROM unnest(CAST(:ids AS uuid[])) i LEFT JOIN employees e ON e.user_id = i AND e.company_id = :c LEFT JOIN users u ON u.id = i"""
    return {f.id: dict(f._mapping) for f in (await db.execute(text(sql), {"c": str(company_id), "ids": list(ids)})).fetchall()}


def resumir(documentos: list[dict], hoy: date) -> dict[str | None, dict]:
    """Totales por persona o ruta: {id: {documentos, clientes, saldo, vencido}}."""
    grupos: dict[str | None, dict] = {}
    for d in documentos:
        g = grupos.setdefault(d["grupo"], {"documentos": 0, "clientes": set(), "saldo": 0, "vencido": 0})
        g["documentos"] += 1
        g["clientes"].add(d["customer_id"])
        g["saldo"] += int(d["saldo"])
        if d["vence"] and d["vence"] < hoy:
            g["vencido"] += int(d["saldo"])
    for g in grupos.values():
        g["clientes"] = len(g["clientes"])
    return grupos


async def resumen(db: AsyncSession, company_id: str, por: str, plazo: bool = False) -> list[dict]:
    grupos = resumir(await _documentos(db, company_id, por, plazo), hoy_paraguay())
    nombres = await _nombres(db, company_id, {k for k in grupos if k}, por)
    vacio = {"codigo": None, "nombre": None, "activo": True}
    filas = [{"id": k, **{x: (nombres.get(k) or vacio)[x] for x in vacio}, **g} for k, g in grupos.items()]
    return sorted(filas, key=lambda f: -f["saldo"])


async def detalle(db: AsyncSession, company_id: str, por: str, quien: str | None, plazo: bool = False) -> list[dict]:
    hoy = hoy_paraguay()
    docs = [d for d in await _documentos(db, company_id, por, plazo) if d["grupo"] == quien]
    nombres = await _nombres(db, company_id, {d["cobrador_id"] for d in docs if d["cobrador_id"]}, "cobrador")
    for d in docs:
        d["nombre"] = TIPOS[d["tipo"]]
        d["atraso"] = max(0, (hoy - d["vence"]).days) if d["vence"] else 0
        d["cobrador"] = (nombres.get(d["cobrador_id"]) or {}).get("nombre")
        d.pop("grupo")
    return docs


async def excel(db: AsyncSession, company_id: str, por: str, quien: str | None, plazo: bool = False) -> bytes:
    docs = await detalle(db, company_id, por, quien, plazo)
    nombre = ((await _nombres(db, company_id, {quien}, por)).get(quien) or {}).get("nombre") if quien else None
    wb = Workbook()
    ws = wb.active
    ws.title = "Cartera"
    titulos = ["Código", "Cliente", "Documento", "Número", "Fecha", "Vence", "Días de atraso", "Monto", "Saldo", "Cobrador"]
    _write_title(ws, f"Cartera por {por}: {nombre or 'sin asignar'}", None, hoy_paraguay(), len(titulos))
    filas = [[d["cliente_codigo"], d["cliente"], d["nombre"], d["numero"], d["fecha"], d["vence"], d["atraso"], d["monto"], d["saldo"], d["cobrador"]] for d in docs]
    filas.append([None, "TOTAL", None, None, None, None, None, sum(d["monto"] for d in docs), sum(d["saldo"] for d in docs), None])
    _write_data(ws, titulos, filas)
    _auto_width(ws)
    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue()


async def cobradores(db: AsyncSession, company_id: str) -> list[dict]:
    """A quién se le puede asignar: el personal activo."""
    filas = await db.execute(text("""SELECT user_id::text AS id, codigo, nombre FROM employees
        WHERE company_id = :c AND activo AND user_id IS NOT NULL ORDER BY nombre"""), {"c": str(company_id)})
    return [dict(f._mapping) for f in filas.fetchall()]


async def cambiar_cobrador(db: AsyncSession, company_id: str, documentos: list[uuid.UUID], cobrador_id: uuid.UUID, clientes: bool) -> dict:
    """Pasa los documentos a otro cobrador; con `clientes`, también los que se facturen de ahora en más a esos clientes."""
    p = {"c": str(company_id), "ids": [str(i) for i in documentos], "q": str(cobrador_id)}
    if not (await db.execute(text("SELECT 1 FROM employees WHERE company_id = :c AND user_id = :q AND activo LIMIT 1"), p)).scalar():
        raise ValueError("Ese cobrador no figura entre el personal activo")
    tocados = [f[0] for tabla in ("accounts_receivable", "checks") for f in (await db.execute(text(
        f"UPDATE {tabla} SET cobrador_id = :q, updated_at = now() WHERE company_id = :c AND id = ANY(CAST(:ids AS uuid[])) RETURNING customer_id"), p)).fetchall()]
    if len(tocados) != len(set(documentos)):
        await db.rollback()
        raise ValueError("Alguno de los documentos ya no existe: actualizá la lista")
    n = 0
    if clientes:
        n = (await db.execute(text("UPDATE customers SET cobrador_id = :q WHERE company_id = :c AND id = ANY(CAST(:k AS uuid[]))"),
                              {"q": p["q"], "c": p["c"], "k": [str(t) for t in set(tocados) if t]})).rowcount
    await db.commit()
    return {"documentos": len(tocados), "clientes": n}
