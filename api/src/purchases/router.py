"""Purchases API router — suppliers, orders, receipts, requisitions, contracts, forecasting, suggestions, budgets, reports"""

import json
import logging
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status, UploadFile, File, Form
from fastapi.responses import StreamingResponse
from sqlalchemy import text, select, delete
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

from api.src.db import get_db
from api.src.auth.middleware import require_auth, get_current_user
from api.src.rbac.deps import require_permission
from api.src.purchases import pdf_reports as purchases_pdf_reports
from api.src.purchases.schemas import (
    SupplierCreate, SupplierUpdate, SupplierResponse,
    POItemInput, POCreate, POUpdate, POResponse, POWithItems, POItemResponse, POHistoryResponse, POCloseRequest,
    ReceiptCreate, ReceiptResponse, ReceiptWithItems, ReceiptItemResponse,
    RequisitionCreate, RequisitionUpdate, RequisitionResponse, RequisitionWithItems, RequisitionItemResponse,
    ContractCreate, ContractUpdate, ContractResponse, ContractItemResponse,
    EvaluationCreate, EvaluationResponse, SupplierPerformanceResponse, PriceHistoryResponse,
    ForecastRuleCreate, ForecastRuleUpdate, ForecastRuleResponse, ForecastProjectionResponse,
    PurchaseSuggestionResponse,
    BudgetCreate, BudgetUpdate, BudgetResponse, BudgetConsumptionResponse,
    SpendBySupplierResponse, SpendByCategoryResponse, PriceVarianceResponse, PurchaseKPIsResponse,
    RfqCreate, RfqResponse, RfqWithDetail, RfqResponseSubmit, RfqAwardRequest,
    SmartReplenishmentRequest, SmartReplenishmentResponse, CreatePOFromReplenishmentRequest,
    GenerateMultiPORequest, GenerateMultiPOResponse,
    LostDemandCreate, LostDemandResponse, LostDemandUpdate,
    PurchaseInboxConfigCreate, PurchaseInboxConfigUpdate, PurchaseInboxConfigResponse,
    SyncInboxResponse, UploadXmlResponse,
    Perform3WayMatchRequest, Perform3WayMatchResponse, AssociatePurchaseOrderRequest,
    AssociateReceiptRequest, ApproveMatchingRequest,
    SupplierNcRequestResponse, ResolveSupplierNcRequest,
    SupplierProductItemResponse, ProductInvoiceOptionResponse,
    SupplierReturnCreateInput, SupplierReturnUpdateInput, SupplierReturnRejectInput, SupplierReturnCompleteInput, SupplierReturnAddNCInput,
    ProductSupplierComparisonResponse, SupplierPriceComparisonItem,
    ConsignmentSettlementCreate, ConsignmentSettlementResponse, ConsignmentSettlementPreview,
    AdjustInvoiceTotalRequest,
)
from decimal import Decimal
from datetime import date, datetime, timezone, timedelta
from api.src.purchases import service
from api.src.purchases import imap_service
from api.src.purchases import matching_service
from api.src.purchases import sifen_xml_parser
from api.src.purchases import returns_service


router = APIRouter(prefix="/api/v1", tags=["purchases"], dependencies=[Depends(require_auth)])


# ── Suppliers ─────────────────────────────────────────────────────────────────

@router.post("/suppliers", response_model=SupplierResponse, status_code=status.HTTP_201_CREATED)
async def create_supplier(body: SupplierCreate, db: AsyncSession = Depends(get_db), _=Depends(require_permission("suppliers:create"))):
    return await service.create_supplier(db, body)


@router.get("/companies/{company_id}/suppliers", response_model=list[SupplierResponse])
async def list_suppliers(
    company_id: str,
    search: str | None = Query(None),
    solo_mercaderia: bool = Query(False),
    con_productos: bool = Query(False),
    db: AsyncSession = Depends(get_db)
):
    return await service.list_suppliers(db, company_id, search, solo_mercaderia=solo_mercaderia, con_productos=con_productos)


@router.get("/suppliers/{supplier_id}", response_model=SupplierResponse)
async def get_supplier(supplier_id: str, db: AsyncSession = Depends(get_db)):
    supplier = await service.get_supplier(db, supplier_id)
    if not supplier:
        raise HTTPException(status_code=404, detail="Proveedor no encontrado")
    return supplier


@router.put("/suppliers/{supplier_id}", response_model=SupplierResponse)
@router.patch("/suppliers/{supplier_id}", response_model=SupplierResponse)
async def update_supplier(supplier_id: str, body: SupplierUpdate, db: AsyncSession = Depends(get_db), _=Depends(require_permission("suppliers:update"))):
    result = await service.update_supplier(db, supplier_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="Proveedor no encontrado")
    return result


