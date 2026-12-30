"""SueldOK integration service — sin datos inventados, sin éxitos falsos (Etapa 3.2: 10-07..10-14, 10-21)."""

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

import httpx
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.common.money import gs
from api.src.config import settings
from api.src.employee_accounts.service import add_months, date_to_ym, get_employee, hoy_py, _ensure_open_period, _VIGENTE
from api.src.integrated_finance import libro
from api.src.integrated_finance.auto_posting import PostingEngine, lineas_cierre_sueldos, post_payroll_closing_entry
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


async def get_sync_config(db: AsyncSession, company_id: str) -> dict | None:
    result = await db.execute(
        text("SELECT * FROM sueldok_sync_config WHERE company_id = :company_id LIMIT 1"),
        {"company_id": company_id},
    )
    row = result.mappings().first()
    return dict(row) if row else None


async def create_sync_config(db: AsyncSession, company_id: str, data: dict) -> dict:
    await db.execute(
        text("""
            INSERT INTO sueldok_sync_config (company_id, enabled, auto_sync, api_url, api_key, created_at, updated_at)
            VALUES (:company_id, true, :auto_sync, :api_url, :api_key, NOW(), NOW())
        """),
        {
            "company_id": company_id,
            "auto_sync": data.get("auto_sync", False),
            "api_url": data.get("url_base") or data.get("api_url") or "",
            "api_key": data.get("api_key"),
        },
    )
    await db.flush()
    return await get_sync_config(db, company_id)


async def update_sync_config(db: AsyncSession, company_id: str, data: dict) -> dict | None:
    existing = await get_sync_config(db, company_id)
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
            {**updates, "company_id": company_id},
        )
        await db.flush()
    return await get_sync_config(db, company_id)


async def sync_payroll_data(db: AsyncSession, config: dict | None, payload: dict, endpoint_path: str = "/api/v1/payroll/sync") -> dict:
    """Envía payload real a SueldOK. Ante falta de config, timeout o error HTTP devuelve 'pendiente' (nunca 'success'/'confirmado')."""
    if not config or not config.get("enabled"):
        return {"status": "pendiente", "synced": False, "message": "SueldOK no configurado para esta empresa"}
    base_url = (config.get("api_url") or config.get("url_base") or "").strip()
    if not base_url:
        return {"status": "pendiente", "synced": False, "message": "URL de SueldOK no configurada"}
    try:
        import httpx
        url = f"{base_url.rstrip('/')}{endpoint_path}"
        headers = {"Content-Type": "application/json"}
        if config.get("api_key"):
            headers["Authorization"] = f"Bearer {config['api_key']}"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(url, json=payload, headers=headers)
            if 200 <= resp.status_code < 300:
                return {"status": "success", "synced": True, "http_status": resp.status_code, "response": resp.json()}
            return {
                "status": "pendiente",
                "synced": False,
                "http_status": resp.status_code,
                "message": f"SueldOK respondió HTTP {resp.status_code}",
            }
    except Exception as e:
        return {"status": "pendiente", "synced": False, "message": f"Error de conexión con SueldOK: {e}"}


async def sync_sales_to_payroll(db: AsyncSession, config: dict, company_id: str, periodo: str) -> dict:
    raise HTTPException(
        status_code=501,
        detail="Envío automático de comisiones a SueldOK requiere aprobación previa del dueño (ver Etapa 3.4).",
    )


async def sync_cash_shortage_deduction(
    db: AsyncSession,
    company_id: str,
    deduction_data: dict,
) -> dict:
    """Envía novedad formal de descuento salarial por faltante de arqueo a SueldOK.
    Si no está configurado o SueldOK falla, devuelve estado 'pendiente', nunca 'success'/'confirmado'."""
    config = await get_sync_config(db, company_id)
    payload = {
        "evento": "DESCUENTO_FALTANTE_CAJA",
        "company_id": company_id,
        "user_id": deduction_data.get("user_id"),
        "cajero_nombre": deduction_data.get("cajero_nombre"),
        "monto_total_gs": deduction_data.get("monto_faltante_gs"),
        "cuotas": deduction_data.get("cuotas", 1),
        "monto_cuota_gs": deduction_data.get("monto_cuota_gs"),
        "cuotas_plan": deduction_data.get("cuotas_plan"),
        "periodo_nomina": deduction_data.get("periodo_nomina"),
        "session_id": deduction_data.get("session_id"),
        "caja_nombre": deduction_data.get("caja_nombre"),
        "observaciones": deduction_data.get("observaciones"),
        "aprobado_por": deduction_data.get("aprobado_por"),
        "fecha_aprobacion": datetime.now(timezone.utc).isoformat(),
    }
    res = await sync_payroll_data(db, config, payload)
    res["payload"] = payload
    return res


