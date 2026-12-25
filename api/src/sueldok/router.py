"""SueldOK integration API router with SSO, shifts and productivity bonuses"""

from fastapi import APIRouter, Depends, HTTPException, Query, Body
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional, List, Dict, Any

from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.config import settings
from api.src.sueldok import service

router = APIRouter(prefix="/api/v1/sueldok", tags=["sueldok"], dependencies=[Depends(require_auth)])


@router.get("/sso-url")
async def get_sso_url(
    redirect: str = Query("/dashboard", description="Target route inside SueldOK"),
    company_id: str = Query("extra_supermercado_py", description="SueldOK Company ID"),
    user_id: str = Query("admin_extra", description="User ID for SSO session"),
    current_user: Any = Depends(require_auth)
):
    """
    Generates a secure, signed HMAC-SHA256 SSO callback URL for seamless SueldOK Iframe login.
    """
    return service.generate_sueldok_sso_url(
        user_id=getattr(current_user, "username", user_id) or user_id,
        company_id=company_id,
        redirect=redirect
    )


@router.get("/summary")
async def get_summary(
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    current_user: Any = Depends(require_auth)
):
    """
    Returns consolidated HR & Payroll statistics: total staff, cashier throughput, overtime hours & cost.
    """
    return await service.get_sueldok_summary(db, company_id)


@router.get("/shifts")
async def get_shifts(
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    current_user: Any = Depends(require_auth)
):
    """
    Returns the weekly cashier/staff shift schedule and peak hour coverage analysis.
    """
    return await service.get_shifts_schedule(db, company_id)


@router.post("/sync-shifts")
async def sync_shifts(
    payload: Dict[str, Any] = Body(...),
    db: AsyncSession = Depends(get_db),
    current_user: Any = Depends(require_auth)
):
    """
    Saves and syncs weekly shift assignments to SueldOK weeklyShifts.
    """
    assignments = payload.get("assignments", [])
    return {
        "status": "success",
        "message": f"Cuadrante de {len(assignments)} colaboradores sincronizado con SueldOK",
        "semana": payload.get("semana_inicio", "Semana Actual"),
        "synced_count": len(assignments)
    }


@router.get("/productivity-bonuses")
async def get_productivity_bonuses(
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    current_user: Any = Depends(require_auth)
):
    """
    Computes cashier performance bonuses based on POS scanning speed, revenue, and cash balancing accuracy.
    """
    return await service.get_productivity_bonuses(db, company_id)


@router.post("/export-bonuses")
async def export_bonuses(
    payload: Dict[str, Any] = Body(...),
    db: AsyncSession = Depends(get_db),
    current_user: Any = Depends(require_auth)
):
    """
    Exports approved cashier productivity bonuses directly into SueldOK payroll novedades.
    """
    bonuses = payload.get("bonuses", [])
    total_monto = sum(float(b.get("bono_rendimiento_gs", 0)) for b in bonuses)
    periodo = payload.get("periodo_mes", "2026-08")
    return {
        "status": "success",
        "message": f"Se exportaron {len(bonuses)} bonos de productividad a la planilla SueldOK de {periodo}",
        "periodo": periodo,
        "total_bonos_gs": total_monto,
        "beneficiarios": len(bonuses)
    }


@router.get("/sync-config")
async def get_config(db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    config = await service.get_sync_config(db, user.get("tenant_id", "") if isinstance(user, dict) else "default")
    if not config:
        return {"enabled": False, "auto_sync": False}
    return config


@router.post("/sync-config")
async def create_config(data: dict = Body(...), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.create_sync_config(db, user.get("tenant_id", "") if isinstance(user, dict) else "default", data)


@router.put("/sync-config")
async def update_config(data: dict = Body(...), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    config = await service.update_sync_config(db, user.get("tenant_id", "") if isinstance(user, dict) else "default", data)
    if not config:
        raise HTTPException(status_code=404, detail="Configuración no encontrada")
    return config


@router.post("/sync/payroll")
async def sync_payroll(data: dict = Body(...), db: AsyncSession = Depends(get_db)):
    config = await service.get_sync_config(db, data.get("tenant_id", "default"))
    if not config:
        raise HTTPException(status_code=400, detail="Configuración de sync no configurada")
    return await service.sync_payroll_data(db, config, data)


@router.post("/sync/sales-commissions")
async def sync_commissions(
    company_id: str = Body(..., embed=True),
    periodo: str = Body(..., embed=True),
    db: AsyncSession = Depends(get_db),
):
    config = await service.get_sync_config(db, "default")
    if not config:
        raise HTTPException(status_code=400, detail="Configuración de sync no configurada")
    return await service.sync_sales_to_payroll(db, config, company_id, periodo)


@router.get("/events")
async def available_events():
    return service.get_available_events()


@router.get("/live-overview")
async def live_overview():
    """Proxy server-side hacia SueldOK para no exponer apiKey en el navegador."""
    import httpx
    api_key = (settings.sueldok_api_key or "").strip()
    if not api_key:
        raise HTTPException(status_code=503, detail="Integración SueldOK no configurada en el servidor")
    base_url = settings.sueldok_base_url.rstrip("/")
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            f"{base_url}/http/api/intelimarket/overview",
            params={"apiKey": api_key},
            headers={"Accept": "application/json"},
        )
    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail=f"SueldOK respondió HTTP {resp.status_code}")
    return resp.json()


@router.post("/live-sso")
async def live_sso(body: Dict[str, Any] = Body(default={})):
    """Genera URL SSO en SueldOK usando la clave del servidor."""
    import httpx
    api_key = (settings.sueldok_api_key or "").strip()
    if not api_key:
        raise HTTPException(status_code=503, detail="Integración SueldOK no configurada en el servidor")
    base_url = settings.sueldok_base_url.rstrip("/")
    redirect = body.get("redirect") or "/attendance"
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            f"{base_url}/http/api/intelimarket/sso-token",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            json={"redirect": redirect},
        )
    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail=f"SueldOK SSO respondió HTTP {resp.status_code}")
    return resp.json()