@router.delete("/suppliers/{supplier_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_supplier(supplier_id: str, db: AsyncSession = Depends(get_db), _=Depends(require_permission("suppliers:delete"))):
    success = await service.delete_supplier(db, supplier_id)
    if not success:
        raise HTTPException(status_code=404, detail="Proveedor no encontrado")



# ── Supplier Intelligence ─────────────────────────────────────────────────────

@router.post("/suppliers/{supplier_id}/evaluate", response_model=EvaluationResponse, status_code=status.HTTP_201_CREATED)
async def evaluate_supplier(supplier_id: str, body: EvaluationCreate, db: AsyncSession = Depends(get_db)):
    body.supplier_id = supplier_id  # type: ignore
    return await service.evaluate_supplier(db, body)


@router.get("/suppliers/{supplier_id}/evaluations", response_model=list[EvaluationResponse])
async def get_supplier_evaluations(supplier_id: str, db: AsyncSession = Depends(get_db)):
    return await service.get_supplier_evaluations(db, supplier_id)


@router.get("/suppliers/{supplier_id}/price-history", response_model=list[PriceHistoryResponse])
async def get_supplier_price_history(
    supplier_id: str,
    product_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_supplier_price_history(db, supplier_id, product_id)


@router.get("/purchases/products/{product_id}/supplier-comparison", response_model=ProductSupplierComparisonResponse)
@router.get("/products/{product_id}/supplier-comparison", response_model=ProductSupplierComparisonResponse)
async def get_product_supplier_comparison(
    product_id: str,
    company_id: str = Query("f0000000-0000-0000-0000-000000000001"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    cid = user.get("company_id") or company_id
    return await service.get_product_supplier_comparison(db, cid, product_id)



@router.get("/suppliers/{supplier_id}/performance", response_model=SupplierPerformanceResponse)
async def get_supplier_performance(supplier_id: str, db: AsyncSession = Depends(get_db)):
    result = await service.get_supplier_performance(db, supplier_id)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


# ── Supplier Contracts ────────────────────────────────────────────────────────

@router.post("/supplier-contracts", response_model=ContractResponse, status_code=status.HTTP_201_CREATED)
async def create_supplier_contract(body: ContractCreate, db: AsyncSession = Depends(get_db)):
    return await service.create_supplier_contract(db, body)


@router.get("/companies/{company_id}/supplier-contracts", response_model=list[ContractResponse])
async def list_supplier_contracts(company_id: str, db: AsyncSession = Depends(get_db)):
    return await service.list_supplier_contracts(db, company_id)


@router.get("/supplier-contracts/{contract_id}", response_model=ContractResponse)
async def get_supplier_contract(contract_id: str, db: AsyncSession = Depends(get_db)):
    contract = await service.get_supplier_contract(db, contract_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contrato no encontrado")
    return contract


@router.put("/supplier-contracts/{contract_id}", response_model=ContractResponse)
async def update_supplier_contract(contract_id: str, body: ContractUpdate, db: AsyncSession = Depends(get_db)):
    result = await service.update_supplier_contract(db, contract_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="Contrato no encontrado")
    return result


# ── Purchase Orders ───────────────────────────────────────────────────────────

@router.post("/purchase-orders", response_model=POResponse, status_code=status.HTTP_201_CREATED)
async def create_purchase_order(body: POCreate, db: AsyncSession = Depends(get_db)):
    return await service.create_purchase_order(db, body)


@router.get("/companies/{company_id}/monthly-threshold")
async def get_monthly_purchase_threshold(
    company_id: str,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    return await service.get_monthly_purchase_threshold(db, company_id)


@router.get("/companies/{company_id}/purchase-orders", response_model=list[POResponse])
async def list_purchase_orders(
    company_id: str,
    supplier_id: str | None = Query(None),
    estado: str | None = Query(None),
    estados: str | None = Query(None, description="Estados separados por coma (ej. confirmado,enviada,enviado,parcial)"),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_purchase_orders(db, company_id, supplier_id, estado, estados)


@router.get("/purchase-orders/{po_id}", response_model=POWithItems)
async def get_purchase_order(po_id: str, db: AsyncSession = Depends(get_db)):
    order = await service.get_purchase_order_with_items(db, po_id)
    if not order:
        raise HTTPException(status_code=404, detail="Orden de compra no encontrada")
    return order


@router.put("/purchase-orders/{po_id}", response_model=POResponse)
async def update_purchase_order(
    po_id: str,
    body: POUpdate,
    force: bool = Query(False, description="Permite modificar la orden incluso si ya fue confirmada o tiene recepciones"),
    db: AsyncSession = Depends(get_db)
):
    result = await service.update_purchase_order(db, po_id, body, force=force)
    if not result:
        raise HTTPException(status_code=404, detail="Orden de compra no encontrada")
    return result


@router.delete("/purchase-orders/{po_id}")
async def delete_purchase_order(
    po_id: str,
    force: bool = Query(False, description="Forzar eliminación desvinculando recepciones y solicitudes"),
    db: AsyncSession = Depends(get_db),
):
    return await service.delete_purchase_order(db, po_id, force=force)



@router.post("/purchase-orders/{po_id}/confirm", response_model=POResponse)
async def confirm_purchase_order(
    po_id: str,
    user_id: str | None = Query(None),
    user_name: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    auth_user_id = str(user.get("id")) if user and user.get("id") else user_id
    auth_user_name = (user.get("nombre") or user.get("email")) if user else user_name
    auth_user_rol = (user.get("rol") or "").lower() if user else ""
    is_admin = bool(user.get("is_superadmin")) or auth_user_rol in ("admin", "administrador", "superadmin")

    order, error_msg, needs_auth = await service.confirm_purchase_order(
        db, po_id, auth_user_id, auth_user_name, is_admin=is_admin
    )
    if error_msg:
        status_code = status.HTTP_403_FORBIDDEN if needs_auth else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=status_code, detail=error_msg)
    return order


@router.post("/purchase-orders/{po_id}/request-authorization", response_model=POResponse)
async def request_po_authorization(
    po_id: str,
    motivo: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    auth_user_id = str(user.get("id")) if user and user.get("id") else None
    auth_user_name = (user.get("nombre") or user.get("email")) if user else None
    order, error_msg = await service.request_po_authorization(
        db, po_id, auth_user_id, auth_user_name, motivo=motivo
    )
    if error_msg:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_msg)
    return order


@router.post("/purchase-orders/{po_id}/send", response_model=POResponse)
async def send_purchase_order(
    po_id: str,
    seguimiento_numero: str | None = Query(None),
    user_id: str | None = Query(None),
    user_name: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    result = await service.send_purchase_order(db, po_id, seguimiento_numero, user_id, user_name)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo enviar. La orden debe estar confirmada")
    return result


@router.post("/purchase-orders/{po_id}/cancel", response_model=POResponse)
async def cancel_purchase_order(
    po_id: str,
    motivo: str | None = Query(None),
    user_id: str | None = Query(None),
    user_name: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    result = await service.cancel_purchase_order(db, po_id, motivo, user_id, user_name)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo cancelar. Verifique el estado actual")
    return result


@router.post("/purchase-orders/{po_id}/close", response_model=POResponse)
async def close_purchase_order(
    po_id: str,
    body: POCloseRequest | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    eff_user_id = str(body.user_id) if (body and body.user_id) else current_user.get("id")
    eff_user_name = (body.user_name if (body and body.user_name) else None) or current_user.get("nombre") or current_user.get("email")
    result = await service.close_purchase_order(
        db,
        po_id,
        body.motivo if body else None,
        eff_user_id,
        eff_user_name,
    )
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo cerrar el saldo. La orden debe estar confirmada, enviada o parcial")
    return result


@router.get("/purchase-orders/{po_id}/items", response_model=list[POItemResponse])
async def get_po_items(po_id: str, db: AsyncSession = Depends(get_db)):
    return await service.get_po_items(db, po_id)


@router.get("/purchase-orders/{po_id}/history", response_model=list[POHistoryResponse])
async def get_po_history(po_id: str, db: AsyncSession = Depends(get_db)):
    return await service.get_po_history(db, po_id)


# ── Purchase Requisitions ─────────────────────────────────────────────────────

@router.post("/purchase-requisitions", response_model=RequisitionResponse, status_code=status.HTTP_201_CREATED)
async def create_requisition(body: RequisitionCreate, db: AsyncSession = Depends(get_db)):
    return await service.create_requisition(db, body)


@router.get("/companies/{company_id}/purchase-requisitions", response_model=list[RequisitionResponse])
async def list_requisitions(
    company_id: str,
    estado: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_requisitions(db, company_id, estado)


@router.get("/purchase-requisitions/{req_id}", response_model=RequisitionWithItems)
async def get_requisition(req_id: str, db: AsyncSession = Depends(get_db)):
    req = await service.get_requisition(db, req_id)
    if not req:
        raise HTTPException(status_code=404, detail="Requisición no encontrada")
    return req


@router.put("/purchase-requisitions/{req_id}", response_model=RequisitionResponse)
async def update_requisition(req_id: str, body: RequisitionUpdate, db: AsyncSession = Depends(get_db)):
    result = await service.update_requisition(db, req_id, body)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo actualizar. Solo se permite en estado borrador")
    return result


@router.post("/purchase-requisitions/{req_id}/approve", response_model=RequisitionResponse)
async def approve_requisition(
    req_id: str,
    aprobado_por: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission("purchases:approve")),
):
    result = await service.approve_requisition(db, req_id, aprobado_por)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo aprobar. Verifique el estado actual")
    return result


@router.post("/purchase-requisitions/{req_id}/reject", response_model=RequisitionResponse)
async def reject_requisition(
    req_id: str,
    motivo: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission("purchases:approve")),
):
    result = await service.reject_requisition(db, req_id, motivo)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo rechazar. Verifique el estado actual")
    return result


@router.post("/purchase-requisitions/{req_id}/convert", response_model=POResponse, status_code=status.HTTP_201_CREATED)
async def convert_requisition_to_po(
    req_id: str,
    supplier_id: str | None = Query(None),
    user_id: str | None = Query(None),
    user_name: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    result = await service.convert_requisition_to_po(db, req_id, user_id, user_name, supplier_id)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo convertir. La requisición debe estar aprobada y tener un proveedor asignado")
    return result


# ── Purchase Receipts ─────────────────────────────────────────────────────────

@router.post("/purchase-receipts", response_model=ReceiptResponse, status_code=status.HTTP_201_CREATED)
async def create_receipt(body: ReceiptCreate, db: AsyncSession = Depends(get_db), current_user: dict = Depends(require_permission("purchases:receive"))):
    if not body.user_id and current_user and current_user.get("id"):
        body.user_id = uuid.UUID(str(current_user["id"]))
    receipt = await service.create_receipt(db, body)
    if receipt.purchase_order_id and getattr(receipt, "tipo_recepcion", "compra_directa") != "consignacion_remision":
        try:
            async with db.begin_nested():
                from api.src.financial.service import auto_create_invoice_from_receipt
                await auto_create_invoice_from_receipt(db, str(receipt.id))
        except Exception:
            logger.exception("No se pudo auto-generar la factura de proveedor para la recepción %s", receipt.id)
    return receipt


@router.get("/companies/{company_id}/purchase-receipts", response_model=list[ReceiptResponse])
async def list_receipts(company_id: str, db: AsyncSession = Depends(get_db)):
    return await service.list_receipts(db, company_id)


@router.get("/purchase-receipts/{receipt_id}", response_model=ReceiptWithItems)
async def get_receipt(receipt_id: str, db: AsyncSession = Depends(get_db)):
    receipt = await service.get_receipt(db, receipt_id)
    if not receipt:
        raise HTTPException(status_code=404, detail="Recepción no encontrada")
    return receipt


@router.get("/purchase-receipts/{receipt_id}/items", response_model=list[ReceiptItemResponse])
async def get_receipt_items(receipt_id: str, db: AsyncSession = Depends(get_db)):
    return await service.get_receipt_items(db, receipt_id)


@router.post("/purchase-receipts/{receipt_id}/cancel", response_model=ReceiptResponse)
async def cancel_receipt(receipt_id: str, db: AsyncSession = Depends(get_db), _=Depends(require_permission("purchases:receive"))):
    try:
        return await service.cancel_receipt(db, receipt_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ── Consignment Settlements (Scan-Based Trading / VMI) ────────────────────────

@router.get("/purchases/consignments/preview", response_model=ConsignmentSettlementPreview)
async def preview_consignment_settlement_endpoint(
    company_id: str = Query(...),
    supplier_id: str = Query(...),
    fecha_desde: date = Query(...),
    fecha_hasta: date = Query(...),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission("purchases:read")),
):
    """Calcula automáticamente el corte de liquidación de consignación cotejando remisiones y ventas POS."""
    try:
        return await service.preview_consignment_settlement(db, company_id, supplier_id, fecha_desde, fecha_hasta)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/purchases/consignments/settle", response_model=ConsignmentSettlementResponse, status_code=status.HTTP_201_CREATED)
async def create_consignment_settlement_endpoint(
    body: ConsignmentSettlementCreate,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
    _=Depends(require_permission("purchases:create")),
):
    """Cierra la liquidación de consignación y, si se indica factura del proveedor, crea la cuenta a pagar."""
    body.user_id = uuid.UUID(user["id"]) if user and user.get("id") else body.user_id
    try:
        return await service.create_consignment_settlement(db, body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/companies/{company_id}/consignments/settlements", response_model=list[ConsignmentSettlementResponse])
async def list_consignment_settlements_endpoint(
    company_id: str,
    supplier_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission("purchases:read")),
):
    """Lista las liquidaciones de consignación históricas."""
    return await service.list_consignment_settlements(db, company_id, supplier_id)


@router.get("/purchases/consignments/settlements/{settlement_id}", response_model=ConsignmentSettlementResponse)
async def get_consignment_settlement_endpoint(
    settlement_id: str,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission("purchases:read")),
):
    """Detalle de una liquidación de consignación con sus líneas de productos."""
    item = await service.get_consignment_settlement(db, settlement_id)
    if not item:
        raise HTTPException(status_code=404, detail="Liquidación no encontrada")
    return item


# ── Forecasting ───────────────────────────────────────────────────────────────

@router.post("/forecast-rules", response_model=ForecastRuleResponse, status_code=status.HTTP_201_CREATED)
async def create_forecast_rule(body: ForecastRuleCreate, db: AsyncSession = Depends(get_db)):
    return await service.create_forecast_rule(db, body)


@router.get("/companies/{company_id}/forecast-rules", response_model=list[ForecastRuleResponse])
async def list_forecast_rules(company_id: str, db: AsyncSession = Depends(get_db)):
    return await service.list_forecast_rules(db, company_id)


@router.put("/forecast-rules/{rule_id}", response_model=ForecastRuleResponse)
async def update_forecast_rule(rule_id: str, body: ForecastRuleUpdate, db: AsyncSession = Depends(get_db)):
    result = await service.update_forecast_rule(db, rule_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="Regla de forecast no encontrada")
    return result


@router.delete("/forecast-rules/{rule_id}")
async def delete_forecast_rule(rule_id: str, db: AsyncSession = Depends(get_db)):
    deleted = await service.delete_forecast_rule(db, rule_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Regla de forecast no encontrada")
    return {"message": "Regla eliminada"}


@router.post("/forecast-rules/{rule_id}/run")
async def run_forecast(rule_id: str, db: AsyncSession = Depends(get_db)):
    result = await service.run_forecast(db, rule_id)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


# ── Purchase Suggestions ──────────────────────────────────────────────────────

@router.get("/companies/{company_id}/purchase-suggestions", response_model=list[PurchaseSuggestionResponse])
async def list_suggestions(
    company_id: str,
    estado: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_suggestions(db, company_id, estado)


@router.post("/purchase-suggestions/generate")
async def generate_suggestions(company_id: str, db: AsyncSession = Depends(get_db)):
    return await service.generate_purchase_suggestions(db, company_id)


@router.post("/purchase-suggestions/{suggestion_id}/apply", response_model=POResponse, status_code=status.HTTP_201_CREATED)
async def apply_suggestion(
    suggestion_id: str,
    user_id: str | None = Query(None),
    user_name: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    result = await service.apply_suggestion(db, suggestion_id, user_id, user_name)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo aplicar la sugerencia")
    return result


@router.post("/purchase-suggestions/{suggestion_id}/dismiss", response_model=PurchaseSuggestionResponse)
async def dismiss_suggestion(suggestion_id: str, db: AsyncSession = Depends(get_db)):
    result = await service.dismiss_suggestion(db, suggestion_id)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo descartar la sugerencia")
    return result


# ── Purchase Budgets ──────────────────────────────────────────────────────────

@router.post("/purchase-budgets", response_model=BudgetResponse, status_code=status.HTTP_201_CREATED)
async def create_budget(body: BudgetCreate, db: AsyncSession = Depends(get_db)):
    return await service.create_budget(db, body)


@router.get("/companies/{company_id}/purchase-budgets", response_model=list[BudgetResponse])
async def list_budgets(
    company_id: str,
    anio: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_budgets(db, company_id, anio)


@router.get("/purchase-budgets/{budget_id}", response_model=BudgetResponse)
async def get_budget(budget_id: str, db: AsyncSession = Depends(get_db)):
    budget = await service.get_budget(db, budget_id)
    if not budget:
        raise HTTPException(status_code=404, detail="Presupuesto no encontrado")
    return budget


@router.put("/purchase-budgets/{budget_id}", response_model=BudgetResponse)
async def update_budget(budget_id: str, body: BudgetUpdate, db: AsyncSession = Depends(get_db)):
    result = await service.update_budget(db, budget_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="Presupuesto no encontrado")
    return result


@router.delete("/purchase-budgets/{budget_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_budget(budget_id: str, db: AsyncSession = Depends(get_db)):
    deleted = await service.delete_budget(db, budget_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Presupuesto no encontrado")


@router.get("/companies/{company_id}/purchase-budgets/consumption", response_model=list[BudgetConsumptionResponse])
async def get_budget_consumption(
    company_id: str,
    anio: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_budget_consumption(db, company_id, anio)


# ── Purchase Reports ──────────────────────────────────────────────────────────

@router.get("/companies/{company_id}/purchase-reports/spend-by-supplier", response_model=list[SpendBySupplierResponse])
async def spend_by_supplier(company_id: str, db: AsyncSession = Depends(get_db)):
    return await service.get_spend_by_supplier(db, company_id)


@router.get("/companies/{company_id}/purchase-reports/spend-by-category", response_model=list[SpendByCategoryResponse])
async def spend_by_category(company_id: str, db: AsyncSession = Depends(get_db)):
    return await service.get_spend_by_category(db, company_id)


@router.get("/companies/{company_id}/purchase-reports/price-variance", response_model=list[PriceVarianceResponse])
async def price_variance(company_id: str, db: AsyncSession = Depends(get_db)):
    return await service.get_price_variance(db, company_id)


@router.get("/companies/{company_id}/purchase-reports/kpis", response_model=PurchaseKPIsResponse)
async def purchase_kpis(company_id: str, db: AsyncSession = Depends(get_db)):
    return await service.get_purchase_kpis(db, company_id)


async def _get_company_info(db: AsyncSession, company_id: str) -> dict:
    from api.src.companies.service import get_canonical_company_info
    return await get_canonical_company_info(db, company_id)


@router.get("/companies/{company_id}/purchase-reports/export/spend-by-supplier.pdf")
async def export_spend_by_supplier_pdf(company_id: str, db: AsyncSession = Depends(get_db)):
    kpis = await service.get_purchase_kpis(db, company_id)
    spend_rows = await service.get_spend_by_supplier(db, company_id)
    company = await _get_company_info(db, company_id)
    pdf_bytes = purchases_pdf_reports.generate_spend_by_supplier_pdf(company, kpis, spend_rows)
    return StreamingResponse(
        iter([pdf_bytes]), media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=gasto_por_proveedor.pdf", "Content-Length": str(len(pdf_bytes))},
    )


@router.get("/companies/{company_id}/purchase-reports/export/price-variance.pdf")
async def export_price_variance_pdf(company_id: str, db: AsyncSession = Depends(get_db)):
    variance_rows = await service.get_price_variance(db, company_id)
    company = await _get_company_info(db, company_id)
    pdf_bytes = purchases_pdf_reports.generate_price_variance_pdf(company, variance_rows)
    return StreamingResponse(
        iter([pdf_bytes]), media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=varianza_de_precios.pdf", "Content-Length": str(len(pdf_bytes))},
    )


@router.get("/purchases/orders/{order_id}/pdf")
async def export_purchase_order_pdf(order_id: str, db: AsyncSession = Depends(get_db)):
    order = await service.get_purchase_order_with_items(db, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Orden de compra no encontrada")
    
    items = await service.get_po_items(db, order_id)
    company = await _get_company_info(db, str(order.company_id))
    
    # Obtener recepciones y comprobantes AUTO-REC vinculados
    from api.src.purchases.models import PurchaseReceipt
    from api.src.financial.models import SupplierInvoice
    recs_res = await db.execute(
        select(PurchaseReceipt).where(
            PurchaseReceipt.purchase_order_id == uuid.UUID(order_id),
            PurchaseReceipt.estado != "cancelado"
        ).order_by(PurchaseReceipt.created_at.asc())
    )
    po_recs = list(recs_res.scalars().all())
    recepciones_info = []
    if po_recs:
        rec_ids = [r.id for r in po_recs]
        inv_res = await db.execute(
            select(SupplierInvoice).where(
                (SupplierInvoice.receipt_id.in_(rec_ids)) |
                (SupplierInvoice.purchase_order_id == uuid.UUID(order_id))
            )
        )
        invoices_map = {str(inv.receipt_id): inv.numero_factura for inv in inv_res.scalars().all() if inv.receipt_id}
        for r in po_recs:
            inv_num = invoices_map.get(str(r.id)) or (r.proveedor_ref if r.proveedor_ref else f"AUTO-{r.numero}")
            fecha_str = r.fecha.strftime("%d/%m/%Y") if r.fecha else ""
            recepciones_info.append({
                "numero": r.numero,
                "fecha": fecha_str,
                "comprobante": inv_num,
            })

    order_dict = {
        "id": str(order.id),
        "numero": order.numero,
        "fecha": order.fecha,
        "created_at": order.created_at,
        "fecha_entrega_estimada": order.fecha_entrega_estimada,
        "condiciones_pago": order.condiciones_pago,
        "moneda": order.moneda,
        "created_by_name": order.created_by_name,
        "observaciones": order.observaciones,
        "total": float(order.total or 0),
        "recepciones": recepciones_info,
        "supplier": {
            "razon_social": order.supplier.razon_social if order.supplier else None,
            "ruc": order.supplier.ruc if order.supplier else None,
            "telefono": order.supplier.telefono if order.supplier else None,
            "email": order.supplier.email if order.supplier else None,
            "direccion": order.supplier.direccion if order.supplier else None,
        } if order.supplier else {}
    }
    
    items_list = []
    for it in items:
        items_list.append({
            "descripcion": it.get("descripcion") or "Ítem",
            "sku": it.get("sku") or "—",
            "codigo_barra": it.get("codigo_barra") or "—",
            "unidad_medida": it.get("unidad_medida") or "UN",
            "cantidad": float(it.get("cantidad") or 0),
            "precio_unitario": float(it.get("precio_unitario") or 0),
            "iva_tasa": float(it.get("iva_tasa") or 10),
            "total": float(it.get("total") or 0),
        })
        
    pdf_bytes = purchases_pdf_reports.generate_purchase_order_pdf(company, order_dict, items_list)
    filename = f"OC_{order.numero or order_id[:8]}.pdf"
    return StreamingResponse(
        iter([pdf_bytes]), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Content-Length": str(len(pdf_bytes))},
    )


# ── Acta de Recepción, Cotejo 3-Way Match & Cierre de Compras ──────────────────

@router.get("/purchases/orders/{order_id}/3way-receipt-pdf")
@router.get("/purchase-orders/{order_id}/3way-receipt-pdf")
async def export_order_3way_receipt_pdf(order_id: str, db: AsyncSession = Depends(get_db)):
    try:
        data = await service.get_3way_receipt_data(db, order_id=order_id)
        order_dict = data.get("order") or {}
        company = await _get_company_info(db, str(order_dict.get("company_id") or "00000000-0000-0000-0000-000000000010"))
        pdf_bytes = purchases_pdf_reports.generate_purchase_3way_receipt_pdf(company, data)
        po_num = str(order_dict.get("numero") or order_id[:8]).replace("/", "_").replace(" ", "_")
        filename = f"Acta_Recepcion_3Way_{po_num}.pdf"
        return StreamingResponse(
            iter([pdf_bytes]), media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"', "Content-Length": str(len(pdf_bytes))},
        )
    except Exception as e:
        logger.error(f"Error generando Acta 3-Way para orden {order_id}: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/purchases/invoices/{invoice_id}/3way-receipt-pdf")
async def export_invoice_3way_receipt_pdf(invoice_id: str, db: AsyncSession = Depends(get_db)):
    try:
        data = await service.get_3way_receipt_data(db, invoice_id=invoice_id)
        invoice_dict = data.get("invoice") or {}
        company = await _get_company_info(db, str(invoice_dict.get("company_id") or "00000000-0000-0000-0000-000000000010"))
        pdf_bytes = purchases_pdf_reports.generate_purchase_3way_receipt_pdf(company, data)
        inv_num = str(invoice_dict.get("numero_factura") or invoice_id[:8]).replace("/", "_").replace(" ", "_")
        filename = f"Acta_Recepcion_3Way_{inv_num}.pdf"
        return StreamingResponse(
            iter([pdf_bytes]), media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"', "Content-Length": str(len(pdf_bytes))},
        )
    except Exception as e:
        logger.error(f"Error generando Acta 3-Way para factura {invoice_id}: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))



# ── RFQ / Cotizacion comparativa ────────────────────────────────────────────────

@router.post("/purchase-rfqs", response_model=RfqWithDetail, status_code=status.HTTP_201_CREATED)
async def create_rfq(body: RfqCreate, db: AsyncSession = Depends(get_db)):
    result = await service.create_rfq(db, body)
    if not result:
        raise HTTPException(status_code=400, detail="Se requieren al menos 2 proveedores y al menos un producto (desde una requisicion o una lista de items)")
    return result


@router.get("/companies/{company_id}/purchase-rfqs", response_model=list[RfqResponse])
async def list_rfqs(company_id: str, estado: str | None = Query(None), db: AsyncSession = Depends(get_db)):
    return await service.list_rfqs(db, company_id, estado)


@router.get("/purchase-rfqs/{rfq_id}", response_model=RfqWithDetail)
async def get_rfq(rfq_id: str, db: AsyncSession = Depends(get_db)):
    rfq = await service.get_rfq(db, rfq_id)
    if not rfq:
        raise HTTPException(status_code=404, detail="Cotizacion no encontrada")
    return rfq


@router.post("/purchase-rfqs/{rfq_id}/responses/{supplier_id}", response_model=RfqWithDetail)
async def submit_rfq_response(rfq_id: str, supplier_id: str, body: RfqResponseSubmit, db: AsyncSession = Depends(get_db)):
    result = await service.submit_rfq_response(db, rfq_id, supplier_id, body)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo registrar la respuesta. Verifique que la cotizacion siga abierta y el proveedor este invitado")
    return result


@router.post("/purchase-rfqs/{rfq_id}/award", response_model=POResponse)
async def award_rfq(rfq_id: str, body: RfqAwardRequest, db: AsyncSession = Depends(get_db)):
    result = await service.award_rfq(db, rfq_id, str(body.supplier_id), str(body.user_id) if body.user_id else None, body.user_name)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo adjudicar. El proveedor debe tener una respuesta cargada y la cotizacion debe seguir abierta")
    return result


# ── Smart Replenishment & AI Purchase Assistant ───────────────────────────────

@router.post("/purchases/smart-replenishment-preview", response_model=SmartReplenishmentResponse)
async def smart_replenishment_preview(body: SmartReplenishmentRequest, db: AsyncSession = Depends(get_db)):
    return await service.calculate_smart_replenishment_preview(
        db=db,
        company_id=str(body.company_id),
        supplier_id=str(body.supplier_id) if body.supplier_id else None,
        categoria_id=str(body.categoria_id) if body.categoria_id else None,
        dias_cobertura=body.dias_cobertura,
        lead_time_dias=body.lead_time_dias,
        dias_historial_ventas=body.dias_historial_ventas,
        factor_fin_semana=body.factor_fin_semana,
        factor_fin_mes=body.factor_fin_mes,
        factor_clima=body.factor_clima,
        factor_evento=body.factor_evento,
        solo_quiebre_o_bajo=body.solo_quiebre_o_bajo,
        search=body.search,
        limit=body.limit,
    )


@router.post("/purchases/generate-po-from-replenishment", response_model=POResponse, status_code=status.HTTP_201_CREATED)
async def generate_po_from_replenishment(body: CreatePOFromReplenishmentRequest, db: AsyncSession = Depends(get_db)):
    return await service.create_po_from_replenishment(db, body)


@router.post("/purchases/generate-multi-po-from-replenishment", response_model=GenerateMultiPOResponse, status_code=status.HTTP_201_CREATED)
async def generate_multi_po_from_replenishment(body: GenerateMultiPORequest, db: AsyncSession = Depends(get_db)):
    return await service.create_multi_po_from_replenishment(db, body)



# ── Demandas de Clientes / Productos No Encontrados ──────────────────────────

@router.get("/purchases/lost-demand", response_model=list[LostDemandResponse])
async def list_lost_demand(
    company_id: str | None = None,
    estado: str | None = None,
    db: AsyncSession = Depends(get_db)
):
    return await service.list_lost_demand(db, company_id, estado)


@router.post("/purchases/lost-demand", response_model=LostDemandResponse, status_code=status.HTTP_201_CREATED)
async def create_lost_demand(
    body: LostDemandCreate,
    db: AsyncSession = Depends(get_db)
):
    return await service.create_lost_demand(db, body)


@router.patch("/purchases/lost-demand/{demand_id}", response_model=LostDemandResponse)
async def update_lost_demand(
    demand_id: str,
    body: LostDemandUpdate,
    db: AsyncSession = Depends(get_db)
):
    result = await service.update_lost_demand(db, demand_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="Demanda no encontrada")
    return result


# ── INBOX IMAP (cPanel) Y FACTURAS ELECTRÓNICAS SIFEN ────────────────────────

@router.get("/companies/{company_id}/purchase-inbox-config", response_model=Optional[PurchaseInboxConfigResponse])
async def get_inbox_config(company_id: str, db: AsyncSession = Depends(get_db)):
    from sqlalchemy import select
    from api.src.purchases.models import PurchaseInboxConfig
    import uuid
    res = await db.execute(select(PurchaseInboxConfig).where(PurchaseInboxConfig.company_id == uuid.UUID(company_id)))
    return res.scalar_one_or_none()


@router.post("/companies/{company_id}/purchase-inbox-config", response_model=PurchaseInboxConfigResponse)
async def save_inbox_config(company_id: str, body: PurchaseInboxConfigCreate, db: AsyncSession = Depends(get_db)):
    from sqlalchemy import select
    from api.src.purchases.models import PurchaseInboxConfig
    import uuid
    cid = uuid.UUID(company_id)
    res = await db.execute(select(PurchaseInboxConfig).where(PurchaseInboxConfig.company_id == cid))
    cfg = res.scalar_one_or_none()
    if cfg:
        cfg.imap_host = body.imap_host
        cfg.imap_port = body.imap_port
        cfg.imap_user = body.imap_user
        if body.imap_password and body.imap_password.strip():
            cfg.imap_password = body.imap_password
        cfg.imap_ssl = body.imap_ssl
        cfg.imap_folder = body.imap_folder
        cfg.activo = body.activo
    else:
        cfg = PurchaseInboxConfig(
            company_id=cid,
            imap_host=body.imap_host,
            imap_port=body.imap_port,
            imap_user=body.imap_user,
            imap_password=body.imap_password,
            imap_ssl=body.imap_ssl,
            imap_folder=body.imap_folder,
            activo=body.activo
        )
        db.add(cfg)
    await db.commit()
    await db.refresh(cfg)
    return cfg


@router.post("/companies/{company_id}/purchase-inbox/sync", response_model=SyncInboxResponse)
async def sync_inbox(company_id: str, max_emails: int = 30, only_unseen: bool = False, db: AsyncSession = Depends(get_db)):
    res = await imap_service.sync_inbox_emails(db, company_id, max_emails=max_emails, only_unseen=only_unseen)
    return res


@router.post("/companies/{company_id}/purchase-inbox/upload-xml", response_model=UploadXmlResponse)
async def upload_invoice_xml(
    company_id: str,
    file: UploadFile = File(...),
    user_id: Optional[str] = Form(None),
    purchase_order_id: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db)
):
    try:
        content = await file.read()
        dte_data = sifen_xml_parser.parse_sifen_xml(content)
        xml_str = content.decode("utf-8", errors="replace")
        res = await imap_service.ingest_parsed_dte(
            db=db,
            company_id=company_id,
            dte_data=dte_data,
            xml_raw=xml_str,
            origen="upload_manual",
            origen_info=f"Archivo: {file.filename}",
            user_id=user_id,
            purchase_order_id=purchase_order_id,
        )
        await db.commit()
        return {
            "success": True,
            "factura_id": res.get("id"),
            "numero_factura": res.get("numero_factura"),
            "timbrado": res.get("timbrado"),
            "cdc": res.get("cdc"),
            "supplier_id": res.get("supplier_id"),
            "supplier_nombre": res.get("supplier_nombre"),
            "total": res.get("total"),
            "items_count": res.get("items_count", 0),
            "items_mapeados": res.get("items_mapeados", 0),
            "purchase_order_id": res.get("purchase_order_id"),
            "purchase_order_numero": res.get("purchase_order_numero"),
            "matching": res.get("matching"),
            "mensaje": res.get("mensaje") or "Factura electrónica y sus ítems procesados exitosamente."
        }
    except Exception as e:
        logger.error(f"Error al procesar XML de factura: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e)
        }


# ── 3-WAY MATCHING Y CONCILIACIÓN ─────────────────────────────────────────────

@router.post("/purchases/matching/reconcile", response_model=Perform3WayMatchResponse)
async def reconcile_invoice(
    body: Perform3WayMatchRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        eff_user_id = str(body.user_id) if body.user_id else current_user.get("id")
        return await matching_service.perform_3way_match(
            db=db,
            invoice_id=str(body.invoice_id),
            user_id=str(eff_user_id) if eff_user_id else None
        )
    except Exception as e:
        logger.error(f"Error en 3-Way Match: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/purchases/invoices/{invoice_id}/associate-po", response_model=Perform3WayMatchResponse)
async def associate_po_to_invoice(
    invoice_id: str,
    body: AssociatePurchaseOrderRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        from api.src.financial.models import SupplierInvoice
        from sqlalchemy import select
        import uuid

        inv_uuid = uuid.UUID(invoice_id)
        po_uuid = body.purchase_order_id

        inv_q = select(SupplierInvoice).where(SupplierInvoice.id == inv_uuid)
        inv_res = await db.execute(inv_q)
        invoice = inv_res.scalar_one_or_none()
        if not invoice:
            raise HTTPException(status_code=404, detail="Factura no encontrada.")

        invoice.purchase_order_id = po_uuid
        await db.commit()

        eff_user_id = str(body.user_id) if body.user_id else current_user.get("id")
        return await matching_service.perform_3way_match(
            db=db,
            invoice_id=invoice_id,
            user_id=str(eff_user_id) if eff_user_id else None
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error al asociar Pedido a Factura: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/purchases/invoices/{invoice_id}/associate-receipt", response_model=Perform3WayMatchResponse)
async def associate_receipt_to_invoice(
    invoice_id: str,
    body: AssociateReceiptRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        from api.src.financial.models import SupplierInvoice
        from sqlalchemy import select
        import uuid

        inv_uuid = uuid.UUID(invoice_id)
        rc_uuid = body.receipt_id

        inv_q = select(SupplierInvoice).where(SupplierInvoice.id == inv_uuid)
        inv_res = await db.execute(inv_q)
        invoice = inv_res.scalar_one_or_none()
        if not invoice:
            raise HTTPException(status_code=404, detail="Factura no encontrada.")

        invoice.receipt_id = rc_uuid
        await db.commit()

        eff_user_id = str(body.user_id) if body.user_id else current_user.get("id")
        return await matching_service.perform_3way_match(
            db=db,
            invoice_id=invoice_id,
            user_id=str(eff_user_id) if eff_user_id else None
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error al asociar Recepción a Factura: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/purchases/invoices/{invoice_id}/approve-matching")
async def approve_matching_for_invoice(
    invoice_id: str,
    body: ApproveMatchingRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        from api.src.financial.models import SupplierInvoice
        from api.src.purchases.models import PurchaseOrder
        from sqlalchemy import select
        import uuid

        inv_uuid = uuid.UUID(invoice_id)
        inv_q = select(SupplierInvoice).where(SupplierInvoice.id == inv_uuid)
        inv_res = await db.execute(inv_q)
        invoice = inv_res.scalar_one_or_none()
        if not invoice:
            raise HTTPException(status_code=404, detail="Factura no encontrada.")

        eff_user_id = str(body.user_id) if body.user_id else current_user.get("id")
        eff_user_name = current_user.get("nombre") or current_user.get("email")

        invoice.bloqueada_para_pago = False
        invoice.estado = "aprobada"
        invoice.motivo_bloqueo = None
        invoice.notas = f"Matching aprobado manualmente: {body.motivo_aprobacion}. {invoice.notas or ''}".strip()
        if eff_user_id:
            invoice.approved_by = uuid.UUID(str(eff_user_id))
        if invoice.purchase_order_id:
            po_obj = await db.get(PurchaseOrder, invoice.purchase_order_id)
            if po_obj:
                await service.add_po_history(
                    db,
                    str(po_obj.id),
                    po_obj.estado,
                    po_obj.estado,
                    cambiado_por=str(eff_user_id) if eff_user_id else None,
                    cambiado_por_nombre=eff_user_name,
                    observaciones=f"Consolidación 3-Way aprobada manualmente para factura {invoice.numero_factura}: {body.motivo_aprobacion}",
                )
        await db.commit()

        return {
            "success": True,
            "invoice_id": invoice_id,
            "bloqueada_para_pago": False,
            "estado": invoice.estado,
            "mensaje": "Factura aprobada y habilitada para Tesorería."
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error al aprobar matching: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/companies/{company_id}/purchase-invoices/auto-link-receipts")
async def auto_link_receipts(company_id: str, db: AsyncSession = Depends(get_db)):
    try:
        return await service.auto_link_receipts_to_invoices(db, company_id)
    except Exception as e:
        logger.error(f"Error en auto-link de recepciones: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))


_SCANNED_DIR = Path(__file__).resolve().parents[2] / "static" / "uploads" / "comprobantes"


def _save_scanned_files(files_data: list[tuple[bytes, str]]) -> str:
    """
    Guarda una o varias hojas escaneadas de la factura física.
    - Si se sube una sola hoja (PDF o imagen): se almacena directamente.
    - Si se suben varias imágenes (fotos de varias hojas): se combinan automáticamente
      en un único documento PDF multipágina ordenado (Hoja 1, Hoja 2, Hoja 3...) usando Pillow.
    """
    if not files_data:
        raise HTTPException(status_code=400, detail="No se recibieron archivos escaneados.")

    _SCANNED_DIR.mkdir(parents=True, exist_ok=True)
    allowed = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}

    # Caso 1: Un solo archivo
    if len(files_data) == 1:
        content, filename = files_data[0]
        ext = Path(filename).suffix.lower()
        if ext not in allowed:
            raise HTTPException(
                status_code=400,
                detail=f"Formato no permitido: '{ext}'. Se aceptan documentos PDF o imágenes (JPG, PNG, WebP)."
            )
        if len(content) > 35 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="El archivo escaneado supera el tamaño máximo permitido (35MB).")
        if len(content) == 0:
            raise HTTPException(status_code=400, detail="El archivo escaneado está vacío.")

        unique_name = f"fac_scan_{uuid.uuid4().hex[:12]}{ext}"
        dest = _SCANNED_DIR / unique_name
        dest.write_bytes(content)
        return f"/static/uploads/comprobantes/{unique_name}"

    # Caso 2: Múltiples hojas (fotos / escaneos)
    from PIL import Image
    import io

    pil_images = []
    total_size = 0
    first_pdf = None

    for content, filename in files_data:
        ext = Path(filename).suffix.lower()
        if ext not in allowed:
            raise HTTPException(
                status_code=400,
                detail=f"Formato no permitido en una de las hojas ('{filename}'): '{ext}'."
            )
        if len(content) == 0:
            continue
        total_size += len(content)
        if total_size > 60 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="El conjunto de hojas supera el tamaño máximo permitido (60MB).")

        if ext == ".pdf":
            if not first_pdf:
                first_pdf = (content, filename)
        else:
            try:
                img = Image.open(io.BytesIO(content)).convert("RGB")
                pil_images.append(img)
            except Exception as e:
                logger.error(f"Error procesando hoja de imagen {filename}: {e}")
                raise HTTPException(status_code=400, detail=f"Error al procesar la imagen {filename}: {str(e)}")

    if pil_images:
        # Combinar todas las hojas de imagen en un único PDF multipágina ordenado
        unique_name = f"fac_scan_multipage_{uuid.uuid4().hex[:12]}.pdf"
        dest = _SCANNED_DIR / unique_name
        buf = io.BytesIO()
        pil_images[0].save(buf, format="PDF", save_all=True, append_images=pil_images[1:])
        dest.write_bytes(buf.getvalue())
        return f"/static/uploads/comprobantes/{unique_name}"
    elif first_pdf:
        content, _ = first_pdf
        unique_name = f"fac_scan_{uuid.uuid4().hex[:12]}.pdf"
        dest = _SCANNED_DIR / unique_name
        dest.write_bytes(content)
        return f"/static/uploads/comprobantes/{unique_name}"

    raise HTTPException(status_code=400, detail="No se encontraron hojas válidas para procesar.")


def _save_scanned_file(content: bytes, filename: str) -> str:
    return _save_scanned_files([(content, filename)])


@router.post("/companies/{company_id}/purchase-orders/{order_id}/receive-invoice")
async def receive_invoice_for_order(
    company_id: str,
    order_id: str,
    file: Optional[UploadFile] = File(None),
    scanned_file: Optional[UploadFile] = File(None),
    scanned_files: Optional[list[UploadFile]] = File(None),
    invoice_id: Optional[str] = Form(None),
    user_id: Optional[str] = Form(None),
    total_factura_impreso: Optional[Decimal] = Form(None),
    numero_factura: Optional[str] = Form(None),
    timbrado: Optional[str] = Form(None),
    fecha_emision: Optional[str] = Form(None),
    items_override_json: Optional[str] = Form(None),
    propagate_costs: bool = Form(True),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        from api.src.financial.models import SupplierInvoice, SupplierInvoiceItem
        from api.src.purchases.models import PurchaseOrder, PurchaseOrderItem
        from api.src.purchases.utils import normalize_invoice_number
        from api.src.products.models import Product

        po_uuid = uuid.UUID(order_id)
        eff_user_id = user_id or current_user.get("id")
        eff_user_name = current_user.get("nombre") or current_user.get("email")
        diff_redondeo_aplicado = Decimal("0")

        items_override: list[dict] = []
        if items_override_json and items_override_json.strip():
            try:
                parsed_ov = json.loads(items_override_json)
                if not isinstance(parsed_ov, list):
                    raise ValueError("items_override_json debe ser una lista")
                items_override = parsed_ov
            except Exception as parse_err:
                raise HTTPException(status_code=400, detail=f"Formato inválido en ajuste de ítems: {parse_err}")

        override_by_pid = {
            str(it.get("product_id")): it
            for it in items_override
            if it.get("product_id")
        }

        async def _sync_manual_invoice_lines(inv_obj: SupplierInvoice, po_obj: PurchaseOrder, replace_existing: bool):
            po_items = (await db.execute(
                select(PurchaseOrderItem).where(PurchaseOrderItem.purchase_order_id == po_obj.id)
            )).scalars().all()
            if not po_items:
                return
            if replace_existing:
                await db.execute(delete(SupplierInvoiceItem).where(SupplierInvoiceItem.invoice_id == inv_obj.id))

            prod_ids = [poi.product_id for poi in po_items if poi.product_id]
            prod_codes: dict = {}
            if prod_ids:
                prods_res = await db.execute(select(Product.id, Product.codigo_barra, Product.sku).where(Product.id.in_(prod_ids)))
                for p_id, p_barcode, p_sku in prods_res.all():
                    prod_codes[p_id] = p_barcode or p_sku

            sum_total = Decimal("0")
            sum_iva10 = Decimal("0")
            sum_iva5 = Decimal("0")
            for poi in po_items:
                ov = override_by_pid.get(str(poi.product_id))
                qty_val = Decimal(str(ov["cantidad"])) if (ov and ov.get("cantidad") not in (None, "")) else Decimal(str(poi.cantidad or 0))
                price_val = Decimal(str(ov["precio_unitario"])) if (ov and ov.get("precio_unitario") not in (None, "")) else Decimal(str(poi.precio_unitario or 0))
                desc_pct = Decimal(str(poi.descuento_pct or 0))
                iva_tasa = Decimal(str(poi.iva_tasa or 10))
                taxes = service.calculate_taxes(price_val, qty_val, desc_pct, iva_tasa)
                line_total = taxes["total"]
                sum_total += line_total
                if iva_tasa == Decimal("10"):
                    sum_iva10 += taxes["iva_monto"]
                elif iva_tasa == Decimal("5"):
                    sum_iva5 += taxes["iva_monto"]

                db.add(SupplierInvoiceItem(
                    invoice_id=inv_obj.id,
                    product_id=poi.product_id,
                    codigo_proveedor=prod_codes.get(poi.product_id),
                    descripcion=poi.descripcion or "Item",
                    cantidad=qty_val,
                    precio_unitario=price_val,
                    descuento=desc_pct,
                    iva_tasa=iva_tasa,
                    total=line_total,
                ))

            if override_by_pid:
                final_tot = (
                    total_factura_impreso.quantize(Decimal("1"))
                    if (total_factura_impreso and total_factura_impreso > 0)
                    else sum_total.quantize(Decimal("1"))
                )
                pagado = max(Decimal("0"), (inv_obj.total or Decimal("0")) - (inv_obj.saldo_pendiente or inv_obj.total or Decimal("0"))) if replace_existing else Decimal("0")
                inv_obj.total = final_tot
                inv_obj.saldo_pendiente = max(Decimal("0"), final_tot - pagado)
                inv_obj.iva_10 = sum_iva10.quantize(Decimal("1"))
                inv_obj.iva_5 = sum_iva5.quantize(Decimal("1"))
                inv_obj.subtotal = max(Decimal("0"), final_tot - inv_obj.iva_10 - inv_obj.iva_5)

        async def _apply_stage4_and_finalize(inv_obj: SupplierInvoice | None, inv_id: str, inv_num: str | None):
            stage4_changes: list[dict] = []
            pending_sse: list = []
            po_obj = await db.get(PurchaseOrder, po_uuid)
            if po_obj and items_override:
                stage4_changes, pending_sse = await service.apply_stage4_price_and_pvp_propagation(
                    db=db,
                    po=po_obj,
                    items_override=items_override,
                    propagate_costs=propagate_costs,
                    invoice=inv_obj,
                    user_id=str(eff_user_id) if eff_user_id else None,
                    user_name=eff_user_name,
                    tenant_id=current_user.get("tenant_id"),
                )
                await db.commit()

            m_res = await matching_service.perform_3way_match(
                db, inv_id, str(eff_user_id) if eff_user_id else None
            )
            po_obj = await db.get(PurchaseOrder, po_uuid)
            if po_obj:
                est_conc = m_res.get("estado_conciliacion", "") if isinstance(m_res, dict) else ""
                await service.add_po_history(
                    db,
                    str(po_obj.id),
                    po_obj.estado,
                    po_obj.estado,
                    cambiado_por=str(eff_user_id) if eff_user_id else None,
                    cambiado_por_nombre=eff_user_name,
                    observaciones=f"Consolidación contable factura {inv_num or inv_id} ({est_conc})",
                )
                await db.commit()

            if pending_sse:
                try:
                    from api.src.notifications.event_utils import emit_notification
                    for uid, payload_n in pending_sse:
                        await emit_notification(uid, payload_n)
                except Exception:
                    logger.warning("No se pudo emitir notificación SSE en tiempo real", exc_info=True)
            return m_res, stage4_changes

        # Recolectar todas las hojas escaneadas (sea individual o múltiple)
        all_scans = []
        if scanned_files:
            all_scans.extend(scanned_files)
        if scanned_file:
            all_scans.append(scanned_file)

        valid_scans_data = []
        for sf in all_scans:
            if sf and sf.filename:
                b = await sf.read()
                if len(b) > 0:
                    valid_scans_data.append((b, sf.filename))

        saved_scan_url = None
        if valid_scans_data:
            saved_scan_url = _save_scanned_files(valid_scans_data)

        if file:
            content = await file.read()
            dte_data = sifen_xml_parser.parse_sifen_xml(content)
            xml_str = content.decode("utf-8", errors="replace")
            res = await imap_service.ingest_parsed_dte(
                db=db,
                company_id=company_id,
                dte_data=dte_data,
                xml_raw=xml_str,
                origen="recepcion_orden",
                origen_info=f"Recibido para Pedido {order_id} - Archivo: {file.filename}",
                user_id=str(eff_user_id) if eff_user_id else None,
                purchase_order_id=order_id
            )
            inv_obj = await db.get(SupplierInvoice, uuid.UUID(res["id"]))
            if inv_obj:
                if saved_scan_url:
                    inv_obj.comprobante_url = saved_scan_url
                if total_factura_impreso and total_factura_impreso > 0:
                    diff_redondeo = (total_factura_impreso - (inv_obj.total or Decimal("0"))).quantize(Decimal("1"))
                    if abs(diff_redondeo) <= Decimal("20000"):
                        diff_redondeo_aplicado = diff_redondeo
                        inv_obj.total = total_factura_impreso.quantize(Decimal("1"))
                        inv_obj.saldo_pendiente = total_factura_impreso.quantize(Decimal("1"))
                        inv_obj.notas = f"{(inv_obj.notas or '').strip()} [Ajuste de redondeo impreso: {diff_redondeo:+,} ₲]".strip()
                        res["total"] = float(inv_obj.total)
            await db.commit()
            match_res, stage4_changes = await _apply_stage4_and_finalize(inv_obj, res["id"], res.get("numero_factura"))
            if diff_redondeo_aplicado != Decimal("0") and isinstance(match_res, dict):
                match_res["diferencia_redondeo"] = float(diff_redondeo_aplicado)
            return {
                "success": True,
                "factura_id": res["id"],
                "numero_factura": res.get("numero_factura"),
                "total": res.get("total"),
                "matching": match_res,
                "stage4_updates": stage4_changes,
                "comprobante_url": saved_scan_url or (inv_obj.comprobante_url if inv_obj else None)
            }
        elif invoice_id:
            inv_uuid = uuid.UUID(invoice_id)
            inv_q = select(SupplierInvoice).where(SupplierInvoice.id == inv_uuid)
            inv_res = await db.execute(inv_q)
            invoice = inv_res.scalar_one_or_none()
            if not invoice:
                raise HTTPException(status_code=404, detail="Factura no encontrada.")
            if saved_scan_url:
                invoice.comprobante_url = saved_scan_url
            if total_factura_impreso and total_factura_impreso > 0:
                diff_redondeo = (total_factura_impreso - (invoice.total or Decimal("0"))).quantize(Decimal("1"))
                if abs(diff_redondeo) <= Decimal("20000"):
                    diff_redondeo_aplicado = diff_redondeo
                    invoice.total = total_factura_impreso.quantize(Decimal("1"))
                    invoice.saldo_pendiente = total_factura_impreso.quantize(Decimal("1"))
                    invoice.notas = f"{(invoice.notas or '').strip()} [Ajuste de redondeo impreso: {diff_redondeo:+,} ₲]".strip()
            invoice.purchase_order_id = po_uuid
            if eff_user_id and not invoice.created_by:
                invoice.created_by = uuid.UUID(str(eff_user_id))
            await db.commit()
            match_res, stage4_changes = await _apply_stage4_and_finalize(invoice, invoice_id, invoice.numero_factura)
            if diff_redondeo_aplicado != Decimal("0") and isinstance(match_res, dict):
                match_res["diferencia_redondeo"] = float(diff_redondeo_aplicado)
            return {
                "success": True,
                "factura_id": str(invoice.id),
                "numero_factura": invoice.numero_factura,
                "total": float(invoice.total),
                "matching": match_res,
                "stage4_updates": stage4_changes,
                "comprobante_url": invoice.comprobante_url
            }
        elif scanned_file or numero_factura:
            po_q = select(PurchaseOrder).where(PurchaseOrder.id == po_uuid)
            po = (await db.execute(po_q)).scalar_one_or_none()
            if not po:
                raise HTTPException(status_code=404, detail="Orden de compra no encontrada.")

            norm_num = normalize_invoice_number(numero_factura or "") or (numero_factura or "").strip() or f"FAC-{po.numero}"
            ex_q = select(SupplierInvoice).where(
                SupplierInvoice.company_id == uuid.UUID(company_id),
                SupplierInvoice.supplier_id == po.supplier_id,
                SupplierInvoice.numero_factura == norm_num,
                SupplierInvoice.estado.not_in(["cancelada", "cancelado", "anulada"])
            )
            ex_inv = (await db.execute(ex_q)).scalar_one_or_none()
            if ex_inv:
                invoice = ex_inv
                if saved_scan_url:
                    invoice.comprobante_url = saved_scan_url

                is_manual_or_draft = not getattr(invoice, "xml_sifen_url", None) and not getattr(invoice, "cdc", None)
                if is_manual_or_draft:
                    target_total = (total_factura_impreso if (total_factura_impreso and total_factura_impreso > 0) else po.total or Decimal("0")).quantize(Decimal("1"))
                    invoice.total = target_total
                    invoice.saldo_pendiente = target_total
                    subtot = (target_total / Decimal("1.1")).quantize(Decimal("1"))
                    invoice.subtotal = subtot
                    invoice.iva_10 = target_total - subtot
                    if timbrado and timbrado.strip():
                        invoice.timbrado = timbrado.strip()
                    if fecha_emision:
                        try:
                            invoice.fecha_emision = datetime.strptime(fecha_emision, "%Y-%m-%d").date()
                        except Exception:
                            pass
                    await _sync_manual_invoice_lines(invoice, po, replace_existing=True)
                else:
                    if total_factura_impreso and total_factura_impreso > 0:
                        diff_redondeo = (total_factura_impreso - (invoice.total or Decimal("0"))).quantize(Decimal("1"))
                        if abs(diff_redondeo) <= Decimal("20000"):
                            diff_redondeo_aplicado = diff_redondeo
                            invoice.total = total_factura_impreso.quantize(Decimal("1"))
                            invoice.saldo_pendiente = total_factura_impreso.quantize(Decimal("1"))
                            invoice.notas = f"{(invoice.notas or '').strip()} [Ajuste de redondeo impreso: {diff_redondeo:+,} ₲]".strip()
                invoice.purchase_order_id = po_uuid
                if eff_user_id and not invoice.created_by:
                    invoice.created_by = uuid.UUID(str(eff_user_id))
                await db.commit()
                match_res, stage4_changes = await _apply_stage4_and_finalize(invoice, str(invoice.id), invoice.numero_factura)
                return {
                    "success": True,
                    "factura_id": str(invoice.id),
                    "numero_factura": invoice.numero_factura,
                    "total": float(invoice.total),
                    "matching": match_res,
                    "stage4_updates": stage4_changes,
                    "comprobante_url": invoice.comprobante_url
                }

            total_val = (total_factura_impreso if (total_factura_impreso and total_factura_impreso > 0) else po.total or Decimal("0")).quantize(Decimal("1"))
            try:
                fem = datetime.strptime(fecha_emision, "%Y-%m-%d").date() if fecha_emision else date.today()
            except Exception:
                fem = date.today()

            new_inv = SupplierInvoice(
                company_id=uuid.UUID(company_id),
                supplier_id=po.supplier_id,
                numero_factura=norm_num,
                timbrado=timbrado.strip() if timbrado else None,
                fecha_emision=fem,
                fecha_recepcion=date.today(),
                fecha_vencimiento=fem + timedelta(days=30),
                subtotal=total_val,
                total=total_val,
                saldo_pendiente=total_val,
                moneda=po.moneda or "PYG",
                purchase_order_id=po.id,
                condicion="credito",
                tipo_comprobante="factura",
                estado="pendiente",
                comprobante_url=saved_scan_url,
                notas=f"Factura escaneada adjunta: {scanned_file.filename if scanned_file else 'Sin archivo'}",
                created_by=uuid.UUID(str(eff_user_id)) if eff_user_id else None
            )
            db.add(new_inv)
            await db.flush()
            await _sync_manual_invoice_lines(new_inv, po, replace_existing=False)

            await db.commit()
            match_res, stage4_changes = await _apply_stage4_and_finalize(new_inv, str(new_inv.id), new_inv.numero_factura)
            return {
                "success": True,
                "factura_id": str(new_inv.id),
                "numero_factura": new_inv.numero_factura,
                "total": float(new_inv.total),
                "matching": match_res,
                "stage4_updates": stage4_changes,
                "comprobante_url": new_inv.comprobante_url
            }
        else:
            raise HTTPException(status_code=400, detail="Debe proporcionar un archivo XML, seleccionar una factura existente o adjuntar la factura escaneada.")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error al recibir factura para pedido: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/purchases/invoices/{invoice_id}/3way-match", response_model=Perform3WayMatchResponse)
async def get_invoice_match(invoice_id: str, db: AsyncSession = Depends(get_db)):
    try:
        return await matching_service.perform_3way_match(db=db, invoice_id=invoice_id)
    except Exception as e:
        logger.error(f"Error al consultar 3-Way Match: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/purchases/invoices/{invoice_id}/adjust-total")
async def adjust_invoice_total(
    invoice_id: str,
    body: AdjustInvoiceTotalRequest,
    db: AsyncSession = Depends(get_db)
):
    try:
        from api.src.financial.models import SupplierInvoice
        import uuid
        inv_uuid = uuid.UUID(invoice_id)
        inv_q = select(SupplierInvoice).where(SupplierInvoice.id == inv_uuid)
        inv_res = await db.execute(inv_q)
        invoice = inv_res.scalar_one_or_none()
        if not invoice:
            raise HTTPException(status_code=404, detail="Factura no encontrada.")

        old_total = invoice.total or Decimal("0")
        new_total = body.total_factura_impreso.quantize(Decimal("1"))
        diff = new_total - old_total

        pagado = old_total - (invoice.saldo_pendiente or old_total)
        invoice.total = new_total
        invoice.saldo_pendiente = max(Decimal("0"), new_total - pagado)
        motivo_str = (body.motivo or "Ajuste de redondeo impreso").strip()
        invoice.notas = f"{(invoice.notas or '').strip()} [{motivo_str}: {diff:+,} ₲]".strip()

        await db.commit()

        match_res = await matching_service.perform_3way_match(db, invoice_id, body.user_id)
        return {
            "success": True,
            "invoice_id": str(invoice.id),
            "numero_factura": invoice.numero_factura,
            "total_anterior": float(old_total),
            "nuevo_total": float(new_total),
            "diferencia": float(diff),
            "matching": match_res,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error ajustando total de factura {invoice_id}: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/purchases/invoices/{invoice_id}/attach-scanned-file")
async def attach_scanned_file_to_invoice(
    invoice_id: str,
    file: Optional[UploadFile] = File(None),
    files: Optional[list[UploadFile]] = File(None),
    db: AsyncSession = Depends(get_db)
):
    try:
        from api.src.financial.models import SupplierInvoice
        inv_uuid = uuid.UUID(invoice_id)
        invoice = await db.get(SupplierInvoice, inv_uuid)
        if not invoice:
            raise HTTPException(status_code=404, detail="Factura no encontrada.")

        all_files = []
        if files:
            all_files.extend(files)
        if file:
            all_files.append(file)

        valid_data = []
        for f in all_files:
            if f and f.filename:
                b = await f.read()
                if len(b) > 0:
                    valid_data.append((b, f.filename))

        if not valid_data:
            raise HTTPException(status_code=400, detail="No se seleccionó ningún archivo de hoja escaneada.")

        url = _save_scanned_files(valid_data)
        invoice.comprobante_url = url
        await db.commit()
        return {
            "success": True,
            "invoice_id": str(invoice.id),
            "comprobante_url": url,
            "total_hojas": len(valid_data)
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error adjuntando archivo escaneado a factura {invoice_id}: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))


# ── SOLICITUDES Y RESOLUCIÓN DE NOTAS DE CRÉDITO ("Sin NC no hay pago") ───────

@router.get("/companies/{company_id}/supplier-nc-requests", response_model=list[SupplierNcRequestResponse])
async def list_supplier_nc_requests(
    company_id: str,
    estado: Optional[str] = Query(None),
    supplier_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db)
):
    from sqlalchemy import select
    from api.src.purchases.models import SupplierNcRequest
    import uuid
    q = select(SupplierNcRequest).where(SupplierNcRequest.company_id == uuid.UUID(company_id))
    if estado and estado != "todos":
        q = q.where(SupplierNcRequest.estado == estado)
    elif not estado:
        q = q.where(SupplierNcRequest.estado.not_in(["cancelada", "anulada"]))
    if supplier_id:
        q = q.where(SupplierNcRequest.supplier_id == uuid.UUID(supplier_id))
    q = q.order_by(SupplierNcRequest.created_at.desc())
    res = await db.execute(q)
    return list(res.scalars().all())


@router.post("/purchases/supplier-nc-requests/{request_id}/resolve")
async def resolve_supplier_nc_request(
    request_id: str,
    body: ResolveSupplierNcRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        eff_user_id = str(body.user_id) if body.user_id else current_user.get("id")
        return await matching_service.resolve_supplier_nc(
            db=db,
            request_id=request_id,
            nc_recibida_numero=body.nc_recibida_numero,
            nc_recibida_timbrado=body.nc_recibida_timbrado,
            nc_recibida_monto=body.nc_recibida_monto,
            nc_recibida_fecha=body.nc_recibida_fecha,
            nc_recibida_cdc=body.nc_recibida_cdc,
            notas_credito=body.notas_credito,
            observaciones=body.observaciones,
            user_id=str(eff_user_id) if eff_user_id else None
        )
    except Exception as e:
        logger.error(f"Error al registrar NC del proveedor: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/purchases/supplier-nc-requests/{request_id}/dismiss")
async def dismiss_supplier_nc_request(
    request_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Archiva o desvincula una SNC histórica cuando la factura ya fue pagada o el reclamo caducó."""
    from api.src.purchases.models import SupplierNcRequest
    from api.src.financial.models import SupplierInvoice
    from sqlalchemy import select
    
    req_uuid = uuid.UUID(request_id)
    snc = (await db.execute(select(SupplierNcRequest).where(SupplierNcRequest.id == req_uuid))).scalar_one_or_none()
    if not snc:
        raise HTTPException(status_code=404, detail="SNC no encontrada")
    
    snc.estado = "resuelta"
    snc.resolved_at = datetime.now(timezone.utc)
    snc.observaciones = f"{(snc.observaciones or '').strip()} [Archivada manualmente en histórico]".strip()
    
    # Si la factura asociada estaba bloqueada por esta SNC, liberarla
    if snc.invoice_id:
        inv = (await db.execute(select(SupplierInvoice).where(SupplierInvoice.id == snc.invoice_id))).scalar_one_or_none()
        if inv and (inv.bloqueada_para_pago or inv.estado == "retenida_discrepancia"):
            inv.bloqueada_para_pago = False
            inv.motivo_bloqueo = None
            inv.monto_retenido_nc = Decimal("0")
            inv.requiere_nc = False
            inv.estado = "aprobada" if (inv.saldo_pendiente or 0) > 0 else "pagada"
            
    await db.commit()
    return {"success": True, "message": f"SNC {snc.numero_solicitud} archivada en histórico."}


# ── Devoluciones a Proveedores en Compras ──────────────────────────────────────

@router.get("/purchases/suppliers/{supplier_id}/products", response_model=list[SupplierProductItemResponse])
async def get_supplier_products(
    supplier_id: str,
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Retorna el catálogo de productos que vende el proveedor (directo e historial de facturas)."""
    cid = uuid.UUID(user.get("company_id") or company_id)
    sid = uuid.UUID(supplier_id)
    return await returns_service.list_supplier_products(db, cid, sid)


@router.get("/purchases/suppliers/{supplier_id}/products/{product_id}/invoices", response_model=list[ProductInvoiceOptionResponse])
async def get_product_invoices(
    supplier_id: str,
    product_id: str,
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Retorna las facturas de compra del proveedor donde figura un producto determinado."""
    cid = uuid.UUID(user.get("company_id") or company_id)
    sid = uuid.UUID(supplier_id)
    pid = uuid.UUID(product_id)
    return await returns_service.list_product_invoices(db, cid, sid, pid)


@router.post("/purchases/returns", status_code=201)
async def create_purchase_supplier_return(
    body: SupplierReturnCreateInput,
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Crea una devolución a proveedor en estado inicial 'pendiente'."""
    cid = uuid.UUID(user.get("company_id") or company_id)
    uid = uuid.UUID(str(user.get("id")))
    return await returns_service.create_supplier_return(db, cid, uid, body)


@router.put("/purchases/returns/{return_id}")
async def update_purchase_supplier_return(
    return_id: str,
    body: SupplierReturnUpdateInput,
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Edita una devolución a proveedor mientras no esté completamente aprobada."""
    cid = uuid.UUID(user.get("company_id") or company_id)
    uid = uuid.UUID(str(user.get("id")))
    return await returns_service.update_supplier_return(db, cid, uuid.UUID(return_id), uid, body)


@router.get("/purchases/returns")
async def list_purchase_supplier_returns(
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    estado: Optional[str] = Query(None),
    supplier_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Lista las devoluciones a proveedores enriquecidas con detalle de ítems, productos y facturas."""
    cid = uuid.UUID(user.get("company_id") or company_id)
    sid = uuid.UUID(supplier_id) if supplier_id else None
    return await returns_service.list_supplier_returns(db, cid, estado=estado, supplier_id=sid)


@router.post("/purchases/returns/{return_id}/approve")
async def approve_purchase_supplier_return(
    return_id: str,
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Aprueba la devolución para autorizar el retiro por el proveedor."""
    cid = uuid.UUID(user.get("company_id") or company_id)
    uid = uuid.UUID(str(user.get("id")))
    return await returns_service.approve_supplier_return(db, cid, uuid.UUID(return_id), uid)


@router.post("/purchases/returns/{return_id}/reject")
async def reject_purchase_supplier_return(
    return_id: str,
    body: SupplierReturnRejectInput,
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Rechaza la solicitud de devolución."""
    cid = uuid.UUID(user.get("company_id") or company_id)
    uid = uuid.UUID(str(user.get("id")))
    return await returns_service.reject_supplier_return(db, cid, uuid.UUID(return_id), uid, body.motivo_rechazo)


@router.post("/purchases/returns/{return_id}/complete")
async def complete_purchase_supplier_return(
    return_id: str,
    body: Optional[SupplierReturnCompleteInput] = None,
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """
    Completa la devolución:
    - Descuenta existencias en stock de inventario (genera movimiento negativo).
    - Registra 1 o N Notas de Crédito emitidas por el proveedor con sus aplicaciones contables.
    - Descuenta saldo de las facturas afectadas en cuentas por pagar.
    - Genera crédito a favor en cuenta corriente del proveedor.
    """
    cid = uuid.UUID(user.get("company_id") or company_id)
    uid = uuid.UUID(str(user.get("id")))
    nc_num = body.nota_credito_numero if body else None
    ncs = [nc.model_dump() for nc in body.notas_credito] if (body and body.notas_credito) else None
    enviar_a_perdida = bool(body.enviar_a_perdida) if body else False
    monto_perdida = body.monto_perdida if body else None
    motivo_perdida = body.motivo_perdida if body else None
    return await returns_service.complete_supplier_return(
        db, cid, uuid.UUID(return_id), uid, nc_num, ncs,
        enviar_a_perdida=enviar_a_perdida, monto_perdida=monto_perdida, motivo_perdida=motivo_perdida
    )


@router.post("/purchases/returns/{return_id}/credit-notes")
async def add_credit_notes_to_supplier_return_endpoint(
    return_id: str,
    body: SupplierReturnAddNCInput,
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """
    Agrega una o más Notas de Crédito a una devolución (incluso si ya fue completada previamente).
    Genera las Notas de Crédito formales en Finanzas y las aplicaciones a facturas.
    """
    cid = uuid.UUID(user.get("company_id") or company_id)
    uid = uuid.UUID(str(user.get("id")))
    ncs = [nc.model_dump() for nc in body.notas_credito]
    enviar_a_perdida = bool(body.enviar_a_perdida)
    monto_perdida = body.monto_perdida
    motivo_perdida = body.motivo_perdida
    return await returns_service.add_nc_to_supplier_return(
        db, cid, uuid.UUID(return_id), uid, ncs,
        enviar_a_perdida=enviar_a_perdida, monto_perdida=monto_perdida, motivo_perdida=motivo_perdida
    )


@router.get("/purchases/returns/{return_id}")
async def get_purchase_supplier_return_detail(
    return_id: str,
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Obtiene el detalle completo de una devolución a proveedor por ID."""
    cid = uuid.UUID(user.get("company_id") or company_id)
    ret = await returns_service.get_supplier_return(db, cid, uuid.UUID(return_id))
    if not ret:
        raise HTTPException(status_code=404, detail="Devolución no encontrada")
    return ret


@router.get("/purchases/returns/{return_id}/pdf")
async def export_purchase_supplier_return_pdf_endpoint(
    return_id: str,
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """
    Genera y entrega el Remito Oficial de Devolución a Proveedor en PDF A4.
    Diseño premium de Extra Supermercado con casillas oficiales de control y firmas para imprimir y remitir.
    """
    cid = uuid.UUID(user.get("company_id") or company_id)
    ret = await returns_service.get_supplier_return(db, cid, uuid.UUID(return_id))
    if not ret:
        raise HTTPException(status_code=404, detail="Devolución no encontrada")

    company = await _get_company_info(db, str(cid))
    user_name = user.get("nombre") or user.get("email") or "Auditoría de Compras"
    pdf_bytes = supplier_return_pdf.generate_supplier_return_pdf(company, ret, generated_by=user_name)
    codigo = ret.get("codigo") or f"DEV_{return_id[:8]}"
    filename = f"Remito_{codigo}.pdf"
    return StreamingResponse(
        iter([pdf_bytes]),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "Content-Length": str(len(pdf_bytes)),
        },
    )



# ── Visión 360° Integral del Proveedor (Cuentas por Pagar & Comercial) ────────

from api.src.purchases import supplier_360_service
from api.src.purchases import supplier_360_pdf
from api.src.purchases import supplier_return_pdf
from api.src.purchases import supplier_statement_service
from api.src.purchases import supplier_statement_pdf
from api.src.purchases import supplier_statement_excel


@router.get("/purchases/suppliers/{supplier_id}/360")
@router.get("/suppliers/{supplier_id}/360")
async def get_supplier_360_endpoint(
    supplier_id: str,
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Retorna la Visión 360° Integral del Proveedor con todas sus dimensiones financieras, operativas y de sell-out."""
    cid = uuid.UUID(user.get("company_id") or company_id)
    sid = uuid.UUID(supplier_id)
    return await supplier_360_service.get_supplier_360(db, cid, sid)


@router.get("/purchases/suppliers/{supplier_id}/360/pdf")
@router.get("/suppliers/{supplier_id}/360/pdf")
async def export_supplier_360_pdf_endpoint(
    supplier_id: str,
    tab: Optional[str] = Query(None, description="Pestaña específica a exportar en PDF (deudas, nc_reclamos, cheques, pagos, compras, stock, informe) o todas si es None"),
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Genera y descarga el Informe Gerencial 360° del Proveedor en PDF editorial de alta fidelidad, con soporte por pestaña."""
    cid = uuid.UUID(user.get("company_id") or company_id)
    sid = uuid.UUID(supplier_id)
    data = await supplier_360_service.get_supplier_360(db, cid, sid)
    company = await _get_company_info(db, str(cid))
    user_name = user.get("nombre") or user.get("email") or "Auditoría Financiera"
    pdf_bytes = supplier_360_pdf.generate_supplier_360_pdf(company, data, generated_by=user_name, tab=tab)
    rz_clean = (data.get("supplier", {}).get("razon_social") or "proveedor").replace(" ", "_")
    tab_suffix = f"_{tab}" if tab else ""
    filename = f"Informe_360_{rz_clean}{tab_suffix}.pdf"
    return StreamingResponse(
        iter([pdf_bytes]),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(pdf_bytes)),
        },
    )


# ── Extracto de Cuenta Corriente y Punteo Físico de Proveedor ──────────────────

@router.get("/purchases/suppliers/{supplier_id}/account-statement")
@router.get("/suppliers/{supplier_id}/account-statement")
async def get_supplier_account_statement_endpoint(
    supplier_id: str,
    fecha_desde: Optional[date] = Query(None, description="Fecha inicio del extracto"),
    fecha_hasta: Optional[date] = Query(None, description="Fecha fin del extracto"),
    solo_pendientes: bool = Query(False, description="Filtrar solo comprobantes pendientes/con saldo"),
    ordenar_por: str = Query("numero_factura", description="Ordenar por 'numero_factura' o 'fecha'"),
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Retorna el extracto de cuenta corriente (facturas, NCs, pagos) ordenado por N° de factura o cronológico."""
    cid = uuid.UUID(user.get("company_id") or company_id)
    sid = uuid.UUID(supplier_id)
    return await supplier_statement_service.get_supplier_account_statement(
        db, cid, sid, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta, solo_pendientes=solo_pendientes, ordenar_por=ordenar_por
    )


@router.get("/purchases/suppliers/{supplier_id}/account-statement/pdf")
@router.get("/suppliers/{supplier_id}/account-statement/pdf")
async def export_supplier_account_statement_pdf_endpoint(
    supplier_id: str,
    fecha_desde: Optional[date] = Query(None, description="Fecha inicio del extracto"),
    fecha_hasta: Optional[date] = Query(None, description="Fecha fin del extracto"),
    solo_pendientes: bool = Query(False, description="Filtrar solo comprobantes pendientes/con saldo"),
    ordenar_por: str = Query("numero_factura", description="Ordenar por 'numero_factura' o 'fecha'"),
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Genera y descarga el PDF oficial A4 Landscape para punteo físico de deudas contra el extracto del proveedor."""
    cid = uuid.UUID(user.get("company_id") or company_id)
    sid = uuid.UUID(supplier_id)
    data = await supplier_statement_service.get_supplier_account_statement(
        db, cid, sid, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta, solo_pendientes=solo_pendientes, ordenar_por=ordenar_por
    )
    company = await _get_company_info(db, str(cid))
    user_name = user.get("nombre") or user.get("email") or "Tesorería / Cuentas por Pagar"
    pdf_bytes = supplier_statement_pdf.generate_supplier_statement_pdf(company, data, generated_by=user_name)
    rz_clean = (data.get("supplier", {}).get("razon_social") or "proveedor").replace(" ", "_").replace("/", "_")
    p_suf = f"_{fecha_desde}_{fecha_hasta}" if (fecha_desde and fecha_hasta) else ""
    filename = f"Extracto_Punteo_{rz_clean}{p_suf}.pdf"
    return StreamingResponse(
        iter([pdf_bytes]),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(pdf_bytes)),
        },
    )


@router.get("/purchases/suppliers/{supplier_id}/account-statement/excel")
@router.get("/suppliers/{supplier_id}/account-statement/excel")
async def export_supplier_account_statement_excel_endpoint(
    supplier_id: str,
    fecha_desde: Optional[date] = Query(None, description="Fecha inicio del extracto"),
    fecha_hasta: Optional[date] = Query(None, description="Fecha fin del extracto"),
    solo_pendientes: bool = Query(False, description="Filtrar solo comprobantes pendientes/con saldo"),
    ordenar_por: str = Query("numero_factura", description="Ordenar por 'numero_factura' o 'fecha'"),
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Genera y descarga el archivo Excel oficial (.xlsx) para punteo y conciliación de deudas contra el extracto del proveedor."""
    cid = uuid.UUID(user.get("company_id") or company_id)
    sid = uuid.UUID(supplier_id)
    data = await supplier_statement_service.get_supplier_account_statement(
        db, cid, sid, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta, solo_pendientes=solo_pendientes, ordenar_por=ordenar_por
    )
    excel_bytes = supplier_statement_excel.generate_supplier_statement_excel(data)
    rz_clean = (data.get("supplier", {}).get("razon_social") or "proveedor").replace(" ", "_").replace("/", "_")
    p_suf = f"_{fecha_desde}_{fecha_hasta}" if (fecha_desde and fecha_hasta) else ""
    filename = f"Extracto_Punteo_{rz_clean}{p_suf}.xlsx"
    return StreamingResponse(
        iter([excel_bytes]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(excel_bytes)),
        },
    )

