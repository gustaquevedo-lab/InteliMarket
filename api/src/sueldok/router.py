"""SueldOK integration API router — sin credenciales ajenas ni éxitos falsos (Etapa 3.2)."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Body, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional, Dict, Any
from uuid import UUID

from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.config import settings
from api.src.sales_orders import permisos
from api.src.sueldok import pagos, service

router = APIRouter(prefix="/api/v1/sueldok", tags=["sueldok"], dependencies=[Depends(require_auth)])

DEFAULT_COMPANY_ID = "00000000-0000-0000-0000-000000000010"


def _opera_sueldos(user: Any) -> bool:
    rol = (user.get("rol") or "").lower() if isinstance(user, dict) else ""
    return bool(isinstance(user, dict) and user.get("is_superadmin")) or rol in ("admin", "superadmin", "super_admin", "owner", "gerente", "tesoreria", "rrhh")


async def _exigir_ver_sueldos(user: dict = Depends(require_auth), db: AsyncSession = Depends(get_db)) -> None:
    """Mirar no es operar: con control estricto alcanza el permiso sueldok:view (así los ve la gerencia comercial)."""
    if _opera_sueldos(user) or (await permisos.regla_empresa(db, user["company_id"], permisos.CONTROL_ESTRICTO)
                                and await permisos.tiene_permiso(db, user, "sueldok:view")):
        return
    raise HTTPException(status_code=403, detail="No autorizado para ver sueldos.")


def _exigir_rol_sueldos(user: dict = Depends(require_auth)) -> None:
    if not _opera_sueldos(user):
        raise HTTPException(status_code=403, detail="No autorizado para operar períodos de sueldos.")


def _cid(user: Any, override: Optional[str] = None) -> str:
    if override:
        return override
    if isinstance(user, dict):
        return user.get("company_id") or DEFAULT_COMPANY_ID
    return getattr(user, "company_id", None) or DEFAULT_COMPANY_ID


@router.get("/sso-url")
async def get_sso_url(
    redirect: str = Query("/dashboard", description="Target route inside SueldOK"),
    company_id: Optional[str] = Query(None, description="SueldOK Company ID"),
    current_user: Any = Depends(require_auth),
):
    """Generates a signed HMAC-SHA256 SSO callback URL using server-side credentials."""
    uid = current_user.get("sub") if isinstance(current_user, dict) else getattr(current_user, "id", "")
    return service.generate_sueldok_sso_url(
        user_id=str(uid or ""),
        company_id=company_id or settings.sueldok_company_id or "",
        redirect=redirect,
    )


@router.get("/summary")
async def get_summary(
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: Any = Depends(require_auth),
):
    return await service.get_sueldok_summary(db, _cid(current_user, company_id))


@router.get("/shifts")
async def get_shifts(
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: Any = Depends(require_auth),
):
    return await service.get_shifts_schedule(db, _cid(current_user, company_id))


@router.post("/sync-shifts")
async def sync_shifts(
    payload: Dict[str, Any] = Body(...),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: Any = Depends(require_auth),
):
    """Envía turnos a SueldOK si está configurado; nunca responde éxito falso (10-21)."""
    cid = _cid(current_user, company_id)
    config = await service.get_sync_config(db, cid)
    return await service.sync_payroll_data(db, config, {"evento": "SYNC_SHIFTS", "company_id": cid, **payload})


@router.get("/productivity-bonuses")
async def get_productivity_bonuses(
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: Any = Depends(require_auth),
):
    return await service.get_productivity_bonuses(db, _cid(current_user, company_id))


@router.post("/export-bonuses")
async def export_bonuses(
    payload: Dict[str, Any] = Body(...),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: Any = Depends(require_auth),
):
    """Exporta bonos a SueldOK si está configurado; nunca responde éxito falso (10-21)."""
    cid = _cid(current_user, company_id)
    config = await service.get_sync_config(db, cid)
    return await service.sync_payroll_data(db, config, {"evento": "EXPORT_BONUSES", "company_id": cid, **payload})


@router.get("/sync-config", dependencies=[Depends(_exigir_rol_sueldos)])
async def get_config(
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    config = await service.get_sync_config(db, _cid(user, company_id))
    if not config:
        return {"enabled": False, "auto_sync": False}
    return config


@router.post("/sync-config", dependencies=[Depends(_exigir_rol_sueldos)])
async def create_config(
    data: dict = Body(...),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    res = await service.create_sync_config(db, _cid(user, company_id), data)
    await db.commit()
    return res


@router.put("/sync-config", dependencies=[Depends(_exigir_rol_sueldos)])
async def update_config(
    data: dict = Body(...),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    config = await service.update_sync_config(db, _cid(user, company_id), data)
    if not config:
        raise HTTPException(status_code=404, detail="Configuración no encontrada")
    await db.commit()
    return config


@router.post("/sync/payroll", dependencies=[Depends(_exigir_rol_sueldos)])
async def sync_payroll(
    data: dict = Body(...),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    cid = _cid(user, company_id)
    config = await service.get_sync_config(db, cid)
    if not config:
        return {"status": "pendiente", "synced": False, "message": "Configuración de sync no configurada"}
    return await service.sync_payroll_data(db, config, data)


@router.post("/sync/sales-commissions", dependencies=[Depends(_exigir_rol_sueldos)])
async def sync_commissions(
    company_id: Optional[str] = Body(None, embed=True),
    periodo: str = Body(..., embed=True),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    cid = _cid(user, company_id)
    config = await service.get_sync_config(db, cid)
    if not config:
        raise HTTPException(status_code=501, detail="Envío automático de comisiones requiere aprobación del dueño (Etapa 3.4).")
    return await service.sync_sales_to_payroll(db, config, cid, periodo)


@router.post("/periods/{periodo_ym}/send-novedades")
async def send_novedades(
    periodo_ym: str,
    dry_run: bool = Query(False),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    _exigir_rol_sueldos(user)
    try:
        res = await service.send_period_novedades(db, _cid(user, company_id), periodo_ym, dry_run=dry_run)
        await db.commit()
        return res
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/periods/{periodo_ym}/planilla", dependencies=[Depends(_exigir_ver_sueldos)])
async def planilla_sueldok(
    periodo_ym: str,
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    try:
        return await service.traer_planilla(db, _cid(user, company_id), periodo_ym)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/periods/{periodo_ym}/receive-closing")
async def receive_closing(
    periodo_ym: str,
    body: Dict[str, Any] = Body(...),
    company_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    _exigir_rol_sueldos(user)
    try:
        uid = user.get("sub") if isinstance(user, dict) else None
        res = await service.receive_period_closing(
            db, _cid(user, company_id), periodo_ym, body, user_id=uid,
        )
        await db.commit()
        return res
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


# ── Pagos: sueldos, aguinaldo, liquidaciones y anticipos ────────────────────

class PrepararPago(BaseModel):
    tipo: str
    clave: str = Field(max_length=100)


class RegistrarPago(BaseModel):
    bank_account_id: Optional[str] = None
    fecha: date
    referencia: str = Field("", max_length=100)


class AnularPago(BaseModel):
    motivo: str = Field(min_length=3, max_length=300)


async def _guardar(db: AsyncSession, tarea):
    try:
        r = await tarea
        await db.commit()
        return r
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/pagos", dependencies=[Depends(_exigir_rol_sueldos)])
async def listar_pagos(db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth)):
    return await pagos.listar(db, _cid(user))


@router.post("/pagos", status_code=201, dependencies=[Depends(_exigir_rol_sueldos)])
async def preparar_pago(body: PrepararPago, db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth)):
    return await _guardar(db, pagos.preparar(db, _cid(user), body.tipo, body.clave, user.get("sub")))


@router.post("/pagos/{orden_id}/pagar", dependencies=[Depends(_exigir_rol_sueldos)])
async def registrar_pago(orden_id: UUID, body: RegistrarPago, db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth)):
    r = await _guardar(db, pagos.pagar(db, _cid(user), str(orden_id), body.bank_account_id, body.fecha, body.referencia, user.get("sub")))
    return {**r, **await _guardar(db, pagos.avisar(db, _cid(user), str(orden_id)))}


@router.post("/pagos/{orden_id}/avisar", dependencies=[Depends(_exigir_rol_sueldos)])
async def avisar_pago(orden_id: UUID, db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth)):
    return await _guardar(db, pagos.avisar(db, _cid(user), str(orden_id)))


@router.post("/pagos/{orden_id}/anular", dependencies=[Depends(_exigir_rol_sueldos)])
async def anular_pago(orden_id: UUID, body: AnularPago, db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth)):
    return await _guardar(db, pagos.anular(db, _cid(user), str(orden_id), body.motivo, user.get("sub")))


@router.get("/pagos/{orden_id}/excel", dependencies=[Depends(_exigir_rol_sueldos)])
async def excel_pago(orden_id: UUID, db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth)):
    numero, datos = await _guardar(db, pagos.excel(db, _cid(user), str(orden_id)))
    return Response(datos, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{numero}.xlsx"'})


@router.get("/events")
async def available_events():
    return service.get_available_events()


@router.get("/live-overview", dependencies=[Depends(_exigir_ver_sueldos)])
async def live_overview(user: dict = Depends(require_auth)):
    """Proxy server-side hacia SueldOK para no exponer apiKey en el navegador. Trae los salarios de todos."""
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
    return {**resp.json(), "puede_operar": _opera_sueldos(user)}


@router.post("/live-sso")
async def live_sso(body: Dict[str, Any] = Body(default={}), user: dict = Depends(require_auth)):
    """Genera URL SSO en SueldOK usando la clave del servidor. Entra como dueño de la empresa."""
    _exigir_rol_sueldos(user)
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
