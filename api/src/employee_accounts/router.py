"""Router FastAPI de cuenta corriente del personal (Etapa 3.1)."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.auth.middleware import require_auth
from api.src.auth.rbac import require_role
from api.src.db import get_db
from api.src.sales_orders.permisos import exigir
from api.src.employee_accounts import service
from api.src.employee_accounts.schemas import (
    BatchMovementCreate,
    CancelMovementRequest,
    EmployeeCreate,
    EmployeeUpdate,
    MovementCreate,
)

_PRIVILEGED_ROLES = {"admin", "superadmin", "super_admin", "owner", "gerente", "gerente_comercial", "supervisor", "tesoreria", "contador", "rrhh", "encargado"}

# Saldos y anticipos del personal: un vendedor no los ve ni los carga.
router = APIRouter(
    prefix="/api/v1/employee-accounts",
    tags=["employee-accounts"],
    dependencies=[Depends(require_role(*_PRIVILEGED_ROLES))],
)


def _company_id_from_user(user: dict, override: Optional[str] = None) -> str:
    return override or user.get("company_id") or "00000000-0000-0000-0000-000000000010"


@router.get("/employees")
async def list_employees(db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth)):
    return await service.list_employees(db, _company_id_from_user(user))


@router.post("/employees", status_code=201)
async def create_employee(body: EmployeeCreate, db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth)):
    try:
        # los nombres de columna salen del esquema, no de quien llama
        res = await service.create_employee(db, _company_id_from_user(user), body.model_dump(exclude_unset=True))
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    await db.commit()
    return res


@router.get("/padron")
async def padron(db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth)):
    return await service.padron(db, _company_id_from_user(user))


@router.patch("/employees/{codigo}", status_code=204)
async def update_employee(codigo: str, body: EmployeeUpdate, db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth)):
    await exigir(db, user, _company_id_from_user(user), "users:manage")
    try:
        await service.update_employee(db, _company_id_from_user(user), codigo, body.model_dump(exclude_unset=True))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    await db.commit()


@router.get("/movements")
async def list_movements(
    periodo_ym: Optional[str] = Query(None),
    employee_codigo: Optional[str] = Query(None),
    cedula: Optional[str] = Query(None),
    tipo: Optional[str] = Query(None),
    cerrado: Optional[bool] = Query(None),
    tercero_nombre: Optional[str] = Query(None),
    include_anulados: bool = Query(False),
    limit: int = Query(500, le=2000),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    return await service.list_movements(
        db,
        _company_id_from_user(user, company_id),
        periodo_ym=periodo_ym,
        employee_codigo=employee_codigo,
        cedula=cedula,
        tipo=tipo,
        cerrado=cerrado,
        tercero_nombre=tercero_nombre,
        include_anulados=include_anulados,
        limit=limit,
    )


@router.post("/movements", status_code=201)
async def create_movement(
    body: MovementCreate,
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    try:
        await service.completar_persona(db, _company_id_from_user(user, company_id), body)
        res = await service.create_movement(
            db, _company_id_from_user(user, company_id), body, created_by=user.get("sub"),
        )
        await db.commit()
        return res
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/batch", status_code=201)
async def create_batch(
    body: BatchMovementCreate,
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    try:
        res = await service.create_movements_batch(
            db, _company_id_from_user(user, company_id), body, created_by=user.get("sub"),
        )
        await db.commit()
        return res
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/movements/{movement_id}/cancel")
async def cancel_movement(
    movement_id: str,
    body: CancelMovementRequest,
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    try:
        res = await service.cancel_movement(
            db, _company_id_from_user(user, company_id), movement_id, body.motivo, user.get("sub"),
        )
        await db.commit()
        return res
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/statement")
async def employee_statement(
    employee_codigo: Optional[str] = Query(None),
    cedula: Optional[str] = Query(None),
    periodo_ym: Optional[str] = Query(None),
    solo_pendientes: bool = Query(False),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    try:
        return await service.get_employee_statement(
            db,
            _company_id_from_user(user, company_id),
            employee_codigo=employee_codigo,
            cedula=cedula,
            periodo_ym=periodo_ym,
            solo_pendientes=solo_pendientes,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/balances")
async def balances(
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    return await service.get_balances(db, _company_id_from_user(user, company_id))


@router.get("/period-summary")
async def period_summary(
    periodo_ym: str = Query(..., description="YYYY-MM"),
    solo_pendientes: bool = Query(True),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    return await service.get_period_summary(
        db, _company_id_from_user(user, company_id), periodo_ym, solo_pendientes=solo_pendientes,
    )


@router.get("/terceros-summary")
async def terceros_summary(
    periodo_ym: str = Query(..., description="YYYY-MM"),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    return await service.get_terceros_summary(
        db, _company_id_from_user(user, company_id), periodo_ym,
    )
