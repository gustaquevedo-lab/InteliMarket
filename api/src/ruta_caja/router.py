from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.auth.middleware import require_auth
from api.src.rbac.deps import require_permission
from api.src.db import get_db
from api.src.employee_accounts import service as employee_accounts
from api.src.ruta_caja import service
from api.src.ruta_caja.models import RouteSession
from api.src.sales_orders.permisos import CONTROL_ESTRICTO, regla_empresa, tiene_permiso
from api.src.ruta_caja.schemas import (
    BankDepositCreate,
    BankDepositResponse,
    CloseSessionRequest,
    GlobalCloseRequest,
    ObserveRequest,
    PreCloseAuthRequest,
    PreCloseAuthResponse,
    RevertGlobalCloseRequest,
    RouteSessionCreate,
    SucursalRequest,
    RouteSessionDetailResponse,
    RouteSessionResponse,
    RouteLiquidationResponse,
    ServiceInvoiceRequest,
    TreasuryDailySummaryResponse,
)

router = APIRouter(prefix="/api/v1/distribuidora", tags=["ruta-caja"])


async def _ve_todas(db: AsyncSession, user: dict) -> bool:
    """En empresas con control estricto, quien no opera ni autoriza cajas solo ve las suyas."""
    if not await regla_empresa(db, user["company_id"], CONTROL_ESTRICTO):
        return True
    return await tiene_permiso(db, user, "ruta_caja:operate") or await tiene_permiso(db, user, "ruta_caja:authorize")


async def _solo_su_sucursal(db: AsyncSession, user: dict, sucursal: str | None = None, sesion: str | None = None, autorizacion: str | None = None,
                            liquidaciones: list | None = None) -> None:
    """11-13: quien tiene sucursal en el padrón cierra, autoriza y deposita solo las cajas de esa sucursal. Gerentes y directores, todas;
    quien no está en el padrón no tiene límite (hay que cargarle la sucursal en su ficha)."""
    if not await regla_empresa(db, user["company_id"], CONTROL_ESTRICTO):
        return
    propia = (await db.execute(text(
        "SELECT sucursal_codigo FROM employees WHERE company_id = :c AND user_id = :u AND sucursal_codigo IS NOT NULL ORDER BY activo DESC LIMIT 1"),
        {"c": str(user["company_id"]), "u": str(user["id"])})).scalar()
    if not propia:
        return
    cuales = {str(sucursal).strip() or "1"} if sucursal is not None else set()
    if sesion or autorizacion or liquidaciones:
        cuales |= {f[0] for f in (await db.execute(text("""
            SELECT DISTINCT COALESCE(s.sucursal, '1') FROM route_sessions s
            WHERE s.company_id = :c AND (s.id = CAST(:s AS uuid)
               OR s.id IN (SELECT route_session_id FROM route_session_authorizations WHERE id = CAST(:a AS uuid))
               OR s.id IN (SELECT route_session_id FROM route_liquidations WHERE id = ANY(CAST(:l AS uuid[]))))"""),
            {"c": str(user["company_id"]), "s": sesion, "a": autorizacion, "l": [str(x) for x in liquidaciones or []]})).all()}
    if cuales - {propia}:
        from api.src.credit_accounts.service import resolve_user_approval_level
        if await resolve_user_approval_level(db, user["id"], user["tenant_id"]) < 2:
            raise HTTPException(status_code=403, detail="Esa caja es de otra sucursal: la maneja su encargado o un gerente")


# ───────────────────── Route Sessions ─────────────────────────

@router.post("/route-sessions", response_model=RouteSessionResponse)
async def open_session(
    body: RouteSessionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_permission("ruta_caja:operate")),
):
    return await service.open_route_session(
        db,
        company_id=current_user["company_id"],
        cobrador_id=body.cobrador_id,
        route_id=body.route_id,
        fecha=body.fecha,
        fondo_inicial=body.fondo_inicial,
        created_by=current_user["id"],
    )


@router.get("/route-sessions", response_model=list[RouteSessionResponse])
async def list_sessions(
    company_id: str,
    fecha: Optional[date] = Query(None),
    cobrador_id: Optional[str] = Query(None),
    estado: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    if not await _ve_todas(db, user):
        cobrador_id = user["id"]
    return await service.list_route_sessions(db, company_id, fecha, cobrador_id, estado)


@router.get("/route-sessions/pending-authorizations")
async def pending_authorizations(
    company_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_auth),
):
    return await service.list_pending_authorizations(db, company_id or current_user["company_id"])


