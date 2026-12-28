"""Credit account router"""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from decimal import Decimal

from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.rbac.deps import require_permission
from api.src.credit_accounts import service
from api.src.credit_accounts.ficha import ficha_credito
from api.src.sales_orders import permisos
from api.src.credit_accounts.schemas import (
    CreditAccountCreate,
    CreditAccountUpdate,
    CreditAccountResponse,
    CreditAccountHistoryResponse,
    ApprovalTiersConfig,
    BulkSuspendCreditRequest,
    CreditPayment,
    MoraConfig,
    MoraPreviewResponse,
    WriteoffRequestCreate,
    DunningConfig,
    DunningPreviewResponse,
    CustomerAdvanceCreate,
    CustomerAdvanceResponse,
    ApplyAdvanceRequest,
)

router = APIRouter(prefix="/api/v1/credit-accounts", tags=["credit-accounts"])
approval_router = APIRouter(prefix="/api/v1/credit-approval-requests", tags=["credit-accounts"])
writeoff_router = APIRouter(prefix="/api/v1/receivable-writeoff-requests", tags=["credit-accounts"])
advances_router = APIRouter(prefix="/api/v1/customer-advances", tags=["credit-accounts"])


class RejectBody(BaseModel):
    motivo: str = ""


class ApproveBody(BaseModel):
    motivo: str = ""


