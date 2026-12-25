from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.ruta_caja.rendicion import calcular_rendicion
from api.src.ruta_caja.models import (
    BankDeposit,
    EmployeeAccountMovement,
    RouteLiquidation,
    RouteLiquidationItem,
    RouteSession,
    RouteSessionAuthorization,
)
from api.src.ruta_caja.schemas import BankDepositCreate, PreCloseAuthRequest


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
) -> list[dict]:
    """Regla 04-14: incluye liquidation (con diferencia) y cobrador_nombre en cada sesión."""
    q = select(RouteSession).where(RouteSession.company_id == company_id)
    if fecha:
        q = q.where(RouteSession.fecha == fecha)
    if cobrador_id:
        q = q.where(RouteSession.cobrador_id == cobrador_id)
    if estado:
        q = q.where(RouteSession.estado == estado)
    q = q.order_by(RouteSession.opened_at.desc())
    sessions = list((await db.execute(q)).scalars().all())
    if not sessions:
        return []

    sids = [s.id for s in sessions]
    liqs_by_sid: dict = {}
    liq_res = await db.execute(select(RouteLiquidation).where(RouteLiquidation.route_session_id.in_(sids)))
    for l in liq_res.scalars().all():
        liqs_by_sid[l.route_session_id] = {
            **{c.key: getattr(l, c.key) for c in l.__table__.columns},
            "diferencia": diferencia_liquidacion(l),
        }

    cobs = list({s.cobrador_id for s in sessions if s.cobrador_id})
    cob_names: dict = {}
    if cobs:
        from api.src.auth.models import User
        u_res = await db.execute(select(User.id, User.nombre).where(User.id.in_(cobs)))
        cob_names = {r[0]: r[1] for r in u_res.all()}

    out = []
    for s in sessions:
        out.append({
            **{c.key: getattr(s, c.key) for c in s.__table__.columns},
            "cobrador_nombre": cob_names.get(s.cobrador_id),
            "liquidation": liqs_by_sid.get(s.id),
        })
    return out


# tipo de item de la liquidacion -> componente de calcular_rendicion (04-06)
_TIPO_COMPONENTE = {
    "cobro": "cobros",
    "cobro_cheque_plazo": "cobros_cheques_plazo",
    "cobro_cheque_devuelto": "cobros_cheques_devueltos",
    "cobro_pagare": "cobros_pagares",
    "otro_ingreso": "otros_ingresos",
    "devolucion": "devoluciones",
    "credito": "credito",
    "deposito": "depositos",
    "gasto": "gastos",
    "pagare_entregado": "pagares",
    "cheque_devuelto": "cheques_devueltos",
    "pago_proveedor": "pagos_proveedores",
    "anticipo": "anticipos",
}


def compute_auth_snapshot(
    items: list,
    efectivo_declarado: Decimal,
    pagares_declarado: Decimal,
    descuentos_autorizados: Decimal,
) -> tuple[dict, str, bool]:
    """Reglas 04-09 / 02-16: snapshot determinístico de montos que requieren autorización previa."""
    def _sum_tipo(t_name: str) -> int:
        tot = Decimal(0)
        for it in items:
            d = it if isinstance(it, dict) else it.model_dump()
            if d.get("tipo") == t_name:
                tot += Decimal(str(d.get("monto") or 0))
        return int(abs(tot))

    snap = {
        "anticipos": _sum_tipo("anticipo"),
        "pagares": int(abs(Decimal(str(pagares_declarado or 0)))) + _sum_tipo("pagare_entregado"),
        "gastos": _sum_tipo("gasto"),
        "otros_ingresos": _sum_tipo("otro_ingreso"),
        "pagos_proveedores": _sum_tipo("pago_proveedor"),
        "descuentos": int(abs(Decimal(str(descuentos_autorizados or 0)))),
        "efectivo_negativo": int(abs(Decimal(str(efectivo_declarado)))) if Decimal(str(efectivo_declarado or 0)) < 0 else 0,
    }
    requiere = any(v > 0 for v in snap.values())
    digest = hashlib.sha256(json.dumps(snap, sort_keys=True).encode("utf-8")).hexdigest()
    return snap, digest, requiere