async def sync_salary_advance_deduction(
    db: AsyncSession,
    company_id: str,
    advance_data: dict,
) -> dict:
    """Envía novedad formal de descuento de anticipo salarial hacia SueldOK."""
    config = await get_sync_config(db, company_id)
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
    res = await sync_payroll_data(db, config, payload)
    res["payload"] = payload
    return res


DE_SUELDOK = "SUELDOK-"  # referencia de un anticipo que aprobó SueldOK: lo descuenta solo


class SueldokNoResponde(ValueError):
    pass


async def _llamar_sueldok(metodo: str, ruta: str, **kw) -> dict:
    """La clave del servidor identifica a la empresa en SueldOK."""
    clave = (settings.sueldok_api_key or "").strip()
    if not clave:
        raise SueldokNoResponde("SueldOK no está configurado en el servidor")
    try:
        async with httpx.AsyncClient(timeout=45) as c:
            resp = await c.request(metodo, settings.sueldok_base_url.rstrip("/") + ruta, headers={"Authorization": f"Bearer {clave}"}, **kw)
        if resp.status_code != 200:
            raise SueldokNoResponde(f"SueldOK respondió HTTP {resp.status_code}")
        return resp.json()
    except (httpx.HTTPError, json.JSONDecodeError) as e:
        raise SueldokNoResponde(f"SueldOK no responde ({type(e).__name__})")


def _solo_digitos(ci) -> str:
    return "".join(c for c in str(ci or "") if c.isdigit()).lstrip("0")


_CONCEPTOS = (("anticipos_gs", "Anticipos"), ("cuotas_gs", "Cuotas"), ("consumos_gs", "Consumos"), ("terceros_gs", "Terceros"),
              ("saldo_negativo_anterior_gs", "Saldo anterior"), ("faltantes_gs", "Faltantes"))


def descuento_neto(n: dict) -> int:
    return sum(n[k] for k, _ in _CONCEPTOS) - n["sobrantes_gs"]


def _deuda(n: dict, periodo_ym: str, fecha: date) -> dict:
    """Un renglón por persona y mes: reenviar con la misma referencia corrige el importe, no lo suma."""
    partes = [f"{t} {n[k]:,}".replace(",", ".") for k, t in (*_CONCEPTOS, ("sobrantes_gs", "Sobrantes a favor")) if n.get(k)]
    return {"ci": n["cedula"], "originStore": "Cuenta del personal", "ticketReference": f"IM-{periodo_ym}-{n['employee_codigo']}",
            "description": "; ".join(partes) or "Sin descuentos", "amount": max(0, n["descuento_gs"]), "purchaseDate": fecha.isoformat(), "payrollPeriod": periodo_ym}