@router.post("", response_model=CreditAccountResponse)
async def create_account(
    data: CreditAccountCreate,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    data.company_id = user["company_id"]
    await permisos.exigir(db, user, data.company_id, "customers:credit_limit")
    return await service.create_credit_account(db, data)


@router.get("", response_model=list[CreditAccountResponse])
async def list_accounts(
    company_id: str | None = Query(None),
    activo: bool | None = None,
    search: str | None = None,
    limit: int = Query(100, le=1000),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    target_company_id = company_id or user.get("company_id") or "00000000-0000-0000-0000-000000000010"
    return await service.list_credit_accounts(
        db, target_company_id, activo=activo, search=search, limit=limit, offset=offset
    )


@router.get("/resumen")
async def resumen_accounts(db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.resumen_credito(db, user["company_id"])


@router.get("/companies/{company_id}", response_model=list[CreditAccountResponse])
async def list_accounts_by_company(
    company_id: str,
    activo: bool | None = None,
    search: str | None = None,
    limit: int = Query(100, le=1000),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.list_credit_accounts(
        db, company_id, activo=activo, search=search, limit=limit, offset=offset
    )


@router.get("/customer/{customer_id}", response_model=CreditAccountResponse | None)
async def get_account_by_customer(
    customer_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    account = await service.get_credit_account_by_customer(db, user["company_id"], customer_id)
    if account:
        await service._pedidos_abiertos(db, [account])
    return account


@router.get("/customer/{customer_id}/ficha")
async def ficha_para_decidir(customer_id: str, db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    """Regla 02-14: lo que debe, lo que pagó y lo que compra el cliente, para aprobar un crédito o un cheque."""
    ficha = await ficha_credito(db, user["company_id"], customer_id)
    if not ficha:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
    return ficha


@router.put("/customer/{customer_id}/preventa")
async def habilitar_preventa(customer_id: str, habilitada: bool, db: AsyncSession = Depends(get_db),
                             user=Depends(require_permission("customers:credit_limit"))):
    """Regla 01-15: el vendedor puede ofrecerle crédito a este cliente (LIMAUT en el legacy)."""
    r = await db.execute(text("UPDATE customers SET credito_preventa_habilitado = :h WHERE id = :k AND company_id = :c"),
                         {"h": habilitada, "k": customer_id, "c": str(user["company_id"])})
    if not r.rowcount:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
    await db.commit()
    return {"habilitada": habilitada}


@router.get("/{account_id}", response_model=CreditAccountResponse)
async def get_account(
    account_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    account = await service.get_credit_account(db, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    await service._pedidos_abiertos(db, [account])
    return account


@router.post("/bulk-suspend")
async def bulk_suspend(
    data: BulkSuspendCreditRequest,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("customers:credit_limit")),
):
    return await service.bulk_suspend_credit(
        db, user["company_id"], user["id"], data.motivo, incluir_tipos=data.incluir_tipos
    )


@router.get("/approval-tiers/config", response_model=ApprovalTiersConfig)
async def get_approval_tiers(
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_approval_tiers_config(db, user["company_id"])


@router.put("/approval-tiers/config", response_model=ApprovalTiersConfig)
async def update_approval_tiers(
    data: ApprovalTiersConfig,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("customers:credit_limit")),
):
    try:
        return await service.update_approval_tiers_config(db, user["company_id"], data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{account_id}/history", response_model=list[CreditAccountHistoryResponse])
async def list_history(
    account_id: str,
    limit: int = Query(100, le=500),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.list_credit_account_history(db, user["company_id"], account_id=account_id, limit=limit)


@router.patch("/{account_id}", response_model=CreditAccountResponse)
async def update_account(
    account_id: str,
    data: CreditAccountUpdate,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_permission("customers:credit_limit")),
):
    try:
        account = await service.update_credit_account(db, account_id, data, user_id=user["id"])
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    return account


@router.post("/{account_id}/payment")
async def make_payment(
    account_id: str,
    data: CreditPayment,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    account = await service.get_credit_account(db, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    await permisos.exigir(db, user, account.company_id, "ruta_caja:operate")
    result = await service.process_payment(db, user["company_id"], str(account.customer_id), data)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.get("/{account_id}/movements", response_model=list[dict])
async def list_movements(
    account_id: str,
    limit: int = Query(50, le=100),
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_movements(db, account_id, limit=limit, offset=offset)


@router.get("/mora/config", response_model=MoraConfig)
async def get_mora_config(
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_mora_config(db, user["company_id"])


@router.patch("/mora/config", response_model=MoraConfig)
async def update_mora_config(
    data: MoraConfig,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    from api.src.rbac.service import get_user_roles
    import uuid as _uuid

    roles = {r["role_name"] for r in await get_user_roles(db, _uuid.UUID(user["id"]), _uuid.UUID(user["tenant_id"]))}
    if not roles & {"Gerente", "Finanzas"}:
        raise HTTPException(status_code=403, detail="Se requiere rol Gerente o Finanzas para configurar el recargo por mora")
    return await service.update_mora_config(db, user["company_id"], data)


@router.get("/mora/preview", response_model=MoraPreviewResponse)
async def preview_mora(
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_mora_preview(db, user["company_id"])


@router.post("/mora/aplicar")
async def apply_mora(
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    from api.src.rbac.service import get_user_roles
    import uuid as _uuid

    roles = {r["role_name"] for r in await get_user_roles(db, _uuid.UUID(user["id"]), _uuid.UUID(user["tenant_id"]))}
    if not roles & {"Gerente", "Finanzas"}:
        raise HTTPException(status_code=403, detail="Se requiere rol Gerente o Finanzas para aplicar recargos por mora")
    return await service.apply_mora_surcharges(db, user["company_id"], user["id"])


@router.get("/dunning/config", response_model=DunningConfig)
async def get_dunning_config(
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_dunning_config(db, user["company_id"])


@router.patch("/dunning/config", response_model=DunningConfig)
async def update_dunning_config(
    data: DunningConfig,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    from api.src.rbac.service import get_user_roles
    import uuid as _uuid

    roles = {r["role_name"] for r in await get_user_roles(db, _uuid.UUID(user["id"]), _uuid.UUID(user["tenant_id"]))}
    if not roles & {"Gerente", "Finanzas"}:
        raise HTTPException(status_code=403, detail="Se requiere rol Gerente o Finanzas para configurar el dunning automático")
    return await service.update_dunning_config(db, user["company_id"], data)


@router.get("/dunning/preview", response_model=DunningPreviewResponse)
async def preview_dunning(
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_dunning_preview(db, user["company_id"])


@router.post("/dunning/run")
async def run_dunning(
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    from api.src.rbac.service import get_user_roles
    import uuid as _uuid

    roles = {r["role_name"] for r in await get_user_roles(db, _uuid.UUID(user["id"]), _uuid.UUID(user["tenant_id"]))}
    if not roles & {"Gerente", "Finanzas"}:
        raise HTTPException(status_code=403, detail="Se requiere rol Gerente o Finanzas para enviar recordatorios de cobro")
    return await service.run_dunning(db, user["company_id"])


@advances_router.post("", response_model=CustomerAdvanceResponse)
async def create_advance(
    data: CustomerAdvanceCreate,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    await permisos.exigir(db, user, user["company_id"], "ruta_caja:operate")
    return await service.create_customer_advance(db, user["company_id"], data, user["id"])


@advances_router.get("", response_model=list[CustomerAdvanceResponse])
async def list_advances(
    customer_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.list_customer_advances(db, user["company_id"], customer_id=customer_id)


@advances_router.get("/customer/{customer_id}/balance")
async def get_advance_balance(
    customer_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    balance = await service.get_customer_advance_balance(db, user["company_id"], customer_id)
    return {"customer_id": customer_id, "monto_disponible": float(balance)}


@advances_router.post("/{advance_id}/apply")
async def apply_advance(
    advance_id: str,
    data: ApplyAdvanceRequest,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    await permisos.exigir(db, user, user["company_id"], "ruta_caja:operate")
    result = await service.apply_advance(
        db, user["company_id"], advance_id, str(data.accounts_receivable_id), Decimal(str(data.monto)), user["id"]
    )
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@writeoff_router.post("")
async def create_writeoff_request(
    data: WriteoffRequestCreate,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    result = await service.request_writeoff(db, user["company_id"], data, user["id"])
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"success": True}


@writeoff_router.get("")
async def list_writeoff_requests(
    estado: str | None = Query("pendiente"),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    requests = await service.list_writeoff_requests(db, user["company_id"], estado=estado)
    return [
        {
            "id": str(r["id"]), "accounts_receivable_id": str(r["accounts_receivable_id"]),
            "customer_id": str(r["customer_id"]), "customer_nombre": r["customer_nombre"],
            "numero_documento": r["numero_documento"], "monto": float(r["monto"]),
            "motivo": r["motivo"], "estado": r["estado"],
            "aprobado_gerente_id": str(r["aprobado_gerente_id"]) if r["aprobado_gerente_id"] else None,
            "aprobado_finanzas_id": str(r["aprobado_finanzas_id"]) if r["aprobado_finanzas_id"] else None,
            "created_at": r["created_at"],
        }
        for r in requests
    ]


@writeoff_router.post("/{request_id}/approve")
async def approve_writeoff_request(
    request_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    result = await service.approve_writeoff(db, request_id, user["id"], user["tenant_id"])
    if "error" in result:
        raise HTTPException(status_code=403 if "No autorizado" in result["error"] else 400, detail=result["error"])
    return {"success": True, "completo": result["completo"]}


@writeoff_router.post("/{request_id}/reject")
async def reject_writeoff_request(
    request_id: str,
    body: RejectBody,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    result = await service.reject_writeoff(db, request_id, user["id"], user["tenant_id"], body.motivo)
    if "error" in result:
        raise HTTPException(status_code=403 if "No autorizado" in result["error"] else 400, detail=result["error"])
    return {"success": True}


@approval_router.get("")
async def list_approval_requests(
    estado: str | None = Query("pendiente"),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    requests = await service.list_approval_requests(db, user["company_id"], estado=estado)
    out = []
    for r in requests:
        detalle = r.detalle if isinstance(r.detalle, dict) else {}
        motivo_txt = detalle.get("mensaje") or (
            "Cliente con cuotas vencidas en mora"
            if (r.saldo_disponible is not None and float(r.saldo_disponible) >= float(r.monto) and (r.motivo or "") == "mora")
            else (r.motivo or "credito")
        )
        out.append({
            "id": str(r.id),
            "sale_id": str(r.sale_id) if r.sale_id else None,
            "order_id": str(r.order_id) if getattr(r, "order_id", None) else None,
            "customer_id": str(r.customer_id),
            "customer_nombre": r.customer_nombre or "Cliente",
            "cliente_nombre": r.customer_nombre or "Cliente",
            "monto": float(r.monto),
            "limite_credito": float(r.limite_credito) if r.limite_credito is not None else 0.0,
            "saldo_disponible": float(r.saldo_disponible) if r.saldo_disponible is not None else 0.0,
            "exceso": max(0.0, float(r.monto) - (float(r.saldo_disponible) if r.saldo_disponible is not None else 0.0)),
            "nivel_requerido": int(getattr(r, "nivel_requerido", None) or 1),
            "estado": r.estado,
            "motivo_codigo": r.motivo,
            "motivo_clave": r.motivo,
            "motivo": motivo_txt,
            "aprobado_por": str(r.aprobado_por) if getattr(r, "aprobado_por", None) else None,
            "aprobado_nivel": getattr(r, "aprobado_nivel", None),
            "aprobado_motivo": getattr(r, "aprobado_motivo", None),
            "aprobado_supervisor_id": str(r.aprobado_supervisor_id) if r.aprobado_supervisor_id else None,
            "aprobado_gerente_id": str(r.aprobado_gerente_id) if r.aprobado_gerente_id else None,
            "aprobado_director_id": str(r.aprobado_director_id) if getattr(r, "aprobado_director_id", None) else None,
            "created_at": r.created_at,
        })
    return out


@approval_router.post("/{request_id}/approve")
async def approve_approval_request(
    request_id: str,
    body: ApproveBody | None = None,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    motivo = body.motivo if body else ""
    try:
        result = await service.approve_credit_request(db, request_id, user["id"], user["tenant_id"], motivo=motivo)
    except ValueError as e:  # p. ej. stock insuficiente al confirmar la venta
        raise HTTPException(status_code=400, detail=str(e))
    if "error" in result:
        raise HTTPException(status_code=403 if "No autorizado" in result["error"] else 400, detail=result["error"])

    if result["completo"] and result["request"].sale_id:
        from api.src.sales.router import fire_sale_side_effects
        from api.src.sales.service import get_sale
        sale = await get_sale(db, str(result["request"].sale_id))
        if sale:
            await fire_sale_side_effects(db, sale, sale.tipo_comprobante)

    return {"success": True, "completo": result["completo"]}


@approval_router.post("/{request_id}/reject")
async def reject_approval_request(
    request_id: str,
    body: RejectBody,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    result = await service.reject_credit_request(db, request_id, user["id"], user["tenant_id"], body.motivo)
    if "error" in result:
        raise HTTPException(status_code=403 if "No autorizado" in result["error"] else 400, detail=result["error"])
    return {"success": True}


class ActividadResolucionBody(BaseModel):
    accion: str  # "aprobar" | "corregir" | "rechazar"


@approval_router.post("/{request_id}/actividades")
@router.post("/approvals/{request_id}/actividades")
async def resolver_actividades(
    request_id: str,
    body: ActividadResolucionBody,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    lvl = await service.resolve_user_approval_level(db, user["id"], user["tenant_id"])
    if lvl < 1:
        raise HTTPException(status_code=403, detail="No autorizado: se requiere rol Encargado, Gerente o Director")
    try:
        result = await service.resolver_aprobacion_actividades(db, request_id, body.accion, user["id"])
    except ValueError as e:  # p. ej. stock insuficiente al confirmar la venta
        raise HTTPException(status_code=400, detail=str(e))
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result

