"""SueldOK integration service — sin datos inventados ni credenciales de otras empresas."""

import base64
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.sueldok.schemas import SYNC_EVENTS

SUELDOK_BASE_URL = os.environ.get("SUELDOK_URL", "")
SUELDOK_SYSTEM_KEY = os.environ.get("SUELDOK_SYSTEM_KEY", "")
SUELDOK_COMPANY_ID = os.environ.get("SUELDOK_COMPANY_ID", "")


def generate_sueldok_sso_url(
    user_id: str,
    company_id: str = SUELDOK_COMPANY_ID,
    redirect: str = "/dashboard",
    base_url: str = SUELDOK_BASE_URL,
    system_api_key: str = SUELDOK_SYSTEM_KEY,
) -> Dict[str, Any]:
    if not base_url or not system_api_key or not company_id:
        raise HTTPException(
            status_code=503,
            detail="Integración SSO con SueldOK no configurada en el servidor. Use /api/v1/sueldok/live-sso.",
        )
    timestamp = int(time.time() * 1000)
    msg = f"{user_id}{company_id}{timestamp}".encode("utf-8")
    sig = hmac.new(system_api_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()

    payload = {
        "userId": user_id,
        "companyId": company_id,
        "timestamp": timestamp,
        "sig": sig,
        "redirect": redirect,
    }
    token_b64 = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("utf-8")
    clean_base = base_url.rstrip("/")
    sso_url = f"{clean_base}/integrated-callback?sso_token={token_b64}&redirect={redirect}"

    return {
        "sso_url": sso_url,
        "target_route": redirect,
        "company_id": company_id,
        "expires_at": timestamp + (5 * 60 * 1000),
    }


async def get_sueldok_summary(db: AsyncSession, company_id: str) -> Dict[str, Any]:
    """Resumen en cero hasta que el envío real de novedades esté configurado."""
    return {
        "company_id": company_id,
        "total_colaboradores": 0,
        "turnos_activos_hoy": 0,
        "cajeros_operativos": 0,
        "repositores_operativos": 0,
        "horas_extras_mes": 0,
        "costo_horas_extras_gs": 0.0,
        "masa_salarial_estimada_gs": 0.0,
        "aporte_ips_estimado_gs": 0.0,
        "descuentos_arqueo_mes_gs": 0.0,
        "bonos_productividad_mes_gs": 0.0,
        "sueldok_connected": False,
        "sueldok_base_url": SUELDOK_BASE_URL,
        "nota": "Usar /api/v1/sueldok/live-overview para datos reales de SueldOK",
    }


async def get_productivity_bonuses(db: AsyncSession, company_id: str) -> List[Dict[str, Any]]:
    return []


async def get_shifts_schedule(db: AsyncSession, company_id: str) -> Dict[str, Any]:
    return {
        "company_id": company_id,
        "turnos_catalogo": [],
        "staff_cuadrante": [],
        "cobertura_pico": {},
        "total_hs_extras": 0,
        "costo_hs_extras_estimado_gs": 0.0,
    }


async def get_sync_config(db: AsyncSession, tenant_id: str) -> dict | None:
    result = await db.execute(
        text("SELECT * FROM sueldok_sync_config WHERE company_id = :company_id"),
        {"company_id": tenant_id},
    )
    row = result.mappings().first()
    return dict(row) if row else None


async def create_sync_config(db: AsyncSession, tenant_id: str, data: dict) -> dict:
    await db.execute(
        text("""
            INSERT INTO sueldok_sync_config (company_id, enabled, auto_sync, api_url, api_key, created_at, updated_at)
            VALUES (:company_id, true, :auto_sync, :api_url, :api_key, NOW(), NOW())
        """),
        {
            "company_id": tenant_id,
            "auto_sync": data.get("auto_sync", False),
            "api_url": data.get("url_base") or data.get("api_url") or "",
            "api_key": data.get("api_key"),
        },
    )
    await db.flush()
    return await get_sync_config(db, tenant_id)


async def update_sync_config(db: AsyncSession, tenant_id: str, data: dict) -> dict | None:
    existing = await get_sync_config(db, tenant_id)
    if not existing:
        return None
    updates = {k: v for k, v in data.items() if v is not None and k not in ("id", "company_id", "tenant_id", "created_at")}
    if "url_base" in updates:
        updates["api_url"] = updates.pop("url_base")
    if updates:
        updates["updated_at"] = datetime.now(timezone.utc)
        set_clause = ", ".join(f"{k} = :{k}" for k in updates)
        await db.execute(
            text(f"UPDATE sueldok_sync_config SET {set_clause} WHERE company_id = :company_id"),
            {**updates, "company_id": tenant_id},
        )
        await db.flush()
    return await get_sync_config(db, tenant_id)


async def sync_payroll_data(db: AsyncSession, config: dict, payload: dict) -> dict:
    base_url = config.get("api_url") or config.get("url_base") or ""
    if not base_url:
        return {"status": "error", "message": "URL de SueldOK no configurada"}
    try:
        import httpx
        url = f"{base_url.rstrip('/')}/api/v1/payroll/sync"
        headers = {"Content-Type": "application/json"}
        if config.get("api_key"):
            headers["Authorization"] = f"Bearer {config['api_key']}"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            return {"status": "success", "response": resp.json()}
    except Exception as e:
        return {"status": "error", "message": str(e)}


async def sync_sales_to_payroll(db: AsyncSession, config: dict, company_id: str, periodo: str) -> dict:
    raise HTTPException(
        status_code=501,
        detail="Envío automático de comisiones a SueldOK pendiente de implementación (Etapa 3.2/3.4).",
    )


async def sync_cash_shortage_deduction(
    db: AsyncSession,
    company_id: str,
    deduction_data: dict,
) -> dict:
    """Envía novedad formal de descuento salarial por faltante de arqueo a SueldOK.
    Si no está configurado o SueldOK falla, devuelve estado 'pendiente'/'error', nunca 'success'."""
    res = await db.execute(
        text("SELECT * FROM sueldok_sync_config WHERE company_id = :cid AND enabled = true LIMIT 1"),
        {"cid": company_id},
    )
    row = res.mappings().first()
    payload = {
        "evento": "DESCUENTO_FALTANTE_CAJA",
        "company_id": company_id,
        "user_id": deduction_data.get("user_id"),
        "cajero_nombre": deduction_data.get("cajero_nombre"),
        "monto_total_gs": deduction_data.get("monto_faltante_gs"),
        "cuotas": deduction_data.get("cuotas", 1),
        "monto_cuota_gs": deduction_data.get("monto_cuota_gs"),
        "periodo_nomina": deduction_data.get("periodo_nomina"),
        "session_id": deduction_data.get("session_id"),
        "caja_nombre": deduction_data.get("caja_nombre"),
        "observaciones": deduction_data.get("observaciones"),
        "aprobado_por": deduction_data.get("aprobado_por"),
        "fecha_aprobacion": datetime.now(timezone.utc).isoformat(),
    }
    if not row:
        return {"status": "pendiente", "message": "SueldOK no configurado para esta empresa", "payload": payload}
    return await sync_payroll_data(db, dict(row), payload)


async def sync_salary_advance_deduction(
    db: AsyncSession,
    company_id: str,
    advance_data: dict,
) -> dict:
    """Envía novedad formal de descuento de anticipo salarial hacia SueldOK.
    Si no está configurado o SueldOK falla, devuelve estado 'pendiente'/'error', nunca 'success'."""
    res = await db.execute(
        text("SELECT * FROM sueldok_sync_config WHERE company_id = :cid AND enabled = true LIMIT 1"),
        {"cid": company_id},
    )
    row = res.mappings().first()
    payload = {
        "evento": "ANTICIPO_SUELDO_FONDO_FIJO",
        "company_id": company_id,
        "expense_id": str(advance_data.get("id")),
        "employee_id": str(advance_data.get("employee_id")) if advance_data.get("employee_id") else None,
        "employee_nombre": advance_data.get("employee_nombre"),
        "employee_ci": advance_data.get("employee_ci"),
        "monto_total_gs": float(advance_data.get("monto", 0)),
        "periodo_nomina": advance_data.get("periodo_nomina"),
        "cuotas": advance_data.get("cuotas_anticipo", 1),
        "fund_id": str(advance_data.get("fund_id")) if advance_data.get("fund_id") else None,
        "fecha_gasto": str(advance_data.get("fecha_gasto")),
        "comprobante_url": advance_data.get("comprobante_url"),
        "observaciones": advance_data.get("descripcion"),
        "registrado_por": str(advance_data.get("registrado_por")) if advance_data.get("registrado_por") else None,
        "fecha_registro": datetime.now(timezone.utc).isoformat(),
    }
    if not row:
        return {"status": "pendiente", "message": "SueldOK no configurado para esta empresa", "payload": payload}
    return await sync_payroll_data(db, dict(row), payload)


def get_available_events() -> list[str]:
    return SYNC_EVENTS
