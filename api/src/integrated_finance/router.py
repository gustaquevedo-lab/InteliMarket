"""Integrated Financial Management API — Retenciones, Cierre Contable, Conciliación, Scoring, EBITDA"""

from fastapi import APIRouter, Depends, HTTPException, Query, status, Path
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.common.company import datos_empresa
from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.integrated_finance.schemas import (
    WithholdingConfigCreate, WithholdingConfigUpdate, WithholdingConfigResponse,
    WithholdingDocumentCreate, WithholdingDocumentResponse, WithholdingDashboard,
    AccountPlanCreate, AccountPlanResponse,
    AccountingPeriodCreate, AccountingPeriodResponse,
    AccountingEntryCreate, AccountingEntryResponse,
    ManualEntryCreate, ManualEntryResponse,
    PeriodReopenBody,
    EntryReversalBody, EntryReversalResponse,
    CollectionActionCreate, CollectionActionResponse,
    CustomerScoreResponse, EbitdaResponse,
    AutoReconcileResult, ConsolidatedDashboard,
    CashReconciliationResponse, PnlReconciliationResponse,
)
from api.src.sales_orders.permisos import CONTROL_ESTRICTO, regla_empresa, tiene_permiso
from api.src.integrated_finance import service, auto_posting, pdf_reports, libro
from datetime import date
from fastapi.responses import StreamingResponse
from sqlalchemy import text
import uuid

router = APIRouter(prefix="/api/v1/integrated-finance", tags=["integrated-finance"], dependencies=[Depends(require_auth)])

_LEDGER_ROLES = {"Finanzas", "Gerente"}


async def _require_ledger_role(db: AsyncSession, user: dict):
    """Cargar el plan de cuentas, abrir/cerrar periodos y postear asientos son
    acciones contables sensibles -- antes este router no tenia NINGUN control
    de auth ni de rol (company_id llegaba como query param sin validar).
    Se restringe a Finanzas/Gerente, mismo patron ya usado en Caja Chica y AP."""
    from api.src.rbac.service import get_user_roles

    roles = {r["role_name"] for r in await get_user_roles(db, uuid.UUID(user["id"]), uuid.UUID(user["tenant_id"]))}
    if roles & _LEDGER_ROLES:
        return
    # Con control estricto manda el permiso, que es lo que tiene el rol Contabilidad (09-16)
    if not (await regla_empresa(db, user["company_id"], CONTROL_ESTRICTO) and await tiene_permiso(db, user, "accounting:write")):
        raise HTTPException(status_code=403, detail="Se requiere rol Finanzas o Gerente para esta acción contable")


async def _get_company(db: AsyncSession, company_id: str) -> dict:
    return await datos_empresa(db, company_id)


def _pdf_response(pdf_bytes: bytes, filename: str) -> StreamingResponse:
    return StreamingResponse(
        iter([pdf_bytes]),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={filename}", "Content-Length": str(len(pdf_bytes))},
    )


@router.get("/accounting/pnl/{period_id}/pdf")
async def get_pnl_pdf(period_id: str, company_id: str = Query(...), db: AsyncSession = Depends(get_db)):
    pnl = await service.get_pnl(db, company_id, period_id)
    company = await _get_company(db, company_id)
    pdf_bytes = pdf_reports.generate_pnl_pdf(company, pnl)
    return _pdf_response(pdf_bytes, f"estado_resultados_{pnl.get('periodo', period_id[:8])}.pdf")


@router.get("/accounting/trial-balance/{period_id}/pdf")
async def get_trial_balance_pdf(period_id: str, company_id: str = Query(...), db: AsyncSession = Depends(get_db)):
    tb = await service.get_trial_balance(db, company_id, period_id)
    company = await _get_company(db, company_id)
    pdf_bytes = pdf_reports.generate_trial_balance_pdf(company, tb)
    return _pdf_response(pdf_bytes, f"balance_comprobacion_{tb.get('periodo', period_id[:8])}.pdf")


