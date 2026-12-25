from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.ruta_caja.rendicion import calcular_rendicion
from api.src.ruta_caja.models import BankDeposit, RouteLiquidation, RouteLiquidationItem, RouteSession
from api.src.ruta_caja.schemas import BankDepositCreate


async def open_route_session(
    db: AsyncSession,
    company_id: str,
    cobrador_id: str,
    route_id: Optional[str],
    fecha: date,
    fondo_inicial: Decimal,
    created_by: str,
    allow_multiple: bool = False,
    trip_id: Optional[str] = None,
    monto_a_rendir: Decimal = Decimal("0"),
    observaciones: Optional[str] = None,
    auto_commit: bool = True,
) -> RouteSession:
    if not allow_multiple:
        result = await db.execute(
            select(RouteSession).where(
                RouteSession.company_id == company_id,
                RouteSession.cobrador_id == cobrador_id,
                RouteSession.fecha == fecha,
                RouteSession.estado == "abierta",
            ).limit(1)
        )
        existing = result.scalar_one_or_none()
        if existing:
            raise HTTPException(status_code=409, detail=f"Sesión abierta del {fecha} pendiente de cierre")

    session = RouteSession(
        company_id=company_id,
        cobrador_id=cobrador_id,
        route_id=route_id,
        fecha=fecha,
        fondo_inicial=fondo_inicial,
        trip_id=trip_id,
        monto_a_rendir=monto_a_rendir,
        observaciones=observaciones,
        estado="abierta",
        created_by=created_by,
    )
    db.add(session)
    await db.flush()
    if auto_commit:
        await db.commit()
    return session


async def list_route_sessions(
    db: AsyncSession,
    company_id: str,
    fecha: Optional[date] = None,
    cobrador_id: Optional[str] = None,
    estado: Optional[str] = None,
) -> list[RouteSession]:
    q = select(RouteSession).where(RouteSession.company_id == company_id)
    if fecha:
        q = q.where(RouteSession.fecha == fecha)
    if cobrador_id:
        q = q.where(RouteSession.cobrador_id == cobrador_id)
    if estado:
        q = q.where(RouteSession.estado == estado)
    result = await db.execute(q)
    return result.scalars().all()


# tipo de item de la liquidacion -> componente de calcular_rendicion
_TIPO_COMPONENTE = {"cobro": "cobros", "otro_ingreso": "otros_ingresos", "devolucion": "devoluciones",
                    "credito": "credito", "deposito": "depositos", "gasto": "gastos"}

_MOV_SQL = text("""
    SELECT 'facturas' AS k, COALESCE(SUM(s.total), 0) AS m, COALESCE(SUM(s.total) FILTER (WHERE s.condicion = 'credito'), 0) AS c
    FROM trip_stops ts
    JOIN sales_orders so ON so.id = ts.sales_order_id
    JOIN sales s ON s.id = so.sale_id
    WHERE ts.route_session_id = :sid
    UNION ALL
    SELECT i.tipo, COALESCE(SUM(i.monto), 0), 0
    FROM route_liquidation_items i
    JOIN route_liquidations l ON l.id = i.liquidation_id
    WHERE l.route_session_id = :sid AND i.tipo = ANY(:tipos)
    GROUP BY i.tipo
""")


async def movimientos_sesion(db: AsyncSession, session: RouteSession) -> dict:
    """Componentes de la rendicion de una caja/salida, leidos de las facturas de sus paradas y de los items de su
    liquidacion. Si no hay items de credito (sesion propia, no migrada) el credito son las ventas a credito de la carga
    y los cobros salen de AR del dia."""
    rows = (await db.execute(_MOV_SQL, {"sid": str(session.id), "tipos": list(_TIPO_COMPONENTE)})).fetchall()
    mov: dict = {}
    credito_ventas = 0
    for k, m, c in rows:
        mov[_TIPO_COMPONENTE.get(k, k)] = Decimal(m or 0)
        if k == "facturas":
            credito_ventas = Decimal(c or 0)
    if session.legacy_caja_id is None:
        if not mov.get("credito"):
            mov["credito"] = credito_ventas
        if not mov.get("cobros"):
            ar = await db.execute(text("""
                SELECT COALESCE(SUM(monto_total), 0) FROM receivable_payments
                WHERE cobrador_id = :cobrador_id AND forma_pago = 'efectivo'
                  AND (created_at AT TIME ZONE 'America/Asuncion')::date = CAST(:fecha AS date)
            """), {"cobrador_id": str(session.cobrador_id), "fecha": str(session.fecha)})
            mov["cobros"] = Decimal(ar.scalar() or 0)
    return mov


