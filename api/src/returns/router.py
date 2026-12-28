import logging
from datetime import date
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.returns.schemas import ReturnCreate, ReturnResponse, ReturnWithItems, ReturnApprove
from api.src.returns import service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["returns"], dependencies=[Depends(require_auth)])


class RejectReturnBody(BaseModel):
    motivo: str = ""


@router.post("/returns", response_model=ReturnResponse, status_code=status.HTTP_201_CREATED)
async def create_return(
    body: ReturnCreate,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    body.company_id = uuid.UUID(str(user["company_id"]))
    if not body.user_id:
        body.user_id = uuid.UUID(str(user["sub"]))
    try:
        await service.validar_motivo(db, body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    try:
        ret = await service.create_return(db, body)
        await db.commit()
        await db.refresh(ret)
        return ret
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/companies/{company_id}/returns", response_model=list[ReturnResponse])
async def list_returns(
    company_id: str,
    estado: str | None = Query(None),
    limit: int = Query(50, le=500),
    offset: int = Query(0, ge=0),
    search: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_returns(db, company_id, estado, limit=limit, offset=offset, search=search)


@router.get("/companies/{company_id}/returns/kpi")
async def returns_kpi(company_id: str, db: AsyncSession = Depends(get_db)):
    return await service.get_returns_kpi(db, company_id)


@router.get("/returns/motivos")
async def list_motivos():
    return service.RETURN_MOTIVOS


@router.get("/returns/motivos/catalogo")
async def catalogo_motivos(db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.catalogo_motivos(db, user["company_id"])


@router.get("/returns/por-motivo")
async def notas_por_motivo(desde: date, hasta: date, db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.notas_por_motivo(db, user["company_id"], desde, hasta)


@router.get("/returns/{return_id}", response_model=ReturnWithItems)
async def get_return(return_id: str, db: AsyncSession = Depends(get_db)):
    result = await service.get_return_with_items(db, return_id)
    if not result:
        raise HTTPException(status_code=404, detail="Devolución no encontrada")
    return result


@router.post("/returns/{return_id}/approve", response_model=ReturnResponse)
async def approve_return(
    return_id: str,
    body: ReturnApprove | None = None,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    from api.src.credit_accounts.service import resolve_user_approval_level

    lvl = await resolve_user_approval_level(db, user["id"], user["tenant_id"])
    if lvl < 1:
        raise HTTPException(status_code=403, detail="No autorizado: se requiere rol Encargado, Gerente o Director")
    approve_data = ReturnApprove(
        aprobado_por=uuid.UUID(str(user["sub"])),
        warehouse_id=body.warehouse_id if body else None,
    )
    try:
        result = await service.approve_return(db, return_id, approve_data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo aprobar la devolución")
    await db.commit()

    if result.nota_credito_id:
        try:
            from api.src.intelifact import emision
            if await emision.config_activa(db, user["company_id"]):
                await emision.emitir_nota_credito(db, str(result.nota_credito_id))
        except Exception as exc:
            logger.warning("No se pudo emitir NC electrónica %s vía Intelifact: %s", result.nota_credito_id, exc)
    return result


@router.post("/returns/{return_id}/reject", response_model=ReturnResponse)
async def reject_return(
    return_id: str,
    motivo: str | None = Query(None),
    body: RejectReturnBody | None = None,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    from api.src.credit_accounts.service import resolve_user_approval_level

    lvl = await resolve_user_approval_level(db, user["id"], user["tenant_id"])
    if lvl < 1:
        raise HTTPException(status_code=403, detail="No autorizado: se requiere rol Encargado, Gerente o Director")
    motivo_txt = (motivo or (body.motivo if body else "") or "").strip() or "Rechazado"
    motivo_txt += f" ({user.get('user_nombre') or user.get('user_email') or user['id']})"
    result = await service.reject_return(db, return_id, motivo_txt)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo rechazar la devolución")
    await db.commit()
    return result


@router.post("/returns/{return_id}/anular", response_model=ReturnResponse)
async def anular_nota(return_id: uuid.UUID, body: RejectReturnBody, db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    """Solo en empresas con control estricto: en las demás la nota se corrige con otro documento."""
    from api.src.sales_orders import permisos

    if not await permisos.regla_empresa(db, user["company_id"], permisos.CONTROL_ESTRICTO):
        raise HTTPException(status_code=404, detail="No disponible")
    await permisos.exigir(db, user, user["company_id"], "sales:cancel")
    try:
        nota = await service.anular_nota(db, uuid.UUID(str(user["company_id"])), return_id, body.motivo, uuid.UUID(str(user["id"])))
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    await db.commit()
    return nota
