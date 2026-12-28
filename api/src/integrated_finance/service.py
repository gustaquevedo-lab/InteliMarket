from sqlalchemy import select, func, and_, text, case
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, timezone, date, timedelta
from decimal import Decimal
import uuid

from api.src.common.ventas import VENTA_HECHA
from api.src.integrated_finance import libro
from api.src.integrated_finance.models import (
    WithholdingConfig, WithholdingDocument,
    AccountingPeriod, AccountingEntry, AccountPlan,
    CollectionAction, CustomerScore,
)
from api.src.sales.models import Sale
from api.src.integrated_finance.schemas import (
    WithholdingConfigCreate, WithholdingConfigUpdate,
    WithholdingDocumentCreate,
    AccountPlanCreate,
    AccountingPeriodCreate,
    AccountingEntryCreate,
    CollectionActionCreate,
    ConsolidatedDashboard,
    ManualEntryCreate,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _today():
    return date.today()

def _now():
    return datetime.now(timezone.utc)

def _month_range(anio: int, mes: int) -> tuple[date, date]:
    import calendar
    inicio = date(anio, mes, 1)
    ultimo_dia = calendar.monthrange(anio, mes)[1]
    fin = date(anio, mes, ultimo_dia)
    return inicio, fin


# ── WITHHOLDING CONFIG ───────────────────────────────────────────────────────

async def list_withholding_configs(db: AsyncSession, company_id: str, tipo: str | None = None):
    q = select(WithholdingConfig).where(WithholdingConfig.company_id == uuid.UUID(company_id))
    if tipo:
        q = q.where(WithholdingConfig.tipo == tipo)
    q = q.order_by(WithholdingConfig.supplier_id)
    r = await db.execute(q)
    return list(r.scalars().all())


async def create_withholding_config(db: AsyncSession, data: WithholdingConfigCreate):
    cfg = WithholdingConfig(
        company_id=uuid.UUID(data.company_id),
        supplier_id=uuid.UUID(data.supplier_id),
        tipo=data.tipo,
        categoria=data.categoria,
        tasa=Decimal(str(data.tasa)),
        base_minima=Decimal(str(data.base_minima or 0)),
        exento_hasta=Decimal(str(data.exento_hasta or 0)),
        regimen=data.regimen,
    )
    db.add(cfg)
    await db.flush()
    await db.refresh(cfg)
    return cfg


async def update_withholding_config(db: AsyncSession, config_id: str, data: WithholdingConfigUpdate):
    r = await db.execute(select(WithholdingConfig).where(WithholdingConfig.id == uuid.UUID(config_id)))
    cfg = r.scalar_one_or_none()
    if not cfg:
        return None
    if data.tasa is not None:
        cfg.tasa = Decimal(str(data.tasa))
    if data.categoria is not None:
        cfg.categoria = data.categoria
    if data.base_minima is not None:
        cfg.base_minima = Decimal(str(data.base_minima))
    if data.exento_hasta is not None:
        cfg.exento_hasta = Decimal(str(data.exento_hasta))
    if data.regimen is not None:
        cfg.regimen = data.regimen
    if data.activo is not None:
        cfg.activo = data.activo
    await db.flush()
    await db.refresh(cfg)
    return cfg


async def get_withholding_dashboard(db: AsyncSession, company_id: str):
    cid = uuid.UUID(company_id)
    pend_q = await db.execute(
        select(func.count(), func.coalesce(func.sum(WithholdingDocument.monto_retenido), 0))
        .where(WithholdingDocument.company_id == cid, WithholdingDocument.estado == "pendiente")
    )
    pend_count, pend_monto = pend_q.one()

    env_q = await db.execute(
        select(func.count(), func.coalesce(func.sum(WithholdingDocument.monto_retenido), 0))
        .where(WithholdingDocument.company_id == cid, WithholdingDocument.estado == "aprobado")
    )
    env_count, env_monto = env_q.one()

    return {
        "total_retenciones_pendientes": pend_count,
        "monto_total_pendiente": float(pend_monto or 0),
        "total_retenciones_enviadas": env_count,
        "monto_total_enviado": float(env_monto or 0),
        "por_tipo": {},
    }


# ── WITHHOLDING DOCUMENTS ────────────────────────────────────────────────────

async def list_withholding_documents(
    db: AsyncSession, company_id: str, tipo: str | None = None, estado: str | None = None, limit: int = 50, offset: int = 0
):
    q = select(WithholdingDocument).where(WithholdingDocument.company_id == uuid.UUID(company_id))
    if tipo:
        q = q.where(WithholdingDocument.tipo == tipo)
    if estado:
        q = q.where(WithholdingDocument.estado == estado)
    q = q.order_by(WithholdingDocument.fecha_emision.desc()).offset(offset).limit(limit)
    r = await db.execute(q)
    return list(r.scalars().all())


async def create_withholding_document(db: AsyncSession, data: WithholdingDocumentCreate, user_id: str | None = None):
    cfg_q = await db.execute(
        select(WithholdingConfig).where(
            WithholdingConfig.company_id == uuid.UUID(data.company_id),
            WithholdingConfig.supplier_id == uuid.UUID(data.supplier_id),
            WithholdingConfig.tipo == data.tipo,
            WithholdingConfig.activo == True,
        )
    )
    cfg = cfg_q.scalar_one_or_none()
    if not cfg:
        return None

    monto_retenido = Decimal(str(data.base_imponible)) * (cfg.tasa / Decimal("100"))
    if monto_retenido < Decimal("0"):
        monto_retenido = Decimal("0")

    doc = WithholdingDocument(
        company_id=uuid.UUID(data.company_id),
        supplier_id=uuid.UUID(data.supplier_id),
        invoice_id=uuid.UUID(data.invoice_id),
        tipo=data.tipo,
        fecha_emision=_today(),
        periodo_fiscal=data.periodo_fiscal,
        base_imponible=Decimal(str(data.base_imponible)),
        tasa=cfg.tasa,
        monto_retenido=monto_retenido,
        moneda=data.moneda,
        notas=data.notas,
        created_by=uuid.UUID(user_id) if user_id else None,
    )
    db.add(doc)
    await db.flush()
    await db.refresh(doc)

    doc.numero_documento = f"RET-{doc.tipo}-{_today().strftime('%Y%m')}-{str(doc.id)[:8].upper()}"
    await db.flush()
    await db.refresh(doc)
    return doc


async def approve_withholding_document(db: AsyncSession, doc_id: str):
    r = await db.execute(select(WithholdingDocument).where(WithholdingDocument.id == uuid.UUID(doc_id)))
    doc = r.scalar_one_or_none()
    if not doc or doc.estado != "pendiente":
        return None
    doc.estado = "aprobado"
    await db.flush()
    await db.refresh(doc)
    return doc


# ── ACCOUNT PLAN ──────────────────────────────────────────────────────────────

async def list_account_plans(db: AsyncSession, company_id: str):
    q = select(AccountPlan).where(AccountPlan.company_id == uuid.UUID(company_id)).order_by(AccountPlan.codigo)
    r = await db.execute(q)
    return list(r.scalars().all())


async def create_account_plan(db: AsyncSession, data: AccountPlanCreate):
    plan = AccountPlan(
        company_id=uuid.UUID(data.company_id),
        codigo=data.codigo,
        nombre=data.nombre,
        tipo=data.tipo,
        nivel=data.nivel,
        padre_id=uuid.UUID(data.padre_id) if data.padre_id else None,
        acepta_asientos=data.acepta_asientos,
    )
    db.add(plan)
    await db.flush()
    await db.refresh(plan)
    return plan


# ── ACCOUNTING PERIOD ─────────────────────────────────────────────────────────

async def list_accounting_periods(db: AsyncSession, company_id: str):
    q = select(AccountingPeriod).where(AccountingPeriod.company_id == uuid.UUID(company_id)).order_by(AccountingPeriod.anio.desc(), AccountingPeriod.mes.desc())
    r = await db.execute(q)
    return list(r.scalars().all())


async def open_accounting_period(db: AsyncSession, data: AccountingPeriodCreate):
    inicio, fin = _month_range(data.anio, data.mes)
    period = AccountingPeriod(
        company_id=uuid.UUID(data.company_id),
        anio=data.anio,
        mes=data.mes,
        fecha_inicio=inicio,
        fecha_fin=fin,
        estado="abierto",
    )
    db.add(period)
    await db.flush()
    await db.refresh(period)
    return period


async def close_accounting_period(db: AsyncSession, period_id: str, user_id: str | None = None):
    r = await db.execute(select(AccountingPeriod).where(AccountingPeriod.id == uuid.UUID(period_id)))
    period = r.scalar_one_or_none()
    if not period or period.estado != "abierto":
        return None
    period.estado = "cerrado"
    period.fecha_cierre = _now()
    if user_id:
        period.cerrado_por = uuid.UUID(user_id)
    await db.flush()
    await db.refresh(period)
    return period


async def reopen_accounting_period(db: AsyncSession, period_id: str, user_id: str, motivo: str) -> dict:
    """Reabrir un periodo cerrado -- accion excepcional y auditada (motivo
    obligatorio, queda quien y cuando). Gateado a Gerente unicamente en el
    router, un nivel mas estricto que el resto de las acciones contables,
    porque reabrir un periodo ya cerrado puede invalidar reportes que ya se
    entregaron con ese periodo como definitivo."""
    r = await db.execute(select(AccountingPeriod).where(AccountingPeriod.id == uuid.UUID(period_id)))
    period = r.scalar_one_or_none()
    if not period:
        return {"error": "Período no encontrado"}
    if period.estado != "cerrado":
        return {"error": "El período no está cerrado"}

    period.estado = "abierto"
    period.reabierto_por = uuid.UUID(user_id)
    period.fecha_reapertura = _now()
    period.motivo_reapertura = motivo
    await db.flush()
    await db.refresh(period)
    return {"success": True, "period": period}


_fin_archivo: dict[str, date | None] = {}


async def fin_archivo(db: AsyncSession, company_id) -> date | None:
    """Último día de los ejercicios archivados (assientohist). El libro vivo empieza después con su asiento de
    apertura, que ya trae esos saldos: sumar los dos los cuenta dos veces. Son dos libros, como en Columbia."""
    k = str(company_id)
    if k not in _fin_archivo:
        _fin_archivo[k] = (await db.execute(text(
            "SELECT MAX(COALESCE(fecha_doc, fecha)) FROM general_ledger_entries WHERE company_id = :c AND origen_legacy = 'assientohist'"
        ), {"c": uuid.UUID(k)})).scalar()
    return _fin_archivo[k]


async def _libro(db: AsyncSession, company_id, hasta: date) -> str:
    """Condición SQL del libro que corresponde a una fecha: el archivado o el vivo."""
    fin = await fin_archivo(db, company_id)
    return "e.origen_legacy = 'assientohist'" if fin and hasta <= fin else "e.origen_legacy IS DISTINCT FROM 'assientohist'"


async def get_trial_balance(db: AsyncSession, company_id: str, period_id: str) -> dict:
    from sqlalchemy import text
    import uuid

    cid = uuid.UUID(company_id)
    pid = uuid.UUID(period_id)

    r = await db.execute(select(AccountingPeriod).where(AccountingPeriod.id == pid))
    period = r.scalar_one_or_none()
    if not period:
        return {"periodo": "", "items": [], "total_debe": 0, "total_haber": 0}

    q = text(f"""
        SELECT 
            a.id::text as account_id,
            COALESCE(a.codigo_legacy, '0000') as codigo,
            CASE WHEN a.subrubro IS NOT NULL AND a.subrubro != '' AND a.subrubro != 'INACTIVO' AND UPPER(a.subrubro) != UPPER(a.sector) THEN a.sector || ' — ' || a.subrubro ELSE COALESCE(a.sector, a.rubro, 'Cuenta') END as nombre,
            COALESCE(a.categoria, 'ACTIVO') as tipo,
            COALESCE(SUM(CASE WHEN COALESCE(e.fecha_doc, e.fecha) < :inicio THEN (CASE WHEN e.tipo ILIKE '%debe%' OR e.tipo ILIKE '%ingreso%' THEN e.monto ELSE -e.monto END) ELSE 0 END), 0) as saldo_anterior,
            COALESCE(SUM(CASE WHEN COALESCE(e.fecha_doc, e.fecha) >= :inicio AND (e.tipo ILIKE '%debe%' OR e.tipo ILIKE '%ingreso%') THEN e.monto ELSE 0 END), 0) as debe,
            COALESCE(SUM(CASE WHEN COALESCE(e.fecha_doc, e.fecha) >= :inicio AND (e.tipo ILIKE '%haber%' OR e.tipo ILIKE '%egreso%') THEN e.monto ELSE 0 END), 0) as haber
        FROM general_ledger_entries e
        JOIN general_ledger_accounts a ON a.id = e.account_id
        WHERE e.company_id = :cid AND {await _libro(db, cid, period.fecha_fin)}
          AND COALESCE(e.fecha_doc, e.fecha) <= :fin
        GROUP BY a.id, a.codigo_legacy, a.sector, a.subrubro, a.rubro, a.categoria
        ORDER BY a.codigo_legacy
    """)

    res = await db.execute(q, {"cid": cid, "inicio": period.fecha_inicio, "fin": period.fecha_fin})
    rows = res.fetchall()

    # Un asiento no cuadra si sumadas TODAS sus lineas (tambien las fechadas en otro mes) difiere en mas de 10 Gs. de redondeo
    sin_cuadrar = (await db.execute(text("""
        SELECT COUNT(*) FROM (
            SELECT 1 FROM general_ledger_entries e
            WHERE e.company_id = :cid AND e.grupo_comprobante IN (
                SELECT x.grupo_comprobante FROM general_ledger_entries x
                WHERE x.company_id = :cid AND x.grupo_comprobante > 0 AND COALESCE(x.fecha_doc, x.fecha) BETWEEN :inicio AND :fin)
            GROUP BY e.grupo_comprobante
            HAVING ABS(SUM(CASE WHEN e.tipo ILIKE '%debe%' OR e.tipo ILIKE '%ingreso%' THEN e.monto ELSE -e.monto END)) > 10) t
    """), {"cid": cid, "inicio": period.fecha_inicio, "fin": period.fecha_fin})).scalar() or 0

    items = []
    total_debe = 0.0
    total_haber = 0.0
    deudor = acreedor = 0.0
    for r in rows:
        debe = float(r.debe or 0)
        haber = float(r.haber or 0)
        sal_ant = float(r.saldo_anterior or 0)
        if debe == 0 and haber == 0 and sal_ant == 0:
            continue
        final = sal_ant + debe - haber
        deudor += max(final, 0)
        acreedor += max(-final, 0)
        is_deudora = "ACTIVO" in r.tipo.upper() or "EGRESO" in r.tipo.upper() or "COSTO" in r.tipo.upper() or "GASTO" in r.tipo.upper()
        saldo = (sal_ant + debe - haber) if is_deudora else (-sal_ant + haber - debe)
        items.append({
            "account_id": r.account_id,
            "codigo": r.codigo,
            "nombre": r.nombre,
            "tipo": r.tipo,
            "nivel": 1,
            "saldo_anterior": round(sal_ant if is_deudora else -sal_ant, 2),
            "debe": round(debe, 2),
            "haber": round(haber, 2),
            "saldo": round(saldo, 2),
        })
        total_debe += debe
        total_haber += haber

    return {
        "periodo": f"{period.anio}-{period.mes:02d}",
        "items": items,
        "total_debe": round(total_debe, 2),
        "total_haber": round(total_haber, 2),
        "total_saldo_deudor": round(deudor, 2),
        "total_saldo_acreedor": round(acreedor, 2),
        "diferencia": round(total_debe - total_haber, 2),
        "asientos_sin_cuadrar": sin_cuadrar,
    }


async def get_pnl(db: AsyncSession, company_id: str, period_id: str) -> dict:
    from sqlalchemy import text
    import uuid

    cid = uuid.UUID(company_id)
    pid = uuid.UUID(period_id)

    r = await db.execute(select(AccountingPeriod).where(AccountingPeriod.id == pid))
    period = r.scalar_one_or_none()
    if not period:
        return {"periodo": "", "ingresos": [], "costos": [], "gastos": [], "total_ingresos": 0, "total_costos": 0, "total_gastos": 0, "resultado_neto": 0}

    q = text("""
        SELECT 
            a.id::text as account_id,
            COALESCE(a.codigo_legacy, '0000') as codigo,
            CASE WHEN a.subrubro IS NOT NULL AND a.subrubro != '' AND a.subrubro != 'INACTIVO' AND UPPER(a.subrubro) != UPPER(a.sector) THEN a.sector || ' — ' || a.subrubro ELSE COALESCE(a.sector, a.rubro, 'Cuenta') END as nombre,
            COALESCE(a.categoria, '') as categoria,
            COALESCE(SUM(CASE WHEN e.tipo ILIKE '%debe%' THEN e.monto ELSE 0 END), 0) as debe,
            COALESCE(SUM(CASE WHEN e.tipo ILIKE '%haber%' THEN e.monto ELSE 0 END), 0) as haber
        FROM general_ledger_entries e
        JOIN general_ledger_accounts a ON a.id = e.account_id
        WHERE e.company_id = :cid
          AND COALESCE(e.fecha_doc, e.fecha) >= :inicio
          AND COALESCE(e.fecha_doc, e.fecha) <= :fin
        GROUP BY a.id, a.codigo_legacy, a.sector, a.subrubro, a.rubro, a.categoria
        ORDER BY a.codigo_legacy
    """)

    res = await db.execute(q, {"cid": cid, "inicio": period.fecha_inicio, "fin": period.fecha_fin})
    rows = res.fetchall()

    ingresos, costos, gastos = [], [], []
    tot_ing = tot_cos = tot_gas = 0.0
    for row in rows:
        cod = str(row.codigo or "")
        cat = str(row.categoria or "").upper()
        debe = float(row.debe or 0)
        haber = float(row.haber or 0)
        if cod.startswith("3") or "INGRESO" in cat:
            monto = haber - debe
            ingresos.append({"account_id": row.account_id, "codigo": cod, "nombre": row.nombre, "monto": round(monto, 2)})
            tot_ing += monto
        elif cod.startswith("423") or "COSTO" in cat:
            monto = debe - haber
            costos.append({"account_id": row.account_id, "codigo": cod, "nombre": row.nombre, "monto": round(monto, 2)})
            tot_cos += monto
        elif cod.startswith("4") or "EGRESO" in cat or "GASTO" in cat:
            monto = debe - haber
            gastos.append({"account_id": row.account_id, "codigo": cod, "nombre": row.nombre, "monto": round(monto, 2)})
            tot_gas += monto

    resultado_neto = tot_ing - tot_cos - tot_gas
    return {
        "periodo": f"{period.anio}-{period.mes:02d}",
        "ingresos": ingresos,
        "costos": costos,
        "gastos": gastos,
        "total_ingresos": round(tot_ing, 2),
        "total_costos": round(tot_cos, 2),
        "total_gastos": round(tot_gas, 2),
        "resultado_neto": round(resultado_neto, 2),
    }


async def resolve_role_account(db: AsyncSession, company_id: str, role_key: str, fallback: str) -> str:
    """Regla 09-13: resuelve el código de cuenta del cliente desde accounting_role_mappings."""
    rk = (role_key or "").strip().lower().replace(" ", "_").replace("/", "_")
    res = await db.execute(
        text("SELECT account_code FROM accounting_role_mappings WHERE company_id = :cid AND role_key = :rk LIMIT 1"),
        {"cid": uuid.UUID(str(company_id)), "rk": rk},
    )
    return res.scalar() or fallback


async def get_ledger_by_account(
    db: AsyncSession,
    company_id: str,
    account_code: str,
    fecha_desde: date,
    fecha_hasta: date,
    use_fecha_doc: bool = True,
) -> dict:
    """Regla 09-18: Mayor / extracto por cuenta con saldo anterior y corrido."""
    cid = uuid.UUID(company_id)
    f_expr = "COALESCE(e.fecha_doc, e.fecha)" if use_fecha_doc else "e.fecha"
    fin = await fin_archivo(db, cid)
    if fin and fecha_desde <= fin < fecha_hasta:
        raise ValueError(f"Los ejercicios hasta el {fin:%d/%m/%Y} están en el libro archivado: pedí fechas de un lado o del otro")
    libro_sql = await _libro(db, cid, fecha_hasta)
    acc = (await db.execute(
        text("SELECT id, codigo_legacy, sector, subrubro, categoria FROM general_ledger_accounts WHERE company_id = :cid AND codigo_legacy = :cod LIMIT 1"),
        {"cid": cid, "cod": account_code},
    )).first()
    if not acc:
        return {"account_code": account_code, "saldo_anterior": 0, "movimientos": [], "saldo_final": 0}
    sal_ant = float((await db.execute(
        text(f"""
            SELECT COALESCE(SUM(CASE WHEN e.tipo ILIKE '%debe%' THEN e.monto ELSE -e.monto END), 0)
            FROM general_ledger_entries e
            WHERE e.company_id = :cid AND e.account_id = :aid AND {libro_sql} AND {f_expr} < :desde
        """),
        {"cid": cid, "aid": acc.id, "desde": fecha_desde},
    )).scalar() or 0)
    rows = (await db.execute(
        text(f"""
            SELECT e.id, {f_expr} AS fecha, e.fecha_doc, e.grupo_comprobante, e.numero_documento,
                   e.concepto, e.tipo, e.monto, e.legacy_caja_id
            FROM general_ledger_entries e
            WHERE e.company_id = :cid AND e.account_id = :aid AND {libro_sql}
              AND {f_expr} >= :desde AND {f_expr} <= :hasta
            ORDER BY {f_expr} ASC, e.grupo_comprobante ASC NULLS LAST, e.id ASC
        """),
        {"cid": cid, "aid": acc.id, "desde": fecha_desde, "hasta": fecha_hasta},
    )).fetchall()
    saldo = sal_ant
    movs = []
    for r in rows:
        m = float(r.monto or 0)
        is_debe = "debe" in (r.tipo or "").lower()
        saldo += m if is_debe else -m
        movs.append({
            "id": str(r.id),
            "fecha": str(r.fecha),
            "fecha_doc": str(r.fecha_doc) if r.fecha_doc else None,
            "grupo_comprobante": r.grupo_comprobante,
            "numero_documento": r.numero_documento,
            "concepto": r.concepto,
            "debe": m if is_debe else 0,
            "haber": 0 if is_debe else m,
            "saldo": round(saldo, 2),
        })
    return {
        "account_code": account_code,
        "nombre": acc.subrubro or acc.sector,
        "saldo_anterior": round(sal_ant, 2),
        "movimientos": movs,
        "saldo_final": round(saldo, 2),
    }


async def get_balance_sheet(db: AsyncSession, company_id: str, fecha_corte: date) -> dict:
    """Regla 09-19: Balance general a fecha (Activo 1*, Pasivo/Patrimonio 2*)."""
    cid = uuid.UUID(company_id)
    rows = (await db.execute(
        text(f"""
            SELECT a.codigo_legacy AS codigo,
                   COALESCE(NULLIF(a.subrubro, ''), a.sector, 'Cuenta') AS nombre,
                   COALESCE(SUM(CASE WHEN e.tipo ILIKE '%debe%' THEN e.monto ELSE -e.monto END), 0) AS saldo_debe
            FROM general_ledger_entries e
            JOIN general_ledger_accounts a ON a.id = e.account_id
            WHERE e.company_id = :cid AND {await _libro(db, cid, fecha_corte)} AND COALESCE(e.fecha_doc, e.fecha) <= :fec
            GROUP BY a.codigo_legacy, a.subrubro, a.sector
            ORDER BY a.codigo_legacy
        """),
        {"cid": cid, "fec": fecha_corte},
    )).fetchall()
    activo, pasivo = [], []
    tot_act = tot_pas = 0.0
    for r in rows:
        cod = str(r.codigo or "")
        s = float(r.saldo_debe or 0)
        if abs(s) < 0.01:
            continue
        if cod.startswith("1"):
            activo.append({"codigo": cod, "nombre": r.nombre, "saldo": round(s, 2)})
            tot_act += s
        elif cod.startswith("2"):
            pasivo.append({"codigo": cod, "nombre": r.nombre, "saldo": round(-s, 2)})
            tot_pas += -s
    return {
        "fecha_corte": str(fecha_corte),
        "activo": activo,
        "pasivo_patrimonio": pasivo,
        "total_activo": round(tot_act, 2),
        "total_pasivo_patrimonio": round(tot_pas, 2),
    }


# ── Integración de silos (Fase 4) ────────────────────────────────────────────
# El auditoria de este modulo encontro que "Contabilidad Integrada" no
# integraba nada en realidad: el P&L de Gerencial se calcula directo de
# sales/petty_cash sin tocar el mayor, y la conciliacion bancaria de Bancos
# nunca actualiza la cuenta Caja y Bancos del mayor. Fusionar ambos motores
# de un solo saque es de alto riesgo (Gerencial ya alimenta otros
# dashboards en produccion, y el mayor solo tiene 8/28 cuentas con
# movimiento real). En cambio, esto hace visible y cuantificada la
# divergencia -- integracion real es primero saber cuanto se desvia, no
# fusionar a ciegas dos motores que evolucionaron por separado.

async def get_cash_reconciliation(db: AsyncSession, company_id: str) -> dict:
    from api.src.financial.models import BankAccount

    cid = uuid.UUID(company_id)

    caja_r = await db.execute(
        select(AccountPlan.id).where(AccountPlan.company_id == cid, AccountPlan.codigo == "1.1.01")
    )
    caja_account_id = caja_r.scalar_one_or_none()

    saldo_ledger = Decimal("0")
    if caja_account_id:
        mov_r = await db.execute(
            select(
                func.coalesce(func.sum(case((AccountingEntry.tipo == "debe", AccountingEntry.monto), else_=0)), 0),
                func.coalesce(func.sum(case((AccountingEntry.tipo == "haber", AccountingEntry.monto), else_=0)), 0),
            ).where(AccountingEntry.company_id == cid, AccountingEntry.account_id == caja_account_id)
        )
        debe, haber = mov_r.one()
        saldo_ledger = Decimal(str(debe)) - Decimal(str(haber))

    bancos_r = await db.execute(
        select(BankAccount).where(BankAccount.company_id == cid, BankAccount.activo == True)  # noqa: E712
    )
    cuentas = list(bancos_r.scalars().all())
    saldo_real_pyg = sum((Decimal(str(b.saldo_actual)) for b in cuentas if b.moneda == "PYG"), Decimal("0"))
    excluidas = sum(1 for b in cuentas if b.moneda != "PYG")

    return {
        "saldo_ledger_caja_y_bancos": float(saldo_ledger),
        "saldo_real_bancos_pyg": float(saldo_real_pyg),
        "diferencia": float(saldo_ledger - saldo_real_pyg),
        "cuentas_excluidas_otra_moneda": excluidas,
        "nota": (
            "La cuenta 'Caja y Bancos' del mayor mezcla efectivo de caja registradora "
            "con depósitos bancarios (posteado desde ventas/cobros/pagos, no desde "
            "movimientos bancarios reales) — no es una comparación exacta transacción "
            "por transacción, sino una señal de magnitud del desvío. "
            f"{f'Se excluyeron {excluidas} cuenta(s) en moneda distinta a PYG.' if excluidas else ''}"
        ).strip(),
    }


async def get_pnl_reconciliation(db: AsyncSession, company_id: str, period_id: str) -> dict:
    from api.src.gerencial.service import get_pnl_data as gerencial_get_pnl_data

    pid = uuid.UUID(period_id)
    r = await db.execute(select(AccountingPeriod).where(AccountingPeriod.id == pid))
    period = r.scalar_one_or_none()
    if not period:
        return {"error": "Período no encontrado"}

    ledger = await get_pnl(db, company_id, period_id)
    gerencial = await gerencial_get_pnl_data(db, company_id, period.fecha_inicio, period.fecha_fin)

    return {
        "periodo": ledger["periodo"],
        "ledger": ledger,
        "gerencial": gerencial,
        "diferencia_ingresos": round(ledger["total_ingresos"] - gerencial["total_ingresos"], 2),
        "diferencia_costos": round(ledger["total_costos"] - gerencial["total_costos"], 2),
        "diferencia_gastos": round(ledger["total_gastos"] - gerencial["total_gastos"], 2),
        "diferencia_resultado_neto": round(ledger["resultado_neto"] - gerencial["resultado_neto"], 2),
        "nota": (
            "El mayor solo tiene movimiento en 8 de 28 cuentas — Alquileres, Servicios, "
            "Impuestos, Gastos Financieros y Depreciaciones nunca recibieron asientos, "
            "así que 'Gastos' en Gerencial (que sí lee caja chica real) va a ser mayor "
            "que en el mayor mientras esas cuentas sigan sin poblarse."
        ),
    }


async def post_accounting_entry(db: AsyncSession, data: AccountingEntryCreate, user_id: str | None = None) -> dict:
    r = await db.execute(select(AccountingPeriod).where(AccountingPeriod.id == uuid.UUID(data.period_id)))
    period = r.scalar_one_or_none()
    if not period:
        return {"error": "Período no encontrado"}
    if period.estado == "cerrado":
        return {"error": f"El período {period.mes:02d}/{period.anio} está cerrado. No se pueden cargar asientos en un período cerrado."}

    entry = AccountingEntry(
        company_id=uuid.UUID(data.company_id),
        period_id=uuid.UUID(data.period_id),
        account_id=uuid.UUID(data.account_id),
        fecha=data.fecha,
        tipo=data.tipo,
        monto=Decimal(str(data.monto)),
        concepto=data.concepto,
        referencia_tipo=data.referencia_tipo,
        referencia_id=uuid.UUID(data.referencia_id) if data.referencia_id else None,
        asiento_numero=data.asiento_numero,
        created_by=uuid.UUID(user_id) if user_id else None,
    )
    db.add(entry)
    await db.flush()
    await db.refresh(entry)
    return {"success": True, "entry": entry}


# ── MANUAL JOURNAL ENTRIES (Fase 1) ─────────────────────────────────────────
# Hasta ahora accounting_entries solo se poblaba via auto_posting.py (ventas,
# compras, pagos, cobros, nomina) -- no habia ninguna forma de que un contador
# cargara un asiento de ajuste, apertura o depreciacion a mano. Este es el
# primer punto de entrada manual real, con la misma disciplina de partida
# doble que ya usa PostingEngine.post: no se acepta nada desbalanceado.

_MANUAL_ASIENTO_PREFIX = "M"


async def _resolve_period_for_manual(db: AsyncSession, company_id: str, fecha: date) -> AccountingPeriod:
    cid = uuid.UUID(company_id)
    r = await db.execute(
        select(AccountingPeriod).where(
            AccountingPeriod.company_id == cid,
            AccountingPeriod.anio == fecha.year,
            AccountingPeriod.mes == fecha.month,
        )
    )
    period = r.scalar_one_or_none()
    if period:
        return period
    inicio, fin = _month_range(fecha.year, fecha.month)
    period = AccountingPeriod(
        company_id=cid, anio=fecha.year, mes=fecha.month,
        fecha_inicio=inicio, fecha_fin=fin, estado="abierto",
    )
    db.add(period)
    await db.flush()
    await db.refresh(period)
    return period


async def create_manual_entry(db: AsyncSession, company_id: str, data: ManualEntryCreate, user_id: str) -> dict:
    if len(data.lines) < 2:
        return {"error": "Un asiento necesita al menos dos líneas (débito y crédito)"}

    lines = []
    total_debe = Decimal("0")
    total_haber = Decimal("0")
    for line in data.lines:
        if line.tipo not in ("debe", "haber"):
            return {"error": f"Tipo de línea inválido: '{line.tipo}' (debe ser 'debe' o 'haber')"}
        monto = Decimal(str(line.monto))
        if monto != monto.to_integral_value() and await libro.libro_activo(db, company_id):
            return {"error": "Los montos van en guaraníes enteros"}
        if monto <= 0:
            return {"error": "Cada línea debe tener un monto mayor a cero"}
        lines.append((line.account_id, line.tipo, monto, line.concepto))
        if line.tipo == "debe":
            total_debe += monto
        else:
            total_haber += monto

    if total_debe != total_haber:
        return {"error": f"El asiento no está balanceado: debe={total_debe} haber={total_haber}"}

    cid = uuid.UUID(company_id)
    account_ids = {uuid.UUID(l[0]) for l in lines}
    accounts_r = await db.execute(
        select(AccountPlan).where(AccountPlan.company_id == cid, AccountPlan.id.in_(account_ids))
    )
    accounts = {a.id: a for a in accounts_r.scalars().all()}
    for account_id in account_ids:
        acc = accounts.get(account_id)
        if not acc:
            return {"error": "Una de las cuentas seleccionadas no existe o no pertenece a esta empresa"}
        if not acc.acepta_asientos:
            return {"error": f"La cuenta '{acc.codigo} - {acc.nombre}' es una cuenta de agrupación y no acepta asientos directos"}

    period = await _resolve_period_for_manual(db, company_id, data.fecha)
    if period.estado == "cerrado":
        return {"error": f"El período {period.mes:02d}/{period.anio} está cerrado. No se pueden cargar asientos en un período cerrado."}

    if await libro.libro_activo(db, company_id):  # un solo libro: el que leen balance, resultados y mayor
        doc_id = uuid.uuid4()
        asiento_numero = await libro.numero_a_mano(db, company_id, _MANUAL_ASIENTO_PREFIX, data.fecha)
        try:
            await libro.asentar(db, company_id, "manual", doc_id, data.fecha, data.concepto,
                                [(accounts[uuid.UUID(a)].codigo, t, m, c) for a, t, m, c in lines], asiento_numero)
        except (ValueError, libro.CuentaFaltante, libro.PeriodoCerrado) as e:
            return {"error": str(e)}
        return {
            "success": True, "asiento_numero": asiento_numero, "fecha": data.fecha, "concepto": data.concepto,
            "total_debe": float(total_debe), "total_haber": float(total_haber),
            "lines": [AccountingEntry(id=uuid.uuid4(), company_id=cid, period_id=period.id, account_id=uuid.UUID(a), fecha=data.fecha, tipo=t,
                                      monto=m, concepto=c or data.concepto, asiento_numero=asiento_numero) for a, t, m, c in lines],
        }

    count_r = await db.execute(
        select(func.count(func.distinct(AccountingEntry.asiento_numero))).select_from(AccountingEntry).where(
            AccountingEntry.company_id == cid,
            AccountingEntry.fecha == data.fecha,
            AccountingEntry.asiento_numero.like(f"{_MANUAL_ASIENTO_PREFIX}{data.fecha:%y%m%d}%"),
        )
    )
    seq = (count_r.scalar() or 0) + 1
    asiento_numero = f"{_MANUAL_ASIENTO_PREFIX}{data.fecha:%y%m%d}{seq:05d}"
    referencia_id = uuid.uuid4()

    entries = []
    for account_id, tipo, monto, line_concepto in lines:
        entry = AccountingEntry(
            company_id=cid,
            period_id=period.id,
            account_id=uuid.UUID(account_id),
            fecha=data.fecha,
            tipo=tipo,
            monto=monto,
            concepto=line_concepto or data.concepto,
            referencia_tipo="manual",
            referencia_id=referencia_id,
            asiento_numero=asiento_numero,
            created_by=uuid.UUID(user_id),
        )
        db.add(entry)
        entries.append(entry)

    await db.flush()
    for e in entries:
        await db.refresh(e)

    return {
        "success": True,
        "asiento_numero": asiento_numero,
        "fecha": data.fecha,
        "concepto": data.concepto,
        "total_debe": float(total_debe),
        "total_haber": float(total_haber),
        "lines": entries,
    }


# ── REVERSO DE ASIENTOS (Fase 3) ─────────────────────────────────────────────
# Los asientos no se editan ni se borran -- correcto, es la base de cualquier
# auditoria contable seria. Pero hasta ahora, si alguien cargaba algo mal, no
# habia forma de corregirlo salvo dejarlo mal para siempre. Este reverso crea
# un asiento NUEVO con las lineas invertidas (debe<->haber, mismo monto),
# enlazado al original via reversa_de_asiento, sin tocar ni un campo del
# asiento original. Se postea con fecha de hoy (no la fecha del original,
# que suele estar en un periodo ya cerrado).

_REVERSA_ASIENTO_PREFIX = "R"


async def reverse_accounting_entry(db: AsyncSession, company_id: str, asiento_numero: str, user_id: str, motivo: str) -> dict:
    cid = uuid.UUID(company_id)
    if await libro.libro_activo(db, company_id):
        try:
            reverso = await libro.revertir_a_mano(db, company_id, asiento_numero, motivo)
        except (ValueError, libro.CuentaFaltante, libro.PeriodoCerrado) as e:
            return {"error": str(e)}
        return {"success": True, "asiento_numero_original": asiento_numero, "asiento_numero_reversa": reverso, "fecha": _today(), "motivo": motivo, "lines": []}
    r = await db.execute(
        select(AccountingEntry).where(
            AccountingEntry.company_id == cid,
            AccountingEntry.asiento_numero == asiento_numero,
        )
    )
    originales = list(r.scalars().all())
    if not originales:
        return {"error": f"No se encontró el asiento '{asiento_numero}'"}

    ya_reversado_r = await db.execute(
        select(func.count()).select_from(AccountingEntry).where(
            AccountingEntry.company_id == cid,
            AccountingEntry.reversa_de_asiento == asiento_numero,
        )
    )
    if (ya_reversado_r.scalar() or 0) > 0:
        return {"error": f"El asiento '{asiento_numero}' ya fue reversado"}

    hoy = _today()
    period = await _resolve_period_for_manual(db, company_id, hoy)
    if period.estado == "cerrado":
        return {"error": f"El período actual ({period.mes:02d}/{period.anio}) está cerrado. No se puede postear el reverso."}

    count_r = await db.execute(
        select(func.count(func.distinct(AccountingEntry.asiento_numero))).select_from(AccountingEntry).where(
            AccountingEntry.company_id == cid,
            AccountingEntry.fecha == hoy,
            AccountingEntry.asiento_numero.like(f"{_REVERSA_ASIENTO_PREFIX}{hoy:%y%m%d}%"),
        )
    )
    seq = (count_r.scalar() or 0) + 1
    asiento_reversa = f"{_REVERSA_ASIENTO_PREFIX}{hoy:%y%m%d}{seq:05d}"
    referencia_id = uuid.uuid4()
    concepto = f"Reverso de {asiento_numero}: {motivo}"

    nuevas = []
    for orig in originales:
        tipo_invertido = "haber" if orig.tipo == "debe" else "debe"
        entry = AccountingEntry(
            company_id=cid,
            period_id=period.id,
            account_id=orig.account_id,
            fecha=hoy,
            tipo=tipo_invertido,
            monto=orig.monto,
            concepto=concepto,
            referencia_tipo="reversal",
            referencia_id=referencia_id,
            asiento_numero=asiento_reversa,
            reversa_de_asiento=asiento_numero,
            created_by=uuid.UUID(user_id),
        )
        db.add(entry)
        nuevas.append(entry)

    await db.flush()
    for e in nuevas:
        await db.refresh(e)

    return {
        "success": True,
        "asiento_numero_original": asiento_numero,
        "asiento_numero_reversa": asiento_reversa,
        "fecha": hoy,
        "motivo": motivo,
        "lines": nuevas,
    }


# ── COLLECTION ACTIONS ────────────────────────────────────────────────────────

async def list_collection_actions(
    db: AsyncSession, company_id: str, customer_id: str | None = None, limit: int = 50, offset: int = 0
):
    q = select(CollectionAction).where(CollectionAction.company_id == uuid.UUID(company_id))
    if customer_id:
        q = q.where(CollectionAction.customer_id == uuid.UUID(customer_id))
    q = q.order_by(CollectionAction.fecha.desc()).offset(offset).limit(limit)
    r = await db.execute(q)
    return list(r.scalars().all())


async def create_collection_action(db: AsyncSession, data: CollectionActionCreate, user_id: str | None = None):
    action = CollectionAction(
        company_id=uuid.UUID(data.company_id),
        customer_id=uuid.UUID(data.customer_id),
        receivable_id=uuid.UUID(data.receivable_id) if data.receivable_id else None,
        tipo=data.tipo,
        resultado=data.resultado,
        notas=data.notas,
        contacto=data.contacto,
        proximo_contacto=data.proximo_contacto,
        compromiso_pago=data.compromiso_pago,
        monto_comprometido=Decimal(str(data.monto_comprometido)) if data.monto_comprometido else None,
        created_by=uuid.UUID(user_id) if user_id else None,
    )
    db.add(action)
    await db.flush()
    await db.refresh(action)
    return action


async def get_collection_dashboard(db: AsyncSession, company_id: str) -> dict:
    cid = uuid.UUID(company_id)
    today = _today()

    total = await db.execute(
        select(func.count()).where(CollectionAction.company_id == cid)
    )
    total_count = total.scalar() or 0

    last_30d = await db.execute(
        select(func.count()).where(
            CollectionAction.company_id == cid,
            CollectionAction.fecha >= today - timedelta(days=30),
        )
    )
    last_count = last_30d.scalar() or 0

    promesas = await db.execute(
        select(func.count()).where(
            CollectionAction.company_id == cid,
            CollectionAction.compromiso_pago.isnot(None),
            CollectionAction.compromiso_pago >= today,
        )
    )
    promesas_count = promesas.scalar() or 0

    monto_promesas = await db.execute(
        select(func.coalesce(func.sum(CollectionAction.monto_comprometido), 0)).where(
            CollectionAction.company_id == cid,
            CollectionAction.compromiso_pago.isnot(None),
            CollectionAction.compromiso_pago >= today,
        )
    )
    monto = float(monto_promesas.scalar() or 0)

    return {
        "total_acciones": total_count,
        "acciones_30d": last_count,
        "promesas_pago_activas": promesas_count,
        "monto_comprometido": monto,
    }


# ── CUSTOMER SCORING ──────────────────────────────────────────────────────────

async def get_customer_score(db: AsyncSession, company_id: str, customer_id: str):
    r = await db.execute(
        select(CustomerScore).where(
            CustomerScore.company_id == uuid.UUID(company_id),
            CustomerScore.customer_id == uuid.UUID(customer_id),
        )
    )
    return r.scalar_one_or_none()


async def list_customer_scores(db: AsyncSession, company_id: str, min_score: int | None = None):
    from api.src.customers.models import Customer

    q = (
        select(CustomerScore, Customer.razon_social, Customer.empresa_vinculada_nombre, Customer.ruc)
        .join(Customer, Customer.id == CustomerScore.customer_id)
        .where(CustomerScore.company_id == uuid.UUID(company_id))
    )
    if min_score is not None:
        q = q.where(CustomerScore.score >= min_score)
    q = q.order_by(CustomerScore.score.asc())
    r = await db.execute(q)
    out = []
    for score, razon_social, empresa_vinculada_nombre, ruc in r.all():
        out.append({
            "id": score.id, "company_id": score.company_id, "customer_id": score.customer_id,
            "customer_nombre": razon_social,
            "customer_ruc": ruc,
            "empresa_vinculada_nombre": empresa_vinculada_nombre,
            "score": score.score, "pago_puntual": score.pago_puntual, "dias_mora_promedio": score.dias_mora_promedio,
            "antiguedad_dias": score.antiguedad_dias, "total_compras": score.total_compras, "total_pagos": score.total_pagos,
            "veces_mora": score.veces_mora, "ultima_actualizacion": score.ultima_actualizacion,
        })
    return out


async def recalculate_all_scores(db: AsyncSession, company_id: str) -> int:
    """Seed/actualiza el score de todos los clientes con historial real en AR
    — sin esto, activar Scoring de a un cliente por vez no escala (443
    clientes reales con documentos en accounts_receivable)."""
    r = await db.execute(
        text("SELECT DISTINCT customer_id FROM accounts_receivable WHERE company_id = :cid"),
        {"cid": company_id},
    )
    customer_ids = [row[0] for row in r.all()]
    for cuid in customer_ids:
        await recalculate_score(db, company_id, str(cuid))
    return len(customer_ids)


async def recalculate_score(db: AsyncSession, company_id: str, customer_id: str):
    cid = company_id
    cuid = customer_id

    # AR real: solo 'pagado'/'pendiente' existen como estado (no 'vencido' —
    # eso se determina via dias_mora > 0 sobre un saldo pendiente).
    ar_r = await db.execute(
        text("SELECT COALESCE(SUM(saldo_pendiente), 0) FROM accounts_receivable WHERE company_id = :cid AND customer_id = :cuid AND estado IN ('pendiente', 'parcial')"),
        {"cid": cid, "cuid": cuid},
    )
    saldo_pendiente = float(ar_r.scalar() or 0)

    ar_count = await db.execute(
        text("SELECT COUNT(*) FROM accounts_receivable WHERE company_id = :cid AND customer_id = :cuid AND estado IN ('pendiente', 'parcial') AND dias_mora > 0"),
        {"cid": cid, "cuid": cuid},
    )
    docs_vencidos = ar_count.scalar() or 0

    # Sale.estado real: solo 'confirmado'/'cancelado' existen (no 'anulado').
    sales_r = await db.execute(
        select(func.coalesce(func.sum(Sale.total), 0)).where(
            Sale.company_id == uuid.UUID(cid),
            Sale.customer_id == uuid.UUID(cuid),
            Sale.estado.in_(VENTA_HECHA),
        )
    )
    total_compras = float(sales_r.scalar() or 0)

    payment_count = await db.execute(
        text("SELECT COUNT(*) FROM accounts_receivable WHERE company_id = :cid AND customer_id = :cuid AND estado = 'pagado'"),
        {"cid": cid, "cuid": cuid},
    )
    total_pagos = payment_count.scalar() or 0
    total_docs = await db.execute(
        text("SELECT COUNT(*) FROM accounts_receivable WHERE company_id = :cid AND customer_id = :cuid"),
        {"cid": cid, "cuid": cuid},
    )
    total_docs_count = total_docs.scalar() or 0

    pago_puntual = 100.0
    if total_docs_count > 0:
        pago_puntual = round(total_pagos / total_docs_count * 100, 2)

    dias_mora_prom = await db.execute(
        text("SELECT COALESCE(AVG(dias_mora), 0) FROM accounts_receivable WHERE company_id = :cid AND customer_id = :cuid AND dias_mora > 0"),
        {"cid": cid, "cuid": cuid},
    )
    dias_mora_promedio = round(float(dias_mora_prom.scalar() or 0), 1)

    antiguity = 0
    first_sale = await db.execute(
        select(Sale.fecha).where(
            Sale.company_id == uuid.UUID(cid),
            Sale.customer_id == uuid.UUID(cuid),
            Sale.estado.in_(VENTA_HECHA),
        ).order_by(Sale.fecha.asc()).limit(1)
    )
    f = first_sale.scalar_one_or_none()
    if f:
        antiguity = (_today() - f.date()).days if hasattr(f, 'date') else 0

    score = 100
    if saldo_pendiente > 0:
        score -= min(int(saldo_pendiente / 100000), 20)
    if docs_vencidos > 0:
        score -= min(docs_vencidos * 5, 30)
    if dias_mora_promedio > 0:
        score -= min(int(dias_mora_promedio / 10), 25)
    if antiguity < 90:
        score -= 10
    elif antiguity > 365:
        score += 5
    if pago_puntual < 50:
        score -= 15
    elif pago_puntual > 90:
        score += 5
    score = max(0, min(100, score))

    r = await db.execute(
        select(CustomerScore).where(
            CustomerScore.company_id == cid,
            CustomerScore.customer_id == cuid,
        )
    )
    existing = r.scalar_one_or_none()
    if existing:
        existing.score = score
        existing.pago_puntual = Decimal(str(pago_puntual))
        existing.dias_mora_promedio = Decimal(str(dias_mora_promedio))
        existing.antiguedad_dias = antiguity
        existing.total_compras = Decimal(str(total_compras))
        existing.total_pagos = Decimal(str(total_pagos))
        existing.veces_mora = docs_vencidos
        existing.ultima_actualizacion = _now()
        sc = existing
    else:
        sc = CustomerScore(
            company_id=cid,
            customer_id=cuid,
            score=score,
            pago_puntual=Decimal(str(pago_puntual)),
            dias_mora_promedio=Decimal(str(dias_mora_promedio)),
            antiguedad_dias=antiguity,
            total_compras=Decimal(str(total_compras)),
            total_pagos=Decimal(str(total_pagos)),
            veces_mora=docs_vencidos,
        )
        db.add(sc)
    await db.flush()
    await db.refresh(sc)
    return sc


# ── EBITDA ────────────────────────────────────────────────────────────────────

async def gastos_del_libro(db: AsyncSession, company_id: str, desde: date, hasta: date, sin: str) -> float:
    """Gastos del período según el libro (cuentas 4 que no son costo de ventas), salvo las que se llaman como `sin` (regex)."""
    r = await db.execute(text("""
        SELECT COALESCE(SUM(CASE WHEN e.tipo = 'debe' THEN e.monto ELSE -e.monto END), 0)
        FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id = e.account_id
        WHERE e.company_id = :c AND COALESCE(e.fecha_doc, e.fecha) BETWEEN :d AND :h AND e.origen_legacy IS DISTINCT FROM 'assientohist'
          AND a.codigo_legacy LIKE '4%' AND a.codigo_legacy NOT LIKE '423%'
          AND CONCAT_WS(' ', a.nombre, a.sector, a.subrubro) !~* :sin"""), {"c": company_id, "d": desde, "h": hasta, "sin": sin})
    return float(r.scalar() or 0)


async def compute_ebitda(db: AsyncSession, company_id: str, month: str | None = None) -> dict:
    cid = uuid.UUID(company_id)

    from api.src.petty_cash.models import Expense

    today = _today()
    current_month = month or today.strftime("%Y-%m")
    year, mes_num = current_month.split("-")
    y, m = int(year), int(mes_num)
    inicio, fin = _month_range(y, m)

    # Ventas netas sin IVA y costo de las mismas lineas: el mismo calculo que el dashboard
    from api.src.reports.service import get_sales_summary
    resumen = await get_sales_summary(db, company_id, inicio, fin)
    ingresos_netos = float(resumen["monto_sin_iva"])
    costo_ventas = float(resumen["costo_total"])

    # Gastos operativos reales: tabla expenses (sincronizada desde fin_gasto del legado),
    # no una adivinanza por texto sobre facturas de proveedor.
    gastos_r = await db.execute(
        select(func.coalesce(func.sum(Expense.monto), 0)).where(
            Expense.company_id == cid,
            Expense.estado != "rechazado",
            Expense.fecha_gasto >= inicio,
            Expense.fecha_gasto <= fin,
        )
    )
    gastos_operativos = float(gastos_r.scalar() or 0)
    if await libro.libro_activo(db, company_id):  # un solo libro: ahí están los sueldos y todo lo que no pasa por caja chica
        gastos_operativos = await gastos_del_libro(db, company_id, inicio, fin, "interes|deprecia|amortiza|impuesto a la renta")

    resultado_bruto = ingresos_netos - costo_ventas
    ebitda = resultado_bruto - gastos_operativos
    margen_ebitda = round((ebitda / ingresos_netos * 100) if ingresos_netos > 0 else 0, 2)

    return {
        "periodo": current_month,
        "ingresos_netos": round(ingresos_netos, 2),
        "costo_ventas": round(costo_ventas, 2),
        "resultado_bruto": round(resultado_bruto, 2),
        "margen_bruto_pct": resumen["margen_bruto_pct"],
        "gastos_operativos": round(gastos_operativos, 2),
        "ebitda": round(ebitda, 2),
        "margen_ebitda": margen_ebitda,
    }


# ── AUTO RECONCILIATION ──────────────────────────────────────────────────────

async def auto_reconcile(db: AsyncSession, company_id: str, bank_account_id: str) -> dict:
    cid = uuid.UUID(company_id)
    baid = uuid.UUID(bank_account_id)

    from api.src.financial.models import BankTransaction, SupplierInvoicePayment
    from api.src.checks.models import Check, CheckEvent

    conciliadas = 0
    monto_conciliado = 0
    detalle = []

    bank_txns = await db.execute(
        select(BankTransaction).where(
            BankTransaction.company_id == cid,
            BankTransaction.bank_account_id == baid,
            BankTransaction.conciliado == False,
        ).order_by(BankTransaction.fecha.desc())
    )
    transactions = list(bank_txns.scalars().all())

    for txn in transactions:
        matched = False
        monto_txn = float(txn.monto)

        if txn.tipo == "credito":
            # 1. Check matching with deposited checks
            ch_q = await db.execute(
                select(Check).where(
                    Check.company_id == cid,
                    Check.estado == "depositado",
                    Check.monto == Decimal(str(monto_txn))
                ).limit(1)
            )
            ch = ch_q.scalar_one_or_none()
            if ch:
                ch.estado = "acreditado"
                ch.updated_at = _now()
                db.add(CheckEvent(
                    check_id=ch.id,
                    estado_anterior="depositado",
                    estado_nuevo="acreditado",
                    motivo=f"Acreditado automáticamente por conciliación bancaria (Txn {txn.referencia or txn.id})",
                ))
                txn.conciliado = True
                txn.fecha_conciliacion = _now()
                matched = True
                conciliadas += 1
                monto_conciliado += monto_txn
                detalle.append({
                    "transaction_id": str(txn.id),
                    "referencia": txn.referencia or "S/Ref",
                    "monto": monto_txn,
                    "matched_with": f"Cheque #{ch.numero} ({ch.titular or 'Librador'})",
                    "tipo": "cheque_acreditado",
                })
                continue

            # 2. Check matching with armored remittances
            rem_q = await db.execute(
                text("""
                    SELECT id, transportadora, precinto_bolsa FROM treasury_vault_movements
                    WHERE company_id = :cid AND tipo = 'egreso_remesa_blindado' AND estado = 'en_transito'
                    AND monto = :monto
                    LIMIT 1
                """),
                {"cid": cid, "monto": monto_txn}
            )
            rem = rem_q.fetchone()
            if rem:
                await db.execute(
                    text("UPDATE treasury_vault_movements SET estado = 'acreditado_banco', updated_at = NOW() WHERE id = :id"),
                    {"id": rem.id}
                )
                txn.conciliado = True
                txn.fecha_conciliacion = _now()
                matched = True
                conciliadas += 1
                monto_conciliado += monto_txn
                detalle.append({
                    "transaction_id": str(txn.id),
                    "referencia": txn.referencia or "S/Ref",
                    "monto": monto_txn,
                    "matched_with": f"Remesa Blindada {rem.transportadora} (Precinto {rem.precinto_bolsa})",
                    "tipo": "remesa_blindada",
                })
                continue

            # 3. Check matching with accounts receivable invoices
            ar_q = await db.execute(
                text("""
                    SELECT id, monto_original FROM accounts_receivable
                    WHERE company_id = :cid AND estado IN ('pendiente', 'parcial')
                    AND ABS(COALESCE(monto_original, 0) - :monto) < 1000
                    LIMIT 5
                """),
                {"cid": company_id, "monto": monto_txn},
            )
            ar_docs = ar_q.fetchall()
            for ar in ar_docs:
                if abs(float(ar[1]) - monto_txn) < 1000:
                    txn.invoice_id = uuid.UUID(ar[0])
                    txn.conciliado = True
                    txn.fecha_conciliacion = _now()
                    matched = True
                    conciliadas += 1
                    monto_conciliado += monto_txn
                    detalle.append({
                        "transaction_id": str(txn.id),
                        "referencia": txn.referencia or "S/Ref",
                        "monto": monto_txn,
                        "matched_with": f"Factura AR #{str(ar[0])[:8]}",
                        "tipo": "cobro_factura",
                    })
                    break

        elif txn.tipo == "debito":
            # Check matching with supplier payments
            pay_q = await db.execute(
                select(SupplierInvoicePayment).where(
                    SupplierInvoicePayment.monto == Decimal(str(monto_txn)),
                ).limit(5)
            )
            payments = list(pay_q.scalars().all())
            for p in payments:
                if abs(float(p.monto) - monto_txn) < 1000:
                    txn.invoice_id = p.invoice_id
                    txn.conciliado = True
                    txn.fecha_conciliacion = _now()
                    matched = True
                    conciliadas += 1
                    monto_conciliado += monto_txn
                    detalle.append({
                        "transaction_id": str(txn.id),
                        "referencia": txn.referencia or "S/Ref",
                        "monto": monto_txn,
                        "matched_with": f"Pago a Proveedor #{str(p.id)[:8]}",
                        "tipo": "pago_proveedor",
                    })
                    break

    await db.commit()
    return {
        "transacciones_evaluadas": len(transactions),
        "conciliadas_exitosas": conciliadas,
        "monto_conciliado_total": monto_conciliado,
        "pendientes_revision": len(transactions) - conciliadas,
        "detalle": detalle,
    }


async def get_consolidated_dashboard(db: AsyncSession, company_id: str) -> dict:
    cid = uuid.UUID(company_id)
    today = _today()

    from api.src.financial.models import BankAccount, SupplierInvoice
    from api.src.credit_accounts.models import CreditAccount
    from api.src.sales.models import Sale

    ar_q = await db.execute(
        text("SELECT COALESCE(SUM(saldo_pendiente), 0) FROM accounts_receivable WHERE company_id = :cid AND estado IN ('pendiente', 'parcial', 'vencido')"),
        {"cid": company_id},
    )
    ar_total = float(ar_q.scalar() or 0)

    ap_q = await db.execute(
        select(func.coalesce(func.sum(SupplierInvoice.saldo_pendiente), 0)).where(
            SupplierInvoice.company_id == cid,
            SupplierInvoice.estado.in_(["pendiente", "aprobada", "parcial"]),
        )
    )
    ap_total = float(ap_q.scalar() or 0)

    bank_q = await db.execute(
        select(func.coalesce(func.sum(BankAccount.saldo_actual), 0)).where(
            BankAccount.company_id == cid, BankAccount.activo == True,
        )
    )
    saldo_bancario = float(bank_q.scalar() or 0)

    liquidity = round(saldo_bancario / ap_total, 2) if ap_total > 0 else 999.0
    quick_ratio = round((saldo_bancario + ar_total) / ap_total, 2) if ap_total > 0 else 999.0

    ar_aging_q = await db.execute(
        text("""
            SELECT customer_id, estado, SUM(saldo_pendiente) as monto
            FROM accounts_receivable
            WHERE company_id = :cid AND estado IN ('pendiente', 'parcial', 'vencido')
            GROUP BY customer_id, estado
        """),
        {"cid": company_id},
    )
    ar_aging = []
    for row in ar_aging_q:
        ar_aging.append({"customer_id": str(row[0]), "estado": row[1], "monto": float(row[2] or 0)})

    ap_aging_case = case(
        (SupplierInvoice.fecha_vencimiento < today, "vencido"),
        else_="por_vencer"
    )
    ap_aging_q = await db.execute(
        select(
            ap_aging_case.label("estado"),
            func.sum(SupplierInvoice.saldo_pendiente).label("monto"),
        ).where(
            SupplierInvoice.company_id == cid,
            SupplierInvoice.estado.in_(["pendiente", "aprobada", "parcial"]),
        ).group_by(ap_aging_case)
    )
    ap_aging = [{"estado": row.estado, "monto": float(row.monto or 0)} for row in ap_aging_q.fetchall()]

    ebitda = 0
    ebitda_margin = 0
    ing_mes = 0
    gas_mes = 0
    current_period = today.strftime("%Y-%m")
    ebitda_data = await compute_ebitda(db, company_id, current_period)
    if ebitda_data:
        ebitda = ebitda_data["ebitda"]
        ebitda_margin = ebitda_data["margen_ebitda"]
        ing_mes = ebitda_data["ingresos_netos"]
        gas_mes = ebitda_data["gastos_operativos"]

    proy_30 = saldo_bancario + (ing_mes * 0.8) - (gas_mes * 0.9)
    proy_60 = proy_30 + (ing_mes * 0.7) - (gas_mes * 0.85)
    proy_90 = proy_60 + (ing_mes * 0.6) - (gas_mes * 0.8)

    ventas_anual_q = await db.execute(
        select(func.coalesce(func.sum(Sale.total), 0)).where(
            Sale.company_id == cid,
            Sale.estado.in_(VENTA_HECHA),
            func.date(Sale.fecha) >= date(today.year - 1, today.month, 1),
        )
    )
    ventas_anuales = float(ventas_anual_q.scalar() or 0)
    rotacion_cartera = round(365 / (ventas_anuales / ar_total), 1) if ventas_anuales > 0 and ar_total > 0 else 0
    rotacion_prov = round(365 / (ventas_anuales / ap_total), 1) if ventas_anuales > 0 and ap_total > 0 else 0
    ciclo_efectivo = round(rotacion_cartera - rotacion_prov, 1)

    scoring_q = await db.execute(
        select(func.avg(CustomerScore.score)).where(CustomerScore.company_id == cid)
    )
    scoring_prom = round(float(scoring_q.scalar() or 0), 1)

    ret_q = await db.execute(
        select(func.count()).where(
            WithholdingDocument.company_id == cid,
            WithholdingDocument.estado == "pendiente",
        )
    )
    ret_pend = ret_q.scalar() or 0

    coll_q = await db.execute(
        select(func.count()).where(
            CollectionAction.company_id == cid,
            CollectionAction.fecha >= today,
        )
    )
    coll_pend = coll_q.scalar() or 0

    weeks_q = await db.execute(
        select(func.count()).where(
            AccountingPeriod.company_id == cid,
            AccountingPeriod.estado == "abierto",
        )
    )
    accounting_weeks = weeks_q.scalar() or 0

    return {
        "liquidez": liquidity,
        "liquidez_rapida": quick_ratio,
        "ebitda": round(ebitda, 2),
        "margen_ebitda": ebitda_margin,
        "resultado_neto": round(ing_mes - gas_mes, 2),
        "total_por_cobrar": round(ar_total, 2),
        "total_por_pagar": round(ap_total, 2),
        "saldo_bancario": round(saldo_bancario, 2),
        "proyeccion_30d": round(proy_30, 2),
        "proyeccion_60d": round(proy_60, 2),
        "proyeccion_90d": round(proy_90, 2),
        "rotacion_cartera_dias": rotacion_cartera,
        "rotacion_proveedores_dias": rotacion_prov,
        "ciclo_efectivo_dias": ciclo_efectivo,
        "ar_aging": ar_aging,
        "ap_aging": ap_aging,
        "ingresos_del_mes": round(ing_mes, 2),
        "gastos_del_mes": round(gas_mes, 2),
        "retenciones_pendientes": ret_pend,
        "colecciones_pendientes": coll_pend,
        "scoring_promedio": scoring_prom,
        "accounting_weeks": accounting_weeks,
    }