async def send_period_novedades(
    db: AsyncSession,
    company_id: str,
    periodo_ym: str,
    dry_run: bool = False,
) -> dict:
    """Reglas 10-08, 10-11, 10-21: agrega novedades activas por cédula y las envía a SueldOK.
    Si SueldOK no está configurado o no responde 2xx, queda en estado 'pendiente', nunca 'confirmado'.
    """
    period = (await db.execute(
        text("SELECT id, estado, fecha_inicio, fecha_fin FROM payroll_periods WHERE company_id = :cid AND periodo_ym = :ym"),
        {"cid": company_id, "ym": periodo_ym},
    )).first()
    if not period:
        raise ValueError(f"Período de nómina {periodo_ym} no existe.")
    if period.estado == "cerrado":
        raise ValueError(f"Período {periodo_ym} ya está cerrado y no puede reenviarse.")

    origen = f"COALESCE(referencia, '') LIKE '{DE_SUELDOK}%'"
    movs = (await db.execute(
        text(f"""
            SELECT
                COALESCE(NULLIF(trim(cedula), ''), COALESCE(employee_codigo, 'SIN_ID')) AS emp_key,
                MAX(COALESCE(NULLIF(trim(cedula), ''), '')) AS cedula,
                MAX(COALESCE(employee_codigo, '')) AS employee_codigo,
                MAX(COALESCE(employee_nombre, '')) AS employee_nombre,
                COALESCE(SUM(CASE WHEN tipo='anticipo' AND signo='debito' AND NOT {origen} AND COALESCE(cuota_total, 1) <= 1 THEN monto ELSE 0 END), 0) AS anticipos_gs,
                COALESCE(SUM(CASE WHEN tipo='anticipo' AND signo='debito' AND NOT {origen} AND COALESCE(cuota_total, 1) > 1 THEN monto ELSE 0 END), 0) AS cuotas_gs,
                COALESCE(SUM(CASE WHEN tipo='consumo' AND signo='debito' THEN monto ELSE 0 END), 0) AS consumos_gs,
                COALESCE(SUM(CASE WHEN tipo='tercero' AND signo='debito' AND NOT {origen} THEN monto ELSE 0 END), 0) AS terceros_gs,
                COALESCE(SUM(CASE WHEN tipo='faltante' AND signo='debito' THEN monto ELSE 0 END), 0) AS faltantes_gs,
                COALESCE(SUM(CASE WHEN tipo='sobrante' AND signo='credito' THEN monto ELSE 0 END), 0) AS sobrantes_gs,
                COALESCE(SUM(CASE WHEN tipo='saldo_negativo_anterior' AND signo='debito' THEN monto ELSE 0 END), 0) AS saldo_negativo_anterior_gs,
                COALESCE(SUM(CASE WHEN {origen} AND signo='debito' THEN monto ELSE 0 END), 0) AS origen_sueldok_gs
            FROM employee_account_movements
            WHERE company_id = :cid
              AND periodo_ym = :ym
              AND {_VIGENTE}
              AND cerrado = false
            GROUP BY 1
            ORDER BY 1
        """),
        {"cid": company_id, "ym": periodo_ym},
    )).mappings().all()

    novedades = []
    for r in movs:
        novedades.append({
            "cedula": r["cedula"],
            "employee_codigo": r["employee_codigo"],
            "employee_nombre": r["employee_nombre"],
            "anticipos_gs": int(r["anticipos_gs"] or 0),
            "cuotas_gs": int(r["cuotas_gs"] or 0),
            "consumos_gs": int(r["consumos_gs"] or 0),
            "terceros_gs": int(r["terceros_gs"] or 0),
            "faltantes_gs": int(r["faltantes_gs"] or 0),
            "sobrantes_gs": int(r["sobrantes_gs"] or 0),
            "saldo_negativo_anterior_gs": int(r["saldo_negativo_anterior_gs"] or 0),
            "origen_sueldok_gs": int(r.get("origen_sueldok_gs") or 0),
        })

    batch_id = f"IM-{company_id[:8]}-{periodo_ym}"
    # a quien ya se le envió algo y ahora no debe nada hay que ponerlo en cero
    ya_enviados = {r[0]: (r[1], r[2]) for r in (await db.execute(
        text("""SELECT employee_codigo, max(COALESCE(cedula, '')), max(COALESCE(employee_nombre, '')) FROM employee_account_movements
                WHERE company_id = :cid AND periodo_ym = :ym AND sueldok_synced GROUP BY 1"""),
        {"cid": company_id, "ym": periodo_ym},
    )).all()}
    for n in novedades:
        n["descuento_gs"] = descuento_neto(n)
    presentes = {n["employee_codigo"] for n in novedades}
    a_enviar = [n for n in novedades if n["descuento_gs"] > 0 or n["employee_codigo"] in ya_enviados]
    a_enviar += [{"employee_codigo": c, "cedula": ci, "employee_nombre": nom, "descuento_gs": 0} for c, (ci, nom) in ya_enviados.items() if c not in presentes]
    deudas = [_deuda(n, periodo_ym, period.fecha_fin) for n in a_enviar]
    # SueldOK no tiene cómo recibir un importe a favor: se carga ahí como bonificación
    a_favor = [{"employee_codigo": n["employee_codigo"], "employee_nombre": n["employee_nombre"], "monto": -n["descuento_gs"]} for n in novedades if n["descuento_gs"] < 0]
    res = {
        "status": "pendiente",
        "synced": False,
        "batch_id": batch_id,
        "periodo_ym": periodo_ym,
        "employees_count": len(novedades),
        "total_descuento_gs": sum(d["amount"] for d in deudas),
        "a_favor": a_favor,
        "sin_encontrar": [],
        "payload": {"batch_id": batch_id, "periodo_ym": periodo_ym, "novedades": novedades, "debts": deudas},
    }
    if dry_run:
        return {**res, "dry_run": True}

    faltan, error = [], None
    if deudas:
        try:
            r = await _llamar_sueldok("POST", "/http/api/financial/sync-commercial-debts", json={"debts": deudas})
            sin_ci = {x["ticketReference"] for x in r.get("unmatchedCi") or []}
            faltan = [n for n, d in zip(a_enviar, deudas) if d["ticketReference"] in sin_ci]
            ya_descontadas = len(deudas) - int(r.get("inserted") or 0) - int(r.get("updated") or 0) - len(sin_ci)
            if ya_descontadas:
                error = f"SueldOK ya liquidó {ya_descontadas} de estos descuentos y no los modificó"
            elif faltan:
                error = f"{len(faltan)} funcionarios no están cargados en SueldOK"
        except SueldokNoResponde as e:
            faltan, error = a_enviar, str(e)

    now_utc = datetime.now(timezone.utc)
    await db.execute(
        text("""
            UPDATE employee_account_movements
            SET sueldok_sync_status = CASE WHEN employee_codigo = ANY(:faltan) THEN 'pendiente' ELSE 'enviado' END,
                sueldok_synced = NOT (employee_codigo = ANY(:faltan)),
                sueldok_error = CASE WHEN employee_codigo = ANY(:faltan) THEN :err END,
                sueldok_sync_id = :bid, sueldok_synced_at = :now
            WHERE company_id = :cid AND periodo_ym = :ym AND anulado = false AND cerrado = false
              AND NOT (sueldok_synced AND employee_codigo = ANY(:faltan))
        """),
        {"faltan": [n["employee_codigo"] for n in faltan], "err": (error or "")[:500], "bid": batch_id, "now": now_utc, "cid": company_id, "ym": periodo_ym},
    )
    res["sin_encontrar"] = [{"employee_codigo": n["employee_codigo"], "employee_nombre": n["employee_nombre"], "cedula": n["cedula"], "monto": n["descuento_gs"]} for n in faltan]
    if error:
        return {**res, "message": error}
    await db.execute(
        text("""
            UPDATE payroll_periods
            SET estado = 'enviado_sueldok', sueldok_batch_id = :bid, sueldok_sent_at = :now
            WHERE id = :pid
        """),
        {"bid": batch_id, "now": now_utc, "pid": str(period.id)},
    )
    return {**res, "status": "enviado", "synced": True}


