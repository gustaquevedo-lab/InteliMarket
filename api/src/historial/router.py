from datetime import date
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.auth.middleware import require_auth
from api.src.db import get_db
from api.src.historial import service

router = APIRouter(prefix="/api/v1/historial-cambios", tags=["historial"])


@router.get("")
async def historial(
    tipo: Optional[Literal["cliente", "producto", "proveedor", "persona", "usuario", "rol"]] = None,
    registro: Optional[UUID] = None, buscar: Optional[str] = Query(None, max_length=80),
    desde: Optional[date] = None, hasta: Optional[date] = None,
    limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth),
):
    return await service.listar(db, user["company_id"], tipo, registro, buscar, desde, hasta, limit, offset)