@router.get("/statement/customer/{customer_id}/pdf")
async def get_customer_statement_pdf(customer_id: str, company_id: str = Query(...), db: AsyncSession = Depends(get_db)):
    cust_r = await db.execute(text("SELECT razon_social, ruc FROM customers WHERE id = :id"), {"id": customer_id})
    cust = cust_r.first()
    if not cust:
        raise HTTPException(404, "Cliente no encontrado")

    docs_r = await db.execute(
        text("""
            SELECT numero_documento, fecha_emision, fecha_vencimiento, monto_original, saldo_pendiente, dias_mora
            FROM accounts_receivable
            WHERE company_id = :cid AND customer_id = :cust_id AND estado IN ('pendiente', 'parcial')
            ORDER BY fecha_vencimiento
        """),
        {"cid": company_id, "cust_id": customer_id},
    )
    documentos = [
        {
            "numero": r.numero_documento or "-",
            "fecha_emision": r.fecha_emision.isoformat() if r.fecha_emision else "-",
            "fecha_vencimiento": r.fecha_vencimiento.isoformat() if r.fecha_vencimiento else "-",
            "monto_original": float(r.monto_original or 0),
            "saldo_pendiente": float(r.saldo_pendiente or 0),
            "dias_mora": r.dias_mora,
        }
        for r in docs_r.all()
    ]
    company = await _get_company(db, company_id)
    pdf_bytes = pdf_reports.generate_account_statement_pdf(
        company, {"nombre": cust.razon_social, "ruc": cust.ruc}, "cliente", documentos
    )
    return _pdf_response(pdf_bytes, f"estado_cuenta_cliente_{customer_id[:8]}.pdf")


@router.get("/statement/supplier/{supplier_id}/pdf")
async def get_supplier_statement_pdf(supplier_id: str, company_id: str = Query(...), db: AsyncSession = Depends(get_db)):
    sup_r = await db.execute(text("SELECT razon_social, ruc FROM suppliers WHERE id = :id"), {"id": supplier_id})
    sup = sup_r.first()
    if not sup:
        raise HTTPException(404, "Proveedor no encontrado")

    docs_r = await db.execute(
        text("""
            SELECT numero_factura, fecha_emision, fecha_vencimiento, total, saldo_pendiente
            FROM supplier_invoices
            WHERE company_id = :cid AND supplier_id = :sup_id AND estado = 'pendiente'
            ORDER BY fecha_vencimiento
        """),
        {"cid": company_id, "sup_id": supplier_id},
    )
    documentos = [
        {
            "numero": r.numero_factura or "-",
            "fecha_emision": r.fecha_emision.isoformat() if r.fecha_emision else "-",
            "fecha_vencimiento": r.fecha_vencimiento.isoformat() if r.fecha_vencimiento else "-",
            "monto_original": float(r.total or 0),
            "saldo_pendiente": float(r.saldo_pendiente or 0),
            "dias_mora": None,
        }
        for r in docs_r.all()
    ]
    company = await _get_company(db, company_id)
    pdf_bytes = pdf_reports.generate_account_statement_pdf(
        company, {"nombre": sup.razon_social, "ruc": sup.ruc}, "proveedor", documentos
    )
    return _pdf_response(pdf_bytes, f"estado_cuenta_proveedor_{supplier_id[:8]}.pdf")