async def request_preclose_authorization(
    db: AsyncSession,
    company_id: str,
    session_id: str,
    user_id: str,
    data: PreCloseAuthRequest,
) -> RouteSessionAuthorization:
    session = await db.get(RouteSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Sesión no encontrada")
    snap = {
        "anticipos": int(abs(Decimal(str(data.anticipos or 0)))),
        "pagares": int(abs(Decimal(str(data.pagares or 0)))),
        "gastos": int(abs(Decimal(str(data.gastos or 0)))),
        "otros_ingresos": int(abs(Decimal(str(data.otros_ingresos or 0)))),
        "pagos_proveedores": int(abs(Decimal(str(data.pagos_proveedores or 0)))),
        "descuentos": int(abs(Decimal(str(data.descuentos or 0)))),
        "efectivo_negativo": int(abs(Decimal(str(data.efectivo_negativo or 0)))),
    }
    digest = hashlib.sha256(json.dumps(snap, sort_keys=True).encode("utf-8")).hexdigest()
    auth = RouteSessionAuthorization(
        company_id=company_id,
        route_session_id=session.id,
        snapshot_hash=digest,
        snapshot_montos=snap,
        estado="pendiente",
        solicitado_por=user_id,
        observaciones=data.observaciones,
    )
    session.requiere_autorizacion = True
    db.add(auth)
    await db.commit()
    await db.refresh(auth)
    return auth


async def approve_preclose_authorization(
    db: AsyncSession,
    auth_id: str,
    supervisor_id: str,
    observaciones: str = "",
) -> RouteSessionAuthorization:
    auth = await db.get(RouteSessionAuthorization, auth_id)
    if not auth:
        raise HTTPException(status_code=404, detail="Autorización no encontrada")
    if auth.estado != "pendiente":
        raise HTTPException(status_code=409, detail=f"La autorización ya está '{auth.estado}'")
    if str(auth.solicitado_por) == str(supervisor_id):
        raise HTTPException(status_code=403, detail="La autorización previa debe aprobarla otra persona")
    auth.estado = "autorizada"
    auth.autorizado_por = supervisor_id
    auth.autorizado_at = datetime.now(tz=timezone.utc)
    if observaciones:
        auth.observaciones = observaciones
    await db.commit()
    await db.refresh(auth)
    return auth


async def virtual_close_session(db: AsyncSession, session_id: str) -> dict:
    """Regla 04-13: precierre / cierre virtual para imprimir la planilla."""
    session = await db.get(RouteSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Sesión no encontrada")
    session.cierre_virtual_at = datetime.now(tz=timezone.utc)
    await db.commit()
    return await get_route_session_detail(db, session_id)


async def list_pending_authorizations(db: AsyncSession, company_id: str) -> dict:
    """Regla 04-14: bandeja de autorizaciones previas y liquidaciones pendientes."""
    pre = (await db.execute(
        select(RouteSessionAuthorization)
        .where(RouteSessionAuthorization.company_id == company_id, RouteSessionAuthorization.estado == "pendiente")
        .order_by(RouteSessionAuthorization.created_at.desc())
    )).scalars().all()
    liq_rows = (await db.execute(
        select(RouteLiquidation, RouteSession.cobrador_id, RouteSession.fecha)
        .join(RouteSession, RouteSession.id == RouteLiquidation.route_session_id)
        .where(RouteSession.company_id == company_id, RouteLiquidation.estado == "pendiente")
        .order_by(RouteLiquidation.created_at.desc())
    )).all()
    return {
        "preclose_authorizations": [
            {**{c.key: getattr(a, c.key) for c in a.__table__.columns}} for a in pre
        ],
        "pending_liquidations": [
            {
                **{c.key: getattr(l, c.key) for c in l.__table__.columns},
                "diferencia": diferencia_liquidacion(l),
                "cobrador_id": str(cob_id),
                "fecha": str(f),
            }
            for l, cob_id, f in liq_rows
        ],
    }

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
    override_supervisor_id: Optional[str] = None,
    diferencia_aprobada_motivo: Optional[str] = None,
) -> RouteLiquidation:
    session = await db.get(RouteSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Sesión no encontrada")
    if session.estado != "abierta":
        raise HTTPException(status_code=409, detail="La sesión no está en estado abierta")

    # Regla 04-08: otros ingresos y egresos requieren cuenta contable por línea.
    for item in items:
        d = item if isinstance(item, dict) else item.model_dump()
        if d.get("tipo") in ("otro_ingreso", "gasto") and not (d.get("account_code") or "").strip():
            raise HTTPException(
                status_code=400,
                detail=f"La línea de tipo '{d.get('tipo')}' requiere cuenta contable (account_code)",
            )

    # Reglas 04-09 / 02-16: autorización previa y hash exacto de montos sensibles.
    _snap, snap_hash, requiere_auth = compute_auth_snapshot(
        items, efectivo_declarado, pagares_declarado, descuentos_autorizados
    )
    if requiere_auth:
        auth_res = await db.execute(
            select(RouteSessionAuthorization)
            .where(
                RouteSessionAuthorization.route_session_id == session.id,
                RouteSessionAuthorization.estado == "autorizada",
            )
            .order_by(RouteSessionAuthorization.autorizado_at.desc())
            .limit(1)
        )
        auth = auth_res.scalar_one_or_none()
        if not auth:
            raise HTTPException(
                status_code=400,
                detail="Requiere autorización previa de supervisor antes de cerrar",
            )
        if auth.snapshot_hash != snap_hash:
            auth.estado = "invalidada"
            await db.commit()
            raise HTTPException(
                status_code=400,
                detail="El monto originalmente autorizado ya no concuerda; solicite nueva autorización",
            )

    liq = RouteLiquidation(
        route_session_id=session_id,
        efectivo_declarado=efectivo_declarado,
        cheques_declarado=cheques_declarado,
        pagares_declarado=pagares_declarado,
        nc_aplicadas=nc_aplicadas,
        descuentos_autorizados=descuentos_autorizados,
        diferencia_aprobada_por=override_supervisor_id,
        diferencia_aprobada_motivo=diferencia_aprobada_motivo,
        estado="pendiente",
    )
    db.add(liq)
    await db.flush()

    for item in items:
        d = item if isinstance(item, dict) else item.model_dump()
        db.add(RouteLiquidationItem(
            liquidation_id=liq.id,
            tipo=d["tipo"],
            numero=d["numero"],
            banco=d.get("banco"),
            monto=d["monto"],
            customer_id=d.get("customer_id"),
            vencimiento=d.get("vencimiento"),
            account_code=d.get("account_code"),
            account_name=d.get("account_name"),
        ))
    await db.flush()

    rendicion = calcular_rendicion(await movimientos_sesion(db, session))
    liq.efectivo_esperado = rendicion["total"]
    liq.total_cobrado_ar = rendicion["cobros"]

    # Reglas 04-10 / 05-26: tope configurable de diferencia (default Gs 100.000).
    diff = abs(diferencia_liquidacion(liq))
    if diff > Decimal("100000"):
        max_diff = Decimal("100000")
        cfg_res = await db.execute(
            text("SELECT config->>'caja_max_diferencia' FROM companies WHERE id = :cid"),
            {"cid": str(session.company_id)},
        )
        raw_max = cfg_res.scalar_one_or_none()
        if raw_max is not None and str(raw_max).strip() != "":
            try:
                max_diff = Decimal(str(raw_max))
            except Exception:
                max_diff = Decimal("100000")
        if diff > max_diff and not override_supervisor_id:
            raise HTTPException(
                status_code=400,
                detail=f"La diferencia ({int(diff):,}) supera el límite permitido de Gs {int(max_diff):,}; requiere aprobación de supervisor".replace(",", "."),
            )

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
    diff = diferencia_liquidacion(liq)
    if diff != 0 and session and session.closed_by and str(session.closed_by) == str(supervisor_id):
        raise HTTPException(status_code=403, detail="Un faltante o sobrante lo aprueba otro supervisor, no quien cerró la caja")
    liq.estado = "autorizada"
    liq.supervisor_id = supervisor_id
    liq.fecha_autorizacion = datetime.now(tz=timezone.utc)
    # Regla 04-12: faltante o sobrante va a la cuenta corriente del empleado.
    if diff != 0 and session is not None:
        mov = EmployeeAccountMovement(
            company_id=session.company_id,
            employee_user_id=session.cobrador_id,
            tipo="faltante" if diff < 0 else "sobrante",
            signo="debito" if diff < 0 else "credito",
            monto=abs(diff),
            route_session_id=session.id,
            liquidation_id=liq.id,
            concepto=f"{'Faltante' if diff < 0 else 'Sobrante'} cierre de caja {session.fecha}",
            created_by=supervisor_id,
        )
        db.add(mov)
        await db.flush()
        liq.employee_account_entry_id = mov.id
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