def _motivo(cuenta: int, retenido: int, judicial: int, otros: int) -> str:
    if retenido > 0 and judicial:
        return "Falta pagar la retención judicial: está en Pagos"
    if retenido > 0 and otros:
        return "Descuento a un tercero sin pagar: está en Pagos. Si no aparece, falta el nombre del tercero en SueldOK"
    if retenido > 0:
        return "Anticipo o préstamo de SueldOK que no se pagó desde InteliMarket"
    if retenido < 0:
        return "Se pagó desde InteliMarket y SueldOK no lo descontó"
    if cuenta:
        return "La cuenta cambió después del envío: volvé a enviar las novedades y recalculá la planilla"
    return "Falta la bonificación por su saldo a favor"


async def traer_planilla(db: AsyncSession, company_id: str, periodo_ym: str) -> dict:
    """Trae la planilla aprobada en SueldOK y propone el cierre. Las diferencias por persona impiden cerrar: hay que resolverlas antes."""
    planilla = (await _llamar_sueldok("GET", "/http/api/intelimarket/overview", params={"periodo": periodo_ym})).get("approvedPayroll")
    # si no tiene el mes pedido, SueldOK devuelve otro
    if not planilla or planilla.get("periodo") != periodo_ym or planilla.get("type", "monthly") != "monthly":
        raise ValueError(f"SueldOK todavía no tiene la planilla de {periodo_ym}")
    if planilla.get("status") not in ("approved", "paid"):
        raise ValueError(f"La planilla de {periodo_ym} está en borrador en SueldOK: falta aprobarla")

    nov = (await send_period_novedades(db, company_id, periodo_ym, dry_run=True))["payload"]["novedades"]
    nuestros = {_solo_digitos(n["cedula"]): n for n in nov}
    diferencias, negativos = [], []
    t = dict(sueldos_jornales=0, aporte_patronal=0, ips_total=0, sueldos_a_pagar=0)
    for it in planilla.get("items") or []:
        n = nuestros.pop(_solo_digitos(it.get("ci")), None)
        ent = lambda k: int(gs(it.get(k) or 0))
        debe = n["descuento_gs"] if n else 0
        a_favor = max(0, -debe)
        otros = ent("advances") + ent("loanDeduction") + ent("judicialDeduction") + ent("otherDeduction")
        origen = n.get("origen_sueldok_gs", 0) if n else 0
        if ent("commercialDeduction") != max(0, debe) or otros != origen or ent("bonus") < a_favor:
            diferencias.append({
                "nombre": it.get("nombre"), "cedula": it.get("ci"), "cuenta_personal": debe + origen,
                "sueldok": ent("commercialDeduction") + otros - (ent("bonus") if a_favor else 0),
                "motivo": _motivo(ent("commercialDeduction") - max(0, debe), otros - origen, ent("judicialDeduction"), ent("otherDeduction")),
            })
        neto = round(it.get("totalNet") or 0)
        t["sueldos_jornales"] += ent("totalGross") - ent("attendanceDeduction") - a_favor
        t["aporte_patronal"] += ent("ipsEmployer")
        t["ips_total"] += ent("ipsWorker") + ent("ipsEmployer")
        t["sueldos_a_pagar"] += max(0, neto)
        if neto < 0:
            if n:
                negativos.append({"employee_codigo": n["employee_codigo"], "employee_nombre": n["employee_nombre"], "monto": -neto})
            else:
                diferencias.append({"nombre": it.get("nombre"), "cedula": it.get("ci"), "cuenta_personal": 0, "sueldok": -neto})
    # deudores que no entraron en la planilla: su anticipo se perdería al cerrar
    diferencias += [{"nombre": n["employee_nombre"], "cedula": n["cedula"], "cuenta_personal": n["descuento_gs"] + n.get("origen_sueldok_gs", 0), "sueldok": None}
                    for n in nuestros.values() if n["descuento_gs"] or n.get("origen_sueldok_gs")]
    cierre = {**t, "saldos_negativos_total": sum(x["monto"] for x in negativos), "anticipos_descontados": sum(n["descuento_gs"] + n.get("origen_sueldok_gs", 0) for n in nov),
              # en diciembre no se provisiona: el pago del aguinaldo ajusta la diferencia
              "aguinaldo_provision": 0 if periodo_ym.endswith("-12") else int(gs(Decimal(t["sueldos_jornales"]) / 12)),
              "saldos_negativos_detalle": negativos}
    return {"periodo_ym": periodo_ym, "funcionarios": len(planilla.get("items") or []), "cierre": cierre, "diferencias": diferencias}