@router.post("/accounting/auto-post")
async def run_auto_posting(
    company_id: str = Query(...),
    desde: date = Query(...),
    hasta: date = Query(...),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Postea automaticamente asientos contables desde ventas/compras/pagos/
    cobros/nomina reales para el rango dado. Idempotente: correr de nuevo
    sobre un rango ya posteado no duplica asientos."""
    await _require_ledger_role(db, user)
    return await auto_posting.run_auto_posting(db, company_id, desde, hasta)


async def _get_company(db: AsyncSession, company_id: str) -> dict:
    return await datos_empresa(db, company_id)


def _pdf_response(pdf_bytes: bytes, filename: str) -> StreamingResponse:
    return StreamingResponse(
        iter([pdf_bytes]),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={filename}", "Content-Length": str(len(pdf_bytes))},
    )


@router.get("/accounting/pnl/{period_id}/pdf")
async def get_pnl_pdf(period_id: str, company_id: str = Query(...), db: AsyncSession = Depends(get_db)):
    pnl = await service.get_pnl(db, company_id, period_id)
    company = await _get_company(db, company_id)
    pdf_bytes = pdf_reports.generate_pnl_pdf(company, pnl)
    return _pdf_response(pdf_bytes, f"estado_resultados_{pnl.get('periodo', period_id[:8])}.pdf")


@router.get("/accounting/trial-balance/{period_id}/pdf")
async def get_trial_balance_pdf(period_id: str, company_id: str = Query(...), db: AsyncSession = Depends(get_db)):
    tb = await service.get_trial_balance(db, company_id, period_id)
    company = await _get_company(db, company_id)
    pdf_bytes = pdf_reports.generate_trial_balance_pdf(company, tb)
    return _pdf_response(pdf_bytes, f"balance_comprobacion_{tb.get('periodo', period_id[:8])}.pdf")


@router.get("/statement/customer/{customer_id}/pdf")
async def get_customer_statement_pdf(customer_id: str, company_id: str = Query(...), db: AsyncSession = Depends(get_db)):
    cust_r = await db.execute(text("SELECT razon_social, ruc FROM customers WHERE id = :id"), {"id": customer_id})
    cust = cust_r.first()
    if not cust:
        raise HTTPException(404, "Cliente no encontrado")

    docs_r = await db.execute(
        text("""
            SELECT numero_documento, fecha_emision, fecha_vencimiento, monto_original, saldo_pendiente, dias_mora
            FROM accounts_receivable
            WHERE company_id = :cid AND customer_id = :cust_id AND estado IN ('pendiente', 'parcial')
            ORDER BY fecha_vencimiento
        """),
        {"cid": company_id, "cust_id": customer_id},
    )
    documentos = [
        {
            "numero": r.numero_documento or "-",
            "fecha_emision": r.fecha_emision.isoformat() if r.fecha_emision else "-",
            "fecha_vencimiento": r.fecha_vencimiento.isoformat() if r.fecha_vencimiento else "-",
            "monto_original": float(r.monto_original or 0),
            "saldo_pendiente": float(r.saldo_pendiente or 0),
            "dias_mora": r.dias_mora,
        }
        for r in docs_r.all()
    ]
    company = await _get_company(db, company_id)
    pdf_bytes = pdf_reports.generate_account_statement_pdf(
        company, {"nombre": cust.razon_social, "ruc": cust.ruc}, "cliente", documentos
    )
    return _pdf_response(pdf_bytes, f"estado_cuenta_cliente_{customer_id[:8]}.pdf")


@router.get("/statement/supplier/{supplier_id}/pdf")
async def get_supplier_statement_pdf(supplier_id: str, company_id: str = Query(...), db: AsyncSession = Depends(get_db)):
    sup_r = await db.execute(text("SELECT razon_social, ruc FROM suppliers WHERE id = :id"), {"id": supplier_id})
    sup = sup_r.first()
    if not sup:
        raise HTTPException(404, "Proveedor no encontrado")

    docs_r = await db.execute(
        text("""
            SELECT numero_factura, fecha_emision, fecha_vencimiento, total, saldo_pendiente
            FROM supplier_invoices
            WHERE company_id = :cid AND supplier_id = :sup_id AND estado = 'pendiente'
            ORDER BY fecha_vencimiento
        """),
        {"cid": company_id, "sup_id": supplier_id},
    )
    documentos = [
        {
            "numero": r.numero_factura or "-",
            "fecha_emision": r.fecha_emision.isoformat() if r.fecha_emision else "-",
            "fecha_vencimiento": r.fecha_vencimiento.isoformat() if r.fecha_vencimiento else "-",
            "monto_original": float(r.total or 0),
            "saldo_pendiente": float(r.saldo_pendiente or 0),
            "dias_mora": None,
        }
        for r in docs_r.all()
    ]
    company = await _get_company(db, company_id)
    pdf_bytes = pdf_reports.generate_account_statement_pdf(
        company, {"nombre": sup.razon_social, "ruc": sup.ruc}, "proveedor", documentos
    )
    return _pdf_response(pdf_bytes, f"estado_cuenta_proveedor_{supplier_id[:8]}.pdf")


@router.post("/accounting/auto-post")
async def run_auto_posting(
    company_id: str = Query(...),
    desde: date = Query(...),
    hasta: date = Query(...),
    db: AsyncSession = Depends(get_db),
):
    """Postea automaticamente asientos contables desde ventas/compras/pagos/
    cobros/nomina reales para el rango dado. Idempotente: correr de nuevo
    sobre un rango ya posteado no duplica asientos."""
    return await auto_posting.run_auto_posting(db, company_id, desde, hasta)


# ── WITHHOLDING CONFIG ───────────────────────────────────────────────────────

@router.get("/withholding/configs", response_model=list[WithholdingConfigResponse])
async def list_withholding_configs(
    company_id: str = Query(),
    tipo: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_withholding_configs(db, company_id, tipo)


@router.post("/withholding/configs", response_model=WithholdingConfigResponse, status_code=status.HTTP_201_CREATED)
async def create_withholding_config(body: WithholdingConfigCreate, db: AsyncSession = Depends(get_db)):
    return await service.create_withholding_config(db, body)


@router.put("/withholding/configs/{config_id}", response_model=WithholdingConfigResponse)
async def update_withholding_config(config_id: str, body: WithholdingConfigUpdate, db: AsyncSession = Depends(get_db)):
    result = await service.update_withholding_config(db, config_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="Configuración no encontrada")
    return result


@router.get("/withholding/dashboard", response_model=WithholdingDashboard)
async def get_withholding_dashboard(company_id: str = Query(), db: AsyncSession = Depends(get_db)):
    return await service.get_withholding_dashboard(db, company_id)


# ── WITHHOLDING DOCUMENTS ────────────────────────────────────────────────────

@router.get("/withholding/documents", response_model=list[WithholdingDocumentResponse])
async def list_withholding_documents(
    company_id: str = Query(),
    tipo: str | None = Query(None),
    estado: str | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_withholding_documents(db, company_id, tipo, estado, limit, offset)


@router.post("/withholding/documents", response_model=WithholdingDocumentResponse, status_code=status.HTTP_201_CREATED)
async def create_withholding_document(body: WithholdingDocumentCreate, user_id: str | None = Query(None), db: AsyncSession = Depends(get_db)):
    result = await service.create_withholding_document(db, body, user_id)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo generar. Verifique configuración de retención para el proveedor")
    return result


@router.post("/withholding/documents/{doc_id}/approve", response_model=WithholdingDocumentResponse)
async def approve_withholding_document(doc_id: str, db: AsyncSession = Depends(get_db)):
    result = await service.approve_withholding_document(db, doc_id)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo aprobar. El documento debe estar pendiente")
    return result


# ── ACCOUNT PLAN ──────────────────────────────────────────────────────────────

@router.get("/account-plan", response_model=list[AccountPlanResponse])
async def list_account_plans(company_id: str = Query(), db: AsyncSession = Depends(get_db)):
    return await service.list_account_plans(db, company_id)


@router.post("/account-plan", response_model=AccountPlanResponse, status_code=status.HTTP_201_CREATED)
async def create_account_plan(body: AccountPlanCreate, db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    await _require_ledger_role(db, user)
    return await service.create_account_plan(db, body)


# ── ACCOUNTING PERIODS ────────────────────────────────────────────────────────

@router.get("/accounting/periods", response_model=list[AccountingPeriodResponse])
async def list_accounting_periods(company_id: str = Query(), db: AsyncSession = Depends(get_db)):
    return await service.list_accounting_periods(db, company_id)


@router.post("/accounting/periods", response_model=AccountingPeriodResponse, status_code=status.HTTP_201_CREATED)
async def open_accounting_period(body: AccountingPeriodCreate, db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    await _require_ledger_role(db, user)
    return await service.open_accounting_period(db, body)


@router.post("/accounting/periods/{period_id}/close", response_model=AccountingPeriodResponse)
async def close_accounting_period(period_id: str, db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    await _require_ledger_role(db, user)
    result = await service.close_accounting_period(db, period_id, user["id"])
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo cerrar. El período debe estar abierto")
    return result


@router.post("/accounting/periods/{period_id}/reopen", response_model=AccountingPeriodResponse)
async def reopen_accounting_period(period_id: str, body: PeriodReopenBody, db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    """Reabrir un periodo cerrado -- accion excepcional, gateada solo a
    Gerente (no Finanzas), y con motivo obligatorio para dejar rastro de
    por que se reabrio algo que ya se habia dado por definitivo."""
    from api.src.rbac.service import get_user_roles

    roles = {r["role_name"] for r in await get_user_roles(db, uuid.UUID(user["id"]), uuid.UUID(user["tenant_id"]))}
    if "Gerente" not in roles:
        raise HTTPException(status_code=403, detail="Se requiere rol Gerente para reabrir un período contable")

    result = await service.reopen_accounting_period(db, period_id, user["id"], body.motivo)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result["period"]


# ── ACCOUNTING ENTRIES ───────────────────────────────────────────────────────

@router.get("/accounting/entries", response_model=list[AccountingEntryResponse])
async def list_accounting_entries(
    company_id: str = Query(),
    period_id: str = Query(),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import select
    from api.src.integrated_finance.models import AccountingEntry as AEModel
    import uuid
    q = select(AEModel).where(
        AEModel.company_id == uuid.UUID(company_id),
        AEModel.period_id == uuid.UUID(period_id),
    ).order_by(AEModel.fecha.desc()).offset(offset).limit(limit)
    r = await db.execute(q)
    return list(r.scalars().all())


@router.get("/accounting/journal")
async def list_journal(
    fecha_desde: date = Query(), fecha_hasta: date = Query(), search: str = Query("", max_length=60),
    limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db), user=Depends(require_auth),
):
    """Libro diario (09-01): un renglón por comprobante, del libro que leen los informes."""
    return await libro.diario(db, user["company_id"], fecha_desde, fecha_hasta, search, limit, offset)


@router.get("/accounting/journal/{clave}")
async def get_journal_entry(clave: str, db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    try:
        lineas = await libro.comprobante(db, user["company_id"], clave)
    except ValueError:
        lineas = []
    if not lineas:
        raise HTTPException(status_code=404, detail="Comprobante no encontrado")
    return lineas


@router.post("/accounting/entries", response_model=AccountingEntryResponse, status_code=status.HTTP_201_CREATED)
async def post_accounting_entry(body: AccountingEntryCreate, db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    """Regla 09-05: no se permite grabar una línea contable suelta sin balancear."""
    raise HTTPException(
        status_code=400,
        detail="No se permite registrar una línea contable suelta. Utilice POST /accounting/entries/manual con asiento balanceado (Debe == Haber).",
    )


@router.post("/accounting/entries/manual", response_model=ManualEntryResponse, status_code=status.HTTP_201_CREATED)
async def create_manual_entry(
    body: ManualEntryCreate,
    company_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Asiento manual real de partida doble -- hasta ahora un contador no
    tenia forma de cargar un ajuste, una apertura o una depreciacion: solo
    existian los asientos automaticos de auto_posting.py. Requiere que las
    lineas balanceen (debe == haber) y que la cuenta acepte asientos
    directos (no sea una cuenta de agrupacion)."""
    await _require_ledger_role(db, user)
    result = await service.create_manual_entry(db, company_id, body, user["id"])
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.post("/accounting/entries/{asiento_numero}/reverse", response_model=EntryReversalResponse, status_code=status.HTTP_201_CREATED)
async def reverse_accounting_entry(
    asiento_numero: str,
    body: EntryReversalBody,
    company_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Reverso real de un asiento (manual o automático) -- crea un asiento
    nuevo con las líneas invertidas, sin tocar el original. No se puede
    reversar un asiento que ya fue reversado."""
    await _require_ledger_role(db, user)
    result = await service.reverse_accounting_entry(db, company_id, asiento_numero, user["id"], body.motivo)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.get("/accounting/trial-balance", response_model=dict)
async def get_trial_balance(
    company_id: str = Query(),
    period_id: str = Query(),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_trial_balance(db, company_id, period_id)


@router.get("/accounting/pnl", response_model=dict)
async def get_pnl(
    company_id: str = Query(),
    period_id: str = Query(),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_pnl(db, company_id, period_id)


# ── COLLECTION ACTIONS ───────────────────────────────────────────────────────

@router.get("/collection", response_model=list[CollectionActionResponse])
async def list_collection_actions(
    company_id: str = Query(),
    customer_id: str | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_collection_actions(db, company_id, customer_id, limit, offset)


@router.post("/collection", response_model=CollectionActionResponse, status_code=status.HTTP_201_CREATED)
async def create_collection_action(body: CollectionActionCreate, user_id: str | None = Query(None), db: AsyncSession = Depends(get_db)):
    return await service.create_collection_action(db, body, user_id)


@router.get("/collection/dashboard", response_model=dict)
async def get_collection_dashboard(company_id: str = Query(), db: AsyncSession = Depends(get_db)):
    return await service.get_collection_dashboard(db, company_id)


# ── CUSTOMER SCORING ─────────────────────────────────────────────────────────

@router.get("/scoring", response_model=list[CustomerScoreResponse])
async def list_customer_scores(
    company_id: str = Query(),
    min_score: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_customer_scores(db, company_id, min_score)


@router.get("/scoring/{customer_id}", response_model=CustomerScoreResponse)
async def get_customer_score(company_id: str = Query(), customer_id: str = Path(), db: AsyncSession = Depends(get_db)):
    result = await service.get_customer_score(db, company_id, customer_id)
    if not result:
        raise HTTPException(status_code=404, detail="Score no encontrado. Recalcule primero")
    return result


@router.post("/scoring/{customer_id}/recalculate", response_model=CustomerScoreResponse)
async def recalculate_score(
    company_id: str = Query(),
    customer_id: str = Path(),
    db: AsyncSession = Depends(get_db),
):
    return await service.recalculate_score(db, company_id, customer_id)


@router.post("/scoring/recalculate-all")
async def recalculate_all_scores(company_id: str = Query(), db: AsyncSession = Depends(get_db)):
    count = await service.recalculate_all_scores(db, company_id)
    return {"clientes_recalculados": count}


# ── EBITDA ────────────────────────────────────────────────────────────────────

@router.get("/ebitda", response_model=EbitdaResponse)
async def get_ebitda(
    company_id: str = Query(),
    periodo: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    return await service.compute_ebitda(db, company_id, periodo)


# ── AUTO RECONCILIATION ──────────────────────────────────────────────────────

@router.post("/reconciliation/auto", response_model=AutoReconcileResult)
async def auto_reconcile(
    company_id: str = Query(),
    bank_account_id: str = Query(),
    db: AsyncSession = Depends(get_db),
):
    return await service.auto_reconcile(db, company_id, bank_account_id)


# ── CONSOLIDATED DASHBOARD ────────────────────────────────────────────────────

@router.get("/dashboard", response_model=ConsolidatedDashboard)
async def get_consolidated_dashboard(company_id: str = Query(), db: AsyncSession = Depends(get_db)):
    return await service.get_consolidated_dashboard(db, company_id)


# ── Integración de silos (Fase 4) ────────────────────────────────────────────

@router.get("/reconciliation/cash", response_model=CashReconciliationResponse)
async def get_cash_reconciliation(company_id: str = Query(), db: AsyncSession = Depends(get_db)):
    return await service.get_cash_reconciliation(db, company_id)


@router.get("/reconciliation/pnl", response_model=dict)
async def get_pnl_reconciliation(company_id: str = Query(), period_id: str = Query(), db: AsyncSession = Depends(get_db)):
    result = await service.get_pnl_reconciliation(db, company_id, period_id)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.get("/accounting/ledger", response_model=dict)
async def get_ledger(
    account_code: str = Query(...),
    fecha_desde: date = Query(...),
    fecha_hasta: date = Query(...),
    use_fecha_doc: bool = Query(True),
    company_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    try:
        return await service.get_ledger_by_account(
            db, company_id or user["company_id"], account_code, fecha_desde, fecha_hasta, use_fecha_doc=use_fecha_doc
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/accounting/ledger/export")
async def export_ledger(
    account_code: str = Query(...),
    fecha_desde: date = Query(...),
    fecha_hasta: date = Query(...),
    company_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Regla 09-18: el mayor de una cuenta a Excel."""
    from io import BytesIO
    from openpyxl import Workbook
    m = await get_ledger(account_code, fecha_desde, fecha_hasta, True, company_id, db, user)
    wb = Workbook()
    h = wb.active
    h.title = f"Mayor {account_code}"[:31]
    h.append([f"{account_code} {m.get('nombre') or ''}".strip(), f"{fecha_desde:%d/%m/%Y} a {fecha_hasta:%d/%m/%Y}"])
    h.append(["Fecha", "Asiento", "Documento", "Concepto", "Debe", "Haber", "Saldo"])
    h.append([None, None, None, "Saldo anterior", None, None, m["saldo_anterior"]])
    for x in m["movimientos"]:
        h.append([date.fromisoformat(x["fecha"]), x["grupo_comprobante"], x["numero_documento"], x["concepto"], x["debe"], x["haber"], x["saldo"]])
    for c, ancho in zip("ABCDEFG", (12, 12, 18, 50, 16, 16, 18)):
        h.column_dimensions[c].width = ancho
    b = BytesIO()
    wb.save(b)
    return StreamingResponse(
        iter([b.getvalue()]), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="Mayor_{fecha_desde}_{fecha_hasta}.xlsx"'},
    )


@router.get("/accounting/balance-sheet", response_model=dict)
async def get_balance_sheet(
    fecha_corte: date = Query(...),
    company_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_balance_sheet(db, company_id or user["company_id"], fecha_corte)


@router.get("/accounting/reconciliation", response_model=dict)
async def get_control_reconciliation(
    fecha_corte: date = Query(...),
    company_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    from api.src.integrated_finance import conciliacion
    return await conciliacion.conciliar(db, company_id or user["company_id"], fecha_corte)


@router.get("/accounting/diary/export")
async def export_diary(
    fecha_desde: date = Query(...),
    fecha_hasta: date = Query(...),
    company_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Regla 09-17: libro diario por rango a Excel."""
    contenido = await libro.diario_xlsx(db, company_id or user["company_id"], fecha_desde, fecha_hasta)
    return StreamingResponse(
        iter([contenido]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="Asientos_{fecha_desde}_{fecha_hasta}.xlsx"'},
    )


@router.get("/accounting/disponibilidades")
async def get_disponibilidades(
    fecha_desde: date = Query(), fecha_hasta: date = Query(), db: AsyncSession = Depends(get_db), user=Depends(require_auth),
):
    """Cajas y bancos por mes (05-25)."""
    if fecha_hasta < fecha_desde or (fecha_hasta - fecha_desde).days > 366:
        raise HTTPException(status_code=400, detail="El rango máximo es de un año")
    return await libro.disponibilidades(db, user["company_id"], fecha_desde, fecha_hasta)


@router.get("/accounting/controles")
async def get_controles_libro(
    fecha_desde: date = Query(), fecha_hasta: date = Query(), db: AsyncSession = Depends(get_db), user=Depends(require_auth),
):
    """Descuadrados, sin cuenta, probables duplicados y documentos sin asiento de un rango (09-14)."""
    if (fecha_hasta - fecha_desde).days > 366:
        raise HTTPException(status_code=400, detail="El rango máximo es de un año")
    return await libro.controles(db, user["company_id"], fecha_desde, fecha_hasta)


@router.post("/accounting/journal/{clave}/regenerar")
async def regenerar_asiento(clave: str, body: EntryReversalBody, db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    """Rehace el asiento desde su documento (09-14)."""
    await _require_ledger_role(db, user)
    tipo, _, doc = clave.partition(":")
    if not body.motivo.strip():
        raise HTTPException(status_code=400, detail="Escribí el motivo")
    try:
        res = await libro.regenerar(db, user["company_id"], tipo, uuid.UUID(doc), body.motivo.strip())
    except (ValueError, libro.CuentaFaltante, libro.PeriodoCerrado) as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(e) if doc else "Ese asiento no sale de un documento: se corrige reversándolo")
    await db.commit()
    return res


@router.get("/accounting/pendientes")
async def list_asientos_pendientes(
    company_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Operaciones que no pudieron asentar (falta una cuenta o el periodo esta cerrado)."""
    return await libro.listar_pendientes(db, company_id or user["company_id"])


@router.post("/accounting/pendientes/reintentar")
async def reintentar_asientos_pendientes(db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    await _require_ledger_role(db, user)
    res = await libro.reintentar_pendientes(db, user["company_id"])
    await db.commit()
    return res
