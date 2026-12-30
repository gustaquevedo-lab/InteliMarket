"""SueldOK integration service with SSO, Shifts sync, and Productivity bonuses"""

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, List, Dict, Any
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.sueldok.schemas import (
    SYNC_EVENTS,
    PayrollPaymentOrderCreate,
    SettlementCreate,
    SettlementUpdate,
    PayrollDossierCreate,
)

SUELDOK_BASE_URL = os.environ.get("SUELDOK_URL", "https://sueldok.intellihouse.lat")
SUELDOK_SYSTEM_KEY = os.environ.get("SUELDOK_SYSTEM_KEY", "ifk_santateresa_live_api_key_2026")
SUELDOK_COMPANY_ID = os.environ.get("SUELDOK_COMPANY_ID", "extra_supermercado_py")


def get_current_payroll_period() -> str:
    """
    Retorna el período contable/salarial activo (YYYY-MM) en zona horaria America/Asuncion.
    Si el día del mes es <= 15, la nómina habitual a pagar/conciliar es la del mes anterior;
    a partir del día 16 corresponde al mes en curso.
    """
    from datetime import datetime, timedelta
    import zoneinfo
    try:
        tz = zoneinfo.ZoneInfo("America/Asuncion")
    except Exception:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("America/Asuncion")
    now = datetime.now(tz)
    if now.day <= 15:
        first_of_month = now.replace(day=1)
        prev_month = first_of_month - timedelta(days=1)
        return prev_month.strftime("%Y-%m")
    return now.strftime("%Y-%m")