async def receive_period_closing(
    db: AsyncSession,
    company_id: str,
    periodo_ym: str,
    closing: dict,
    user_id: Optional[str] = None,
) -> dict:
    """Reglas 10-11, 10-12, 10-13, 10-14:
    - Bloquea si el período ya está cerrado si hoy < fecha_fin o si queda abierto un período anterior.
    - Valida balance del asiento (debe == haber) y que se descuente exactamente lo pendiente en la cuenta del personal:
      los movimientos se marcan cerrados, y uno que no se descontó se perdería.
    - Asienta en cuentas reales Casa Gonzalito (4222, 4227, 42227, 4224, 1131, 2141, 2142 + 42221/2147 aguinaldo).
    - Arrastra saldos negativos al mes siguiente como saldo_negativo_anterior (10-12).
    - Marca movimientos del período como cerrado=True.
    """
    period = (await db.execute(
        text("SELECT id, estado, fecha_inicio, fecha_fin FROM payroll_periods WHERE company_id = :cid AND periodo_ym = :ym"),
        {"cid": company_id, "ym": periodo_ym},
    )).first()
    if not period:
        raise ValueError(f"Período de nómina {periodo_ym} no existe.")
    if period.estado == "cerrado":
        raise ValueError(f"Período {periodo_ym} ya está cerrado.")
    if hoy_py() < period.fecha_fin:
        raise ValueError(
            f"No se puede cerrar el período {periodo_ym} antes de su fecha fin ({period.fecha_fin.isoformat()})."
        )

    anterior = (await db.execute(
        text("SELECT min(periodo_ym) FROM payroll_periods WHERE company_id = :cid AND periodo_ym < :ym AND estado <> 'cerrado'"),
        {"cid": company_id, "ym": periodo_ym},
    )).scalar()
    if anterior:
        raise ValueError(f"Primero hay que cerrar el período {anterior}.")

    sueldos_jornales = Decimal(str(gs(closing.get("sueldos_jornales", 0))))
    personal_superior = Decimal(str(gs(closing.get("personal_superior", 0))))
    comisiones = Decimal(str(gs(closing.get("comisiones", 0))))
    aporte_patronal = Decimal(str(gs(closing.get("aporte_patronal", 0))))
    saldos_neg_total = Decimal(str(gs(closing.get("saldos_negativos_total", 0))))
    ips_total = Decimal(str(gs(closing.get("ips_total", 0))))
    anticipos_desc = Decimal(str(gs(closing.get("anticipos_descontados", 0))))
    sueldos_a_pagar = Decimal(str(gs(closing.get("sueldos_a_pagar", 0))))
    aguinaldo_prov = Decimal(str(gs(closing.get("aguinaldo_provision", 0))))

    tot_debe = sueldos_jornales + personal_superior + comisiones + aporte_patronal + saldos_neg_total + aguinaldo_prov
    tot_haber = ips_total + anticipos_desc + sueldos_a_pagar + aguinaldo_prov
    if tot_debe != tot_haber:
        raise ValueError(f"El asiento de cierre no balancea: debe={int(tot_debe)} vs haber={int(tot_haber)}.")

    pendiente = int((await db.execute(
        text(f"""
            SELECT COALESCE(SUM(CASE WHEN signo = 'debito' THEN monto ELSE -monto END), 0) FROM employee_account_movements
            WHERE company_id = :cid AND periodo_ym = :ym AND {_VIGENTE} AND cerrado = false
              AND tipo NOT IN ('sueldo', 'bonificacion', 'ips', 'saldo_cobrar', 'descuento_sueldo')
        """),
        {"cid": company_id, "ym": periodo_ym},
    )).scalar() or 0)
    if int(anticipos_desc) != pendiente:
        raise ValueError(
            f"Los anticipos descontados ({int(anticipos_desc)}) no coinciden con lo pendiente en la cuenta del personal ({pendiente}). "
            "Volvé a enviar las novedades del mes."
        )
    neg_det = [n for n in closing.get("saldos_negativos_detalle") or [] if int(gs(n.get("monto", 0))) > 0]
    if sum(int(gs(n["monto"])) for n in neg_det) != int(saldos_neg_total):
        raise ValueError("El total de saldos negativos no coincide con el detalle por funcionario.")

    journal_entry_id = None
    ref_id = uuid.uuid5(uuid.NAMESPACE_URL, f"payroll_closing:{company_id}:{periodo_ym}")
    montos = dict(
        sueldos_jornales=sueldos_jornales,
        personal_superior=personal_superior,
        comisiones=comisiones,
        aporte_patronal=aporte_patronal,
        saldos_negativos_total=saldos_neg_total,
        ips_total=ips_total,
        anticipos_descontados=anticipos_desc,
        sueldos_a_pagar=sueldos_a_pagar,
        aguinaldo_provision=aguinaldo_prov,
    )
    en_libro = await libro.libro_activo(db, company_id)
    if en_libro:
        try:
            posted = await libro.asentar(db, company_id, "cierre_sueldos", str(period.id), period.fecha_fin,
                                         f"Cierre de Liquidación Sueldos {periodo_ym}", lineas_cierre_sueldos(**montos), numero=periodo_ym)
        except (libro.CuentaFaltante, libro.PeriodoCerrado) as e:
            raise ValueError(str(e))
    else:
        posted = await post_payroll_closing_entry(PostingEngine(db, company_id), period.fecha_fin, periodo_ym, ref_id, **montos)
    if posted and not en_libro:
        je_row = (await db.execute(
            text("SELECT id FROM accounting_entries WHERE company_id = :cid AND referencia_tipo = 'payroll_closing' AND referencia_id = :rid LIMIT 1"),
            {"cid": company_id, "rid": str(ref_id)},
        )).first()
        if je_row:
            journal_entry_id = str(je_row.id)

    # Arrastre de saldos negativos al mes siguiente (10-12)
    next_start = add_months(period.fecha_inicio, 1)
    next_ym = date_to_ym(next_start)
    arrastrados = 0
    if neg_det:
        next_pid = await _ensure_open_period(db, company_id, next_ym)
        for item in neg_det:
            monto_neg = int(gs(item["monto"]))
            persona = await get_employee(db, company_id, str(item.get("employee_codigo") or "").strip(), solo_activo=False)  # el que se fue también debe
            if not persona:
                raise ValueError(f"No hay un funcionario con el código {item.get('employee_codigo')}")
            await db.execute(
                text("""
                    INSERT INTO employee_account_movements
                        (id, company_id, employee_codigo, employee_nombre, cedula,
                         tipo, signo, monto, periodo_id, periodo_ym, fecha, fecha_vencimiento,
                         cuota_numero, cuota_total, concepto, referencia,
                         cerrado, anulado, sueldok_synced, sueldok_sync_status, created_by)
                    VALUES
                        (gen_random_uuid(), :cid, :ecod, :enom, :ci,
                         'saldo_negativo_anterior', 'debito', :monto, :pid, :ym, :fecha, :fvenc,
                         1, 1, :conc, :ref,
                         false, false, false, 'pendiente', :cby)
                """),
                {
                    "cid": company_id,
                    "ecod": persona["codigo"],
                    "enom": persona["nombre"],
                    "ci": persona["cedula"],
                    "monto": monto_neg,
                    "pid": next_pid,
                    "ym": next_ym,
                    "fecha": period.fecha_fin,
                    "fvenc": next_start,
                    "conc": f"Saldo Negativo Anterior ({periodo_ym})",
                    "ref": f"ARRASTRE-{periodo_ym}",
                    "cby": user_id,
                },
            )
            arrastrados += 1

    now_utc = datetime.now(timezone.utc)
    await db.execute(
        text("""
            UPDATE employee_account_movements
            SET cerrado = true, cerrado_at = :now
            WHERE company_id = :cid AND periodo_ym = :ym AND anulado = false AND cerrado = false
        """),
        {"now": now_utc, "cid": company_id, "ym": periodo_ym},
    )
    await db.execute(
        text("""
            UPDATE payroll_periods
            SET estado = 'cerrado', journal_entry_id = :jeid,
                cerrado_por = :uid, cerrado_at = :now,
                sueldok_response = CAST(:resp AS jsonb)
            WHERE id = :pid
        """),
        {
            "jeid": journal_entry_id,
            "uid": user_id,
            "now": now_utc,
            "resp": json.dumps(closing),
            "pid": str(period.id),
        },
    )
    return {
        "periodo_ym": periodo_ym,
        "estado": "cerrado",
        "total_debe_gs": int(tot_debe),
        "total_haber_gs": int(tot_haber),
        "journal_entry_id": journal_entry_id,
        "asiento_posteado": bool(posted),
        "saldos_negativos_arrastrados": arrastrados,
        "siguiente_periodo": next_ym,
    }


def get_available_events() -> list[str]:
    return SYNC_EVENTS
