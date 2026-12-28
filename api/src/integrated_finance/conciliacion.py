"""Saldo contable de las cuentas de control contra los documentos pendientes (09-20, 05-23).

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
]


def hoy() -> date:
    return datetime.now(ZoneInfo("America/Asuncion")).date()


async def _ahora(db: AsyncSession, company_id) -> dict[str, tuple[int, int]]:
    c = {"c": str(company_id)}
    libro = dict((await db.execute(text(
        """SELECT a.codigo_legacy, SUM(CASE WHEN e.tipo = 'debe' THEN e.monto ELSE -e.monto END) FROM general_ledger_accounts a
           JOIN general_ledger_entries e ON e.account_id = a.id
           WHERE a.company_id = :c AND a.codigo_legacy = ANY(:q) AND e.origen_legacy IS DISTINCT FROM 'assientohist' GROUP BY 1"""),
        {**c, "q": [x[0] for x in CUENTAS]})).all())
    return {cta: (int(gs(libro.get(cta) or 0)), int(gs((await db.execute(text(sql), c)).scalar() or 0))) for cta, _, sql in CUENTAS}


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
    return {"fecha_corte": str(fecha), "fechas": fechas, "sin_foto": not datos, "items": [
        {"cuenta": cta, "descripcion": nombre, "saldo_contable": datos[cta][0], "saldo_auxiliar": datos[cta][1],
         "diferencia": datos[cta][0] - datos[cta][1]} for cta, nombre, _ in CUENTAS if cta in datos]}
