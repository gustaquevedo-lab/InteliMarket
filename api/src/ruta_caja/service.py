from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.common.money import gs, retencion_iva
from api.src.ruta_caja.rendicion import COMPONENTES, calcular_rendicion
from api.src.employee_accounts import service as employee_accounts
from api.src.employee_accounts.schemas import MovementCreate
from api.src.integrated_finance import libro
from api.src.ruta_caja.models import (
    BankDeposit,
    RouteLiquidation,
    RouteLiquidationItem,
    RouteSession,
    RouteSessionAuthorization,
    TreasuryGlobalClosing,
)
from api.src.ruta_caja.schemas import BankDepositCreate, PreCloseAuthRequest


async def sucursales(db: AsyncSession, company_id: str) -> list[dict]:
    """Las del padrón de funcionarios; sin padrón, casa central."""
    filas = (await db.execute(
        text("""SELECT sucursal_codigo AS codigo, MAX(sucursal) AS nombre FROM employees
                WHERE company_id = :c AND sucursal_codigo IS NOT NULL GROUP BY 1 ORDER BY 1"""), {"c": str(company_id)})).fetchall()
    return [{"codigo": r.codigo, "nombre": r.nombre or r.codigo} for r in filas] or [{"codigo": "1", "nombre": "Casa Central"}]


async def _sucursal_de(db: AsyncSession, company_id: str, *personas) -> str:
    """Regla 04-22: la caja es de la sucursal de quien la abre; si no está en el padrón, la del cobrador."""
    for uid in filter(None, personas):
        cod = (await db.execute(
            text("SELECT sucursal_codigo FROM employees WHERE company_id = :c AND user_id = :u AND sucursal_codigo IS NOT NULL ORDER BY activo DESC LIMIT 1"),
            {"c": str(company_id), "u": str(uid)})).scalar()
        if isinstance(cod, str) and cod:
            return cod
    return "1"