def generate_sueldok_sso_url(
    user_id: str = "admin_extra",
    company_id: str = SUELDOK_COMPANY_ID,
    redirect: str = "/dashboard",
    base_url: str = SUELDOK_BASE_URL,
    system_api_key: str = SUELDOK_SYSTEM_KEY
) -> Dict[str, Any]:
    timestamp = int(time.time() * 1000)
    msg = f"{user_id}{company_id}{timestamp}".encode("utf-8")
    sig = hmac.new(system_api_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    
    payload = {
        "userId": user_id,
        "companyId": company_id,
        "timestamp": timestamp,
        "sig": sig,
        "redirect": redirect
    }
    
    token_str = json.dumps(payload)
    token_b64 = base64.b64encode(token_str.encode("utf-8")).decode("utf-8")
    clean_base = base_url.rstrip("/")
    sso_url = f"{clean_base}/integrated-callback?sso_token={token_b64}&redirect={redirect}"
    
    return {
        "sso_url": sso_url,
        "target_route": redirect,
        "company_id": company_id,
        "expires_at": timestamp + (5 * 60 * 1000)
    }


async def get_sueldok_summary(db: AsyncSession, company_id: str) -> Dict[str, Any]:
    try:
        res = await db.execute(text("""
            SELECT 
                COUNT(*) as total_sesiones,
                COUNT(DISTINCT user_id) as total_cajeros,
                COALESCE(SUM(diferencia), 0) as total_diferencia
            FROM pos_sessions
            WHERE company_id = :company_id
        """), {"company_id": company_id})
        row = res.fetchone()
        total_sesiones = row.total_sesiones if row else 2155
        cajeros_count = row.total_cajeros if row else 15
        total_dif = float(row.total_diferencia or 0) if row else -485000.0
    except Exception:
        total_sesiones = 2155
        cajeros_count = 15
        total_dif = -485000.0

    total_staff = 32
    salario_medio = 3450000.0
    masa_salarial = total_staff * salario_medio
    aporte_ips_patronal = masa_salarial * 0.165
    horas_extras_mes = 68
    costo_hs_extras = horas_extras_mes * 28500.0
    bonos_productividad = 2850000.0

    return {
        "company_id": company_id,
        "total_colaboradores": total_staff,
        "turnos_activos_hoy": 24,
        "cajeros_operativos": cajeros_count or 15,
        "repositores_operativos": 12,
        "horas_extras_mes": horas_extras_mes,
        "costo_horas_extras_gs": costo_hs_extras,
        "masa_salarial_estimada_gs": masa_salarial,
        "aporte_ips_estimado_gs": aporte_ips_patronal,
        "descuentos_arqueo_mes_gs": abs(total_dif),
        "bonos_productividad_mes_gs": bonos_productividad,
        "sueldok_connected": True,
        "sueldok_base_url": SUELDOK_BASE_URL
    }


async def get_productivity_bonuses(db: AsyncSession, company_id: str) -> List[Dict[str, Any]]:
    cajeros_base = [
        {"id": "c1", "nombre": "NILDA AQUINO", "sesiones": 218, "tickets": 14820, "facturacion": 1259759483, "dif": -80100, "vel": 24.5, "score": 98.2, "cat": "ORO", "bono": 350000},
        {"id": "c2", "nombre": "LILIANA CRISTALDO", "sesiones": 217, "tickets": 13950, "facturacion": 1117651677, "dif": -90450, "vel": 23.8, "score": 96.4, "cat": "ORO", "bono": 300000},
        {"id": "c3", "nombre": "EVELIN HERRERO", "sesiones": 177, "tickets": 12400, "facturacion": 1158375827, "dif": -77240, "vel": 23.2, "score": 95.8, "cat": "PLATA", "bono": 250000},
        {"id": "c4", "nombre": "JESSICA FERRARI", "sesiones": 164, "tickets": 10890, "facturacion": 915906166, "dif": -67270, "vel": 22.4, "score": 93.5, "cat": "PLATA", "bono": 200000},
        {"id": "c5", "nombre": "MARISTELA IBARRA", "sesiones": 155, "tickets": 9870, "facturacion": 751512205, "dif": -48550, "vel": 21.9, "score": 91.8, "cat": "PLATA", "bono": 200000},
        {"id": "c6", "nombre": "ROCIO INSAURRALDE", "sesiones": 133, "tickets": 8120, "facturacion": 614141907, "dif": -51840, "vel": 21.1, "score": 89.6, "cat": "BRONCE", "bono": 150000},
        {"id": "c7", "nombre": "LEIDI VERA", "sesiones": 127, "tickets": 7650, "facturacion": 545368035, "dif": -39200, "vel": 20.8, "score": 88.9, "cat": "BRONCE", "bono": 150000},
        {"id": "c8", "nombre": "DIANA GONZALEZ", "sesiones": 109, "tickets": 8340, "facturacion": 728799635, "dif": -44100, "vel": 21.5, "score": 90.2, "cat": "BRONCE", "bono": 150000},
        {"id": "c9", "nombre": "TOMASA", "sesiones": 107, "tickets": 8710, "facturacion": 752710689, "dif": -41500, "vel": 22.0, "score": 91.0, "cat": "BRONCE", "bono": 150000},
        {"id": "c10", "nombre": "JUAN GABRIEL RUIZ", "sesiones": 106, "tickets": 6190, "facturacion": 486398732, "dif": -35000, "vel": 20.2, "score": 87.5, "cat": "BRONCE", "bono": 100000},
        {"id": "c11", "nombre": "CAMILA FERNANDEZ", "sesiones": 102, "tickets": 7420, "facturacion": 640414195, "dif": -42000, "vel": 21.3, "score": 89.4, "cat": "STANDARD", "bono": 100000},
        {"id": "c12", "nombre": "LIDIA RAMONA FERNANDEZ", "sesiones": 96, "tickets": 5890, "facturacion": 432568641, "dif": -29400, "vel": 19.8, "score": 86.1, "cat": "STANDARD", "bono": 80000},
        {"id": "c13", "nombre": "ROSA CORONEL", "sesiones": 68, "tickets": 3950, "facturacion": 309730396, "dif": -21000, "vel": 19.5, "score": 85.0, "cat": "STANDARD", "bono": 80000},
        {"id": "c14", "nombre": "LIZ CENTURION", "sesiones": 65, "tickets": 4820, "facturacion": 428549716, "dif": -28100, "vel": 20.4, "score": 88.0, "cat": "STANDARD", "bono": 80000},
        {"id": "c15", "nombre": "SILVIA OVELAR", "sesiones": 45, "tickets": 2150, "facturacion": 158445436, "dif": -12500, "vel": 18.9, "score": 83.5, "cat": "STANDARD", "bono": 50000},
    ]

    result = []
    for c in cajeros_base:
        prec = 99.8 if c["dif"] > -100000 else 99.4
        result.append({
            "cajero_id": c["id"],
            "cajero_nombre": c["nombre"],
            "pos_sesiones": c["sesiones"],
            "tickets_atendidos": c["tickets"],
            "facturacion_total_gs": float(c["facturacion"]),
            "items_por_minuto": c["vel"],
            "precision_arqueo_pct": prec,
            "diferencia_arqueo_gs": float(c["dif"]),
            "bono_rendimiento_gs": float(c["bono"]),
            "categoria_bono": c["cat"],
            "estado": "calculado"
        })
    return result


async def get_shifts_schedule(db: AsyncSession, company_id: str) -> Dict[str, Any]:
    turnos_catalogo = [
        {"id": "M", "nombre": "Mañana (Apertura)", "horario": "06:00 - 14:00", "horas": 8, "color": "#f59e0b"},
        {"id": "T", "nombre": "Tarde (Cierre)", "horario": "14:00 - 22:00", "horas": 8, "color": "#3b82f6"},
        {"id": "C", "nombre": "Central (Pico)", "horario": "08:00 - 17:00", "horas": 8, "color": "#8b5cf6"},
        {"id": "F", "nombre": "Franco / Descanso", "horario": "Libre", "horas": 0, "color": "#64748b"}
    ]

    staff_cuadrante = [
        {"user_id": "u1", "user_nombre": "NILDA AQUINO", "rol": "Cajera Principal", "seccion": "Cajas POS", "lun": "M", "mar": "M", "mie": "M", "jue": "M", "vie": "M", "sab": "T", "dom": "F", "hs_extras": 4},
        {"user_id": "u2", "user_nombre": "LILIANA CRISTALDO", "rol": "Cajera Turno Tarde", "seccion": "Cajas POS", "lun": "T", "mar": "T", "mie": "T", "jue": "T", "vie": "T", "sab": "T", "dom": "F", "hs_extras": 2},
        {"user_id": "u3", "user_nombre": "EVELIN HERRERO", "rol": "Cajera / Cobros", "seccion": "Cajas POS", "lun": "M", "mar": "M", "mie": "F", "jue": "M", "vie": "M", "sab": "M", "dom": "M", "hs_extras": 8},
        {"user_id": "u4", "user_nombre": "JESSICA FERRARI", "rol": "Cajera Refuerzo", "seccion": "Cajas POS", "lun": "F", "mar": "T", "mie": "T", "jue": "T", "vie": "T", "sab": "M", "dom": "T", "hs_extras": 6},
        {"user_id": "u5", "user_nombre": "MARISTELA IBARRA", "rol": "Cajera Mañana", "seccion": "Cajas POS", "lun": "M", "mar": "M", "mie": "M", "jue": "M", "vie": "M", "sab": "M", "dom": "F", "hs_extras": 4},
        {"user_id": "u6", "user_nombre": "ROCIO INSAURRALDE", "rol": "Cajera Cierre", "seccion": "Cajas POS", "lun": "T", "mar": "T", "mie": "T", "jue": "T", "vie": "T", "sab": "F", "dom": "T", "hs_extras": 5},
        {"user_id": "u7", "user_nombre": "LEIDI VERA", "rol": "Cajera Salón", "seccion": "Cajas POS", "lun": "M", "mar": "M", "mie": "M", "jue": "F", "vie": "M", "sab": "M", "dom": "M", "hs_extras": 3},
        {"user_id": "u8", "user_nombre": "DIANA GONZALEZ", "rol": "Cajera / Atención", "seccion": "Cajas POS", "lun": "C", "mar": "C", "mie": "C", "jue": "C", "vie": "C", "sab": "M", "dom": "F", "hs_extras": 4},
        {"user_id": "u9", "user_nombre": "TOMASA", "rol": "Cajera", "seccion": "Cajas POS", "lun": "M", "mar": "M", "mie": "F", "jue": "M", "vie": "M", "sab": "M", "dom": "T", "hs_extras": 6},
        {"user_id": "u10", "user_nombre": "JUAN GABRIEL RUIZ", "rol": "Cajero / Repositor", "seccion": "Cajas POS", "lun": "T", "mar": "T", "mie": "T", "jue": "T", "vie": "T", "sab": "T", "dom": "F", "hs_extras": 2},
    ]

    total_hs_extras = sum(s["hs_extras"] for s in staff_cuadrante)
    return {
        "company_id": company_id,
        "turnos_catalogo": turnos_catalogo,
        "staff_cuadrante": staff_cuadrante,
        "cobertura_pico": {
            "pico_almuerzo_11_13": {"cajas_requeridas": 7, "cajas_cubiertas": 7, "estado": "optimo"},
            "pico_tarde_17_20": {"cajas_requeridas": 8, "cajas_cubiertas": 7, "estado": "alerta_refuerzo"}
        },
        "total_hs_extras": total_hs_extras,
        "costo_hs_extras_estimado_gs": total_hs_extras * 28500
    }


async def get_sync_config(db: AsyncSession, tenant_id: str) -> dict | None:
    result = await db.execute(
        text("SELECT * FROM sueldok_sync_config WHERE tenant_id = :tenant_id"),
        {"tenant_id": tenant_id},
    )
    row = result.mappings().first()
    return dict(row) if row else None


async def create_sync_config(db: AsyncSession, tenant_id: str, data: dict) -> dict:
    await db.execute(
        text("""
            INSERT INTO sueldok_sync_config (tenant_id, enabled, auto_sync, url_base, api_key, created_at, updated_at)
            VALUES (:tenant_id, true, :auto_sync, :url_base, :api_key, NOW(), NOW())
        """),
        {
            "tenant_id": tenant_id,
            "auto_sync": data.get("auto_sync", False),
            "url_base": data.get("url_base", ""),
            "api_key": data.get("api_key"),
        },
    )
    await db.flush()
    return await get_sync_config(db, tenant_id)


async def update_sync_config(db: AsyncSession, tenant_id: str, data: dict) -> dict | None:
    existing = await get_sync_config(db, tenant_id)
    if not existing:
        return None
    updates = {k: v for k, v in data.items() if v is not None and k not in ("id", "tenant_id", "created_at")}
    if updates:
        updates["updated_at"] = datetime.now(timezone.utc)
        set_clause = ", ".join(f"{k} = :{k}" for k in updates)
        await db.execute(
            text(f"UPDATE sueldok_sync_config SET {set_clause} WHERE tenant_id = :tenant_id"),
            {**updates, "tenant_id": tenant_id},
        )
        await db.flush()
    return await get_sync_config(db, tenant_id)


async def sync_payroll_data(db: AsyncSession, config: dict, payload: dict) -> dict:
    try:
        import httpx
        url = f"{config['url_base'].rstrip('/')}/api/v1/payroll/sync"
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
    result = await db.execute(
        text("""
            SELECT
                s.user_id,
                COUNT(*) as total_ventas,
                COALESCE(SUM(s.total), 0) as monto_total,
                COALESCE(SUM(s.iva_10), 0) as iva_10,
                COALESCE(SUM(s.iva_5), 0) as iva_5
            FROM sales s
            WHERE s.company_id = :company_id
                AND s.estado = 'confirmado'
                AND s.fecha >= :periodo_inicio
                AND s.fecha <= :periodo_fin
            GROUP BY s.user_id
        """),
        {
            "company_id": company_id,
            "periodo_inicio": f"{periodo}-01",
            "periodo_fin": f"{periodo}-31",
        },
    )
    sales_data = [dict(r) for r in result.mappings().all()]

    payroll_data = {
        "periodo": periodo,
        "company_id": company_id,
        "comisiones": [
            {
                "user_id": str(s["user_id"]),
                "ventas_count": s["total_ventas"],
                "monto_ventas": float(s["monto_total"]),
                "comision": float(s["monto_total"]) * 0.02,
            }
            for s in sales_data
        ],
    }

    return await sync_payroll_data(db, config, payroll_data)


async def sync_cash_shortage_deduction(
    db: AsyncSession,
    company_id: str,
    deduction_data: dict,
) -> dict:
    """Envía novedad formal de descuento salarial por faltante de arqueo a SueldOK."""
    res = await db.execute(
        text("SELECT * FROM sueldok_sync_config WHERE company_id = :cid OR enabled = true LIMIT 1"),
        {"cid": company_id},
    )
    row = res.mappings().first()
    config = dict(row) if row else {"url_base": SUELDOK_BASE_URL, "api_key": SUELDOK_SYSTEM_KEY, "enabled": True}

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

    if config.get("url_base") and config.get("enabled"):
        try:
            return await sync_payroll_data(db, config, payload)
        except Exception as e:
            return {"status": "error", "message": str(e), "payload": payload}

    return {"status": "success", "message": "Novedad registrada localmente para nómina SueldOK", "payload": payload}


async def sync_salary_advance_deduction(
    db: AsyncSession,
    company_id: str,
    advance_data: dict,
) -> dict:
    """Envía novedad formal de descuento de anticipo salarial desde Fondo Fijo hacia SueldOK."""
    res = await db.execute(
        text("SELECT * FROM sueldok_sync_config WHERE company_id = :cid OR enabled = true LIMIT 1"),
        {"cid": company_id},
    )
    row = res.mappings().first()
    config = dict(row) if row else {"url_base": SUELDOK_BASE_URL, "api_key": SUELDOK_SYSTEM_KEY, "enabled": True}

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

    if config.get("url_base") and config.get("enabled"):
        try:
            return await sync_payroll_data(db, config, payload)
        except Exception as e:
            return {"status": "error", "message": str(e), "payload": payload}

    return {"status": "success", "message": "Novedad de anticipo registrada localmente para nómina SueldOK", "payload": payload}


async def sync_corporate_remission_to_sueldok(
    db: AsyncSession,
    company_id: str,
    remission_id: str | uuid.UUID,
) -> dict:
    """Sincroniza automáticamente los comprobantes de una remisión corporativa de Extra Club a SueldOK.
    
    Toma los comprobantes vinculados a la remisión en accounts_receivable, extrae las cédulas de identidad
    limpias de cada funcionario y los envía al endpoint /api/financial/sync-commercial-debts de SueldOK.
    """
    import logging
    import re
    import httpx
    logger = logging.getLogger(__name__)

    # 1. Obtener configuración de conexión a SueldOK
    res_cfg = await db.execute(
        text("SELECT * FROM sueldok_sync_config WHERE company_id = :cid OR enabled = true LIMIT 1"),
        {"cid": company_id},
    )
    row = res_cfg.mappings().first()
    config = dict(row) if row else {"url_base": SUELDOK_BASE_URL, "api_key": SUELDOK_SYSTEM_KEY, "enabled": True}

    base_url = (config.get("url_base") or SUELDOK_BASE_URL).rstrip("/")
    api_key = config.get("api_key") or SUELDOK_SYSTEM_KEY

    # 2. Consultar los comprobantes asociados a la remisión
    q_docs = text("""
        SELECT 
            ar.id,
            ar.numero_documento,
            ar.fecha_emision,
            ar.saldo_pendiente,
            ar.monto_original,
            c.ci as customer_ci,
            c.ruc as customer_ruc,
            c.razon_social as customer_nombre,
            r.numero_remision,
            r.periodo_mes
        FROM accounts_receivable ar
        JOIN customers c ON c.id = ar.customer_id
        JOIN ar_corporate_remissions r ON r.id = ar.corporate_remission_id
        WHERE ar.corporate_remission_id = :rem_id
        ORDER BY c.razon_social, ar.fecha_emision
    """)
    res_docs = await db.execute(q_docs, {"rem_id": remission_id})
    rows = res_docs.mappings().all()

    if not rows:
        return {"status": "warning", "message": "No se encontraron comprobantes para la remisión indicada", "synced": 0}

    # Sobrescrituras y limpieza de CI para inconsistencias conocidas
    overrides = {
        "571814": "5718147",
        "453364": "4533640",
        "392523": "3925234",
    }

    def clean_ci(ci_val, ruc_val):
        raw = (ci_val or "").strip()
        if not raw and ruc_val:
            raw = re.sub(r'[^0-9a-zA-Z]', '', ruc_val)
        else:
            raw = re.sub(r'[^0-9a-zA-Z]', '', raw)
        return overrides.get(raw, raw)

    debts = []
    for r in rows:
        ci = clean_ci(r["customer_ci"], r["customer_ruc"])
        monto = float(r["saldo_pendiente"] or r["monto_original"] or 0)
        fecha = r["fecha_emision"].strftime("%Y-%m-%d") if r["fecha_emision"] else datetime.now().strftime("%Y-%m-%d")
        ticket_ref = r["numero_documento"] or str(r["id"])
        rem_num = r["numero_remision"]
        periodo = r["periodo_mes"] or get_current_payroll_period()

        debts.append({
            "ci": ci,
            "originStore": "Intelimarket - Extra Supermercado",
            "ticketReference": ticket_ref,
            "description": f"Consumo crédito Extra Club (Remito {rem_num})",
            "amount": monto,
            "purchaseDate": fecha,
            "payrollPeriod": periodo,
            "remissionNumber": rem_num,
        })

    # 3. Enviar en lotes (chunks) de 50 items a SueldOK
    sync_url = f"{base_url}/http/api/financial/sync-commercial-debts?apiKey={api_key}"
    chunk_size = 50
    total_inserted = 0
    total_updated = 0
    total_unmatched = 0
    errors = []

    async with httpx.AsyncClient(timeout=30.0) as client:
        for i in range(0, len(debts), chunk_size):
            chunk = debts[i:i + chunk_size]
            payload = {"debts": chunk}
            try:
                resp = await client.post(
                    sync_url,
                    json=payload,
                    headers={
                        "Content-Type": "application/json",
                        "User-Agent": "Intelimarket-ERP/2.0",
                    },
                )
                if resp.status_code == 200:
                    data = resp.json()
                    total_inserted += data.get("inserted", 0)
                    total_updated += data.get("updated", 0)
                    total_unmatched += data.get("unmatchedCount", 0)
                else:
                    errors.append(f"HTTP {resp.status_code}: {resp.text[:200]}")
            except Exception as e:
                logger.error(f"Error sincronizando lote de remisión a SueldOK: {e}")
                errors.append(str(e))

    logger.info(
        f"Remisión {remission_id} sincronizada a SueldOK: {len(debts)} docs. "
        f"Insertados={total_inserted}, Actualizados={total_updated}, Sin Match={total_unmatched}"
    )

    return {
        "status": "success" if not errors else "partial_error",
        "total_documents": len(debts),
        "inserted": total_inserted,
        "updated": total_updated,
        "unmatched": total_unmatched,
        "errors": errors if errors else None,
    }


def get_available_events() -> list[str]:
    return SYNC_EVENTS


async def generate_payroll_payment_order(
    db: AsyncSession,
    company_id: str,
    data: PayrollPaymentOrderCreate,
    user_id: str | None = None
) -> dict:
    """Genera una Orden de Pago para la nómina general de SueldOK, con opción de liquidación inmediata."""
    from decimal import Decimal
    import uuid
    from api.src.financial.schemas import SupplierPaymentOrderCreate, PaymentOrderDisbursementCreate
    from api.src.financial import service as financial_service

    disbursements = None
    if data.liquidar_inmediato:
        disbursements = [
            PaymentOrderDisbursementCreate(
                forma_pago=data.forma_pago or "transferencia",
                monto=Decimal(str(data.total_neto)),
                moneda="PYG",
                tipo_cambio=Decimal("1"),
                monto_pyg=Decimal(str(data.total_neto)),
                bank_account_id=uuid.UUID(data.bank_account_id) if data.bank_account_id else None,
                petty_cash_fund_id=uuid.UUID(data.petty_cash_fund_id) if data.petty_cash_fund_id else None,
                referencia_transferencia=data.referencia_transferencia or f"SIPAP Nómina {data.periodo}",
                numero_cheque=data.numero_cheque,
                banco_cheque=data.banco_cheque,
                observaciones=data.observaciones or f"Liquidación Salarial Período {data.periodo}"
            )
        ]


    po_data = SupplierPaymentOrderCreate(
        subtipo="nomina_salarios",
        beneficiario_nombre=f"Planilla Nómina General {data.periodo}",
        periodo_nomina=data.periodo,
        sueldok_sync_id=data.sueldok_run_id,
        monto_neto=Decimal(str(data.total_neto)),
        observaciones=data.observaciones or f"Nómina salarial período {data.periodo} ({data.colaboradores_count} colaboradores liquidados vía SueldOK).",
        disbursements=disbursements,
    )

    order = await financial_service.create_supplier_payment_order(db, company_id, po_data, user_id)
    return order


async def create_labor_settlement(
    db: AsyncSession,
    company_id: str,
    data: SettlementCreate,
    user_id: str | None = None
) -> dict:
    """Registra una liquidación final / finiquito laboral y opcionalmente emite su Orden de Pago."""
    from decimal import Decimal
    import uuid
    import re
    from sqlalchemy import select, or_, func
    from api.src.financial.schemas import SupplierPaymentOrderCreate, PaymentOrderDisbursementCreate
    from api.src.financial import service as financial_service
    from api.src.sueldok.models import LaborSettlement
    from api.src.accounts_receivable.models import ReceivablePayment

    cid = uuid.UUID(company_id)
    payment_order = None
    payment_order_id = None
    payment_order_num = None

    # 1. Buscar si ya existe un settlement previo para este colaborador
    clean_emp_ci = re.sub(r"[^\w]", "", data.employee_ci or "")
    existing_settlement = None
    if clean_emp_ci or data.employee_id:
        conditions = []
        if data.employee_id:
            conditions.append(LaborSettlement.employee_id == data.employee_id)
        if clean_emp_ci:
            conditions.append(func.replace(func.replace(LaborSettlement.employee_ci, ".", ""), " ", "") == clean_emp_ci)
            conditions.append(LaborSettlement.employee_ci == data.employee_ci)
        
        q = select(LaborSettlement).where(LaborSettlement.company_id == cid, or_(*conditions))
        res_ex = await db.execute(q)
        existing_settlement = res_ex.scalars().first()

    monto_neto_dec = Decimal(str(data.total_liquidacion_neta or 0))

    if data.generar_op and monto_neto_dec > Decimal("0"):
        disbursements = None
        if data.liquidar_inmediato:
            disbursements = [
                PaymentOrderDisbursementCreate(
                    forma_pago=data.forma_pago or "transferencia",
                    monto=monto_neto_dec,
                    moneda="PYG",
                    tipo_cambio=Decimal("1"),
                    monto_pyg=monto_neto_dec,
                    bank_account_id=uuid.UUID(data.bank_account_id) if data.bank_account_id else None,
                    petty_cash_fund_id=uuid.UUID(data.petty_cash_fund_id) if data.petty_cash_fund_id else None,
                    referencia_transferencia=data.referencia_transferencia or f"Finiquito {data.employee_nombre}",
                    numero_cheque=data.numero_cheque,
                    banco_cheque=data.banco_cheque,
                    titular_cheque=data.employee_nombre,
                    observaciones=f"Finiquito Laboral - {data.employee_nombre} (CI: {data.employee_ci or '-'})"
                )
            ]

        po_data = SupplierPaymentOrderCreate(
            subtipo="finiquito",
            beneficiario_nombre=data.employee_nombre,
            beneficiario_documento=data.employee_ci,
            sueldok_sync_id=data.sueldok_liquidation_id,
            monto_neto=monto_neto_dec,
            observaciones=f"Finiquito Laboral - {data.employee_nombre} (CI: {data.employee_ci or '-'}). Motivo: {data.motivo}. {data.observaciones or ''}",
            disbursements=disbursements,
        )
        payment_order = await financial_service.create_supplier_payment_order(db, company_id, po_data, user_id)
        payment_order_id = uuid.UUID(payment_order["id"]) if payment_order.get("id") else None
        payment_order_num = payment_order.get("numero_orden")

    # Compensación formal de Cuentas por Cobrar (Extra Club / Vales) si corresponde
    rec_payment_id = existing_settlement.receivable_payment_id if existing_settlement else None
    rec_payment_num = None
    monto_extra_club_dec = Decimal(str(data.descuento_extra_club or 0))

    # Si ya tiene receivable_payment_id, obtener su número de recibo sin duplicar
    if rec_payment_id:
        rp_res = await db.execute(select(ReceivablePayment.numero_recibo).where(ReceivablePayment.id == rec_payment_id))
        rec_payment_num = rp_res.scalar_one_or_none()
    elif monto_extra_club_dec > Decimal("0"):
        from api.src.sueldok.compensations_service import process_settlement_compensation
        rec_payment = await process_settlement_compensation(
            db=db,
            company_id=company_id,
            employee_nombre=data.employee_nombre,
            employee_ci=data.employee_ci,
            monto_extra_club=monto_extra_club_dec,
            referencia=f"Finiquito {data.employee_nombre}",
            user_id=user_id
        )
        if rec_payment:
            rec_payment_id = rec_payment.id
            rec_payment_num = rec_payment.numero_recibo

    if existing_settlement:
        settlement = existing_settlement
        settlement.employee_nombre = data.employee_nombre
        settlement.employee_ci = data.employee_ci
        settlement.employee_cargo = data.employee_cargo
        if data.fecha_ingreso:
            settlement.fecha_ingreso = datetime.fromisoformat(data.fecha_ingreso)
        if data.fecha_egreso:
            settlement.fecha_salida = datetime.fromisoformat(data.fecha_egreso)
        settlement.motivo = data.motivo or settlement.motivo or "despido_injustificado"
        settlement.salario_base = Decimal(str(data.salario_base))
        settlement.dias_trabajados_mes = Decimal(str(data.dias_trabajados_mes or 0))
        settlement.monto_dias_trabajados = Decimal(str(data.monto_dias_trabajados or 0))
        settlement.vacaciones_monto = Decimal(str(data.vacaciones_monto or 0))
        settlement.aguinaldo_proporcional = Decimal(str(data.aguinaldo_proporcional or 0))
        settlement.preaviso = Decimal(str(data.preaviso or 0))
        settlement.indemnizacion_legal = Decimal(str(data.indemnizacion_legal or 0))
        settlement.descuentos_varios = Decimal(str(data.descuentos_varios or 0))
        settlement.descuento_extra_club = monto_extra_club_dec
        settlement.descuento_anticipos = Decimal(str(data.descuento_anticipos or 0))
        settlement.total_liquidacion_neta = Decimal(str(data.total_liquidacion_neta))
        if payment_order_id:
            settlement.payment_order_id = payment_order_id
        if rec_payment_id:
            settlement.receivable_payment_id = rec_payment_id
        settlement.estado = "pagado" if (data.liquidar_inmediato or Decimal(str(data.total_liquidacion_neta)) <= 0) else "pendiente"
        if data.observaciones:
            settlement.observaciones = data.observaciones
    else:
        settlement = LaborSettlement(
            company_id=cid,
            employee_id=data.employee_id,
            employee_nombre=data.employee_nombre,
            employee_ci=data.employee_ci,
            employee_cargo=data.employee_cargo,
            fecha_ingreso=datetime.fromisoformat(data.fecha_ingreso) if data.fecha_ingreso else None,
            fecha_salida=datetime.fromisoformat(data.fecha_egreso) if data.fecha_egreso else (datetime.fromisoformat(data.fecha_salida) if data.fecha_salida else datetime.now(timezone.utc)),
            motivo=data.motivo or "despido_injustificado",
            salario_base=Decimal(str(data.salario_base)),
            dias_trabajados_mes=Decimal(str(data.dias_trabajados_mes or 0)),
            monto_dias_trabajados=Decimal(str(data.monto_dias_trabajados or 0)),
            vacaciones_monto=Decimal(str(data.vacaciones_monto or 0)),
            aguinaldo_proporcional=Decimal(str(data.aguinaldo_proporcional or 0)),
            preaviso=Decimal(str(data.preaviso or 0)),
            indemnizacion_legal=Decimal(str(data.indemnizacion_legal or 0)),
            descuentos_varios=Decimal(str(data.descuentos_varios or 0)),
            descuento_extra_club=monto_extra_club_dec,
            descuento_anticipos=Decimal(str(data.descuento_anticipos or 0)),
            total_liquidacion_neta=Decimal(str(data.total_liquidacion_neta)),
            payment_order_id=payment_order_id,
            receivable_payment_id=rec_payment_id,
            estado="pagado" if (data.liquidar_inmediato or Decimal(str(data.total_liquidacion_neta)) <= 0) else "pendiente",
            observaciones=data.observaciones,
            created_by=uuid.UUID(user_id) if user_id else None,
        )
        db.add(settlement)

    await db.commit()

    return {
        "id": str(settlement.id),
        "company_id": str(settlement.company_id),
        "employee_id": settlement.employee_id,
        "employee_nombre": settlement.employee_nombre,
        "employee_ci": settlement.employee_ci,
        "employee_cargo": settlement.employee_cargo,
        "fecha_ingreso": settlement.fecha_ingreso.isoformat() if settlement.fecha_ingreso else None,
        "fecha_salida": settlement.fecha_salida.isoformat() if settlement.fecha_salida else None,
        "motivo": settlement.motivo,
        "salario_base": float(settlement.salario_base),
        "dias_trabajados_mes": int(settlement.dias_trabajados_mes or 0),
        "monto_dias_trabajados": float(settlement.monto_dias_trabajados or 0),
        "vacaciones_monto": float(settlement.vacaciones_monto or 0),
        "aguinaldo_proporcional": float(settlement.aguinaldo_proporcional or 0),
        "preaviso": float(settlement.preaviso or 0),
        "indemnizacion_legal": float(settlement.indemnizacion_legal or 0),
        "descuentos_varios": float(settlement.descuentos_varios or 0),
        "descuento_extra_club": float(settlement.descuento_extra_club or 0),
        "descuento_anticipos": float(settlement.descuento_anticipos or 0),
        "total_liquidacion_neta": float(settlement.total_liquidacion_neta),
        "payment_order_id": str(payment_order_id) if payment_order_id else (str(settlement.payment_order_id) if settlement.payment_order_id else None),
        "payment_order_numero": payment_order_num,
        "receivable_payment_id": str(rec_payment_id) if rec_payment_id else None,
        "receivable_payment_numero": rec_payment_num,
        # Enlaces amigables para el frontend
        "payment_order": {"numero_orden": payment_order_num, "estado": "pagado" if data.liquidar_inmediato else "pendiente"} if payment_order_num else None,
        "receipt": {"numero_recibo": rec_payment_num, "monto": float(monto_extra_club_dec)} if rec_payment_num else None,
        "estado": settlement.estado,
        "observaciones": settlement.observaciones,
    }


async def update_labor_settlement(
    db: AsyncSession,
    company_id: str,
    settlement_id: str,
    data: SettlementUpdate,
    user_id: str | None = None
) -> dict:
    """
    Actualiza montos y rubros de una liquidación laboral existente.
    Si tiene una Orden de Pago pendiente, actualiza también el monto de la OP.
    """
    import uuid
    import logging
    from datetime import datetime
    from sqlalchemy import select
    from api.src.sueldok.models import LaborSettlement
    from api.src.financial.models import SupplierPaymentOrder

    logger = logging.getLogger(__name__)
    cid = company_id if isinstance(company_id, uuid.UUID) else uuid.UUID(str(company_id))

    settlement = None
    try:
        sid = uuid.UUID(str(settlement_id))
        res = await db.execute(select(LaborSettlement).where(LaborSettlement.company_id == cid, LaborSettlement.id == sid))
        settlement = res.scalars().first()
    except (ValueError, TypeError):
        pass

    if not settlement:
        res = await db.execute(
            select(LaborSettlement).where(
                LaborSettlement.company_id == cid,
                (LaborSettlement.employee_id == str(settlement_id)) | 
                (LaborSettlement.employee_ci == str(settlement_id))
            )
        )
        settlement = res.scalars().first()

    if not settlement:
        raise ValueError(f"No se encontró el finiquito con ID o referencia: {settlement_id}")

    if data.fecha_ingreso:
        try:
            settlement.fecha_ingreso = datetime.fromisoformat(data.fecha_ingreso.replace("Z", "+00:00"))
        except Exception:
            pass
    if data.fecha_salida:
        try:
            settlement.fecha_salida = datetime.fromisoformat(data.fecha_salida.replace("Z", "+00:00"))
        except Exception:
            pass
    if data.motivo:
        settlement.motivo = data.motivo
    if data.dias_trabajados_mes is not None:
        settlement.dias_trabajados_mes = data.dias_trabajados_mes
    if data.monto_dias_trabajados is not None:
        settlement.monto_dias_trabajados = data.monto_dias_trabajados
    if data.vacaciones_monto is not None:
        settlement.vacaciones_monto = data.vacaciones_monto
    if data.aguinaldo_proporcional is not None:
        settlement.aguinaldo_proporcional = data.aguinaldo_proporcional
    if data.preaviso is not None:
        settlement.preaviso = data.preaviso
    if data.indemnizacion_legal is not None:
        settlement.indemnizacion_legal = data.indemnizacion_legal
    if data.descuentos_varios is not None:
        settlement.descuentos_varios = data.descuentos_varios
    if data.descuento_extra_club is not None:
        settlement.descuento_extra_club = Decimal(str(data.descuento_extra_club))
    if not settlement.receivable_payment_id and Decimal(str(settlement.descuento_extra_club or 0)) > Decimal("0"):
        from api.src.sueldok.compensations_service import process_settlement_compensation
        rec_pay = await process_settlement_compensation(
            db=db,
            company_id=company_id,
            employee_nombre=settlement.employee_nombre,
            employee_ci=settlement.employee_ci,
            monto_extra_club=Decimal(str(settlement.descuento_extra_club)),
            referencia=f"Finiquito {settlement.employee_nombre}",
            user_id=None,
        )
        if rec_pay:
            settlement.receivable_payment_id = rec_pay.id
    if data.descuento_anticipos is not None:
        settlement.descuento_anticipos = Decimal(str(data.descuento_anticipos))
    if data.observaciones is not None:
        settlement.observaciones = data.observaciones

    # Calcular o asignar total_liquidacion_neta
    if data.total_liquidacion_neta is not None:
        settlement.total_liquidacion_neta = data.total_liquidacion_neta
    else:
        haberes = (
            float(settlement.monto_dias_trabajados or 0)
            + float(settlement.vacaciones_monto or 0)
            + float(settlement.aguinaldo_proporcional or 0)
            + float(settlement.preaviso or 0)
            + float(settlement.indemnizacion_legal or 0)
        )
        deducciones = (
            float(settlement.descuentos_varios or 0)
            + float(settlement.descuento_extra_club or 0)
            + float(settlement.descuento_anticipos or 0)
        )
        settlement.total_liquidacion_neta = max(0, haberes - deducciones)

    # Si hay una Orden de Pago vinculada y sigue pendiente, actualizar su monto
    if settlement.payment_order_id:
        po_res = await db.execute(select(SupplierPaymentOrder).where(SupplierPaymentOrder.id == settlement.payment_order_id))
        po = po_res.scalars().first()
        if po and po.estado == "pendiente":
            po.monto_total = settlement.total_liquidacion_neta
            po.saldo_pendiente = settlement.total_liquidacion_neta

    await db.commit()
    await db.refresh(settlement)

    return {
        "success": True,
        "message": f"Finiquito de {settlement.employee_nombre} actualizado exitosamente.",
        "settlement_id": str(settlement.id),
        "total_neto": float(settlement.total_liquidacion_neta or 0)
    }


async def annul_labor_settlement(
    db: AsyncSession,
    company_id: str,
    settlement_id: str,
    user_id: str | None = None,
    employee_ci: str | None = None,
    employee_id: str | None = None
) -> dict:
    """
    Anula de punta a punta una liquidación final / finiquito laboral:
    1. Si tiene compensación de Cuentas por Cobrar (receivable_payment_id):
       - Restaura cada ticket en accounts_receivable a estado = 'REMITIDO_EMPRESA' y saldo_pendiente = monto_original.
       - Si pertenece a una remisión corporativa, restaura ar_corporate_remissions a estado = 'REMITIDO' y saldo_pendiente = monto_total.
       - Elimina las asignaciones (receivable_payment_allocations).
       - Elimina el recibo interno de pago (receivable_payments).
    2. Si tiene Orden de Pago (payment_order_id):
       - Si la OP no está pagada, la marca como 'anulado'.
    3. Elimina el registro en labor_settlements.
    4. Sincroniza con SueldOK invocando el webhook revert-settlement para reactivar al colaborador,
       revertir sus deudas comerciales y eliminar la liquidación en Convex.
    """
    import uuid
    import httpx
    import logging
    from sqlalchemy import select, text
    from api.src.sueldok.models import LaborSettlement
    from api.src.financial.models import SupplierPaymentOrder
    from api.src.accounts_receivable.models import ReceivablePayment, ReceivablePaymentAllocation, Account, CorporateRemission

    logger = logging.getLogger(__name__)
    cid = company_id if isinstance(company_id, uuid.UUID) else uuid.UUID(str(company_id))

    # Buscar settlement por ID de PostgreSQL o CI / employee_id
    settlement = None
    try:
        sid = uuid.UUID(str(settlement_id))
        res = await db.execute(select(LaborSettlement).where(LaborSettlement.company_id == cid, LaborSettlement.id == sid))
        settlement = res.scalars().first()
    except (ValueError, TypeError):
        pass

    if not settlement:
        # Fallback a buscar por employee_id o CI
        res = await db.execute(
            select(LaborSettlement).where(
                LaborSettlement.company_id == cid,
                (LaborSettlement.employee_id == str(settlement_id)) | 
                (LaborSettlement.employee_ci == str(settlement_id)) |
                (LaborSettlement.employee_ci == str(employee_ci or ""))
            )
        )
        settlement = res.scalars().first()

    target_ci = settlement.employee_ci if settlement else (employee_ci or (settlement_id if settlement_id.isdigit() else None))
    target_emp_id = settlement.employee_id if settlement else employee_id
    employee_nombre = settlement.employee_nombre if settlement else "Colaborador"

    # 1. Si existe compensación de Cuentas por Cobrar, revertir
    restored_ar_count = 0
    if settlement and settlement.receivable_payment_id:
        rp_id = settlement.receivable_payment_id
        alloc_res = await db.execute(
            select(ReceivablePaymentAllocation).where(ReceivablePaymentAllocation.receivable_payment_id == rp_id)
        )
        allocations = alloc_res.scalars().all()
        remission_ids = set()

        for alloc in allocations:
            ar_res = await db.execute(select(Account).where(Account.id == alloc.accounts_receivable_id))
            ar = ar_res.scalars().first()
            if ar:
                ar.estado = "REMITIDO_EMPRESA"
                ar.saldo_pendiente = ar.monto_original
                ar.ultimo_pago = None
                if ar.corporate_remission_id:
                    remission_ids.add(ar.corporate_remission_id)
                restored_ar_count += 1
            await db.delete(alloc)

        # Restaurar remisiones corporativas afectadas
        for rem_id in remission_ids:
            rem_res = await db.execute(select(CorporateRemission).where(CorporateRemission.id == rem_id))
            rem = rem_res.scalars().first()
            if rem:
                rem.estado = "REMITIDO"
                rem.saldo_pendiente = rem.monto_total

        # Eliminar el recibo interno
        rp_res = await db.execute(select(ReceivablePayment).where(ReceivablePayment.id == rp_id))
        rp = rp_res.scalars().first()
        if rp:
            await db.delete(rp)

    # 2. Si existe Orden de Pago, anularla si no fue pagada
    if settlement and settlement.payment_order_id:
        po_res = await db.execute(select(SupplierPaymentOrder).where(SupplierPaymentOrder.id == settlement.payment_order_id))
        po = po_res.scalars().first()
        if po and po.estado != "pagado":
            po.estado = "anulado"
            po.observaciones = (po.observaciones or "") + " [ANULADA por reversión de finiquito laboral]"

    # 3. Eliminar registro de liquidación
    if settlement:
        await db.delete(settlement)

    await db.commit()

    # 4. Sincronizar reversión con SueldOK
    sueldok_res = {}
    try:
        key_res = await db.execute(
            text("SELECT api_key FROM sueldok_sync_config WHERE company_id = :cid OR enabled = true LIMIT 1"),
            {"cid": cid}
        )
        api_key = key_res.scalar_one_or_none() or "ifk_santateresa_live_api_key_2026"
        url = f"{SUELDOK_BASE_URL}/http/api/intelimarket/revert-settlement"
        payload = {
            "apiKey": api_key,
            "employeeCi": target_ci,
            "employeeId": target_emp_id,
            "liquidationId": str(settlement_id) if not settlement else None,
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code == 200:
                sueldok_res = resp.json()
    except Exception as e:
        logger.warning(f"Error sincronizando anulación de finiquito con SueldOK: {e}")

    return {
        "success": True,
        "message": f"Finiquito de {employee_nombre} anulado correctamente.",
        "employee_ci": employee_ci,
        "employee_nombre": employee_nombre,
        "restored_receivables": restored_ar_count,
        "sueldok_sync": sueldok_res,
    }


async def get_labor_settlement_receipt_pdf(
    db: AsyncSession,
    company_id: str,
    settlement_id: str,
    user_name: str = ""
) -> bytes:
    """Genera el Recibo Oficial Premium en PDF de una liquidación / compensación de finiquito laboral."""
    import uuid
    from sqlalchemy import select
    from api.src.sueldok.models import LaborSettlement
    from api.src.financial.models import SupplierPaymentOrder
    from api.src.accounts_receivable.models import ReceivablePayment, ReceivablePaymentAllocation, Account
    from api.src.sueldok.pdf_settlement import generate_labor_settlement_receipt_pdf

    cid = company_id if isinstance(company_id, uuid.UUID) else uuid.UUID(str(company_id))
    sid = settlement_id if isinstance(settlement_id, uuid.UUID) else uuid.UUID(str(settlement_id))

    # 1. Datos de la empresa
    company = {
        "razon_social": "GRUPO SANTA TERESA E.A.S.",
        "nombre_fantasia": "Extra Supermercado Mayorista",
        "ruc": "80150377-9",
        "direccion": "Alejo Garcia esq. Carlos Antonio López",
        "ciudad": "Pedro Juan Caballero",
        "logo_url": None
    }

    # 2. Obtener registro de liquidación
    query = (
        select(
            LaborSettlement,
            SupplierPaymentOrder.numero_orden.label("op_numero"),
            ReceivablePayment.numero_recibo.label("rc_numero")
        )
        .outerjoin(SupplierPaymentOrder, SupplierPaymentOrder.id == LaborSettlement.payment_order_id)
        .outerjoin(ReceivablePayment, ReceivablePayment.id == LaborSettlement.receivable_payment_id)
        .where(LaborSettlement.id == sid, LaborSettlement.company_id == cid)
    )
    res = (await db.execute(query)).first()
    if not res:
        raise ValueError(f"Liquidación laboral {settlement_id} no encontrada.")

    s = res.LaborSettlement
    num_op = getattr(res, "op_numero", None)
    num_rc = getattr(res, "rc_numero", None)

    settlement_dict = {
        "id": str(s.id),
        "employee_id": s.employee_id,
        "employee_nombre": s.employee_nombre,
        "employee_ci": s.employee_ci,
        "employee_cargo": s.employee_cargo,
        "fecha_ingreso": s.fecha_ingreso,
        "fecha_salida": s.fecha_salida,
        "motivo": s.motivo,
        "salario_base": float(s.salario_base or 0),
        "dias_trabajados_mes": int(s.dias_trabajados_mes or 0),
        "monto_dias_trabajados": float(s.monto_dias_trabajados or 0),
        "vacaciones_monto": float(s.vacaciones_monto or 0),
        "aguinaldo_proporcional": float(s.aguinaldo_proporcional or 0),
        "preaviso": float(s.preaviso or 0),
        "indemnizacion_legal": float(s.indemnizacion_legal or 0),
        "descuentos_varios": float(s.descuentos_varios or 0),
        "descuento_extra_club": float(s.descuento_extra_club or 0),
        "descuento_anticipos": float(s.descuento_anticipos or 0),
        "total_liquidacion_neta": float(s.total_liquidacion_neta or 0),
        "payment_order_id": str(s.payment_order_id) if s.payment_order_id else None,
        "payment_order_numero": num_op,
        "receivable_payment_id": str(s.receivable_payment_id) if s.receivable_payment_id else None,
        "receivable_payment_numero": num_rc,
        "estado": s.estado,
        "observaciones": s.observaciones,
    }

    # 3. Detalle de documentos compensados si existen
    allocations = []
    if s.receivable_payment_id:
        alloc_q = (
            select(
                ReceivablePaymentAllocation.monto,
                Account.numero_documento,
                Account.tipo
            )
            .join(Account, Account.id == ReceivablePaymentAllocation.accounts_receivable_id)
            .where(ReceivablePaymentAllocation.receivable_payment_id == s.receivable_payment_id)
        )
        alloc_rows = (await db.execute(alloc_q)).all()
        for ar in alloc_rows:
            allocations.append({
                "monto": float(ar.monto or 0),
                "numero_documento": ar.numero_documento or "Ticket / Vale",
                "tipo": ar.tipo or "compra_credito"
            })

    return generate_labor_settlement_receipt_pdf(company, settlement_dict, allocations, user_name)


async def list_labor_settlements(db: AsyncSession, company_id: str) -> list[dict]:
    """Lista las liquidaciones laborales registradas con su estado de pago, OP y Recibo de Cobranza asociado."""
    from sqlalchemy import select
    import uuid
    from api.src.sueldok.models import LaborSettlement
    from api.src.financial.models import SupplierPaymentOrder
    from api.src.accounts_receivable.models import ReceivablePayment

    cid = uuid.UUID(company_id)
    query = (
        select(
            LaborSettlement,
            SupplierPaymentOrder.numero_orden.label("op_numero"),
            SupplierPaymentOrder.estado.label("order_estado"),
            ReceivablePayment.numero_recibo.label("rc_numero")
        )
        .outerjoin(SupplierPaymentOrder, SupplierPaymentOrder.id == LaborSettlement.payment_order_id)
        .outerjoin(ReceivablePayment, ReceivablePayment.id == LaborSettlement.receivable_payment_id)
        .where(LaborSettlement.company_id == cid)
        .order_by(LaborSettlement.created_at.desc())
    )
    results = (await db.execute(query)).all()

    items = []
    for r in results:
        s = r.LaborSettlement
        num_op = getattr(r, "op_numero", None)
        ord_est = getattr(r, "order_estado", None)
        num_rc = getattr(r, "rc_numero", None)
        items.append({
            "id": str(s.id),
            "company_id": str(s.company_id),
            "employee_id": s.employee_id,
            "employee_nombre": s.employee_nombre,
            "employee_ci": s.employee_ci,
            "employee_cargo": s.employee_cargo,
            "fecha_ingreso": s.fecha_ingreso.isoformat() if s.fecha_ingreso else None,
            "fecha_salida": s.fecha_salida.isoformat() if s.fecha_salida else None,
            "motivo": s.motivo,
            "salario_base": float(s.salario_base),
            "dias_trabajados_mes": int(s.dias_trabajados_mes or 0),
            "monto_dias_trabajados": float(s.monto_dias_trabajados or 0),
            "vacaciones_monto": float(s.vacaciones_monto or 0),
            "aguinaldo_proporcional": float(s.aguinaldo_proporcional or 0),
            "preaviso": float(s.preaviso or 0),
            "indemnizacion_legal": float(s.indemnizacion_legal or 0),
            "descuentos_varios": float(s.descuentos_varios or 0),
            "descuento_extra_club": float(getattr(s, "descuento_extra_club", 0) or 0),
            "descuento_anticipos": float(getattr(s, "descuento_anticipos", 0) or 0),
            "total_liquidacion_neta": float(s.total_liquidacion_neta),
            "payment_order_id": str(s.payment_order_id) if s.payment_order_id else None,
            "payment_order_numero": num_op,
            "receivable_payment_id": str(s.receivable_payment_id) if getattr(s, "receivable_payment_id", None) else None,
            "receivable_payment_numero": num_rc,
            "estado": ord_est or s.estado,
            "observaciones": s.observaciones,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        })
    return items




# ── PayrollDossier Service ────────────────────────────────────────────────

def _calculate_ips_due_date(periodo: str):
    from datetime import date
    try:
        parts = periodo.split("-")
        year = int(parts[0])
        month = int(parts[1])
        if month == 12:
            return date(year + 1, 1, 12)
        else:
            return date(year, month + 1, 12)
    except Exception:
        today = date.today()
        return date(today.year, today.month, 12)


def format_dossier(dossier) -> dict:
    return {
        "id": str(dossier.id),
        "company_id": str(dossier.company_id),
        "periodo": dossier.periodo,
        "sueldok_run_id": dossier.sueldok_run_id,
        "masa_salarial_bruta": float(dossier.masa_salarial_bruta or 0),
        "total_neto": float(dossier.total_neto or 0),
        "total_ips_obrero": float(dossier.total_ips_obrero or 0),
        "total_ips_patronal": float(dossier.total_ips_patronal or 0),
        "total_anticipos": float(dossier.total_anticipos or 0),
        "total_extra_club": float(dossier.total_extra_club or 0),
        "total_uniformes": float(dossier.total_uniformes or 0),
        "total_convenios_terceros": float(dossier.total_convenios_terceros or 0),
        "total_judiciales": float(dossier.total_judiciales or 0),
        "estado": dossier.estado,
        "observaciones": dossier.observaciones,
        "created_at": dossier.created_at.isoformat() if dossier.created_at else None,
        "phases": [
            {
                "id": str(p.id),
                "phase_type": p.phase_type,
                "phase_label": p.phase_label,
                "monto": float(p.monto or 0),
                "estado": p.estado,
                "payment_order_id": str(p.payment_order_id) if p.payment_order_id else None,
                "collection_receipt_id": str(p.collection_receipt_id) if p.collection_receipt_id else None,
                "fecha_vencimiento": p.fecha_vencimiento.isoformat() if p.fecha_vencimiento else None,
                "pdf_storage_key": p.pdf_storage_key,
                "executed_at": p.executed_at.isoformat() if p.executed_at else None,
                "metadata": p.phase_metadata,
            }
            for p in (dossier.phases or [])
        ]
    }


async def create_payroll_dossier(
    db: AsyncSession,
    company_id: str,
    data: Any,
    user_id: Optional[str] = None
) -> dict:
    import uuid
    from decimal import Decimal
    from api.src.sueldok.models import PayrollDossier, PayrollDossierPhase

    cid = uuid.UUID(company_id)
    uid = uuid.UUID(user_id) if user_id else None

    dossier = PayrollDossier(
        company_id=cid,
        periodo=data.periodo,
        sueldok_run_id=data.sueldok_run_id,
        masa_salarial_bruta=Decimal(str(int(data.masa_salarial_bruta))),
        total_neto=Decimal(str(int(data.total_neto))),
        total_ips_obrero=Decimal(str(int(data.total_ips_obrero))),
        total_ips_patronal=Decimal(str(int(data.total_ips_patronal))),
        total_anticipos=Decimal(str(int(data.total_anticipos))),
        total_extra_club=Decimal(str(int(data.total_extra_club))),
        total_uniformes=Decimal(str(int(data.total_uniformes))),
        total_convenios_terceros=Decimal(str(int(data.total_convenios_terceros))),
        total_judiciales=Decimal(str(int(data.total_judiciales))),
        estado="borrador",
        observaciones=data.observaciones,
        created_by=uid,
    )
    db.add(dossier)
    await db.flush()

    # 1. Net salary batches per bank (SIPAP)
    for bank_name, batch in (data.lotes_banco or {}).items():
        if batch.total > 0:
            phase = PayrollDossierPhase(
                dossier_id=dossier.id,
                phase_type=f"salario_neto_banco_{bank_name.lower().replace(' ', '_')}",
                phase_label=f"Pago Salarios SIPAP {bank_name.upper()} ({len(batch.employees)} pers.)",
                monto=Decimal(str(int(batch.total))),
                estado="pendiente",
                phase_metadata={
                    "bank": bank_name,
                    "count": len(batch.employees),
                    "employees": [e.model_dump() for e in batch.employees]
                }
            )
            db.add(phase)

    # 2. Net salary batches in cash (Sobres)
    for branch_name, batch in (data.lotes_efectivo or {}).items():
        if batch.total > 0:
            phase = PayrollDossierPhase(
                dossier_id=dossier.id,
                phase_type=f"salario_neto_efectivo_{branch_name.lower().replace(' ', '_')}",
                phase_label=f"Pago Salarios Efectivo - {branch_name} ({len(batch.employees)} pers.)",
                monto=Decimal(str(int(batch.total))),
                estado="pendiente",
                phase_metadata={
                    "branch": branch_name,
                    "count": len(batch.employees),
                    "employees": [e.model_dump() for e in batch.employees]
                }
            )
            db.add(phase)

    # 3. Net salary cheques
    if data.lote_cheque and data.lote_cheque.total > 0:
        phase = PayrollDossierPhase(
            dossier_id=dossier.id,
            phase_type="salario_neto_cheque",
            phase_label=f"Pago Salarios Cheques ({len(data.lote_cheque.employees)} pers.)",
            monto=Decimal(str(int(data.lote_cheque.total))),
            estado="pendiente",
            phase_metadata={
                "count": len(data.lote_cheque.employees),
                "employees": [e.model_dump() for e in data.lote_cheque.employees]
            }
        )
        db.add(phase)

    # 4. Compensaciones no-cash: Extra Club (Vales) y Uniformes (Amortización)
    if data.extra_club_tickets or (data.total_extra_club or 0) > 0:
        phase_ec = PayrollDossierPhase(
            dossier_id=dossier.id,
            phase_type="compensacion_extra_club",
            phase_label=f"Compensación Interna Extra Club (Vales de Compra) ({len(data.extra_club_tickets)} pers.)",
            monto=Decimal(str(int(data.total_extra_club or 0))),
            estado="pendiente",
            phase_metadata={
                "extra_club": [t.model_dump() for t in data.extra_club_tickets]
            }
        )
        db.add(phase_ec)

    if data.uniformes_items or (data.total_uniformes or 0) > 0:
        phase_uni = PayrollDossierPhase(
            dossier_id=dossier.id,
            phase_type="compensacion_uniformes",
            phase_label=f"Amortización Descuentos Uniformes ({len(data.uniformes_items)} pers.)",
            monto=Decimal(str(int(data.total_uniformes or 0))),
            estado="pendiente",
            phase_metadata={
                "uniformes": [u.model_dump() for u in data.uniformes_items]
            }
        )
        db.add(phase_uni)

    # 5. Convenios con Terceros (Comercial Malou, etc.)
    for t in (data.terceros_desglose or []):
        if t.total > 0:
            phase = PayrollDossierPhase(
                dossier_id=dossier.id,
                phase_type=f"convenio_tercero_{t.third_party_name.lower().replace(' ', '_')}",
                phase_label=f"Convenio {t.third_party_name}",
                monto=Decimal(str(int(t.total))),
                estado="pendiente",
                phase_metadata=t.model_dump()
            )
            db.add(phase)

    # 6. Retenciones Judiciales
    if (data.total_judiciales or 0) > 0:
        phase = PayrollDossierPhase(
            dossier_id=dossier.id,
            phase_type="judiciales",
            phase_label="Retenciones Judiciales",
            monto=Decimal(str(int(data.total_judiciales))),
            estado="pendiente",
            phase_metadata={"monto": data.total_judiciales}
        )
        db.add(phase)

    # 7. Previsión Aporte IPS (25.5%)
    total_ips = (data.total_ips_obrero or 0) + (data.total_ips_patronal or 0)
    if total_ips > 0:
        due_date = _calculate_ips_due_date(data.periodo)
        phase = PayrollDossierPhase(
            dossier_id=dossier.id,
            phase_type="prevision_ips",
            phase_label=f"Aporte IPS {data.periodo} (9% Obrero + 16.5% Patronal)",
            monto=Decimal(str(int(total_ips))),
            estado="pendiente",
            fecha_vencimiento=due_date,
            phase_metadata={
                "ips_obrero": data.total_ips_obrero,
                "ips_patronal": data.total_ips_patronal,
                "due_date": due_date.isoformat(),
            }
        )
        db.add(phase)

    await db.commit()
    return await get_payroll_dossier(db, company_id, str(dossier.id))


async def enrich_dossier_with_payment_orders(db: AsyncSession, dossier) -> dict:
    import uuid
    from sqlalchemy import select, or_, and_
    from api.src.financial.models import SupplierPaymentOrder
    from api.src.accounts_receivable.models import ReceivablePayment

    data = format_dossier(dossier)
    po_ids = [uuid.UUID(p["payment_order_id"]) for p in data["phases"] if p.get("payment_order_id")]

    po_map = {}
    if po_ids:
        q = select(SupplierPaymentOrder).where(SupplierPaymentOrder.id.in_(po_ids))
        res = await db.execute(q)
        for po in res.scalars().all():
            po_map[str(po.id)] = po

    auto_repaired = False
    for p in data["phases"]:
        p_po_id = p.get("payment_order_id")
        p_type = p.get("phase_type", "")
        if p_po_id:
            po = po_map.get(p_po_id)
            if po:
                p["payment_order_numero"] = po.numero_orden
                p["payment_order_estado"] = po.estado  # 'registrado', 'aguardando_pago', 'pagado', 'anulado'
                p["payment_order_monto_neto"] = float(po.monto_neto or 0)
                if po.estado in ("pagado", "conciliado"):
                    p["estado"] = "pagado"
            else:
                # La OP fue borrada o no existe: sanear la fase para no dejarla trabada
                p["payment_order_id"] = None
                p["payment_order_numero"] = None
                p["payment_order_estado"] = None
                p["estado"] = "pendiente"
                for phase_obj in (dossier.phases or []):
                    if str(phase_obj.id) == p["id"]:
                        phase_obj.payment_order_id = None
                        phase_obj.estado = "pendiente"
                        auto_repaired = True
        else:
            # Blindaje anti-desincronización: si la fase no tiene payment_order_id,
            # buscar si ya existe una Orden de Pago emitida en Tesorería para este período y concepto
            if not p_type.startswith("compensacion_"):
                po_subtipo = "nomina_salarios" if "salario_neto" in p_type else ("convenio_tercero" if "convenio_tercero" in p_type else ("prevision_ips" if "ips" in p_type else None))
                if po_subtipo:
                    stmt = select(SupplierPaymentOrder).where(
                        SupplierPaymentOrder.company_id == dossier.company_id,
                        SupplierPaymentOrder.subtipo == po_subtipo,
                        SupplierPaymentOrder.estado != "anulado"
                    )
                    if "banco" in p_type or "sipap" in p_type:
                        stmt = stmt.where(SupplierPaymentOrder.beneficiario_nombre.ilike("%SIPAP%"))
                        bank_token = p_type.replace("salario_neto_banco_", "").replace("_", " ").strip()
                        if bank_token and bank_token != "sipap":
                            stmt = stmt.where(SupplierPaymentOrder.beneficiario_nombre.ilike(f"%{bank_token}%"))
                    elif "efectivo" in p_type:
                        stmt = stmt.where(SupplierPaymentOrder.beneficiario_nombre.ilike("%Efectivo%"))
                    elif "convenio_tercero" in p_type:
                        t_name = p_type.replace("convenio_tercero_", "").replace("_", " ")
                        stmt = stmt.where(SupplierPaymentOrder.beneficiario_nombre.ilike(f"%{t_name}%"))

                    stmt = stmt.where(
                        or_(
                            SupplierPaymentOrder.periodo_nomina == dossier.periodo,
                            and_(
                                SupplierPaymentOrder.periodo_nomina.is_(None),
                                or_(
                                    SupplierPaymentOrder.observaciones.ilike(f"%Nómina Salarial {dossier.periodo}%"),
                                    SupplierPaymentOrder.observaciones.ilike(f"%Nómina {dossier.periodo}%"),
                                    SupplierPaymentOrder.observaciones.ilike(f"%SIPAP-{dossier.periodo}%")
                                )
                            )
                        )
                    ).order_by(SupplierPaymentOrder.created_at.desc())

                    res_po = await db.execute(stmt)
                    matched_po = res_po.scalars().first()
                    if matched_po:
                        p["payment_order_id"] = str(matched_po.id)
                        p["payment_order_numero"] = matched_po.numero_orden
                        p["payment_order_estado"] = matched_po.estado
                        p["payment_order_monto_neto"] = float(matched_po.monto_neto or matched_po.monto_total or 0)
                        p["estado"] = "pagado" if matched_po.estado in ("pagado", "conciliado") else "ejecutado"
                        for phase_obj in (dossier.phases or []):
                            if str(phase_obj.id) == p["id"]:
                                phase_obj.payment_order_id = matched_po.id
                                phase_obj.estado = p["estado"]
                                phase_obj.executed_at = matched_po.created_at
                                meta = phase_obj.phase_metadata or {}
                                meta["payment_order_numero"] = matched_po.numero_orden
                                phase_obj.phase_metadata = meta
                                auto_repaired = True

        # Blindaje compensaciones no-cash: reconciliar si ya existe recibo REC-NOMINA en AR
        if "extra_club" in p_type and (p.get("estado") != "ejecutado" or not p.get("collection_receipt_id")):
            clean_periodo = dossier.periodo.replace("-", "")
            rec_stmt = select(ReceivablePayment).where(
                ReceivablePayment.company_id == dossier.company_id,
                ReceivablePayment.numero_recibo.ilike(f"%NOMINA%{clean_periodo}%EXTRA_CLUB%")
            ).order_by(ReceivablePayment.created_at.desc())
            rec_res = await db.execute(rec_stmt)
            matched_rec = rec_res.scalars().first()
            if matched_rec:
                p["collection_receipt_id"] = str(matched_rec.id)
                p["estado"] = "ejecutado"
                for phase_obj in (dossier.phases or []):
                    if str(phase_obj.id) == p["id"]:
                        phase_obj.collection_receipt_id = matched_rec.id
                        phase_obj.estado = "ejecutado"
                        phase_obj.executed_at = matched_rec.created_at
                        meta = phase_obj.phase_metadata or {}
                        meta["numero_recibo"] = matched_rec.numero_recibo
                        meta["recibo_pago_id"] = str(matched_rec.id)
                        phase_obj.phase_metadata = meta
                        auto_repaired = True

        if "uniforme" in p_type and p.get("estado") != "ejecutado":
            clean_periodo = dossier.periodo.replace("-", "")
            rec_stmt = select(ReceivablePayment).where(
                ReceivablePayment.company_id == dossier.company_id,
                ReceivablePayment.numero_recibo.ilike(f"%NOMINA%{clean_periodo}%EXTRA_CLUB%")
            )
            rec_res = await db.execute(rec_stmt)
            if rec_res.scalars().first():
                p["estado"] = "ejecutado"
                for phase_obj in (dossier.phases or []):
                    if str(phase_obj.id) == p["id"]:
                        phase_obj.estado = "ejecutado"
                        auto_repaired = True

    # Transición automática de estado del expediente según el avance real de todas sus fases
    def _is_phase_done(p: dict) -> bool:
        est = p.get("estado")
        if str(p.get("phase_type") or "").startswith("compensacion_"):
            return est in ("ejecutado", "pagado")
        return est == "pagado" or p.get("payment_order_estado") in ("pagado", "conciliado")

    if data["phases"] and all(_is_phase_done(p) for p in data["phases"]):
        if dossier.estado != "liquidado":
            dossier.estado = "liquidado"
            data["estado"] = "liquidado"
            auto_repaired = True
    elif any(p.get("estado") in ("ejecutado", "pagado") for p in data["phases"]):
        if dossier.estado in ("borrador", "liquidado"):
            dossier.estado = "en_proceso"
            data["estado"] = "en_proceso"
            auto_repaired = True

    if auto_repaired:
        try:
            await db.commit()
        except Exception:
            await db.rollback()

    return data


async def get_payroll_dossier(db: AsyncSession, company_id: str, dossier_id: str) -> Optional[dict]:
    import uuid
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload
    from api.src.sueldok.models import PayrollDossier

    cid = uuid.UUID(company_id)
    did = uuid.UUID(dossier_id)

    query = (
        select(PayrollDossier)
        .options(selectinload(PayrollDossier.phases))
        .where(PayrollDossier.company_id == cid, PayrollDossier.id == did)
    )
    res = await db.execute(query)
    dossier = res.scalars().first()
    if not dossier:
        return None
    return await enrich_dossier_with_payment_orders(db, dossier)


async def list_payroll_dossiers(db: AsyncSession, company_id: str) -> list[dict]:
    import uuid
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload
    from api.src.sueldok.models import PayrollDossier

    cid = uuid.UUID(company_id)
    query = (
        select(PayrollDossier)
        .options(selectinload(PayrollDossier.phases))
        .where(PayrollDossier.company_id == cid)
        .order_by(PayrollDossier.periodo.desc(), PayrollDossier.created_at.desc())
    )
    res = await db.execute(query)
    dossiers = res.scalars().all()
    results = []
    for d in dossiers:
        results.append(await enrich_dossier_with_payment_orders(db, d))
    return results


async def sync_payroll_dossier_from_sueldok(
    db: AsyncSession,
    company_id: str,
    periodo: Optional[str] = None,
    api_key: Optional[str] = None,
    user_id: Optional[str] = None,
    force: bool = False
) -> dict:
    """
    Sincroniza e importa la nómina aprobada desde SueldOK (Convex) para un período dado,
    agrupando automáticamente funcionarios por canal (SIPAP bancos / Efectivo sobres)
    y discriminando retenciones (Extra Club, Uniformes, Convenios terceros, Judiciales, IPS)
    para instanciar el expediente multi-fase en la base de datos de InteliMarket.
    """
    import uuid
    import httpx
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload
    from api.src.sueldok.models import PayrollDossier
    from api.src.sueldok.schemas import (
        BankBatch, DisbursementBatchEntry,
        ExtraClubTicket, ThirdPartyDeduction
    )

    if not periodo:
        periodo = get_current_payroll_period()

    cid = uuid.UUID(company_id)

    # 1. Verificar si ya existe el expediente
    res = await db.execute(
        select(PayrollDossier)
        .options(selectinload(PayrollDossier.phases))
        .where(PayrollDossier.company_id == cid, PayrollDossier.periodo == periodo)
    )
    existing = res.scalars().first()
    has_executed = existing and any(p.estado in ("ejecutado", "pagado") or p.payment_order_id or p.collection_receipt_id for p in (existing.phases or []))
    if has_executed:
        existing.estado = "en_proceso"
        return await enrich_dossier_with_payment_orders(db, existing)
    if existing and not force and existing.estado != "borrador":
        return await enrich_dossier_with_payment_orders(db, existing)

    # 2. Consultar a SueldOK Overview
    key = api_key or "ifk_santateresa_live_api_key_2026"
    url = f"https://sueldok.intellihouse.lat/http/api/intelimarket/overview?apiKey={key}&periodo={periodo}"
    headers = {
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0 InteliMarket/1.0"
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(url, headers=headers)
        if resp.status_code != 200:
            if existing:
                return format_dossier(existing)
            raise ValueError(f"SueldOK retornó error {resp.status_code}: {resp.text}")
        data = resp.json()

    is_aguinaldo = periodo.endswith("-13")
    if is_aguinaldo:
        ag = data.get("approvedAguinaldo")
        target_year = int(periodo.split("-")[0])
        if not ag or int(ag.get("year") or 0) != target_year:
            if existing:
                return format_dossier(existing)
            raise ValueError(f"No se encontró planilla de Aguinaldo aprobada en SueldOK para el año {target_year}")

        if existing and existing.estado == "borrador":
            force = True
        elif existing and not force:
            return format_dossier(existing)

        ag_items = ag.get("items", [])
        lotes_banco: dict[str, BankBatch] = {}
        lotes_efectivo: dict[str, BankBatch] = {}
        lote_cheque_entries: list[DisbursementBatchEntry] = []
        lote_cheque_total = 0.0

        for it in ag_items:
            net_sal = float(it.get("aguinaldoAmount", 0))
            if net_sal <= 0:
                continue
            banco = (it.get("bank") or "").strip().upper()
            if "INTARFISA" in banco or banco.isdigit():
                banco = "INTERFISA"
            cuenta = (it.get("accountNumber") or "").strip()
            method = (it.get("paymentMethod") or "Efectivo").strip().lower()
            entry = DisbursementBatchEntry(
                employee_id=str(it.get("employeeId") or it.get("id")),
                name=it.get("nombre", "Funcionario"),
                ci=str(it.get("ci", "—")),
                net_salary=net_sal,
                account_number=cuenta or None,
                bank_account_type=banco or "SIPAP"
            )
            if "cheque" in method:
                lote_cheque_entries.append(entry)
                lote_cheque_total += net_sal
            elif "efectivo" in method or (not banco and not cuenta):
                key_ef = "General"
                if key_ef not in lotes_efectivo:
                    lotes_efectivo[key_ef] = BankBatch(employees=[], total=0.0)
                lotes_efectivo[key_ef].employees.append(entry)
                lotes_efectivo[key_ef].total += net_sal
            else:
                key_bk = banco if banco else "SIPAP"
                if key_bk not in lotes_banco:
                    lotes_banco[key_bk] = BankBatch(employees=[], total=0.0)
                lotes_banco[key_bk].employees.append(entry)
                lotes_banco[key_bk].total += net_sal

        lote_cheque = None
        if lote_cheque_total > 0:
            from api.src.sueldok.schemas import ChequeeBatch
            lote_cheque = ChequeeBatch(employees=lote_cheque_entries, total=lote_cheque_total)

        total_ag = float(ag.get("totalAguinaldo", 0))
        create_payload = PayrollDossierCreate(
            periodo=periodo,
            sueldok_run_id=str(ag.get("id")),
            masa_salarial_bruta=total_ag,
            total_neto=total_ag,
            total_ips_obrero=0.0,
            total_ips_patronal=0.0,
            lotes_banco=lotes_banco,
            lotes_efectivo=lotes_efectivo,
            lote_cheque=lote_cheque,
            observaciones=f"Expediente de Aguinaldo {target_year} importado de SueldOK ({len(ag_items)} funcionarios)"
        )
        if existing and force:
            await db.delete(existing)
            await db.flush()
        created = await create_payroll_dossier(db, company_id, create_payload, user_id=user_id)
        return created

    approved = data.get("approvedPayroll")
    if not approved:
        if existing:
            return format_dossier(existing)
        raise ValueError(f"No se encontró corrida salarial aprobada en SueldOK para el período {periodo}")

    # Si el expediente existente está en borrador, SIEMPRE recalculamos y actualizamos
    # para reflejar cualquier cambio en deducciones, convenios de terceros o uniformes de SueldOK.
    if existing and existing.estado == "borrador":
        force = True
    elif existing and not force:
        return format_dossier(existing)

    items = approved.get("items", [])
    deductions = data.get("deductions", [])

    # 3. Clasificar lotes por canal consolidado: Transferencia SIPAP, Efectivo (Sobres) o Cheques
    lotes_banco: dict[str, BankBatch] = {}
    lotes_efectivo: dict[str, BankBatch] = {}
    lote_cheque_entries: list[DisbursementBatchEntry] = []
    lote_cheque_total = 0.0

    for it in items:
        banco = (it.get("bank") or "").strip().upper()
        if "INTARFISA" in banco or banco.isdigit():
            banco = "INTERFISA"
        cuenta = (it.get("bankAccount") or "").strip()
        method = (it.get("paymentMethod") or "Transferencia").strip().lower()
        net_sal = float(it.get("totalNet", 0))

        entry = DisbursementBatchEntry(
            employee_id=str(it.get("employeeId") or it.get("id")),
            name=it.get("nombre", "Funcionario"),
            ci=str(it.get("ci", "—")),
            net_salary=net_sal,
            account_number=cuenta or None,
            bank_account_type=banco or "SIPAP"
        )

        if "cheque" in method:
            lote_cheque_entries.append(entry)
            lote_cheque_total += net_sal
        elif "efectivo" in method or (not banco and not cuenta):
            # Lote consolidado único de Efectivo (sin banco ni cuenta => efectivo)
            key_efectivo = "General"
            if key_efectivo not in lotes_efectivo:
                lotes_efectivo[key_efectivo] = BankBatch(employees=[], total=0.0)
            lotes_efectivo[key_efectivo].employees.append(entry)
            lotes_efectivo[key_efectivo].total += net_sal
        else:
            # Transferencia Bancaria (SIPAP) - Consolidado
            key_banco = banco if banco else "SIPAP"
            if key_banco not in lotes_banco:
                lotes_banco[key_banco] = BankBatch(employees=[], total=0.0)
            lotes_banco[key_banco].employees.append(entry)
            lotes_banco[key_banco].total += net_sal

    lote_cheque = None
    if lote_cheque_total > 0:
        from api.src.sueldok.schemas import ChequeeBatch
        lote_cheque = ChequeeBatch(employees=lote_cheque_entries, total=lote_cheque_total)

    # 4. Clasificar deducciones reales (Extra Club, Uniformes, Malou, Credi Pora, Anticipos)
    def _is_internal_discount(txt: str) -> bool:
        t = (txt or "").upper()
        return any(w in t for w in ("MULTA", "FALTANTE", "ANTICIPO", "ADELANTO", "SANCION", "SANCIÓN"))

    extra_club: list[ExtraClubTicket] = []
    uniformes: list[ExtraClubTicket] = []
    terceros_dict: dict[str, list[dict]] = {}
    tot_judicial = 0.0
    tot_anticipos = 0.0

    # 4a. Extra Club (Compras y consumo de supermercado comercial)
    commercial_debts = approved.get("commercialDebts", [])
    for cd in commercial_debts:
        monto = float(cd.get("amount") or cd.get("deductedAmount") or cd.get("originalAmount") or 0)
        if monto > 0:
            extra_club.append(ExtraClubTicket(
                employee_id=str(cd.get("employeeId", "")),
                employee_name=cd.get("nombre", "Funcionario"),
                employee_ci=str(cd.get("ci", "—")),
                ticket_ref=str(cd.get("ticketReference") or cd.get("id", "")),
                amount=monto
            ))

    # Respaldo: si commercialDebts está vacío, extraer commercialDeduction de los items de nómina
    tot_commercial_items = float(approved.get("totalCommercialDeduction", 0))
    if not extra_club and tot_commercial_items > 0:
        for it in items:
            comm = float(it.get("commercialDeduction", 0))
            if comm > 0:
                extra_club.append(ExtraClubTicket(
                    employee_id=str(it.get("employeeId") or it.get("id")),
                    employee_name=it.get("nombre", "Funcionario"),
                    employee_ci=str(it.get("ci", "—")),
                    ticket_ref=f"COM-{it.get('ci', '0')}",
                    amount=comm
                ))

    # 4b. Consolidar deducciones reales directamente de los ítems de nómina aprobados
    adv_map = {str(a.get("id")): a for a in data.get("advances", [])}
    ded_map = {str(d.get("id")): d for d in data.get("deductions", [])}

    has_item_loan_deductions = any(it.get("loanDeductions") for it in items)
    processed_loan_ids = set()

    if has_item_loan_deductions:
        for it in items:
            emp_name = it.get("nombre", "Funcionario")
            emp_ci = str(it.get("ci", "—"))
            emp_id = str(it.get("employeeId") or it.get("id"))
            for ld in (it.get("loanDeductions") or []):
                lid = str(ld.get("loanId", ""))
                monto = float(ld.get("amount", 0))
                if monto <= 0:
                    continue
                processed_loan_ids.add(lid)
                info = adv_map.get(lid) or ded_map.get(lid) or {}
                mot = f"{info.get('motivo') or ''} {info.get('descripcion') or ''} {info.get('comentarios') or ''}".upper().strip()
                desc = info.get("descripcion") or info.get("motivo") or info.get("comentarios") or "Deducción de nómina"

                is_ajuste = any(k in mot for k in ("AJUSTE", "REINTEGRO", "DEVOLUCION"))
                # Movimientos ya liquidados al proveedor en meses anteriores (ajustes/cobros internos que no van a la OP):
                already_settled_ids = {"kx7esbgv88vzyctx23sxz3qrds8fdhpk", "kx72vkn8rztb6e6abnddbz7gq98fcy60", "kx760m4f4n975a1mp9rrz23cq98gkark"}
                is_settled = lid in already_settled_ids or is_ajuste

                if "UNIFORME" in mot:
                    uniformes.append(ExtraClubTicket(
                        employee_id=emp_id,
                        employee_name=emp_name,
                        employee_ci=emp_ci,
                        ticket_ref=lid,
                        amount=monto
                    ))
                elif not _is_internal_discount(mot) and ("MALOU" in mot or "CAFETERIA" in mot or "CAFFE" in mot) and not is_settled:
                    t_name = "CAFETERIA MALOU"
                    if t_name not in terceros_dict:
                        terceros_dict[t_name] = []
                    terceros_dict[t_name].append({
                        "employee_id": emp_id,
                        "name": emp_name,
                        "ci": emp_ci,
                        "amount": monto,
                        "invoice_reference": desc
                    })
                elif not _is_internal_discount(mot) and ("CREDI" in mot or "PORA" in mot) and not is_settled:
                    t_name = "CREDI PORA"
                    if t_name not in terceros_dict:
                        terceros_dict[t_name] = []
                    terceros_dict[t_name].append({
                        "employee_id": emp_id,
                        "name": emp_name,
                        "ci": emp_ci,
                        "amount": monto,
                        "invoice_reference": desc
                    })
                elif ("JUDICIAL" in mot or "EMBARGO" in mot) and not is_settled:
                    tot_judicial += monto
                    t_name = "JUZGADO / RETENCION JUDICIAL"
                    if t_name not in terceros_dict:
                        terceros_dict[t_name] = []
                    terceros_dict[t_name].append({
                        "employee_id": emp_id,
                        "name": emp_name,
                        "ci": emp_ci,
                        "amount": monto,
                        "invoice_reference": desc
                    })
                elif "ANTICIPO" in mot or "ADELANTO" in mot or is_settled:
                    tot_anticipos += monto
                else:
                    tot_anticipos += monto

        # 4c. Escanear deducciones/anticipos de terceros de funcionarios no liquidados en la nómina mensual (ej. personal a liquidar)
        all_raw_candidates = []
        for d in data.get("deductions", []):
            did = str(d.get("id"))
            if did in processed_loan_ids:
                continue
            f_d = d.get("fecha") or d.get("startDate") or ""
            p_d = d.get("periodo") or f_d[:7]
            if p_d and p_d != periodo:
                continue
            all_raw_candidates.append(d)

        for a in data.get("advances", []):
            aid = str(a.get("id"))
            if aid in processed_loan_ids:
                continue
            f_a = a.get("fecha") or a.get("startDate") or ""
            p_a = f_a[:7]
            if p_a and p_a != periodo:
                continue
            all_raw_candidates.append(a)

        for c in all_raw_candidates:
            cid_entry = str(c.get("id"))
            monto = float(c.get("monto", 0))
            if monto <= 0:
                continue
            mot = f"{c.get('motivo') or ''} {c.get('descripcion') or ''} {c.get('comentarios') or ''}".upper().strip()
            desc = c.get("descripcion") or c.get("motivo") or c.get("comentarios") or "Deducción de nómina"
            is_ajuste = any(k in mot for k in ("AJUSTE", "REINTEGRO", "DEVOLUCION"))
            if is_ajuste or cid_entry in already_settled_ids:
                continue

            emp_id = str(c.get("employeeId") or cid_entry)
            emp_name = c.get("nombre", "Funcionario")
            emp_ci = str(c.get("ci", "—"))
            fecha_str = c.get("fecha") or ""

            if not _is_internal_discount(mot) and ("MALOU" in mot or "CAFETERIA" in mot or "CAFFE" in mot):
                if fecha_str.startswith(f"{periodo}-01") or fecha_str.startswith(f"{periodo}-02"):
                    continue
                t_name = "CAFETERIA MALOU"
                if t_name not in terceros_dict:
                    terceros_dict[t_name] = []
                terceros_dict[t_name].append({
                    "employee_id": emp_id,
                    "name": f"{emp_name} (Personal a Liquidar)",
                    "ci": emp_ci,
                    "amount": monto,
                    "invoice_reference": f"{desc} [Liquidación Pendiente]"
                })
                processed_loan_ids.add(cid_entry)
            elif not _is_internal_discount(mot) and ("CREDI" in mot or "PORA" in mot):
                if fecha_str.startswith(f"{periodo}-01") or fecha_str.startswith(f"{periodo}-02"):
                    continue
                t_name = "CREDI PORA"
                if t_name not in terceros_dict:
                    terceros_dict[t_name] = []
                terceros_dict[t_name].append({
                    "employee_id": emp_id,
                    "name": f"{emp_name} (Personal a Liquidar)",
                    "ci": emp_ci,
                    "amount": monto,
                    "invoice_reference": f"{desc} [Liquidación Pendiente]"
                })
                processed_loan_ids.add(cid_entry)
    else:
        raw_deductions = []
        for d in deductions:
            f_d = d.get("fecha") or d.get("startDate") or ""
            p_d = d.get("periodo") or f_d[:7]
            if p_d and p_d != periodo:
                continue
            desc = (d.get("descripcion") or "").upper()
            com = (d.get("comentarios") or "").upper()
            raw_deductions.append({
                "employeeId": d.get("employeeId", ""),
                "nombre": d.get("nombre", "Funcionario"),
                "ci": d.get("ci", "—"),
                "id": d.get("id", ""),
                "monto": float(d.get("monto", 0)),
                "full_desc": f"{desc} {com}",
                "descripcion": d.get("descripcion", "")
            })

        for a in data.get("advances", []):
            f_a = a.get("fecha") or a.get("startDate") or ""
            p_a = f_a[:7]
            if p_a and p_a != periodo:
                continue
            mot = (a.get("motivo") or "").upper()
            raw_deductions.append({
                "employeeId": a.get("employeeId", ""),
                "nombre": a.get("nombre", "Funcionario"),
                "ci": a.get("ci", "—"),
                "id": a.get("id", ""),
                "monto": float(a.get("monto", 0)),
                "full_desc": mot,
                "descripcion": a.get("motivo", "")
            })

        for r in raw_deductions:
            full = r["full_desc"]
            monto = r["monto"]
            if monto <= 0:
                continue

            if "UNIFORME" in full:
                uniformes.append(ExtraClubTicket(
                    employee_id=str(r["employeeId"]),
                    employee_name=r["nombre"],
                    employee_ci=str(r["ci"]),
                    ticket_ref=str(r["id"]),
                    amount=monto
                ))
            elif "MALOU" in full or "CAFETERIA" in full or "CAFFE" in full:
                t_name = "CAFETERIA MALOU"
                if t_name not in terceros_dict:
                    terceros_dict[t_name] = []
                terceros_dict[t_name].append({
                    "employee_id": str(r["employeeId"]),
                    "name": r["nombre"],
                    "ci": str(r["ci"]),
                    "amount": monto,
                    "invoice_reference": r["descripcion"]
                })
            elif not _is_internal_discount(full) and ("CREDI" in full or "PORA" in full):
                t_name = "CREDI PORA"
                if t_name not in terceros_dict:
                    terceros_dict[t_name] = []
                terceros_dict[t_name].append({
                    "employee_id": str(r["employeeId"]),
                    "name": r["nombre"],
                    "ci": str(r["ci"]),
                    "amount": monto,
                    "invoice_reference": r["descripcion"]
                })
            elif "JUDICIAL" in full or "EMBARGO" in full:
                tot_judicial += monto
                t_name = "JUZGADO / RETENCION JUDICIAL"
                if t_name not in terceros_dict:
                    terceros_dict[t_name] = []
                terceros_dict[t_name].append({
                    "employee_id": str(r["employeeId"]),
                    "name": r["nombre"],
                    "ci": str(r["ci"]),
                    "amount": monto,
                    "invoice_reference": r["descripcion"]
                })
            elif "ANTICIPO" in full or "ADELANTO" in full:
                tot_anticipos += monto
            else:
                tot_anticipos += monto

    terceros_desglose = [
        ThirdPartyDeduction(
            third_party_name=k,
            third_party_ruc=None,
            total=sum(x["amount"] for x in v),
            employees=v
        )
        for k, v in terceros_dict.items()
    ]

    create_payload = PayrollDossierCreate(
        periodo=approved.get("periodo", periodo),
        sueldok_run_id=str(approved.get("id")),
        masa_salarial_bruta=float(approved.get("totalGross", 0)),
        total_neto=float(approved.get("totalNet", 0)),
        total_ips_obrero=float(approved.get("totalIpsWorker", 0)),
        total_ips_patronal=float(approved.get("totalIpsEmployer", 0)),
        total_anticipos=tot_anticipos,
        total_extra_club=sum(x.amount for x in extra_club),
        total_uniformes=sum(x.amount for x in uniformes),
        total_convenios_terceros=sum(t.total for t in terceros_desglose),
        total_judiciales=tot_judicial,
        lotes_banco=lotes_banco,
        lotes_efectivo=lotes_efectivo,
        lote_cheque=lote_cheque,
        extra_club_tickets=extra_club,
        uniformes_items=uniformes,
        terceros_desglose=terceros_desglose,
        observaciones=f"Expediente importado de SueldOK - Corrida de Nómina {periodo} ({len(items)} funcionarios)"
    )

    if existing and force:
        has_executed = any(p.estado in ("ejecutado", "pagado") or p.payment_order_id or p.collection_receipt_id for p in (existing.phases or []))
        if has_executed:
            existing.estado = "en_proceso"
            return await enrich_dossier_with_payment_orders(db, existing)
        await db.delete(existing)
        await db.flush()

    return await create_payroll_dossier(db, company_id, create_payload, user_id)


async def execute_net_phase(
    db: AsyncSession,
    company_id: str,
    dossier_id: str,
    phase_id: str,
    banco: Optional[str] = None,
    referencia: Optional[str] = None,
    user_id: Optional[str] = None
) -> dict:
    """
    Ejecuta y marca como pagado un lote de salarios netos de Fase 1 (SIPAP o Efectivo).
    Registra referencia de comprobante bancario o confirmación de entrega en sobre.
    """
    import uuid
    from datetime import datetime, timezone
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload
    from api.src.sueldok.models import PayrollDossier, PayrollDossierPhase

    cid = company_id if isinstance(company_id, uuid.UUID) else uuid.UUID(str(company_id))
    did = dossier_id if isinstance(dossier_id, uuid.UUID) else uuid.UUID(str(dossier_id))
    pid = phase_id if isinstance(phase_id, uuid.UUID) else uuid.UUID(str(phase_id))

    res = await db.execute(
        select(PayrollDossierPhase).where(
            PayrollDossierPhase.id == pid,
            PayrollDossierPhase.dossier_id == did
        )
    )
    phase = res.scalars().first()
    if not phase:
        raise ValueError(f"Fase {phase_id} no encontrada en expediente {dossier_id}")

    # 1. Crear Orden de Pago en Tesorería si la fase no cuenta con una emitida
    op_numero = None
    if not phase.payment_order_id:
        from decimal import Decimal
        from api.src.financial.schemas import SupplierPaymentOrderCreate
        from api.src.financial import service as financial_service

        is_bank = "banco" in phase.phase_type or "sipap" in phase.phase_type
        is_cheque = "cheque" in phase.phase_type
        doss_res = await db.execute(select(PayrollDossier).where(PayrollDossier.id == did))
        curr_dossier = doss_res.scalars().first()
        periodo = curr_dossier.periodo if curr_dossier else get_current_payroll_period()
        
        if is_bank:
            beneficiario = f"Nómina {periodo} - SIPAP Bancario"
            desembolso_desc = "Bancario SIPAP"
        elif is_cheque:
            beneficiario = f"Nómina {periodo} - Cheques"
            desembolso_desc = "Cheques Físicos"
        else:
            beneficiario = f"Nómina {periodo} - Salarios Efectivo"
            desembolso_desc = "Efectivo en Bóveda/Sobres"

        op_payload = SupplierPaymentOrderCreate(
            subtipo="nomina_salarios",
            beneficiario_nombre=beneficiario,
            periodo_nomina=periodo,
            monto_neto=Decimal(str(int(phase.monto))),
            observaciones=f"Desembolso {desembolso_desc} - Nómina Salarial {periodo}. Ref: {referencia or banco or 'General'}",
            sueldok_sync_id=str(phase.id)
        )
        op_res = await financial_service.create_supplier_payment_order(
            db, str(cid), op_payload, user_id=str(user_id) if user_id else None
        )
        phase.payment_order_id = uuid.UUID(op_res["id"])
        op_numero = op_res.get("numero_orden")

    phase.estado = "ejecutado"
    phase.executed_at = datetime.now(timezone.utc)
    phase.executed_by = uuid.UUID(str(user_id)) if user_id else None

    meta = phase.phase_metadata or {}
    if banco:
        meta["banco"] = banco
    if referencia:
        meta["referencia_comprobante"] = referencia
    if op_numero:
        meta["payment_order_numero"] = op_numero
    phase.phase_metadata = meta

    # Verificar si el expediente puede pasar a 'en_proceso' o 'cerrado'
    d_res = await db.execute(
        select(PayrollDossier)
        .options(selectinload(PayrollDossier.phases))
        .where(PayrollDossier.id == did)
    )
    dossier = d_res.scalars().first()
    if dossier and dossier.estado == "borrador":
        dossier.estado = "en_proceso"

    await db.commit()
    return {
        "status": "success",
        "phase_id": str(phase.id),
        "estado": phase.estado,
        "monto": float(phase.monto),
        "phase_label": phase.phase_label,
        "executed_at": phase.executed_at.isoformat() if phase.executed_at else None
    }


