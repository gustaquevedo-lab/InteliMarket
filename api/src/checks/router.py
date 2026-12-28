"""Checks/pagares router"""

import uuid as _uuid
from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.rbac.deps import require_permission
from api.src.checks import service
from api.src.sales_orders import permisos
from api.src.checks.schemas import (
    CheckCreate, CheckResponse, CheckChangeStatus, CheckReplace, CheckEventResponse,
    ChequeAuthorizationCreate, ChequeAuthorizationResponse,
    TransferMaturedChecksRequest, UpdateCheckDueDateRequest, CollectCheckRequest,
)

router = APIRouter(prefix="/api/v1/checks", tags=["checks"])


async def _solo_por_caja(db: AsyncSession, company_id) -> None:
    """Con control estricto el documento entra y se cobra en la rendición de caja, que mueve la plata y hace el asiento (05-13)."""
    if await permisos.regla_empresa(db, company_id, permisos.CONTROL_ESTRICTO):
        raise HTTPException(status_code=409, detail="Los cheques y pagarés se reciben y se cobran en la rendición de caja")


@router.post("", response_model=CheckResponse)
async def create_check(
    data: CheckCreate, db: AsyncSession = Depends(get_db), user=Depends(require_auth),
):
    await _solo_por_caja(db, user["company_id"])
    data.company_id = user["company_id"]
    exception_by = None
    exception_motivo = None
    if data.excepcion_motivo:
        from api.src.credit_accounts.service import resolve_user_approval_level
        lvl = await resolve_user_approval_level(db, user["id"], user["tenant_id"])
        if lvl < 1:
            raise HTTPException(status_code=403, detail="Se requiere nivel Encargado o superior para excepción de cheque")
        exception_by = _uuid.UUID(str(user["id"]))
        exception_motivo = data.excepcion_motivo
    try:
        return await service.create_check(
            db, data,
            require_authorization=True,
            exception_by=exception_by,
            exception_motivo=exception_motivo,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/authorizations", response_model=ChequeAuthorizationResponse)
async def create_authorization(
    data: ChequeAuthorizationCreate,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("customers:credit_limit")),
):
    try:
        return await service.create_cheque_authorization(db, user["company_id"], data, user["id"])
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/authorizations", response_model=list[ChequeAuthorizationResponse])
async def list_authorizations(
    customer_id: str | None = Query(None),
    estado: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.list_cheque_authorizations(db, user["company_id"], customer_id=customer_id, estado=estado)


@router.delete("/authorizations/{auth_id}")
async def cancel_authorization(
    auth_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("customers:credit_limit")),
):
    res = await service.cancel_cheque_authorization(db, user["company_id"], auth_id)
    if "error" in res:
        raise HTTPException(status_code=res.get("status", 400), detail=res["error"])
    return res


@router.get("", response_model=list[CheckResponse])
async def list_checks(
    customer_id: str | None = Query(None),
    estado: str | None = Query(None),
    tipo: str | None = Query(None),
    search: str | None = Query(None),
    vigente_only: bool = Query(False),
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    limit: int = Query(100, le=2000),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.list_checks(
        db, user["company_id"], customer_id, estado, tipo, search, vigente_only, fecha_desde, fecha_hasta, limit=limit, offset=offset
    )


@router.get("/summary")
async def get_summary(
    vigente_only: bool = Query(False),
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_checks_summary(db, user["company_id"], vigente_only, fecha_desde, fecha_hasta)


@router.get("/cartera")
async def get_cartera(
    dias: int = Query(30, le=180),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_cartera(db, user["company_id"], dias=dias)


@router.get("/maturing")
async def get_maturing(
    hasta: date = Query(...),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.list_maturing_checks(db, user["company_id"], hasta=hasta)


@router.post("/transfer-matured")
async def transfer_matured(
    body: TransferMaturedChecksRequest,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("ruta_caja:operate")),
):
    return await service.transfer_matured_checks(
        db, user["company_id"], body.check_ids, user.get("id"), route_session_id=body.route_session_id
    )


@router.patch("/{check_id}/due-date")
async def update_due_date(
    check_id: str,
    body: UpdateCheckDueDateRequest,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("ruta_caja:operate")),
):
    res = await service.update_check_due_date(
        db, user["company_id"], check_id, body.fecha_vencimiento, body.motivo, user.get("id")
    )
    if "error" in res:
        raise HTTPException(status_code=res.get("status", 400), detail=res["error"])
    return res


@router.post("/{check_id}/collect")
async def collect_check(
    check_id: str,
    body: CollectCheckRequest,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("ruta_caja:operate")),
):
    await _solo_por_caja(db, user["company_id"])
    res = await service.collect_check(
        db, user["company_id"], check_id, body.monto, body.forma_pago, user.get("id"),
        route_session_id=body.route_session_id, observaciones=body.observaciones,
    )
    if "error" in res:
        raise HTTPException(status_code=res.get("status", 400), detail=res["error"])
    return res


@router.post("/{check_id}/bounce")
async def bounce_check_alias(
    check_id: str,
    body: dict,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("ruta_caja:operate")),
):
    from api.src.accounts_receivable.service import bounce_client_cheque
    res = await bounce_client_cheque(db, user["company_id"], check_id, (body or {}).get("motivo", ""), user.get("id"),
                                     bank_account_id=(body or {}).get("bank_account_id"))
    if "error" in res:
        raise HTTPException(status_code=res.get("status", 400), detail=res["error"])
    return res


@router.get("/{check_id}", response_model=CheckResponse)
async def get_check(check_id: str, db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    check = await service.get_check(db, check_id)
    if not check:
        raise HTTPException(status_code=404, detail="Cheque/pagare no encontrado")
    return check


@router.get("/{check_id}/events", response_model=list[CheckEventResponse])
async def get_events(check_id: str, db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_events(db, check_id)


@router.post("/{check_id}/status", response_model=CheckResponse)
async def change_status(
    check_id: str, data: CheckChangeStatus, db: AsyncSession = Depends(get_db), user=Depends(require_auth),
):
    try:
        result = await service.change_check_status(db, check_id, data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not result:
        raise HTTPException(status_code=400, detail="Transicion de estado invalida")
    return result


@router.post("/{check_id}/replace", response_model=CheckResponse)
async def replace_check(
    check_id: str, data: CheckReplace, db: AsyncSession = Depends(get_db), user=Depends(require_auth),
):
    await _solo_por_caja(db, user["company_id"])
    result = await service.replace_check(db, check_id, data)
    if not result:
        raise HTTPException(status_code=400, detail="Solo se puede reemplazar un cheque/pagare rechazado")
    return result