@router.get("/sucursales-caja")
async def sucursales_caja(db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth)):
    return await service.sucursales(db, user["company_id"])


@router.post("/route-sessions/{session_id}/sucursal")
async def cambiar_sucursal(
    session_id: str,
    body: SucursalRequest,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_permission("ruta_caja:authorize")),
):
    await _solo_su_sucursal(db, user, sucursal=body.sucursal, sesion=session_id)
    return await service.cambiar_sucursal(db, user["company_id"], session_id, body.sucursal)


@router.post("/route-sessions/{session_id}/request-auth", response_model=PreCloseAuthResponse)
async def request_preclose_auth(
    session_id: str,
    body: PreCloseAuthRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_permission("ruta_caja:operate")),
):
    return await service.request_preclose_authorization(
        db, current_user["company_id"], session_id, current_user["id"], body
    )


@router.post("/route-session-authorizations/{auth_id}/approve", response_model=PreCloseAuthResponse)
async def approve_preclose_auth(
    auth_id: str,
    body: ObserveRequest | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_permission("ruta_caja:authorize")),
):
    await _solo_su_sucursal(db, current_user, autorizacion=auth_id)
    return await service.approve_preclose_authorization(
        db, auth_id, current_user["id"], body.observaciones if body else ""
    )


@router.post("/route-sessions/{session_id}/virtual-close", response_model=RouteSessionDetailResponse)
async def virtual_close_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_permission("ruta_caja:operate")),
):
    await _solo_su_sucursal(db, current_user, sesion=session_id)
    detail = await service.virtual_close_session(db, session_id)
    session = detail["session"]
    liq = detail.get("liquidation")
    liq_resp = None
    if liq:
        liq_resp = RouteLiquidationResponse(
            **{c.key: getattr(liq, c.key) for c in liq.__table__.columns},
            diferencia=service.diferencia_liquidacion(liq),
        )
    return RouteSessionDetailResponse(
        **{c.key: getattr(session, c.key) for c in session.__table__.columns},
        liquidation=liq_resp,
        ar_summary=detail.get("ar_summary"),
        rendicion=detail.get("rendicion"),
    )


@router.get("/cuentas")
async def cuentas_del_plan(
    search: str = Query("", max_length=60),
    bancos: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    return await service.buscar_cuentas(db, user["company_id"], search.strip(), bancos)


@router.get("/documentos-por-cobrar")
async def documentos_por_cobrar(
    tipo: str = Query(..., max_length=30),
    search: str = Query("", max_length=60),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    return await service.documentos_por_cobrar(db, user["company_id"], tipo, search.strip())


@router.get("/facturas-por-pagar")
async def facturas_por_pagar(db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth)):
    if not await _ve_todas(db, user):
        raise HTTPException(status_code=403, detail="No tenés permiso para ver las cuentas a pagar")
    return await service.facturas_por_pagar(db, user["company_id"])


@router.get("/funcionarios")
async def funcionarios(db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth)):
    if not await _ve_todas(db, user):
        raise HTTPException(status_code=403, detail="No tenés permiso para cargar anticipos")
    return await employee_accounts.list_employees(db, user["company_id"])


@router.get("/route-sessions/{session_id}/planilla")
async def planilla(session_id: str, db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth)):
    session = await db.get(RouteSession, session_id)
    if not session or str(session.company_id) != str(user["company_id"]):
        raise HTTPException(status_code=404, detail="Sesión no encontrada")
    if str(session.cobrador_id) != str(user["id"]) and not await _ve_todas(db, user):
        raise HTTPException(status_code=403, detail="Solo podés ver tus propias cajas")
    return await service.planilla_sesion(db, session)


@router.get("/route-sessions/{session_id}", response_model=RouteSessionDetailResponse)
async def get_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_auth),
):
    detail = await service.get_route_session_detail(db, session_id)
    session = detail["session"]
    liq = detail.get("liquidation")
    liq_resp = None
    if liq:
        liq_resp = RouteLiquidationResponse(
            **{c.key: getattr(liq, c.key) for c in liq.__table__.columns},
            diferencia=service.diferencia_liquidacion(liq),
        )
    return RouteSessionDetailResponse(
        **{c.key: getattr(session, c.key) for c in session.__table__.columns},
        liquidation=liq_resp,
        ar_summary=detail.get("ar_summary"),
        rendicion=detail.get("rendicion"),
    )


