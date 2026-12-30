"""Saldo contable de las cuentas de control contra los documentos pendientes (09-20, 05-23) y de cada proveedor (02-20, Deudas.exe).

Los documentos solo se conocen al día de hoy (un cobro baja el saldo y no deja el anterior), así que, como hace Columbia en
cada cierre global, se guarda una foto: la toma el programador cada noche. Una fecha sin foto se dice, no se estima."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.common.money import gs

# Lo propio de una caja que todavía no asentó su cierre sigue en tránsito (1127), aunque el documento ya exista
SIN_CIERRE = """NOT EXISTS (SELECT 1 FROM route_liquidations l JOIN general_ledger_entries e ON e.doc_id = l.id AND e.doc_tipo = 'cierre_caja'
                            WHERE e.company_id = :c AND l.route_session_id = {s})"""
PROPIO = "substring({t}.id::text, 15, 1) = '4'"  # los migrados llevan uuid5
VENTA_EN_CAJA = f"""{PROPIO.format(t='v')} AND (v.route_session_id IS NOT NULL OR v.trip_id IS NOT NULL) AND v.estado NOT IN ('anulado', 'cancelado')
                    AND {SIN_CIERRE.format(s='v.route_session_id')}"""

CUENTAS = [
    ("1121", "Cheques a plazo", """SELECT SUM(monto - monto_cobrado) FROM checks WHERE company_id = :c AND tipo = 'cheque'
        AND estado = 'cartera' AND es_diferido AND NOT COALESCE(es_emitido, false)"""),
    ("1122", "Pagarés", """SELECT SUM(monto - monto_cobrado) FROM checks WHERE company_id = :c AND tipo = 'pagare'
        AND estado = 'cartera' AND NOT COALESCE(es_emitido, false)"""),
    ("1124", "Facturas firmadas", f"""SELECT SUM(r.saldo_pendiente) FROM accounts_receivable r WHERE r.company_id = :c AND r.estado IN ('pendiente', 'parcial')
        AND NOT EXISTS (SELECT 1 FROM sales v WHERE v.id = r.sale_id AND {VENTA_EN_CAJA})"""),
    ("1125", "Cheques devueltos", """SELECT SUM(monto - monto_cobrado) FROM checks WHERE company_id = :c AND tipo = 'cheque'
        AND estado = 'rechazado' AND NOT COALESCE(es_emitido, false)"""),
    ("1127", "Mercaderías en tránsito", f"""SELECT COALESCE((SELECT SUM(GREATEST(monto_a_rendir, 0)) FROM route_sessions
            WHERE company_id = :c AND legacy_caja_id IS NOT NULL AND estado = 'abierta'), 0)
        + COALESCE((SELECT SUM(v.total) FROM sales v WHERE v.company_id = :c AND {VENTA_EN_CAJA}), 0)
        - COALESCE((SELECT SUM(d.total) FROM returns d JOIN sales v ON v.id = d.sale_id
                    WHERE d.company_id = :c AND {PROPIO.format(t='d')} AND d.estado = 'aprobado' AND {VENTA_EN_CAJA}), 0)"""),
    ("1131", "Anticipos al personal", """SELECT SUM(CASE WHEN signo = 'debito' THEN monto ELSE -monto END) FROM employee_account_movements
        WHERE company_id = :c AND NOT cerrado AND NOT anulado AND contramovimiento_id IS NULL"""),
    ("1212", "Mercaderías al costo promedio", """SELECT SUM(CEIL(s.cantidad * p.costo_promedio)) FROM stock s JOIN products p ON p.id = s.product_id
        WHERE p.company_id = :c AND p.activo AND p.tipo_producto <> 'servicio'"""),
]
# Varios proveedores pueden compartir cuenta: se comparan juntos. Solo las de deuda (21…); otras fichas apuntan a caja o a gastos.
PROVEEDORES = """
    WITH d AS (SELECT s.cuenta_contable AS cuenta, SUM(i.saldo) AS saldo
               FROM suppliers s LEFT JOIN (SELECT supplier_id, SUM(saldo_pendiente) AS saldo FROM supplier_invoices
                                           WHERE company_id = :c AND estado NOT IN ('anulada', 'anulado', 'cancelada') GROUP BY 1) i ON i.supplier_id = s.id
               WHERE s.company_id = :c AND s.cuenta_contable LIKE '21%' GROUP BY 1),
         l AS (SELECT a.codigo_legacy AS cuenta, SUM(CASE WHEN e.tipo = 'haber' THEN e.monto ELSE -e.monto END) AS saldo
               FROM general_ledger_accounts a JOIN general_ledger_entries e ON e.account_id = a.id
               WHERE a.company_id = :c AND a.codigo_legacy IN (SELECT cuenta FROM d) AND e.origen_legacy IS DISTINCT FROM 'assientohist' GROUP BY 1)
    SELECT d.cuenta, COALESCE(l.saldo, 0) AS contable, COALESCE(d.saldo, 0) AS documentos FROM d LEFT JOIN l USING (cuenta)
    WHERE COALESCE(l.saldo, 0) <> 0 OR COALESCE(d.saldo, 0) <> 0"""


def hoy() -> date:
    return datetime.now(ZoneInfo("America/Asuncion")).date()


async def _ahora(db: AsyncSession, company_id) -> dict[str, tuple[int, int]]:
    c = {"c": str(company_id)}
    libro = dict((await db.execute(text(
        """SELECT a.codigo_legacy, SUM(CASE WHEN e.tipo = 'debe' THEN e.monto ELSE -e.monto END) FROM general_ledger_accounts a
           JOIN general_ledger_entries e ON e.account_id = a.id
           WHERE a.company_id = :c AND a.codigo_legacy = ANY(:q) AND e.origen_legacy IS DISTINCT FROM 'assientohist' GROUP BY 1"""),
        {**c, "q": [x[0] for x in CUENTAS]})).all())
    datos = {cta: (int(gs(libro.get(cta) or 0)), int(gs((await db.execute(text(sql), c)).scalar() or 0))) for cta, _, sql in CUENTAS}
    return datos | {r.cuenta: (int(gs(r.contable)), int(gs(r.documentos))) for r in (await db.execute(text(PROVEEDORES), c)).all()}


async def tomar_foto(db: AsyncSession, company_id) -> int:
    """La del cierre de ayer. Solo de madrugada: más tarde los documentos ya son los de hoy."""
    ayer = hoy() - timedelta(days=1)
    n = 0
    for cta, (contable, documentos) in (await _ahora(db, company_id)).items():
        n += (await db.execute(text("""INSERT INTO conciliacion_fotos (company_id, fecha, cuenta, contable, documentos)
            VALUES (:c, :f, :q, :a, :b) ON CONFLICT DO NOTHING"""),
            {"c": str(company_id), "f": ayer, "q": cta, "a": contable, "b": documentos})).rowcount
    return n


async def conciliar(db: AsyncSession, company_id, fecha: date) -> dict:
    p = {"c": str(company_id), "f": fecha}
    fechas = [str(f) for f in (await db.execute(text(
        "SELECT DISTINCT fecha FROM conciliacion_fotos WHERE company_id = :c ORDER BY fecha DESC LIMIT 400"), p)).scalars().all()]
    if fecha >= hoy():
        datos = await _ahora(db, company_id)
    else:
        datos = {r.cuenta: (int(r.contable), int(r.documentos)) for r in (await db.execute(text(
            "SELECT cuenta, contable, documentos FROM conciliacion_fotos WHERE company_id = :c AND fecha = :f"), p)).all()}
    fila = lambda cta, nombre: {"cuenta": cta, "descripcion": nombre, "saldo_contable": datos[cta][0], "saldo_auxiliar": datos[cta][1],
                                "diferencia": datos[cta][0] - datos[cta][1]}
    control = [cta for cta, _, _ in CUENTAS]
    de_proveedor = sorted((k for k in datos if k not in control), key=lambda k: -abs(datos[k][1] or datos[k][0]))
    nombres = {} if not de_proveedor else dict((await db.execute(text("""SELECT cuenta_contable, array_to_string((array_agg(razon_social ORDER BY debe DESC, razon_social))[1:3], ', ')
            || CASE WHEN count(*) > 3 THEN ' y ' || (count(*) - 3) || ' más' ELSE '' END
        FROM (SELECT s.cuenta_contable, s.razon_social, bool_or(EXISTS (SELECT 1 FROM supplier_invoices i WHERE i.supplier_id = s.id AND i.saldo_pendiente <> 0)) AS debe
              FROM suppliers s WHERE s.company_id = :c AND s.cuenta_contable = ANY(:q) GROUP BY 1, 2) x GROUP BY 1"""), {"c": p["c"], "q": de_proveedor})).all())
    return {"fecha_corte": str(fecha), "fechas": fechas, "sin_foto": not datos,
            "items": [fila(cta, nombre) for cta, nombre, _ in CUENTAS if cta in datos],
            "proveedores": [fila(k, nombres.get(k) or "Proveedor") for k in de_proveedor]}
