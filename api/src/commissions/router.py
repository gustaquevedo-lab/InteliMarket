import csv
import io
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.commissions.schemas import (
    CommissionRuleCreate, CommissionRuleUpdate, CommissionRuleResponse,
    SalesCommissionResponse,
)
from api.src.commissions import service

router = APIRouter(prefix="/api/v1", tags=["commissions"], dependencies=[Depends(require_auth)])

_ADMIN_ROLES = {"admin", "superadmin", "super_admin", "owner", "gerente", "gerente_comercial"}


def _solo_admin(user: dict) -> None:
    if not (user.get("is_superadmin") or (user.get("rol") or "").lower() in _ADMIN_ROLES):
        raise HTTPException(status_code=403, detail="No autorizado para ver o aprobar liquidaciones de comisión.")


@router.post("/commission-rules", response_model=CommissionRuleResponse, status_code=status.HTTP_201_CREATED)
async def create_rule(body: CommissionRuleCreate, db: AsyncSession = Depends(get_db)):
    return await service.create_rule(db, body)


@router.get("/commission-rules/{rule_id}", response_model=CommissionRuleResponse)
async def get_rule(rule_id: str, db: AsyncSession = Depends(get_db)):
    result = await service.get_rule(db, rule_id)
    if not result:
        raise HTTPException(status_code=404, detail="Regla no encontrada")
    return result


@router.get("/companies/{company_id}/commission-rules", response_model=list[CommissionRuleResponse])
async def list_rules(
    company_id: str, activo: bool | None = Query(None), db: AsyncSession = Depends(get_db),
):
    return await service.list_rules(db, company_id, activo)


@router.put("/commission-rules/{rule_id}", response_model=CommissionRuleResponse)
async def update_rule(rule_id: str, body: CommissionRuleUpdate, db: AsyncSession = Depends(get_db)):
    result = await service.update_rule(db, rule_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="Regla no encontrada")
    return result


@router.delete("/commission-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(rule_id: str, db: AsyncSession = Depends(get_db)):
    deleted = await service.delete_rule(db, rule_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Regla no encontrada")


@router.get("/companies/{company_id}/commissions", response_model=list[SalesCommissionResponse])
async def list_commissions(
    company_id: str,
    vendedor_id: str | None = Query(None),
    estado: str | None = Query(None),
    limit: int = Query(200, le=1000),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_commissions(db, company_id, vendedor_id, estado, limit=limit, offset=offset)


@router.post("/commissions/{commission_id}/pay", response_model=SalesCommissionResponse)
async def pay_commission(commission_id: str, db: AsyncSession = Depends(get_db)):
    result = await service.pay_commission(db, commission_id)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo pagar la comisión")
    return result


@router.get("/companies/{company_id}/commissions/summary")
async def commission_summary(company_id: str, db: AsyncSession = Depends(get_db)):
    return await service.get_commission_summary(db, company_id)


@router.post("/companies/{company_id}/commissions/calculate-batch")
async def calculate_batch_commissions(company_id: str, db: AsyncSession = Depends(get_db)):
    raise HTTPException(
        status_code=410,
        detail="Cálculo por venta retirado (regla 10-20). Use /api/v1/commissions/monthly-base o /api/v1/commissions/simulate-monthly.",
    )


@router.get("/commissions/monthly-base")
async def monthly_base(
    periodo_ym: str = Query(..., description="YYYY-MM"),
    dias_mora: int = Query(60, ge=0, le=365),
    include_breakdown: bool = Query(False),
    fmt: str = Query("json"),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    _solo_admin(user)
    cid = company_id or user.get("company_id") or "00000000-0000-0000-0000-000000000010"
    try:
        res = await service.get_monthly_commission_base(
            db, cid, periodo_ym, dias_mora=dias_mora, include_breakdown=include_breakdown,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if fmt == "csv" and include_breakdown:
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=["vendedor_codigo", "proveedor", "linea", "neto_sin_iva_gs"])
        w.writeheader()
        w.writerows(res["breakdown"])
        return Response(content="\ufeff" + buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="ventas_vendedor_linea_{periodo_ym}.csv"'})
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=[
                "vendedor_codigo", "vendedor_nombre", "facturas_cnt", "devoluciones_cnt",
                "nc_descuento_excl_cnt", "venta_bruta_sin_iva_gs", "devoluciones_sin_iva_gs",
                "venta_neta_sin_iva_gs", "descuento_credito_mora_gs", "reintegro_credito_cobrado_gs",
                "base_comisionable_gs",
            ],
            extrasaction="ignore",
        )
        writer.writeheader()
        for row in res["items"]:
            writer.writerow(row)
        return Response(
            content="\ufeff" + buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="base_comisiones_{periodo_ym}.csv"'},
        )
    return res


@router.post("/commissions/simulate-monthly")
async def simulate_monthly(
    periodo_ym: str = Query(..., description="YYYY-MM"),
    modo: str = Query("base_neta", description="base_neta | simulacion_reglas_agosto"),
    dias_mora: int = Query(60, ge=0, le=365),
    persist: bool = Query(False),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    _solo_admin(user)
    cid = company_id or user.get("company_id") or "00000000-0000-0000-0000-000000000010"
    try:
        res = await service.simulate_monthly_settlements(
            db, cid, periodo_ym, modo=modo, dias_mora=dias_mora, persist=persist,
        )
        if persist:
            await db.commit()
        return res
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/commissions/monthly-settlements/{settlement_id}/approve")
async def approve_settlement(
    settlement_id: str,
    body: dict = Body(default={}),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    _solo_admin(user)
    cid = company_id or user.get("company_id") or "00000000-0000-0000-0000-000000000010"
    try:
        res = await service.approve_monthly_settlement(
            db, cid, settlement_id, user.get("sub"),
            aprobacion_dueno_confirmada=bool(body.get("aprobacion_dueno_confirmada", False)),
        )
        await db.commit()
        return res
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