def diferencia_liquidacion(liq: RouteLiquidation) -> Decimal:
    """Lo entregado (efectivo + cheques) menos lo que la formula dice que debia entregar."""
    return Decimal(liq.efectivo_declarado or 0) + Decimal(liq.cheques_declarado or 0) - Decimal(liq.efectivo_esperado or 0)


async def get_route_session_detail(db: AsyncSession, session_id: str) -> dict:
    session = await db.get(RouteSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Sesión no encontrada")

    liq_result = await db.execute(
        select(RouteLiquidation).where(RouteLiquidation.route_session_id == session_id)
    )
    liq = liq_result.scalar_one_or_none()

    # AR summary for the cobrador on this date
    ar_sql = text("""
        SELECT
            COALESCE(SUM(CASE WHEN forma_pago = 'efectivo' THEN monto_total ELSE 0 END), 0) AS total_efectivo,
            COALESCE(SUM(CASE WHEN forma_pago = 'cheque' THEN monto_total ELSE 0 END), 0) AS total_cheques,
            COALESCE(SUM(CASE WHEN forma_pago = 'pagare' THEN monto_total ELSE 0 END), 0) AS total_pagares,
            COALESCE(SUM(CASE WHEN forma_pago = 'nc' THEN monto_total ELSE 0 END), 0) AS total_nc
        FROM receivable_payments
        WHERE cobrador_id = :cobrador_id
          AND (created_at AT TIME ZONE 'America/Asuncion')::date = CAST(:fecha AS date)
    """)
    ar_result = await db.execute(ar_sql, {
        "cobrador_id": str(session.cobrador_id),
        "fecha": str(session.fecha),
    })
    ar_row = ar_result.fetchone()
    ar_summary = {
        "total_efectivo": int(ar_row[0]) if ar_row else 0,
        "total_cheques": int(ar_row[1]) if ar_row else 0,
        "total_pagares": int(ar_row[2]) if ar_row else 0,
        "total_nc": int(ar_row[3]) if ar_row else 0,
    }

    rendicion = calcular_rendicion(await movimientos_sesion(db, session))
    return {"session": session, "liquidation": liq, "ar_summary": ar_summary, "rendicion": rendicion}


async def close_session(
    db: AsyncSession,
    session_id: str,
    efectivo_declarado: Decimal,
    cheques_declarado: Decimal,
    pagares_declarado: Decimal,
    nc_aplicadas: Decimal,
    descuentos_autorizados: Decimal,
    items: list,
    closed_by: Optional[str] = None,
) -> RouteLiquidation:
    session = await db.get(RouteSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Sesión no encontrada")
    if session.estado != "abierta":
        raise HTTPException(status_code=409, detail="La sesión no está en estado abierta")

    liq = RouteLiquidation(
        route_session_id=session_id,
        efectivo_declarado=efectivo_declarado,
        cheques_declarado=cheques_declarado,
        pagares_declarado=pagares_declarado,
        nc_aplicadas=nc_aplicadas,
        descuentos_autorizados=descuentos_autorizados,
        estado="pendiente",
    )
    db.add(liq)
    await db.flush()

    for item in items:
        d = item if isinstance(item, dict) else item.model_dump()
        db.add(RouteLiquidationItem(
            liquidation_id=liq.id, tipo=d["tipo"], numero=d["numero"], banco=d.get("banco"),
            monto=d["monto"], customer_id=d.get("customer_id"), vencimiento=d.get("vencimiento"),
        ))
    await db.flush()

    rendicion = calcular_rendicion(await movimientos_sesion(db, session))
    liq.efectivo_esperado = rendicion["total"]
    liq.total_cobrado_ar = rendicion["cobros"]

    session.estado = "cerrada"
    session.closed_by = closed_by
    session.closed_at = datetime.now(tz=timezone.utc)
    await db.flush()
    await db.commit()
    return liq


async def get_liquidation(db: AsyncSession, liquidation_id: str) -> RouteLiquidation:
    liq = await db.get(RouteLiquidation, liquidation_id)
    if not liq:
        raise HTTPException(status_code=404, detail="Liquidación no encontrada")
    return liq


async def authorize_liquidation(db: AsyncSession, liquidation_id: str, supervisor_id: str) -> RouteLiquidation:
    liq = await db.get(RouteLiquidation, liquidation_id)
    if not liq:
        raise HTTPException(status_code=404, detail="Liquidación no encontrada")
    if liq.estado != "pendiente":
        raise HTTPException(status_code=409, detail="Liquidación ya procesada")
    # faltante o sobrante: lo aprueba un supervisor distinto de quien cerró la caja
    session = await db.get(RouteSession, liq.route_session_id)
    if diferencia_liquidacion(liq) != 0 and session and session.closed_by and str(session.closed_by) == str(supervisor_id):
        raise HTTPException(status_code=403, detail="Un faltante o sobrante lo aprueba otro supervisor, no quien cerró la caja")
    liq.estado = "autorizada"
    liq.supervisor_id = supervisor_id
    liq.fecha_autorizacion = datetime.now(tz=timezone.utc)
    await db.flush()
    await db.commit()
    return liq


async def observe_liquidation(
    db: AsyncSession, liquidation_id: str, supervisor_id: str, observaciones: str
) -> RouteLiquidation:
    liq = await db.get(RouteLiquidation, liquidation_id)
    if not liq:
        raise HTTPException(status_code=404, detail="Liquidación no encontrada")
    if liq.estado in ("autorizada", "cerrada"):
        raise HTTPException(status_code=400, detail="No se puede observar una liquidación ya autorizada")
    liq.estado = "observada"
    liq.supervisor_id = supervisor_id
    liq.observaciones = observaciones
    await db.flush()
    await db.commit()
    return liq


async def reject_liquidation(
    db: AsyncSession, liquidation_id: str, supervisor_id: str, observaciones: str
) -> RouteLiquidation:
    liq = await db.get(RouteLiquidation, liquidation_id)
    if not liq:
        raise HTTPException(status_code=404, detail="Liquidación no encontrada")
    if liq.estado in ("autorizada", "cerrada"):
        raise HTTPException(status_code=400, detail="No se puede rechazar una liquidación ya autorizada")
    liq.estado = "rechazada"
    liq.supervisor_id = supervisor_id
    liq.observaciones = observaciones
    await db.flush()
    await db.commit()
    return liq


async def get_treasury_daily_summary(db: AsyncSession, company_id: str, fecha: date) -> dict:
    # Authorized route liquidations
    rutas_sql = text("""
        SELECT rl.id, rl.efectivo_declarado, rl.cheques_declarado, rl.pagares_declarado,
               rs.cobrador_id
        FROM route_liquidations rl
        JOIN route_sessions rs ON rs.id = rl.route_session_id
        WHERE rs.company_id = :company_id
          AND rs.fecha = :fecha
          AND rl.estado = 'autorizada'
    """)
    rutas_result = await db.execute(rutas_sql, {"company_id": company_id, "fecha": str(fecha)})
    rutas_rows = rutas_result.fetchall()

    rutas = []
    total_efectivo = Decimal(0)
    total_cheques = Decimal(0)
    total_pagares = Decimal(0)
    for row in rutas_rows:
        rutas.append({
            "liquidation_id": str(row[0]),
            "cobrador_id": str(row[4]),
            "efectivo": int(row[1]),
            "cheques": int(row[2]),
            "pagares": int(row[3]),
        })
        total_efectivo += Decimal(row[1])
        total_cheques += Decimal(row[2])
        total_pagares += Decimal(row[3])

    # Retail cash sessions (read-only)
    retail_sql = text("""
        SELECT COALESCE(SUM(efectivo_contado), 0), COUNT(*)
        FROM cash_sessions
        WHERE company_id = :company_id
          AND fecha::date = :fecha
          AND estado = 'cerrada'
    """)
    retail_result = await db.execute(retail_sql, {"company_id": company_id, "fecha": str(fecha)})
    retail_row = retail_result.fetchone()
    retail = {
        "total_efectivo": int(retail_row[0]) if retail_row else 0,
        "session_count": int(retail_row[1]) if retail_row else 0,
    }
    total_efectivo += Decimal(retail.get("total_efectivo", 0))

    return {
        "fecha": fecha,
        "rutas": rutas,
        "retail": retail,
        "totales": {
            "total_efectivo": int(total_efectivo),
            "total_cheques": int(total_cheques),
            "total_pagares": int(total_pagares),
        },
    }


async def create_bank_deposit(db: AsyncSession, data: BankDepositCreate) -> BankDeposit:
    deposit = BankDeposit(
        company_id=data.company_id,
        fecha=data.fecha,
        bank_name=data.bank_name,
        account_number=data.account_number,
        monto_efectivo=data.monto_efectivo,
        monto_cheques=data.monto_cheques,
        referencia=data.referencia,
        route_liquidation_ids=data.route_liquidation_ids,
        cash_session_ids=data.cash_session_ids,
        observaciones=data.observaciones,
        created_by=data.created_by,
    )
    db.add(deposit)
    await db.flush()
    await db.commit()
    return deposit
