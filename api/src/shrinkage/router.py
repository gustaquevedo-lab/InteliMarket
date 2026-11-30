from datetime import datetime
from typing import Optional
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.auth.middleware import require_auth
from api.src.db import get_db
from api.src.shrinkage import service
from api.src.shrinkage.schemas import RegisterShrinkageRequest, ResolveAlertRequest

ASUNCION_TZ = ZoneInfo("America/Asuncion")
DEFAULT_COMPANY_ID = "00000000-0000-0000-0000-000000000010"

router = APIRouter(
    prefix="/api/v1/shrinkage",
    tags=["shrinkage"],
    dependencies=[Depends(require_auth)],
)


def _today_asuncion_str() -> str:
    return datetime.now(ASUNCION_TZ).date().isoformat()


@router.get("/dashboard")
async def get_dashboard(
    fecha: Optional[str] = Query(None),
    fecha_desde: Optional[str] = Query(None),
    fecha_hasta: Optional[str] = Query(None),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    today_str = _today_asuncion_str()
    desde = fecha_desde or fecha or today_str
    hasta = fecha_hasta or fecha or today_str
    cid = company_id or user.get("company_id", DEFAULT_COMPANY_ID)
    return await service.get_dashboard(db, cid, desde, hasta)


@router.get("/records")
async def list_records(
    fecha_desde: Optional[str] = Query(None),
    fecha_hasta: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    today_str = _today_asuncion_str()
    desde = fecha_desde or today_str
    hasta = fecha_hasta or today_str
    cid = company_id or user.get("company_id", DEFAULT_COMPANY_ID)
    return await service.list_records(db, cid, desde, hasta, category)


@router.post("/records")
async def register_shrinkage(
    payload: RegisterShrinkageRequest,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    cid = payload.company_id or user.get("company_id", DEFAULT_COMPANY_ID)
    uid = UUID(user["id"]) if user.get("id") else None
    uname = user.get("nombre") or user.get("email") or "Sistema"
    try:
        return await service.register_shrinkage(db, cid, payload, user_id=uid, user_nombre=uname)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/alerts")
async def list_alerts(
    status: Optional[str] = Query(None),
    is_resolved: Optional[bool] = Query(None),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    cid = company_id or user.get("company_id", DEFAULT_COMPANY_ID)
    return await service.list_alerts(db, cid, status=status, is_resolved=is_resolved)


@router.post("/alerts/{alert_id}/resolve")
async def resolve_alert(
    alert_id: str,
    payload: Optional[ResolveAlertRequest] = None,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    cid = user.get("company_id", DEFAULT_COMPANY_ID)
    resolved_by = (payload.resolved_by if payload else None) or user.get("id")
    try:
        return await service.resolve_alert(db, cid, alert_id, resolved_by=resolved_by)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/recommendations")
async def list_recommendations(
    is_applied: Optional[bool] = Query(None),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    cid = company_id or user.get("company_id", DEFAULT_COMPANY_ID)
    return await service.list_recommendations(db, cid, is_applied=is_applied)


@router.post("/recommendations/{rec_id}/apply")
async def apply_recommendation(
    rec_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    cid = user.get("company_id", DEFAULT_COMPANY_ID)
    try:
        return await service.apply_recommendation(db, cid, rec_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