@router.post("/route-sessions/{session_id}/close", response_model=RouteLiquidationResponse)
async def close_session(
    session_id: str,
    body: CloseSessionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_permission("ruta_caja:operate")),
):
    await _solo_su_sucursal(db, current_user, sesion=session_id)
    override_sup = None
    if body.diferencia_aprobada_motivo:
        from api.src.credit_accounts.service import resolve_user_approval_level
        lvl = await resolve_user_approval_level(db, current_user["id"], current_user["tenant_id"])
        if lvl < 2:
            raise HTTPException(status_code=403, detail="Se requiere nivel Gerente o Director para aprobar diferencias mayores a Gs 100.000")
        override_sup = current_user["id"]
    liq = await service.close_session(
        db,
        session_id=session_id,
        efectivo_declarado=body.efectivo_declarado,
        cheques_declarado=body.cheques_declarado,
        pagares_declarado=body.pagares_declarado,
        nc_aplicadas=body.nc_aplicadas,
        descuentos_autorizados=body.descuentos_autorizados,
        items=body.items,
        closed_by=current_user["id"],
        override_supervisor_id=override_sup,
        diferencia_aprobada_motivo=body.diferencia_aprobada_motivo,
    )
    return RouteLiquidationResponse(
        **{c.key: getattr(liq, c.key) for c in liq.__table__.columns},
        diferencia=service.diferencia_liquidacion(liq),
    )


# ───────────────────── Liquidations ───────────────────────────

@router.get("/route-liquidations/{liquidation_id}", response_model=RouteLiquidationResponse)
async def get_liquidation(
    liquidation_id: str,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_auth),
):
    liq = await service.get_liquidation(db, liquidation_id)
    return RouteLiquidationResponse(
        **{c.key: getattr(liq, c.key) for c in liq.__table__.columns},
        diferencia=service.diferencia_liquidacion(liq),
    )


@router.post("/route-liquidations/{liquidation_id}/authorize", response_model=RouteLiquidationResponse)
async def authorize_liquidation(
    liquidation_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_permission("ruta_caja:authorize")),
):
    await _solo_su_sucursal(db, current_user, liquidaciones=[liquidation_id])
    liq = await service.authorize_liquidation(db, liquidation_id, supervisor_id=current_user["id"])
    return RouteLiquidationResponse(
        **{c.key: getattr(liq, c.key) for c in liq.__table__.columns},
        diferencia=service.diferencia_liquidacion(liq),
    )


@router.post("/route-liquidations/{liquidation_id}/observe", response_model=RouteLiquidationResponse)
async def observe_liquidation(
    liquidation_id: str,
    body: ObserveRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_permission("ruta_caja:authorize")),
):
    await _solo_su_sucursal(db, current_user, liquidaciones=[liquidation_id])
    liq = await service.observe_liquidation(db, liquidation_id, current_user["id"], body.observaciones)
    return RouteLiquidationResponse(
        **{c.key: getattr(liq, c.key) for c in liq.__table__.columns},
        diferencia=service.diferencia_liquidacion(liq),
    )


@router.post("/route-liquidations/{liquidation_id}/reject", response_model=RouteLiquidationResponse)
async def reject_liquidation(
    liquidation_id: str,
    body: ObserveRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_permission("ruta_caja:authorize")),
):
    await _solo_su_sucursal(db, current_user, liquidaciones=[liquidation_id])
    liq = await service.reject_liquidation(db, liquidation_id, current_user["id"], body.observaciones)
    return RouteLiquidationResponse(
        **{c.key: getattr(liq, c.key) for c in liq.__table__.columns},
        diferencia=service.diferencia_liquidacion(liq),
    )


# ───────────────────── Treasury ───────────────────────────────

@router.get("/treasury/daily-summary", response_model=TreasuryDailySummaryResponse)
async def treasury_daily_summary(
    company_id: str,
    fecha: date = Query(...),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_auth),
):
    return await service.get_treasury_daily_summary(db, company_id, fecha)


@router.post("/treasury/bank-deposit", response_model=BankDepositResponse)
async def create_bank_deposit(
    body: BankDepositCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_permission("ruta_caja:deposit")),
):
    await _solo_su_sucursal(db, current_user, liquidaciones=body.route_liquidation_ids)
    safe_body = body.model_copy(update={"company_id": current_user["company_id"], "created_by": current_user["id"]})
    return await service.create_bank_deposit(db, safe_body)