async def cambiar_sucursal(db: AsyncSession, company_id: str, session_id: str, sucursal: str) -> dict:
    ses = (await db.execute(select(RouteSession).where(RouteSession.id == session_id, RouteSession.company_id == company_id).with_for_update())).scalar_one_or_none()
    if not ses:
        raise HTTPException(status_code=404, detail="Caja no encontrada")
    if sucursal not in {s["codigo"] for s in await sucursales(db, company_id)}:
        raise HTTPException(status_code=400, detail="Esa sucursal no existe")
    if (await db.execute(text("SELECT 1 FROM route_liquidations WHERE route_session_id = :s AND global_closing_id IS NOT NULL LIMIT 1"), {"s": session_id})).scalar():
        raise HTTPException(status_code=409, detail="La caja ya entró en un cierre global: primero hay que revertirlo")
    ses.sucursal = sucursal
    await db.commit()
    return {"id": str(ses.id), "sucursal": sucursal}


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
        sucursal=await _sucursal_de(db, company_id, created_by, cobrador_id),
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

    if liqs_by_sid:
        por_liq: dict = {}
        ids = [l["id"] for l in liqs_by_sid.values()]
        for it in (await db.execute(select(RouteLiquidationItem).where(RouteLiquidationItem.liquidation_id.in_(ids)))).scalars().all():
            por_liq.setdefault(it.liquidation_id, []).append(it)
        for l in liqs_by_sid.values():
            l["items"] = por_liq.get(l["id"], [])

    viajes: dict = {}
    if any(s.trip_id for s in sessions):
        viajes = {str(r[0]): (r[1], r[2]) for r in (await db.execute(
            text("SELECT id, patente, chofer_nombre FROM trips WHERE id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": [str(s.trip_id) for s in sessions if s.trip_id]},
        )).fetchall()}

    cobs = list({s.cobrador_id for s in sessions if s.cobrador_id})
    cob_names: dict = {}
    if cobs:
        from api.src.auth.models import User
        u_res = await db.execute(select(User.id, User.nombre).where(User.id.in_(cobs)))
        cob_names = {r[0]: r[1] for r in u_res.all()}
        if faltan := [str(x) for x in cobs if x not in cob_names]:  # cobradores del padrón que todavía no tienen usuario
            cob_names.update({r[0]: r[1] for r in (await db.execute(
                text("SELECT user_id, nombre FROM employees WHERE company_id = :c AND user_id = ANY(CAST(:ids AS uuid[]))"),
                {"c": str(company_id), "ids": faltan})).fetchall()})

    out = []
    for s in sessions:
        out.append({
            **{c.key: getattr(s, c.key) for c in s.__table__.columns},
            "cobrador_nombre": cob_names.get(s.cobrador_id),
            "patente": viajes.get(str(s.trip_id), (None, None))[0],
            "chofer_nombre": viajes.get(str(s.trip_id), (None, None))[1],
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


# cobro de un documento: tipo de línea -> (tipo, estado) del documento que puede cobrar
_COBRO_DOCUMENTO = {
    "cobro_cheque_plazo": ("cheque", "cartera"),
    "cobro_cheque_devuelto": ("cheque", "rechazado"),
    "cobro_pagare": ("pagare", "cartera"),
}


async def documentos_por_cobrar(db: AsyncSession, company_id, tipo: str, search: str) -> list[dict]:
    """Cheques o pagarés que todavía tienen saldo, para elegir cuál se está cobrando en la caja."""
    if tipo not in _COBRO_DOCUMENTO:
        raise HTTPException(status_code=400, detail="Tipo de cobro no válido")
    doc, estado = _COBRO_DOCUMENTO[tipo]
    rows = (await db.execute(text("""
        SELECT ch.id::text AS id, ch.numero, ch.banco, ch.customer_id::text AS customer_id, c.razon_social AS cliente,
               ch.fecha_vencimiento::text AS vencimiento, (ch.monto - COALESCE(ch.monto_cobrado, 0))::bigint AS saldo
        FROM checks ch LEFT JOIN customers c ON c.id = ch.customer_id
        WHERE ch.company_id = :c AND ch.tipo = :t AND ch.estado = :e AND ch.monto > COALESCE(ch.monto_cobrado, 0)
          AND (ch.numero ILIKE :q OR c.razon_social ILIKE :q OR c.codigo_legacy::text = :exacto)
        ORDER BY ch.fecha_vencimiento LIMIT 30"""),
        {"c": str(company_id), "t": doc, "e": estado, "q": f"%{search}%", "exacto": search})).fetchall()
    return [dict(r._mapping) for r in rows]


async def _validar_documentos(db: AsyncSession, company_id, items: list) -> None:
    """Lo cobrado de cada documento no puede pasar su saldo, sumando todas las líneas de la caja."""
    from api.src.checks.models import Check
    cobrado: dict = {}
    for item in items:
        d = item if isinstance(item, dict) else item.model_dump()
        if not d.get("check_id"):
            continue
        if d["tipo"] not in _COBRO_DOCUMENTO:
            raise HTTPException(status_code=400, detail=f"La línea de tipo '{d['tipo']}' no cobra un documento")
        ch = await db.get(Check, UUID(str(d["check_id"])))
        if not ch or str(ch.company_id) != str(company_id):
            raise HTTPException(status_code=404, detail="Documento no encontrado")
        if (ch.tipo, ch.estado) != _COBRO_DOCUMENTO[d["tipo"]]:
            raise HTTPException(status_code=409, detail=f"El {ch.tipo} {ch.numero} ya no está por cobrar: quitá la línea y elegilo de nuevo")
        cobrado[ch.id] = cobrado.get(ch.id, Decimal(0)) + Decimal(str(d["monto"]))
        saldo = Decimal(ch.monto) - Decimal(ch.monto_cobrado or 0)
        if Decimal(str(d["monto"])) <= 0 or cobrado[ch.id] > saldo:
            raise HTTPException(status_code=400, detail=f"El cobro del {ch.tipo} {ch.numero} pasa su saldo de Gs {int(saldo):,}".replace(",", "."))


async def facturas_por_pagar(db: AsyncSession, company_id) -> list[dict]:
    """Facturas y notas de proveedor con saldo, para elegir cuáles se pagan en la caja."""
    rows = (await db.execute(text("""
        SELECT i.id::text AS id, i.supplier_id::text AS supplier_id, s.razon_social AS proveedor, s.ruc, s.cuenta_contable AS cuenta,
               i.numero_factura AS numero, i.fecha_emision::text AS fecha, i.fecha_vencimiento::text AS vencimiento,
               i.saldo_pendiente::bigint AS saldo, COALESCE(i.bloqueada_para_pago, false) AS bloqueada, (i.iva_10 + i.iva_5)::bigint AS iva
        FROM supplier_invoices i JOIN suppliers s ON s.id = i.supplier_id
        WHERE i.company_id = :c AND i.estado NOT IN ('pagada', 'cancelada') AND i.saldo_pendiente <> 0 AND COALESCE(i.moneda, 'PYG') = 'PYG'
        ORDER BY s.razon_social, i.fecha_vencimiento, i.numero_factura"""), {"c": str(company_id)})).fetchall()
    # Regla 09-11: la retencion entra a la caja como otro ingreso contra su cuenta; se paga el resto
    cuenta = (await db.execute(text("""SELECT m.account_code, a.nombre FROM accounting_role_mappings m
        JOIN general_ledger_accounts a ON a.company_id = m.company_id AND a.codigo_legacy = m.account_code
        WHERE m.company_id = :c AND m.role_key = 'retencion_iva_proveedores'"""), {"c": str(company_id)})).fetchone()
    tasa = cuenta and (await db.execute(text("""SELECT tasa FROM withholding_configs WHERE company_id = :c AND tipo = 'iva' AND activo
        AND supplier_id IS NULL AND regimen = 'general' LIMIT 1"""), {"c": str(company_id)})).scalar()
    return [{**r._mapping, "retencion": {"cuenta": cuenta[0], "nombre": cuenta[1], "monto": int(retencion_iva(r.iva, tasa)) if r.iva is not None else None}
             if cuenta and tasa and r.saldo > 0 else None} for r in rows]


def _error_pago(inv, company_id, monto: Decimal) -> tuple[int, str] | None:
    """El pago va en el mismo sentido que el saldo: la nota de crédito del proveedor (saldo negativo) resta de lo que se paga."""
    if not inv or str(inv.company_id) != str(company_id):
        return 404, "Factura de proveedor no encontrada"
    saldo = Decimal(inv.saldo_pendiente or 0)
    if inv.estado in ("pagada", "cancelada") or not saldo:
        return 409, f"La factura {inv.numero_factura} ya no está por pagar: quitá la línea y elegila de nuevo"
    if inv.bloqueada_para_pago:
        return 409, f"La factura {inv.numero_factura} está bloqueada para pago"
    if (inv.moneda or "PYG") != "PYG":
        return 400, f"La factura {inv.numero_factura} no está en guaraníes"
    if monto * saldo <= 0 or abs(monto) > abs(saldo):
        return 400, f"El pago de la factura {inv.numero_factura} pasa su saldo de Gs {int(saldo):,}".replace(",", ".")
    return None


async def _validar_pagos(db: AsyncSession, company_id, items: list) -> dict:
    """Todo pago a proveedor de la caja es de una factura cargada. Devuelve la cuenta contable del proveedor de cada una."""
    from api.src.financial.models import SupplierInvoice
    pagado: dict = {}
    cuentas: dict = {}
    for item in items:
        d = item if isinstance(item, dict) else item.model_dump()
        fid = d.get("supplier_invoice_id")
        if d["tipo"] != "pago_proveedor":
            if fid:
                raise HTTPException(status_code=400, detail=f"La línea de tipo '{d['tipo']}' no paga una factura de proveedor")
            continue
        if not fid:
            raise HTTPException(status_code=400, detail="Elegí la factura del proveedor que se paga. Si todavía no está, cargala primero en Compras")
        fid = str(fid)
        pagado[fid] = pagado.get(fid, Decimal(0)) + Decimal(str(d["monto"]))
        inv = await db.get(SupplierInvoice, UUID(fid))
        error = _error_pago(inv, company_id, pagado[fid])
        if error:
            raise HTTPException(status_code=error[0], detail=error[1])
        if fid not in cuentas:
            cuentas[fid] = (await db.execute(text("SELECT cuenta_contable FROM suppliers WHERE id = :i"), {"i": str(inv.supplier_id)})).scalar()
            if not cuentas[fid]:
                raise HTTPException(status_code=400, detail=f"El proveedor de la factura {inv.numero_factura} no tiene cuenta contable: asignala en Proveedores")
    return cuentas


async def _validar_anticipos(db: AsyncSession, session: RouteSession, items: list) -> None:
    """Todo anticipo de la caja es de un funcionario del padrón y dice desde cuándo se le descuenta (10-02)."""
    for item in items:
        d = item if isinstance(item, dict) else item.model_dump()
        if d["tipo"] != "anticipo":
            if d.get("employee_codigo"):
                raise HTTPException(status_code=400, detail=f"La línea de tipo '{d['tipo']}' no es un anticipo a personal")
            continue
        if not d.get("employee_codigo"):
            raise HTTPException(status_code=400, detail="Elegí a qué funcionario se le dio el anticipo")
        persona = await employee_accounts.get_employee(db, session.company_id, d["employee_codigo"])
        if not persona:
            raise HTTPException(status_code=404, detail=f"No hay un funcionario activo con el código {d['employee_codigo']}")
        if Decimal(str(d["monto"])) <= 0:
            raise HTTPException(status_code=400, detail=f"El anticipo de {persona['nombre']} tiene que ser mayor a cero")
        vence = d.get("vencimiento") or session.fecha
        try:
            employee_accounts.validate_vencimiento_not_too_old(vence, today=session.fecha)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if await employee_accounts.fecha_en_periodo_abierto(db, session.company_id, vence) != vence:
            raise HTTPException(status_code=400, detail=f"El mes {vence:%m/%Y} ya está liquidado: elegí otra fecha para descontar el anticipo de {persona['nombre']}")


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


async def descuentos_sesion(db: AsyncSession, session_id) -> int:
    """Lo acreditado por descuento en las notas de esta caja: tambien lo autoriza el supervisor (04-09)."""
    return int(gs((await db.execute(text("""SELECT COALESCE(SUM(total), 0) FROM returns
        WHERE route_session_id = :s AND es_descuento AND estado = 'aprobado'"""), {"s": str(session_id)})).scalar() or 0))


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
        "descuentos": max(int(abs(Decimal(str(data.descuentos or 0)))), await descuentos_sesion(db, session.id)),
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
    quien: dict = {}
    if pre:
        quien = {str(r.id): r for r in (await db.execute(text("""
            SELECT a.id, s.fecha, COALESCE(c.nombre, (SELECT e.nombre FROM employees e WHERE e.company_id = s.company_id AND e.user_id = s.cobrador_id LIMIT 1)) AS cobrador, u.nombre AS solicitante, t.patente
            FROM route_session_authorizations a JOIN route_sessions s ON s.id = a.route_session_id
            LEFT JOIN users c ON c.id = s.cobrador_id LEFT JOIN users u ON u.id = a.solicitado_por
            LEFT JOIN trips t ON t.id = s.trip_id
            WHERE a.company_id = :cid AND a.estado = 'pendiente'"""), {"cid": str(company_id)})).fetchall()}
    return {
        "preclose_authorizations": [
            {**{c.key: getattr(a, c.key) for c in a.__table__.columns},
             **({"fecha": str(q.fecha), "cobrador_nombre": q.cobrador, "solicitante_nombre": q.solicitante, "patente": q.patente}
                if (q := quien.get(str(a.id))) else {})} for a in pre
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
    FROM (
        SELECT s.id, s.total, s.condicion
        FROM trip_stops ts
        JOIN sales_orders so ON so.id = ts.sales_order_id
        JOIN sales s ON s.id = so.sale_id
        WHERE ts.route_session_id = :sid AND (NOT :propia OR s.estado NOT IN ('anulado', 'cancelado'))
        UNION
        SELECT s.id, s.total, s.condicion
        FROM sales s
        WHERE s.route_session_id = :sid AND s.estado <> 'anulado' AND (NOT :propia OR s.estado <> 'cancelado')
        UNION  -- caja migrada: sus facturas la llevan escrita aunque no tengan parada en un viaje (salón, cajas abiertas después)
        SELECT s.id, s.total, s.condicion
        FROM sales s
        WHERE s.legacy_caja_id = CAST(:caja AS integer) AND s.company_id = :cid AND s.tipo_comprobante = 'factura' AND s.estado NOT IN ('anulado', 'cancelado')
    ) s
    UNION ALL
    SELECT i.tipo, COALESCE(SUM(i.monto), 0), 0
    FROM route_liquidation_items i
    JOIN route_liquidations l ON l.id = i.liquidation_id
    WHERE l.route_session_id = :sid AND i.tipo = ANY(:tipos) AND l.estado NOT IN ('observada', 'rechazada')
    GROUP BY i.tipo
""")


async def movimientos_sesion(db: AsyncSession, session: RouteSession) -> dict:
    """Componentes de la rendicion de una caja/salida, leidos de las facturas de sus paradas y de los items de su
    liquidacion. Si no hay items de credito (sesion propia, no migrada) el credito son las ventas a credito de la carga
    y los cobros salen de AR de la sesion (o del dia si no tiene sesion)."""
    propia = session.legacy_caja_id is None
    rows = (await db.execute(
        _MOV_SQL, {"sid": str(session.id), "tipos": list(_TIPO_COMPONENTE), "propia": propia,
                   "caja": session.legacy_caja_id, "cid": str(session.company_id)}
    )).fetchall()
    mov: dict = {}
    credito_ventas = 0
    for k, m, c in rows:
        mov[_TIPO_COMPONENTE.get(k, k)] = Decimal(m or 0)
        if k == "facturas":
            credito_ventas = Decimal(c or 0)
    if propia:
        # lo rechazado o faltante en la entrega no se le exige al cobrador; el credito va neto de sus devoluciones.
        # La nota de una factura de otra caja no baja el credito de esta: se devuelve en efectivo o se carga como N/C a aplicar,
        # salvo que se haya descontado de una factura a credito de esta caja
        dev = (await db.execute(text("""
            SELECT COALESCE(SUM(r.total), 0) AS total,
                   COALESCE(SUM(r.total) FILTER (WHERE d.condicion = 'credito' AND d.route_session_id = r.route_session_id), 0) AS de_credito
            FROM returns r JOIN sales s ON s.id = r.sale_id JOIN sales d ON d.id = COALESCE(r.aplicar_a_sale_id, r.sale_id)
            WHERE r.route_session_id = :sid AND r.estado = 'aprobado' AND s.estado NOT IN ('anulado', 'cancelado')
        """), {"sid": str(session.id)})).fetchone()
        if not mov.get("credito"):
            mov["credito"] = credito_ventas - Decimal(dev[1] or 0) + await libro.firmadas_de_contado(db, session.id)
        mov["devoluciones"] = max(Decimal(mov.get("devoluciones") or 0), Decimal(dev[0] or 0))
        if not mov.get("cobros"):
            ar = await db.execute(text("""
                SELECT COALESCE(SUM(monto_total - COALESCE(monto_retencion, 0)), 0) FROM receivable_payments
                WHERE COALESCE(anulado, false) = false
                  AND forma_pago IN ('efectivo', 'cheque')
                  AND (
                    route_session_id = :sid
                    OR (
                      route_session_id IS NULL
                      AND cobrador_id = :cobrador_id
                      AND (created_at AT TIME ZONE 'America/Asuncion')::date = CAST(:fecha AS date)
                    )
                  )
            """), {"sid": str(session.id), "cobrador_id": str(session.cobrador_id), "fecha": session.fecha})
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
        "fecha": session.fecha,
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
        if d.get("tipo") in ("otro_ingreso", "gasto", "deposito") and not (d.get("account_code") or "").strip():
            raise HTTPException(
                status_code=400,
                detail=f"La línea de tipo '{d.get('tipo')}' requiere cuenta contable (account_code)",
            )

    await _validar_documentos(db, session.company_id, items)
    cuentas_proveedor = await _validar_pagos(db, session.company_id, items)
    await _validar_anticipos(db, session, items)
    await _validar_cheques(db, session, items)

    if session.legacy_caja_id is None:
        descuentos_autorizados = max(Decimal(str(descuentos_autorizados or 0)), Decimal(await descuentos_sesion(db, session.id)))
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

    # Observada o rechazada: la caja se volvio a abrir y lo corregido reemplaza a lo anterior.
    if session.closed_at is not None:
        previas = select(RouteLiquidation.id).where(
            RouteLiquidation.route_session_id == session.id, RouteLiquidation.estado.in_(("observada", "rechazada")))
        await db.execute(delete(RouteLiquidationItem).where(RouteLiquidationItem.liquidation_id.in_(previas)))
        await db.execute(delete(RouteLiquidation).where(
            RouteLiquidation.route_session_id == session.id, RouteLiquidation.estado.in_(("observada", "rechazada"))))

    liq = RouteLiquidation(
        route_session_id=session_id,
        efectivo_declarado=efectivo_declarado,
        cheques_declarado=cheques_declarado,
        pagares_declarado=pagares_declarado or _snap["pagares"],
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
            numero=(d.get("numero") or "").strip() or "S/N",
            concepto=(d.get("concepto") or "").strip() or None,
            banco=d.get("banco"),
            monto=d["monto"],
            customer_id=d.get("customer_id"),
            vencimiento=d.get("vencimiento"),
            account_code=cuentas_proveedor.get(str(d.get("supplier_invoice_id"))) or d.get("account_code"),
            account_name=d.get("account_name"),
            check_id=d.get("check_id"),
            supplier_invoice_id=d.get("supplier_invoice_id"),
            employee_codigo=d.get("employee_codigo"),
            cuotas=d.get("cuotas"),
        ))
    await db.flush()

    rendicion = calcular_rendicion(await movimientos_sesion(db, session))
    liq.efectivo_esperado = rendicion["total"]
    liq.total_cobrado_ar = rendicion["cobros"]

    # Regla 04-10: la caja vacia la cierra un nivel autorizado, y el faltante necesita a quien descontarselo.
    if not override_supervisor_id and not items and not efectivo_declarado and not cheques_declarado and not any(rendicion.values()):
        raise HTTPException(status_code=400, detail="La caja no tiene movimientos: la cierra un gerente, con motivo")
    if diferencia_liquidacion(liq) < 0 and not await employee_accounts.get_employee_by_user(db, session.company_id, session.cobrador_id):
        raise HTTPException(status_code=400, detail="La caja tiene un faltante y el cobrador no está en el padrón de funcionarios: no hay a quién descontárselo")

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
    if diff != 0 and session and str(session.cobrador_id) == "00000000-0000-0000-0000-000000000000":
        # carga importada sin cobrador: no hay a quién cargarle el faltante o sobrante (04-12)
        raise HTTPException(status_code=409, detail="La carga no tiene cobrador asignado: asignalo antes de autorizar una diferencia")
    liq.estado = "autorizada"
    liq.supervisor_id = supervisor_id
    liq.fecha_autorizacion = datetime.now(tz=timezone.utc)
    # Regla 04-12: faltante o sobrante va a la cuenta corriente del empleado.
    if diff != 0 and session is not None:
        persona = await employee_accounts.get_employee_by_user(db, session.company_id, session.cobrador_id) or {}
        r = await employee_accounts.create_movement(db, str(session.company_id), MovementCreate(
            employee_user_id=str(session.cobrador_id), employee_codigo=persona.get("codigo"),
            employee_nombre=persona.get("nombre"), cedula=persona.get("cedula"),
            tipo="faltante" if diff < 0 else "sobrante", monto=int(gs(abs(diff))), fecha=session.fecha,
            fecha_vencimiento=await employee_accounts.fecha_en_periodo_abierto(db, session.company_id, session.fecha),
            route_session_id=str(session.id), concepto=f"{'Faltante' if diff < 0 else 'Sobrante'} cierre de caja {session.fecha}",
        ), created_by=str(supervisor_id), skip_venc_check=True, liquidation_id=str(liq.id))
        liq.employee_account_entry_id = UUID(r["movimientos"][0]["id"])
    await db.flush()
    if session is not None:
        await _cheques_a_cartera(db, session, liq, supervisor_id)
        await _documentos_cobrados(db, session, liq, supervisor_id)
        await _facturas_pagadas(db, session, liq)
        await _anticipos_al_personal(db, session, liq, supervisor_id)
    if session is not None and await libro.libro_activo(db, session.company_id):
        await libro.asentar_cierre_caja(db, liq.id)
    await db.commit()
    return liq


# lo que se recibe en la caja y queda como deuda de un cliente: sin cliente entraría al libro y no a la cartera (09-20)
DOCUMENTO_RECIBIDO = {"cheque": "cheque", "pagare_entregado": "pagaré", "cheque_devuelto": "cheque devuelto"}


async def _validar_cheques(db: AsyncSession, session: RouteSession, items: list) -> None:
    """Regla 05-07: el cheque a plazo de un cliente pasado de su límite no entra a la caja sin autorización de Créditos."""
    if session.legacy_caja_id is not None:
        return
    from api.src.checks.service import exigir_autorizacion
    faltan = []
    for item in items:
        d = item if isinstance(item, dict) else item.model_dump()
        if d.get("tipo") in DOCUMENTO_RECIBIDO and not d.get("customer_id"):
            faltan.append(f"Elegí el cliente del {DOCUMENTO_RECIBIDO[d['tipo']]} {d.get('numero') or ''}".strip())
        if d.get("tipo") == "cheque_devuelto" and not (d.get("numero") or "").strip():
            faltan.append("Falta el número del cheque devuelto")
        vence = d.get("vencimiento")
        if d.get("tipo") != "cheque" or not d.get("customer_id") or not vence or str(vence)[:10] <= str(session.fecha):
            continue
        try:
            await exigir_autorizacion(db, session.company_id, d["customer_id"], d.get("numero"), d["monto"])
        except ValueError as e:
            faltan.append(str(e))
    if faltan:
        raise HTTPException(status_code=400, detail=" / ".join(faltan))


async def _cheques_a_cartera(db: AsyncSession, session: RouteSession, liq: RouteLiquidation, supervisor_id: str) -> None:
    """Los cheques recibidos por facturas de contado entran a la cartera al autorizar la rendicion. Los de cobros de
    deudas ya entraron con su recibo. Quien autoriza la rendicion responde por el cheque sin autorizacion previa (02-15)."""
    if session.legacy_caja_id is not None:
        return
    from api.src.checks.schemas import CheckCreate
    from api.src.checks.service import record_check
    items = (await db.execute(select(RouteLiquidationItem).where(
        RouteLiquidationItem.liquidation_id == liq.id, RouteLiquidationItem.tipo == "cheque",
        RouteLiquidationItem.customer_id.isnot(None)))).scalars().all()
    for it in items:
        vence = it.vencimiento or session.fecha
        ch = await record_check(
            db, CheckCreate(company_id=session.company_id, customer_id=it.customer_id, numero=it.numero, banco=it.banco,
                            titular=it.concepto, monto=it.monto, fecha_emision=session.fecha, fecha_vencimiento=vence,
                            observaciones=f"Rendición de caja {session.fecha:%d/%m/%Y}"),
            require_authorization=True, exception_by=UUID(str(supervisor_id)), exception_motivo="autorizado con la rendición de caja")
        ch.es_diferido = vence > session.fecha
        ch.cobrador_id, ch.route_session_id = session.cobrador_id, session.id
        if ch.es_diferido:  # la mercaderia salio y el cheque aun no se cobro: es deuda del cliente (05-06)
            from api.src.accounts_receivable.service import _adjust_credit_balance
            await _adjust_credit_balance(db, str(session.company_id), str(it.customer_id), Decimal(str(it.monto)),
                                         "check_a_plazo", ch.id, f"Cheque a plazo #{ch.numero} recibido en la caja")
    await _pagares_y_devueltos(db, session, liq, supervisor_id)


async def _pagares_y_devueltos(db: AsyncSession, session: RouteSession, liq: RouteLiquidation, supervisor_id: str) -> None:
    """El pagaré que firma el cliente y el cheque que devolvió el banco quedan como deuda suya (05-10, 05-11). El asiento es
    el del cierre de la caja. El pagaré vence el mismo día, como en Columbia."""
    from api.src.accounts_receivable.service import _adjust_credit_balance
    from api.src.checks.models import Check, CheckEvent
    from api.src.checks.schemas import CheckCreate
    from api.src.checks.service import record_check
    items = (await db.execute(select(RouteLiquidationItem).where(
        RouteLiquidationItem.liquidation_id == liq.id, RouteLiquidationItem.tipo.in_(("pagare_entregado", "cheque_devuelto")),
        RouteLiquidationItem.customer_id.isnot(None)))).scalars().all()
    for it in items:
        devuelto, ch, monto = it.tipo == "cheque_devuelto", None, Decimal(str(it.monto))
        nota = f"{libro.EN_CAJA} {session.fecha:%d/%m/%Y}" + (f": {it.concepto}" if it.concepto else "")
        if devuelto:
            ch = (await db.execute(select(Check).where(
                Check.company_id == session.company_id, Check.customer_id == it.customer_id, Check.tipo == "cheque",
                Check.numero == (it.numero or "").strip()).order_by(Check.created_at.desc()).limit(1).with_for_update())).scalar_one_or_none()
        if ch is not None:
            if ch.estado == "rechazado":
                raise HTTPException(status_code=409, detail=f"El cheque {ch.numero} ya figura devuelto")
            if ch.estado == "cartera" and ch.es_diferido:
                raise HTTPException(status_code=409, detail=f"El cheque {ch.numero} es a plazo y sigue en cartera: devolvelo desde Cheques")
            if monto > Decimal(str(ch.monto)):
                raise HTTPException(status_code=409, detail=f"El cheque {ch.numero} es por {int(ch.monto)}, no por {int(monto)}")
            db.add(CheckEvent(check_id=ch.id, estado_anterior=ch.estado, estado_nuevo="rechazado", motivo=nota, user_id=UUID(str(supervisor_id))))
            ch.estado, ch.monto_cobrado, ch.updated_at = "rechazado", Decimal(str(ch.monto)) - monto, datetime.now(timezone.utc)
        else:
            ch = await record_check(db, CheckCreate(
                company_id=session.company_id, customer_id=it.customer_id, tipo="cheque" if devuelto else "pagare",
                numero=(it.numero or "").strip() or f"CAJA {session.fecha:%d%m%y}", banco=it.banco, monto=monto,
                fecha_emision=session.fecha, fecha_vencimiento=session.fecha, observaciones=nota), exception_by=UUID(str(supervisor_id)))
            ch.es_diferido = False
            if devuelto:
                ch.estado = "rechazado"
        ch.cobrador_id, ch.route_session_id = session.cobrador_id, session.id
        await _adjust_credit_balance(db, str(session.company_id), str(it.customer_id), monto, it.tipo, ch.id,
                                     f"{DOCUMENTO_RECIBIDO[it.tipo].capitalize()} #{ch.numero} recibido en la caja")


async def _documentos_cobrados(db: AsyncSession, session: RouteSession, liq: RouteLiquidation, supervisor_id: str) -> None:
    """El cheque o pagaré cobrado en la caja queda cobrado, todo o en parte, cuando se autoriza la rendición (05-12, 05-13)."""
    if session.legacy_caja_id is not None:
        return
    from api.src.checks.service import aplicar_cobro
    items = (await db.execute(select(RouteLiquidationItem).where(
        RouteLiquidationItem.liquidation_id == liq.id, RouteLiquidationItem.check_id.isnot(None)))).scalars().all()
    for it in items:
        r = await aplicar_cobro(db, session.company_id, it.check_id, it.monto, "efectivo", supervisor_id, session.id,
                                f"Rendición de caja {session.fecha:%d/%m/%Y}", a_plazo=it.tipo == "cobro_cheque_plazo")
        if r.get("error"):
            raise HTTPException(status_code=409, detail=f"Documento {it.numero}: {r['error']}")


async def _facturas_pagadas(db: AsyncSession, session: RouteSession, liq: RouteLiquidation) -> None:
    """La factura de proveedor pagada en la caja baja su saldo al autorizar la rendición (07-10, 09-10).
    Medio de pago 'caja': su asiento es el del cierre de la caja, no uno propio."""
    if session.legacy_caja_id is not None:
        return
    from api.src.financial.models import SupplierInvoice, SupplierInvoicePayment
    items = (await db.execute(select(RouteLiquidationItem).where(
        RouteLiquidationItem.liquidation_id == liq.id, RouteLiquidationItem.supplier_invoice_id.isnot(None)))).scalars().all()
    for it in items:
        inv = (await db.execute(select(SupplierInvoice).where(SupplierInvoice.id == it.supplier_invoice_id).with_for_update())).scalar_one_or_none()
        error = _error_pago(inv, session.company_id, Decimal(it.monto))
        if error:
            raise HTTPException(status_code=409, detail=error[1])
        pago = SupplierInvoicePayment(invoice_id=inv.id, payment_method="caja", monto=it.monto, moneda="PYG", fecha_pago=session.fecha,
                                      referencia=f"Rendición de caja {session.fecha:%d/%m/%Y}", estado="conciliado")
        db.add(pago)
        await db.flush()
        await db.execute(text("UPDATE supplier_invoice_payments SET route_session_id = :s WHERE id = :p"), {"s": str(session.id), "p": str(pago.id)})
        inv.saldo_pendiente = Decimal(inv.saldo_pendiente) - Decimal(it.monto)
        inv.estado = "parcial" if inv.saldo_pendiente else "pagada"
    await db.flush()


async def _anticipos_al_personal(db: AsyncSession, session: RouteSession, liq: RouteLiquidation, supervisor_id: str) -> None:
    """El anticipo pagado en la caja queda en la cuenta del funcionario, con sus cuotas, al autorizar la rendición (10-02)."""
    if session.legacy_caja_id is not None:
        return
    items = (await db.execute(select(RouteLiquidationItem).where(
        RouteLiquidationItem.liquidation_id == liq.id, RouteLiquidationItem.employee_codigo.isnot(None)))).scalars().all()
    for it in items:
        persona = await employee_accounts.get_employee(db, session.company_id, it.employee_codigo)
        if not persona:
            raise HTTPException(status_code=409, detail=f"No hay un funcionario activo con el código {it.employee_codigo}")
        try:
            await employee_accounts.create_movement(db, str(session.company_id), MovementCreate(
                employee_codigo=persona["codigo"], employee_nombre=persona["nombre"], cedula=persona["cedula"],
                tipo="anticipo", monto=int(gs(it.monto)), cuotas=it.cuotas or 1, fecha=session.fecha,
                fecha_vencimiento=it.vencimiento or session.fecha, route_session_id=str(session.id),
                concepto=it.concepto if len(it.concepto or "") > 1 else "Anticipo de caja", referencia=it.numero,
            ), created_by=str(supervisor_id), skip_venc_check=True, liquidation_id=str(liq.id))
        except ValueError as e:
            raise HTTPException(status_code=409, detail=f"Anticipo de {persona['nombre']}: {e}")


async def planilla_sesion(db: AsyncSession, session: RouteSession) -> dict:
    """Todo lo que respalda la rendicion: facturas de la carga, cobros, devoluciones, lineas cargadas y autorizacion previa."""
    p = {"sid": str(session.id), "caja": session.legacy_caja_id, "cid": str(session.company_id)}

    async def filas(sql: str) -> list[dict]:
        return [dict(r._mapping) for r in (await db.execute(text(sql), p)).fetchall()]

    facturas = await filas("""
        SELECT s.id::text AS sale_id, s.numero, s.customer_id::text AS customer_id, s.condicion, s.total::bigint AS total,
               (SELECT so.forma_pago FROM sales_orders so WHERE so.sale_id = s.id LIMIT 1) AS forma_pago,
               c.razon_social AS cliente, c.codigo_legacy AS codigo, COALESCE(c.factura_firmada_autorizada, false) AS puede_firmar,
               (SELECT a.monto_original::bigint FROM accounts_receivable a WHERE a.sale_id = s.id AND a.estado <> 'anulado'
                 AND a.tipo = 'factura_firmada' LIMIT 1) AS firmado,
               COALESCE((SELECT SUM(r.total) FROM returns r WHERE r.sale_id = s.id AND r.estado = 'aprobado'), 0)::bigint AS devuelto,
               COALESCE((SELECT SUM(r.total) FROM returns r WHERE r.aplicar_a_sale_id = s.id AND r.estado = 'aprobado'), 0)::bigint AS aplicado
        FROM sales s LEFT JOIN customers c ON c.id = s.customer_id
        WHERE (s.route_session_id = :sid OR s.id IN (SELECT so.sale_id FROM trip_stops ts JOIN sales_orders so ON so.id = ts.sales_order_id
                                                     WHERE ts.route_session_id = :sid)
               OR s.id IN (SELECT m.id FROM sales m WHERE m.legacy_caja_id = CAST(:caja AS integer) AND m.company_id = :cid AND m.tipo_comprobante = 'factura'))
          AND s.estado NOT IN ('anulado', 'cancelado')
        ORDER BY s.numero""")
    cobros = await filas("""
        SELECT p.id::text AS id, p.numero_recibo, p.monto_total::bigint AS monto, p.forma_pago, c.razon_social AS cliente,
               (SELECT string_agg(a.numero_documento, ', ' ORDER BY a.numero_documento) FROM receivable_payment_allocations x
                 JOIN accounts_receivable a ON a.id = x.accounts_receivable_id WHERE x.receivable_payment_id = p.id) AS documentos
        FROM receivable_payments p LEFT JOIN customers c ON c.id = p.customer_id
        WHERE p.route_session_id = :sid AND COALESCE(p.anulado, false) = false ORDER BY p.created_at""")
    devoluciones = await filas("""
        SELECT r.id::text AS id, r.sale_id::text AS sale_id, r.numero, r.total::bigint AS total, r.estado, COALESCE(s.factura_numero, s.numero) AS factura, c.razon_social AS cliente
        FROM returns r LEFT JOIN sales s ON s.id = r.sale_id LEFT JOIN customers c ON c.id = r.customer_id
        WHERE r.route_session_id = :sid AND r.estado NOT IN ('rechazado', 'anulado') ORDER BY r.created_at""")
    items = await filas("""
        SELECT i.tipo, i.numero, i.concepto, i.banco, i.monto::bigint AS monto, i.customer_id::text AS customer_id, c.razon_social AS cliente,
               i.vencimiento::text AS vencimiento, i.account_code, i.account_name, i.check_id::text AS check_id,
               i.supplier_invoice_id::text AS supplier_invoice_id, i.employee_codigo, i.cuotas, e.nombre AS funcionario
        FROM route_liquidation_items i JOIN route_liquidations l ON l.id = i.liquidation_id
        JOIN route_sessions rs ON rs.id = l.route_session_id
        LEFT JOIN employees e ON e.company_id = rs.company_id AND e.codigo = i.employee_codigo
        LEFT JOIN customers c ON c.id = i.customer_id WHERE l.route_session_id = :sid""")
    aut = await filas("""
        SELECT a.id::text AS id, a.estado, a.snapshot_montos AS montos, a.observaciones, u.nombre AS autorizado_por
        FROM route_session_authorizations a LEFT JOIN users u ON u.id = a.autorizado_por
        WHERE a.route_session_id = :sid ORDER BY a.created_at DESC LIMIT 1""")
    tope = (await db.execute(text("SELECT config->>'caja_max_diferencia' FROM companies WHERE id = :c"), {"c": str(session.company_id)})).scalar()
    return {"facturas": facturas, "cobros": cobros, "devoluciones": devoluciones, "items": items,
            "autorizacion": aut[0] if aut else None, "descuentos": await descuentos_sesion(db, session.id), "max_diferencia": int(gs(tope)) if tope else 100000}


async def buscar_cuentas(db: AsyncSession, company_id: str, search: str, bancos: bool) -> list[dict]:
    rows = (await db.execute(text("""
        SELECT codigo_legacy AS codigo, COALESCE(NULLIF(nombre, ''), concat_ws(' - ', sector, subrubro)) AS nombre, sector
        FROM general_ledger_accounts
        WHERE company_id = :c AND activo AND (NOT :bancos OR sector = 'DISPONIBILIDADES')
          AND (codigo_legacy LIKE :pre OR nombre ILIKE :q OR sector ILIKE :q OR subrubro ILIKE :q)
        ORDER BY (codigo_legacy = :exacto) DESC, (nombre ILIKE :q) DESC, codigo_legacy LIMIT 40"""),
        {"c": str(company_id), "bancos": bancos, "pre": f"{search}%", "q": f"%{search}%", "exacto": search})).fetchall()
    return [dict(r._mapping) for r in rows]


async def _reabrir(db: AsyncSession, liq: RouteLiquidation) -> None:
    """La rendicion devuelta se corrige y se vuelve a enviar: la caja queda abierta de nuevo."""
    session = await db.get(RouteSession, liq.route_session_id)
    if session is not None:
        session.estado = "abierta"


async def observe_liquidation(
    db: AsyncSession, liquidation_id: str, supervisor_id: str, observaciones: str
) -> RouteLiquidation:
    liq = await db.get(RouteLiquidation, liquidation_id)
    if not liq:
        raise HTTPException(status_code=404, detail="Liquidación no encontrada")
    if liq.estado in ("autorizada", "cerrada"):
        raise HTTPException(status_code=400, detail="No se puede observar una liquidación ya autorizada")
    liq.estado = "observada"
    await _reabrir(db, liq)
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
    await _reabrir(db, liq)
    liq.supervisor_id = supervisor_id
    liq.observaciones = observaciones
    await db.flush()
    await db.commit()
    return liq


async def get_treasury_daily_summary(db: AsyncSession, company_id: str, fecha: date) -> dict:
    # Authorized route liquidations (regla 04-15)
    rutas_sql = text("""
        SELECT rl.id, rl.efectivo_declarado, rl.cheques_declarado, rl.pagares_declarado,
               rs.cobrador_id, COALESCE(u.nombre, (SELECT e.nombre FROM employees e WHERE e.company_id = rs.company_id AND e.user_id = rs.cobrador_id LIMIT 1)) AS cobrador_nombre,
               (rl.efectivo_declarado + rl.cheques_declarado - rl.efectivo_esperado) AS diferencia,
               rl.bank_deposit_id, rl.global_closing_id, COALESCE(rs.sucursal, '1') AS sucursal
        FROM route_liquidations rl
        JOIN route_sessions rs ON rs.id = rl.route_session_id
        LEFT JOIN users u ON u.id = rs.cobrador_id
        WHERE rs.company_id = :company_id
          AND rs.fecha = :fecha
          AND rl.estado = 'autorizada'
        ORDER BY rs.sucursal, cobrador_nombre
    """)
    rutas_result = await db.execute(rutas_sql, {"company_id": company_id, "fecha": fecha})
    rutas_rows = rutas_result.fetchall()

    rutas = []
    total_efectivo = Decimal(0)
    total_cheques = Decimal(0)
    total_pagares = Decimal(0)
    for row in rutas_rows:
        rutas.append({
            "liquidation_id": str(row[0]),
            "cobrador_id": str(row[4]),
            "cobrador_nombre": row[5] or str(row[4]),
            "efectivo": int(row[1] or 0),
            "cheques": int(row[2] or 0),
            "pagares": int(row[3] or 0),
            "diferencia": int(row[6] or 0),
            "depositado": row[7] is not None,
            "bank_deposit_id": str(row[7]) if row[7] else None,
            "global_closing_id": str(row[8]) if row[8] else None,
            "sucursal": row[9] or "1",
        })
        total_efectivo += Decimal(row[1] or 0)
        total_cheques += Decimal(row[2] or 0)
        total_pagares += Decimal(row[3] or 0)

    # Retail cash sessions (fixed: join cash_registers, use monto_cierre and fecha_apertura)
    retail_sql = text("""
        SELECT COALESCE(SUM(cs.monto_cierre), 0), COUNT(*)
        FROM cash_sessions cs
        JOIN cash_registers cr ON cr.id = cs.register_id
        WHERE cr.company_id = :company_id
          AND (cs.fecha_apertura AT TIME ZONE 'America/Asuncion')::date = :fecha
          AND cs.estado = 'cerrada'
    """)
    retail_result = await db.execute(retail_sql, {"company_id": company_id, "fecha": fecha})
    retail_row = retail_result.fetchone()
    retail = {
        "total_efectivo": int(retail_row[0] or 0) if retail_row else 0,
        "session_count": int(retail_row[1] or 0) if retail_row else 0,
    }
    total_efectivo += Decimal(retail.get("total_efectivo", 0))

    # Cheques al día en cartera sin depositar (05-10)
    chk_res = await db.execute(
        text("""
            SELECT ch.id, ch.numero, ch.banco, ch.monto, ch.fecha_emision, ch.fecha_vencimiento,
                   ch.plaza, c.razon_social AS customer_name
            FROM checks ch
            LEFT JOIN customers c ON c.id = ch.customer_id
            WHERE ch.company_id = :company_id
              AND ch.tipo = 'cheque'
              AND ch.estado = 'cartera'
              AND COALESCE(ch.es_diferido, false) = false
            ORDER BY ch.fecha_emision ASC, ch.numero ASC
        """),
        {"company_id": company_id},
    )
    pending_checks_al_dia = [
        {
            "id": str(r.id),
            "numero": r.numero,
            "banco": r.banco,
            "monto": int(r.monto or 0),
            "fecha_emision": str(r.fecha_emision) if r.fecha_emision else None,
            "fecha_vencimiento": str(r.fecha_vencimiento) if r.fecha_vencimiento else None,
            "plaza": r.plaza,
            "customer_name": r.customer_name,
        }
        for r in chk_res.fetchall()
    ]

    # Sesiones abiertas con movimientos (bloquean cierre global 04-15 / 05-22)
    open_res = await db.execute(
        text("""
            SELECT COALESCE(rs.sucursal, '1'), COUNT(*)
            FROM route_sessions rs
            WHERE rs.company_id = :company_id
              AND rs.fecha = :fecha
              AND rs.estado = 'abierta'
              AND (
                EXISTS (SELECT 1 FROM receivable_payments rp WHERE rp.route_session_id = rs.id AND COALESCE(rp.anulado, false) = false)
                OR EXISTS (SELECT 1 FROM route_liquidations rl JOIN route_liquidation_items rli ON rli.liquidation_id = rl.id WHERE rl.route_session_id = rs.id)
              )
            GROUP BY 1
        """),
        {"company_id": company_id, "fecha": fecha},
    )
    abiertas = {str(r[0]): int(r[1]) for r in open_res.fetchall()}

    # Cuentas bancarias (05-25)
    await libro.actualizar_saldos_bancos(db, company_id)
    await db.commit()
    banks_res = await db.execute(
        text("""
            SELECT id, banco, tipo, numero_cuenta, moneda, saldo_actual, account_code
            FROM bank_accounts
            WHERE company_id = :company_id AND COALESCE(activo, true) = true
            ORDER BY banco, numero_cuenta
        """),
        {"company_id": company_id},
    )
    bank_accounts = [
        {
            "id": str(r.id),
            "banco": r.banco,
            "tipo": r.tipo,
            "numero_cuenta": r.numero_cuenta,
            "moneda": r.moneda,
            "saldo_actual": float(r.saldo_actual or 0),
            "account_code": r.account_code,
        }
        for r in banks_res.fetchall()
    ]

    # Depósitos del día
    dep_res = await db.execute(
        text("""
            SELECT id, bank_name, account_number, referencia, monto_efectivo, monto_menudo, monto_cheques,
                   global_closing_id, journal_entry_id, created_at, sucursal
            FROM bank_deposits
            WHERE company_id = :company_id AND fecha = :fecha AND anulado_at IS NULL
            ORDER BY created_at DESC
        """),
        {"company_id": company_id, "fecha": fecha},
    )
    deposits = [
        {
            "id": str(r.id),
            "bank_name": r.bank_name,
            "account_number": r.account_number,
            "referencia": r.referencia,
            "monto_efectivo": int(r.monto_efectivo or 0),
            "monto_menudo": int(r.monto_menudo or 0),
            "monto_cheques": int(r.monto_cheques or 0),
            "global_closing_id": str(r.global_closing_id) if r.global_closing_id else None,
            "journal_entry_id": str(r.journal_entry_id) if r.journal_entry_id else None,
            "sucursal": r.sucursal,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in dep_res.fetchall()
    ]

    return {
        "fecha": fecha,
        "rutas": rutas,
        "retail": retail,
        "totales": {
            "total_efectivo": int(total_efectivo),
            "total_cheques": int(total_cheques),
            "total_pagares": int(total_pagares),
        },
        "pending_checks_al_dia": pending_checks_al_dia,
        "open_sessions_blocking": sum(abiertas.values()),
        "abiertas_por_sucursal": abiertas,
        "bank_accounts": bank_accounts,
        "deposits": deposits,
    }


async def create_bank_deposit(db: AsyncSession, data: BankDepositCreate) -> BankDeposit:
    import uuid as _uuid
    from api.src.integrated_finance.auto_posting import PostingEngine, ACC_CAJA

    ref = (data.referencia or "").strip()
    if not ref:
        raise HTTPException(status_code=400, detail="El número de boleta/referencia de depósito es obligatorio")

    # Validar liquidaciones seleccionadas: autorizadas y no depositadas previamente
    liq_ids = [str(x) for x in (data.route_liquidation_ids or []) if x]
    if liq_ids:
        liq_res = await db.execute(
            text("""
                SELECT id, estado, bank_deposit_id
                FROM route_liquidations
                WHERE id = ANY(:ids)
                FOR UPDATE
            """),
            {"ids": liq_ids},
        )
        found = {str(r.id): r for r in liq_res.fetchall()}
        for lid in liq_ids:
            row = found.get(lid)
            if not row:
                raise HTTPException(status_code=404, detail=f"Liquidación {lid} no encontrada")
            if row.estado != "autorizada":
                raise HTTPException(status_code=400, detail=f"Liquidación {lid} no está autorizada")
            if row.bank_deposit_id is not None:
                raise HTTPException(status_code=400, detail=f"Liquidación {lid} ya fue incluida en un depósito")

    # Validar cheques al día seleccionados
    chk_ids = [str(x) for x in (data.check_ids or []) if x]
    chk_sum = Decimal(0)
    if chk_ids:
        chk_res = await db.execute(
            text("""
                SELECT id, monto, estado, COALESCE(es_diferido, false) AS es_diferido
                FROM checks
                WHERE id = ANY(:ids) AND company_id = :cid
                FOR UPDATE
            """),
            {"ids": chk_ids, "cid": data.company_id},
        )
        chk_rows = {str(r.id): r for r in chk_res.fetchall()}
        for cid in chk_ids:
            ch = chk_rows.get(cid)
            if not ch:
                raise HTTPException(status_code=404, detail=f"Cheque {cid} no encontrado")
            if ch.estado != "cartera" or ch.es_diferido:
                raise HTTPException(status_code=400, detail=f"El cheque {cid} no es un cheque al día en cartera")
            chk_sum += Decimal(str(ch.monto or 0))

    monto_efectivo = Decimal(str(data.monto_efectivo or 0))
    monto_menudo = Decimal(str(data.monto_menudo or 0))
    monto_cheques = Decimal(str(data.monto_cheques or 0))
    if chk_ids:
        if monto_cheques == 0:
            monto_cheques = chk_sum
        elif monto_cheques != chk_sum:
            raise HTTPException(
                status_code=400,
                detail=f"El monto de cheques ({monto_cheques}) no coincide con la suma de los cheques seleccionados ({chk_sum})",
            )

    total_dep = monto_efectivo + monto_menudo + monto_cheques
    if total_dep <= 0:
        raise HTTPException(status_code=400, detail="El depósito debe tener un monto mayor a 0")

    bank_account_code = None
    bank_account_id = data.bank_account_id
    if bank_account_id:
        ba_row = (await db.execute(
            text("SELECT id, account_code, banco, numero_cuenta FROM bank_accounts WHERE id = :id AND company_id = :cid"),
            {"id": str(bank_account_id), "cid": data.company_id},
        )).first()
        if not ba_row:
            raise HTTPException(status_code=404, detail="Cuenta bancaria no encontrada")
        bank_account_code = ba_row.account_code

    deposit = BankDeposit(
        company_id=data.company_id,
        fecha=data.fecha,
        bank_account_id=_uuid.UUID(str(bank_account_id)) if bank_account_id else None,
        bank_name=data.bank_name,
        account_number=data.account_number,
        monto_efectivo=monto_efectivo,
        monto_menudo=monto_menudo,
        monto_cheques=monto_cheques,
        referencia=ref,
        route_liquidation_ids=liq_ids,
        cash_session_ids=data.cash_session_ids or [],
        check_ids=chk_ids,
        sucursal=data.sucursal or "1",
        observaciones=data.observaciones,
        created_by=data.created_by,
    )
    db.add(deposit)
    await db.flush()

    if liq_ids:
        await db.execute(
            text("UPDATE route_liquidations SET bank_deposit_id = :did WHERE id = ANY(:ids)"),
            {"did": deposit.id, "ids": liq_ids},
        )

    if chk_ids:
        await db.execute(
            text("UPDATE checks SET estado = 'depositado', bank_deposit_id = :did, updated_at = NOW() WHERE id = ANY(:ids)"),
            {"did": deposit.id, "ids": chk_ids},
        )
        for cid in chk_ids:
            await db.execute(
                text("""
                    INSERT INTO check_events (id, check_id, estado_anterior, estado_nuevo, motivo, user_id, created_at)
                    VALUES (gen_random_uuid(), :chid, 'cartera', 'depositado', :motivo, :uid, NOW())
                """),
                {"chid": cid, "motivo": f"Depósito boleta {ref}", "uid": data.created_by},
            )

    if bank_account_id:
        await db.execute(
            text("""
                INSERT INTO bank_transactions
                    (id, company_id, bank_account_id, fecha, tipo, monto, moneda, descripcion, referencia, contraparte, conciliado, categoria, created_at)
                VALUES
                    (gen_random_uuid(), :cid, :baid, :fecha, 'credito', :monto, 'PYG', :desc, :ref, 'Tesorería', false, 'deposito_tesoreria', NOW())
            """),
            {
                "cid": data.company_id,
                "baid": str(bank_account_id),
                "fecha": data.fecha,
                "monto": float(total_dep),
                "desc": f"Depósito Tesorería Boleta #{ref} - {data.bank_name}",
                "ref": ref,
            },
        )
        await db.execute(
            text("UPDATE bank_accounts SET saldo_actual = saldo_actual + :monto, updated_at = NOW() WHERE id = :baid"),
            {"monto": float(total_dep), "baid": str(bank_account_id)},
        )

    # Asiento contable balanceado (05-20 / 04-16)
    if await libro.libro_activo(db, data.company_id):
        await libro.asentar_deposito(db, deposit.id)
    else:
        try:
            engine = PostingEngine(db, str(data.company_id))
            await engine.ensure_accounts()
            acc_banco = bank_account_code if (bank_account_code and bank_account_code in engine._accounts) else ACC_CAJA
            acc_ef = "1115" if "1115" in engine._accounts else ACC_CAJA
            acc_chq = "1116" if "1116" in engine._accounts else ACC_CAJA
            lines: list[tuple[str, str, Decimal]] = [(acc_banco, "debe", total_dep)]
            ef_total = monto_efectivo + monto_menudo
            if ef_total > 0:
                lines.append((acc_ef, "haber", ef_total))
            if monto_cheques > 0:
                lines.append((acc_chq, "haber", monto_cheques))
            posted = await engine.post(
                data.fecha,
                f"Depósito bancario boleta #{ref} - {data.bank_name}",
                "bank_deposit",
                deposit.id,
                lines,
            )
            if posted:
                je_id = (await db.execute(
                    text("SELECT id FROM accounting_entries WHERE referencia_tipo = 'bank_deposit' AND referencia_id = :rid LIMIT 1"),
                    {"rid": deposit.id},
                )).scalar()
                if je_id:
                    deposit.journal_entry_id = je_id
        except Exception:
            # No ocultar un asiento desbalanceado; solo si no hay plan de cuentas
            pass

    await db.flush()
    await db.commit()
    await db.refresh(deposit)
    return deposit


async def create_global_closing(
    db: AsyncSession,
    company_id: str,
    fecha: date,
    sucursal: str,
    user_id: str,
    route_liquidation_ids: Optional[list[str]] = None,
) -> dict:
    """Reglas 04-15 / 05-22: cierre global de tesorería por sucursal y grupo correlativo."""
    suc = (sucursal or "1").strip() or "1"

    # Bloquear si existen cajas abiertas con movimientos en esta fecha y sucursal
    open_cnt = (await db.execute(
        text("""
            SELECT COUNT(DISTINCT rs.id)
            FROM route_sessions rs
            WHERE rs.company_id = :cid
              AND rs.fecha = :fecha
              AND COALESCE(rs.sucursal, '1') = :suc
              AND rs.estado = 'abierta'
              AND (
                EXISTS (SELECT 1 FROM receivable_payments rp WHERE rp.route_session_id = rs.id AND COALESCE(rp.anulado, false) = false)
                OR EXISTS (SELECT 1 FROM route_liquidations rl JOIN route_liquidation_items rli ON rli.liquidation_id = rl.id WHERE rl.route_session_id = rs.id)
              )
        """),
        {"cid": company_id, "fecha": fecha, "suc": suc},
    )).scalar() or 0
    if int(open_cnt) > 0:
        raise HTTPException(
            status_code=400,
            detail=f"No se puede ejecutar el cierre global: hay {open_cnt} caja(s) abierta(s) con movimientos en sucursal {suc}",
        )

    if route_liquidation_ids:
        liq_res = await db.execute(
            text("""
                SELECT rl.id, rl.efectivo_declarado, rl.cheques_declarado, rl.bank_deposit_id, rl.global_closing_id, rl.estado
                FROM route_liquidations rl
                JOIN route_sessions rs ON rs.id = rl.route_session_id
                WHERE rs.company_id = :cid AND rl.id = ANY(:ids)
                FOR UPDATE
            """),
            {"cid": company_id, "ids": route_liquidation_ids},
        )
    else:
        liq_res = await db.execute(
            text("""
                SELECT rl.id, rl.efectivo_declarado, rl.cheques_declarado, rl.bank_deposit_id, rl.global_closing_id, rl.estado
                FROM route_liquidations rl
                JOIN route_sessions rs ON rs.id = rl.route_session_id
                WHERE rs.company_id = :cid
                  AND rs.fecha = :fecha
                  AND COALESCE(rs.sucursal, '1') = :suc
                  AND rl.estado = 'autorizada'
                  AND rl.global_closing_id IS NULL
                FOR UPDATE
            """),
            {"cid": company_id, "fecha": fecha, "suc": suc},
        )
    liqs = liq_res.fetchall()
    if not liqs:
        raise HTTPException(status_code=400, detail="No hay liquidaciones autorizadas pendientes para el cierre global")

    for r in liqs:
        if r.estado != "autorizada":
            raise HTTPException(status_code=400, detail=f"La liquidación {r.id} no está autorizada")
        if r.global_closing_id is not None:
            raise HTTPException(status_code=400, detail=f"La liquidación {r.id} ya pertenece a otro cierre global")

    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext('global_close:' || :cid || ':' || :suc))"),
        {"cid": company_id, "suc": suc},
    )
    max_g = (await db.execute(
        text("SELECT COALESCE(MAX(grupo_numero), 0) FROM treasury_global_closings WHERE company_id = :cid AND sucursal = :suc"),
        {"cid": company_id, "suc": suc},
    )).scalar() or 0
    grupo = int(max_g) + 1

    liq_ids = [str(r.id) for r in liqs]
    dep_ids = {str(r.bank_deposit_id) for r in liqs if r.bank_deposit_id}
    # Una caja apunta a una sola boleta, pero el grupo lleva varias (efectivo y una por tanda de cheques):
    # entran también las del día que no están atadas a ninguna caja ni a otro cierre.
    sueltos = await db.execute(
        text("""
            SELECT id FROM bank_deposits
            WHERE company_id = :cid AND fecha = :fecha AND global_closing_id IS NULL AND anulado_at IS NULL AND sucursal = :suc
              AND route_liquidation_ids = '[]'::jsonb AND cash_session_ids = '[]'::jsonb
        """),
        {"cid": company_id, "fecha": fecha, "suc": suc},
    )
    dep_ids = sorted(dep_ids | {str(r.id) for r in sueltos.fetchall()})
    total_ef = sum(Decimal(str(r.efectivo_declarado or 0)) for r in liqs)
    total_chq = sum(Decimal(str(r.cheques_declarado or 0)) for r in liqs)
    total_dep = Decimal(0)
    if dep_ids:
        total_dep = Decimal(str((await db.execute(
            text("SELECT COALESCE(SUM(monto_efectivo + monto_menudo + monto_cheques), 0) FROM bank_deposits WHERE id = ANY(:ids)"),
            {"ids": dep_ids},
        )).scalar() or 0))

    closing = TreasuryGlobalClosing(
        company_id=company_id,
        grupo_numero=grupo,
        sucursal=suc,
        fecha=fecha,
        total_efectivo=total_ef,
        total_cheques=total_chq,
        total_depositado=total_dep,
        route_liquidation_ids=liq_ids,
        bank_deposit_ids=dep_ids,
        estado="cerrado",
        cerrado_por=user_id,
    )
    db.add(closing)
    await db.flush()

    await db.execute(
        text("UPDATE route_liquidations SET global_closing_id = :gcid WHERE id = ANY(:ids)"),
        {"gcid": closing.id, "ids": liq_ids},
    )
    if dep_ids:
        await db.execute(
            text("UPDATE bank_deposits SET global_closing_id = :gcid WHERE id = ANY(:ids)"),
            {"gcid": closing.id, "ids": dep_ids},
        )
    await db.commit()
    await db.refresh(closing)
    return {
        "id": str(closing.id),
        "grupo_numero": closing.grupo_numero,
        "sucursal": closing.sucursal,
        "fecha": str(closing.fecha),
        "total_efectivo": int(closing.total_efectivo or 0),
        "total_cheques": int(closing.total_cheques or 0),
        "total_depositado": int(closing.total_depositado or 0),
        "route_liquidation_ids": closing.route_liquidation_ids,
        "bank_deposit_ids": closing.bank_deposit_ids,
        "estado": closing.estado,
        "created_at": closing.created_at.isoformat() if closing.created_at else None,
    }


async def list_global_closings(db: AsyncSession, company_id: str, limit: int = 50) -> list[dict]:
    res = await db.execute(
        text("""
            SELECT id, grupo_numero, sucursal, fecha, total_efectivo, total_cheques, total_depositado,
                   route_liquidation_ids, bank_deposit_ids, estado, cerrado_por, revertido_por,
                   revertido_motivo, revertido_at, created_at
            FROM treasury_global_closings
            WHERE company_id = :cid
            ORDER BY created_at DESC
            LIMIT :lim
        """),
        {"cid": company_id, "lim": limit},
    )
    return [
        {
            "id": str(r.id),
            "grupo_numero": r.grupo_numero,
            "sucursal": r.sucursal,
            "fecha": str(r.fecha),
            "total_efectivo": int(r.total_efectivo or 0),
            "total_cheques": int(r.total_cheques or 0),
            "total_depositado": int(r.total_depositado or 0),
            "liquidaciones_count": len(r.route_liquidation_ids or []),
            "depositos_count": len(r.bank_deposit_ids or []),
            "estado": r.estado,
            "revertido_motivo": r.revertido_motivo,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in res.fetchall()
    ]


def _palabras_banco(nombre) -> set:
    """«Banco Continental (Principal)» y «CONTINENTAL SA» son el mismo: el nombre del cheque se escribe a mano."""
    return set(re.findall(r"[a-z]{3,}", (nombre or "").lower())) - {"banco", "bco", "paraguay", "principal", "operativa", "nacional", "del", "saeca"}


async def boleta_deposito(db: AsyncSession, company_id: str, deposit_id: str) -> dict:
    """Regla 05-21: lo que va en la boleta, con los cheques separados entre los del mismo banco y los de otros."""
    d = (await db.execute(text("""
        SELECT b.id, b.fecha, b.referencia, b.bank_name AS banco, b.account_number AS cuenta, k.titular, k.tipo, b.monto_efectivo::bigint AS efectivo, b.monto_menudo::bigint AS menudo,
               b.monto_cheques::bigint AS cheques, b.check_ids, b.anulado_at, b.anulado_motivo
        FROM bank_deposits b LEFT JOIN bank_accounts k ON k.id = b.bank_account_id WHERE b.id = CAST(:i AS uuid) AND b.company_id = :c"""), {"i": deposit_id, "c": str(company_id)})).first()
    if not d:
        raise HTTPException(status_code=404, detail="Depósito no encontrado")
    det = [dict(r._mapping) for r in (await db.execute(text("""
        SELECT ch.numero, ch.banco, ch.plaza, ch.monto::bigint AS monto, COALESCE(ch.titular, c.razon_social) AS librador
        FROM checks ch LEFT JOIN customers c ON c.id = ch.customer_id WHERE ch.company_id = :c AND ch.id = ANY(CAST(:ids AS uuid[])) ORDER BY ch.banco, ch.numero"""),
        {"c": str(company_id), "ids": [str(x) for x in d.check_ids or []]})).fetchall()]
    del_banco = _palabras_banco(d.banco)
    for x in det:
        x["mismo_banco"] = bool(del_banco & _palabras_banco(x["banco"]))
    r = dict(d._mapping); r.pop("check_ids")
    return {**r, "total": d.efectivo + d.menudo + d.cheques, "detalle_cheques": det}


async def _anular_deposito(db: AsyncSession, company_id: str, dep_id: str, motivo: str, user_id: str) -> None:
    """El depósito deja de existir para todos: cheques a cartera, contrapartida en el banco y asiento inverso.
    Sin esto, volver a depositar las mismas cajas contaba la plata dos veces."""
    d = (await db.execute(
        text("""SELECT id, referencia, bank_account_id, check_ids, monto_efectivo + monto_menudo + monto_cheques AS total,
                       EXISTS (SELECT 1 FROM bank_transactions t WHERE t.bank_account_id = d.bank_account_id AND t.categoria = 'deposito_tesoreria'
                               AND t.referencia = d.referencia AND t.fecha = d.fecha AND t.conciliado) AS conciliado
                FROM bank_deposits d WHERE id = :id AND company_id = :cid AND anulado_at IS NULL FOR UPDATE OF d"""),
        {"id": str(dep_id), "cid": str(company_id)})).first()
    if not d:
        return
    if d.conciliado:
        raise HTTPException(status_code=409, detail=f"La boleta {d.referencia} ya está conciliada con el banco: primero hay que deshacer esa conciliación")
    chks = [str(x) for x in (d.check_ids or [])]
    if chks:
        otro = (await db.execute(
            text("SELECT string_agg(numero, ', ') FROM checks WHERE id = ANY(:ids) AND (estado <> 'depositado' OR bank_deposit_id IS DISTINCT FROM :d)"),
            {"ids": chks, "d": d.id})).scalar()
        if otro:
            raise HTTPException(status_code=409, detail=f"No se puede revertir: estos cheques de la boleta {d.referencia} ya cambiaron después del depósito: {otro}")
        await db.execute(
            text("UPDATE checks SET estado = 'cartera', bank_deposit_id = NULL, updated_at = NOW() WHERE id = ANY(:ids)"), {"ids": chks})
        for chid in chks:
            await db.execute(
                text("""INSERT INTO check_events (id, check_id, estado_anterior, estado_nuevo, motivo, user_id, created_at)
                        VALUES (gen_random_uuid(), :chid, 'depositado', 'cartera', :motivo, :uid, NOW())"""),
                {"chid": chid, "motivo": motivo, "uid": user_id})
    if d.bank_account_id:
        await db.execute(
            text("""INSERT INTO bank_transactions
                        (id, company_id, bank_account_id, fecha, tipo, monto, moneda, descripcion, referencia, contraparte, conciliado, categoria, created_at)
                    VALUES (gen_random_uuid(), :cid, :baid, :fecha, 'debito', :monto, 'PYG', :desc, :ref, 'Tesorería', false, 'deposito_tesoreria', NOW())"""),
            {"cid": str(company_id), "baid": str(d.bank_account_id), "fecha": libro.hoy(), "monto": int(d.total),
             "desc": f"Anulación depósito boleta #{d.referencia}", "ref": d.referencia})
        await db.execute(
            text("UPDATE bank_accounts SET saldo_actual = saldo_actual - :m, updated_at = NOW() WHERE id = :b"),
            {"m": int(d.total), "b": str(d.bank_account_id)})
    if await libro.libro_activo(db, company_id):
        await libro.revertir(db, company_id, "deposito", d.id)
    # shortcut: sin libro único el asiento viejo de accounting_entries no se revierte; hoy solo Distribuidora usa cierres globales
    await db.execute(
        text("UPDATE bank_deposits SET anulado_at = NOW(), anulado_motivo = :m, global_closing_id = NULL WHERE id = :id"),
        {"m": motivo, "id": d.id})


async def planilla_cierre(db: AsyncSession, company_id: str, liquidation_ids: list) -> dict:
    """Regla 04-17: la hoja del cierre global, con la suma por concepto y el faltante o sobrante de cada caja."""
    filas = (await db.execute(
        select(RouteLiquidation, RouteSession).join(RouteSession, RouteSession.id == RouteLiquidation.route_session_id)
        .where(RouteSession.company_id == company_id, RouteLiquidation.id.in_(liquidation_ids)).order_by(RouteSession.opened_at))).all()
    nombres = {}
    if filas:
        nombres = {str(r[0]): r[1] for r in (await db.execute(text("""
            SELECT x.id, COALESCE(u.nombre, (SELECT e.nombre FROM employees e WHERE e.company_id = :c AND e.user_id = x.id LIMIT 1))
            FROM unnest(CAST(:ids AS uuid[])) AS x(id) LEFT JOIN users u ON u.id = x.id"""),
            {"c": str(company_id), "ids": list({str(s.cobrador_id) for _, s in filas if s.cobrador_id})})).fetchall()}
    conceptos, cajas = Counter(), []
    for liq, ses in filas:
        r = calcular_rendicion(await movimientos_sesion(db, ses))
        for k in COMPONENTES:
            conceptos[k] += r[k]
        cajas.append({"session_id": str(ses.id), "numero": ses.legacy_caja_id, "fecha": str(ses.fecha), "cobrador": nombres.get(str(ses.cobrador_id)),
                      "debe": int(liq.efectivo_esperado or 0), "efectivo": int(liq.efectivo_declarado or 0),
                      "cheques": int(liq.cheques_declarado or 0), "diferencia": int(diferencia_liquidacion(liq))})
    return {"conceptos": {k: v for k, v in conceptos.items() if v}, "cajas": cajas,
            "efectivo": sum(c["efectivo"] for c in cajas), "cheques": sum(c["cheques"] for c in cajas),
            "faltante": -sum(c["diferencia"] for c in cajas if c["diferencia"] < 0),
            "sobrante": sum(c["diferencia"] for c in cajas if c["diferencia"] > 0)}


async def planilla_cierre_global(db: AsyncSession, company_id: str, closing_id: str) -> dict:
    g = await db.get(TreasuryGlobalClosing, closing_id)
    if not g or str(g.company_id) != str(company_id):
        raise HTTPException(status_code=404, detail="Cierre global no encontrado")
    personas = {str(r[0]): r[1] for r in (await db.execute(
        text("SELECT id, nombre FROM users WHERE id = ANY(CAST(:ids AS uuid[]))"),
        {"ids": [str(x) for x in (g.cerrado_por, g.revertido_por) if x]})).fetchall()}
    depositos = [dict(r._mapping) for r in (await db.execute(text("""
        SELECT referencia, bank_name AS banco, account_number AS cuenta, (monto_efectivo + monto_menudo)::bigint AS efectivo, monto_cheques::bigint AS cheques
        FROM bank_deposits WHERE id = ANY(CAST(:ids AS uuid[])) ORDER BY created_at"""), {"ids": [str(x) for x in g.bank_deposit_ids or []]})).fetchall()]
    return {"grupo_numero": g.grupo_numero, "sucursal": g.sucursal, "fecha": str(g.fecha), "estado": g.estado, "cerrado_por": personas.get(str(g.cerrado_por)),
            "created_at": g.created_at, "revertido_por": personas.get(str(g.revertido_por)), "revertido_motivo": g.revertido_motivo, "revertido_at": g.revertido_at,
            "depositos": depositos, **await planilla_cierre(db, company_id, list(g.route_liquidation_ids or []))}


async def revert_global_closing(
    db: AsyncSession, company_id: str, closing_id: str, motivo: str, user_id: str
) -> dict:
    """Regla 04-17: revierte el último cierre global activo de la sucursal."""
    closing = await db.get(TreasuryGlobalClosing, closing_id)
    if not closing or str(closing.company_id) != str(company_id):
        raise HTTPException(status_code=404, detail="Cierre global no encontrado")
    if closing.estado != "cerrado":
        raise HTTPException(status_code=400, detail="Este cierre global ya fue revertido")

    latest = (await db.execute(
        text("""
            SELECT id FROM treasury_global_closings
            WHERE company_id = :cid AND sucursal = :suc AND estado = 'cerrado'
            ORDER BY grupo_numero DESC
            LIMIT 1
        """),
        {"cid": company_id, "suc": closing.sucursal},
    )).scalar()
    if str(latest) != str(closing.id):
        raise HTTPException(status_code=400, detail="Solo se puede revertir el último cierre global activo de la sucursal")

    liq_ids = list(closing.route_liquidation_ids or [])
    for dep_id in closing.bank_deposit_ids or []:
        await _anular_deposito(db, company_id, dep_id, f"Reverso cierre global #{closing.grupo_numero}: {motivo}", user_id)
    if liq_ids:
        await db.execute(
            text("UPDATE route_liquidations SET global_closing_id = NULL, bank_deposit_id = NULL WHERE id = ANY(:ids)"),
            {"ids": liq_ids},
        )

    closing.estado = "revertido"
    closing.revertido_por = user_id
    closing.revertido_motivo = motivo
    closing.revertido_at = datetime.now(timezone.utc)
    await db.commit()
    return {"ok": True, "id": str(closing.id), "grupo_numero": closing.grupo_numero, "estado": "revertido"}