@router.post("/treasury/global-close")
async def create_global_close(
    body: GlobalCloseRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_permission("ruta_caja:deposit")),
):
    await _solo_su_sucursal(db, current_user, sucursal=body.sucursal or "1", liquidaciones=body.route_liquidation_ids)
    return await service.create_global_closing(
        db,
        company_id=current_user["company_id"],
        fecha=body.fecha,
        sucursal=body.sucursal,
        user_id=current_user["id"],
        route_liquidation_ids=body.route_liquidation_ids,
    )


@router.get("/treasury/global-closings")
async def list_global_closings(
    company_id: str | None = Query(None),
    limit: int = Query(50, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_auth),
):
    return await service.list_global_closings(db, company_id or current_user["company_id"], limit=limit)


@router.get("/treasury/bank-deposits/{deposit_id}/boleta")
async def boleta_deposito(
    deposit_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_permission("ruta_caja:deposit")),
):
    return await service.boleta_deposito(db, current_user["company_id"], deposit_id)


@router.get("/treasury/global-closings/{closing_id}/planilla")
async def planilla_global_close(
    closing_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_permission("ruta_caja:deposit")),
):
    return await service.planilla_cierre_global(db, current_user["company_id"], closing_id)


@router.post("/treasury/global-closings/{closing_id}/revert")
async def revert_global_close(
    closing_id: str,
    body: RevertGlobalCloseRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_permission("ruta_caja:authorize")),
):
    from api.src.credit_accounts.service import resolve_user_approval_level
    lvl = await resolve_user_approval_level(db, current_user["id"], current_user["tenant_id"])
    if lvl < 2:
        raise HTTPException(status_code=403, detail="Se requiere nivel Gerente o Director para revertir un cierre global")
    return await service.revert_global_closing(
        db, current_user["company_id"], closing_id, body.motivo, current_user["id"]
    )


@router.post("/route-sessions/{session_id}/service-invoice")
async def create_service_invoice(
    session_id: str,
    body: ServiceInvoiceRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_permission("ruta_caja:operate")),
):
    """Tarea 1.7 / H7: factura de servicio con texto libre ligada a una sesión de caja abierta."""
    from api.src.ruta_caja.models import RouteSession
    from api.src.sales.schemas import SaleCreate, SaleItemInput
    from api.src.sales.service import create_sale
    import uuid as _uuid

    session = await db.get(RouteSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Sesión de caja no encontrada")
    if session.estado != "abierta":
        raise HTTPException(status_code=409, detail="La sesión de caja debe estar abierta para emitir una factura de servicio")
    if not body.items:
        raise HTTPException(status_code=400, detail="Debe ingresar al menos una línea de servicio")

    sale_data = SaleCreate(
        company_id=_uuid.UUID(str(current_user["company_id"])),
        customer_id=body.customer_id,
        punto_emision=body.punto_emision or "001",
        tipo_comprobante="factura",
        condicion=body.condicion or "contado",
        user_id=_uuid.UUID(str(current_user["id"])),
        route_session_id=session.id,
        # el legacy no controla crédito en las facturas de servicio: son cobros a proveedores y empresas que no compran a crédito
        skip_credit_check=True,
        observaciones=body.observaciones or f"Factura de servicio desde caja {session.id}",
        items=[
            SaleItemInput(
                product_id=None,
                descripcion=it.descripcion,
                cantidad=it.cantidad,
                precio_unitario=it.precio_unitario,
                iva_tasa=it.iva_tasa,
            )
            for it in body.items
        ],
    )
    try:
        sale = await create_sale(db, sale_data)
        await db.commit()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    sale_id, sid = str(sale.id), str(session.id)
    try:
        from api.src.sales.router import fire_sale_side_effects
        await fire_sale_side_effects(db, sale, "factura")
    except Exception:  # la factura ya está guardada: el error se ve en la Consola de Plataforma
        logging.getLogger("intelimarket.sales").exception("Factura de servicio %s: fallo asiento o emisión", sale_id)
        await db.rollback()
    r = (await db.execute(text("""SELECT s.numero, s.total::bigint AS total, s.estado, (SELECT max(a.fecha_vencimiento) FROM accounts_receivable a
        WHERE a.sale_id = s.id) AS vence FROM sales s WHERE s.id = :i"""), {"i": sale_id})).one()
    return {"id": sale_id, "numero": r.numero, "total": r.total, "estado": r.estado, "route_session_id": sid,
            "fecha_vencimiento": r.vence.isoformat() if r.vence else None}
