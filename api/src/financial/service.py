"""Financial service — AP, banking, cash flow, budgets, payment runs, dashboards"""

import asyncio
from collections import defaultdict
from typing import Any, Optional, List, Dict

from sqlalchemy import select, func, and_, or_, text, case, delete, update
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, timezone, date, timedelta
from zoneinfo import ZoneInfo
from decimal import Decimal
from pathlib import Path
import json
import re
import uuid
import logging

logger = logging.getLogger(__name__)

from api.src.financial.models import (
    SupplierInvoice, SupplierInvoicePayment, SupplierInvoiceItem,
    BankAccount, BankTransaction,
    BankBalanceCorrectionRequest,
    APPaymentApprovalRequest,
    CashFlowProjection, Budget,
    PaymentRun, PaymentRunItem,
    SupplierCreditNote, SupplierCreditNoteApplication, SupplierReturn, PayrollMovement,
    SupplierPaymentOrder, SupplierPaymentOrderAllocation, SupplierPaymentOrderDisbursement,
)
from api.src.financial.schemas import (
    SupplierInvoiceCreate, SupplierInvoicePaymentCreate,
    BankAccountCreate, BankAccountUpdate,
    BankTransactionCreate, BankTransferCreate,
    CashFlowProjectionUpdate,
    BudgetCreate, BudgetUpdate,
    PaymentRunCreate,
    CashFlowAlertConfig,
    SupplierCreditNoteCreate, SupplierCreditNoteApply,
    SupplierPaymentOrderCreate, SupplierPaymentOrderDisburse, SupplierPaymentOrderUpdate,
    PaymentOrderDisbursementCreate,
    MultiSupplierPaymentBatchCreate,
    SettleValesAndPayRequest,
    SupplierLegalInvoiceInput,
    InvoiceClassificationUpdate,
)
from api.src.purchases.models import Supplier, PurchaseReceipt, PurchaseReceiptItem, PurchaseOrder, PurchaseOrderItem
from api.src.products.models import Product
from api.src.caja.models import VaultEntry, CashRegisterMovement
from api.src.petty_cash.models import PettyCashFund, PettyCashFundMovement
from api.src.cheques.models import Cheque, ChequeHistorial
from fastapi import HTTPException



# ── Helpers ───────────────────────────────────────────────────────────────────

import re

TZ_ASUNCION = ZoneInfo("America/Asuncion")


def _now() -> datetime:
    return datetime.now(TZ_ASUNCION)


def _today() -> date:
    return datetime.now(TZ_ASUNCION).date()


def _safe_uuid(val: object) -> uuid.UUID | None:
    if not val:
        return None
    if isinstance(val, uuid.UUID):
        return val
    try:
        return uuid.UUID(str(val))
    except (ValueError, TypeError):
        return None


def _clean_doc_number(num: str | None) -> str:
    """Extrae el formato canónico 001-001-0001234 o los dígitos limpios sin timbrado prefijado."""
    if not num:
        return ""
    s = str(num).strip()
    parts = [p.strip() for p in s.split(" - ") if p.strip()]
    if len(parts) > 1:
        for p in parts:
            if "-" in p:
                return p
        return parts[-1]
    return s


def _doc_numbers_match(num1: str | None, num2: str | None) -> bool:
    if not num1 or not num2:
        return False
    c1 = _clean_doc_number(num1)
    c2 = _clean_doc_number(num2)
    if c1 == c2 or c1.endswith(c2) or c2.endswith(c1):
        return True
    d1 = re.sub(r"\D", "", c1)
    d2 = re.sub(r"\D", "", c2)
    return bool(d1 and d2 and (d1 == d2 or d1.endswith(d2) or d2.endswith(d1)))


# ── AP: Supplier Invoices ──────────────────────────────────────────────────────

async def create_invoice(db: AsyncSession, data: SupplierInvoiceCreate, user_id: str | None = None) -> SupplierInvoice:
    from api.src.purchases.utils import normalize_invoice_number
    norm_num = normalize_invoice_number(data.numero_factura) or data.numero_factura.strip()
    cands = list({c for c in [norm_num, data.numero_factura.strip()] if c})

    ex_q = select(SupplierInvoice).where(
        SupplierInvoice.company_id == data.company_id,
        SupplierInvoice.supplier_id == data.supplier_id,
        SupplierInvoice.numero_factura.in_(cands),
        SupplierInvoice.estado.not_in(["cancelada", "cancelado", "anulada"])
    )
    ex_res = await db.execute(ex_q)
    if ex_res.scalars().first():
        raise HTTPException(
            status_code=409,
            detail=f"La factura {data.numero_factura} ya se encuentra registrada para este proveedor."
        )

    is_contado = (data.condicion == "contado")
    from api.src.petty_cash.models import Expense
    exp_q = select(Expense).where(
        Expense.company_id == data.company_id,
        Expense.numero_factura == norm_num
    )
    if data.supplier_id:
        exp_q = exp_q.where((Expense.supplier_id == data.supplier_id) | (Expense.supplier_id.is_(None)))
    exp_match = (await db.execute(exp_q)).scalars().first()

    is_rendido = bool(exp_match and (exp_match.fund_id or exp_match.estado in ("aprobado", "pagado") or exp_match.rendicion_id))
    is_pagada_directa = is_contado or is_rendido

    init_saldo = Decimal("0") if is_pagada_directa else data.total
    init_estado = "pagada" if is_pagada_directa else "pendiente"

    invoice = SupplierInvoice(
        company_id=data.company_id,
        supplier_id=data.supplier_id,
        numero_factura=norm_num,
        timbrado=data.timbrado,
        cdc=data.cdc,
        fecha_emision=data.fecha_emision,
        fecha_recepcion=data.fecha_recepcion or _today(),
        fecha_vencimiento=data.fecha_vencimiento,
        subtotal=data.subtotal,
        descuento=data.descuento,
        iva_10=data.iva_10,
        iva_5=data.iva_5,
        total=data.total,
        saldo_pendiente=init_saldo,
        moneda=data.moneda,
        tipo_cambio=data.tipo_cambio,
        total_brl=data.total_brl if data.total_brl is not None else (
            (data.total / data.tipo_cambio).quantize(Decimal("0.01")) if data.moneda == "BRL" and data.tipo_cambio and data.tipo_cambio > 1 else (data.total if data.moneda == "BRL" else None)
        ),
        saldo_pendiente_brl=data.saldo_pendiente_brl if data.saldo_pendiente_brl is not None else (
            Decimal("0") if is_pagada_directa else (
                data.total_brl if data.total_brl is not None else (
                    (data.total / data.tipo_cambio).quantize(Decimal("0.01")) if data.moneda == "BRL" and data.tipo_cambio and data.tipo_cambio > 1 else (data.total if data.moneda == "BRL" else None)
                )
            )
        ),
        purchase_order_id=data.purchase_order_id,
        receipt_id=data.receipt_id,
        condicion=data.condicion,
        tipo_comprobante=data.tipo_comprobante,
        estado=init_estado,
        concepto=data.concepto,
        notas=data.notas,
        comprobante_url=data.comprobante_url,
        created_by=uuid.UUID(user_id) if user_id else None,
    )
    db.add(invoice)
    await db.flush()

    if exp_match:
        exp_match.supplier_invoice_id = invoice.id
        if not exp_match.supplier_id and data.supplier_id:
            exp_match.supplier_id = data.supplier_id

    if is_pagada_directa:
        p_medio = "fondo_fijo" if (exp_match and exp_match.fund_id) else ("efectivo" if is_rendido else "contado")
        ref_txt = f"Gasto Rendido/Fondo Fijo ({exp_match.descripcion or ''})" if is_rendido else "Factura Contado - Cancelada en mostrador / origen"
        db.add(SupplierInvoicePayment(
            invoice_id=invoice.id,
            payment_method=p_medio,
            monto=data.total,
            moneda=data.moneda or "PYG",
            fecha_pago=data.fecha_emision or _today(),
            referencia=ref_txt[:250],
            petty_cash_fund_id=exp_match.fund_id if exp_match else None,
            estado="conciliado",
        ))

    await db.refresh(invoice)
    return invoice


async def list_invoices(
    db: AsyncSession, company_id: str,
    estado: str | None = None, supplier_id: str | None = None,
    vencidas: bool | None = None,
    desde: date | None = None, hasta: date | None = None,
    limit: int | None = None, offset: int = 0,
    order_by: str | None = None,
    fecha_corte: date | None = None,
) -> list[SupplierInvoice]:
    cid = company_id if isinstance(company_id, uuid.UUID) else uuid.UUID(str(company_id))
    today = _today()
    is_snapshot = bool(fecha_corte and fecha_corte < today)

    query = select(SupplierInvoice).where(SupplierInvoice.company_id == cid)
    if is_snapshot:
        query = query.where(
            SupplierInvoice.fecha_emision <= fecha_corte,
            SupplierInvoice.estado.notin_(("anulada", "anulado", "cancelada", "cancelado")),
        )
    else:
        if estado:
            if "," in estado:
                estados = [e.strip() for e in estado.split(",") if e.strip()]
                query = query.where(SupplierInvoice.estado.in_(estados))
            else:
                query = query.where(SupplierInvoice.estado == estado)
        if vencidas:
            query = query.where(
                SupplierInvoice.fecha_vencimiento < today,
                SupplierInvoice.estado.in_(["pendiente", "aprobada", "parcial"]),
            )
        if desde:
            query = query.where(SupplierInvoice.fecha_emision >= desde)
        if hasta:
            query = query.where(SupplierInvoice.fecha_emision <= hasta)

    if supplier_id:
        sid = supplier_id if isinstance(supplier_id, uuid.UUID) else uuid.UUID(str(supplier_id))
        query = query.where(SupplierInvoice.supplier_id == sid)

    if order_by in ("newest", "fecha_desc", "recientes", "created_desc"):
        query = query.order_by(
            SupplierInvoice.fecha_emision.desc().nullslast(),
            SupplierInvoice.created_at.desc(),
        )
    else:
        query = query.order_by(
            case((SupplierInvoice.saldo_pendiente > 0, 0), else_=1),
            SupplierInvoice.fecha_vencimiento.asc(),
            SupplierInvoice.fecha_emision.desc(),
        )
    if not is_snapshot:
        query = query.offset(offset)
        if limit is not None:
            query = query.limit(limit)
    result = await db.execute(query)
    invoices = list(result.scalars().all())

    if is_snapshot and invoices:
        post_pay_q = (
            select(
                SupplierInvoicePayment.invoice_id,
                func.coalesce(func.sum(SupplierInvoicePayment.monto), 0).label("paid_after"),
            )
            .join(SupplierInvoice, SupplierInvoice.id == SupplierInvoicePayment.invoice_id)
            .where(
                SupplierInvoice.company_id == cid,
                SupplierInvoicePayment.fecha_pago > fecha_corte,
                SupplierInvoicePayment.estado.notin_(("anulado", "anulada", "cancelado", "cancelada")),
            )
            .group_by(SupplierInvoicePayment.invoice_id)
        )
        post_res = await db.execute(post_pay_q)
        paid_after_map = {r.invoice_id: Decimal(str(r.paid_after or 0)) for r in post_res.all()}

        snapped_invoices: list[SupplierInvoice] = []
        for inv in invoices:
            db.expunge(inv)
            base_saldo = Decimal(str(inv.saldo_pendiente or 0))
            after = paid_after_map.get(inv.id, Decimal("0"))
            total_amt = Decimal(str(inv.total or 0))
            snap_saldo = min(total_amt, base_saldo + after) if total_amt > 0 else (base_saldo + after)
            inv.saldo_pendiente = snap_saldo
            if snap_saldo <= 0:
                inv.estado = "pagada"
            elif total_amt > 0 and snap_saldo < total_amt:
                inv.estado = "parcial"
            elif inv.estado in ("pagada", "pagado"):
                inv.estado = "pendiente"
            if vencidas and not (snap_saldo > 0 and inv.fecha_vencimiento and inv.fecha_vencimiento < fecha_corte):
                continue
            snapped_invoices.append(inv)

        if offset:
            snapped_invoices = snapped_invoices[offset:]
        if limit is not None:
            snapped_invoices = snapped_invoices[:limit]
        invoices = snapped_invoices

    # SupplierInvoiceResponse expone supplier_nombre pero SupplierInvoice no
    # tiene relationship() a Supplier -- sin esto el frontend cae al fallback
    # de mostrar los primeros 8 caracteres del UUID de supplier_id en la
    # columna "Proveedor", que es ilegible.
    supplier_ids = {i.supplier_id for i in invoices if i.supplier_id}
    if supplier_ids:
        sup_result = await db.execute(select(Supplier.id, Supplier.razon_social, Supplier.ruc).where(Supplier.id.in_(supplier_ids)))
        sup_map = {row.id: (row.razon_social, row.ruc) for row in sup_result.all()}
        for inv in invoices:
            if inv.supplier_id in sup_map:
                inv.supplier_nombre = sup_map[inv.supplier_id][0]
                inv.supplier_ruc = sup_map[inv.supplier_id][1]

    # Enriquecer con número de Orden de Compra (OC) vinculada
    po_ids = {i.purchase_order_id for i in invoices if i.purchase_order_id}
    rec_ids = {i.receipt_id for i in invoices if i.receipt_id and not i.purchase_order_id}
    rec_to_po: dict[uuid.UUID, uuid.UUID] = {}

    if rec_ids:
        r_res = await db.execute(
            select(PurchaseReceipt.id, PurchaseReceipt.purchase_order_id).where(PurchaseReceipt.id.in_(rec_ids))
        )
        for r_id, r_poid in r_res.all():
            if r_poid:
                rec_to_po[r_id] = r_poid
                po_ids.add(r_poid)

    auto_rec_nums = [
        i.numero_factura.replace("AUTO-", "")
        for i in invoices
        if i.numero_factura and i.numero_factura.startswith("AUTO-REC-") and not i.purchase_order_id and not i.receipt_id
    ]
    auto_num_to_po: dict[str, uuid.UUID] = {}
    if auto_rec_nums:
        rec_num_res = await db.execute(
            select(PurchaseReceipt.numero, PurchaseReceipt.purchase_order_id).where(PurchaseReceipt.numero.in_(auto_rec_nums))
        )
        for r_num, r_poid in rec_num_res.all():
            if r_poid:
                auto_num_to_po[f"AUTO-{r_num}"] = r_poid
                po_ids.add(r_poid)

    if po_ids:
        po_res = await db.execute(
            select(PurchaseOrder.id, PurchaseOrder.numero).where(PurchaseOrder.id.in_(po_ids))
        )
        po_map = {row.id: row.numero for row in po_res.all()}
        for inv in invoices:
            target_po = (
                inv.purchase_order_id
                or rec_to_po.get(inv.receipt_id)
                or auto_num_to_po.get(inv.numero_factura)
            )
            if target_po and target_po in po_map:
                inv.purchase_order_numero = po_map[target_po]
                inv.oc_numero = po_map[target_po]

    # Enriquecer con Notas de Crédito y Solicitudes de NC (SNC) vinculadas
    await enrich_invoices_with_nc_and_snc(db, cid, invoices)
    return invoices


async def enrich_invoices_with_nc_and_snc(
    db: AsyncSession, company_id: uuid.UUID, invoices: list[SupplierInvoice]
) -> None:
    """Enriquece una lista de facturas con sus Notas de Crédito aplicadas y sus
    Solicitudes de Nota de Crédito (SNC) históricas y activas."""
    if not invoices:
        return

    inv_ids = [i.id for i in invoices if i.id]
    nc_map: dict[uuid.UUID, list[dict]] = {i.id: [] for i in invoices}
    snc_map: dict[uuid.UUID, list[dict]] = {i.id: [] for i in invoices}

    if inv_ids:
        # 1. Aplicaciones registradas formalmente en supplier_credit_note_applications
        if len(inv_ids) > 200:
            app_q = (
                select(
                    SupplierCreditNoteApplication.invoice_id,
                    SupplierCreditNoteApplication.monto_aplicado,
                    SupplierCreditNoteApplication.fecha.label("fecha_aplicacion"),
                    SupplierCreditNote.id.label("nc_id"),
                    SupplierCreditNote.numero.label("nc_numero"),
                    SupplierCreditNote.timbrado.label("nc_timbrado"),
                    SupplierCreditNote.motivo.label("nc_motivo"),
                    SupplierCreditNote.monto.label("nc_monto_total"),
                )
                .join(SupplierCreditNote, SupplierCreditNote.id == SupplierCreditNoteApplication.credit_note_id)
                .where(SupplierCreditNote.company_id == company_id)
            )
        else:
            app_q = (
                select(
                    SupplierCreditNoteApplication.invoice_id,
                    SupplierCreditNoteApplication.monto_aplicado,
                    SupplierCreditNoteApplication.fecha.label("fecha_aplicacion"),
                    SupplierCreditNote.id.label("nc_id"),
                    SupplierCreditNote.numero.label("nc_numero"),
                    SupplierCreditNote.timbrado.label("nc_timbrado"),
                    SupplierCreditNote.motivo.label("nc_motivo"),
                    SupplierCreditNote.monto.label("nc_monto_total"),
                )
                .join(SupplierCreditNote, SupplierCreditNote.id == SupplierCreditNoteApplication.credit_note_id)
                .where(SupplierCreditNoteApplication.invoice_id.in_(inv_ids))
            )
        app_res = await db.execute(app_q)
        for row in app_res.all():
            if row.invoice_id in nc_map:
                nc_map[row.invoice_id].append({
                    "id": str(row.nc_id),
                    "numero": row.nc_numero,
                    "timbrado": row.nc_timbrado,
                    "motivo": row.nc_motivo or "Nota de crédito",
                    "monto_aplicado": float(row.monto_aplicado or 0),
                    "monto_total": float(row.nc_monto_total or 0),
                    "fecha": row.fecha_aplicacion.isoformat() if row.fecha_aplicacion else None,
                })

        # 2. Vinculación directa por número de factura origen del mismo proveedor (incluye saldo_disponible 0)
        sup_ids = {i.supplier_id for i in invoices if i.supplier_id}
        if sup_ids:
            nc_orig_q = select(
                SupplierCreditNote.id,
                SupplierCreditNote.numero,
                SupplierCreditNote.timbrado,
                SupplierCreditNote.numero_factura_origen,
                SupplierCreditNote.motivo,
                SupplierCreditNote.monto,
                SupplierCreditNote.saldo_disponible,
                SupplierCreditNote.fecha,
                SupplierCreditNote.supplier_id,
            ).where(
                SupplierCreditNote.company_id == company_id,
                SupplierCreditNote.cancelado == False,
            )
            if len(sup_ids) < 300:
                nc_orig_q = nc_orig_q.where(SupplierCreditNote.supplier_id.in_(sup_ids))

            nc_orig_res = await db.execute(nc_orig_q)
            
            # Indexar NCs en O(N) por (supplier_id, doc_normalizado)
            nc_by_sup_doc: dict[tuple[uuid.UUID, str], list] = {}
            for nc in nc_orig_res.all():
                raw = nc.numero_factura_origen
                if not raw:
                    continue
                d = re.sub(r"\D", "", str(raw))
                key = str(int(d)) if d else str(raw).strip().lower()
                nc_by_sup_doc.setdefault((nc.supplier_id, key), []).append(nc)

            # Buscar coincidencias en O(1) por factura
            for inv in invoices:
                raw_inv = inv.numero_factura
                if not raw_inv or not inv.supplier_id:
                    continue
                d_inv = re.sub(r"\D", "", str(raw_inv))
                key_inv = str(int(d_inv)) if d_inv else str(raw_inv).strip().lower()
                matches = nc_by_sup_doc.get((inv.supplier_id, key_inv), [])
                for nc in matches:
                    if not any(x["id"] == str(nc.id) for x in nc_map[inv.id]):
                        nc_map[inv.id].append({
                            "id": str(nc.id),
                            "numero": nc.numero,
                            "timbrado": nc.timbrado,
                            "motivo": nc.motivo or "Nota de crédito",
                            "monto_aplicado": float(nc.monto or 0),
                            "monto_total": float(nc.monto or 0),
                            "fecha": nc.fecha.isoformat() if nc.fecha else None,
                        })

        # 3. Solicitudes de Nota de Crédito (SNC) vinculadas a estas facturas (pendientes y resueltas)
        from api.src.purchases.models import SupplierNcRequest
        if len(inv_ids) > 200:
            snc_q = (
                select(SupplierNcRequest)
                .where(SupplierNcRequest.company_id == company_id)
                .order_by(SupplierNcRequest.created_at.desc())
            )
        else:
            snc_q = (
                select(SupplierNcRequest)
                .where(SupplierNcRequest.invoice_id.in_(inv_ids))
                .order_by(SupplierNcRequest.created_at.desc())
            )
        snc_res = await db.execute(snc_q)
        for snc in snc_res.scalars().all():
            if snc.invoice_id in snc_map:
                snc_map[snc.invoice_id].append({
                    "id": str(snc.id),
                    "numero_solicitud": snc.numero_solicitud,
                "tipo_motivo": snc.tipo_motivo,
                "monto_reclamado": float(snc.monto_reclamado or 0),
                "estado": snc.estado,
                "observaciones": snc.observaciones,
                "nc_recibida_numero": snc.nc_recibida_numero,
                "nc_recibida_timbrado": snc.nc_recibida_timbrado,
                "nc_recibida_monto": float(snc.nc_recibida_monto or 0) if snc.nc_recibida_monto else None,
                "nc_recibida_fecha": snc.nc_recibida_fecha.isoformat() if snc.nc_recibida_fecha else None,
                "created_at": snc.created_at.isoformat() if snc.created_at else None,
                "resolved_at": snc.resolved_at.isoformat() if snc.resolved_at else None,
            })

    for inv in invoices:
        inv.notas_credito = nc_map.get(inv.id, [])
        inv.solicitudes_nc = snc_map.get(inv.id, [])


async def get_invoice(db: AsyncSession, invoice_id: str) -> SupplierInvoice | None:
    result = await db.execute(select(SupplierInvoice).where(SupplierInvoice.id == uuid.UUID(invoice_id)))
    return result.scalar_one_or_none()


async def get_invoice_with_payments(db: AsyncSession, invoice_id: str) -> SupplierInvoice | None:
    result = await db.execute(
        select(SupplierInvoice)
        .options(selectinload(SupplierInvoice.payments))
        .where(SupplierInvoice.id == uuid.UUID(invoice_id))
    )
    invoice = result.scalar_one_or_none()
    if invoice and invoice.supplier_id:
        sup_result = await db.execute(select(Supplier.razon_social, Supplier.ruc).where(Supplier.id == invoice.supplier_id))
        row = sup_result.first()
        if row:
            invoice.supplier_nombre = row[0]
            invoice.supplier_ruc = row[1]
        await enrich_invoices_with_nc_and_snc(db, invoice.company_id, [invoice])
    return invoice


async def enrich_invoice_items(db: AsyncSession, invoice: SupplierInvoice) -> list[dict]:
    """Resuelve los ítems que componen la factura a través de la cascada:
    1. supplier_invoice_items (ítems directos cargados en la factura)
    2. purchase_receipt_items (a través de receipt_id o AUTO-REC-...)
    3. purchase_order_items (a través de purchase_order_id)
    4. Línea sintética basada en el concepto de la factura
    """
    if not invoice or not invoice.id:
        return []

    # 1. Ítems directos de la factura
    direct_res = await db.execute(
        select(SupplierInvoiceItem)
        .where(SupplierInvoiceItem.invoice_id == invoice.id)
        .order_by(SupplierInvoiceItem.created_at.asc())
    )
    direct_items = list(direct_res.scalars().all())
    if direct_items:
        p_ids = [it.product_id for it in direct_items if it.product_id]
        p_map = {}
        if p_ids:
            p_res = await db.execute(
                select(Product.id, Product.sku, Product.codigo_barra, Product.nombre, Product.tipo_producto, Product.iva_tasa)
                .where(Product.id.in_(p_ids))
            )
            p_map = {row.id: row for row in p_res.all()}

        items = []
        for it in direct_items:
            prod = p_map.get(it.product_id)
            items.append({
                "id": it.id,
                "invoice_id": it.invoice_id,
                "product_id": it.product_id,
                "sku": prod.sku if prod else None,
                "codigo_barra": prod.codigo_barra if prod else None,
                "codigo_proveedor": it.codigo_proveedor,
                "descripcion": it.descripcion or (prod.nombre if prod else "Artículo de factura"),
                "cantidad": it.cantidad,
                "precio_unitario": it.precio_unitario,
                "descuento": it.descuento or Decimal("0"),
                "iva_tasa": it.iva_tasa or (prod.iva_tasa if prod and prod.iva_tasa is not None else Decimal("10")),
                "total": it.total,
                "tipo_producto": prod.tipo_producto if prod else ("insumo" if invoice.tipo_comprobante in ("gasto", "insumo_gasto") else "producto"),
                "origen": "direct",
            })
        return items

    # 2. Recepción vinculada (PurchaseReceipt -> purchase_receipt_items)
    target_receipt_id = invoice.receipt_id
    if not target_receipt_id and invoice.numero_factura and invoice.numero_factura.startswith("AUTO-REC-"):
        rec_num = invoice.numero_factura.replace("AUTO-", "")
        rec_res = await db.execute(select(PurchaseReceipt.id).where(PurchaseReceipt.numero == rec_num))
        target_receipt_id = rec_res.scalar_one_or_none()

    if target_receipt_id:
        r_items_res = await db.execute(
            select(PurchaseReceiptItem, Product)
            .outerjoin(Product, Product.id == PurchaseReceiptItem.product_id)
            .where(PurchaseReceiptItem.receipt_id == target_receipt_id)
            .order_by(PurchaseReceiptItem.created_at.asc())
        )
        r_rows = r_items_res.all()
        if r_rows:
            items = []
            for r_item, prod in r_rows:
                items.append({
                    "id": r_item.id,
                    "invoice_id": invoice.id,
                    "product_id": r_item.product_id,
                    "sku": prod.sku if prod else None,
                    "codigo_barra": prod.codigo_barra if prod else None,
                    "codigo_proveedor": None,
                    "descripcion": prod.nombre if prod else f"Producto #{str(r_item.product_id)[:8]}",
                    "cantidad": r_item.cantidad_recibida or Decimal("1"),
                    "precio_unitario": r_item.costo_unitario or r_item.precio_unitario or Decimal("0"),
                    "descuento": Decimal("0"),
                    "iva_tasa": prod.iva_tasa if prod and prod.iva_tasa is not None else Decimal("10"),
                    "total": r_item.total or ((r_item.cantidad_recibida or Decimal("1")) * (r_item.costo_unitario or Decimal("0"))),
                    "tipo_producto": prod.tipo_producto if prod else ("insumo" if invoice.tipo_comprobante in ("gasto", "insumo_gasto") else "producto"),
                    "origen": "receipt",
                })
            return items

    # 3. Orden de compra vinculada (PurchaseOrder -> purchase_order_items)
    if invoice.purchase_order_id:
        po_items_res = await db.execute(
            select(PurchaseOrderItem, Product)
            .outerjoin(Product, Product.id == PurchaseOrderItem.product_id)
            .where(PurchaseOrderItem.purchase_order_id == invoice.purchase_order_id)
            .order_by(PurchaseOrderItem.created_at.asc())
        )
        po_rows = po_items_res.all()
        if po_rows:
            items = []
            for po_it, prod in po_rows:
                items.append({
                    "id": po_it.id,
                    "invoice_id": invoice.id,
                    "product_id": po_it.product_id,
                    "sku": prod.sku if prod else None,
                    "codigo_barra": prod.codigo_barra if prod else None,
                    "codigo_proveedor": None,
                    "descripcion": prod.nombre if prod else f"Producto #{str(po_it.product_id)[:8]}",
                    "cantidad": po_it.cantidad or Decimal("1"),
                    "precio_unitario": po_it.precio_unitario or Decimal("0"),
                    "descuento": getattr(po_it, "descuento", getattr(po_it, "descuento_pct", Decimal("0"))),
                    "iva_tasa": prod.iva_tasa if prod and prod.iva_tasa is not None else Decimal("10"),
                    "total": po_it.total or Decimal("0"),
                    "tipo_producto": prod.tipo_producto if prod else ("insumo" if invoice.tipo_comprobante in ("gasto", "insumo_gasto") else "producto"),
                    "origen": "order",
                })
            return items

    # 4. Línea sintética de concepto o global
    desc = invoice.concepto or f"Factura #{invoice.numero_factura}"
    return [{
        "id": None,
        "invoice_id": invoice.id,
        "product_id": None,
        "sku": None,
        "codigo_barra": None,
        "codigo_proveedor": None,
        "descripcion": desc,
        "cantidad": Decimal("1"),
        "precio_unitario": invoice.total,
        "descuento": Decimal("0"),
        "iva_tasa": Decimal("10"),
        "total": invoice.total,
        "tipo_producto": "insumo" if invoice.tipo_comprobante in ("gasto", "insumo_gasto") else "producto",
        "origen": "concepto",
    }]


async def get_invoice_detail_with_items(db: AsyncSession, invoice_id: str) -> dict | None:
    invoice = await get_invoice_with_payments(db, invoice_id)
    if not invoice:
        return None
    items = await enrich_invoice_items(db, invoice)

    po_numero = getattr(invoice, "purchase_order_numero", None)
    if not po_numero:
        if invoice.purchase_order_id:
            po_res = await db.execute(select(PurchaseOrder.numero).where(PurchaseOrder.id == invoice.purchase_order_id))
            po_numero = po_res.scalar_one_or_none()
        elif invoice.receipt_id:
            rec_res = await db.execute(
                select(PurchaseOrder.numero)
                .join(PurchaseReceipt, PurchaseReceipt.purchase_order_id == PurchaseOrder.id)
                .where(PurchaseReceipt.id == invoice.receipt_id)
            )
            po_numero = rec_res.scalar_one_or_none()

    data = {
        "id": invoice.id,
        "company_id": invoice.company_id,
        "supplier_id": invoice.supplier_id,
        "supplier_nombre": getattr(invoice, "supplier_nombre", None),
        "supplier_ruc": getattr(invoice, "supplier_ruc", None),
        "numero_factura": invoice.numero_factura,
        "timbrado": invoice.timbrado,
        "cdc": invoice.cdc,
        "fecha_emision": invoice.fecha_emision,
        "fecha_recepcion": invoice.fecha_recepcion,
        "fecha_vencimiento": invoice.fecha_vencimiento,
        "subtotal": invoice.subtotal,
        "descuento": invoice.descuento,
        "iva_10": invoice.iva_10,
        "iva_5": invoice.iva_5,
        "total": invoice.total,
        "saldo_pendiente": invoice.saldo_pendiente,
        "moneda": invoice.moneda,
        "tipo_cambio": invoice.tipo_cambio,
        "total_brl": invoice.total_brl,
        "saldo_pendiente_brl": invoice.saldo_pendiente_brl,
        "purchase_order_id": invoice.purchase_order_id,
        "purchase_order_numero": po_numero,
        "oc_numero": po_numero,
        "receipt_id": invoice.receipt_id,
        "condicion": invoice.condicion,
        "tipo_comprobante": invoice.tipo_comprobante,
        "estado": invoice.estado,
        "concepto": invoice.concepto,
        "notas": invoice.notas,
        "created_by": invoice.created_by,
        "approved_by": invoice.approved_by,
        "notas_credito": getattr(invoice, "notas_credito", []) or [],
        "solicitudes_nc": getattr(invoice, "solicitudes_nc", []) or [],
        "created_at": invoice.created_at,
        "updated_at": invoice.updated_at,
        "payments": invoice.payments or [],
        "items": items,
    }
    return data


async def reclassify_invoice_pasivo(
    db: AsyncSession,
    invoice_id: str,
    clasificacion_pasivo: str,
    notas: str | None = None,
) -> dict | None:
    """Reclasifica el destino del pasivo (comercial, prestamo, inversion, gasto_operativo) sin borrar ni alterar montos."""
    invoice = await get_invoice(db, invoice_id)
    if not invoice:
        return None
    invoice.clasificacion_pasivo = clasificacion_pasivo
    if notas is not None and notas.strip():
        prev = (invoice.notas or "").strip()
        tag = f"[Redestinada -> {clasificacion_pasivo}] {notas.strip()}"
        invoice.notas = f"{prev}\n{tag}".strip() if prev else tag
    invoice.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return await get_invoice_detail_with_items(db, invoice_id)


async def update_invoice_classification(
    db: AsyncSession,
    invoice_id: str,
    data: InvoiceClassificationUpdate,
) -> dict | None:
    inv_uuid = uuid.UUID(invoice_id)
    invoice = await get_invoice(db, invoice_id)
    if not invoice:
        return None

    # 1. Actualizar clasificación general de la factura
    if data.tipo_comprobante:
        val = data.tipo_comprobante.strip().lower()
        if val in ("mercaderia", "insumo_gasto", "gasto", "factura"):
            invoice.tipo_comprobante = val
            invoice.updated_at = datetime.now(timezone.utc)

    # 2. Si se solicitó propagar en cascada a todos los productos de la factura
    if data.cascade_to_products and data.tipo_comprobante:
        target_prod_type = "insumo" if data.tipo_comprobante in ("insumo_gasto", "gasto") else "producto"
        items = await enrich_invoice_items(db, invoice)
        p_ids = [it["product_id"] for it in items if it.get("product_id")]
        if p_ids:
            await db.execute(
                update(Product)
                .where(Product.id.in_(p_ids))
                .values(tipo_producto=target_prod_type, updated_at=datetime.now(timezone.utc))
            )

    # 3. Actualizar productos puntuales si fueron enviados
    if data.items:
        for it in data.items:
            pid = it.get("product_id")
            ptype = it.get("tipo_producto")
            if pid and ptype in ("producto", "insumo", "materia_prima", "servicio"):
                p_uuid = uuid.UUID(str(pid))
                await db.execute(
                    update(Product)
                    .where(Product.id == p_uuid)
                    .values(tipo_producto=ptype, updated_at=datetime.now(timezone.utc))
                )

    await db.flush()
    await db.commit()
    return await get_invoice_detail_with_items(db, invoice_id)


async def update_product_classification_for_invoice(
    db: AsyncSession,
    invoice_id: str,
    product_id: str,
    tipo_producto: str,
) -> dict:
    val = tipo_producto.strip().lower()
    if val not in ("producto", "insumo", "materia_prima", "servicio"):
        raise ValueError(f"Tipo de producto inválido: {tipo_producto}")

    p_uuid = uuid.UUID(product_id)
    result = await db.execute(
        update(Product)
        .where(Product.id == p_uuid)
        .values(tipo_producto=val, updated_at=datetime.now(timezone.utc))
        .returning(Product.id, Product.nombre, Product.tipo_producto)
    )
    row = result.first()
    if not row:
        raise ValueError("Producto no encontrado")
    await db.commit()
    return {
        "success": True,
        "product_id": str(row[0]),
        "nombre": row[1],
        "tipo_producto": row[2],
    }


async def approve_invoice(db: AsyncSession, invoice_id: str, user_id: str | None = None) -> SupplierInvoice | None:
    invoice = await get_invoice(db, invoice_id)
    if not invoice:
        return None
    if invoice.estado not in ("pendiente",):
        return None
    invoice.estado = "aprobada"
    invoice.approved_by = uuid.UUID(user_id) if user_id else None
    await db.flush()
    await db.refresh(invoice)
    return invoice


async def _consume_vault_fifo_for_op(
    db: AsyncSession,
    cid: uuid.UUID,
    num_orden: str,
    contraparte_str: str,
    moneda: str,
    amount: Decimal,
    tc: Decimal,
    now_dt: datetime,
    user_id: str | None,
    user_nombre: str | None,
) -> tuple[list[dict], str | None]:
    """Valida saldo/cotización y consume FIFO de VaultEntry en PYG, BRL o USD,
    registrando además el CashRegisterMovement de retiro en Bóveda."""
    moneda = (moneda or "PYG").upper().strip()
    field_map = {"PYG": "monto_pyg", "BRL": "monto_brl", "USD": "monto_usd"}
    if moneda not in field_map:
        raise HTTPException(status_code=400, detail=f"Moneda de bóveda no soportada: {moneda}")

    if amount <= Decimal("0"):
        raise HTTPException(status_code=400, detail="El monto a egresar de Bóveda debe ser mayor a 0.")

    if moneda == "BRL" and (tc < Decimal("500") or tc > Decimal("3000")):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Inconsistencia cambiaria en Bóveda R$: cotización ₲ {tc:,.2f}/R$ "
                f"fuera de rango razonable (500 - 3.000 Gs/R$). Verifique separadores y decimales."
            ),
        )
    if moneda == "USD" and (tc < Decimal("4000") or tc > Decimal("12000")):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Inconsistencia cambiaria en Bóveda US$: cotización ₲ {tc:,.2f}/US$ "
                f"fuera de rango razonable (4.000 - 12.000 Gs/US$). Verifique separadores y decimales."
            ),
        )

    field = field_map[moneda]
    other_fields = [f for k, f in field_map.items() if k != moneda]
    col_attr = getattr(VaultEntry, field)

    bov_saldo_res = await db.execute(
        select(func.coalesce(func.sum(col_attr), 0))
        .where(VaultEntry.company_id == cid, VaultEntry.estado == "en_boveda")
    )
    saldo_boveda = Decimal(str(bov_saldo_res.scalar_one() or 0))
    if saldo_boveda < amount:
        if moneda == "USD":
            detail_msg = (
                f"Saldo insuficiente de Dólares (US$) en Bóveda Central. "
                f"Disponible: US$ {saldo_boveda:,.2f} | Solicitado: US$ {amount:,.2f}"
            )
        elif moneda == "BRL":
            detail_msg = (
                f"Saldo insuficiente de Reales (R$) en Bóveda Central. "
                f"Disponible: R$ {saldo_boveda:,.2f} | Solicitado: R$ {amount:,.2f}"
            )
        else:
            detail_msg = (
                f"Saldo insuficiente en Bóveda Central. "
                f"Disponible: ₲ {saldo_boveda:,.0f} | Solicitado: ₲ {amount:,.0f}"
            )
        raise HTTPException(status_code=400, detail=detail_msg)

    entries_res = await db.execute(
        select(VaultEntry)
        .where(VaultEntry.company_id == cid, VaultEntry.estado == "en_boveda", col_attr > 0)
        .order_by(VaultEntry.created_at.asc())
        .with_for_update()
    )
    vault_entries = list(entries_res.scalars().all())
    remaining = amount
    consumed: list[dict] = []
    uid_obj = _safe_uuid(user_id)

    for e in vault_entries:
        if remaining <= Decimal("0"):
            break
        e_amt = Decimal(str(getattr(e, field) or 0))
        if e_amt <= Decimal("0"):
            continue
        if e_amt <= remaining:
            has_other = any(Decimal(str(getattr(e, f) or 0)) > Decimal("0") for f in other_fields)
            if has_other:
                split_ve = VaultEntry(
                    company_id=cid,
                    branch_id=e.branch_id,
                    origen=e.origen,
                    handoff_id=e.handoff_id,
                    monto_pyg=e_amt if moneda == "PYG" else Decimal("0"),
                    monto_usd=e_amt if moneda == "USD" else Decimal("0"),
                    monto_brl=e_amt if moneda == "BRL" else Decimal("0"),
                    estado="pagado_proveedor",
                    fecha_deposito=now_dt,
                    observaciones=f"Egreso {moneda} por Pago Proveedor {num_orden} - {contraparte_str}",
                    registrado_por=uid_obj,
                )
                db.add(split_ve)
                await db.flush()
                setattr(e, field, Decimal("0"))
                consumed.append({
                    "vault_entry_id": str(split_ve.id),
                    "source_entry_id": str(e.id),
                    "moneda": moneda,
                    "monto": str(e_amt),
                    "created_split": True,
                })
            else:
                orig_estado = e.estado
                orig_obs = e.observaciones
                e.estado = "pagado_proveedor"
                e.fecha_deposito = now_dt
                e.observaciones = f"Egreso {moneda} por Pago Proveedor {num_orden} - {contraparte_str}"
                if uid_obj:
                    e.registrado_por = uid_obj
                consumed.append({
                    "vault_entry_id": str(e.id),
                    "moneda": moneda,
                    "monto": str(e_amt),
                    "created_split": False,
                    "orig_estado": orig_estado,
                    "orig_obs": orig_obs,
                })
            remaining -= e_amt
        else:
            split_ve = VaultEntry(
                company_id=cid,
                branch_id=e.branch_id,
                origen=e.origen,
                handoff_id=e.handoff_id,
                monto_pyg=remaining if moneda == "PYG" else Decimal("0"),
                monto_usd=remaining if moneda == "USD" else Decimal("0"),
                monto_brl=remaining if moneda == "BRL" else Decimal("0"),
                estado="pagado_proveedor",
                fecha_deposito=now_dt,
                observaciones=f"Egreso parcial {moneda} por Pago Proveedor {num_orden} - {contraparte_str}",
                registrado_por=uid_obj,
            )
            db.add(split_ve)
            await db.flush()
            setattr(e, field, e_amt - remaining)
            consumed.append({
                "vault_entry_id": str(split_ve.id),
                "source_entry_id": str(e.id),
                "moneda": moneda,
                "monto": str(remaining),
                "created_split": True,
            })
            remaining = Decimal("0")
            break

    from api.src.caja.models import CashRegister
    reg_res = await db.execute(
        select(CashRegister)
        .where(CashRegister.company_id == cid)
        .order_by(CashRegister.activo.desc(), CashRegister.created_at.asc())
        .limit(1)
    )
    main_reg = reg_res.scalar_one_or_none()
    crm: CashRegisterMovement | None = None
    if main_reg:
        if moneda == "USD":
            obs_crm = f"Pago {num_orden} (US$ {amount:,.2f} @ TC {tc:,.0f}) - {contraparte_str}"
        elif moneda == "BRL":
            obs_crm = f"Pago {num_orden} (R$ {amount:,.2f} @ TC {tc:,.0f}) - {contraparte_str}"
        else:
            obs_crm = f"Pago {num_orden} - {contraparte_str}"
        crm = CashRegisterMovement(
            company_id=cid,
            register_id=main_reg.id,
            tipo="retiro",
            monto=amount,
            moneda=moneda,
            fecha=datetime.now(TZ_ASUNCION),
            usuario=(user_nombre or "Tesorería")[:60],
            observaciones=obs_crm,
        )
        db.add(crm)
        await db.flush()

    return consumed, (str(crm.id) if crm else None)


async def rollback_supplier_payment_order_disbursements(
    db: AsyncSession,
    order: SupplierPaymentOrder,
    company_id: uuid.UUID,
    user_id: str | None = None,
) -> None:
    """Revierte de forma atómica y completa todos los desembolsos de una Orden de Pago
    (notas de crédito, transferencias bancarias, fondo fijo, cheques y bóveda)."""
    num_orden = order.numero_orden
    uid_obj = _safe_uuid(user_id)
    disb_res = await db.execute(
        select(SupplierPaymentOrderDisbursement).where(SupplierPaymentOrderDisbursement.payment_order_id == order.id)
    )
    for d in disb_res.scalars().all():
        det = d.detalles if isinstance(d.detalles, dict) else {}
        fp = (d.forma_pago or "").lower().strip()
        if det.get("rolled_back") is True or fp == "diferencia_cambio":
            continue

        m_pyg = Decimal(str(d.monto_pyg or d.monto or 0))

        if fp == "fondo_fijo":
            if d.petty_cash_fund_id:
                fund = await db.get(PettyCashFund, d.petty_cash_fund_id)
                if fund:
                    s_ant = fund.saldo_actual
                    fund.saldo_actual += m_pyg
                    db.add(PettyCashFundMovement(
                        fund_id=fund.id,
                        tipo="ingreso",
                        monto=m_pyg,
                        saldo_anterior=s_ant,
                        saldo_nuevo=fund.saldo_actual,
                        referencia_type="payment_order_reversal",
                        referencia_id=order.id,
                        observaciones=f"Reversión por anulación de OP {num_orden}",
                        created_by=uid_obj,
                    ))

            from api.src.petty_cash.models import Expense, ExpenseDisbursement
            exps_to_annul: list[Expense] = []
            exp_id = _safe_uuid(det.get("expense_id"))
            if exp_id:
                exp_obj = await db.get(Expense, exp_id)
                if exp_obj and not exp_obj.anulado:
                    exps_to_annul.append(exp_obj)
            if not exps_to_annul:
                exp_res = await db.execute(
                    select(Expense).where(
                        Expense.company_id == company_id,
                        Expense.anulado == False,  # noqa: E712
                        or_(
                            Expense.numero_factura == num_orden,
                            Expense.numero_factura == f"OP-{num_orden}",
                        ),
                    )
                )
                exps_to_annul = list(exp_res.scalars().all())
            for exp_item in exps_to_annul:
                exp_item.anulado = True
                exp_item.estado = "rechazado"
                exp_item.anulado_por = uid_obj
                exp_item.anulado_at = datetime.now(timezone.utc)
                exp_item.anulado_motivo = f"Reversión de OP {num_orden}"
                exp_item.descripcion = ((exp_item.descripcion or "") + f" [ANULADO por reversión de OP {num_orden}]")[:300]
                await db.execute(
                    delete(ExpenseDisbursement).where(ExpenseDisbursement.expense_id == exp_item.id)
                )

        elif fp == "transferencia" and d.bank_account_id:
            ba_res = await db.execute(
                select(BankAccount).where(BankAccount.id == d.bank_account_id).with_for_update()
            )
            bank_acc = ba_res.scalar_one_or_none()
            bt: BankTransaction | None = None
            bt_id = _safe_uuid(det.get("bank_transaction_id"))
            if bt_id:
                bt = await db.get(BankTransaction, bt_id)
            else:
                bt_res = await db.execute(
                    select(BankTransaction).where(
                        BankTransaction.bank_account_id == d.bank_account_id,
                        BankTransaction.descripcion.ilike(f"%{num_orden}%"),
                    ).limit(1)
                )
                bt = bt_res.scalar_one_or_none()

            if bt is not None:
                was_absorbed = bool(det.get("absorbed_statement")) or ("(Extracto:" in (bt.descripcion or ""))
                is_shared = bool(det.get("shared_batch"))
                other_active_res = await db.execute(
                    select(func.count(func.distinct(SupplierPaymentOrder.id)))
                    .select_from(SupplierPaymentOrderDisbursement)
                    .join(SupplierPaymentOrder, SupplierPaymentOrder.id == SupplierPaymentOrderDisbursement.payment_order_id)
                    .where(
                        SupplierPaymentOrder.company_id == company_id,
                        SupplierPaymentOrder.id != order.id,
                        SupplierPaymentOrder.estado != "anulado",
                        or_(
                            SupplierPaymentOrderDisbursement.detalles.is_(None),
                            func.coalesce(SupplierPaymentOrderDisbursement.detalles["rolled_back"].astext, "false") != "true",
                        ),
                        SupplierPaymentOrderDisbursement.detalles["bank_transaction_id"].astext == str(bt.id),
                    )
                )
                other_active_ops = int(other_active_res.scalar() or 0)

                if is_shared and other_active_ops > 0:
                    if not was_absorbed:
                        bt_monto = Decimal(str(bt.monto or 0))
                        delta = min(bt_monto, m_pyg)
                        bt.monto = bt_monto - delta
                        if bank_acc:
                            bank_acc.saldo_actual = Decimal(str(bank_acc.saldo_actual or 0)) + delta
                    else:
                        nota_rev = f" [Rev. parcial {num_orden}]"
                        cur_desc = bt.descripcion or ""
                        if len(cur_desc) + len(nota_rev) <= 300:
                            bt.descripcion = cur_desc + nota_rev
                else:
                    if was_absorbed:
                        bt.conciliado = False
                        bt.fecha_conciliacion = None
                        bt.categoria = "pendiente_conciliacion"
                    else:
                        amt_restore = Decimal(str(bt.monto or 0))
                        if bank_acc:
                            bank_acc.saldo_actual = Decimal(str(bank_acc.saldo_actual or 0)) + amt_restore
                        await db.delete(bt)
            else:
                if bank_acc and not bt_id and not det.get("absorbed_statement"):
                    bank_acc.saldo_actual = Decimal(str(bank_acc.saldo_actual or 0)) + m_pyg

        elif fp == "nota_credito" and d.credit_note_id:
            nc = await db.get(SupplierCreditNote, d.credit_note_id)
            if nc:
                nc.saldo_disponible = (nc.saldo_disponible or Decimal("0")) + m_pyg
                await db.execute(
                    delete(SupplierCreditNoteApplication).where(
                        SupplierCreditNoteApplication.credit_note_id == nc.id,
                        SupplierCreditNoteApplication.observaciones.ilike(f"%{num_orden}%")
                    )
                )

        elif fp == "cheque":
            cheque_uuid_list: list[uuid.UUID] = []
            seen_ch: set[uuid.UUID] = set()
            for raw_cid in ([d.cheque_id] + list(det.get("cheque_ids") or [])):
                ch_uid = _safe_uuid(raw_cid)
                if ch_uid and ch_uid not in seen_ch:
                    seen_ch.add(ch_uid)
                    cheque_uuid_list.append(ch_uid)

            for ch_uid in cheque_uuid_list:
                ch_res = await db.execute(
                    select(Cheque).where(Cheque.id == ch_uid).with_for_update()
                )
                ch = ch_res.scalar_one_or_none()
                if not ch or ch.estado == "cobrado":
                    continue
                other_active_res = await db.execute(
                    select(func.count(func.distinct(SupplierPaymentOrder.id)))
                    .select_from(SupplierPaymentOrderDisbursement)
                    .join(SupplierPaymentOrder, SupplierPaymentOrder.id == SupplierPaymentOrderDisbursement.payment_order_id)
                    .where(
                        SupplierPaymentOrder.company_id == company_id,
                        SupplierPaymentOrder.id != order.id,
                        SupplierPaymentOrder.estado != "anulado",
                        or_(
                            SupplierPaymentOrderDisbursement.detalles.is_(None),
                            func.coalesce(SupplierPaymentOrderDisbursement.detalles["rolled_back"].astext, "false") != "true",
                        ),
                        or_(
                            SupplierPaymentOrderDisbursement.cheque_id == ch.id,
                            SupplierPaymentOrderDisbursement.detalles.contains({"cheque_ids": [str(ch.id)]}),
                        ),
                    )
                )
                other_active = int(other_active_res.scalar() or 0)
                if other_active > 0:
                    db.add(ChequeHistorial(
                        cheque_id=ch.id,
                        estado_anterior=ch.estado,
                        estado_nuevo=ch.estado,
                        user_id=uid_obj,
                        notas=f"Desvinculada OP {num_orden} por ₲ {m_pyg:,.0f} (permanece activo para {other_active} OP(s) restante(s))",
                    ))
                else:
                    if "created_cheque_ids" in det:
                        created_ids = {str(x) for x in (det.get("created_cheque_ids") or [])}
                        should_void = str(ch.id) in created_ids
                    elif "created_cheque" in det:
                        should_void = bool(det.get("created_cheque"))
                    else:
                        should_void = any(
                            tag in ((ch.concepto or "") + " " + (ch.notas or ""))
                            for tag in (f"OP {num_orden}", num_orden, "Lote Multi-Proveedor", "Pago OP")
                        )
                    if should_void:
                        prev_estado = ch.estado
                        ch.estado = "anulado"
                        db.add(ChequeHistorial(
                            cheque_id=ch.id,
                            estado_anterior=prev_estado,
                            estado_nuevo="anulado",
                            user_id=uid_obj,
                            notas=f"Cheque anulado por eliminación de OP {num_orden}",
                        ))

        elif fp == "boveda":
            consumed_list = det.get("vault_entries_consumed")
            if isinstance(consumed_list, list):
                for item in consumed_list:
                    if not isinstance(item, dict):
                        continue
                    ve_id = _safe_uuid(item.get("vault_entry_id"))
                    ve = await db.get(VaultEntry, ve_id) if ve_id else None
                    if not ve:
                        continue
                    mon = (item.get("moneda") or d.moneda or "PYG").upper()
                    fld = {"BRL": "monto_brl", "USD": "monto_usd"}.get(mon, "monto_pyg")
                    amt = Decimal(str(item.get("monto") or getattr(ve, fld) or 0))
                    if item.get("created_split"):
                        target: VaultEntry | None = None
                        src_id = _safe_uuid(item.get("source_entry_id"))
                        if src_id:
                            src = await db.get(VaultEntry, src_id)
                            if src and src.estado == "en_boveda":
                                target = src
                        if target is None and ve.handoff_id:
                            sib_res = await db.execute(
                                select(VaultEntry)
                                .where(
                                    VaultEntry.id != ve.id,
                                    VaultEntry.handoff_id == ve.handoff_id,
                                    VaultEntry.estado == "en_boveda",
                                    VaultEntry.company_id == company_id,
                                )
                                .limit(1)
                            )
                            target = sib_res.scalar_one_or_none()
                        if target is not None:
                            setattr(target, fld, Decimal(str(getattr(target, fld) or 0)) + amt)
                            await db.delete(ve)
                        else:
                            ve.estado = "en_boveda"
                            ve.fecha_deposito = None
                            ve.observaciones = f"Restaurado a bóveda por reversión de OP {num_orden}"
                    else:
                        ve.estado = item.get("orig_estado") or "en_boveda"
                        ve.fecha_deposito = None
                        ve.observaciones = item.get("orig_obs") or f"Restaurado por reversión de OP {num_orden}"

                crm_id = _safe_uuid(det.get("cash_register_movement_id"))
                if crm_id:
                    crm_obj = await db.get(CashRegisterMovement, crm_id)
                    if crm_obj:
                        await db.delete(crm_obj)
            else:
                vault_entries_res = await db.execute(
                    select(VaultEntry).where(
                        VaultEntry.company_id == company_id,
                        VaultEntry.observaciones.ilike(f"%{num_orden}%"),
                        VaultEntry.estado == "pagado_proveedor",
                    )
                )
                for ve in vault_entries_res.scalars().all():
                    target_fb: VaultEntry | None = None
                    if ve.handoff_id and (ve.observaciones or "").startswith(("Egreso parcial", "Egreso ")):
                        sib_res = await db.execute(
                            select(VaultEntry)
                            .where(
                                VaultEntry.id != ve.id,
                                VaultEntry.handoff_id == ve.handoff_id,
                                VaultEntry.estado == "en_boveda",
                                VaultEntry.company_id == company_id,
                            )
                            .limit(1)
                        )
                        target_fb = sib_res.scalar_one_or_none()
                    if target_fb is not None:
                        target_fb.monto_pyg = Decimal(str(target_fb.monto_pyg or 0)) + Decimal(str(ve.monto_pyg or 0))
                        target_fb.monto_brl = Decimal(str(target_fb.monto_brl or 0)) + Decimal(str(ve.monto_brl or 0))
                        target_fb.monto_usd = Decimal(str(target_fb.monto_usd or 0)) + Decimal(str(ve.monto_usd or 0))
                        await db.delete(ve)
                    else:
                        ve.estado = "en_boveda"
                        ve.fecha_deposito = None
                        ve.observaciones = f"Restaurado por eliminación de OP {num_orden}"

                crm_res = await db.execute(
                    select(CashRegisterMovement).where(
                        CashRegisterMovement.company_id == company_id,
                        CashRegisterMovement.tipo == "retiro",
                        CashRegisterMovement.observaciones.ilike(f"%{num_orden}%"),
                    )
                )
                for crm_obj in crm_res.scalars().all():
                    await db.delete(crm_obj)

        d.detalles = {**det, "rolled_back": True}


async def revert_supplier_invoice_payment(
    db: AsyncSession,
    company_id: str,
    invoice_id: str,
    user_id: str | None = None,
    motivo: str | None = None,
) -> SupplierInvoice:
    """Revierte una factura de proveedor de estado 'pagada' a 'pendiente',
    restaurando su saldo_pendiente al saldo exigible real para permitir procesarla
    con órdenes de pago de InteliMarket o vincularla a gastos/rendiciones."""
    cid = uuid.UUID(company_id)
    iid = uuid.UUID(invoice_id)
    res = await db.execute(
        select(SupplierInvoice).where(SupplierInvoice.id == iid, SupplierInvoice.company_id == cid)
    )
    inv = res.scalar_one_or_none()
    if not inv:
        raise HTTPException(status_code=404, detail="Factura de proveedor no encontrada")

    # Revertir/anular pagos registrados en SupplierInvoicePayment
    pmts_res = await db.execute(
        select(SupplierInvoicePayment).where(SupplierInvoicePayment.invoice_id == iid)
    )
    for pmt in pmts_res.scalars().all():
        pmt.estado = "anulado"
        nota_pmt = f" [Pago revertido/anulado: {motivo or 'Reversión'}]"
        pmt.referencia = ((pmt.referencia or "") + nota_pmt).strip()

    # Desvincular asignaciones de órdenes de pago si existieran y anular OPs/gastos asociados
    allocs_res = await db.execute(
        select(SupplierPaymentOrderAllocation).where(SupplierPaymentOrderAllocation.invoice_id == iid)
    )
    allocs = allocs_res.scalars().all()
    po_ids_to_check = {alloc.payment_order_id for alloc in allocs}
    for alloc in allocs:
        await db.delete(alloc)
    await db.flush()

    # Si la OP asociada ya no tiene más facturas asignadas, anular la OP y sus egresos generados
    for po_id in po_ids_to_check:
        rem_allocs = await db.execute(
            select(func.count(SupplierPaymentOrderAllocation.id))
            .where(SupplierPaymentOrderAllocation.payment_order_id == po_id)
        )
        if (rem_allocs.scalar() or 0) == 0:
            po_obj = await db.get(SupplierPaymentOrder, po_id)
            if po_obj and po_obj.estado != "anulado":
                if po_obj.estado in ("pagado", "pagada", "parcial"):
                    await rollback_supplier_payment_order_disbursements(db, po_obj, cid, user_id)
                await db.execute(
                    delete(SupplierPaymentOrderDisbursement).where(
                        SupplierPaymentOrderDisbursement.payment_order_id == po_obj.id
                    )
                )
                po_obj.estado = "anulado"
                po_obj.observaciones = (po_obj.observaciones or "") + f"\n[ANULADA por reversión de factura {inv.numero_factura}]"
                # Anular cualquier Expense generado por esta OP
                from api.src.petty_cash.models import Expense
                exps_res = await db.execute(
                    select(Expense).where(
                        Expense.anulado == False,  # noqa: E712
                        (Expense.numero_factura == po_obj.numero_orden) |
                        (Expense.descripcion.ilike(f"%{po_obj.numero_orden}%"))
                    )
                )
                for exp_item in exps_res.scalars().all():
                    exp_item.anulado = True
                    exp_item.descripcion = ((exp_item.descripcion or "") + " [ANULADO: Reversión de Factura]")[:300]

    # Recomputar saldo pendiente respetando las NCs directas que permanezcan asociadas a la factura
    nc_sum_res = await db.execute(
        select(func.coalesce(func.sum(SupplierCreditNoteApplication.monto_aplicado), Decimal("0")))
        .where(SupplierCreditNoteApplication.invoice_id == iid)
    )
    total_nc_vigente = nc_sum_res.scalar() or Decimal("0")
    inv.saldo_pendiente = max(Decimal("0"), (inv.total or Decimal("0")) - total_nc_vigente)
    inv.estado = "pendiente" if total_nc_vigente == Decimal("0") else "parcial"
    if inv.total_brl:
        inv.saldo_pendiente_brl = inv.total_brl

    nota_rev = f" [Reversión: {motivo}]" if motivo else " [Reversión condición pagada]"
    inv.concepto = (((inv.concepto or "") + nota_rev)[:295]).strip()

    await db.commit()
    await db.refresh(inv)
    return inv


async def batch_revert_supplier_invoices(
    db: AsyncSession,
    company_id: str,
    invoice_ids: list[str],
    user_id: str | None = None,
    motivo: str | None = None,
) -> dict:
    reverted = []
    errors = []
    for iid in invoice_ids:
        try:
            inv = await revert_supplier_invoice_payment(
                db=db,
                company_id=company_id,
                invoice_id=iid,
                user_id=user_id,
                motivo=motivo,
            )
            reverted.append(str(inv.id))
        except Exception as err:
            errors.append({"id": iid, "error": str(err)})

    return {
        "success": True,
        "reverted_count": len(reverted),
        "reverted_ids": reverted,
        "errors": errors,
    }


async def void_supplier_invoice(
    db: AsyncSession,
    company_id: str | uuid.UUID,
    invoice_id: str | uuid.UUID,
    user: dict,
    motivo: str | None = None,
) -> dict:
    """Anula y elimina físicamente de la base de datos una factura de proveedor que no tenga OC vinculada.
    Operación exclusiva para usuarios con rol Administrador."""
    from fastapi import HTTPException
    cid = uuid.UUID(str(company_id))
    inv_id = uuid.UUID(str(invoice_id))

    inv = await db.get(SupplierInvoice, inv_id)
    if not inv or inv.company_id != cid:
        raise HTTPException(status_code=404, detail="Factura de proveedor no encontrada.")

    # 1. Validación estricta: NO debe tener Orden de Compra vinculada
    if inv.purchase_order_id:
        po = await db.get(PurchaseOrder, inv.purchase_order_id)
        po_num = po.numero if po else str(inv.purchase_order_id)
        raise HTTPException(
            status_code=400,
            detail=f"Operación denegada: La factura {inv.numero_factura} está vinculada a la Orden de Compra '{po_num}'. Solo se permite anular y eliminar facturas que no tengan OC asociada."
        )

    # 2. Si tiene recepción vinculada, verificar si esa recepción tiene OC
    if inv.receipt_id:
        rec = await db.get(PurchaseReceipt, inv.receipt_id)
        if rec and rec.purchase_order_id:
            po = await db.get(PurchaseOrder, rec.purchase_order_id)
            po_num = po.numero if po else str(rec.purchase_order_id)
            raise HTTPException(
                status_code=400,
                detail=f"Operación denegada: La factura {inv.numero_factura} está vinculada a la recepción de muelle '{rec.numero}', la cual pertenece a la Orden de Compra '{po_num}'."
            )
        # Si la recepción no tiene OC (es compra directa o recepción manual), revertir su stock antes de desvincularla
        if rec:
            if rec.estado != "cancelado":
                from api.src.purchases.service import cancel_receipt
                try:
                    await cancel_receipt(db, str(rec.id))
                except ValueError as e:
                    raise HTTPException(status_code=400, detail=str(e))
            if hasattr(rec, "supplier_invoice_id"):
                setattr(rec, "supplier_invoice_id", None)
            inv.receipt_id = None

    # 3. Validar pagos activos
    p_q = select(SupplierInvoicePayment).where(
        SupplierInvoicePayment.invoice_id == inv_id,
        SupplierInvoicePayment.estado.not_in(["cancelado", "cancelada", "anulado", "anulada"])
    )
    p_res = await db.execute(p_q)
    active_payments = p_res.scalars().all()
    if active_payments:
        raise HTTPException(
            status_code=400,
            detail=f"No se puede anular la factura {inv.numero_factura} porque registra {len(active_payments)} pago(s) activo(s). Revierta o cancele los pagos antes de proceder."
        )

    # 4. Validar órdenes de pago (allocations)
    poa_q = select(SupplierPaymentOrderAllocation).where(SupplierPaymentOrderAllocation.invoice_id == inv_id)
    poa_res = await db.execute(poa_q)
    active_poa = poa_res.scalars().all()
    if active_poa:
        raise HTTPException(
            status_code=400,
            detail=f"No se puede anular la factura {inv.numero_factura} porque está asignada a una Orden de Pago activa. Revierta la asignación primero."
        )

    # 5. Validar Notas de Crédito aplicadas
    cna_q = select(SupplierCreditNoteApplication).where(SupplierCreditNoteApplication.invoice_id == inv_id)
    cna_res = await db.execute(cna_q)
    if cna_res.scalars().first():
        raise HTTPException(
            status_code=400,
            detail=f"No se puede anular la factura {inv.numero_factura} porque tiene Notas de Crédito aplicadas. Desaplique la NC primero."
        )

    # 6. Validar Retenciones fiscales
    try:
        from api.src.financial.models import SupplierRetencion
        ret_q = select(SupplierRetencion).where(SupplierRetencion.invoice_id == inv_id)
        ret_res = await db.execute(ret_q)
        if ret_res.scalars().first():
            raise HTTPException(
                status_code=400,
                detail=f"No se puede anular la factura {inv.numero_factura} porque tiene Retenciones fiscales asociadas."
            )
    except Exception:
        pass

    # 7. Limpiar discrepancias de stock si estuvieran vinculadas
    try:
        from api.src.supermer.models import DiscrepanciaStock
        await db.execute(
            update(DiscrepanciaStock).where(DiscrepanciaStock.factura_id == inv_id).values(factura_id=None)
        )
    except Exception:
        pass

    # 8. Limpiar gastos de fondo fijo si estuvieran vinculados
    try:
        from api.src.petty_cash.models import Expense, SupplierInvoicePaymentOrderAllocation as PettyCashAllocation
        await db.execute(
            update(Expense).where(Expense.supplier_invoice_id == inv_id).values(supplier_invoice_id=None)
        )
        await db.execute(
            delete(PettyCashAllocation).where(PettyCashAllocation.supplier_invoice_id == inv_id)
        )
    except Exception:
        pass

    # 9. Limpiar solicitudes de NC en compras
    try:
        from api.src.purchases.models import SupplierCreditNoteRequest
        await db.execute(
            delete(SupplierCreditNoteRequest).where(SupplierCreditNoteRequest.invoice_id == inv_id)
        )
    except Exception:
        pass

    # 10. Limpiar asientos contables automáticos (AccountingEntry) si se hubieran generado
    try:
        from api.src.integrated_finance.models import AccountingEntry, AccountingEntryLine
        ae_res = await db.execute(
            select(AccountingEntry).where(
                AccountingEntry.company_id == cid,
                AccountingEntry.referencia_tipo == "supplier_invoice",
                AccountingEntry.referencia_id == inv_id,
            )
        )
        for ae in ae_res.scalars().all():
            await db.execute(delete(AccountingEntryLine).where(AccountingEntryLine.entry_id == ae.id))
            await db.delete(ae)
    except Exception:
        pass

    # 11. Eliminar pagos cancelados huérfanos e ítems
    await db.execute(delete(SupplierInvoicePayment).where(SupplierInvoicePayment.invoice_id == inv_id))
    await db.execute(delete(SupplierInvoiceItem).where(SupplierInvoiceItem.invoice_id == inv_id))

    # 12. Eliminar completamente la factura de la base de datos
    num_factura = inv.numero_factura
    sup_id = str(inv.supplier_id)
    cdc_val = inv.cdc
    total_val = float(inv.total or 0)
    notas_val = inv.notas or ""

    await db.delete(inv)
    await db.flush()

    user_name = user.get("nombre") or user.get("user_nombre") or user.get("email") or "Admin"
    user_email = user.get("email") or user.get("user_email") or ""
    logger.warning(
        "FACTURA ANULADA Y ELIMINADA DE BD: Factura %s (ID %s, CDC %s, Total %s) de proveedor %s eliminada completamente por admin %s (%s). Motivo: %s. Notas orig: %s",
        num_factura, inv_id, cdc_val, total_val, sup_id, user_name, user_email, motivo or "Sin motivo especificado", notas_val
    )

    return {
        "success": True,
        "message": f"Factura {num_factura} anulada y eliminada completamente de la base de datos.",
        "invoice_id": str(inv_id),
        "numero_factura": num_factura,
        "cdc": cdc_val,
        "total": total_val,
    }


async def batch_void_supplier_invoices(
    db: AsyncSession,
    company_id: str | uuid.UUID,
    invoice_ids: list[str],
    user: dict,
    motivo: str | None = None,
) -> dict:
    from fastapi import HTTPException
    voided = []
    errors = []
    for iid in invoice_ids:
        try:
            async with db.begin_nested():
                res = await void_supplier_invoice(
                    db=db,
                    company_id=company_id,
                    invoice_id=iid,
                    user=user,
                    motivo=motivo,
                )
                voided.append(res)
        except HTTPException as he:
            errors.append({"invoice_id": iid, "error": he.detail})
        except Exception as err:
            errors.append({"invoice_id": iid, "error": str(err)})

    await db.commit()
    return {
        "success": True,
        "total_solicitadas": len(invoice_ids),
        "anuladas_count": len(voided),
        "anuladas": voided,
        "errores_count": len(errors),
        "errores": errors,
    }


async def list_paid_invoices(
    db: AsyncSession,
    company_id: str,
    supplier_id: str | None = None,
    search: str | None = None,
    desde: date | None = None,
    hasta: date | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> dict:
    cid = uuid.UUID(company_id)
    base_conditions = [
        SupplierInvoice.company_id == cid,
        or_(
            SupplierInvoice.estado.in_(["pagada", "pagado"]),
            and_(
                SupplierInvoice.saldo_pendiente <= Decimal("0"),
                SupplierInvoice.estado != "cancelada",
            ),
        ),
    ]

    if supplier_id:
        base_conditions.append(SupplierInvoice.supplier_id == uuid.UUID(supplier_id))
    if desde:
        base_conditions.append(SupplierInvoice.fecha_emision >= desde)
    if hasta:
        base_conditions.append(SupplierInvoice.fecha_emision <= hasta)
    if search:
        st = f"%{search.strip()}%"
        sup_subq = select(Supplier.id).where(
            Supplier.company_id == cid,
            or_(
                Supplier.razon_social.ilike(st),
                Supplier.ruc.ilike(st),
            )
        )
        base_conditions.append(
            or_(
                SupplierInvoice.numero_factura.ilike(st),
                SupplierInvoice.timbrado.ilike(st),
                SupplierInvoice.cdc.ilike(st),
                SupplierInvoice.concepto.ilike(st),
                SupplierInvoice.supplier_id.in_(sup_subq),
            )
        )

    # Conteo y totales monetarios
    stats_query = select(
        func.count(SupplierInvoice.id).label("total_count"),
        func.coalesce(func.sum(SupplierInvoice.total), Decimal("0")).label("total_pyg"),
        func.coalesce(func.sum(SupplierInvoice.total_brl), Decimal("0")).label("total_brl"),
    ).where(*base_conditions)
    stats_res = await db.execute(stats_query)
    total_count, total_pyg, total_brl = stats_res.one()

    # Obtener facturas paginadas
    inv_query = (
        select(SupplierInvoice)
        .where(*base_conditions)
        .order_by(SupplierInvoice.fecha_emision.desc(), SupplierInvoice.created_at.desc())
        .offset(offset)
    )
    if limit is not None:
        inv_query = inv_query.limit(limit)
    inv_res = await db.execute(inv_query)
    invoices = list(inv_res.scalars().all())

    # Cargar datos de proveedores
    supplier_ids = {inv.supplier_id for inv in invoices if inv.supplier_id}
    suppliers_map = {}
    if supplier_ids:
        s_res = await db.execute(
            select(Supplier.id, Supplier.razon_social, Supplier.ruc).where(Supplier.id.in_(supplier_ids))
        )
        for s_id, s_name, s_ruc in s_res.all():
            suppliers_map[s_id] = {"nombre": s_name, "ruc": s_ruc}

    # Cargar últimos pagos de estas facturas
    invoice_ids = [inv.id for inv in invoices]
    payments_map = {}
    if invoice_ids:
        p_res = await db.execute(
            select(
                SupplierInvoicePayment.invoice_id,
                SupplierInvoicePayment.fecha_pago,
                SupplierInvoicePayment.payment_method,
                SupplierInvoicePayment.estado,
            )
            .where(
                SupplierInvoicePayment.invoice_id.in_(invoice_ids),
                SupplierInvoicePayment.estado != "anulado",
            )
            .order_by(SupplierInvoicePayment.fecha_pago.desc())
        )
        for p_iid, p_fecha, p_metodo, p_est in p_res.all():
            if p_iid not in payments_map:
                payments_map[p_iid] = {
                    "fecha_pago": p_fecha,
                    "payment_method": p_metodo,
                    "count": 0,
                }
            payments_map[p_iid]["count"] += 1

    # Mapear Órdenes de Compra (OC) vinculadas
    po_ids = {inv.purchase_order_id for inv in invoices if inv.purchase_order_id}
    rec_ids = {inv.receipt_id for inv in invoices if inv.receipt_id and not inv.purchase_order_id}
    rec_to_po: dict[uuid.UUID, uuid.UUID] = {}

    if rec_ids:
        r_res = await db.execute(
            select(PurchaseReceipt.id, PurchaseReceipt.purchase_order_id).where(PurchaseReceipt.id.in_(rec_ids))
        )
        for r_id, r_poid in r_res.all():
            if r_poid:
                rec_to_po[r_id] = r_poid
                po_ids.add(r_poid)

    po_map: dict[uuid.UUID, str] = {}
    if po_ids:
        po_res = await db.execute(
            select(PurchaseOrder.id, PurchaseOrder.numero).where(PurchaseOrder.id.in_(po_ids))
        )
        po_map = {row.id: row.numero for row in po_res.all()}

    items = []
    for inv in invoices:
        s_info = suppliers_map.get(inv.supplier_id, {})
        p_info = payments_map.get(inv.id, {})
        target_po = inv.purchase_order_id or rec_to_po.get(inv.receipt_id)
        po_num = po_map.get(target_po) if target_po else None

        items.append({
            "id": inv.id,
            "numero_factura": inv.numero_factura,
            "timbrado": inv.timbrado,
            "cdc": inv.cdc,
            "fecha_emision": inv.fecha_emision,
            "fecha_vencimiento": inv.fecha_vencimiento,
            "total": inv.total or Decimal("0"),
            "total_brl": inv.total_brl,
            "saldo_pendiente": inv.saldo_pendiente or Decimal("0"),
            "saldo_pendiente_brl": inv.saldo_pendiente_brl,
            "moneda": inv.moneda or "PYG",
            "estado": inv.estado or "pagada",
            "condicion": inv.condicion or "credito",
            "purchase_order_id": inv.purchase_order_id or target_po,
            "purchase_order_numero": po_num,
            "oc_numero": po_num,
            "receipt_id": inv.receipt_id,
            "supplier_id": inv.supplier_id,
            "supplier_nombre": s_info.get("nombre") or "Proveedor Desconocido",
            "supplier_ruc": s_info.get("ruc") or "",
            "notas": inv.concepto,
            "concepto": inv.concepto,
            "ultimo_pago_fecha": p_info.get("fecha_pago") or inv.fecha_emision,
            "ultimo_pago_metodo": p_info.get("payment_method") or "LEGACY",
            "pagos_count": p_info.get("count", 1),
            "created_at": inv.created_at,
        })

    return {
        "items": items,
        "total": total_count or 0,
        "total_monto_pyg": total_pyg or Decimal("0"),
        "total_monto_brl": total_brl or Decimal("0"),
        "limit": limit,
        "offset": offset,
    }



async def register_payment(db: AsyncSession, invoice_id: str, data: SupplierInvoicePaymentCreate) -> tuple[SupplierInvoicePayment, SupplierInvoice] | None:
    invoice = await get_invoice(db, invoice_id)
    if not invoice:
        return None
    if invoice.estado in ("pagada", "cancelada"):
        return None

    monto = data.monto
    if monto > invoice.saldo_pendiente:
        monto = invoice.saldo_pendiente

    payment = SupplierInvoicePayment(
        invoice_id=uuid.UUID(invoice_id),
        payment_method=data.payment_method,
        monto=monto,
        moneda=data.moneda,
        fecha_pago=data.fecha_pago or _today(),
        referencia=data.referencia,
        comprobante_url=data.comprobante_url,
        bank_account_id=data.bank_account_id,
        petty_cash_fund_id=data.petty_cash_fund_id,
        estado="conciliado",
    )
    db.add(payment)

    invoice.saldo_pendiente -= monto
    if invoice.saldo_pendiente <= 0:
        invoice.saldo_pendiente = Decimal("0")
        invoice.estado = "pagada"
        invoice.monto_retenido_nc = Decimal("0")
        invoice.bloqueada_para_pago = False
        invoice.requiere_nc = False
    else:
        invoice.estado = "parcial"

    if data.bank_account_id:
        account_result = await db.execute(select(BankAccount).where(BankAccount.id == data.bank_account_id))
        account = account_result.scalar_one_or_none()
        if account:
            await record_or_absorb_bank_tx(
                db,
                company_id=invoice.company_id,
                bank_account=account,
                fecha=data.fecha_pago or _today(),
                tipo="debito",
                monto=monto,
                moneda=data.moneda,
                descripcion=f"Pago factura {invoice.numero_factura}",
                referencia=data.referencia,
                categoria="proveedores",
                conciliado=True,
                invoice_id=uuid.UUID(invoice_id),
            )

    # Desembolso mediante Fondo Fijo / Caja Chica
    if data.petty_cash_fund_id or data.payment_method == "fondo_fijo":
        fund_id_val = data.petty_cash_fund_id
        if fund_id_val:
            from api.src.petty_cash.models import PettyCashFund, PettyCashFundMovement, Expense
            fund_res = await db.execute(select(PettyCashFund).where(PettyCashFund.id == fund_id_val))
            fund = fund_res.scalar_one_or_none()
            if fund:
                saldo_anterior = fund.saldo_actual
                fund.saldo_actual -= monto
                mov = PettyCashFundMovement(
                    fund_id=fund.id,
                    tipo="gasto",
                    monto=monto,
                    saldo_anterior=saldo_anterior,
                    saldo_nuevo=fund.saldo_actual,
                    referencia_type="supplier_invoice_payment",
                    referencia_id=payment.id,
                    observaciones=f"Pago a proveedor Factura {invoice.numero_factura} ({data.referencia or ''})",
                )
                db.add(mov)

                sup_nombre = getattr(invoice, "supplier_nombre", None)
                if not sup_nombre and invoice.supplier_id:
                    sup_q = await db.execute(select(Supplier.razon_social).where(Supplier.id == invoice.supplier_id))
                    sup_nombre = sup_q.scalar_one_or_none()

                expense = Expense(
                    company_id=invoice.company_id,
                    fund_id=fund.id,
                    monto=monto,
                    descripcion=f"Pago a proveedor Factura {invoice.numero_factura}",
                    proveedor=sup_nombre or f"Factura {invoice.numero_factura}",
                    numero_factura=invoice.numero_factura,
                    tipo_comprobante="FACTURA_CONTADO",
                    tipo_pago="efectivo",
                    fecha_gasto=data.fecha_pago or _today(),
                    estado="pagado",
                    es_pago_proveedor=True,
                    supplier_id=invoice.supplier_id,
                    supplier_invoice_id=invoice.id,
                    forma_pago_resumen="Fondo Fijo",
                    fecha_pago=data.fecha_pago or _today(),
                )
                db.add(expense)

    await db.flush()
    await db.refresh(payment)
    await db.refresh(invoice)
    return payment, invoice


# ── Aprobación de pagos grandes (Cuentas por Pagar Fase 3) ─────────────────────
# Umbral a partir del cual pagar una factura o ejecutar un lote de pago queda
# retenido hasta doble aprobación Supervisor+Gerente -- endurece el mismo
# tipo de riesgo real que se encontró en el bug de Lotes de Pago (Fase 2):
# antes no había ningún freno entre "armar el pago" y "la plata sale".
AP_APPROVAL_THRESHOLD = Decimal("10000000")  # Gs. 10.000.000


async def register_payment_gated(db: AsyncSession, invoice_id: str, data: SupplierInvoicePaymentCreate, user_id: str | None) -> dict:
    """Envoltorio de register_payment: si el monto a pagar supera el umbral,
    no paga -- crea una solicitud de aprobación y devuelve pending=True."""
    invoice = await get_invoice(db, invoice_id)
    if not invoice:
        return {"error": "Factura no encontrada"}
    if invoice.estado in ("pagada", "cancelada"):
        return {"error": f"La factura ya está en estado '{invoice.estado}'"}

    monto = min(data.monto, invoice.saldo_pendiente)
    if monto > AP_APPROVAL_THRESHOLD:
        existing = await db.execute(
            select(APPaymentApprovalRequest).where(
                APPaymentApprovalRequest.entidad_tipo == "invoice",
                APPaymentApprovalRequest.entidad_id == uuid.UUID(invoice_id),
                APPaymentApprovalRequest.estado == "pendiente",
            )
        )
        if existing.scalar_one_or_none():
            return {"error": "Ya hay un pago de esta factura pendiente de aprobación"}

        request = APPaymentApprovalRequest(
            company_id=invoice.company_id, entidad_tipo="invoice", entidad_id=invoice.id,
            monto=monto, payment_method=data.payment_method, moneda=data.moneda,
            fecha_pago=data.fecha_pago or _today(), referencia=data.referencia,
            comprobante_url=data.comprobante_url, bank_account_id=data.bank_account_id,
            solicitado_por=uuid.UUID(user_id) if user_id else None,
        )
        db.add(request)
        await db.flush()
        await db.refresh(request)
        return {"pending_approval": True, "request": request}

    result = await register_payment(db, invoice_id, data)
    if not result:
        return {"error": "No se pudo registrar el pago"}
    payment, invoice = result
    return {"pending_approval": False, "payment": payment, "invoice": invoice}


async def execute_payment_run_gated(db: AsyncSession, run_id: str, user_id: str | None) -> dict:
    """Envoltorio de execute_payment_run: si el total del lote supera el
    umbral, no ejecuta -- crea una solicitud de aprobación."""
    result = await db.execute(select(PaymentRun).where(PaymentRun.id == uuid.UUID(run_id)))
    run = result.scalar_one_or_none()
    if not run:
        return {"error": "Lote de pago no encontrado"}
    if run.estado != "borrador":
        return {"error": f"El lote ya está en estado '{run.estado}'"}

    if run.total_monto > AP_APPROVAL_THRESHOLD:
        existing = await db.execute(
            select(APPaymentApprovalRequest).where(
                APPaymentApprovalRequest.entidad_tipo == "payment_run",
                APPaymentApprovalRequest.entidad_id == run.id,
                APPaymentApprovalRequest.estado == "pendiente",
            )
        )
        if existing.scalar_one_or_none():
            return {"error": "Este lote ya tiene una aprobación pendiente"}

        request = APPaymentApprovalRequest(
            company_id=run.company_id, entidad_tipo="payment_run", entidad_id=run.id,
            monto=run.total_monto, solicitado_por=uuid.UUID(user_id) if user_id else None,
        )
        db.add(request)
        await db.flush()
        await db.refresh(request)
        return {"pending_approval": True, "request": request}

    executed = await execute_payment_run(db, run_id, user_id)
    return {"pending_approval": False, "run": executed}


async def list_ap_approvals(db: AsyncSession, company_id: str, estado: str | None = "pendiente") -> list[APPaymentApprovalRequest]:
    query = select(APPaymentApprovalRequest).where(APPaymentApprovalRequest.company_id == uuid.UUID(company_id))
    if estado:
        query = query.where(APPaymentApprovalRequest.estado == estado)
    query = query.order_by(APPaymentApprovalRequest.created_at.desc())
    result = await db.execute(query)
    return list(result.scalars().all())


async def _get_ap_approval(db: AsyncSession, request_id: str) -> APPaymentApprovalRequest | None:
    result = await db.execute(select(APPaymentApprovalRequest).where(APPaymentApprovalRequest.id == uuid.UUID(request_id)))
    return result.scalar_one_or_none()


async def approve_ap_payment(db: AsyncSession, request_id: str, user_id: str, tenant_id: str) -> dict:
    from api.src.rbac.service import get_user_roles

    request = await _get_ap_approval(db, request_id)
    if not request:
        return {"error": "Solicitud no encontrada"}
    if request.estado != "pendiente":
        return {"error": f"La solicitud ya está en estado '{request.estado}'"}

    roles = {r["role_name"] for r in await get_user_roles(db, uuid.UUID(user_id), uuid.UUID(tenant_id))}
    # Un llamado llena un solo slot, aunque la persona tenga ambos roles --
    # mismo control que credit_accounts.approve_credit_request y
    # bank_balance_correction_requests, para que Supervisor y Gerente sean
    # dos personas reales aprobando, no una sola dos veces.
    filled_now = None
    if "Supervisor" in roles and not request.aprobado_supervisor_id:
        request.aprobado_supervisor_id = uuid.UUID(user_id)
        request.aprobado_supervisor_at = _now()
        filled_now = "supervisor"
    elif "Gerente" in roles and not request.aprobado_gerente_id:
        request.aprobado_gerente_id = uuid.UUID(user_id)
        request.aprobado_gerente_at = _now()
        filled_now = "gerente"

    if not filled_now:
        return {"error": "No autorizado: se requiere rol Supervisor o Gerente (o ya aprobaste esta solicitud)"}

    await db.flush()

    completo = False
    if request.aprobado_supervisor_id and request.aprobado_gerente_id:
        request.estado = "aprobado"
        completo = True

        if request.entidad_tipo == "invoice":
            data = SupplierInvoicePaymentCreate(
                payment_method=request.payment_method or "transferencia",
                monto=request.monto, moneda=request.moneda or "PYG",
                fecha_pago=request.fecha_pago, referencia=request.referencia,
                comprobante_url=request.comprobante_url, bank_account_id=request.bank_account_id,
            )
            await register_payment(db, str(request.entidad_id), data)
        elif request.entidad_tipo == "payment_run":
            await execute_payment_run(db, str(request.entidad_id), user_id)

        await db.flush()

    await db.refresh(request)
    return {"success": True, "request": request, "completo": completo}


async def reject_ap_payment(db: AsyncSession, request_id: str, user_id: str, tenant_id: str, motivo: str | None) -> dict:
    from api.src.rbac.service import get_user_roles

    request = await _get_ap_approval(db, request_id)
    if not request:
        return {"error": "Solicitud no encontrada"}
    if request.estado != "pendiente":
        return {"error": f"La solicitud ya está en estado '{request.estado}'"}

    roles = {r["role_name"] for r in await get_user_roles(db, uuid.UUID(user_id), uuid.UUID(tenant_id))}
    if "Supervisor" not in roles and "Gerente" not in roles:
        return {"error": "No autorizado: se requiere rol Supervisor o Gerente"}

    request.estado = "rechazado"
    request.rechazado_por = uuid.UUID(user_id)
    request.rechazado_at = _now()
    request.rechazado_motivo = motivo
    await db.flush()
    await db.refresh(request)
    return {"success": True, "request": request}


async def _load_ap_snapshot_invoices(db: AsyncSession, cid: uuid.UUID, ref_date: date, is_snapshot: bool) -> list[dict]:
    """Devuelve facturas pendientes con su saldo_pendiente real a `ref_date`.
    Si `is_snapshot` es True, reconstruye el saldo histórico sumando los pagos
    aplicados después de `ref_date` a las facturas emitidas <= `ref_date`."""
    if not is_snapshot:
        q = select(
            SupplierInvoice.id,
            SupplierInvoice.supplier_id,
            SupplierInvoice.total,
            SupplierInvoice.saldo_pendiente,
            SupplierInvoice.fecha_vencimiento,
            SupplierInvoice.estado,
        ).where(
            SupplierInvoice.company_id == cid,
            SupplierInvoice.estado.in_(("pendiente", "aprobada", "parcial")),
            SupplierInvoice.saldo_pendiente > 0,
        )
        res = await db.execute(q)
        return [
            {
                "id": r.id,
                "supplier_id": r.supplier_id,
                "saldo_pendiente": r.saldo_pendiente or Decimal("0"),
                "fecha_vencimiento": r.fecha_vencimiento,
            }
            for r in res.all()
        ]

    post_pay_q = (
        select(
            SupplierInvoicePayment.invoice_id,
            func.coalesce(func.sum(SupplierInvoicePayment.monto), 0).label("paid_after"),
        )
        .join(SupplierInvoice, SupplierInvoice.id == SupplierInvoicePayment.invoice_id)
        .where(
            SupplierInvoice.company_id == cid,
            SupplierInvoicePayment.fecha_pago > ref_date,
            SupplierInvoicePayment.estado.notin_(("anulado", "anulada", "cancelado", "cancelada")),
        )
        .group_by(SupplierInvoicePayment.invoice_id)
    )
    post_res = await db.execute(post_pay_q)
    paid_after_map = {r.invoice_id: Decimal(str(r.paid_after or 0)) for r in post_res.all()}

    inv_q = select(
        SupplierInvoice.id,
        SupplierInvoice.supplier_id,
        SupplierInvoice.total,
        SupplierInvoice.saldo_pendiente,
        SupplierInvoice.fecha_vencimiento,
        SupplierInvoice.estado,
    ).where(
        SupplierInvoice.company_id == cid,
        SupplierInvoice.fecha_emision <= ref_date,
        SupplierInvoice.estado.notin_(("anulada", "anulado", "cancelada", "cancelado")),
    )
    inv_res = await db.execute(inv_q)
    out = []
    for r in inv_res.all():
        base_saldo = Decimal(str(r.saldo_pendiente or 0))
        after = paid_after_map.get(r.id, Decimal("0"))
        total_amt = Decimal(str(r.total or 0))
        snap_saldo = min(total_amt, base_saldo + after) if total_amt > 0 else (base_saldo + after)
        if snap_saldo > 0:
            out.append({
                "id": r.id,
                "supplier_id": r.supplier_id,
                "saldo_pendiente": snap_saldo,
                "fecha_vencimiento": r.fecha_vencimiento,
            })
    return out


async def get_ap_aging(db: AsyncSession, company_id: str, fecha_corte: date | None = None) -> dict:
    cid = uuid.UUID(company_id)
    today = _today()
    is_snapshot = bool(fecha_corte and fecha_corte < today)
    ref_date = fecha_corte if is_snapshot else today

    invoices = await _load_ap_snapshot_invoices(db, cid, ref_date, is_snapshot)

    aging = {"30": Decimal("0"), "60": Decimal("0"), "90": Decimal("0"), "90_plus": Decimal("0")}
    by_supplier: dict[str, dict] = {}
    total_vencido = Decimal("0")
    total_por_vencer = Decimal("0")

    for inv in invoices:
        saldo = inv["saldo_pendiente"]
        fv = inv["fecha_vencimiento"]
        if fv and fv < ref_date:
            diff = (ref_date - fv).days
            total_vencido += saldo
            if diff <= 30:
                aging["30"] += saldo
            elif diff <= 60:
                aging["60"] += saldo
            elif diff <= 90:
                aging["90"] += saldo
            else:
                aging["90_plus"] += saldo
        else:
            total_por_vencer += saldo

        sid = str(inv["supplier_id"])
        if sid not in by_supplier:
            by_supplier[sid] = {"total_pendiente": Decimal("0"), "vencido": Decimal("0"), "por_vencer": Decimal("0")}
        by_supplier[sid]["total_pendiente"] += saldo
        if fv and fv < ref_date:
            by_supplier[sid]["vencido"] += saldo
        else:
            by_supplier[sid]["por_vencer"] += saldo

    supplier_ids = list(by_supplier.keys())
    suppliers = []
    if supplier_ids:
        sup_result = await db.execute(
            select(Supplier).where(Supplier.id.in_([uuid.UUID(s) for s in supplier_ids]))
        )
        sup_map = {str(s.id): s.razon_social for s in sup_result.scalars().all()}
        for sid, data in by_supplier.items():
            suppliers.append({
                "supplier_id": sid,
                "razon_social": sup_map.get(sid, "Desconocido"),
                **data,
            })

    return {
        "aging_buckets": [
            {"rango": "1-30 días", "monto": aging["30"], "facturas": sum(1 for i in invoices if i["fecha_vencimiento"] and i["fecha_vencimiento"] < ref_date and (ref_date - i["fecha_vencimiento"]).days <= 30)},
            {"rango": "31-60 días", "monto": aging["60"], "facturas": sum(1 for i in invoices if i["fecha_vencimiento"] and i["fecha_vencimiento"] < ref_date and 31 <= (ref_date - i["fecha_vencimiento"]).days <= 60)},
            {"rango": "61-90 días", "monto": aging["90"], "facturas": sum(1 for i in invoices if i["fecha_vencimiento"] and i["fecha_vencimiento"] < ref_date and 61 <= (ref_date - i["fecha_vencimiento"]).days <= 90)},
            {"rango": "+90 días", "monto": aging["90_plus"], "facturas": sum(1 for i in invoices if i["fecha_vencimiento"] and i["fecha_vencimiento"] < ref_date and (ref_date - i["fecha_vencimiento"]).days > 90)},
        ],
        "por_supplier": suppliers,
        "total_pendiente": sum((i["saldo_pendiente"] for i in invoices), Decimal("0")),
        "total_vencido": total_vencido,
        "total_por_vencer": total_por_vencer,
    }


async def get_top_suppliers_report(db: AsyncSession, company_id: str, fecha_desde: date | None = None, fecha_hasta: date | None = None, limit: int = 15) -> dict:
    """Top proveedores por gasto (facturado) + DPO (Days Payable Outstanding)
    real por proveedor, calculado con los pagos efectivamente registrados
    (fecha_pago - fecha_emision de la factura que cubre cada pago), no una
    formula agregada como rotacion_proveedores_dias en get_financial_ratios."""
    conditions = ["si.company_id = :cid"]
    params: dict = {"cid": company_id}
    if fecha_desde:
        conditions.append("si.fecha_emision >= :desde")
        params["desde"] = fecha_desde
    if fecha_hasta:
        conditions.append("si.fecha_emision <= :hasta")
        params["hasta"] = fecha_hasta
    where_clause = " AND ".join(conditions)

    gasto_result = await db.execute(
        text(f"""
            SELECT si.supplier_id, s.razon_social, COUNT(*) as cantidad_facturas, COALESCE(SUM(si.total), 0) as total_gasto
            FROM supplier_invoices si
            JOIN suppliers s ON s.id = si.supplier_id
            WHERE {where_clause}
            GROUP BY si.supplier_id, s.razon_social
            ORDER BY total_gasto DESC
            LIMIT :limit
        """),
        {**params, "limit": limit},
    )
    rows = gasto_result.fetchall()

    dpo_result = await db.execute(
        text(f"""
            SELECT si.supplier_id, AVG(sip.fecha_pago - si.fecha_emision) as dpo_dias,
                   COUNT(sip.id) as cantidad_pagos, COALESCE(SUM(sip.monto), 0) as total_pagado
            FROM supplier_invoice_payments sip
            JOIN supplier_invoices si ON si.id = sip.invoice_id
            WHERE {where_clause}
            GROUP BY si.supplier_id
        """),
        params,
    )
    dpo_map = {str(r.supplier_id): r for r in dpo_result.fetchall()}

    proveedores = []
    for r in rows:
        dpo_row = dpo_map.get(str(r.supplier_id))
        proveedores.append({
            "supplier_id": str(r.supplier_id),
            "razon_social": r.razon_social,
            "cantidad_facturas": r.cantidad_facturas,
            "total_gasto": Decimal(str(r.total_gasto)),
            "dpo_dias": round(float(dpo_row.dpo_dias), 1) if dpo_row and dpo_row.dpo_dias is not None else None,
            "cantidad_pagos": dpo_row.cantidad_pagos if dpo_row else 0,
            "total_pagado": Decimal(str(dpo_row.total_pagado)) if dpo_row else Decimal("0"),
        })

    dpo_general_result = await db.execute(
        text(f"""
            SELECT AVG(sip.fecha_pago - si.fecha_emision) as dpo_general
            FROM supplier_invoice_payments sip JOIN supplier_invoices si ON si.id = sip.invoice_id
            WHERE {where_clause}
        """),
        params,
    )
    dpo_general = dpo_general_result.scalar()

    return {
        "proveedores": proveedores,
        "dpo_general_dias": round(float(dpo_general), 1) if dpo_general is not None else None,
        "total_gasto_periodo": sum((p["total_gasto"] for p in proveedores), Decimal("0")),
    }


async def get_ap_dashboard(db: AsyncSession, company_id: str, fecha_corte: date | None = None) -> dict:
    cid = uuid.UUID(company_id)
    today = _today()
    is_snapshot = bool(fecha_corte and fecha_corte < today)
    ref_date = fecha_corte if is_snapshot else today

    pendientes = await _load_ap_snapshot_invoices(db, cid, ref_date, is_snapshot)

    vencidas = [i for i in pendientes if i["fecha_vencimiento"] and i["fecha_vencimiento"] < ref_date]
    por_vencer = [i for i in pendientes if not i["fecha_vencimiento"] or i["fecha_vencimiento"] >= ref_date]

    total_pendiente = sum((i["saldo_pendiente"] for i in pendientes), Decimal("0"))
    total_vencido = sum((i["saldo_pendiente"] for i in vencidas), Decimal("0"))
    total_por_vencer = sum((i["saldo_pendiente"] for i in por_vencer), Decimal("0"))

    supplier_ids = set(str(i["supplier_id"]) for i in pendientes if i["supplier_id"])

    aging_30 = Decimal("0")
    aging_60 = Decimal("0")
    aging_90 = Decimal("0")
    aging_90_plus = Decimal("0")
    for i in vencidas:
        diff = (ref_date - i["fecha_vencimiento"]).days
        s = i["saldo_pendiente"]
        if diff <= 30:
            aging_30 += s
        elif diff <= 60:
            aging_60 += s
        elif diff <= 90:
            aging_90 += s
        else:
            aging_90_plus += s

    return {
        "total_pendiente": total_pendiente,
        "total_vencido": total_vencido,
        "total_por_vencer": total_por_vencer,
        "facturas_pendientes": len(pendientes),
        "facturas_vencidas": len(vencidas),
        "proveedores_con_deuda": len(supplier_ids),
        "aging_30": aging_30,
        "aging_60": aging_60,
        "aging_90": aging_90,
        "aging_90_plus": aging_90_plus,
        "fecha_corte": ref_date.isoformat(),
    }


async def get_payment_queue(db: AsyncSession, company_id: str) -> dict:
    """Cola de pago priorizada (Cuentas por Pagar Fase 1): las facturas
    pendientes ordenadas por urgencia real (mas vencida primero, despues por
    monto), cruzada contra la caja real disponible hoy (get_cash_position,
    ya construido en Bancos) para marcar hasta donde alcanza a pagar sin
    quedar en descubierto -- antes no habia ninguna vista que priorizara
    que pagar primero entre las facturas vencidas."""
    cid = uuid.UUID(company_id)
    today = _today()

    query = select(SupplierInvoice).where(
        SupplierInvoice.company_id == cid,
        SupplierInvoice.estado.in_(["pendiente", "aprobada", "parcial"]),
        SupplierInvoice.saldo_pendiente > 0,
    )
    result = await db.execute(query)
    invoices = list(result.scalars().all())

    supplier_ids = {i.supplier_id for i in invoices}
    sup_map = {}
    if supplier_ids:
        sup_result = await db.execute(select(Supplier).where(Supplier.id.in_(supplier_ids)))
        sup_map = {s.id: s.razon_social for s in sup_result.scalars().all()}

    def _dias_vencido(inv: Any) -> int:
        return (today - inv.fecha_vencimiento).days if inv.fecha_vencimiento < today else 0

    # vencidas primero (mas dias vencido primero), despues por vencer por
    # fecha mas cercana, y dentro de cada grupo por monto descendente --
    # asi la cola siempre muestra primero lo mas urgente.
    invoices.sort(key=lambda i: (0 if i.fecha_vencimiento < today else 1, -_dias_vencido(i), -(i.saldo_pendiente or Decimal("0"))))

    # Se usa el efectivo en PYG solamente, no el total consolidado -- las
    # facturas de AP se pagan en guaranies desde cuentas en guaranies, asi
    # que netear contra una deuda en otra moneda (ej. la cuenta BRL en
    # descubierto) daria una "caja disponible" negativa aunque sobre
    # efectivo real en guaranies para pagar.
    cash_position = await get_cash_position(db, company_id)
    caja_disponible = Decimal(str((cash_position.get("por_moneda") or {}).get("PYG") or 0))

    cola = []
    acumulado = Decimal("0")
    for inv in invoices:
        saldo = inv.saldo_pendiente or Decimal("0")
        acumulado += saldo
        cola.append({
            "id": str(inv.id),
            "numero_factura": inv.numero_factura,
            "supplier_id": str(inv.supplier_id),
            "supplier_nombre": sup_map.get(inv.supplier_id, "Desconocido"),
            "fecha_vencimiento": inv.fecha_vencimiento.isoformat(),
            "saldo_pendiente": saldo,
            "moneda": inv.moneda,
            "dias_vencido": _dias_vencido(inv),
            "cubierta_por_caja": acumulado <= caja_disponible,
        })

    return {
        "caja_disponible": caja_disponible,
        "total_cola": sum((c["saldo_pendiente"] for c in cola), Decimal("0")),
        "cantidad_cubierta_por_caja": sum(1 for c in cola if c["cubierta_por_caja"]),
        "cola": cola,
    }


async def get_invoice_by_receipt(db: AsyncSession, receipt_id: str) -> SupplierInvoice | None:
    result = await db.execute(
        select(SupplierInvoice).where(SupplierInvoice.receipt_id == uuid.UUID(receipt_id))
    )
    return result.scalar_one_or_none()


async def auto_create_invoice_from_receipt(db: AsyncSession, receipt_id: str) -> SupplierInvoice | None:
    from api.src.purchases.models import PurchaseReceipt, PurchaseReceiptItem, PurchaseOrder

    existing_result = await db.execute(
        select(SupplierInvoice).where(SupplierInvoice.receipt_id == uuid.UUID(receipt_id))
    )
    existing = existing_result.scalar_one_or_none()
    if existing:
        return existing

    result = await db.execute(
        select(PurchaseReceipt).where(PurchaseReceipt.id == uuid.UUID(receipt_id))
    )
    receipt = result.scalar_one_or_none()
    if not receipt:
        return None

    po_result = await db.execute(
        select(PurchaseOrder).where(PurchaseOrder.id == receipt.purchase_order_id)
    )
    po = po_result.scalar_one_or_none()
    if not po:
        return None

    items_result = await db.execute(
        select(PurchaseReceiptItem).where(PurchaseReceiptItem.receipt_id == uuid.UUID(receipt_id))
    )
    items = list(items_result.scalars().all())
    total = sum((i.cantidad_recibida * i.costo_unitario) for i in items) if items else po.total or Decimal("0")

    # IVA real: la orden de compra ya trae el desglose de IVA 10%/5% cargado
    # al crearla (98.8% de las OC de este cliente lo tienen) -- se propaga
    # proporcional a lo efectivamente recibido vs. lo pedido, en vez de
    # dejarlo en 0 como pasaba antes (por eso "IVA Credito Fiscal" nunca
    # posteaba nada en el mayor contable). Si la recepcion es parcial, el
    # IVA tambien se prorratea; si el total pedido es 0 no hay base para
    # prorratear y se deja en 0 en vez de dividir por cero.
    iva_10 = Decimal("0")
    iva_5 = Decimal("0")
    if po.total and po.total > 0:
        proporcion = total / po.total
        iva_10 = (po.iva_10 or Decimal("0")) * proporcion
        iva_5 = (po.iva_5 or Decimal("0")) * proporcion

    sup_result = await db.execute(select(Supplier).where(Supplier.id == po.supplier_id))
    sup = sup_result.scalar_one_or_none()
    plazo_dias = sup.plazo_pago_dias if (sup and sup.plazo_pago_dias) else 30

    inv_moneda = po.moneda or "PYG"
    inv_tc = po.tipo_cambio or Decimal("1")
    inv_total_brl = total if inv_moneda == "BRL" else None

    obs_info = f" - Obs: {receipt.motivo_revision}" if receipt.motivo_revision else ""
    invoice = SupplierInvoice(
        company_id=po.company_id,
        supplier_id=po.supplier_id,
        numero_factura=f"AUTO-{receipt.numero}",
        fecha_emision=_today(),
        fecha_vencimiento=_today() + timedelta(days=plazo_dias),
        total=total,
        iva_10=iva_10,
        iva_5=iva_5,
        saldo_pendiente=total,
        moneda=inv_moneda,
        tipo_cambio=inv_tc,
        total_brl=inv_total_brl,
        saldo_pendiente_brl=inv_total_brl,
        purchase_order_id=po.id,
        receipt_id=receipt.id,
        condicion="credito" if plazo_dias > 0 else "contado",
        estado="pendiente",
        concepto=f"Recepción {receipt.numero} - OC {po.numero}{obs_info}",
    )
    db.add(invoice)
    await db.flush()
    await db.refresh(invoice)
    return invoice


# ── Banking ────────────────────────────────────────────────────────────────────

async def create_bank_account(db: AsyncSession, data: BankAccountCreate) -> BankAccount:
    account = BankAccount(
        company_id=data.company_id,
        banco=data.banco,
        alias=data.alias,
        tipo=data.tipo,
        numero_cuenta=data.numero_cuenta,
        moneda=data.moneda,
        saldo_inicial=data.saldo_inicial,
        saldo_actual=data.saldo_inicial,
        titular=data.titular,
        activo=True,
    )
    db.add(account)
    await db.flush()
    await db.refresh(account)
    return account


async def list_bank_accounts(db: AsyncSession, company_id: str, fecha_corte: date | None = None) -> list[BankAccount]:
    cid = uuid.UUID(company_id)
    result = await db.execute(
        select(BankAccount).where(
            BankAccount.company_id == cid,
            BankAccount.moneda != "BRL",
        ).order_by(BankAccount.banco)
    )
    accounts = list(result.scalars().all())
    today = _today()
    if fecha_corte and fecha_corte < today and accounts:
        tx_res = await db.execute(
            select(
                BankTransaction.bank_account_id,
                func.coalesce(
                    func.sum(case((BankTransaction.tipo == "credito", BankTransaction.monto), else_=-BankTransaction.monto)),
                    Decimal("0"),
                ).label("net_after"),
            )
            .where(
                BankTransaction.company_id == cid,
                BankTransaction.fecha > fecha_corte,
            )
            .group_by(BankTransaction.bank_account_id)
        )
        net_after_map = {r.bank_account_id: Decimal(str(r.net_after or 0)) for r in tx_res.all()}
        for acc in accounts:
            db.expunge(acc)
            acc.saldo_actual = Decimal(str(acc.saldo_actual or 0)) - net_after_map.get(acc.id, Decimal("0"))
    return accounts


async def get_bank_account(db: AsyncSession, account_id: str) -> BankAccount | None:
    result = await db.execute(select(BankAccount).where(BankAccount.id == uuid.UUID(account_id)))
    return result.scalar_one_or_none()


async def update_bank_account(db: AsyncSession, account_id: str, data: BankAccountUpdate) -> BankAccount | None:
    account = await get_bank_account(db, account_id)
    if not account:
        return None
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(account, key, value)
    await db.flush()
    await db.refresh(account)
    return account


async def delete_bank_account(db: AsyncSession, account_id: str) -> bool:
    account = await get_bank_account(db, account_id)
    if not account:
        return False
    await db.delete(account)
    await db.flush()
    return True


async def import_bank_statement(db: AsyncSession, company_id: str, bank_account_id: str, transactions_data: list) -> list[BankTransaction]:
    """Importa un extracto bancario real. Antes esta funcion rompia con
    NameError en la primera transaccion (usaba una variable 'monto' que nunca
    existia) -- se llamaba una sola vez por importacion asi que el bug nunca
    se disparaba salvo que alguien intentara usarla de verdad."""
    account_result = await db.execute(select(BankAccount).where(BankAccount.id == uuid.UUID(bank_account_id)))
    account = account_result.scalar_one_or_none()

    created = []
    for t in transactions_data:
        bt = BankTransaction(
            company_id=uuid.UUID(company_id),
            bank_account_id=uuid.UUID(bank_account_id),
            fecha=t.fecha,
            tipo=t.tipo,
            monto=t.monto,
            moneda=t.moneda,
            descripcion=t.descripcion,
            referencia=t.referencia,
            contraparte=t.contraparte,
            categoria=t.categoria,
        )
        db.add(bt)
        created.append(bt)

        if account:
            account.saldo_actual = (account.saldo_actual or Decimal("0")) + (t.monto if t.tipo == "credito" else -t.monto)

    await db.flush()
    for bt in created:
        await db.refresh(bt)
    return created


async def record_or_absorb_bank_tx(
    db: AsyncSession,
    *,
    company_id: uuid.UUID,
    bank_account: BankAccount,
    fecha: date,
    tipo: str,
    monto: Decimal,
    moneda: str,
    descripcion: str,
    referencia: Optional[str] = None,
    contraparte: Optional[str] = None,
    categoria: str = "otros",
    conciliado: bool = True,
    invoice_id: Optional[uuid.UUID] = None,
) -> tuple[BankTransaction, bool]:
    """Si existe un movimiento importado del extracto en estado 'pendiente_conciliacion'
    (conciliado=False) en la misma cuenta, tipo y monto (+-100 Gs / +-0.50 USD),
    lo absorbe y concilia sin volver a alterar el saldo de la cuenta bancaria.
    De lo contrario crea un BankTransaction nuevo y actualiza bank_account.saldo_actual.
    """
    tol = Decimal("100") if (moneda or "PYG").upper() == "PYG" else Decimal("0.50")
    w_start = fecha - timedelta(days=20)
    w_end = fecha + timedelta(days=20)

    cand_res = await db.execute(
        select(BankTransaction).where(
            BankTransaction.bank_account_id == bank_account.id,
            BankTransaction.tipo == tipo,
            BankTransaction.conciliado == False,  # noqa: E712
            BankTransaction.categoria == "pendiente_conciliacion",
            BankTransaction.monto >= monto - tol,
            BankTransaction.monto <= monto + tol,
            BankTransaction.fecha >= w_start,
            BankTransaction.fecha <= w_end,
        )
    )
    candidates = list(cand_res.scalars().all())
    if candidates:
        ref_tokens = set(re.findall(r"\b\d{6,}\b", str(referencia or "")))

        def _score(c: BankTransaction):
            c_tokens = set(re.findall(r"\b\d{6,}\b", f"{c.referencia or ''} {c.descripcion or ''}"))
            tok_hit = 0 if (ref_tokens and (ref_tokens & c_tokens)) else 1
            amt_diff = abs(Decimal(str(c.monto)) - monto)
            day_diff = abs((c.fecha - fecha).days) if c.fecha else 999
            return (tok_hit, amt_diff, day_diff)

        candidates.sort(key=_score)
        bt = candidates[0]
        bt.conciliado = True
        bt.fecha_conciliacion = _now()
        bt.categoria = categoria
        ext_desc = (bt.descripcion or "").strip()
        bt.descripcion = f"{descripcion} (Extracto: {ext_desc[:45]})" if ext_desc else descripcion
        if contraparte:
            bt.contraparte = contraparte
        if invoice_id:
            bt.invoice_id = invoice_id
        if referencia and not bt.referencia:
            bt.referencia = referencia
        db.add(bt)
        return bt, True

    bt = BankTransaction(
        company_id=company_id,
        bank_account_id=bank_account.id,
        fecha=fecha,
        tipo=tipo,
        monto=monto,
        moneda=moneda,
        descripcion=descripcion,
        referencia=referencia,
        contraparte=contraparte,
        conciliado=conciliado,
        fecha_conciliacion=_now() if conciliado else None,
        invoice_id=invoice_id,
        categoria=categoria,
    )
    db.add(bt)
    bank_account.saldo_actual = (bank_account.saldo_actual or Decimal("0")) + (
        monto if tipo == "credito" else -monto
    )
    return bt, False


async def create_bank_transaction(
    db: AsyncSession,
    company_id: str,
    bank_account_id: str,
    data: BankTransactionCreate
) -> BankTransaction:
    """Registra manualmente un movimiento bancario unitario y actualiza el saldo de la cuenta."""
    account_result = await db.execute(select(BankAccount).where(BankAccount.id == uuid.UUID(bank_account_id)))
    account = account_result.scalar_one_or_none()
    if not account:
        raise ValueError("Cuenta bancaria no encontrada.")

    cid = (data.company_id if getattr(data, "company_id", None) else None) or (uuid.UUID(company_id) if company_id else account.company_id)
    bt, _ = await record_or_absorb_bank_tx(
        db,
        company_id=cid,
        bank_account=account,
        fecha=data.fecha,
        tipo=data.tipo,
        monto=data.monto,
        moneda=data.moneda or account.moneda,
        descripcion=data.descripcion,
        referencia=data.referencia,
        contraparte=data.contraparte,
        categoria=data.categoria or "otros",
        conciliado=False,
    )

    # Si se especificó una comisión bancaria adicional asociada al movimiento
    if data.comision_adicional and data.comision_adicional > Decimal("0"):
        comision_bt = BankTransaction(
            company_id=cid,
            bank_account_id=uuid.UUID(bank_account_id),
            fecha=data.fecha,
            tipo="debito",
            monto=data.comision_adicional,
            moneda=data.moneda or account.moneda,
            descripcion=f"Comisión bancaria asociada a ref. {data.referencia or ''}".strip(),
            referencia=f"COM-{data.referencia or ''}".strip("-"),
            contraparte=account.banco,
            categoria="comision_bancaria",
        )
        db.add(comision_bt)
        account.saldo_actual = account.saldo_actual - data.comision_adicional

    await db.flush()
    await db.refresh(bt)
    return bt


async def create_bank_transfer(
    db: AsyncSession,
    company_id: str,
    data: BankTransferCreate
) -> dict:
    """Ejecuta una transferencia entre cuentas bancarias propias de la empresa.
    
    Genera el débito en la cuenta origen, el crédito en la cuenta destino y,
    si aplica, el débito por comisión bancaria en la cuenta origen.
    """
    if data.origen_account_id == data.destino_account_id:
        raise ValueError("La cuenta origen y destino no pueden ser la misma.")

    cid = (data.company_id if getattr(data, "company_id", None) else None) or (uuid.UUID(company_id) if company_id else None)
    res_origen = await db.execute(
        select(BankAccount).where(
            BankAccount.id == data.origen_account_id,
            *( [BankAccount.company_id == cid] if cid else [] )
        )
    )
    acc_origen = res_origen.scalar_one_or_none()
    if not acc_origen:
        raise ValueError("Cuenta bancaria de origen no encontrada.")

    cid = cid or acc_origen.company_id
    res_destino = await db.execute(select(BankAccount).where(BankAccount.id == data.destino_account_id, BankAccount.company_id == cid))
    acc_destino = res_destino.scalar_one_or_none()
    if not acc_destino:
        raise ValueError("Cuenta bancaria de destino no encontrada.")

    ref_str = data.referencia or f"TRANSF-{datetime.now().strftime('%Y%m%d%H%M')}"
    desc_origen = data.descripcion or f"Transferencia a {acc_destino.banco} ({acc_destino.numero_cuenta})"
    desc_destino = data.descripcion or f"Transferencia desde {acc_origen.banco} ({acc_origen.numero_cuenta})"

    # 1. Débito en origen
    tx_debito, _ = await record_or_absorb_bank_tx(
        db,
        company_id=cid,
        bank_account=acc_origen,
        fecha=data.fecha,
        tipo="debito",
        monto=data.monto,
        moneda=data.moneda,
        descripcion=desc_origen,
        referencia=ref_str,
        contraparte=f"{acc_destino.banco} - {acc_destino.titular or acc_destino.numero_cuenta}",
        categoria="transferencia_interna",
        conciliado=False,
    )

    # 2. Crédito en destino
    tx_credito, _ = await record_or_absorb_bank_tx(
        db,
        company_id=cid,
        bank_account=acc_destino,
        fecha=data.fecha,
        tipo="credito",
        monto=data.monto,
        moneda=data.moneda,
        descripcion=desc_destino,
        referencia=ref_str,
        contraparte=f"{acc_origen.banco} - {acc_origen.titular or acc_origen.numero_cuenta}",
        categoria="transferencia_interna",
        conciliado=False,
    )

    # 3. Comisión en origen si aplica
    tx_comision = None
    if data.comision and data.comision > Decimal("0"):
        tx_comision = BankTransaction(
            company_id=cid,
            bank_account_id=acc_origen.id,
            fecha=data.fecha,
            tipo="debito",
            monto=data.comision,
            moneda=data.moneda,
            descripcion=f"Comisión por transferencia ref. {ref_str}",
            referencia=f"COM-{ref_str}",
            contraparte=acc_origen.banco,
            categoria="comision_bancaria",
        )
        db.add(tx_comision)
        acc_origen.saldo_actual = acc_origen.saldo_actual - data.comision

    await db.flush()
    await db.refresh(tx_debito)
    await db.refresh(tx_credito)

    return {
        "success": True,
        "origen_tx_id": str(tx_debito.id),
        "destino_tx_id": str(tx_credito.id),
        "comision_tx_id": str(tx_comision.id) if tx_comision else None,
        "origen_saldo_nuevo": float(acc_origen.saldo_actual),
        "destino_saldo_nuevo": float(acc_destino.saldo_actual),
        "mensaje": f"Transferencia de {float(data.monto):,.0f} Gs. procesada con éxito entre {acc_origen.banco} y {acc_destino.banco}."
    }


async def delete_bank_transaction(db: AsyncSession, company_id: str, transaction_id: str) -> bool:
    """Elimina una transacción bancaria manual no conciliada y revierte su impacto en el saldo."""
    tx_uuid = uuid.UUID(transaction_id)
    cid = uuid.UUID(company_id)
    res = await db.execute(select(BankTransaction).where(BankTransaction.id == tx_uuid, BankTransaction.company_id == cid))
    bt = res.scalar_one_or_none()
    if not bt:
        raise ValueError("Movimiento bancario no encontrado.")

    if bt.conciliado:
        raise ValueError("No se puede eliminar un movimiento bancario ya conciliado. Desconcilie primero.")

    if bt.cheque_id:
        raise ValueError("Este movimiento está vinculado a un cheque. Gestione la anulación desde el módulo de cheques.")

    if bt.invoice_id:
        raise ValueError("Este movimiento está vinculado al pago de una factura de proveedor. Anule el pago desde Cuentas por Pagar.")

    if bt.categoria == "cobranzas" or (bt.descripcion and "Cobro AR" in bt.descripcion):
        raise ValueError("Este movimiento bancario proviene de un cobro registrado en Cuentas por Cobrar. Para anularlo, anule el recibo desde Cuentas por Cobrar.")

    acc_res = await db.execute(select(BankAccount).where(BankAccount.id == bt.bank_account_id))
    acc = acc_res.scalar_one_or_none()
    if acc:
        if bt.tipo in ("credito", "deposito"):
            acc.saldo_actual = (acc.saldo_actual or Decimal("0")) - bt.monto
        elif bt.tipo in ("debito", "retiro"):
            acc.saldo_actual = (acc.saldo_actual or Decimal("0")) + bt.monto

    # ── Reversión de Bóveda Central (VaultEntry) ──────────────────────────
    # Solo si la transacción bancaria provino estrictamente de un depósito de recaudación de bóveda
    if bt.categoria == "deposito_recaudacion_caja":
        vault_entries_res = await db.execute(
            select(VaultEntry).where(
                VaultEntry.bank_transaction_id == bt.id,
                VaultEntry.company_id == cid,
            )
        )
        vault_entries = list(vault_entries_res.scalars().all())

        for ve in vault_entries:
            if ve.handoff_id:
                # Buscar si existe un sobre hermano/padre activo en bóveda
                parent_res = await db.execute(
                    select(VaultEntry).where(
                        VaultEntry.handoff_id == ve.handoff_id,
                        VaultEntry.id != ve.id,
                        VaultEntry.company_id == cid,
                        VaultEntry.estado == "en_boveda",
                    ).order_by(VaultEntry.created_at.asc())
                )
                parent = parent_res.scalars().first()
                if parent:
                    parent.monto_pyg = (parent.monto_pyg or Decimal("0")) + (ve.monto_pyg or Decimal("0"))
                    if parent.observaciones and "Remanente divisa" in parent.observaciones:
                        parent.observaciones = (
                            f"Restaurado en bóveda tras reversión de depósito bancario (Boleta #{bt.referencia or ''}). "
                            f"Ref: {parent.observaciones}"
                        )
                    await db.delete(ve)
                    continue

            ve.estado = "en_boveda"
            ve.bank_transaction_id = None
            ve.fecha_deposito = None

    # ── Reversión en Libro Diario de Bóveda (CashRegisterMovement) ─────────
    if bt.categoria == "deposito_recaudacion_caja" and bt.referencia:
        crm_res = await db.execute(
            select(CashRegisterMovement).where(
                CashRegisterMovement.company_id == cid,
                CashRegisterMovement.tipo == "retiro",
                CashRegisterMovement.monto == bt.monto,
                CashRegisterMovement.observaciones.like(f"%{bt.referencia}%"),
            )
        )
        for crm in crm_res.scalars().all():
            await db.delete(crm)

    await db.delete(bt)
    await db.flush()

    return True


def _build_bank_statement_index(existing_txs: list[BankTransaction], all_chqs: list):
    exact_map = {}
    amount_map = defaultdict(list)
    tokens_map = {}
    for tx in existing_txs:
        k = (tx.fecha, tx.tipo, tx.monto, (tx.descripcion or "").strip(), (tx.referencia or "").strip())
        exact_map[k] = tx
        amount_map[(tx.tipo, tx.monto)].append(tx)
        tokens_map[tx.id] = set(re.findall(r'\b\d{6,}\b', f"{tx.referencia or ''} {tx.descripcion or ''}"))

    chq_by_num_monto = {}
    chq_by_num = defaultdict(list)
    chq_by_monto = defaultdict(list)
    for c in all_chqs:
        n = (c.numero or "").strip().lstrip("0")
        if n:
            chq_by_num_monto[(n, Decimal(str(c.monto)))] = c
            chq_by_num[n].append(c)
        chq_by_monto[Decimal(str(c.monto))].append(c)

    return exact_map, amount_map, tokens_map, chq_by_num_monto, chq_by_num, chq_by_monto


def _match_single_statement_transaction(
    t: dict,
    exact_map: dict,
    amount_map: dict,
    tokens_map: dict,
    chq_by_num_monto: dict,
    chq_by_num: dict,
    chq_by_monto: dict,
    account_id: uuid.UUID,
    used_tx_ids: Optional[set] = None,
    used_chq_ids: Optional[set] = None,
):
    if used_tx_ids is None:
        used_tx_ids = set()
    if used_chq_ids is None:
        used_chq_ids = set()

    from api.src.financial.pdf_parser import _extract_nro_cheque

    ref_val = (t.get("referencia") or "").strip()
    desc_val = (t.get("descripcion") or "").strip()
    t_monto = Decimal(str(t["monto"]))
    t_fecha = t["fecha"]
    key = (t_fecha, t["tipo"], t_monto, desc_val, ref_val)

    # 1. Coincidencia exacta con movimiento ya en el sistema
    matched_tx = exact_map.get(key)
    if matched_tx and matched_tx.id in used_tx_ids:
        matched_tx = None

    # 2. Coincidencia por token de referencia (>=6 dígitos) + tipo + monto dentro de ±7 días
    if not matched_tx:
        t_tokens = set(re.findall(r'\b\d{6,}\b', f"{ref_val} {desc_val}"))
        if t_tokens:
            for cand in amount_map.get((t["tipo"], t_monto), []):
                if cand.id in used_tx_ids:
                    continue
                if cand.fecha and abs((cand.fecha - t_fecha).days) <= 45:
                    if t_tokens & tokens_map.get(cand.id, set()):
                        matched_tx = cand
                        break

    if matched_tx:
        used_tx_ids.add(matched_tx.id)
        if matched_tx.conciliado:
            return {
                "status": "ya_importado",
                "match_tipo": None,
                "match_detalle": f"Ya registrado el {matched_tx.fecha.isoformat()} (Conciliado)",
                "target": matched_tx,
                "key": key,
                "t_monto": t_monto,
                "ref_val": ref_val,
                "desc_val": desc_val,
            }
        else:
            return {
                "status": "conciliable",
                "match_tipo": matched_tx.categoria or "movimiento_erp",
                "match_detalle": f"Movimiento ERP: {matched_tx.descripcion[:35]}",
                "target": matched_tx,
                "key": key,
                "t_monto": t_monto,
                "ref_val": ref_val,
                "desc_val": desc_val,
            }

    # 3. Conciliables: Débitos (Cheques / Transferencias / Pagos) o Créditos (Depósitos de Bóveda / Transferencias internas)
    if t["tipo"] == "credito":
        t_tokens = set(re.findall(r'\b\d{6,}\b', f"{ref_val} {desc_val}"))
        cands = [tx for tx in amount_map.get(("credito", t_monto), []) if tx.id not in used_tx_ids]
        matched_boveda = next((tx for tx in cands if any(b in (tx.referencia or "") or b in (tx.descripcion or "") for b in t_tokens)), None)
        if not matched_boveda:
            matched_boveda = next((tx for tx in cands if tx.categoria == "deposito_recaudacion_caja" and abs((tx.fecha - t_fecha).days) <= 4), None)
        matched_trf = None
        if not matched_boveda:
            matched_trf = next((tx for tx in cands if tx.categoria == "transferencia_interna" and abs((tx.fecha - t_fecha).days) <= 7), None)
        matched_pos = None
        if not matched_boveda and not matched_trf:
            matched_pos = next((tx for tx in cands if tx.categoria in ("ventas_pos", "cobranzas", "transferencia_recibida", "deposito_efectivo", "otros") and abs((tx.fecha - t_fecha).days) <= 7), None)

        target_cred = matched_boveda or matched_trf or matched_pos
        if target_cred:
            used_tx_ids.add(target_cred.id)
            if target_cred.conciliado:
                return {
                    "status": "ya_importado",
                    "match_tipo": None,
                    "match_detalle": f"Ya registrado el {target_cred.fecha.isoformat()} ({target_cred.descripcion[:35]})",
                    "target": target_cred,
                    "key": key,
                    "t_monto": t_monto,
                    "ref_val": ref_val,
                    "desc_val": desc_val,
                }
            else:
                if target_cred == matched_boveda:
                    m_tipo = "deposito_boveda"
                    m_det = f"Depósito Bóveda ({target_cred.referencia or 'Boleta'})"
                elif target_cred == matched_trf:
                    m_tipo = "transferencia_interna"
                    m_det = f"Transf. Interna: {target_cred.descripcion[:30]}"
                else:
                    m_tipo = target_cred.categoria or "ventas_pos"
                    m_det = f"Recaudación POS / SIPAP: {target_cred.descripcion[:30]}"
                return {
                    "status": "conciliable",
                    "match_tipo": m_tipo,
                    "match_detalle": m_det,
                    "target": target_cred,
                    "key": key,
                    "t_monto": t_monto,
                    "ref_val": ref_val,
                    "desc_val": desc_val,
                }

    elif t["tipo"] == "debito":
        nro = (t.get("nro_cheque") or _extract_nro_cheque(desc_val, ref_val) or "").strip().lstrip("0")
        found_chq = None
        if nro:
            c = chq_by_num_monto.get((nro, t_monto))
            if c and c.id not in used_chq_ids:
                found_chq = c
            if not found_chq:
                for c in chq_by_num.get(nro, []):
                    if c.id not in used_chq_ids and abs(Decimal(str(c.monto)) - t_monto) <= Decimal("100"):
                        found_chq = c
                        break

        # Heurística flexible para cheques si no matcheó por número pero es explícitamente operación de cheque
        if not found_chq and any(k in desc_val.upper() for k in ["CHEQUE", "CHQ", "CLEARING"]):
            for c in chq_by_monto.get(t_monto, []):
                if c.id not in used_chq_ids and c.estado in ("pendiente", "entregado") and (
                    (nro and (nro in (c.numero or "") or (c.numero or "").strip().lstrip("0") in nro))
                    or getattr(c, "bank_account_id", None) == account_id
                ):
                    found_chq = c
                    break

        if found_chq:
            used_chq_ids.add(found_chq.id)
            return {
                "status": "conciliable",
                "match_tipo": "cheque",
                "match_detalle": f"Cheque #{found_chq.numero} ({found_chq.beneficiario or 'Sin beneficiario'})",
                "target": found_chq,
                "key": key,
                "t_monto": t_monto,
                "ref_val": ref_val,
                "desc_val": desc_val,
                "nro_cheque": found_chq.numero,
            }

        # 3.b Transferencias / Débitos ERP (a proveedores, gastos, nómina, transferencias internas)
        t_tokens = set(re.findall(r'\b\d{6,}\b', f"{ref_val} {desc_val}"))
        cands = [tx for tx in amount_map.get(("debito", t_monto), []) if tx.id not in used_tx_ids]

        # Prioridad 1: Token de referencia común (SIPAP / número de operación) dentro de ±45 días
        matched_deb = next((
            tx for tx in cands
            if tx.fecha and abs((tx.fecha - t_fecha).days) <= 45 and (
                t_tokens & tokens_map.get(tx.id, set())
            )
        ), None)

        # Prioridad 2: Monto exacto dentro de ±10 días
        if not matched_deb:
            matched_deb = next((
                tx for tx in cands
                if tx.fecha and abs((tx.fecha - t_fecha).days) <= 10
            ), None)

        # Prioridad 3: Tolerancia de ±100 Gs. por redondeo bancario dentro de ±3 días
        if not matched_deb:
            for k_monto in [k[1] for k in amount_map.keys() if k[0] == "debito" and abs(k[1] - t_monto) <= Decimal("100")]:
                matched_deb = next((
                    tx for tx in amount_map.get(("debito", k_monto), [])
                    if tx.id not in used_tx_ids and tx.fecha and abs((tx.fecha - t_fecha).days) <= 3
                ), None)
                if matched_deb:
                    break

        if matched_deb:
            used_tx_ids.add(matched_deb.id)
            if matched_deb.conciliado:
                return {
                    "status": "ya_importado",
                    "match_tipo": None,
                    "match_detalle": f"Ya registrado el {matched_deb.fecha.isoformat()} ({matched_deb.descripcion[:35]})",
                    "target": matched_deb,
                    "key": key,
                    "t_monto": t_monto,
                    "ref_val": ref_val,
                    "desc_val": desc_val,
                }
            else:
                cat_lbl = "Pago Proveedor" if "proveedor" in (matched_deb.categoria or "") else ("Salario" if matched_deb.categoria == "salarios" else "Débito ERP")
                return {
                    "status": "conciliable",
                    "match_tipo": matched_deb.categoria or "debito_erp",
                    "match_detalle": f"{cat_lbl}: {matched_deb.descripcion[:35]}",
                    "target": matched_deb,
                    "key": key,
                    "t_monto": t_monto,
                    "ref_val": ref_val,
                    "desc_val": desc_val,
                }

    # 4. Sin contrapartida: Solo en extracto
    return {
        "status": "solo_extracto",
        "match_tipo": None,
        "match_detalle": "Sin contrapartida en ERP (se registrará como Pendiente de Conciliación)",
        "target": None,
        "key": key,
        "t_monto": t_monto,
        "ref_val": ref_val,
        "desc_val": desc_val,
    }


async def preview_bank_statement_file(db: AsyncSession, bank_account_id: str, file_bytes: bytes, mes: int, anio: int, filename: Optional[str] = None) -> dict:
    """Parsea el archivo (Excel o PDF) sin escribir nada -- para la vista previa del
    frontend antes de confirmar la carga (Bancos Fase 6)."""
    from api.src.financial import statement_import
    from api.src.financial import pdf_parser

    account = await get_bank_account(db, bank_account_id)
    if not account:
        raise ValueError("Cuenta bancaria no encontrada")

    is_pdf = (filename and filename.lower().endswith(".pdf")) or file_bytes.startswith(b"%PDF")
    if is_pdf:
        parsed_pdf = await asyncio.to_thread(pdf_parser.parse_bank_statement_pdf, file_bytes)
        transacciones = parsed_pdf["transacciones"]
        sheet_matched = f"PDF Oficial {parsed_pdf['banco']} ({parsed_pdf['tipo_cuenta']} / {parsed_pdf['numero_cuenta']})"
        saldo_ant = float(parsed_pdf["saldo_anterior"]) if parsed_pdf["saldo_anterior"] is not None else None
        saldo_cierre = float(parsed_pdf["saldo_cierre"]) if parsed_pdf["saldo_cierre"] is not None else None
    else:
        account_tipo = statement_import.account_tipo_normalizado(account.tipo, account.titular, account.numero_cuenta)
        parsed = statement_import.parse_statement(file_bytes, mes, anio, account.banco, account_tipo)
        transacciones = parsed["transacciones"]
        sheet_matched = parsed["sheet_matched"]
        saldo_ant = parsed["saldo_anterior"]
        saldo_cierre = parsed["closing_from_totals"]

    if not transacciones:
        return {
            "sheet_matched": sheet_matched,
            "saldo_anterior": saldo_ant,
            "closing_from_totals": saldo_cierre,
            "total_detectadas": 0,
            "nuevas": 0,
            "duplicadas": 0,
            "listas_auto_conciliar": 0,
            "pendientes_conciliar": 0,
            "transacciones": [],
        }

    # ── Punteo y matching indexado O(1) acotado a ventana temporal ─────────────
    min_date = min(t["fecha"] for t in transacciones)
    max_date = max(t["fecha"] for t in transacciones)
    w_start = min_date - timedelta(days=15)
    w_end = max_date + timedelta(days=15)

    existing = await db.execute(
        select(BankTransaction).where(
            BankTransaction.bank_account_id == account.id,
            BankTransaction.fecha >= w_start,
            BankTransaction.fecha <= w_end
        )
    )
    existing_txs = list(existing.scalars().all())

    from api.src.cheques.models import Cheque

    res_chqs = await db.execute(
        select(Cheque).where(
            Cheque.company_id == account.company_id,
            or_(
                Cheque.estado.in_(["pendiente", "entregado", "en_cartera", "cobrado"]),
                and_(Cheque.fecha_pago >= w_start - timedelta(days=60), Cheque.fecha_pago <= w_end + timedelta(days=30))
            )
        )
    )
    all_chqs = list(res_chqs.scalars().all())

    exact_map, amount_map, tokens_map, chq_by_num_monto, chq_by_num, chq_by_monto = _build_bank_statement_index(existing_txs, all_chqs)

    # ── Cobros AR recientes para detección de cobros mal imputados (otra cuenta o efectivo) ──
    res_ar = await db.execute(
        text("""
            SELECT rp.id, rp.numero_recibo, rp.monto_total, rp.monto_efectivo_recibido, rp.forma_pago, rp.bank_account_id,
                   rp.referencia, rp.referencia_transferencia, rp.fecha, c.razon_social as customer_name,
                   ba.banco as banco_nombre
            FROM receivable_payments rp
            LEFT JOIN customers c ON c.id = rp.customer_id
            LEFT JOIN bank_accounts ba ON ba.id = rp.bank_account_id
            WHERE rp.company_id = :cid
              AND rp.parent_payment_id IS NULL
              AND rp.fecha >= :w_start AND rp.fecha <= :w_end
        """),
        {"cid": account.company_id, "w_start": w_start, "w_end": w_end},
    )
    ar_payments = [dict(r._mapping) for r in res_ar.fetchall()]
    used_ar_ids = set()

    # ── Ventas POS cobradas por transferencia bancaria ────────────────────────
    res_pos = await db.execute(
        text("""
            SELECT sp.id, sp.sale_id, sp.forma_pago, sp.monto, sp.fecha, sp.referencia,
                   s.numero, s.tipo_comprobante
            FROM sale_payments sp
            JOIN sales s ON s.id = sp.sale_id
            WHERE sp.company_id = :cid
              AND sp.fecha >= :w_start AND sp.fecha <= :w_end
              AND (
                  UPPER(sp.forma_pago) LIKE '%TRAN%'
                  OR UPPER(sp.forma_pago) LIKE '%TRANSF%'
                  OR UPPER(sp.forma_pago) LIKE '%BANCO%'
                  OR UPPER(sp.forma_pago) LIKE '%SIPAP%'
              )
        """),
        {"cid": account.company_id, "w_start": w_start, "w_end": w_end},
    )
    pos_sale_payments = [dict(r._mapping) for r in res_pos.fetchall()]
    used_pos_ids = set()

    # ── Facturas de crédito AR pendientes (con o sin retención legal de IVA) ──
    w_start_ar = w_start - timedelta(days=30)
    res_open_ar = await db.execute(
        text("""
            SELECT ar.id, ar.numero_documento, ar.monto_original, ar.saldo_pendiente, ar.fecha_emision,
                   ar.customer_id, c.razon_social as customer_name, c.ruc as customer_ruc
            FROM accounts_receivable ar
            JOIN customers c ON c.id = ar.customer_id
            WHERE ar.company_id = :cid
              AND ar.saldo_pendiente > 0
              AND ar.fecha_emision >= :w_start_ar
        """),
        {"cid": account.company_id, "w_start_ar": w_start_ar},
    )
    open_ar_docs = [dict(r._mapping) for r in res_open_ar.fetchall()]
    used_open_ar_ids = set()

    # ── Pre-agrupación N-a-1 de boletas de depósito fraccionadas (efectivo + cheque 24hs) ──
    slip_to_indices = defaultdict(list)
    for idx, t in enumerate(transacciones):
        if t["tipo"] == "credito":
            toks = set(re.findall(r'\b\d{8}\b', f"{t.get('referencia', '')} {t.get('descripcion', '')}"))
            for tok in toks:
                slip_to_indices[tok].append(idx)

    grouped_indices_map = {}
    for tok, indices in slip_to_indices.items():
        if len(indices) >= 2:
            group_sum = sum(Decimal(str(transacciones[i]["monto"])) for i in indices)
            for tx in existing_txs:
                if tx.tipo == "credito" and tok in f"{tx.referencia or ''} {tx.descripcion or ''}":
                    if abs(Decimal(str(tx.monto)) - group_sum) <= Decimal("100"):
                        for i in indices:
                            grouped_indices_map[i] = (tx, tok, group_sum, len(indices))
                        break

    transacciones_enriquecidas = []
    listas_auto_conciliar = 0
    duplicadas_count = 0
    nuevas_count = 0
    used_tx_ids = set()
    used_chq_ids = set()

    for idx, t in enumerate(transacciones):
        if idx in grouped_indices_map:
            erp_tx, tok, grp_sum, grp_count = grouped_indices_map[idx]
            used_tx_ids.add(erp_tx.id)
            if erp_tx.conciliado:
                res = {
                    "status": "ya_importado",
                    "match_tipo": None,
                    "match_detalle": f"Ya registrado (Boleta #{tok} en {grp_count} partidas, Total: ₲ {int(grp_sum):,})",
                    "target": erp_tx,
                    "key": (t["fecha"], t["tipo"], Decimal(str(t["monto"])), t.get("descripcion", ""), t.get("referencia", "")),
                    "t_monto": Decimal(str(t["monto"])),
                    "ref_val": t.get("referencia", ""),
                    "desc_val": t.get("descripcion", ""),
                }
            else:
                res = {
                    "status": "conciliable",
                    "match_tipo": "deposito_boveda",
                    "match_detalle": f"Depósito Bóveda Boleta #{tok} (Fraccionado en {grp_count} partidas, Total: ₲ {int(grp_sum):,})",
                    "target": erp_tx,
                    "key": (t["fecha"], t["tipo"], Decimal(str(t["monto"])), t.get("descripcion", ""), t.get("referencia", "")),
                    "t_monto": Decimal(str(t["monto"])),
                    "ref_val": t.get("referencia", ""),
                    "desc_val": t.get("descripcion", ""),
                }
        else:
            res = _match_single_statement_transaction(
                t, exact_map, amount_map, tokens_map, chq_by_num_monto, chq_by_num, chq_by_monto, account.id, used_tx_ids, used_chq_ids
            )
            # Detectar si corresponde a un cobro AR cargado en otra cuenta o en efectivo
            if res["status"] == "solo_extracto" and t["tipo"] == "credito":
                t_monto = Decimal(str(t["monto"]))
                t_tokens = set(re.findall(r'\b\d{6,}\b', f"{t.get('referencia', '')} {t.get('descripcion', '')}"))

                # A. Ventas POS cobradas por transferencia bancaria
                for sp in pos_sale_payments:
                    if sp["id"] in used_pos_ids:
                        continue
                    sp_monto = Decimal(str(sp["monto"]))
                    if abs(sp_monto - t_monto) <= Decimal("100"):
                        sp_fecha = sp["fecha"].date() if hasattr(sp["fecha"], "date") else sp["fecha"]
                        sp_tokens = set(re.findall(r'\b\d{6,}\b', str(sp.get("referencia") or "")))
                        token_match = bool(t_tokens & sp_tokens)
                        date_close = abs((sp_fecha - t["fecha"]).days) <= 7
                        if token_match or date_close:
                            used_pos_ids.add(sp["id"])
                            res["status"] = "conciliable"
                            res["match_tipo"] = "ventas_pos"
                            doc_num = sp.get("numero") or "Caja"
                            res["match_detalle"] = f"Venta POS Ticket/Fac #{doc_num} (₲ {int(sp_monto):,})"
                            res["pos_payment_id"] = str(sp["id"])
                            res["target"] = sp
                            break

                # B. Facturas Crédito AR pendientes (nominal o neto de retención IVA 70%/30%)
                if res["status"] == "solo_extracto":
                    for ar in open_ar_docs:
                        if ar["id"] in used_open_ar_ids:
                            continue
                        m_orig = Decimal(str(ar["monto_original"]))
                        neto_70 = (m_orig - (m_orig / Decimal("11") * Decimal("0.70"))).quantize(Decimal("1"))
                        neto_30 = (m_orig - (m_orig / Decimal("11") * Decimal("0.30"))).quantize(Decimal("1"))

                        match_ret = None
                        if abs(m_orig - t_monto) <= Decimal("100"):
                            match_ret = "exacto"
                        elif abs(neto_70 - t_monto) <= Decimal("100"):
                            match_ret = "retencion_70"
                        elif abs(neto_30 - t_monto) <= Decimal("100"):
                            match_ret = "retencion_30"

                        if match_ret:
                            ar_fecha = ar["fecha_emision"].date() if hasattr(ar["fecha_emision"], "date") else ar["fecha_emision"]
                            date_close = abs((ar_fecha - t["fecha"]).days) <= 25
                            ar_tokens = set(re.findall(r'\b\d{5,}\b', str(ar.get("numero_documento") or "")))
                            doc_match = bool(t_tokens & ar_tokens)
                            cust_match = (ar["customer_name"] or "").upper() in (t.get("descripcion") or "").upper()
                            if date_close or doc_match or cust_match:
                                used_open_ar_ids.add(ar["id"])
                                res["status"] = "conciliable"
                                res["match_tipo"] = "cobro_factura_credito"
                                ret_str = " (Neto Ret. IVA 70%)" if match_ret == "retencion_70" else (" (Neto Ret. IVA 30%)" if match_ret == "retencion_30" else "")
                                res["match_detalle"] = f"Factura #{ar['numero_documento']} ({ar['customer_name']}){ret_str}"
                                res["open_ar_id"] = str(ar["id"])
                                res["match_retencion"] = match_ret
                                res["target"] = ar
                                break

                # C. Cobros AR ya registrados en otra cuenta o efectivo
                if res["status"] == "solo_extracto":
                    for ar in ar_payments:
                        if ar["id"] in used_ar_ids:
                            continue
                        m_tot = Decimal(str(ar["monto_total"]))
                        m_efec = Decimal(str(ar.get("monto_efectivo_recibido") or ar["monto_total"]))
                        if abs(m_tot - t_monto) <= Decimal("100") or abs(m_efec - t_monto) <= Decimal("100"):
                            ar_ref_str = f"{ar.get('referencia') or ''} {ar.get('referencia_transferencia') or ''}"
                            ar_tokens = set(re.findall(r'\b\d{6,}\b', ar_ref_str))
                            voucher_match = bool(t_tokens & ar_tokens)
                            date_close = abs((ar["fecha"] - t["fecha"]).days) <= 4 if ar.get("fecha") else False

                            if voucher_match or date_close:
                                used_ar_ids.add(ar["id"])
                                b_name = ar["banco_nombre"] or (ar["forma_pago"].upper() if ar.get("forma_pago") else "OTRO")
                                res["match_tipo"] = "cobro_mal_imputado"
                                res["match_detalle"] = f"Existe cobro Recibo #{ar['numero_recibo']} ({ar['customer_name'] or 'Cliente'}) imputado a {b_name}"
                                res["ar_payment_id"] = str(ar["id"])
                                res["ar_numero_recibo"] = ar["numero_recibo"]
                                res["ar_banco_actual"] = b_name
                                break

        st = res["status"]
        if st == "ya_importado":
            duplicadas_count += 1
        else:
            nuevas_count += 1
            if st == "conciliable":
                listas_auto_conciliar += 1

        transacciones_enriquecidas.append({
            "fecha": t["fecha"].isoformat(),
            "tipo": t["tipo"],
            "monto": float(t["monto"]),
            "descripcion": t["descripcion"],
            "referencia": t.get("referencia"),
            "nro_cheque": t.get("nro_cheque") or res.get("nro_cheque"),
            "status": st,
            "match_tipo": res["match_tipo"],
            "match_detalle": res["match_detalle"],
            "ar_payment_id": res.get("ar_payment_id"),
            "ar_numero_recibo": res.get("ar_numero_recibo"),
            "ar_banco_actual": res.get("ar_banco_actual"),
        })

    return {
        "sheet_matched": sheet_matched,
        "saldo_anterior": saldo_ant,
        "closing_from_totals": saldo_cierre,
        "total_detectadas": len(transacciones),
        "nuevas": nuevas_count,
        "duplicadas": duplicadas_count,
        "listas_auto_conciliar": listas_auto_conciliar,
        "pendientes_conciliar": nuevas_count - listas_auto_conciliar,
        "transacciones": transacciones_enriquecidas,
    }


async def import_bank_statement_file(db: AsyncSession, company_id: str, bank_account_id: str, file_bytes: bytes, mes: int, anio: int, filename: Optional[str] = None) -> dict:
    """Carga real de un extracto (Excel o PDF) tal cual lo entrega el banco.
    Idempotente: una transaccion ya presente (misma clave o boleta/referencia+monto en ±5 días)
    se concilia si estaba pendiente en ERP o se saltea sin duplicarse.
    Auto-conciliación: solo concilia cuando existe contrapartida real con número y monto exacto en ERP."""
    from api.src.financial import statement_import
    from api.src.financial import pdf_parser

    account = await get_bank_account(db, bank_account_id)
    if not account:
        raise ValueError("Cuenta bancaria no encontrada")

    is_pdf = (filename and filename.lower().endswith(".pdf")) or file_bytes.startswith(b"%PDF")
    saldo_cierre = None
    saldo_ant = None
    if is_pdf:
        parsed_pdf = await asyncio.to_thread(pdf_parser.parse_bank_statement_pdf, file_bytes)
        pdf_cta = re.sub(r'\D', '', parsed_pdf.get("numero_cuenta") or "")
        acc_cta = re.sub(r'\D', '', account.numero_cuenta or "")
        if pdf_cta and acc_cta and pdf_cta not in acc_cta and acc_cta not in pdf_cta:
            raise ValueError(
                f"El extracto PDF corresponde a la cuenta N° {pdf_cta} ({parsed_pdf['banco']}), "
                f"no a esta cuenta ({account.numero_cuenta})."
            )
        transacciones = parsed_pdf["transacciones"]
        sheet_matched = f"PDF Oficial {parsed_pdf['banco']} ({parsed_pdf['tipo_cuenta']} / {parsed_pdf['numero_cuenta']})"
        saldo_ant = parsed_pdf.get("saldo_anterior")
        saldo_cierre = parsed_pdf.get("saldo_cierre")
    else:
        account_tipo = statement_import.account_tipo_normalizado(account.tipo, account.titular, account.numero_cuenta)
        parsed = statement_import.parse_statement(file_bytes, mes, anio, account.banco, account_tipo)
        transacciones = parsed["transacciones"]
        sheet_matched = parsed["sheet_matched"]
        saldo_ant = parsed.get("saldo_anterior")
        saldo_cierre = parsed.get("closing_from_totals")

    if not transacciones:
        return {
            "sheet_matched": sheet_matched,
            "total_detectadas": 0,
            "nuevas": 0,
            "duplicadas": 0,
            "auto_conciliadas": 0,
            "pendientes": 0,
            "saldo_actual": account.saldo_actual,
        }

    # ── Punteo y matching indexado O(1) acotado a ventana temporal ─────────────
    min_date = min(t["fecha"] for t in transacciones)
    max_date = max(t["fecha"] for t in transacciones)
    w_start = min_date - timedelta(days=15)
    w_end = max_date + timedelta(days=15)

    existing = await db.execute(
        select(BankTransaction).where(
            BankTransaction.bank_account_id == account.id,
            BankTransaction.fecha >= w_start,
            BankTransaction.fecha <= w_end
        )
    )
    existing_txs = list(existing.scalars().all())

    from api.src.cheques.models import Cheque

    res_chqs = await db.execute(
        select(Cheque).where(
            Cheque.company_id == account.company_id,
            or_(
                Cheque.estado.in_(["pendiente", "entregado", "en_cartera", "cobrado"]),
                and_(Cheque.fecha_pago >= w_start - timedelta(days=60), Cheque.fecha_pago <= w_end + timedelta(days=30))
            )
        )
    )
    all_chqs = list(res_chqs.scalars().all())

    exact_map, amount_map, tokens_map, chq_by_num_monto, chq_by_num, chq_by_monto = _build_bank_statement_index(existing_txs, all_chqs)

    # ── Cobros AR recientes para detección de cobros mal imputados (otra cuenta o efectivo) ──
    res_ar = await db.execute(
        text("""
            SELECT rp.id, rp.numero_recibo, rp.monto_total, rp.monto_efectivo_recibido, rp.forma_pago, rp.bank_account_id,
                   rp.referencia, rp.referencia_transferencia, rp.fecha, c.razon_social as customer_name,
                   ba.banco as banco_nombre
            FROM receivable_payments rp
            LEFT JOIN customers c ON c.id = rp.customer_id
            LEFT JOIN bank_accounts ba ON ba.id = rp.bank_account_id
            WHERE rp.company_id = :cid
              AND rp.parent_payment_id IS NULL
              AND rp.fecha >= :w_start AND rp.fecha <= :w_end
        """),
        {"cid": account.company_id, "w_start": w_start, "w_end": w_end},
    )
    ar_payments = [dict(r._mapping) for r in res_ar.fetchall()]
    used_ar_ids = set()

    # ── Ventas POS cobradas por transferencia bancaria ────────────────────────
    res_pos = await db.execute(
        text("""
            SELECT sp.id, sp.sale_id, sp.forma_pago, sp.monto, sp.fecha, sp.referencia,
                   s.numero, s.tipo_comprobante
            FROM sale_payments sp
            JOIN sales s ON s.id = sp.sale_id
            WHERE sp.company_id = :cid
              AND sp.fecha >= :w_start AND sp.fecha <= :w_end
              AND (
                  UPPER(sp.forma_pago) LIKE '%TRAN%'
                  OR UPPER(sp.forma_pago) LIKE '%TRANSF%'
                  OR UPPER(sp.forma_pago) LIKE '%BANCO%'
                  OR UPPER(sp.forma_pago) LIKE '%SIPAP%'
              )
        """),
        {"cid": account.company_id, "w_start": w_start, "w_end": w_end},
    )
    pos_sale_payments = [dict(r._mapping) for r in res_pos.fetchall()]
    used_pos_ids = set()

    # ── Facturas de crédito AR pendientes (con o sin retención legal de IVA) ──
    w_start_ar = w_start - timedelta(days=30)
    res_open_ar = await db.execute(
        text("""
            SELECT ar.id, ar.numero_documento, ar.monto_original, ar.saldo_pendiente, ar.fecha_emision,
                   ar.customer_id, c.razon_social as customer_name, c.ruc as customer_ruc
            FROM accounts_receivable ar
            JOIN customers c ON c.id = ar.customer_id
            WHERE ar.company_id = :cid
              AND ar.saldo_pendiente > 0
              AND ar.fecha_emision >= :w_start_ar
        """),
        {"cid": account.company_id, "w_start_ar": w_start_ar},
    )
    open_ar_docs = [dict(r._mapping) for r in res_open_ar.fetchall()]
    used_open_ar_ids = set()

    # ── Pre-agrupación N-a-1 de boletas de depósito fraccionadas (efectivo + cheque 24hs) ──
    slip_to_indices = defaultdict(list)
    for idx, t in enumerate(transacciones):
        if t["tipo"] == "credito":
            toks = set(re.findall(r'\b\d{8}\b', f"{t.get('referencia', '')} {t.get('descripcion', '')}"))
            for tok in toks:
                slip_to_indices[tok].append(idx)

    grouped_indices_map = {}
    for tok, indices in slip_to_indices.items():
        if len(indices) >= 2:
            group_sum = sum(Decimal(str(transacciones[i]["monto"])) for i in indices)
            for tx in existing_txs:
                if tx.tipo == "credito" and tok in f"{tx.referencia or ''} {tx.descripcion or ''}":
                    if abs(Decimal(str(tx.monto)) - group_sum) <= Decimal("100"):
                        for i in indices:
                            grouped_indices_map[i] = (tx, tok, group_sum, len(indices))
                        break

    nuevas = 0
    delta_nuevas = Decimal("0")
    auto_conciliadas = 0
    used_tx_ids = set()
    used_chq_ids = set()

    for idx, t in enumerate(transacciones):
        if idx in grouped_indices_map:
            erp_tx, tok, grp_sum, grp_count = grouped_indices_map[idx]
            used_tx_ids.add(erp_tx.id)
            if not erp_tx.conciliado:
                erp_tx.conciliado = True
                erp_tx.fecha_conciliacion = _now()
                db.add(erp_tx)
                auto_conciliadas += 1
            continue

        res = _match_single_statement_transaction(
            t, exact_map, amount_map, tokens_map, chq_by_num_monto, chq_by_num, chq_by_monto, account.id, used_tx_ids, used_chq_ids
        )

        # Detectar si corresponde a ventas POS cobradas por transferencia o facturas AR pendientes
        if res["status"] == "solo_extracto" and t["tipo"] == "credito":
            t_monto_check = Decimal(str(t["monto"]))
            t_tokens_check = set(re.findall(r'\b\d{6,}\b', f"{t.get('referencia', '')} {t.get('descripcion', '')}"))

            # A. Ventas POS cobradas por transferencia bancaria
            for sp in pos_sale_payments:
                if sp["id"] in used_pos_ids:
                    continue
                sp_monto = Decimal(str(sp["monto"]))
                if abs(sp_monto - t_monto_check) <= Decimal("100"):
                    sp_fecha = sp["fecha"].date() if hasattr(sp["fecha"], "date") else sp["fecha"]
                    sp_tokens = set(re.findall(r'\b\d{6,}\b', str(sp.get("referencia") or "")))
                    token_match = bool(t_tokens_check & sp_tokens)
                    date_close = abs((sp_fecha - t["fecha"]).days) <= 7
                    if token_match or date_close:
                        used_pos_ids.add(sp["id"])
                        res["status"] = "conciliable"
                        res["match_tipo"] = "ventas_pos"
                        doc_num = sp.get("numero") or "Caja"
                        res["match_detalle"] = f"Venta POS Ticket/Fac #{doc_num} (₲ {int(sp_monto):,})"
                        res["pos_payment_id"] = str(sp["id"])
                        res["target"] = sp
                        break

            # B. Facturas Crédito AR pendientes (nominal o neto de retención IVA 70%/30%)
            if res["status"] == "solo_extracto":
                for ar in open_ar_docs:
                    if ar["id"] in used_open_ar_ids:
                        continue
                    m_orig = Decimal(str(ar["monto_original"]))
                    neto_70 = (m_orig - (m_orig / Decimal("11") * Decimal("0.70"))).quantize(Decimal("1"))
                    neto_30 = (m_orig - (m_orig / Decimal("11") * Decimal("0.30"))).quantize(Decimal("1"))

                    match_ret = None
                    if abs(m_orig - t_monto_check) <= Decimal("100"):
                        match_ret = "exacto"
                    elif abs(neto_70 - t_monto_check) <= Decimal("100"):
                        match_ret = "retencion_70"
                    elif abs(neto_30 - t_monto_check) <= Decimal("100"):
                        match_ret = "retencion_30"

                    if match_ret:
                        ar_fecha = ar["fecha_emision"].date() if hasattr(ar["fecha_emision"], "date") else ar["fecha_emision"]
                        date_close = abs((ar_fecha - t["fecha"]).days) <= 25
                        ar_tokens = set(re.findall(r'\b\d{5,}\b', str(ar.get("numero_documento") or "")))
                        doc_match = bool(t_tokens_check & ar_tokens)
                        cust_match = (ar["customer_name"] or "").upper() in (t.get("descripcion") or "").upper()
                        if date_close or doc_match or cust_match:
                            used_open_ar_ids.add(ar["id"])
                            res["status"] = "conciliable"
                            res["match_tipo"] = "cobro_factura_credito"
                            ret_str = " (Neto Ret. IVA 70%)" if match_ret == "retencion_70" else (" (Neto Ret. IVA 30%)" if match_ret == "retencion_30" else "")
                            res["match_detalle"] = f"Factura #{ar['numero_documento']} ({ar['customer_name']}){ret_str}"
                            res["open_ar_id"] = str(ar["id"])
                            res["match_retencion"] = match_ret
                            res["target"] = ar
                            break

        st = res["status"]
        key = res["key"]
        t_monto = res["t_monto"]
        ref_val = res["ref_val"]
        desc_val = res["desc_val"]

        # 0. Ya presente en el ERP
        if st == "ya_importado":
            matched_existing = res["target"]
            changed = False
            if not matched_existing.conciliado:
                matched_existing.conciliado = True
                matched_existing.fecha_conciliacion = _now()
                auto_conciliadas += 1
                changed = True
            if matched_existing.fecha and t.get("fecha") and matched_existing.fecha > t["fecha"]:
                matched_existing.fecha = t["fecha"]
                changed = True
            if changed:
                db.add(matched_existing)
            continue

        # 1. Conciliables con contrapartida ERP
        if st == "conciliable":
            match_tipo = res["match_tipo"]
            target = res["target"]

            if isinstance(target, BankTransaction):
                changed = False
                if not target.conciliado:
                    target.conciliado = True
                    target.fecha_conciliacion = _now()
                    auto_conciliadas += 1
                    changed = True
                if target.fecha and t.get("fecha") and target.fecha > t["fecha"]:
                    target.fecha = t["fecha"]
                    changed = True
                if changed:
                    db.add(target)
                continue

            elif match_tipo == "ventas_pos" and isinstance(target, dict):
                doc_num = target.get("numero") or "Caja"
                desc_enriquecida = f"Recaudación POS Transferencia - Ticket/Fac #{doc_num}"
                bt = BankTransaction(
                    company_id=uuid.UUID(company_id),
                    bank_account_id=account.id,
                    fecha=t["fecha"],
                    tipo="credito",
                    monto=t_monto,
                    moneda=account.moneda,
                    descripcion=desc_enriquecida,
                    referencia=ref_val or target.get("referencia"),
                    categoria="transferencia_recibida",
                    conciliado=True,
                    fecha_conciliacion=_now(),
                )
                db.add(bt)
                auto_conciliadas += 1
                nuevas += 1
                exact_map[key] = bt
                amount_map[("credito", t_monto)].append(bt)
                continue

            elif match_tipo == "cobro_factura_credito" and isinstance(target, dict):
                doc_num = target.get("numero_documento") or "S/N"
                cli_name = target.get("customer_name") or "Cliente"
                ret_info = " (Neto Ret. IVA 70%)" if res.get("match_retencion") == "retencion_70" else ""
                desc_enriquecida = f"Cobro Factura #{doc_num} - {cli_name}{ret_info}"
                bt = BankTransaction(
                    company_id=uuid.UUID(company_id),
                    bank_account_id=account.id,
                    fecha=t["fecha"],
                    tipo="credito",
                    monto=t_monto,
                    moneda=account.moneda,
                    descripcion=desc_enriquecida,
                    referencia=ref_val,
                    categoria="cobranzas",
                    conciliado=True,
                    fecha_conciliacion=_now(),
                )
                db.add(bt)
                auto_conciliadas += 1
                nuevas += 1
                exact_map[key] = bt
                amount_map[("credito", t_monto)].append(bt)
                continue

            elif match_tipo == "cheque":
                found_chq = target
                nro = res.get("nro_cheque") or found_chq.numero

                # Buscar si existía ya un débito registrado para este cheque
                cands = amount_map.get(("debito", t_monto), [])
                existing_chq_tx = next((
                    tx for tx in cands
                    if (tx.cheque_id == found_chq.id or (nro and nro in (tx.referencia or "")))
                ), None)

                if existing_chq_tx:
                    if not existing_chq_tx.conciliado:
                        existing_chq_tx.conciliado = True
                        existing_chq_tx.fecha_conciliacion = _now()
                        if not existing_chq_tx.cheque_id:
                            existing_chq_tx.cheque_id = found_chq.id
                        db.add(existing_chq_tx)
                    found_chq.estado = "cobrado"
                    found_chq.fecha_cobro = t["fecha"]
                    db.add(found_chq)
                    auto_conciliadas += 1
                    continue

                # Insertar débito nuevo conciliado contra el cheque del ERP
                desc_enriquecida = f"PAGO A {found_chq.beneficiario} (Clearing Cheque #{found_chq.numero})" if found_chq.beneficiario else f"PAGO CHEQUE #{found_chq.numero}"
                bt = BankTransaction(
                    company_id=uuid.UUID(company_id),
                    bank_account_id=account.id,
                    fecha=t["fecha"],
                    tipo=t["tipo"],
                    monto=t_monto,
                    moneda=account.moneda,
                    descripcion=desc_enriquecida,
                    referencia=ref_val or f"CHQ #{found_chq.numero}",
                    categoria="pago_proveedor",
                    cheque_id=found_chq.id,
                    conciliado=True,
                    fecha_conciliacion=_now(),
                )
                db.add(bt)
                found_chq.estado = "cobrado"
                found_chq.fecha_cobro = t["fecha"]
                db.add(found_chq)
                auto_conciliadas += 1
                nuevas += 1
                exact_map[key] = bt
                amount_map[("debito", t_monto)].append(bt)
                continue

        # 2. Sin contrapartida: se registra como Pendiente de Conciliación
        bt = BankTransaction(
            company_id=uuid.UUID(company_id),
            bank_account_id=account.id,
            fecha=t["fecha"],
            tipo=t["tipo"],
            monto=t_monto,
            moneda=account.moneda,
            descripcion=desc_val,
            referencia=ref_val or None,
            categoria="pendiente_conciliacion",
            conciliado=False,
        )
        db.add(bt)
        exact_map[key] = bt
        amount_map[(t["tipo"], t_monto)].append(bt)
        nuevas += 1
        delta_nuevas += t_monto if t["tipo"] == "credito" else -t_monto

    if nuevas > 0 or auto_conciliadas > 0:
        account.saldo_verificado_manualmente = False
        account.saldo_verificado_at = None
        account.saldo_verificado_por = None
        db.add(account)

    await db.flush()

    # ── ANCLAJE DEL SALDO AL EXTRACTO OFICIAL CERTIFICADO ───────────────────
    if saldo_cierre is not None and len(transacciones) > 0:
        fecha_corte = max(t["fecha"] for t in transacciones)
        post_res = await db.execute(
            select(
                func.coalesce(func.sum(case((BankTransaction.tipo == 'credito', BankTransaction.monto), else_=Decimal('0'))), Decimal('0')).label("creditos_post"),
                func.coalesce(func.sum(case((BankTransaction.tipo == 'debito', BankTransaction.monto), else_=Decimal('0'))), Decimal('0')).label("debitos_post"),
            ).where(
                BankTransaction.bank_account_id == account.id,
                BankTransaction.fecha > fecha_corte,
                BankTransaction.fecha <= _today(),
            )
        )
        post_row = post_res.fetchone()
        account.saldo_actual = Decimal(str(saldo_cierre)) + post_row.creditos_post - post_row.debitos_post
        account.saldo_verificado_manualmente = True
        account.saldo_verificado_at = datetime.now(timezone.utc)
    else:
        # Aplica el impacto directo de las nuevas transacciones sin recalcular toda la historia
        account.saldo_actual = (account.saldo_actual or Decimal("0")) + delta_nuevas

    db.add(account)
    await db.flush()

    return {
        "sheet_matched": sheet_matched,
        "total_detectadas": len(transacciones),
        "nuevas": nuevas,
        "duplicadas": len(transacciones) - nuevas,
        "auto_conciliadas": auto_conciliadas,
        "pendientes": max(0, nuevas - auto_conciliadas),
        "saldo_actual": account.saldo_actual,
    }


async def suggest_reconciliation_matches(db: AsyncSession, company_id: str, transaction_id: str) -> list[dict]:
    """Sugiere candidatos reales para conciliar una transaccion bancaria:
    cheques y facturas de proveedor con monto igual (o muy cercano) y fecha
    cercana. No concilia nada solo -- el usuario confirma cual es el match real."""
    from api.src.cheques.models import Cheque

    tx_result = await db.execute(select(BankTransaction).where(BankTransaction.id == uuid.UUID(transaction_id)))
    tx = tx_result.scalar_one_or_none()
    if not tx:
        return []

    cid = uuid.UUID(company_id)
    monto_abs = abs(tx.monto)
    tolerancia = monto_abs * Decimal("0.01")  # 1% de margen por comisiones/redondeo
    ventana_dias = timedelta(days=10)

    sugerencias = []

    if tx.tipo == "debito":
        from api.src.financial.pdf_parser import _extract_nro_cheque
        nro_detectado = _extract_nro_cheque(tx.descripcion or "", tx.referencia or "")
        
        # 1. Búsqueda prioritaria por número de cheque si fue extraído de la descripción/referencia
        if nro_detectado:
            chq_exact = await db.execute(
                select(Cheque).where(
                    Cheque.company_id == cid,
                    Cheque.estado.in_(["pendiente", "entregado"]),
                    Cheque.numero.ilike(f"%{nro_detectado}%")
                )
            )
            for c in chq_exact.scalars().all():
                dias = abs((tx.fecha - (c.fecha_pago or c.fecha_emision)).days) if (c.fecha_pago or c.fecha_emision) else 0
                diff_monto = abs(Decimal(str(c.monto)) - monto_abs)
                mismo_monto = diff_monto <= (monto_abs * Decimal("0.005"))
                misma_cuenta = (c.bank_account_id == tx.bank_account_id) if (c.bank_account_id and tx.bank_account_id) else True
                
                # Nivel Verde = coincidencia por número exacto + monto idéntico
                confidence = "verde" if (mismo_monto and misma_cuenta) else "amarillo"
                
                sugerencias.append({
                    "tipo": "cheque", "id": str(c.id),
                    "descripcion": f"Cheque N° {c.numero} — {c.beneficiario} (Match N° {nro_detectado})",
                    "monto": float(c.monto), "fecha": c.fecha_pago.isoformat() if c.fecha_pago else None,
                    "diferencia_dias": dias,
                    "confidence": confidence,
                    "match_nro": True
                })

        # 2. Búsqueda por monto similar en cheques pendientes/entregados
        chq_result = await db.execute(
            select(Cheque).where(
                Cheque.company_id == cid,
                Cheque.estado.in_(["pendiente", "entregado"]),
                Cheque.monto >= monto_abs - tolerancia,
                Cheque.monto <= monto_abs + tolerancia,
            )
        )
        for c in chq_result.scalars().all():
            if any(s["id"] == str(c.id) for s in sugerencias):
                continue
            ref_date = c.fecha_pago or c.fecha_emision
            if ref_date and abs((tx.fecha - ref_date).days) <= ventana_dias.days:
                dias = abs((tx.fecha - ref_date).days)
                conf = _match_confidence(monto_abs, Decimal(str(c.monto)), dias)
                sugerencias.append({
                    "tipo": "cheque", "id": str(c.id),
                    "descripcion": f"Cheque N° {c.numero} — {c.beneficiario}",
                    "monto": float(c.monto), "fecha": c.fecha_pago.isoformat() if c.fecha_pago else None,
                    "diferencia_dias": dias,
                    "confidence": "verde" if conf == "alta" else "amarillo",
                    "match_nro": False
                })

        # 3. Búsqueda en facturas de proveedor
        inv_result = await db.execute(
            select(SupplierInvoice).where(
                SupplierInvoice.company_id == cid,
                SupplierInvoice.estado.in_(["pendiente", "aprobada", "parcial"]),
                SupplierInvoice.saldo_pendiente >= monto_abs - tolerancia,
                SupplierInvoice.saldo_pendiente <= monto_abs + tolerancia,
            )
        )
        for inv in inv_result.scalars().all():
            if abs((tx.fecha - inv.fecha_vencimiento).days) <= ventana_dias.days:
                dias = abs((tx.fecha - inv.fecha_vencimiento).days)
                conf = _match_confidence(monto_abs, Decimal(str(inv.saldo_pendiente)), dias)
                sugerencias.append({
                    "tipo": "invoice", "id": str(inv.id),
                    "descripcion": f"Factura {inv.numero_factura}",
                    "monto": float(inv.saldo_pendiente), "fecha": inv.fecha_vencimiento.isoformat(),
                    "diferencia_dias": dias,
                    "confidence": "verde" if conf == "alta" else "amarillo",
                    "match_nro": False
                })

    elif tx.tipo == "credito":
        from api.src.caja.models import VaultEntry
        ve_result = await db.execute(
            select(VaultEntry).where(
                VaultEntry.company_id == cid,
                VaultEntry.estado == "en_boveda",
                VaultEntry.monto_pyg >= monto_abs - tolerancia,
                VaultEntry.monto_pyg <= monto_abs + tolerancia,
            )
        )
        for ve in ve_result.scalars().all():
            ve_fecha = ve.created_at.date() if ve.created_at else None
            dias = abs((tx.fecha - ve_fecha).days) if ve_fecha else 0
            if dias <= ventana_dias.days:
                diff_monto = abs(Decimal(str(ve.monto_pyg)) - monto_abs)
                mismo_monto = diff_monto <= (monto_abs * Decimal("0.001"))
                conf = "verde" if (mismo_monto and dias <= 3) else "amarillo"
                sugerencias.append({
                    "tipo": "vault_entry",
                    "id": str(ve.id),
                    "descripcion": f"Depósito Bóveda / Recaudación ({ve.origen})",
                    "monto": float(ve.monto_pyg),
                    "fecha": ve_fecha.isoformat() if ve_fecha else None,
                    "diferencia_dias": dias,
                    "confidence": conf,
                    "match_nro": False,
                })

        # Búsqueda de Cobros AR (receivable_payments) candidatos para conciliar
        t_tokens = set(re.findall(r'\b\d{6,}\b', f"{tx.referencia or ''} {tx.descripcion or ''}"))
        rp_res = await db.execute(
            text("""
                SELECT rp.id, rp.numero_recibo, rp.monto_total, rp.forma_pago, rp.fecha,
                       rp.referencia, rp.referencia_transferencia, rp.bank_account_id,
                       COALESCE(c.razon_social, c.nombre_fantasia, 'Cliente') as cliente,
                       ba.banco as banco_actual, ba.numero_cuenta as cuenta_actual
                FROM receivable_payments rp
                LEFT JOIN customers c ON c.id = rp.customer_id
                LEFT JOIN bank_accounts ba ON ba.id = rp.bank_account_id
                WHERE rp.company_id = :cid
                  AND rp.parent_payment_id IS NULL
                  AND rp.monto_total >= :m_min AND rp.monto_total <= :m_max
                ORDER BY rp.fecha DESC LIMIT 15
            """),
            {
                "cid": cid,
                "m_min": float(monto_abs - tolerancia),
                "m_max": float(monto_abs + tolerancia),
            },
        )
        for r_row in rp_res.mappings().all():
            r_id = str(r_row["id"])
            r_num = r_row["numero_recibo"]
            r_monto = Decimal(str(r_row["monto_total"]))
            r_fecha = r_row["fecha"]
            r_ref = str(r_row["referencia_transferencia"] or r_row["referencia"] or "")
            r_bank_id = str(r_row["bank_account_id"]) if r_row["bank_account_id"] else None
            misma_cuenta = (r_bank_id == str(tx.bank_account_id))

            dias = abs((tx.fecha - r_fecha).days) if r_fecha else 0
            diff_monto = abs(r_monto - monto_abs)
            mismo_monto = diff_monto <= (monto_abs * Decimal("0.001"))
            match_voucher = bool(t_tokens and any(tok in r_ref for tok in t_tokens))

            if match_voucher or (mismo_monto and dias <= 7):
                confidence = "verde" if (match_voucher or (mismo_monto and dias <= 2)) else "amarillo"

                if misma_cuenta:
                    desc_sug = f"Cobro AR Recibo #{r_num} — {r_row['cliente']}"
                elif r_bank_id:
                    desc_sug = f"Cobro AR Recibo #{r_num} — {r_row['cliente']} (En {r_row['banco_actual']} Cta {r_row['cuenta_actual']} - Reasignar y conciliar)"
                else:
                    desc_sug = f"Cobro AR Recibo #{r_num} — {r_row['cliente']} (En Efectivo/Bóveda - Rectificar a banco y conciliar)"

                if r_ref:
                    desc_sug += f" [Voucher {r_ref}]"

                sugerencias.append({
                    "tipo": "receivable_payment",
                    "id": r_id,
                    "descripcion": desc_sug,
                    "monto": float(r_monto),
                    "fecha": r_fecha.isoformat() if r_fecha else None,
                    "diferencia_dias": dias,
                    "confidence": confidence,
                    "match_nro": match_voucher,
                })

    # Ordenar: nivel verde primero, luego los que coinciden por número, luego por diferencia de días
    sugerencias.sort(key=lambda s: (0 if s["confidence"] == "verde" else 1, 0 if s.get("match_nro") else 1, s["diferencia_dias"]))
    return sugerencias[:10]


def _match_confidence(monto_transaccion: Decimal, monto_candidato: Decimal, diferencia_dias: int) -> str:
    """Alta confianza = mismo monto (dentro de 0.1%) y fecha muy cercana."""
    if monto_transaccion == 0:
        return "baja"
    diff_pct = abs(monto_candidato - monto_transaccion) / monto_transaccion
    return "alta" if diff_pct <= Decimal("0.001") and diferencia_dias <= 2 else "baja"


async def list_bank_transactions(
    db: AsyncSession, company_id: str,
    bank_account_id: str | None = None,
    conciliado: bool | None = None,
    desde: date | None = None, hasta: date | None = None,
    categoria: str | None = None,
    limit: int = 100, offset: int = 0,
) -> list[BankTransaction]:
    query = select(BankTransaction).where(BankTransaction.company_id == uuid.UUID(company_id))
    if bank_account_id:
        query = query.where(BankTransaction.bank_account_id == uuid.UUID(bank_account_id))
    if conciliado is not None:
        query = query.where(BankTransaction.conciliado == conciliado)
    if desde:
        query = query.where(BankTransaction.fecha >= desde)
    if hasta:
        query = query.where(BankTransaction.fecha <= hasta)
    if categoria:
        if "," in categoria:
            cats = [c.strip() for c in categoria.split(",") if c.strip()]
            query = query.where(BankTransaction.categoria.in_(cats))
        elif categoria == "deposito_caja":
            query = query.where(BankTransaction.categoria.in_(["deposito_caja", "deposito_recaudacion_caja", "deposito_efectivo"]))
        else:
            query = query.where(BankTransaction.categoria == categoria)
    query = query.order_by(BankTransaction.fecha.desc()).offset(offset).limit(limit)
    result = await db.execute(query)
    return list(result.scalars().all())


async def reconcile_transaction(
    db: AsyncSession, transaction_id: str,
    matched_type: str, matched_id: str | None,
    user_id: str | None = None, user_nombre: str | None = None,
) -> BankTransaction | None:
    """Concilia una transaccion bancaria real contra su contraparte real:
    'invoice' (factura de proveedor), 'cheque' (cierra el ciclo real del
    cheque -- si el banco lo debito, es porque se cobro de verdad, y el
    cheque pasa a 'cobrado' automaticamente), o 'manual' (sin contraparte
    del sistema, ej. comision bancaria)."""
    result = await db.execute(select(BankTransaction).where(BankTransaction.id == uuid.UUID(transaction_id)))
    bt = result.scalar_one_or_none()
    if not bt:
        return None

    bt.conciliado = True
    bt.fecha_conciliacion = _now()

    if matched_type == "invoice" and matched_id:
        bt.invoice_id = uuid.UUID(matched_id)
    elif matched_type == "cheque" and matched_id:
        bt.cheque_id = uuid.UUID(matched_id)
        from api.src.cheques import service as cheques_service
        try:
            await cheques_service.update_estado(db, matched_id, "cobrado", "Conciliado con extracto bancario", user_id, user_nombre)
        except ValueError:
            pass  # ya estaba cobrado o en un estado que no admite la transicion -- no bloquea la conciliacion bancaria
    elif matched_type == "vault_entry" and matched_id:
        from api.src.caja.models import VaultEntry
        ve_res = await db.execute(select(VaultEntry).where(VaultEntry.id == uuid.UUID(matched_id)))
        ve = ve_res.scalar_one_or_none()
        if ve:
            # Si la transacción bancaria es en PYG y la entrada de bóveda contenía divisas (BRL o USD),
            # salvaguardar la divisa en una nueva entrada para que no se pierda de bóveda.
            if (ve.monto_brl and ve.monto_brl > 0) or (ve.monto_usd and ve.monto_usd > 0):
                db.add(VaultEntry(
                    company_id=ve.company_id,
                    branch_id=ve.branch_id,
                    origen=ve.origen,
                    handoff_id=ve.handoff_id,
                    monto_pyg=Decimal("0"),
                    monto_usd=ve.monto_usd or Decimal("0"),
                    monto_brl=ve.monto_brl or Decimal("0"),
                    estado="en_boveda",
                    registrado_por=ve.registrado_por,
                    observaciones=f"Remanente divisa en bóveda tras conciliación bancaria PYG (Ref: {ve.id})",
                ))
                ve.monto_brl = Decimal("0")
                ve.monto_usd = Decimal("0")
            ve.estado = "depositado"
            ve.bank_transaction_id = bt.id
            ve.fecha_deposito = bt.fecha_conciliacion or _now()
        bt.categoria = "deposito_caja"
    elif matched_type == "receivable_payment" and matched_id:
        from api.src.accounts_receivable.service import rectify_receivable_payment
        await rectify_receivable_payment(
            db=db,
            company_id=str(bt.company_id),
            payment_id=matched_id,
            nueva_forma_pago="transferencia",
            nuevo_bank_account_id=str(bt.bank_account_id),
            nueva_referencia=bt.referencia,
            motivo=f"Conciliación bancaria directa con extracto (Tx {bt.id})",
            user_id=user_id,
            existing_bt_target_id=str(bt.id),
        )
        bt.categoria = "cobranzas"

    await db.flush()
    await db.refresh(bt)
    return bt


async def bulk_reconcile(
    db: AsyncSession, matches: list[dict],
    user_id: str | None = None, user_nombre: str | None = None,
) -> dict:
    """Concilia varias transacciones de una sola vez -- pensado para
    aceptar en lote las sugerencias de alta confianza que ya eligio el
    usuario en la pantalla, no para conciliar a ciegas."""
    ok, fallidas = 0, []
    for m in matches:
        bt = await reconcile_transaction(
            db, m["transaction_id"], m["matched_type"], m.get("matched_id"), user_id, user_nombre,
        )
        if bt:
            ok += 1
        else:
            fallidas.append(m["transaction_id"])
    return {"conciliadas": ok, "fallidas": fallidas}


async def unreconcile_transaction(db: AsyncSession, transaction_id: str) -> BankTransaction | None:
    """Revierte una conciliacion -- no borra el vinculo (queda como registro),
    solo la vuelve a marcar pendiente para poder corregir un error."""
    result = await db.execute(select(BankTransaction).where(BankTransaction.id == uuid.UUID(transaction_id)))
    bt = result.scalar_one_or_none()
    if not bt:
        return None
    # Si estaba vinculado a entradas de bóveda, devolverlas a estado 'en_boveda'
    from api.src.caja.models import VaultEntry
    ve_res = await db.execute(select(VaultEntry).where(VaultEntry.bank_transaction_id == bt.id))
    for ve in ve_res.scalars().all():
        ve.estado = "en_boveda"
        ve.bank_transaction_id = None
        ve.fecha_deposito = None
    bt.conciliado = False
    bt.fecha_conciliacion = None
    bt.categoria = "pendiente_conciliacion"
    await db.flush()
    await db.refresh(bt)
    return bt


async def get_bank_dashboard(db: AsyncSession, company_id: str) -> dict:
    cid = uuid.UUID(company_id)
    accounts_result = await db.execute(
        select(BankAccount).where(BankAccount.company_id == cid, BankAccount.activo == True)
    )
    accounts = list(accounts_result.scalars().all())
    # Antes se sumaba saldo_actual de TODAS las cuentas sin filtrar moneda
    # (ej. 5 cuentas PYG + 1 BRL sumadas como si fueran la misma unidad),
    # mostrado como "Saldo Total" en Gs. Se probó convertir la cuenta BRL
    # con la tasa real (mismo motor que get_cash_position), pero el saldo
    # BRL actual (-R$ 210.592) multiplicado por la tasa mueve el total en
    # ~Gs. 237M -- una cifra que huele a problema de calidad de datos en
    # esa cuenta, no algo para mezclar silenciosamente en el KPI principal.
    # Se deja "Saldo Total" solo en PYG (igual que ya hace BovedaPage) y el
    # resto de monedas se informa aparte, sin convertir, para que quede
    # visible en vez de oculto dentro de un numero agregado.
    total_balance = Decimal("0")
    saldo_otras_monedas: dict[str, Decimal] = {}
    for a in accounts:
        saldo = a.saldo_actual or Decimal("0")
        if a.moneda == "PYG":
            total_balance += saldo
        else:
            saldo_otras_monedas[a.moneda] = saldo_otras_monedas.get(a.moneda, Decimal("0")) + saldo

    tx_result = await db.execute(
        select(BankTransaction).where(BankTransaction.company_id == cid)
    )
    transactions = list(tx_result.scalars().all())
    total_tx = len(transactions)
    conciliadas = sum(1 for t in transactions if t.conciliado)
    pendientes = total_tx - conciliadas

    conciliadas_por_cuenta: dict[uuid.UUID, int] = {}
    pendientes_por_cuenta: dict[uuid.UUID, int] = {}
    conc_neto_por_cuenta: dict[uuid.UUID, Decimal] = {}
    pend_neto_por_cuenta: dict[uuid.UUID, Decimal] = {}
    for t in transactions:
        d = conciliadas_por_cuenta if t.conciliado else pendientes_por_cuenta
        d[t.bank_account_id] = d.get(t.bank_account_id, 0) + 1
        signed = (t.monto or Decimal("0")) if t.tipo == "credito" else -(t.monto or Decimal("0"))
        if t.conciliado:
            conc_neto_por_cuenta[t.bank_account_id] = conc_neto_por_cuenta.get(t.bank_account_id, Decimal("0")) + signed
        else:
            pend_neto_por_cuenta[t.bank_account_id] = pend_neto_por_cuenta.get(t.bank_account_id, Decimal("0")) + signed

    # chequeo liviano de saldo bajo en cada carga del dashboard -- no hace
    # falta un cron aparte, son pocas cuentas y no duplica si ya hay una
    # recomendacion pendiente para la misma cuenta.
    await check_saldo_bajo_alerts(db, company_id)

    return {
        "total_accounts": len(accounts),
        "saldo_total": total_balance,
        "saldo_otras_monedas": {m: v for m, v in saldo_otras_monedas.items()},
        "accounts": [
            {
                "id": str(a.id), "banco": a.banco, "tipo": a.tipo, "moneda": a.moneda, "saldo_actual": a.saldo_actual,
                "saldo_conciliado": a.saldo_actual or Decimal("0"),
                "saldo_pendiente_neto": pend_neto_por_cuenta.get(a.id, Decimal("0")),
                "conciliadas": conciliadas_por_cuenta.get(a.id, 0),
                "pendientes": pendientes_por_cuenta.get(a.id, 0),
            }
            for a in accounts
        ],
        "total_transactions": total_tx,
        "conciliadas": conciliadas,
        "pendientes": pendientes,
    }


async def get_cash_position(db: AsyncSession, company_id: str) -> dict:
    """Posicion de caja consolidada -- suma los saldos de todas las cuentas
    activas convertidos a PYG (unica conversion real que hace falta hoy: la
    cuenta en BRL, via la tasa del BCP ya sincronizada). No hace revaluacion
    contable ni cobertura cambiaria -- solo da un numero consolidado real
    para el dashboard."""
    from api.src.currency import service as currency_service

    cid = uuid.UUID(company_id)
    accounts_result = await db.execute(
        select(BankAccount).where(BankAccount.company_id == cid, BankAccount.activo == True)
    )
    accounts = list(accounts_result.scalars().all())

    # Consultar fondos en tránsito (tarjetas/POS no conciliadas y cheques emitidos pendientes)
    from api.src.cheques.models import Cheque

    tarjetas_q = await db.execute(
        select(
            BankTransaction.bank_account_id,
            func.coalesce(func.sum(BankTransaction.monto), Decimal("0")),
        )
        .where(
            BankTransaction.company_id == cid,
            BankTransaction.categoria == "ventas_pos",
            BankTransaction.conciliado == False,
        )
        .group_by(BankTransaction.bank_account_id)
    )
    tarjetas_por_cuenta = {r[0]: Decimal(str(r[1] or 0)) for r in tarjetas_q.all()}

    cheques_q = await db.execute(
        select(
            Cheque.bank_account_id,
            func.coalesce(func.sum(Cheque.monto), Decimal("0")),
        )
        .where(
            Cheque.company_id == cid,
            Cheque.estado.in_(["pendiente", "entregado"]),
        )
        .group_by(Cheque.bank_account_id)
    )
    cheques_por_cuenta = {r[0]: Decimal(str(r[1] or 0)) for r in cheques_q.all()}

    por_moneda: dict[str, Decimal] = {}
    total_pyg = Decimal("0")
    total_tarjetas_transito = Decimal("0")
    total_cheques_transito = Decimal("0")
    cuentas = []
    for a in accounts:
        saldo = a.saldo_actual or Decimal("0")
        tarjetas_transito = tarjetas_por_cuenta.get(a.id, Decimal("0"))
        cheques_transito = cheques_por_cuenta.get(a.id, Decimal("0"))
        total_tarjetas_transito += tarjetas_transito
        total_cheques_transito += cheques_transito

        por_moneda[a.moneda] = por_moneda.get(a.moneda, Decimal("0")) + saldo
        if a.moneda == "PYG":
            equivalente_pyg = saldo
        else:
            rate = await currency_service.get_exchange_rate(db, company_id, a.moneda)
            tasa = Decimal(str(rate.tasa_compra)) if rate and rate.tasa_compra else None
            equivalente_pyg = (saldo * tasa) if tasa else None
        if equivalente_pyg is not None:
            total_pyg += equivalente_pyg

        saldo_proy = saldo + tarjetas_transito - cheques_transito

        cuentas.append({
            "id": str(a.id), "banco": a.banco, "tipo": a.tipo, "moneda": a.moneda,
            "numero_cuenta": a.numero_cuenta,
            "saldo_actual": saldo, "equivalente_pyg": equivalente_pyg,
            "tarjetas_en_transito": tarjetas_transito,
            "cheques_en_transito": cheques_transito,
            "saldo_proyectado": saldo_proy,
        })

    # tendencia: saldo diario consolidado de las cuentas en PYG (simplificacion
    # documentada -- no reconstruye la tasa de cambio historica dia a dia para
    # la cuenta en BRL, solo consolida el movimiento de las cuentas en guaranies)
    pyg_account_ids = [a.id for a in accounts if a.moneda == "PYG"]
    tendencia = []
    if pyg_account_ids:
        mov_result = await db.execute(
            select(
                BankTransaction.fecha,
                func.sum(case((BankTransaction.tipo == "credito", BankTransaction.monto), else_=-BankTransaction.monto)),
            )
            .where(BankTransaction.bank_account_id.in_(pyg_account_ids))
            .group_by(BankTransaction.fecha)
            .order_by(BankTransaction.fecha)
        )
        movimientos = mov_result.all()
        ultimos_movs = list(movimientos)[-90:]
        neto_periodo = sum((Decimal(str(neto or 0)) for _, neto in ultimos_movs), Decimal("0"))
        saldo_corriente = total_pyg - neto_periodo
        for fecha, neto in ultimos_movs:
            saldo_corriente += Decimal(str(neto or 0))
            tendencia.append({"fecha": fecha.isoformat(), "saldo": saldo_corriente})

    return {
        "total_pyg_equivalente": total_pyg,
        "total_tarjetas_transito": total_tarjetas_transito,
        "total_cheques_transito": total_cheques_transito,
        "saldo_proyectado_total": total_pyg + total_tarjetas_transito - total_cheques_transito,
        "por_moneda": {k: v for k, v in por_moneda.items()},
        "cuentas": cuentas,
        "tendencia": tendencia,
    }


async def get_cheques_en_transito(
    db: AsyncSession,
    company_id: uuid.UUID | str,
    bank_account_id: uuid.UUID | str | None = None,
    hasta: date | None = None,
) -> list[Any]:
    """Partidas en tránsito canónicas: Cheques emitidos pendientes de cobro cuya fecha de pago/vencimiento
    ya operó o está dentro del período de corte (no diferidos a meses futuros)."""
    from api.src.cheques.models import Cheque

    cid = company_id if isinstance(company_id, uuid.UUID) else uuid.UUID(str(company_id))
    query = select(Cheque).where(
        Cheque.company_id == cid,
        Cheque.estado.in_(["pendiente", "entregado"]),
    )
    if bank_account_id:
        bid = bank_account_id if isinstance(bank_account_id, uuid.UUID) else uuid.UUID(str(bank_account_id))
        query = query.where(Cheque.bank_account_id == bid)
    if hasta:
        query = query.where(
            case(
                (Cheque.fecha_pago.isnot(None), Cheque.fecha_pago <= hasta),
                else_=(Cheque.fecha_emision <= hasta),
            )
        )
    chq_res = await db.execute(query.order_by(Cheque.fecha_pago.asc().nulls_last()))
    return list(chq_res.scalars().all())


async def get_outstanding_items(
    db: AsyncSession,
    company_id: str,
    bank_account_id: str | None = None,
    hasta: date | None = None,
) -> dict:
    """Pendientes de conciliar visibles en un solo lugar: cheques emitidos
    aun no cobrados por el banco, y depositos de caja registrados en el
    sistema que todavia no aparecen conciliados contra un movimiento
    bancario real."""
    cid = uuid.UUID(company_id)

    cheques_result = await get_cheques_en_transito(db, cid, bank_account_id, hasta)
    cheques_pendientes = [
        {
            "id": str(c.id), "numero": c.numero, "beneficiario": c.beneficiario,
            "monto": c.monto, "fecha_pago": c.fecha_pago.isoformat() if c.fecha_pago else None,
            "estado": c.estado,
        }
        for c in cheques_result
    ]

    depositos_q = select(BankTransaction).where(
        BankTransaction.company_id == cid,
        BankTransaction.categoria == "deposito_caja",
        BankTransaction.conciliado == False,
    )
    if bank_account_id:
        depositos_q = depositos_q.where(BankTransaction.bank_account_id == uuid.UUID(bank_account_id))
    if hasta:
        depositos_q = depositos_q.where(BankTransaction.fecha <= hasta)

    depositos_result = await db.execute(depositos_q.order_by(BankTransaction.fecha.desc()))
    depositos_sin_conciliar = [
        {
            "id": str(t.id), "bank_account_id": str(t.bank_account_id), "fecha": t.fecha.isoformat(),
            "monto": t.monto, "descripcion": t.descripcion,
        }
        for t in depositos_result.scalars().all()
    ]

    tarjetas_q = select(BankTransaction).where(
        BankTransaction.company_id == cid,
        BankTransaction.categoria == "ventas_pos",
        BankTransaction.conciliado == False,
    )
    if bank_account_id:
        tarjetas_q = tarjetas_q.where(BankTransaction.bank_account_id == uuid.UUID(bank_account_id))
    if hasta:
        tarjetas_q = tarjetas_q.where(BankTransaction.fecha <= hasta)

    tarjetas_result = await db.execute(tarjetas_q.order_by(BankTransaction.fecha.desc()).limit(100))
    tarjetas_sin_conciliar = [
        {
            "id": str(t.id), "bank_account_id": str(t.bank_account_id), "fecha": t.fecha.isoformat(),
            "monto": t.monto, "descripcion": t.descripcion, "contraparte": t.contraparte,
        }
        for t in tarjetas_result.scalars().all()
    ]

    # Suma total real de todas las tarjetas sin conciliar (sin límite de 100)
    total_tarjetas_sum_q = await db.execute(
        select(func.coalesce(func.sum(BankTransaction.monto), Decimal("0"))).where(
            BankTransaction.company_id == cid,
            BankTransaction.categoria == "ventas_pos",
            BankTransaction.conciliado == False,
        )
    )
    total_tarjetas_val = total_tarjetas_sum_q.scalar_one()

    return {
        "cheques_pendientes": cheques_pendientes,
        "total_cheques_pendientes": sum((c["monto"] or Decimal("0")) for c in cheques_pendientes),
        "depositos_sin_conciliar": depositos_sin_conciliar,
        "total_depositos_sin_conciliar": sum((d["monto"] or Decimal("0")) for d in depositos_sin_conciliar),
        "tarjetas_sin_conciliar": tarjetas_sin_conciliar,
        "total_tarjetas_sin_conciliar": total_tarjetas_val,
    }


async def get_reconciliation_report(db: AsyncSession, company_id: str, bank_account_id: str, desde: date | None, hasta: date | None) -> dict:
    """Datos para el reporte PDF de conciliacion bancaria (Bancos Fase 7):
    todos los movimientos de una cuenta en un rango de fechas, con su estado
    de conciliacion, mas los totales conciliado/pendiente."""
    account = await get_bank_account(db, bank_account_id)
    if not account:
        raise ValueError("Cuenta bancaria no encontrada")

    query = select(BankTransaction).where(
        BankTransaction.company_id == uuid.UUID(company_id),
        BankTransaction.bank_account_id == uuid.UUID(bank_account_id),
    )
    if desde:
        query = query.where(BankTransaction.fecha >= desde)
    if hasta:
        query = query.where(BankTransaction.fecha <= hasta)
    query = query.order_by(BankTransaction.fecha.asc())
    result = await db.execute(query)
    movimientos = list(result.scalars().all())

    # Calcular saldo inicial anterior al período
    saldo_anterior = Decimal("0")
    if desde:
        tx_prev = await db.execute(
            select(
                func.coalesce(func.sum(case((BankTransaction.tipo == "credito", BankTransaction.monto), else_=-BankTransaction.monto)), 0)
            ).where(
                BankTransaction.company_id == uuid.UUID(company_id),
                BankTransaction.bank_account_id == uuid.UUID(bank_account_id),
                BankTransaction.fecha < desde,
            )
        )
        saldo_anterior = Decimal(str(tx_prev.scalar() or 0))

    total_creditos = sum((m.monto for m in movimientos if m.tipo in ("credito", "deposito")), Decimal("0"))
    total_debitos = sum((m.monto for m in movimientos if m.tipo == "debito"), Decimal("0"))
    conciliados = [m for m in movimientos if m.conciliado]
    pendientes = [m for m in movimientos if not m.conciliado]

    # Saldo final del banco anclado al saldo real verificado y calibrado de la cuenta bancaria
    saldo_final_banco = Decimal(str(account.saldo_actual or 0))

    # Movimientos con saldo progresivo calculado hacia atrás partiendo del saldo final
    # Neto de los movimientos en el período
    neto_periodo = total_creditos - total_debitos
    saldo_inicial_periodo = saldo_final_banco - neto_periodo

    running_balance = saldo_inicial_periodo
    movimientos_enriquecidos = []
    for m in movimientos:
        if m.tipo in ("credito", "deposito"):
            running_balance += (m.monto or Decimal("0"))
        else:
            running_balance -= (m.monto or Decimal("0"))
        movimientos_enriquecidos.append({
            "id": str(m.id),
            "fecha": m.fecha,
            "tipo": m.tipo,
            "monto": m.monto,
            "descripcion": m.descripcion,
            "referencia": m.referencia,
            "conciliado": m.conciliado,
            "fecha_conciliacion": m.fecha_conciliacion,
            "cheque_id": str(m.cheque_id) if m.cheque_id else None,
            "invoice_id": str(m.invoice_id) if m.invoice_id else None,
            "saldo_progresivo": running_balance,
        })

    # Partidas en tránsito: Cheques emitidos de esta cuenta pendientes de cobro con la función canónica
    cheques_en_transito = await get_cheques_en_transito(db, company_id, bank_account_id, hasta)
    total_cheques_transito = sum((c.monto for c in cheques_en_transito), Decimal("0"))

    # Depósitos en tránsito (créditos/depósitos pendientes de conciliar en el extracto)
    depositos_pendientes = [m for m in movimientos_enriquecidos if m["tipo"] in ("credito", "deposito") and not m["conciliado"]]
    total_depositos_transito = sum((d["monto"] for d in depositos_pendientes), Decimal("0"))

    # Saldo según libros contables = Saldo Banco + Depósitos en tránsito - Cheques en tránsito
    saldo_libros = saldo_final_banco + total_depositos_transito - total_cheques_transito

    return {
        "account": account,
        "movimientos": movimientos_enriquecidos,
        "saldo_anterior": saldo_inicial_periodo,
        "saldo_final_banco": saldo_final_banco,
        "total_creditos": total_creditos,
        "total_debitos": total_debitos,
        "cantidad_conciliados": len(conciliados),
        "cantidad_pendientes": len(pendientes),
        "monto_pendiente": sum((m.monto for m in pendientes), Decimal("0")),
        "cheques_en_transito": cheques_en_transito,
        "total_cheques_transito": total_cheques_transito,
        "depositos_en_transito": depositos_pendientes,
        "total_depositos_transito": total_depositos_transito,
        "saldo_libros": saldo_libros,
    }


SYSTEM_RUN_MODEL_BANCOS = "system:bancos-controles-automaticos"


async def _get_or_create_bancos_system_run(db: AsyncSession, company_id: str) -> Any:
    from api.src.finance_agent.models import FinanceAgentRun

    result = await db.execute(
        select(FinanceAgentRun).where(
            FinanceAgentRun.company_id == company_id, FinanceAgentRun.model == SYSTEM_RUN_MODEL_BANCOS,
        )
    )
    run = result.scalar_one_or_none()
    if run:
        return run
    run = FinanceAgentRun(company_id=company_id, model=SYSTEM_RUN_MODEL_BANCOS, status="completed", diagnostico="Controles automáticos del módulo Bancos (saldo bajo, divergencias)")
    db.add(run)
    await db.flush()
    return run


async def check_saldo_bajo_alerts(db: AsyncSession, company_id: str) -> int:
    """Genera una recomendacion 'saldo_bajo' por cada cuenta con umbral
    configurado (saldo_minimo_alerta) que esta por debajo de ese umbral --
    y no duplica si ya hay una recomendacion pendiente para la misma cuenta."""
    from api.src.finance_agent.models import FinanceRecommendation

    cid = uuid.UUID(company_id)
    accounts_result = await db.execute(
        select(BankAccount).where(
            BankAccount.company_id == cid, BankAccount.activo == True,
            BankAccount.saldo_minimo_alerta.isnot(None),
        )
    )
    accounts = list(accounts_result.scalars().all())

    creadas = 0
    system_run = None
    for a in accounts:
        if (a.saldo_actual or Decimal("0")) >= a.saldo_minimo_alerta:
            continue
        existing = await db.execute(
            select(FinanceRecommendation).where(
                FinanceRecommendation.company_id == cid,
                FinanceRecommendation.tipo == "saldo_bajo",
                FinanceRecommendation.entidad_relacionada == str(a.id),
                FinanceRecommendation.status == "pending",
            )
        )
        if existing.scalar_one_or_none():
            continue
        if system_run is None:
            system_run = await _get_or_create_bancos_system_run(db, company_id)
        rec = FinanceRecommendation(
            company_id=cid,
            run_id=system_run.id,
            tipo="saldo_bajo",
            titulo=f"Saldo bajo en {a.banco} ({a.numero_cuenta})",
            descripcion=(
                f"El saldo de la cuenta {a.banco} N° {a.numero_cuenta} es de "
                f"{a.saldo_actual:,.0f} {a.moneda}, por debajo del umbral configurado de "
                f"{a.saldo_minimo_alerta:,.0f} {a.moneda}."
            ),
            entidad_relacionada=str(a.id),
            monto_relacionado=f"{a.saldo_actual:,.0f} {a.moneda}",
        )
        db.add(rec)
        creadas += 1
    await db.flush()
    return creadas


# ── Blindaje de saldo bancario: verificación + corrección con doble aprobación
# (Bancos Fase 5 — endurece directamente el tipo de bug de saldo corrupto que
# se corrigió dos veces a mano en esta sesión) ─────────────────────────────────

BALANCE_TOLERANCE_ABS = Decimal("1000")     # Gs. 1.000 de piso, para no generar ruido en cuentas casi en cero
BALANCE_TOLERANCE_PCT = Decimal("0.001")    # 0.1% del saldo calculado


def _balance_tolerance(saldo_calculado: Decimal) -> Decimal:
    return max(BALANCE_TOLERANCE_ABS, abs(saldo_calculado) * BALANCE_TOLERANCE_PCT)


async def verify_bank_balance(db: AsyncSession, account_id: str, user_id: str) -> BankAccount | None:
    """Accion liviana: el usuario confirma que el saldo_actual de hoy fue
    contrastado contra el extracto real y es correcto. A partir de aca,
    sync_bank_balances ya no lo pisa a ciegas si el recalculo diverge --
    ver check_balance_divergence."""
    account = await get_bank_account(db, account_id)
    if not account:
        return None
    account.saldo_verificado_manualmente = True
    account.saldo_verificado_at = _now()
    account.saldo_verificado_por = uuid.UUID(user_id)
    await db.flush()

    from api.src.inteliaudit.service import record_audit_event
    await record_audit_event(db, {
        "company_id": str(account.company_id),
        "user_id": user_id,
        "accion": "verificar_saldo_bancario",
        "entidad": "bank_accounts",
        "entidad_id": str(account.id),
        "datos_nuevos": {"saldo_verificado": str(account.saldo_actual)},
    })

    await db.refresh(account)
    return account


async def check_balance_divergence(db: AsyncSession, account: BankAccount, saldo_calculado: Decimal) -> bool:
    """Llamado desde sync_bank_balances antes de sobrescribir saldo_actual.
    Si la cuenta tiene un saldo verificado a mano y el recalculo automatico
    diverge mas alla de la tolerancia, NO pisa el valor -- genera una
    solicitud de correccion (doble aprobacion) y una alerta visible, y
    devuelve True para que el caller se salte el overwrite de esta cuenta."""
    if not account.saldo_verificado_manualmente:
        return False

    saldo_actual = account.saldo_actual or Decimal("0")
    diff = abs(saldo_calculado - saldo_actual)
    if diff <= _balance_tolerance(saldo_calculado):
        return False

    existing = await db.execute(
        select(BankBalanceCorrectionRequest).where(
            BankBalanceCorrectionRequest.bank_account_id == account.id,
            BankBalanceCorrectionRequest.estado == "pendiente",
        )
    )
    if existing.scalar_one_or_none():
        return True  # ya hay una solicitud pendiente para esta cuenta, no duplicar

    request = BankBalanceCorrectionRequest(
        company_id=account.company_id,
        bank_account_id=account.id,
        origen="auto_divergencia",
        saldo_actual=saldo_actual,
        saldo_propuesto=saldo_calculado,
        motivo=(
            f"Divergencia automática detectada: el saldo verificado ({saldo_actual:,.0f} {account.moneda}) "
            f"difiere del recálculo por movimientos ({saldo_calculado:,.0f} {account.moneda}) "
            f"en {diff:,.0f} {account.moneda}."
        ),
        estado="pendiente",
    )
    db.add(request)
    await db.flush()

    from api.src.inteliaudit.service import record_audit_event
    await record_audit_event(db, {
        "company_id": str(account.company_id),
        "user_id": None,
        "accion": "divergencia_saldo_bancario_detectada",
        "entidad": "bank_accounts",
        "entidad_id": str(account.id),
        "datos_anteriores": {"saldo_actual": str(saldo_actual)},
        "datos_nuevos": {"saldo_calculado": str(saldo_calculado), "correction_request_id": str(request.id)},
    })

    from api.src.finance_agent.models import FinanceRecommendation
    system_run = await _get_or_create_bancos_system_run(db, str(account.company_id))
    db.add(FinanceRecommendation(
        company_id=account.company_id,
        run_id=system_run.id,
        tipo="divergencia_saldo",
        titulo=f"Divergencia de saldo en {account.banco} ({account.numero_cuenta})",
        descripcion=request.motivo + " Requiere aprobación de Supervisor y Gerente para corregir.",
        entidad_relacionada=str(account.id),
        monto_relacionado=f"{diff:,.0f} {account.moneda}",
    ))
    await db.flush()
    return True


async def request_balance_correction(db: AsyncSession, account_id: str, saldo_propuesto: Decimal, motivo: str, user_id: str) -> dict:
    """Correccion manual pedida por un usuario (no detectada por el sync) --
    mismo flujo de doble aprobacion que una divergencia automatica."""
    account = await get_bank_account(db, account_id)
    if not account:
        return {"error": "Cuenta no encontrada"}

    existing = await db.execute(
        select(BankBalanceCorrectionRequest).where(
            BankBalanceCorrectionRequest.bank_account_id == account.id,
            BankBalanceCorrectionRequest.estado == "pendiente",
        )
    )
    if existing.scalar_one_or_none():
        return {"error": "Ya hay una corrección pendiente de aprobación para esta cuenta"}

    request = BankBalanceCorrectionRequest(
        company_id=account.company_id,
        bank_account_id=account.id,
        origen="manual",
        saldo_actual=account.saldo_actual or Decimal("0"),
        saldo_propuesto=saldo_propuesto,
        motivo=motivo,
        estado="pendiente",
        solicitado_por=uuid.UUID(user_id),
    )
    db.add(request)
    await db.flush()
    await db.refresh(request)
    return {"success": True, "request": request}


async def list_balance_corrections(db: AsyncSession, company_id: str, estado: str | None = "pendiente") -> list[BankBalanceCorrectionRequest]:
    query = select(BankBalanceCorrectionRequest).where(BankBalanceCorrectionRequest.company_id == uuid.UUID(company_id))
    if estado:
        query = query.where(BankBalanceCorrectionRequest.estado == estado)
    query = query.order_by(BankBalanceCorrectionRequest.created_at.desc())
    result = await db.execute(query)
    return list(result.scalars().all())


async def _get_balance_correction(db: AsyncSession, request_id: str) -> BankBalanceCorrectionRequest | None:
    result = await db.execute(select(BankBalanceCorrectionRequest).where(BankBalanceCorrectionRequest.id == uuid.UUID(request_id)))
    return result.scalar_one_or_none()


async def approve_balance_correction(db: AsyncSession, request_id: str, user_id: str, tenant_id: str) -> dict:
    from api.src.rbac.service import get_user_roles

    request = await _get_balance_correction(db, request_id)
    if not request:
        return {"error": "Solicitud no encontrada"}
    if request.estado != "pendiente":
        return {"error": f"La solicitud ya está en estado '{request.estado}'"}

    roles = {r["role_name"] for r in await get_user_roles(db, uuid.UUID(user_id), uuid.UUID(tenant_id))}
    uid = uuid.UUID(user_id)
    # Un llamado llena UN solo slot, para que Supervisor+Gerente sean dos
    # personas reales. Bug real encontrado en verificacion: si el mismo
    # usuario tiene AMBOS roles (frecuente en cuentas de administrador), sin
    # el chequeo "!= la otra persona" ese usuario podia completar los dos
    # slots el solo con dos llamados seguidos, vaciando el control de dos
    # personas por completo.
    filled_now = None
    if "Supervisor" in roles and not request.aprobado_supervisor_id and request.aprobado_gerente_id != uid:
        request.aprobado_supervisor_id = uid
        request.aprobado_supervisor_at = _now()
        filled_now = "supervisor"
    elif "Gerente" in roles and not request.aprobado_gerente_id and request.aprobado_supervisor_id != uid:
        request.aprobado_gerente_id = uid
        request.aprobado_gerente_at = _now()
        filled_now = "gerente"

    if not filled_now:
        return {"error": "No autorizado: se requiere rol Supervisor o Gerente, y tiene que ser una persona distinta a quien ya aprobó"}

    await db.flush()

    completo = False
    if request.aprobado_supervisor_id and request.aprobado_gerente_id:
        request.estado = "aprobado"
        completo = True

        account = await get_bank_account(db, str(request.bank_account_id))
        if not account:
            raise HTTPException(status_code=404, detail="Cuenta bancaria no encontrada")
        account.saldo_actual = request.saldo_propuesto
        account.saldo_verificado_manualmente = True
        account.saldo_verificado_at = _now()
        account.saldo_verificado_por = uuid.UUID(user_id)
        db.add(account)

        from api.src.inteliaudit.service import record_audit_event
        await record_audit_event(db, {
            "company_id": str(request.company_id),
            "user_id": user_id,
            "accion": "corregir_saldo_bancario",
            "entidad": "bank_accounts",
            "entidad_id": str(account.id),
            "datos_anteriores": {"saldo_actual": str(request.saldo_actual)},
            "datos_nuevos": {"saldo_actual": str(request.saldo_propuesto), "correction_request_id": str(request.id)},
        })

        await db.flush()

    await db.refresh(request)
    return {"success": True, "request": request, "completo": completo}


async def reject_balance_correction(db: AsyncSession, request_id: str, user_id: str, tenant_id: str, motivo: str | None) -> dict:
    from api.src.rbac.service import get_user_roles

    request = await _get_balance_correction(db, request_id)
    if not request:
        return {"error": "Solicitud no encontrada"}
    if request.estado != "pendiente":
        return {"error": f"La solicitud ya está en estado '{request.estado}'"}

    roles = {r["role_name"] for r in await get_user_roles(db, uuid.UUID(user_id), uuid.UUID(tenant_id))}
    if "Supervisor" not in roles and "Gerente" not in roles:
        return {"error": "No autorizado: se requiere rol Supervisor o Gerente"}

    request.estado = "rechazado"
    request.rechazado_por = uuid.UUID(user_id)
    request.rechazado_at = _now()
    request.rechazado_motivo = motivo
    await db.flush()
    await db.refresh(request)
    return {"success": True, "request": request}


# ── Cash Flow ──────────────────────────────────────────────────────────────────

async def _compute_daily_cash_flow_full(db: AsyncSession, company_id: str, dias: int) -> tuple[list[dict], dict]:
    """Cálculo real de pronóstico financiero para Extra Supermercado:
    1. Disponibilidad real total: Bancos en PYG + Bóveda física central (PYG + BRL/USD convertidos).
    2. Compromisos exigibles: Facturas y cheques en mora (vencidos antes de hoy) acumulados en Día 0,
       más vencimientos diarios proyectados de AP y cheques diferidos.
    3. Ingresos proyectados de supermercado: Ritmo de ventas de salón (últimos 30 días con estacionalidad
       por día de la semana, capturando el pico de viernes y sábados) + cobranzas de créditos clientes (AR).
    4. Capacidad de Gasto y de Obligarse: Margen neto libre para asumir compras o pagos en cada fecha sin entrar en descubierto.
    """
    from api.src.cheques.models import Cheque
    from api.src.caja.models import VaultEntry
    from api.src.currency import service as currency_service

    cid = uuid.UUID(company_id)
    today = _today()

    # 1. Disponibilidad Bancos en PYG
    accounts_result = await db.execute(
        select(func.coalesce(func.sum(BankAccount.saldo_actual), 0)).where(
            BankAccount.company_id == cid, BankAccount.activo == True, BankAccount.moneda == "PYG",
        )
    )
    saldo_bancos = Decimal(str(accounts_result.scalar() or "0"))

    # 2. Disponibilidad Bóveda / Caja Física
    rate_brl = await currency_service.get_exchange_rate(db, company_id, "BRL")
    tasa_brl = Decimal(str(rate_brl.tasa_compra)) if rate_brl and rate_brl.tasa_compra else Decimal("1130")
    rate_usd = await currency_service.get_exchange_rate(db, company_id, "USD")
    tasa_usd = Decimal(str(rate_usd.tasa_compra)) if rate_usd and rate_usd.tasa_compra else Decimal("5840")

    vault_res = await db.execute(
        select(
            func.coalesce(func.sum(VaultEntry.monto_pyg), 0),
            func.coalesce(func.sum(VaultEntry.monto_brl), 0),
            func.coalesce(func.sum(VaultEntry.monto_usd), 0),
        ).where(
            VaultEntry.company_id == cid,
            VaultEntry.estado.in_(["en_boveda", "disponible", "custodia_supervisor"]),
        )
    )
    v_pyg, v_brl, v_usd = vault_res.first()
    saldo_boveda = Decimal(str(v_pyg or 0)) + (Decimal(str(v_brl or 0)) * tasa_brl) + (Decimal(str(v_usd or 0)) * tasa_usd)
    disponibilidad_total = saldo_bancos + saldo_boveda

    # 3. Ventas de Supermercado: promedio histórico de los últimos 30 días por día de la semana
    sales_dow_res = await db.execute(
        text("""
            SELECT 
                EXTRACT(ISODOW FROM fecha) as dow,
                SUM(total) / GREATEST(COUNT(DISTINCT DATE(fecha)), 1) as promedio_dia
            FROM sales
            WHERE company_id = :cid
              AND estado NOT IN ('anulada', 'cancelada')
              AND fecha >= NOW() - INTERVAL '30 days'
            GROUP BY EXTRACT(ISODOW FROM fecha)
        """),
        {"cid": cid},
    )
    dow_avg = {int(r.dow): Decimal(str(round(r.promedio_dia, 0))) for r in sales_dow_res.fetchall()}

    sales_tot_res = await db.execute(
        text("""
            SELECT SUM(total) / GREATEST(COUNT(DISTINCT DATE(fecha)), 1) as promedio_global
            FROM sales
            WHERE company_id = :cid
              AND estado NOT IN ('anulada', 'cancelada')
              AND fecha >= NOW() - INTERVAL '30 days'
        """),
        {"cid": cid},
    )
    promedio_global = Decimal(str(round(sales_tot_res.scalar() or 0, 0)))

    # 4. Proveedores (AP): separar facturas vencidas (mora) de vencimientos del horizonte
    ap_result = await db.execute(
        select(SupplierInvoice).where(
            SupplierInvoice.company_id == cid,
            SupplierInvoice.estado.in_(["pendiente", "aprobada", "parcial"]),
            SupplierInvoice.saldo_pendiente > 0,
        )
    )
    ap_invoices = list(ap_result.scalars().all())
    facturas_mora_vencidas = Decimal("0")
    facturas_mora_cantidad = 0
    ap_due: dict[date, Decimal] = {}
    ap_cnt: dict[date, int] = {}
    for inv in ap_invoices:
        saldo = inv.saldo_pendiente or Decimal("0")
        if not inv.fecha_vencimiento or inv.fecha_vencimiento < today:
            facturas_mora_vencidas += saldo
            facturas_mora_cantidad += 1
        else:
            fv = inv.fecha_vencimiento
            ap_due[fv] = ap_due.get(fv, Decimal("0")) + saldo
            ap_cnt[fv] = ap_cnt.get(fv, 0) + 1

    # 5. Cheques Diferidos: separar cheques vencidos no cobrados de cheques futuros
    chq_rows = await db.execute(
        select(Cheque.fecha_pago, func.coalesce(func.sum(Cheque.monto), 0), func.count(Cheque.id))
        .where(
            Cheque.company_id == cid,
            Cheque.estado.in_(["pendiente", "entregado"]),
            Cheque.fecha_pago.is_not(None),
        )
        .group_by(Cheque.fecha_pago)
    )
    cheques_mora_vencidos = Decimal("0")
    cheques_mora_cantidad = 0
    chq_due: dict[date, Decimal] = {}
    chq_cnt: dict[date, int] = {}
    for row in chq_rows.all():
        fp = row[0]
        monto = Decimal(str(row[1]))
        cnt = int(row[2] or 0)
        if fp < today:
            cheques_mora_vencidos += monto
            cheques_mora_cantidad += cnt
        else:
            chq_due[fp] = chq_due.get(fp, Decimal("0")) + monto
            chq_cnt[fp] = chq_cnt.get(fp, 0) + cnt

    # 6. Cuentas por Cobrar (AR) a vencer
    ar_rows = await db.execute(
        text("""
            SELECT fecha_vencimiento, COALESCE(SUM(saldo_pendiente), 0) as total
            FROM accounts_receivable
            WHERE company_id = :cid AND estado = 'pendiente'
            GROUP BY fecha_vencimiento
        """),
        {"cid": company_id},
    )
    ar_due = {row.fecha_vencimiento: Decimal(str(row.total)) for row in ar_rows}

    # Umbral de Seguridad para Extra Supermercado (30M PYG de reserva operativa)
    umbral_seguridad = Decimal("30000000")
    dias_nombres = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

    dias_calc: list[dict[str, Any]] = []
    running_balance = disponibilidad_total

    for i in range(dias):
        day = today + timedelta(days=i)
        dow = day.isoweekday()
        dia_nombre_txt = f"{dias_nombres[dow - 1]} {day.strftime('%d/%m')}"

        # Ingresos
        v_est = dow_avg.get(dow, promedio_global)
        ar_est = ar_due.get(day, Decimal("0"))
        ingresos_totales = v_est + ar_est

        # Egresos desglosados (en día 0 se absorbe el pasivo en mora para revelar la verdad exigible de caja)
        fac_mora = facturas_mora_vencidas if i == 0 else Decimal("0")
        fac_mora_cnt = facturas_mora_cantidad if i == 0 else 0
        chq_mora = cheques_mora_vencidos if i == 0 else Decimal("0")
        chq_mora_cnt = cheques_mora_cantidad if i == 0 else 0

        fac_dia = ap_due.get(day, Decimal("0"))
        fac_dia_cnt = ap_cnt.get(day, 0)
        chq_dia = chq_due.get(day, Decimal("0"))
        chq_dia_cnt = chq_cnt.get(day, 0)

        fac_total = fac_dia + fac_mora
        fac_total_cnt = fac_dia_cnt + fac_mora_cnt
        chq_total = chq_dia + chq_mora
        chq_total_cnt = chq_dia_cnt + chq_mora_cnt

        egresos_totales = fac_total + chq_total

        # Saldos
        projected = running_balance + ingresos_totales - egresos_totales
        capacidad_obligarse = projected - umbral_seguridad

        if capacidad_obligarse >= Decimal("10000000"):
            estado_dia = "superavit"
        elif capacidad_obligarse >= Decimal("0"):
            estado_dia = "ajustado"
        else:
            estado_dia = "deficit"

        dias_calc.append({
            "fecha": day,
            "dia_nombre": dia_nombre_txt,
            "dia_semana": dias_nombres[dow - 1],
            "es_hoy": (i == 0),
            "saldo_inicial": running_balance,
            "ingreso_ventas_retail": v_est,
            "ingreso_cobranzas_ar": ar_est,
            "ingresos_estimados": ingresos_totales,
            "compromiso_facturas_mora": fac_mora,
            "compromiso_facturas_dia": fac_dia,
            "compromiso_facturas_total": fac_total,
            "compromiso_facturas_cantidad": fac_total_cnt,
            "compromiso_cheques_mora": chq_mora,
            "compromiso_cheques_dia": chq_dia,
            "compromiso_cheques_total": chq_total,
            "compromiso_cheques_cantidad": chq_total_cnt,
            "egresos_estimados": egresos_totales,
            "saldo_final_proyectado": projected,
            "capacidad_obligarse": capacidad_obligarse,
            "estado_dia": estado_dia,
            "fuente": "automatico",
        })
        running_balance = projected

    # Métricas ejecutivas de síntesis
    horizonte_analisis = dias_calc[:min(30, len(dias_calc))]
    min_saldo_30d: Decimal = min((Decimal(str(d["saldo_final_proyectado"])) for d in horizonte_analisis), default=disponibilidad_total)
    capacidad_gasto_hoy = max(Decimal("0"), min_saldo_30d - umbral_seguridad)

    tot_fac_30d = sum((Decimal(str(d["compromiso_facturas_total"])) for d in horizonte_analisis), Decimal("0"))
    tot_chq_30d = sum((Decimal(str(d["compromiso_cheques_total"])) for d in horizonte_analisis), Decimal("0"))

    dias_deficit_30d = sum(1 for d in horizonte_analisis if Decimal(str(d["capacidad_obligarse"])) < Decimal("0"))
    primer_def = next((d["fecha"].isoformat() for d in horizonte_analisis if Decimal(str(d["capacidad_obligarse"])) < Decimal("0")), None)

    summary_metrics = {
        "disponibilidad_bancos": saldo_bancos,
        "disponibilidad_boveda": saldo_boveda,
        "disponibilidad_total": disponibilidad_total,
        "compromisos_vencidos_mora": facturas_mora_vencidas + cheques_mora_vencidos,
        "compromisos_facturas_mora_total": facturas_mora_vencidas,
        "compromisos_cheques_mora_total": cheques_mora_vencidos,
        "promedio_diario_ventas": promedio_global,
        "capacidad_gasto_inmediato_hoy": capacidad_gasto_hoy,
        "saldo_proyectado_7d": dias_calc[6]["saldo_final_proyectado"] if len(dias_calc) > 6 else disponibilidad_total,
        "saldo_proyectado_30d": dias_calc[29]["saldo_final_proyectado"] if len(dias_calc) > 29 else disponibilidad_total,
        "dias_deficit_30d": dias_deficit_30d,
        "primer_deficit": primer_def,
        "total_cheques_cartera_30d": tot_chq_30d,
        "total_facturas_ap_30d": tot_fac_30d,
    }

    return dias_calc, summary_metrics


async def _compute_daily_cash_flow(db: AsyncSession, company_id: str, dias: int) -> list[dict]:
    """Adaptador de compatibilidad para llamadas existentes que esperan list[dict]."""
    dias_calc, _ = await _compute_daily_cash_flow_full(db, company_id, dias)
    return dias_calc


# ── Alerta de flujo de caja negativo (WhatsApp) ──────────────────────────
#
# Reusa _compute_daily_cash_flow (ya construido para el Flujo de Caja de
# AP y para el reporte PDF) y send_message_to_phone (mismo motor que el
# dunning de Cuentas por Cobrar). Apagado por defecto, igual que el
# dunning -- es una notificacion al telefono de la empresa, no algo para
# activar sin que el cliente lo pida.

_CASHFLOW_ALERT_CONFIG_KEY = "alerta_flujo_caja"
_CASHFLOW_ALERT_CONFIG_DEFAULT = {"activo": False, "dias_horizonte": 30, "telefono": None}


async def get_cash_flow_alert_config(db: AsyncSession, company_id: str) -> CashFlowAlertConfig:
    result = await db.execute(text("SELECT config FROM companies WHERE id = :cid"), {"cid": company_id})
    row = result.fetchone()
    config = (row.config or {}) if row else {}
    stored = config.get(_CASHFLOW_ALERT_CONFIG_KEY, {}) if isinstance(config, dict) else {}
    merged = {**_CASHFLOW_ALERT_CONFIG_DEFAULT, **stored}
    return CashFlowAlertConfig(**merged)


async def update_cash_flow_alert_config(db: AsyncSession, company_id: str, data: CashFlowAlertConfig) -> CashFlowAlertConfig:
    result = await db.execute(text("SELECT config FROM companies WHERE id = :cid"), {"cid": company_id})
    row = result.fetchone()
    config = dict(row.config or {}) if row and row.config else {}
    config[_CASHFLOW_ALERT_CONFIG_KEY] = data.model_dump()
    await db.execute(text("UPDATE companies SET config = :config WHERE id = :cid"), {"config": json.dumps(config), "cid": company_id})
    await db.commit()
    return data


async def check_negative_cash_flow_alert(db: AsyncSession, company_id: str) -> dict:
    """Chequea la proyeccion de flujo de caja y, si algun dia del horizonte
    da negativo, manda un WhatsApp al telefono configurado -- como maximo
    una vez por dia (dedup via FinanceRecommendation tipo='flujo_caja_negativo'
    creada hoy), para no repetir el mismo aviso en cada corrida del scheduler."""
    from api.src.whatsapp.service import send_message_to_phone
    from api.src.companies.models import Company
    from api.src.finance_agent.models import FinanceAgentRun, FinanceRecommendation

    config = await get_cash_flow_alert_config(db, company_id)
    if not config.activo:
        return {"alertado": False, "motivo": "desactivado"}

    dias_calc = await _compute_daily_cash_flow(db, company_id, config.dias_horizonte)
    negativos = [d for d in dias_calc if d["saldo_final_proyectado"] < 0]
    if not negativos:
        return {"alertado": False, "motivo": "sin proyeccion negativa"}
    primer_negativo = negativos[0]

    hoy = _today()
    existing = await db.execute(
        text("""
            SELECT id FROM finance_recommendations
            WHERE company_id = :cid AND tipo = 'flujo_caja_negativo' AND created_at::date = :hoy
        """),
        {"cid": company_id, "hoy": hoy},
    )
    if existing.first():
        return {"alertado": False, "motivo": "ya alertado hoy"}

    company_result = await db.execute(select(Company).where(Company.id == uuid.UUID(company_id)))
    company = company_result.scalar_one_or_none()
    telefono = config.telefono or (company.telefono if company else None)
    if not telefono:
        return {"alertado": False, "motivo": "sin telefono configurado"}

    empresa_nombre = (company.nombre_fantasia or company.razon_social) if company else ""
    mensaje = (
        f"⚠️ Alerta de flujo de caja — {empresa_nombre}\n"
        f"Proyección de saldo negativo a partir del {primer_negativo['fecha'].strftime('%d/%m/%Y')}: "
        f"{primer_negativo['saldo_final_proyectado']:,.0f} Gs.\n"
        f"Revisá Cuentas por Pagar → Flujo de Caja para el detalle."
    )
    enviado = await send_message_to_phone(db, company_id, telefono, mensaje)

    run_result = await db.execute(
        select(FinanceAgentRun).where(FinanceAgentRun.company_id == company_id, FinanceAgentRun.model == "system")
    )
    run = run_result.scalar_one_or_none()
    if not run:
        run = FinanceAgentRun(company_id=company_id, model="system", status="completed", diagnostico="Controles automáticos del sistema (arqueo de caja, depósitos bancarios, flujo de caja)")
        db.add(run)
        await db.flush()

    db.add(FinanceRecommendation(
        company_id=company_id,
        run_id=run.id,
        tipo="flujo_caja_negativo",
        titulo=f"Proyección de saldo negativo desde el {primer_negativo['fecha'].strftime('%d/%m/%Y')}",
        descripcion=f"El flujo de caja proyectado a {config.dias_horizonte} días da negativo desde el {primer_negativo['fecha'].strftime('%d/%m/%Y')} ({primer_negativo['saldo_final_proyectado']:,.0f} Gs.). {'Se notificó por WhatsApp.' if enviado else 'No se pudo notificar por WhatsApp (revisar configuración).'}",
        monto_relacionado=f"{primer_negativo['saldo_final_proyectado']:,.0f} PYG",
    ))
    await db.commit()
    return {"alertado": True, "whatsapp_enviado": enviado, "fecha_negativa": primer_negativo["fecha"].isoformat()}


async def generate_projection(db: AsyncSession, company_id: str, dias: int = 90) -> list[CashFlowProjection]:
    cid = uuid.UUID(company_id)
    dias_calc, _ = await _compute_daily_cash_flow_full(db, company_id, dias)

    projections = []
    for d in dias_calc:
        existing = await db.execute(
            select(CashFlowProjection).where(
                CashFlowProjection.company_id == cid,
                CashFlowProjection.fecha == d["fecha"],
                CashFlowProjection.fuente == "automatico",
            )
        )
        existing_proj = existing.scalar_one_or_none()

        if existing_proj:
            existing_proj.saldo_inicial = d["saldo_inicial"]
            existing_proj.ingresos_estimados = d["ingresos_estimados"]
            existing_proj.egresos_estimados = d["egresos_estimados"]
            existing_proj.saldo_final_proyectado = d["saldo_final_proyectado"]
            proj = existing_proj
        else:
            proj = CashFlowProjection(
                company_id=cid,
                fecha=d["fecha"],
                saldo_inicial=d["saldo_inicial"],
                ingresos_estimados=d["ingresos_estimados"],
                egresos_estimados=d["egresos_estimados"],
                saldo_final_proyectado=d["saldo_final_proyectado"],
                fuente="automatico",
            )
            db.add(proj)

        projections.append(proj)

    await db.flush()
    for p in projections:
        await db.refresh(p)
    return projections


async def get_projections(db: AsyncSession, company_id: str, desde: date | None = None, hasta: date | None = None) -> list[dict]:
    """Retorna las proyecciones en vivo calculadas con la realidad de Extra Supermercado.
    Si se especifican filtros específicos de fecha, se acota la ventana."""
    today = _today()
    target_dias = 90
    if hasta and hasta > today:
        target_dias = max(1, min(365, (hasta - today).days + 1))

    dias_calc, _ = await _compute_daily_cash_flow_full(db, company_id, target_dias)
    if desde:
        dias_calc = [d for d in dias_calc if d["fecha"] >= desde]
    if hasta:
        dias_calc = [d for d in dias_calc if d["fecha"] <= hasta]
    return dias_calc


async def update_projection(db: AsyncSession, projection_id: str, data: CashFlowProjectionUpdate) -> CashFlowProjection | None:
    result = await db.execute(select(CashFlowProjection).where(CashFlowProjection.id == uuid.UUID(projection_id)))
    proj = result.scalar_one_or_none()
    if not proj:
        return None
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(proj, key, value)
    if data.ingresos_estimados is not None or data.egresos_estimados is not None:
        proj.saldo_final_proyectado = (proj.saldo_inicial or Decimal("0")) + (proj.ingresos_estimados or Decimal("0")) - (proj.egresos_estimados or Decimal("0"))
    await db.flush()
    await db.refresh(proj)
    return proj


async def get_cash_flow_dashboard(db: AsyncSession, company_id: str) -> dict:
    dias_calc, metrics = await _compute_daily_cash_flow_full(db, company_id, 30)

    hoy = dias_calc[0] if dias_calc else None
    ingresos_hoy = hoy["ingresos_estimados"] if hoy else Decimal("0")
    egresos_hoy = hoy["egresos_estimados"] if hoy else Decimal("0")

    return {
        "saldo_bancario": metrics["disponibilidad_bancos"],
        "disponibilidad_boveda": metrics["disponibilidad_boveda"],
        "disponibilidad_total": metrics["disponibilidad_total"],
        "compromisos_vencidos_mora": metrics["compromisos_vencidos_mora"],
        "compromisos_facturas_mora_total": metrics["compromisos_facturas_mora_total"],
        "compromisos_cheques_mora_total": metrics["compromisos_cheques_mora_total"],
        "promedio_diario_ventas": metrics["promedio_diario_ventas"],
        "capacidad_gasto_inmediato_hoy": metrics["capacidad_gasto_inmediato_hoy"],
        "ingresos_hoy": ingresos_hoy,
        "egresos_hoy": egresos_hoy,
        "saldo_proyectado_7d": metrics["saldo_proyectado_7d"],
        "saldo_proyectado_30d": metrics["saldo_proyectado_30d"],
        "dias_deficit_30d": metrics["dias_deficit_30d"],
        "primer_deficit": metrics["primer_deficit"],
        "total_cheques_cartera_30d": metrics["total_cheques_cartera_30d"],
        "total_facturas_ap_30d": metrics["total_facturas_ap_30d"],
        "proyecciones": dias_calc,
    }


def _add_business_days(start_date: date, n_days: int) -> date:
    cur = start_date
    added = 0
    while added < n_days:
        cur += timedelta(days=1)
        if cur.weekday() < 5:  # Lunes a Viernes
            added += 1
    return cur


async def get_custom_cash_flow(
    db: AsyncSession,
    company_id: str,
    dias: int = 30,
    colchon: float = 50000000.0,
) -> dict:
    """Flujo de caja personalizado y liquidez diaria operativa para Extra Supermercado:
    1. Saldo Inicial: Saldo consolidado al corte (Bancos PYG + Bóveda bimonetaria real).
    2. Ingresos:
       - Contado inmediato (Efectivo, Débito, QR, Transferencias en fecha T).
       - Acreditaciones diferidas (+48h hábiles para Tarjetas de Crédito y PIX).
       - NC por acciones comerciales / acuerdos (excluyendo mermas/faltantes/devoluciones).
    3. Egresos:
       - Proveedores en 'Fila de Pago' (con OP creada/aprobada o en PaymentRun).
       - Cartera de Cheques emitidos con fecha de cobro asignada al día.
       - Salarios / Nómina quincenal y mensual (Sueldok).
       - Impuestos y tasas con vencimiento calendario.
       - OPEX / gastos operativos basales.
    4. Determinación de Liquidez Diaria y Capacidad de Compromiso Libre.
    """
    from api.src.cheques.models import Cheque
    from api.src.caja.models import VaultEntry
    from api.src.currency import service as currency_service
    from collections import defaultdict

    cid = uuid.UUID(company_id)
    today = _today()
    colchon_dec = Decimal(str(colchon))

    # 1. Saldo Inicial Consolidado (Bancos + Bóveda)
    accounts_res = await db.execute(
        select(func.coalesce(func.sum(BankAccount.saldo_actual), 0)).where(
            BankAccount.company_id == cid, BankAccount.activo == True, BankAccount.moneda == "PYG",
        )
    )
    saldo_bancos = Decimal(str(accounts_res.scalar() or "0"))

    rate_brl = await currency_service.get_exchange_rate(db, company_id, "BRL")
    tasa_brl = Decimal(str(rate_brl.tasa_compra)) if rate_brl and rate_brl.tasa_compra else Decimal("1130")
    rate_usd = await currency_service.get_exchange_rate(db, company_id, "USD")
    tasa_usd = Decimal(str(rate_usd.tasa_compra)) if rate_usd and rate_usd.tasa_compra else Decimal("5840")

    vault_res = await db.execute(
        select(
            func.coalesce(func.sum(VaultEntry.monto_pyg), 0),
            func.coalesce(func.sum(VaultEntry.monto_brl), 0),
            func.coalesce(func.sum(VaultEntry.monto_usd), 0),
        ).where(
            VaultEntry.company_id == cid,
            VaultEntry.estado.in_(["en_boveda", "disponible", "custodia_supervisor"]),
        )
    )
    v_pyg, v_brl, v_usd = vault_res.first()
    saldo_boveda = Decimal(str(v_pyg or 0)) + (Decimal(str(v_brl or 0)) * tasa_brl) + (Decimal(str(v_usd or 0)) * tasa_usd)
    disponibilidad_total = saldo_bancos + saldo_boveda

    # 2. Análisis del Mix de Ventas de los últimos 30 días
    mix_res = await db.execute(
        text("""
            SELECT 
                forma_pago,
                COALESCE(SUM(COALESCE(monto_pyg, monto)), 0) as total
            FROM sale_payments
            WHERE company_id = :cid
              AND fecha >= NOW() - INTERVAL '30 days'
            GROUP BY forma_pago
        """),
        {"cid": cid},
    )
    mix_data = {r.forma_pago: Decimal(str(r.total)) for r in mix_res.fetchall()}
    total_mix = sum(mix_data.values())

    contado_keys = ["EFECTIVO", "TARJETA DEBITO", "QR", "TRANF. BANCARIA", "TARJETA_DINELCO", "TARJETA_BANCARD"]
    total_contado = sum(mix_data.get(k, Decimal("0")) for k in contado_keys)
    total_credito = mix_data.get("TARJETA CREDITO", Decimal("0"))
    total_pix = mix_data.get("PIX", Decimal("0"))

    if total_mix > 0:
        ratio_contado = total_contado / total_mix
        ratio_credito = total_credito / total_mix
        ratio_pix = total_pix / total_mix
    else:
        ratio_contado = Decimal("0.70")
        ratio_credito = Decimal("0.20")
        ratio_pix = Decimal("0.10")

    # 3. Ventas por día de la semana (estacionalidad de retail)
    dow_res = await db.execute(
        text("""
            SELECT 
                EXTRACT(ISODOW FROM fecha) as dow,
                SUM(total) / GREATEST(COUNT(DISTINCT DATE(fecha)), 1) as promedio_dia
            FROM sales
            WHERE company_id = :cid
              AND estado NOT IN ('anulada', 'cancelada')
              AND fecha >= NOW() - INTERVAL '30 days'
            GROUP BY EXTRACT(ISODOW FROM fecha)
        """),
        {"cid": cid},
    )
    dow_avg = {int(r.dow): Decimal(str(round(r.promedio_dia, 0))) for r in dow_res.fetchall()}
    promedio_global = Decimal(str(round(sum(dow_avg.values()) / Decimal(len(dow_avg) or 1), 0))) if dow_avg else Decimal("30000000")

    # 4. Acreditaciones diferidas pendientes de ventas pasadas (+48h hábiles)
    past_sales_res = await db.execute(
        text("""
            SELECT 
                DATE(fecha) as fecha_venta,
                forma_pago,
                COALESCE(SUM(COALESCE(monto_pyg, monto)), 0) as total
            FROM sale_payments
            WHERE company_id = :cid
              AND fecha >= NOW() - INTERVAL '6 days'
              AND forma_pago IN ('TARJETA CREDITO', 'PIX')
            GROUP BY DATE(fecha), forma_pago
        """),
        {"cid": cid},
    )
    acreditaciones_por_dia = defaultdict(lambda: {"credito": Decimal("0"), "pix": Decimal("0")})
    for r in past_sales_res.fetchall():
        f_acred = _add_business_days(r.fecha_venta, 2)
        if f_acred >= today:
            val = Decimal(str(r.total))
            if r.forma_pago == "TARJETA CREDITO":
                acreditaciones_por_dia[f_acred]["credito"] += val
            else:
                acreditaciones_por_dia[f_acred]["pix"] += val

    # 5. Notas de Crédito de Acuerdos Comerciales / Bonificaciones disponibles
    ncs_res = await db.execute(
        text("""
            SELECT 
                COALESCE(SUM(saldo_disponible), 0) as total_nc,
                COUNT(*) as qty_nc
            FROM supplier_credit_notes
            WHERE company_id = :cid
              AND cancelado IS FALSE
              AND saldo_disponible > 0
              AND (motivo_categoria IS NULL OR motivo_categoria NOT IN ('faltante_recepcion', 'devolucion_rotura', 'devolucion_vencimiento'))
        """),
        {"cid": cid},
    )
    nc_row = ncs_res.fetchone()
    total_nc_acuerdos = Decimal(str(nc_row.total_nc or 0)) if nc_row else Decimal("0")
    qty_nc_acuerdos = int(nc_row.qty_nc or 0) if nc_row else 0

    # 6. Proveedores en Fila de Pago (SupplierPaymentOrder en borrador/registrado/aprobada)
    ops_res = await db.execute(
        text("""
            SELECT 
                COALESCE(fecha_pago, fecha_emision, created_at::date) as fecha_efectiva,
                COALESCE(SUM(COALESCE(monto_neto, monto_total)), 0) as total_op
            FROM supplier_payment_orders
            WHERE company_id = :cid
              AND estado IN ('registrado', 'borrador', 'aprobada', 'pendiente')
            GROUP BY COALESCE(fecha_pago, fecha_emision, created_at::date)
        """),
        {"cid": cid},
    )
    ops_por_dia = defaultdict(Decimal)
    for r in ops_res.fetchall():
        f_ef = r.fecha_efectiva if r.fecha_efectiva and r.fecha_efectiva >= today else today
        ops_por_dia[f_ef] += Decimal(str(r.total_op))

    pr_res = await db.execute(
        text("""
            SELECT 
                pr.fecha_programada as fecha_efectiva,
                COALESCE(SUM(pri.monto_programado), 0) as total_pr
            FROM payment_run_items pri
            JOIN payment_runs pr ON pr.id = pri.payment_run_id
            WHERE pr.company_id = :cid
              AND pr.estado IN ('borrador', 'pendiente', 'en_revision')
              AND pri.estado = 'pendiente'
            GROUP BY pr.fecha_programada
        """),
        {"cid": cid},
    )
    for r in pr_res.fetchall():
        f_pr = r.fecha_efectiva if r.fecha_efectiva and r.fecha_efectiva >= today else today
        ops_por_dia[f_pr] += Decimal(str(r.total_pr))

    # 7. Cartera de Cheques Emitidos al Cobro
    cheques_res = await db.execute(
        select(Cheque.fecha_pago, func.coalesce(func.sum(Cheque.monto), 0)).where(
            Cheque.company_id == cid,
            Cheque.tipo_cheque == "emitido",
            Cheque.estado == "pendiente",
        ).group_by(Cheque.fecha_pago)
    )
    cheques_por_dia = defaultdict(Decimal)
    for r in cheques_res.fetchall():
        f_ch = r[0] if r[0] and r[0] >= today else today
        cheques_por_dia[f_ch] += Decimal(str(r[1]))

    # 8. Nómina / Sueldok (estimación quincenal y fin de mes)
    nomina_res = await db.execute(
        text("""
            SELECT COALESCE(MAX(total_neto), 0)
            FROM payroll_dossiers
            WHERE company_id = :cid
              AND estado != 'anulado'
        """),
        {"cid": cid},
    )
    nomina_mensual_base = Decimal(str(nomina_res.scalar() or "0"))
    if nomina_mensual_base < Decimal("20000000"):
        exp_nom_res = await db.execute(
            text("""
                SELECT COALESCE(SUM(monto), 0)
                FROM expenses
                WHERE company_id = :cid
                  AND (descripcion ILIKE '%nomina%' OR descripcion ILIKE '%sueldo%')
                  AND fecha_gasto >= NOW() - INTERVAL '30 days'
            """),
            {"cid": cid},
        )
        nomina_mensual_base = Decimal(str(exp_nom_res.scalar() or "45000000"))

    # 9. OPEX Basal Diario
    opex_res = await db.execute(
        text("""
            SELECT COALESCE(SUM(monto), 0) / 30.0
            FROM expenses
            WHERE company_id = :cid
              AND (es_pago_proveedor IS FALSE OR es_pago_proveedor IS NULL)
              AND (descripcion NOT ILIKE '%nomina%' AND descripcion NOT ILIKE '%sueldo%')
              AND fecha_gasto >= NOW() - INTERVAL '30 days'
        """),
        {"cid": cid},
    )
    opex_diario_estimado = Decimal(str(round(opex_res.scalar() or Decimal("2000000"), 0)))

    # 10. Proyección día a día
    proyecciones: list[dict[str, Any]] = []
    saldo_acumulado = disponibilidad_total
    dias_nombres = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
    nc_restante = total_nc_acuerdos

    for i in range(dias):
        fecha_i = today + timedelta(days=i)
        dow = fecha_i.isoweekday()
        nombre_dow = dias_nombres[dow - 1]
        es_habil = (dow <= 5)

        # Ventas Contado
        venta_base = dow_avg.get(dow, promedio_global)
        ingreso_contado = (venta_base * ratio_contado).quantize(Decimal("1"))

        # Acreditaciones Diferidas que caen en este día (+48h hábiles)
        credito_proy = (venta_base * ratio_credito).quantize(Decimal("1"))
        pix_proy = (venta_base * ratio_pix).quantize(Decimal("1"))
        f_acred_futura = _add_business_days(fecha_i, 2)
        acreditaciones_por_dia[f_acred_futura]["credito"] += credito_proy
        acreditaciones_por_dia[f_acred_futura]["pix"] += pix_proy

        acred_hoy_credito = acreditaciones_por_dia[fecha_i]["credito"]
        acred_hoy_pix = acreditaciones_por_dia[fecha_i]["pix"]
        total_acreditaciones_diferidas = acred_hoy_credito + acred_hoy_pix

        # Egresos
        egreso_fila_proveedores = ops_por_dia[fecha_i]
        egreso_cheques = cheques_por_dia[fecha_i]

        nc_aplicada_hoy = Decimal("0")
        if egreso_fila_proveedores > 0 and nc_restante > 0:
            nc_aplicada_hoy = min(egreso_fila_proveedores, nc_restante)
            nc_restante -= nc_aplicada_hoy

        egreso_nomina = Decimal("0")
        if fecha_i.day in (15, 16) and es_habil:
            egreso_nomina = (nomina_mensual_base * Decimal("0.40")).quantize(Decimal("1"))
        elif (fecha_i + timedelta(days=1)).month != fecha_i.month and es_habil:
            egreso_nomina = (nomina_mensual_base * Decimal("0.60")).quantize(Decimal("1"))

        egreso_impuestos = Decimal("0")
        if fecha_i.day in (20, 21) and es_habil:
            egreso_impuestos = Decimal("15000000")

        egreso_opex = opex_diario_estimado

        total_ingresos = ingreso_contado + total_acreditaciones_diferidas + nc_aplicada_hoy
        total_egresos = egreso_fila_proveedores + egreso_cheques + egreso_nomina + egreso_impuestos + egreso_opex - nc_aplicada_hoy
        flujo_neto = total_ingresos - total_egresos
        saldo_final = saldo_acumulado + flujo_neto
        disponible_libre = max(Decimal("0"), saldo_final - colchon_dec)

        proyecciones.append({
            "fecha": fecha_i.isoformat(),
            "dia_semana": nombre_dow,
            "es_habil": es_habil,
            "saldo_inicial": float(saldo_acumulado),
            "ingresos": {
                "ventas_contado": float(ingreso_contado),
                "acreditaciones_credito_48h": float(acred_hoy_credito),
                "acreditaciones_pix_48h": float(acred_hoy_pix),
                "total_diferido_48h": float(total_acreditaciones_diferidas),
                "nc_acuerdos_aplicadas": float(nc_aplicada_hoy),
                "total_ingresos": float(total_ingresos),
            },
            "egresos": {
                "proveedores_fila_pago": float(egreso_fila_proveedores),
                "cheques_al_cobro": float(egreso_cheques),
                "salarios_nomina": float(egreso_nomina),
                "impuestos_tasas": float(egreso_impuestos),
                "opex_gastos_basales": float(egreso_opex),
                "total_egresos": float(total_egresos),
            },
            "flujo_neto": float(flujo_neto),
            "saldo_final_proyectado": float(saldo_final),
            "colchon_minimo": float(colchon_dec),
            "disponible_libre_para_compromisos": float(disponible_libre),
        })

        saldo_acumulado = saldo_final

    dias_count = len(proyecciones) or 1
    prom_ingresos = sum(d["ingresos"]["total_ingresos"] for d in proyecciones) / dias_count
    prom_egresos = sum(d["egresos"]["total_egresos"] for d in proyecciones) / dias_count
    prom_disponible = sum(d["disponible_libre_para_compromisos"] for d in proyecciones) / dias_count

    dia_critico = min(proyecciones, key=lambda x: x["saldo_final_proyectado"]) if proyecciones else None

    return {
        "resumen": {
            "disponibilidad_total_hoy": float(disponibilidad_total),
            "saldo_bancos_pyg": float(saldo_bancos),
            "saldo_boveda_pyg": float(saldo_boveda),
            "promedio_diario_ventas_contado": round(prom_ingresos * float(ratio_contado), 0),
            "promedio_diario_acreditaciones_48h": round(prom_ingresos * float(ratio_credito + ratio_pix), 0),
            "promedio_diario_egresos_comprometidos": round(prom_egresos, 0),
            "promedio_diario_disponible_libre": round(prom_disponible, 0),
            "colchon_seguridad": float(colchon_dec),
            "total_nc_acuerdos_disponible": float(total_nc_acuerdos),
            "qty_nc_acuerdos": qty_nc_acuerdos,
            "dia_critico": {
                "fecha": dia_critico["fecha"] if dia_critico else None,
                "dia_semana": dia_critico["dia_semana"] if dia_critico else None,
                "saldo_proyectado": dia_critico["saldo_final_proyectado"] if dia_critico else 0,
                "disponible_libre": dia_critico["disponible_libre_para_compromisos"] if dia_critico else 0,
            } if dia_critico else None,
        },
        "dias": proyecciones,
    }


# ── Budgets ────────────────────────────────────────────────────────────────────

async def create_budget(db: AsyncSession, data: BudgetCreate) -> Budget:
    budget = Budget(
        company_id=data.company_id,
        nombre=data.nombre,
        periodo=data.periodo,
        categoria=data.categoria,
        monto_presupuestado=data.monto_presupuestado,
        monto_ejecutado=Decimal("0"),
        monto_disponible=data.monto_presupuestado,
        area=data.area,
        tipo=data.tipo,
    )
    db.add(budget)
    await db.flush()
    await db.refresh(budget)
    return budget


async def list_budgets(db: AsyncSession, company_id: str, periodo: str | None = None, area: str | None = None) -> list[Budget]:
    query = select(Budget).where(Budget.company_id == uuid.UUID(company_id))
    if periodo:
        query = query.where(Budget.periodo == periodo)
    if area:
        query = query.where(Budget.area == area)
    query = query.order_by(Budget.periodo.desc(), Budget.area)
    result = await db.execute(query)
    return list(result.scalars().all())


async def get_budget(db: AsyncSession, budget_id: str) -> Budget | None:
    result = await db.execute(select(Budget).where(Budget.id == uuid.UUID(budget_id)))
    return result.scalar_one_or_none()


async def update_budget(db: AsyncSession, budget_id: str, data: BudgetUpdate) -> Budget | None:
    budget = await get_budget(db, budget_id)
    if not budget:
        return None
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(budget, key, value)
    if data.monto_presupuestado is not None:
        budget.monto_disponible = data.monto_presupuestado - (budget.monto_ejecutado or Decimal("0"))
    await db.flush()
    await db.refresh(budget)
    return budget


async def delete_budget(db: AsyncSession, budget_id: str) -> bool:
    budget = await get_budget(db, budget_id)
    if not budget:
        return False
    await db.delete(budget)
    await db.flush()
    return True


async def get_budget_vs_actual(db: AsyncSession, company_id: str, periodo: str) -> list[dict]:
    cid = uuid.UUID(company_id)

    budgets_result = await db.execute(
        select(Budget).where(Budget.company_id == cid, Budget.periodo == periodo)
    )
    budgets = list(budgets_result.scalars().all())

    year_month = periodo.split("-")
    year = int(year_month[0])
    month = int(year_month[1])
    start_date = date(year, month, 1)
    if month == 12:
        end_date = date(year + 1, 1, 1)
    else:
        end_date = date(year, month + 1, 1)

    ap_result = await db.execute(
        select(func.coalesce(func.sum(SupplierInvoice.total), 0)).where(
            SupplierInvoice.company_id == cid,
            SupplierInvoice.fecha_emision >= start_date,
            SupplierInvoice.fecha_emision < end_date,
        )
    )
    ap_total = Decimal(str(ap_result.scalar() or "0"))

    from api.src.petty_cash.models import Expense
    expense_result = await db.execute(
        select(func.coalesce(func.sum(Expense.monto), 0)).where(
            Expense.company_id == cid,
            Expense.fecha_gasto >= start_date,
            Expense.fecha_gasto < end_date,
        )
    )
    expense_total = Decimal(str(expense_result.scalar() or "0"))

    result = []
    for b in budgets:
        actual = ap_total if b.tipo == "egreso" and b.categoria == "proveedores" else expense_total
        b.monto_ejecutado = actual
        b.monto_disponible = b.monto_presupuestado - actual
        pct = round(float(actual) / float(b.monto_presupuestado) * 100, 1) if b.monto_presupuestado else 0
        result.append({
            "budget_id": str(b.id),
            "nombre": b.nombre,
            "periodo": b.periodo,
            "categoria": b.categoria,
            "area": b.area,
            "monto_presupuestado": b.monto_presupuestado,
            "monto_ejecutado": actual,
            "monto_disponible": b.monto_presupuestado - actual,
            "porcentaje_ejecutado": Decimal(str(pct)),
        })

    await db.flush()
    return result


async def get_budget_summary(db: AsyncSession, company_id: str, year: int) -> list[dict]:
    cid = uuid.UUID(company_id)

    budgets_result = await db.execute(
        select(Budget).where(
            Budget.company_id == cid,
            Budget.periodo.like(f"{year}-%"),
        )
    )
    budgets = list(budgets_result.scalars().all())

    summary: dict[str, dict] = {}
    for b in budgets:
        area = b.area or "general"
        if area not in summary:
            summary[area] = {
                "area": area,
                "total_presupuestado": Decimal("0"),
                "total_ejecutado": Decimal("0"),
                "total_disponible": Decimal("0"),
                "budgets": 0,
            }
        summary[area]["total_presupuestado"] += b.monto_presupuestado
        summary[area]["total_ejecutado"] += b.monto_ejecutado or Decimal("0")
        summary[area]["total_disponible"] += b.monto_disponible or Decimal("0")
        summary[area]["budgets"] += 1

    return list(summary.values())


# ── Payment Runs ───────────────────────────────────────────────────────────────

async def get_payable_invoices(db: AsyncSession, company_id: str, supplier_id: str | None = None, hasta: date | None = None) -> list[dict]:
    """Candidatas para armar un lote de pago a mano (Cuentas por Pagar Fase
    2) -- no crea nada, solo lista. Reemplaza la auto-seleccion ciega que
    tenia create_payment_run (agarraba TODAS las vencidas de una, sin que
    nadie eligiera nada)."""
    cid = company_id if isinstance(company_id, uuid.UUID) else uuid.UUID(str(company_id))
    query = select(SupplierInvoice).where(
        SupplierInvoice.company_id == cid,
        SupplierInvoice.estado.in_(["pendiente", "aprobada", "parcial"]),
        or_(
            SupplierInvoice.bloqueada_para_pago == False,
            SupplierInvoice.bloqueada_para_pago.is_(None),
        ),
        SupplierInvoice.saldo_pendiente > 0,
    )
    if supplier_id:
        query = query.where(SupplierInvoice.supplier_id == uuid.UUID(str(supplier_id)))
    if hasta:
        query = query.where(SupplierInvoice.fecha_vencimiento <= hasta)
    query = query.order_by(SupplierInvoice.fecha_vencimiento.asc())
    result = await db.execute(query)
    invoices = list(result.scalars().all())

    supplier_ids = {i.supplier_id for i in invoices}
    sup_map = {}
    if supplier_ids:
        sup_result = await db.execute(select(Supplier).where(Supplier.id.in_(supplier_ids)))
        sup_map = {s.id: s.razon_social for s in sup_result.scalars().all()}

    po_ids = {i.purchase_order_id for i in invoices if i.purchase_order_id}
    po_map = {}
    if po_ids:
        po_result = await db.execute(select(PurchaseOrder.id, PurchaseOrder.numero).where(PurchaseOrder.id.in_(po_ids)))
        po_map = {row.id: row.numero for row in po_result.all()}

    rc_ids = {i.receipt_id for i in invoices if i.receipt_id}
    rc_map = {}
    if rc_ids:
        rc_result = await db.execute(select(PurchaseReceipt.id, PurchaseReceipt.numero).where(PurchaseReceipt.id.in_(rc_ids)))
        rc_map = {row.id: row.numero for row in rc_result.all()}

    # Vincular Notas de Crédito y Solicitudes de NC con la función canónica
    await enrich_invoices_with_nc_and_snc(db, cid, invoices)

    today = _today()
    return [
        {
            "id": str(i.id),
            "numero_factura": i.numero_factura,
            "timbrado": i.timbrado,
            "supplier_id": str(i.supplier_id),
            "supplier_nombre": sup_map.get(i.supplier_id, "Desconocido"),
            "purchase_order_id": str(i.purchase_order_id) if i.purchase_order_id else None,
            "purchase_order_numero": po_map.get(i.purchase_order_id),
            "receipt_id": str(i.receipt_id) if i.receipt_id else None,
            "receipt_numero": rc_map.get(i.receipt_id),
            "fecha_emision": i.fecha_emision.isoformat() if i.fecha_emision else None,
            "fecha_vencimiento": i.fecha_vencimiento.isoformat(),
            "total": float(i.total) if i.total is not None else 0,
            "saldo_pendiente": float(i.saldo_pendiente) if i.saldo_pendiente is not None else 0,
            "moneda": i.moneda,
            "tipo_cambio": float(i.tipo_cambio) if i.tipo_cambio is not None else 1,
            "total_brl": float(i.total_brl) if i.total_brl is not None else None,
            "saldo_pendiente_brl": float(i.saldo_pendiente_brl) if i.saldo_pendiente_brl is not None else None,
            "tipo_comprobante": i.tipo_comprobante or "factura",
            "concepto": i.concepto,
            "notas_credito": getattr(i, "notas_credito", []),
            "solicitudes_nc": getattr(i, "solicitudes_nc", []),
            "dias_vencido": (today - i.fecha_vencimiento).days if i.fecha_vencimiento < today else 0,
        }
        for i in invoices
    ]


async def create_payment_run(db: AsyncSession, data: PaymentRunCreate) -> PaymentRun | dict:
    """Crea un lote de pago SOLO con las facturas que el usuario eligio a
    mano (data.invoice_ids) y que estén en estado pendiente/aprobada/parcial y NO bloqueadas
    por falta de Nota de Crédito o discrepancias en muelle."""
    invoices_result = await db.execute(
        select(SupplierInvoice).where(
            SupplierInvoice.id.in_(data.invoice_ids),
            SupplierInvoice.company_id == data.company_id,
            SupplierInvoice.estado.in_(["pendiente", "aprobada", "parcial"]),
            or_(
                SupplierInvoice.bloqueada_para_pago == False,
                SupplierInvoice.bloqueada_para_pago.is_(None),
            ),
            SupplierInvoice.saldo_pendiente > 0,
        )
    )
    invoices = list(invoices_result.scalars().all())
    if not invoices:
        return {"error": "Ninguna de las facturas seleccionadas es válida para pago (deben tener saldo pendiente y sin retenciones pendientes)."}


    run = PaymentRun(
        company_id=data.company_id,
        nombre=data.nombre,
        fecha_programada=data.fecha_programada,
        estado="borrador",
        metodo_pago=data.metodo_pago,
        bank_account_id=data.bank_account_id,
        total_monto=Decimal("0"),
    )
    db.add(run)
    await db.flush()

    total = Decimal("0")
    for inv in invoices:
        monto = inv.saldo_pendiente or Decimal("0")
        item = PaymentRunItem(
            payment_run_id=run.id,
            invoice_id=inv.id,
            supplier_id=inv.supplier_id,
            monto_programado=monto,
            estado="pendiente",
        )
        db.add(item)
        total += monto

    run.total_monto = total
    await db.flush()
    await db.refresh(run)
    return run


async def execute_payment_run(db: AsyncSession, run_id: str, user_id: str | None = None) -> PaymentRun | None:
    result = await db.execute(select(PaymentRun).where(PaymentRun.id == uuid.UUID(run_id)))
    run = result.scalar_one_or_none()
    if not run or run.estado != "borrador":
        return None

    items_result = await db.execute(
        select(PaymentRunItem).where(PaymentRunItem.payment_run_id == uuid.UUID(run_id))
    )
    items = list(items_result.scalars().all())

    for item in items:
        if item.estado != "pendiente":
            continue
        inv_result = await db.execute(select(SupplierInvoice).where(SupplierInvoice.id == item.invoice_id))
        inv = inv_result.scalar_one_or_none()
        if not inv:
            continue

        monto = item.monto_programado
        if monto > inv.saldo_pendiente:
            monto = inv.saldo_pendiente

        payment = SupplierInvoicePayment(
            invoice_id=inv.id,
            payment_method=run.metodo_pago or "transferencia",
            monto=monto,
            fecha_pago=run.fecha_programada,
            referencia=f"Lote: {run.nombre}",
            bank_account_id=run.bank_account_id,
            estado="pendiente",
        )
        db.add(payment)

        inv.saldo_pendiente -= monto
        item.monto_pagado = monto
        item.estado = "pagado"

        if inv.saldo_pendiente <= 0:
            inv.saldo_pendiente = Decimal("0")
            inv.estado = "pagada"
        else:
            inv.estado = "parcial"

    run.estado = "ejecutado"
    run.approved_by = uuid.UUID(user_id) if user_id else None
    await db.flush()
    await db.refresh(run)
    return run


async def list_payment_runs(db: AsyncSession, company_id: str) -> list[PaymentRun]:
    result = await db.execute(
        select(PaymentRun).where(
            PaymentRun.company_id == uuid.UUID(company_id)
        ).order_by(PaymentRun.created_at.desc())
    )
    return list(result.scalars().all())


async def get_payment_run(db: AsyncSession, run_id: str) -> PaymentRun | None:
    result = await db.execute(select(PaymentRun).where(PaymentRun.id == uuid.UUID(run_id)))
    return result.scalar_one_or_none()


async def get_payment_run_with_items(db: AsyncSession, run_id: str) -> dict | None:
    """Devuelve un dict plano (no el objeto ORM con .items reasignado) --
    PaymentRun.items es una relationship() de SQLAlchemy de verdad, y
    pisarla a mano (run.items = [...]) dispara su maquinaria de tracking de
    coleccion, que intenta un lazy-load fuera del contexto async/greenlet
    de FastAPI al serializar la respuesta ("greenlet_spawn has not been
    called"). Construir el dict a mano lo evita del todo."""
    result = await db.execute(select(PaymentRun).where(PaymentRun.id == uuid.UUID(run_id)))
    run = result.scalar_one_or_none()
    if not run:
        return None

    items_result = await db.execute(
        select(PaymentRunItem).where(PaymentRunItem.payment_run_id == uuid.UUID(run_id))
    )
    items = list(items_result.scalars().all())

    numero_map, sup_map = {}, {}
    if items:
        inv_result = await db.execute(
            select(SupplierInvoice.id, SupplierInvoice.numero_factura).where(
                SupplierInvoice.id.in_({i.invoice_id for i in items})
            )
        )
        numero_map = {row.id: row.numero_factura for row in inv_result.all()}

        sup_result = await db.execute(
            select(Supplier.id, Supplier.razon_social).where(
                Supplier.id.in_({i.supplier_id for i in items})
            )
        )
        sup_map = {row.id: row.razon_social for row in sup_result.all()}

    return {
        "id": run.id, "company_id": run.company_id, "nombre": run.nombre,
        "fecha_programada": run.fecha_programada, "total_monto": run.total_monto,
        "estado": run.estado, "metodo_pago": run.metodo_pago, "bank_account_id": run.bank_account_id,
        "created_by": run.created_by, "approved_by": run.approved_by,
        "created_at": run.created_at, "updated_at": run.updated_at,
        "items": [
            {
                "id": i.id, "payment_run_id": i.payment_run_id, "invoice_id": i.invoice_id,
                "supplier_id": i.supplier_id, "supplier_nombre": sup_map.get(i.supplier_id),
                "numero_factura": numero_map.get(i.invoice_id),
                "monto_programado": i.monto_programado, "monto_pagado": i.monto_pagado,
                "estado": i.estado, "created_at": i.created_at,
            }
            for i in items
        ],
    }


# ── Consolidated Dashboard ─────────────────────────────────────────────────────

async def get_financial_dashboard(db: AsyncSession, company_id: str) -> dict:
    ap = await get_ap_dashboard(db, company_id)
    cash_flow = await get_cash_flow_dashboard(db, company_id)

    from sqlalchemy import text as _text
    ar_result = await db.execute(
        _text("""
            SELECT COALESCE(SUM(saldo_pendiente), 0) FROM accounts_receivable
            WHERE company_id = :company_id AND estado = 'pendiente'
        """),
        {"company_id": company_id},
    )
    ar_total = Decimal(str(ar_result.scalar() or "0"))

    ap_total = ap["total_pendiente"]

    budgets_result = await db.execute(
        select(Budget).where(Budget.company_id == uuid.UUID(company_id))
    )
    budgets = list(budgets_result.scalars().all())
    budget_list = []
    for b in budgets:
        pct = round(float(b.monto_ejecutado or 0) / float(b.monto_presupuestado or 1) * 100, 1)
        budget_list.append({
            "id": str(b.id),
            "nombre": b.nombre,
            "periodo": b.periodo,
            "presupuestado": b.monto_presupuestado,
            "ejecutado": b.monto_ejecutado,
            "porcentaje": pct,
        })

    liquidity_ratio = round(float(ar_total) / float(ap_total), 2) if ap_total else 999.0
    rotacion_cartera = 30.0
    rotacion_proveedores = 30.0

    return {
        "ap_dashboard": ap,
        "ar_summary": {"total_por_cobrar": ar_total},
        "cash_flow": cash_flow,
        "budget_summary": budget_list,
        "liquidity_ratio": liquidity_ratio,
        "rotacion_cartera_dias": rotacion_cartera,
        "rotacion_proveedores_dias": rotacion_proveedores,
    }


async def get_financial_ratios(db: AsyncSession, company_id: str) -> dict:
    cid = uuid.UUID(company_id)

    ap_total = await db.execute(
        select(func.coalesce(func.sum(SupplierInvoice.saldo_pendiente), 0)).where(
            SupplierInvoice.company_id == cid,
            SupplierInvoice.estado.in_(["pendiente", "aprobada", "parcial"]),
        )
    )
    ap_val = Decimal(str(ap_total.scalar() or "0"))

    from sqlalchemy import text as _text
    ar_total = await db.execute(
        _text("""
            SELECT COALESCE(SUM(saldo_pendiente), 0) FROM accounts_receivable
            WHERE company_id = :company_id AND estado = 'pendiente'
        """),
        {"company_id": str(cid)},
    )
    ar_val = Decimal(str(ar_total.scalar() or "0"))

    bank_result = await db.execute(
        select(func.coalesce(func.sum(BankAccount.saldo_actual), 0)).where(
            BankAccount.company_id == cid, BankAccount.activo == True, BankAccount.moneda == "PYG",
        )
    )
    # Solo PYG -- ver nota en get_cash_flow_dashboard.
    cash_val = Decimal(str(bank_result.scalar() or "0"))

    liquidity_ratio = round(float(cash_val + ar_val) / float(ap_val), 2) if ap_val else 999.0
    quick_ratio = round(float(cash_val) / float(ap_val), 2) if ap_val else 999.0

    from api.src.sales.models import Sale
    ventas_result = await db.execute(
        select(func.coalesce(func.sum(Sale.total), 0)).where(
            Sale.estado != "cancelado",
            Sale.company_id == cid,
            Sale.fecha >= (_today() - timedelta(days=365)),
        )
    )
    ventas_anuales = float(ventas_result.scalar() or "0")
    rotacion_cartera = round(365 / (ventas_anuales / float(ar_val)), 1) if ventas_anuales > 0 and ar_val > 0 else 0.0

    compras_result = await db.execute(
        select(func.coalesce(func.sum(SupplierInvoice.total), 0)).where(
            SupplierInvoice.company_id == cid,
            SupplierInvoice.fecha_emision >= (_today() - timedelta(days=365)),
        )
    )
    compras_anuales = float(compras_result.scalar() or "0")
    rotacion_proveedores = round(365 / (compras_anuales / float(ap_val)), 1) if compras_anuales > 0 and ap_val > 0 else 0.0

    ciclo_efectivo = round(rotacion_cartera - rotacion_proveedores, 1)

    return {
        "liquidity_ratio": liquidity_ratio,
        "quick_ratio": quick_ratio,
        "rotacion_cartera_dias": rotacion_cartera,
        "rotacion_proveedores_dias": rotacion_proveedores,
        "ciclo_efectivo_dias": ciclo_efectivo,
        "ap_total": ap_val,
        "ar_total": ar_val,
    }


_CREDIT_NOTE_UPLOAD_DIR = Path(__file__).resolve().parents[3] / "uploads" / "credit_notes"
_CREDIT_NOTE_ALLOWED_EXTS = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}
_CREDIT_NOTE_MAX_SIZE = 15 * 1024 * 1024  # 15MB


def save_credit_note_attachment(content: bytes, filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in _CREDIT_NOTE_ALLOWED_EXTS:
        raise ValueError(f"Extensión no permitida: '{ext}'. Se aceptan PDF e imágenes (.pdf, .jpg, .png, .webp)")
    if len(content) > _CREDIT_NOTE_MAX_SIZE:
        raise ValueError("El archivo supera el tamaño máximo permitido (15MB)")
    if len(content) == 0:
        raise ValueError("El archivo está vacío")

    _CREDIT_NOTE_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    unique_name = f"nc_{uuid.uuid4()}{ext}"
    (_CREDIT_NOTE_UPLOAD_DIR / unique_name).write_bytes(content)
    return f"/uploads/credit_notes/{unique_name}"


async def list_supplier_credit_notes(db: AsyncSession, company_id: str, supplier_id: str | None = None, solo_pendientes: bool = False, limit: int | None = None) -> list[dict]:
    cid = company_id if isinstance(company_id, uuid.UUID) else uuid.UUID(str(company_id))
    query = select(SupplierCreditNote, Supplier.razon_social).join(
        Supplier, Supplier.id == SupplierCreditNote.supplier_id, isouter=True
    ).where(SupplierCreditNote.company_id == cid, SupplierCreditNote.cancelado == False)
    if solo_pendientes:
        query = query.where(SupplierCreditNote.saldo_disponible > 0)
    if supplier_id and str(supplier_id).strip() and str(supplier_id).strip().lower() not in ("undefined", "null", "none"):
        try:
            sid = supplier_id if isinstance(supplier_id, uuid.UUID) else uuid.UUID(str(supplier_id).strip())
            query = query.where(SupplierCreditNote.supplier_id == sid)
        except (ValueError, TypeError):
            pass
    query = query.order_by(SupplierCreditNote.fecha.desc())
    if limit is not None:
        query = query.limit(limit)
    result = await db.execute(query)
    return [
        {
            "id": str(note.id),
            "supplier_id": str(note.supplier_id),
            "supplier_nombre": razon_social,
            "numero": note.numero,
            "numero_factura_origen": note.numero_factura_origen,
            "timbrado": note.timbrado,
            "fecha": note.fecha.isoformat(),
            "fecha_recepcion": note.fecha_recepcion.isoformat() if getattr(note, "fecha_recepcion", None) else None,
            "motivo": note.motivo,
            "motivo_categoria": note.motivo_categoria or "devolucion_rotura",
            "impacto_contable": note.impacto_contable or "otros_ingresos",
            "archivo_adjunto_path": note.archivo_adjunto_path,
            "monto": float(note.monto),
            "saldo_disponible": float(note.saldo_disponible if note.saldo_disponible is not None else note.monto),
            "moneda": note.moneda,
            "observaciones": note.observaciones,
        }
        for note, razon_social in result.all()
    ]


async def create_supplier_credit_note(db: AsyncSession, company_id: str, data: SupplierCreditNoteCreate) -> dict:
    cid = uuid.UUID(company_id)
    sid = uuid.UUID(data.supplier_id)
    
    # Verificar proveedor
    res_sup = await db.execute(select(Supplier).where(Supplier.id == sid, Supplier.company_id == cid))
    supplier = res_sup.scalar_one_or_none()
    if not supplier:
        raise ValueError("Proveedor no encontrado o no pertenece a la empresa")

    monto_dec = Decimal(str(data.monto))
    if monto_dec <= 0:
        raise ValueError("El monto de la Nota de Crédito debe ser mayor a 0")

    num_clean = data.numero.strip()
    timbrado_clean = data.timbrado.strip() if data.timbrado else None

    # Blindaje anti-duplicados: verificar unicidad por (supplier, numero, timbrado)
    # consistente con el unique index uq_supplier_credit_notes_numero_timbrado
    dup_q = (
        select(SupplierCreditNote.id)
        .where(
            SupplierCreditNote.company_id == cid,
            SupplierCreditNote.supplier_id == sid,
            SupplierCreditNote.numero == num_clean,
            SupplierCreditNote.cancelado.is_(False),
        )
    )
    if timbrado_clean:
        dup_q = dup_q.where(SupplierCreditNote.timbrado == timbrado_clean)
    dup_res = await db.execute(dup_q)
    if dup_res.scalar_one_or_none():
        raise ValueError(
            f"La Nota de Crédito N° {num_clean}"
            + (f" (Timbrado {timbrado_clean})" if timbrado_clean else "")
            + " ya se encuentra registrada para este proveedor."
        )

    note = SupplierCreditNote(
        company_id=cid,
        supplier_id=sid,
        numero=num_clean,
        numero_factura_origen=data.numero_factura_origen.strip() if data.numero_factura_origen else None,
        timbrado=timbrado_clean,
        fecha=data.fecha,
        fecha_recepcion=data.fecha_recepcion or data.fecha,
        motivo=data.motivo.strip(),
        motivo_categoria=data.motivo_categoria or "devolucion_rotura",
        impacto_contable=data.impacto_contable or "otros_ingresos",
        archivo_adjunto_path=data.archivo_adjunto_path,
        monto=monto_dec,
        saldo_disponible=monto_dec,
        moneda=data.moneda or "PYG",
        observaciones=data.observaciones,
        cancelado=False,
    )
    db.add(note)
    await db.flush()

    # Si se especificó factura de origen, auto-aplicar de inmediato para mantener
    # la consistencia entre el monto original inmutable de la factura y su saldo neto pagable
    if note.numero_factura_origen:
        inv_q = select(SupplierInvoice).where(
            SupplierInvoice.company_id == cid,
            SupplierInvoice.supplier_id == sid,
            SupplierInvoice.numero_factura == note.numero_factura_origen,
            SupplierInvoice.estado.in_(["pendiente", "aprobada", "parcial", "retenida_discrepancia"])
        )
        inv_res = await db.execute(inv_q)
        target_inv = inv_res.scalar_one_or_none()
        if target_inv and (target_inv.saldo_pendiente or Decimal("0")) > Decimal("0"):
            monto_auto_aplicar = min(note.monto, target_inv.saldo_pendiente)
            note.saldo_disponible = max(Decimal("0"), note.monto - monto_auto_aplicar)
            target_inv.saldo_pendiente = max(Decimal("0"), target_inv.saldo_pendiente - monto_auto_aplicar)
            target_inv.monto_retenido_nc = max(Decimal("0"), (target_inv.monto_retenido_nc or Decimal("0")) - monto_auto_aplicar)
            if target_inv.saldo_pendiente <= Decimal("0"):
                target_inv.estado = "pagada"
                target_inv.bloqueada_para_pago = False
                target_inv.requiere_nc = False
            else:
                target_inv.estado = "parcial"
                if target_inv.monto_retenido_nc <= Decimal("0"):
                    target_inv.bloqueada_para_pago = False
                    target_inv.requiere_nc = False

            db.add(SupplierCreditNoteApplication(
                company_id=cid,
                credit_note_id=note.id,
                invoice_id=target_inv.id,
                monto_aplicado=monto_auto_aplicar,
                observaciones=f"Compensación automática por vinculación directa a factura {target_inv.numero_factura}",
            ))

    await db.commit()
    await db.refresh(note)

    return {
        "id": str(note.id),
        "supplier_id": str(note.supplier_id),
        "supplier_nombre": supplier.razon_social,
        "numero": note.numero,
        "numero_factura_origen": note.numero_factura_origen,
        "timbrado": note.timbrado,
        "fecha": note.fecha.isoformat(),
        "fecha_recepcion": note.fecha_recepcion.isoformat() if note.fecha_recepcion else None,
        "motivo": note.motivo,
        "motivo_categoria": note.motivo_categoria,
        "impacto_contable": note.impacto_contable,
        "archivo_adjunto_path": note.archivo_adjunto_path,
        "monto": float(note.monto),
        "saldo_disponible": float(note.saldo_disponible),
        "moneda": note.moneda,
        "observaciones": note.observaciones,
    }


async def apply_supplier_credit_note(db: AsyncSession, company_id: str, credit_note_id: str, data: SupplierCreditNoteApply) -> dict:
    cid = uuid.UUID(company_id)
    cn_id = uuid.UUID(credit_note_id)
    inv_id = uuid.UUID(data.invoice_id)
    monto_aplicar = Decimal(str(data.monto))

    if monto_aplicar <= 0:
        raise ValueError("El monto a aplicar debe ser mayor a 0")

    # Obtener Nota de Credito
    res_cn = await db.execute(select(SupplierCreditNote).where(SupplierCreditNote.id == cn_id, SupplierCreditNote.company_id == cid))
    credit_note = res_cn.scalar_one_or_none()
    if not credit_note:
        raise ValueError("Nota de Crédito no encontrada")
    if credit_note.cancelado:
        raise ValueError("La Nota de Crédito está cancelada")

    saldo_nc = Decimal(str(credit_note.saldo_disponible if credit_note.saldo_disponible is not None else credit_note.monto))
    if monto_aplicar > saldo_nc:
        raise ValueError(f"El monto a aplicar ({monto_aplicar:,.0f}) supera el saldo disponible de la Nota de Crédito ({saldo_nc:,.0f})")

    # Obtener Factura
    res_inv = await db.execute(select(SupplierInvoice).where(SupplierInvoice.id == inv_id, SupplierInvoice.company_id == cid))
    invoice = res_inv.scalar_one_or_none()
    if not invoice:
        raise ValueError("Factura de proveedor no encontrada")

    saldo_factura = Decimal(str(invoice.saldo_pendiente or 0))
    if saldo_factura <= 0:
        raise ValueError("La factura seleccionada ya no tiene saldo pendiente")
    if monto_aplicar > saldo_factura:
        raise ValueError(f"El monto a aplicar ({monto_aplicar:,.0f}) supera el saldo pendiente de la Factura ({saldo_factura:,.0f})")

    # Actualizar saldos
    nuevo_saldo_nc = saldo_nc - monto_aplicar
    nuevo_saldo_inv = saldo_factura - monto_aplicar

    credit_note.saldo_disponible = nuevo_saldo_nc
    invoice.saldo_pendiente = max(Decimal("0"), nuevo_saldo_inv)
    invoice.monto_retenido_nc = max(Decimal("0"), (invoice.monto_retenido_nc or Decimal("0")) - monto_aplicar)
    if nuevo_saldo_inv <= 0:
        invoice.estado = "pagada"
        invoice.monto_retenido_nc = Decimal("0")
        invoice.bloqueada_para_pago = False
        invoice.requiere_nc = False
    else:
        invoice.estado = "parcial"
        if invoice.monto_retenido_nc == Decimal("0"):
            invoice.bloqueada_para_pago = False
            invoice.requiere_nc = False

    # Registrar aplicacion
    app_record = SupplierCreditNoteApplication(
        company_id=cid,
        credit_note_id=cn_id,
        invoice_id=inv_id,
        monto_aplicado=monto_aplicar,
        observaciones=data.observaciones,
    )
    db.add(app_record)

    # Sincronización bidireccional con Solicitudes de NC (SNC) pendientes en la factura
    from api.src.purchases.models import SupplierNcRequest
    snc_q = select(SupplierNcRequest).where(
        SupplierNcRequest.invoice_id == inv_id,
        SupplierNcRequest.estado.in_(["pendiente_entrega", "entregada_parcial", "pendiente"])
    )
    snc_res = await db.execute(snc_q)
    pending_sncs = snc_res.scalars().all()
    monto_remanente_aplicado = monto_aplicar
    for snc in pending_sncs:
        if monto_remanente_aplicado <= Decimal("0"):
            break
        nums = [x.strip() for x in (snc.nc_recibida_numero or "").split(",") if x.strip()]
        if credit_note.numero and credit_note.numero not in nums:
            nums.append(credit_note.numero)
        snc.nc_recibida_numero = ", ".join(nums)
        snc.nc_recibida_timbrado = credit_note.timbrado
        snc.nc_recibida_fecha = credit_note.fecha
        snc.resolved_at = datetime.now(timezone.utc)
        snc.observaciones = f"{snc.observaciones or ''} | Aplicación NC {credit_note.numero}".strip()

        monto_previo = Decimal(str(snc.nc_recibida_monto or 0)) if snc.estado == "entregada_parcial" else Decimal("0")
        monto_total_para_snc = monto_previo + monto_remanente_aplicado

        if monto_total_para_snc >= (snc.monto_reclamado or Decimal("0")):
            snc.estado = "resuelta"
            snc.nc_recibida_monto = snc.monto_reclamado
            monto_remanente_aplicado = monto_total_para_snc - (snc.monto_reclamado or Decimal("0"))
        else:
            snc.estado = "entregada_parcial"
            snc.nc_recibida_monto = monto_total_para_snc
            monto_remanente_aplicado = Decimal("0")

    # Si todas las SNCs quedaron resueltas, desbloquear factura para pago
    all_resolved = not any(s.estado in ("pendiente_entrega", "entregada_parcial", "pendiente") for s in pending_sncs)
    if pending_sncs and all_resolved:
        invoice.bloqueada_para_pago = False
        invoice.requiere_nc = False
        invoice.monto_retenido_nc = Decimal("0")
        invoice.motivo_bloqueo = f"Liberada para pago: Compensada con NC N° {credit_note.numero}"

    await db.commit()
    await db.refresh(credit_note)
    await db.refresh(invoice)

    return {
        "success": True,
        "application_id": str(app_record.id),
        "credit_note_id": str(credit_note.id),
        "saldo_disponible_nc": float(nuevo_saldo_nc),
        "invoice_id": str(invoice.id),
        "numero_factura": invoice.numero_factura,
        "saldo_pendiente_factura": float(nuevo_saldo_inv),
        "estado_factura": invoice.estado,
    }


async def archive_supplier_credit_notes_batch(
    db: AsyncSession, company_id: str, credit_note_ids: list[str], motivo: str | None = None
) -> dict:
    """Desvincula / Archiva un conjunto de Notas de Crédito de Proveedor dejando su saldo_disponible en 0
    para que queden registradas como movimiento histórico contable pero no figuren en la cartera activa ni en el monedero.
    """
    if not credit_note_ids:
        return {"success": True, "archivadas": 0, "monto_total": 0, "mensaje": "No se recibieron NCs para archivar."}

    cid = uuid.UUID(company_id)
    cn_uuids = [uuid.UUID(str(x)) for x in credit_note_ids]

    res = await db.execute(
        select(SupplierCreditNote).where(
            SupplierCreditNote.company_id == cid,
            SupplierCreditNote.id.in_(cn_uuids),
            SupplierCreditNote.cancelado == False
        )
    )
    notes = res.scalars().all()

    archivadas = 0
    monto_total_archivado = Decimal("0")
    motivo_texto = motivo or "Liquidado históricamente / Desvinculado de cartera activa"

    for note in notes:
        saldo_previo = Decimal(str(note.saldo_disponible if note.saldo_disponible is not None else note.monto))
        monto_total_archivado += saldo_previo
        note.saldo_disponible = Decimal("0")
        note.observaciones = f"{note.observaciones or ''} | [ARCHIVADO HISTORICO] Saldo {saldo_previo:,.0f} Gs desvinculado: {motivo_texto}".strip()
        archivadas += 1

    await db.commit()

    return {
        "success": True,
        "archivadas": archivadas,
        "monto_total": float(monto_total_archivado),
        "mensaje": f"Se desvincularon exitosamente {archivadas} Notas de Crédito de la cartera activa."
    }


async def list_credit_note_applications(db: AsyncSession, company_id: str, credit_note_id: str | None = None) -> list[dict]:
    cid = uuid.UUID(company_id)
    query = (
        select(
            SupplierCreditNoteApplication,
            SupplierCreditNote.numero.label("numero_nc"),
            SupplierInvoice.numero_factura,
            Supplier.razon_social.label("supplier_nombre"),
        )
        .join(SupplierCreditNote, SupplierCreditNote.id == SupplierCreditNoteApplication.credit_note_id)
        .join(SupplierInvoice, SupplierInvoice.id == SupplierCreditNoteApplication.invoice_id)
        .join(Supplier, Supplier.id == SupplierCreditNote.supplier_id, isouter=True)
        .where(SupplierCreditNoteApplication.company_id == cid)
    )
    if credit_note_id:
        query = query.where(SupplierCreditNoteApplication.credit_note_id == uuid.UUID(credit_note_id))
    query = query.order_by(SupplierCreditNoteApplication.created_at.desc())
    result = await db.execute(query)

    return [
        {
            "id": str(app.id),
            "credit_note_id": str(app.credit_note_id),
            "numero_nc": num_nc,
            "invoice_id": str(app.invoice_id),
            "numero_factura": num_fac,
            "supplier_nombre": sup_nom,
            "monto_aplicado": float(app.monto_aplicado),
            "fecha": app.fecha.isoformat() if app.fecha else None,
            "observaciones": app.observaciones,
        }
        for app, num_nc, num_fac, sup_nom in result.all()
    ]


async def list_supplier_returns(db: AsyncSession, company_id: str, supplier_id: str | None = None, limit: int | None = None) -> list[dict]:
    cid = uuid.UUID(company_id)
    query = select(SupplierReturn, Supplier.razon_social).join(
        Supplier, Supplier.id == SupplierReturn.supplier_id, isouter=True
    ).where(SupplierReturn.company_id == cid)
    if supplier_id:
        query = query.where(SupplierReturn.supplier_id == uuid.UUID(supplier_id))
    query = query.order_by(SupplierReturn.fecha.desc())
    if limit is not None:
        query = query.limit(limit)
    result = await db.execute(query)
    return [
        {
            "id": str(r.id),
            "supplier_id": str(r.supplier_id),
            "supplier_nombre": razon_social,
            "numero_factura_origen": r.numero_factura_origen,
            "numero_nota_credito": r.numero_nota_credito,
            "fecha": r.fecha.isoformat(),
            "monto": float(r.monto),
            "moneda": r.moneda,
            "observaciones": r.observaciones,
            "estado": "anulado" if (r.observaciones and ("[ANULADO]" in r.observaciones or "[ARCHIVADO]" in r.observaciones)) else "pendiente",
        }
        for r, razon_social in result.all()
    ]


async def get_payroll_by_concepto(db: AsyncSession, company_id: str, fecha_desde: date | None = None, fecha_hasta: date | None = None) -> list[dict]:
    cid = uuid.UUID(company_id)
    query = select(
        PayrollMovement.concepto,
        PayrollMovement.es_credito,
        func.count().label("cantidad"),
        func.sum(PayrollMovement.monto).label("monto"),
    ).where(PayrollMovement.company_id == cid)
    if fecha_desde:
        query = query.where(PayrollMovement.fecha >= fecha_desde)
    if fecha_hasta:
        query = query.where(PayrollMovement.fecha <= fecha_hasta)
    query = query.group_by(PayrollMovement.concepto, PayrollMovement.es_credito).order_by(func.sum(PayrollMovement.monto).desc())
    result = await db.execute(query)
    rows = result.all()
    total_creditos = float(sum(r.monto for r in rows if r.es_credito)) or 1
    return [
        {
            "concepto": r.concepto,
            "es_credito": r.es_credito,
            "cantidad": r.cantidad,
            "monto": float(r.monto),
            "porcentaje": round((float(r.monto) / total_creditos) * 100, 1) if r.es_credito else None,
        }
        for r in rows
    ]


async def list_payroll_movements(db: AsyncSession, company_id: str, empleado_nombre: str | None = None, limit: int = 200) -> list[dict]:
    cid = uuid.UUID(company_id)
    query = select(PayrollMovement).where(PayrollMovement.company_id == cid)
    if empleado_nombre:
        query = query.where(PayrollMovement.empleado_nombre.ilike(f"%{empleado_nombre}%"))
    query = query.order_by(PayrollMovement.fecha.desc()).limit(limit)
    result = await db.execute(query)
    return [
        {
            "id": str(m.id),
            "empleado_nombre": m.empleado_nombre,
            "concepto": m.concepto,
            "es_credito": m.es_credito,
            "monto": float(m.monto),
            "fecha": m.fecha.isoformat(),
            "cerrado": m.cerrado,
            "observaciones": m.observaciones,
        }
        for m in result.scalars().all()
    ]


# ── Órdenes de Pago a Proveedores (AP Multifactura & Multimedio) ─────────────

async def _generate_order_number(db: AsyncSession, company_id: uuid.UUID, offset: int = 0) -> str:
    """Genera número correlativo de Orden de Pago con formato OP-YYYYMMDD-XXXX sin saltos ni colisiones."""
    py_tz = ZoneInfo("America/Asuncion")
    today_str = datetime.now(py_tz).strftime("%Y%m%d")
    prefix = f"OP-{today_str}-"
    q = (
        select(SupplierPaymentOrder.numero_orden)
        .where(
            SupplierPaymentOrder.company_id == company_id,
            SupplierPaymentOrder.numero_orden.like(f"{prefix}%")
        )
        .order_by(SupplierPaymentOrder.numero_orden.desc())
        .limit(1)
    )
    last_num = (await db.execute(q)).scalar_one_or_none()
    seq = 0
    if last_num and last_num.startswith(prefix):
        try:
            seq = int(last_num[len(prefix):])
        except (ValueError, IndexError):
            seq = 0
    candidate = seq + 1 + offset

    # Blindaje contra colisiones: verificar que el correlativo no exista en la BD y avanzar si es necesario
    while True:
        num = f"{prefix}{candidate:04d}"
        exists = (
            await db.execute(
                select(SupplierPaymentOrder.id).where(SupplierPaymentOrder.numero_orden == num).limit(1)
            )
        ).scalar_one_or_none()
        if not exists:
            return num
        candidate += 1



async def create_supplier_payment_order(
    db: AsyncSession,
    company_id: str,
    data: SupplierPaymentOrderCreate,
    user_id: str | None = None
) -> dict:
    """Crea una Orden de Pago a Proveedor (AP).
    Permite amortizar una o varias facturas del mismo proveedor.
    Si se incluyen disbursements, se liquida de inmediato en el mismo acto;
    si no, queda en estado 'registrado' para su posterior asignación de medios de pago.
    """
    cid = uuid.UUID(company_id)
    sup_id = data.supplier_id
    subtipo = (data.subtipo or "proveedor").lower().strip()

    supplier = None
    allocations_to_create = []
    diff_redondeo = Decimal("0")
    monto_total = Decimal("0")
    monto_retenido = Decimal("0")
    monto_neto_efectivo = Decimal("0")

    if subtipo == "proveedor":
        # 1. Validar Proveedor
        if not sup_id:
            raise HTTPException(status_code=400, detail="Debe especificar un proveedor para órdenes de tipo 'proveedor'.")
        sup_res = await db.execute(select(Supplier).where(Supplier.id == sup_id, Supplier.company_id == cid))
        supplier = sup_res.scalar_one_or_none()
        if not supplier:
            raise HTTPException(status_code=404, detail="Proveedor no encontrado en esta empresa.")

        if not data.allocations:
            raise HTTPException(status_code=400, detail="Debe incluir al menos una factura a pagar en la orden de proveedor.")

        # 2. Validar Facturas
        inv_ids = [a.invoice_id for a in data.allocations]
        invoices_res = await db.execute(
            select(SupplierInvoice).where(
                SupplierInvoice.id.in_(inv_ids),
                SupplierInvoice.company_id == cid,
                SupplierInvoice.supplier_id == sup_id
            )
        )
        invoices_by_id = {inv.id: inv for inv in invoices_res.scalars().all()}

        if len(invoices_by_id) != len(inv_ids):
            raise HTTPException(
                status_code=400,
                detail="Una o más facturas seleccionadas no pertenecen a este proveedor o no existen."
            )

        auto_redondeo_exceso = Decimal("0")

        for alloc_in in data.allocations:
            inv = invoices_by_id[alloc_in.invoice_id]
            if inv.estado in ("pagada", "cancelada"):
                raise HTTPException(
                    status_code=400,
                    detail=f"La factura {inv.numero_factura} ya se encuentra {inv.estado}."
                )

            aplicado = alloc_in.monto_aplicado
            retencion = alloc_in.monto_retencion or Decimal("0")

            if aplicado <= Decimal("0"):
                raise HTTPException(
                    status_code=400,
                    detail=f"El monto a amortizar de la factura {inv.numero_factura} debe ser mayor a 0."
                )

            if retencion < Decimal("0"):
                raise HTTPException(
                    status_code=400,
                    detail=f"La retención de la factura {inv.numero_factura} no puede ser negativa."
                )

            if retencion > aplicado:
                raise HTTPException(
                    status_code=400,
                    detail=f"La retención (₲ {retencion:,.0f}) no puede superar el monto amortizado (₲ {aplicado:,.0f}) de la factura {inv.numero_factura}."
                )

            total_amortizar = aplicado

            if total_amortizar > inv.saldo_pendiente:
                diff_exceso = total_amortizar - inv.saldo_pendiente
                if diff_exceso <= Decimal("20000") and Decimal(str(getattr(data, "diferencia_redondeo", 0) or 0)) == Decimal("0"):
                    auto_redondeo_exceso += diff_exceso
                    total_amortizar = inv.saldo_pendiente
                    aplicado = inv.saldo_pendiente
                else:
                    raise HTTPException(
                        status_code=400,
                        detail=f"El monto a amortizar (₲ {total_amortizar:,.0f}) supera el saldo pendiente (₲ {inv.saldo_pendiente:,.0f}) de la factura {inv.numero_factura}."
                    )

            saldo_anterior = inv.saldo_pendiente
            saldo_restante = saldo_anterior - total_amortizar

            monto_total += aplicado
            monto_retenido += retencion

            allocations_to_create.append({
                "invoice": inv,
                "monto_aplicado": aplicado,
                "monto_retencion": retencion,
                "saldo_anterior": saldo_anterior,
                "saldo_restante": saldo_restante,
            })

        monto_neto = monto_total - monto_retenido
        if monto_neto < Decimal("0"):
            raise HTTPException(status_code=400, detail="El monto retenido no puede superar el monto total.")

        diff_redondeo = Decimal(str(getattr(data, "diferencia_redondeo", 0) or 0)) + auto_redondeo_exceso
        if diff_redondeo > Decimal("20000"):
            raise HTTPException(
                status_code=400,
                detail=f"El recargo por redondeo a pagar (₲ {diff_redondeo:+,.0f}) supera la tolerancia máxima permitida de +₲ 20.000."
            )

        monto_neto_efectivo = monto_neto + diff_redondeo
        if monto_neto_efectivo < Decimal("0"):
            raise HTTPException(status_code=400, detail="El monto neto a desembolsar no puede ser negativo.")

    else:
        # Subtipos: nomina_salarios, finiquito, anticipo_sueldo, otro
        if sup_id:
            sup_res = await db.execute(select(Supplier).where(Supplier.id == sup_id, Supplier.company_id == cid))
            supplier = sup_res.scalar_one_or_none()

        # Determinar monto neto desde el payload o la suma de desembolsos
        if data.monto_neto is not None and Decimal(str(data.monto_neto)) > Decimal("0"):
            monto_neto_efectivo = Decimal(str(data.monto_neto))
        elif data.disbursements and len(data.disbursements) > 0:
            monto_neto_efectivo = sum(
                Decimal(str(d.monto)) * (d.tipo_cambio or Decimal("1"))
                for d in data.disbursements
            )
        else:
            raise HTTPException(
                status_code=400,
                detail=f"Debe especificar el monto neto o los medios de pago para una orden de tipo '{subtipo}'."
            )

        monto_total = monto_neto_efectivo
        monto_retenido = Decimal("0")

    # 3. Crear Orden de Pago
    num_orden = await _generate_order_number(db, cid)
    benef_nombre = data.beneficiario_nombre or (
        supplier.razon_social if supplier else (
            f"Planilla Salarial {data.periodo_nomina}" if data.periodo_nomina else "Beneficiario RH"
        )
    )
    order = SupplierPaymentOrder(
        company_id=cid,
        supplier_id=sup_id,
        subtipo=subtipo,
        beneficiario_nombre=benef_nombre,
        beneficiario_documento=data.beneficiario_documento or (supplier.ruc if supplier else None),
        periodo_nomina=data.periodo_nomina,
        sueldok_sync_id=data.sueldok_sync_id,
        numero_orden=num_orden,
        fecha_emision=data.fecha_emision or _today(),
        estado=data.estado or "registrado",
        moneda="PYG",
        monto_total=monto_total,
        monto_retenido=monto_retenido,
        monto_neto=monto_neto_efectivo,
        diferencia_cambio=diff_redondeo,
        observaciones=data.observaciones,
        recibo_proveedor=data.recibo_proveedor,
        created_by=uuid.UUID(user_id) if user_id else None,
    )
    db.add(order)
    await db.flush()

    # 4. Crear Allocations
    for item in allocations_to_create:
        db.add(SupplierPaymentOrderAllocation(
            payment_order_id=order.id,
            invoice_id=item["invoice"].id,
            monto_aplicado=item["monto_aplicado"],
            monto_retencion=item["monto_retencion"],
            saldo_anterior=item["saldo_anterior"],
            saldo_restante=item["saldo_restante"],
        ))

    await db.flush()

    # 4.1 Procesar Facturas Legales de Respaldo si fueron informadas
    if data.legal_invoices and len(data.legal_invoices) > 0:
        await _process_payment_order_legal_invoices(
            db=db,
            order=order,
            supplier=supplier,
            legal_invoices=data.legal_invoices,
            allocated_invoices=[item["invoice"] for item in allocations_to_create]
        )

    # 5. Si vinieron medios de pago
    if data.disbursements and len(data.disbursements) > 0:
        if order.estado == "aguardando_pago":
            # Modo pre-asignación / borrador: La orden queda en estado 'aguardando_pago'.
            # Se persisten los medios preliminares (ej. compensación de Notas de Crédito)
            # sin debitar aún bancos ni amortizar facturas de forma definitiva,
            # para que Tesorería complete la liquidación al momento de abonar.
            for d in data.disbursements:
                fp = (d.forma_pago or "").lower().strip()
                tc = d.tipo_cambio or Decimal("1")
                m_pyg = Decimal(str(d.monto)) * tc
                monto_original = Decimal(str(d.monto))

                disb_record = SupplierPaymentOrderDisbursement(
                    payment_order_id=order.id,
                    forma_pago=fp,
                    monto=monto_original,
                    moneda=d.moneda or "PYG",
                    tipo_cambio=tc,
                    monto_pyg=m_pyg,
                    bank_account_id=uuid.UUID(str(d.bank_account_id)) if d.bank_account_id else None,
                    referencia_transferencia=d.referencia_transferencia,
                    cheque_id=uuid.UUID(str(d.cheque_id)) if d.cheque_id else None,
                    numero_cheque=d.numero_cheque,
                    banco_cheque=d.banco_cheque,
                    fecha_cheque_emision=d.fecha_cheque_emision,
                    fecha_cheque_vencimiento=d.fecha_cheque_vencimiento,
                    es_cheque_diferido=d.es_cheque_diferido or False,
                    titular_cheque=d.titular_cheque,
                    petty_cash_fund_id=uuid.UUID(str(d.petty_cash_fund_id)) if d.petty_cash_fund_id else None,
                    credit_note_id=uuid.UUID(str(d.credit_note_id)) if d.credit_note_id else None,
                    comprobante_url=d.comprobante_url,
                    observaciones=d.observaciones,
                )
                db.add(disb_record)
        else:
            disburse_payload = SupplierPaymentOrderDisburse(
                fecha_pago=data.fecha_emision or _today(),
                recibo_proveedor=data.recibo_proveedor,
                observaciones=data.observaciones,
                disbursements=data.disbursements,
                legal_invoices=data.legal_invoices,
                diferencia_redondeo=data.diferencia_redondeo,
            )
            await _execute_disbursements_internal(
                db=db,
                order=order,
                supplier=supplier,
                payload=disburse_payload,
                user_id=user_id,
                user_nombre=None
            )

    await db.commit()
    return await get_supplier_payment_order_detail(db, company_id, str(order.id))


async def _process_payment_order_legal_invoices(
    db: AsyncSession,
    order: SupplierPaymentOrder,
    supplier: Supplier,
    legal_invoices: list[SupplierLegalInvoiceInput] | None,
    allocated_invoices: list[SupplierInvoice] | None = None
) -> None:
    """Procesa facturas fiscales de respaldo asociadas a tickets provisorios (ej. AUTO-REC-...)
    amortizados en la Orden de Pago.
    Registra la factura legal en supplier_invoices (con saldo 0 / pagada),
    enriquece los tickets provisorios con el timbrado y referencia de la factura legal,
    y anota la trazabilidad en la orden.
    """
    if not legal_invoices:
        return

    cid = order.company_id
    sup_id = order.supplier_id

    # Obtener todas las facturas/tickets vinculados a esta orden si no vienen provistos
    if not allocated_invoices:
        alloc_res = await db.execute(
            select(SupplierPaymentOrderAllocation.invoice_id)
            .where(SupplierPaymentOrderAllocation.payment_order_id == order.id)
        )
        inv_ids = [row[0] for row in alloc_res.all()]
        if inv_ids:
            inv_res = await db.execute(
                select(SupplierInvoice).where(SupplierInvoice.id.in_(inv_ids))
            )
            allocated_invoices = list(inv_res.scalars().all())
        else:
            allocated_invoices = []

    tickets_by_id = {inv.id: inv for inv in allocated_invoices}
    notas_op = []

    for leg in legal_invoices:
        num_clean = (leg.numero_factura or "").strip()
        timb_clean = (leg.timbrado or "").strip()
        if not num_clean or not timb_clean:
            continue

        # Determinar qué tickets ampara esta factura legal
        amparados = []
        if leg.ticket_ids:
            amparados = [tickets_by_id[t_id] for t_id in leg.ticket_ids if t_id in tickets_by_id]
        if not amparados:
            # Si no se especificaron ticket_ids específicos, cubre todos los tickets de la orden
            amparados = allocated_invoices

        ticket_numeros = [t.numero_factura for t in amparados]
        tickets_str = ", ".join(ticket_numeros) if ticket_numeros else "N/A"

        # 1. Enriquecer los tickets provisorios
        for ticket in amparados:
            # Si no tiene timbrado legal, asignarle el timbrado de la factura legal
            if not ticket.timbrado or ticket.timbrado in ("S/T", "ST", "0", ""):
                ticket.timbrado = timb_clean

            ref_txt = f"Respaldado con Factura Fiscal: {num_clean} (Timb: {timb_clean}) - OP: {order.numero_orden}"
            if not ticket.concepto:
                ticket.concepto = ref_txt
            elif num_clean not in ticket.concepto:
                ticket.concepto += f" | {ref_txt}"

        # 2. Registrar la factura legal en supplier_invoices con saldo 0
        existing_res = await db.execute(
            select(SupplierInvoice).where(
                SupplierInvoice.company_id == cid,
                SupplierInvoice.supplier_id == sup_id,
                SupplierInvoice.numero_factura == num_clean,
                SupplierInvoice.timbrado == timb_clean,
            )
        )
        existing_legal = existing_res.scalar_one_or_none()

        monto_leg = Decimal(str(leg.monto or 0))
        f_emision = leg.fecha_emision or order.fecha_emision or _today()
        f_venc = leg.fecha_vencimiento or f_emision
        iva_10 = (monto_leg / Decimal("11")).quantize(Decimal("1"))
        subtotal = monto_leg - iva_10

        if not existing_legal:
            new_legal_inv = SupplierInvoice(
                company_id=cid,
                supplier_id=sup_id,
                numero_factura=num_clean,
                timbrado=timb_clean,
                fecha_emision=f_emision,
                fecha_recepcion=f_emision,
                fecha_vencimiento=f_venc,
                subtotal=subtotal,
                descuento=Decimal("0"),
                iva_10=iva_10,
                iva_5=Decimal("0"),
                total=monto_leg,
                saldo_pendiente=Decimal("0"),
                moneda="PYG",
                tipo_cambio=Decimal("1"),
                condicion=leg.condicion or "contado",
                tipo_comprobante="factura",
                estado="pagada",
                concepto=f"Factura legal en respaldo de compras/tickets ({order.numero_orden}): {tickets_str}",
            )
            db.add(new_legal_inv)
        else:
            ref_fact = f"Respalda compras/tickets ({order.numero_orden}): {tickets_str}"
            if not existing_legal.concepto:
                existing_legal.concepto = ref_fact
            elif order.numero_orden not in existing_legal.concepto:
                existing_legal.concepto += f" | {ref_fact}"

        notas_op.append(f"Factura Legal: {num_clean} (Timb: {timb_clean}, ₲ {monto_leg:,.0f})")

    if notas_op:
        texto_adicional = " | ".join(notas_op)
        if order.observaciones:
            order.observaciones += f"\n[Respaldo Fiscal] {texto_adicional}"
        else:
            order.observaciones = f"[Respaldo Fiscal] {texto_adicional}"


async def _execute_disbursements_internal(
    db: AsyncSession,
    order: SupplierPaymentOrder,
    supplier: Supplier | None,
    payload: SupplierPaymentOrderDisburse,
    user_id: str | None,
    user_nombre: str | None
) -> None:
    """Lógica atómica interna de liquidación de medios de pago para una Orden de Pago."""
    cid = order.company_id
    total_desembolso_pyg = Decimal("0")
    contraparte_str = (
        supplier.razon_social if supplier else (
            order.beneficiario_nombre or (f"Nómina {order.periodo_nomina}" if order.periodo_nomina else "Beneficiario RH")
        )
    )
    categoria_trans = (
        "salarios" if getattr(order, "subtipo", "proveedor") in ("nomina_salarios", "anticipo_sueldo")
        else ("indemnizaciones_finiquitos" if getattr(order, "subtipo", "proveedor") == "finiquito" else "proveedores")
    )

    if not payload.disbursements:
        raise HTTPException(status_code=400, detail="Debe asignar al menos un medio de pago para liquidar la orden.")

    # 1. Validar cuadre exacto de importes
    for d in payload.disbursements:
        tc = d.tipo_cambio or Decimal("1")
        m_pyg = Decimal(str(d.monto)) * tc
        total_desembolso_pyg += m_pyg

    # 1. Ajustar por diferencia_redondeo si vino en payload
    diff_redondeo_payload = Decimal(str(getattr(payload, "diferencia_redondeo", 0) or 0))
    if diff_redondeo_payload != Decimal("0"):
        if diff_redondeo_payload > Decimal("20000"):
            raise HTTPException(
                status_code=400,
                detail=f"El recargo por redondeo a pagar (₲ {diff_redondeo_payload:+,.0f}) supera la tolerancia máxima permitida de +₲ 20.000."
            )
        current_diff = order.diferencia_cambio or Decimal("0")
        if current_diff != diff_redondeo_payload:
            ajuste_delta = diff_redondeo_payload - current_diff
            order.diferencia_cambio = diff_redondeo_payload
            order.monto_neto = order.monto_neto + ajuste_delta

    diff = abs(total_desembolso_pyg - order.monto_neto)
    if diff > Decimal("50"):  # Margen de 50 Gs por posibles redondeos
        raise HTTPException(
            status_code=400,
            detail=f"El total de los medios de pago (₲ {total_desembolso_pyg:,.0f}) no coincide con el monto neto de la orden (₲ {order.monto_neto:,.0f}). Diferencia: ₲ {diff:,.0f}."
        )

    # 2. Cargar allocations de la orden
    alloc_res = await db.execute(
        select(SupplierPaymentOrderAllocation)
        .where(SupplierPaymentOrderAllocation.payment_order_id == order.id)
    )
    allocations = list(alloc_res.scalars().all())
    primera_factura_id = allocations[0].invoice_id if allocations else None

    # Limpiar desembolsos preliminares o previos de esta orden para evitar duplicación
    await db.execute(
        delete(SupplierPaymentOrderDisbursement)
        .where(SupplierPaymentOrderDisbursement.payment_order_id == order.id)
    )

    # 3. Procesar cada forma de pago
    for d in payload.disbursements:
        fp = (d.forma_pago or "").lower().strip()
        tc = d.tipo_cambio or Decimal("1")
        m_pyg = Decimal(str(d.monto)) * tc
        monto_original = Decimal(str(d.monto))

        disb_record = SupplierPaymentOrderDisbursement(
            payment_order_id=order.id,
            forma_pago=fp,
            monto=monto_original,
            moneda=d.moneda or "PYG",
            tipo_cambio=tc,
            monto_pyg=m_pyg,
            referencia_transferencia=d.referencia_transferencia,
            comprobante_url=d.comprobante_url,
            observaciones=d.observaciones,
        )

        # ── A. EFECTIVO BÓVEDA CENTRAL ───────────────────────────────────────
        if fp == "boveda":
            moneda_des = (d.moneda or "PYG").upper()
            now_dt = datetime.now(timezone.utc)
            amt_vault = monto_original if moneda_des in ("USD", "BRL") else m_pyg
            tc_vault = tc if moneda_des in ("USD", "BRL") else Decimal("1")
            consumed, crm_id = await _consume_vault_fifo_for_op(
                db=db,
                cid=cid,
                num_orden=order.numero_orden,
                contraparte_str=contraparte_str,
                moneda=moneda_des,
                amount=amt_vault,
                tc=tc_vault,
                now_dt=now_dt,
                user_id=user_id,
                user_nombre=user_nombre,
            )
            disb_record.detalles = {
                "moneda_origen": moneda_des,
                "monto_moneda": str(amt_vault),
                "tipo_cambio": str(tc),
                "vault_entries_consumed": consumed,
                "cash_register_movement_id": crm_id,
            }

        # ── B. EFECTIVO FONDO FIJO (CAJA CHICA) ──────────────────────────────
        elif fp == "fondo_fijo":
            if not d.petty_cash_fund_id:
                # Buscar fondo por defecto si no viene especificado
                f_res = await db.execute(
                    select(PettyCashFund).where(PettyCashFund.company_id == cid, PettyCashFund.activo == True).limit(1)
                )
                fund = f_res.scalar_one_or_none()
            else:
                f_res = await db.execute(
                    select(PettyCashFund).where(PettyCashFund.id == d.petty_cash_fund_id, PettyCashFund.company_id == cid)
                )
                fund = f_res.scalar_one_or_none()

            if not fund:
                raise HTTPException(status_code=400, detail="Fondo Fijo (Caja Chica) no encontrado o inactivo.")

            # Sobregiro permitido mientras se ajustan saldos contables en vivo
            s_ant = fund.saldo_actual
            fund.saldo_actual -= m_pyg
            s_nuevo = fund.saldo_actual

            db.add(PettyCashFundMovement(
                fund_id=fund.id,
                tipo="gasto",
                monto=m_pyg,
                saldo_anterior=s_ant,
                saldo_nuevo=s_nuevo,
                referencia_type="payment_order",
                referencia_id=order.id,
                observaciones=f"Pago {order.numero_orden} - {contraparte_str}",
                created_by=uuid.UUID(user_id) if user_id else None,
            ))
            disb_record.petty_cash_fund_id = fund.id

            from api.src.petty_cash.models import Expense, CostCenter, ExpenseDisbursement
            fecha_op = payload.fecha_pago or _today()
            op_num = order.numero_orden or ""
            factura_num = op_num if op_num.startswith("OP-") else (f"OP-{op_num}" if op_num else "OP-S/N")

            # Si es orden de RH o nómina, imputar al centro de costos Recursos Humanos
            cc_id = None
            if order.subtipo in ("finiquito", "nomina_salarios", "convenio_cafeteria", "convenio_credipora", "adelanto_sueldo"):
                cc_res = await db.execute(
                    select(CostCenter.id).where(
                        CostCenter.company_id == cid,
                        CostCenter.nombre.ilike("%recursos humanos%")
                    )
                )
                cc_id = cc_res.scalars().first()

            exp = Expense(
                company_id=cid,
                fund_id=fund.id,
                cost_center_id=cc_id,
                monto=m_pyg,
                descripcion=f"Pago OP {order.numero_orden} - {contraparte_str}",
                proveedor=contraparte_str,
                numero_factura=factura_num,
                fecha_gasto=fecha_op,
                fecha_pago=fecha_op,
                tipo_pago="efectivo",
                tipo_comprobante="RECIBO",
                gravado_10=Decimal("0"),
                iva_10=Decimal("0"),
                gravado_5=Decimal("0"),
                iva_5=Decimal("0"),
                exentas=m_pyg,
                estado="pagado",
                es_pago_proveedor=True if (order.subtipo or "proveedor") == "proveedor" else False,
                supplier_id=order.supplier_id,
                supplier_invoice_id=primera_factura_id,
                forma_pago_resumen=f"Fondo Fijo ({fund.nombre})",
                notas=f"Desembolso orden de pago {order.numero_orden}. Subtipo: {order.subtipo or 'proveedor'}",
                registrado_por=uuid.UUID(user_id) if user_id else None,
                pagado_por=uuid.UUID(user_id) if user_id else None,
            )
            db.add(exp)
            await db.flush()
            disb_record.detalles = {"expense_id": str(exp.id)}

            db.add(ExpenseDisbursement(
                company_id=cid,
                expense_id=exp.id,
                medio_pago="fondo_fijo",
                monto=m_pyg,
                moneda="PYG",
                petty_cash_fund_id=fund.id,
                fecha_efectiva=fecha_op,
                numero_comprobante=order.numero_orden,
                created_by=uuid.UUID(user_id) if user_id else None,
            ))

        # ── C. BANCO - TRANSFERENCIA ─────────────────────────────────────────
        elif fp == "transferencia":
            if not d.bank_account_id:
                raise HTTPException(status_code=400, detail="Debe seleccionar la cuenta bancaria para la transferencia.")

            b_res = await db.execute(
                select(BankAccount).where(BankAccount.id == d.bank_account_id, BankAccount.company_id == cid)
            )
            bank_acc = b_res.scalar_one_or_none()
            if not bank_acc:
                raise HTTPException(status_code=400, detail="Cuenta bancaria no encontrada.")

            bt, absorbed = await record_or_absorb_bank_tx(
                db,
                company_id=cid,
                bank_account=bank_acc,
                fecha=payload.fecha_pago or _today(),
                tipo="debito",
                monto=m_pyg,
                moneda="PYG",
                descripcion=f"Pago {order.numero_orden} - {contraparte_str}",
                referencia=d.referencia_transferencia,
                contraparte=contraparte_str,
                categoria=categoria_trans,
                conciliado=True,
                invoice_id=primera_factura_id,
            )
            await db.flush()
            disb_record.bank_account_id = bank_acc.id
            disb_record.detalles = {
                "bank_transaction_id": str(bt.id) if bt else None,
                "absorbed_statement": bool(absorbed),
                "shared_batch": False,
            }

        # ── D. BANCO - CHEQUE EMITIDO (AL DÍA O DIFERIDO / COMPARTIDO) ───────
        elif fp == "cheque":
            if d.cheque_id:
                # El usuario vinculó un cheque ya emitido o compartido existente con saldo disponible
                ch_res = await db.execute(
                    select(Cheque).where(Cheque.id == d.cheque_id, Cheque.company_id == cid)
                )
                cheque = ch_res.scalar_one_or_none()
                if not cheque:
                    raise HTTPException(status_code=404, detail="El cheque seleccionado no existe.")

                # Calcular cuánto se ha consumido de este cheque en otras OPs
                consumed_res = await db.execute(
                    select(func.coalesce(func.sum(SupplierPaymentOrderDisbursement.monto_pyg), 0))
                    .where(
                        SupplierPaymentOrderDisbursement.cheque_id == cheque.id,
                        SupplierPaymentOrderDisbursement.payment_order_id != order.id
                    )
                )
                consumed_monto = consumed_res.scalar_one() or Decimal("0")
                monto_total_ch = Decimal(str(cheque.monto or 0))
                disponible = monto_total_ch - consumed_monto

                if m_pyg > disponible:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Saldo insuficiente en cheque N° {cheque.numero}. Total: ₲ {monto_total_ch:,.0f} | Consumido: ₲ {consumed_monto:,.0f} | Disponible: ₲ {disponible:,.0f} | Requerido: ₲ {m_pyg:,.0f}"
                    )

                db.add(ChequeHistorial(
                    cheque_id=cheque.id,
                    estado_anterior=cheque.estado,
                    estado_nuevo=cheque.estado,
                    user_id=uuid.UUID(user_id) if user_id else None,
                    user_nombre=user_nombre or "Finanzas",
                    notas=f"Vinculado a OP {order.numero_orden} ({contraparte_str}) por ₲ {m_pyg:,.0f}",
                ))

                disb_record.cheque_id = cheque.id
                disb_record.bank_account_id = cheque.bank_account_id
                disb_record.numero_cheque = cheque.numero
                disb_record.banco_cheque = cheque.banco_emisor
                disb_record.fecha_cheque_emision = cheque.fecha_emision
                disb_record.fecha_cheque_vencimiento = cheque.fecha_pago
                disb_record.es_cheque_diferido = cheque.diferido
                disb_record.titular_cheque = cheque.beneficiario
                disb_record.detalles = {"created_cheque": False, "created_cheque_ids": []}
            else:
                if not d.numero_cheque:
                    raise HTTPException(status_code=400, detail="Debe ingresar el número de cheque.")

                fecha_em = d.fecha_cheque_emision or _today()
                fecha_venc = d.fecha_cheque_vencimiento or fecha_em
                es_dif = bool(d.es_cheque_diferido or (fecha_venc > fecha_em))

                # Monto nominal del cheque: si se especificó monto_total_cheque (para cheque matriz compartido)
                monto_cheque = Decimal(str(d.monto_total_cheque)) if (d.monto_total_cheque and Decimal(str(d.monto_total_cheque)) >= m_pyg) else m_pyg

                banco_resuelto = d.banco_cheque
                if (not banco_resuelto or banco_resuelto == "Banco") and d.bank_account_id:
                    ba_obj = await db.get(BankAccount, d.bank_account_id)
                    if ba_obj:
                        banco_resuelto = ba_obj.banco
                if not banco_resuelto:
                    banco_resuelto = "BANCO CONTINENTAL"

                cheque = Cheque(
                    company_id=cid,
                    numero=d.numero_cheque,
                    numero_confiable=True,
                    banco_emisor=banco_resuelto,
                    bank_account_id=d.bank_account_id,
                    beneficiario=d.titular_cheque or contraparte_str,
                    supplier_id=supplier.id if supplier else None,
                    tipo_cheque="emitido",
                    monto=monto_cheque,
                    moneda="PYG",
                    fecha_emision=fecha_em,
                    fecha_entrega=_today(),
                    fecha_pago=fecha_venc,
                    diferido=es_dif,
                    estado="pendiente",
                    concepto=f"Pago {order.numero_orden}" if monto_cheque == m_pyg else f"Cheque Compartido / Matriz (OP {order.numero_orden})",
                    notas=f"OP {order.numero_orden} - Ref: {d.observaciones or ''}",
                    created_by=uuid.UUID(user_id) if user_id else None,
                )
                db.add(cheque)
                await db.flush()

                db.add(ChequeHistorial(
                    cheque_id=cheque.id,
                    estado_anterior=None,
                    estado_nuevo="pendiente",
                    user_id=uuid.UUID(user_id) if user_id else None,
                    user_nombre=user_nombre or "Finanzas",
                    notas=f"Emitido en OP {order.numero_orden} por total ₲ {monto_cheque:,.0f} (Aplicado a esta OP: ₲ {m_pyg:,.0f})",
                ))

                disb_record.cheque_id = cheque.id
                disb_record.bank_account_id = d.bank_account_id
                disb_record.numero_cheque = d.numero_cheque
                disb_record.banco_cheque = d.banco_cheque
                disb_record.fecha_cheque_emision = fecha_em
                disb_record.fecha_cheque_vencimiento = fecha_venc
                disb_record.es_cheque_diferido = es_dif
                disb_record.titular_cheque = d.titular_cheque or contraparte_str
                disb_record.detalles = {"created_cheque": True, "created_cheque_ids": [str(cheque.id)]}

        # ── E. NOTA DE CRÉDITO DE PROVEEDOR ──────────────────────────────────
        elif fp == "nota_credito":
            if not d.credit_note_id:
                raise HTTPException(status_code=400, detail="Debe seleccionar la Nota de Crédito a aplicar.")
            if not supplier:
                raise HTTPException(status_code=400, detail="Se requiere un proveedor válido para compensar Notas de Crédito.")

            cn_res = await db.execute(
                select(SupplierCreditNote).where(
                    SupplierCreditNote.id == d.credit_note_id,
                    SupplierCreditNote.company_id == cid,
                    SupplierCreditNote.supplier_id == supplier.id
                )
            )
            nc = cn_res.scalar_one_or_none()
            if not nc:
                raise HTTPException(status_code=400, detail="Nota de Crédito no encontrada o no pertenece al proveedor.")

            saldo_nc = Decimal(str(nc.saldo_disponible or nc.monto or 0))
            if saldo_nc < m_pyg:
                raise HTTPException(
                    status_code=400,
                    detail=f"Saldo insuficiente en NC N° {nc.numero}. Disponible: ₲ {saldo_nc:,.0f} | Requerido: ₲ {m_pyg:,.0f}"
                )

            nc.saldo_disponible = saldo_nc - m_pyg
            if primera_factura_id:
                db.add(SupplierCreditNoteApplication(
                    company_id=cid,
                    credit_note_id=nc.id,
                    invoice_id=primera_factura_id,
                    monto_aplicado=m_pyg,
                    observaciones=f"Aplicado vía OP {order.numero_orden}",
                ))
            disb_record.credit_note_id = nc.id

        db.add(disb_record)

    # 4. Amortizar Facturas vinculadas (SupplierInvoice)
    for alloc in allocations:
        inv_res = await db.execute(
            select(SupplierInvoice).where(SupplierInvoice.id == alloc.invoice_id)
        )
        inv = inv_res.scalar_one_or_none()
        if inv:
            total_amort = alloc.monto_aplicado
            inv.saldo_pendiente = max(Decimal("0"), inv.saldo_pendiente - total_amort)

            # Tolerancia de diferencia de cambio / redondeo: si el saldo restante es un micro-remanente (<= 20.000 Gs)
            # se absorbe como Diferencia de Cambio para cerrar la factura como 'pagada' y registrar el ajuste contable.
            if Decimal("0") < inv.saldo_pendiente <= Decimal("20000"):
                diff_centavos = inv.saldo_pendiente
                inv.saldo_pendiente = Decimal("0")
                if inv.saldo_pendiente_brl is not None:
                    inv.saldo_pendiente_brl = Decimal("0")
                inv.estado = "pagada"
                alloc.saldo_restante = Decimal("0")
                order.diferencia_cambio = (order.diferencia_cambio or Decimal("0")) + diff_centavos
            elif inv.saldo_pendiente <= Decimal("0"):
                inv.estado = "pagada"
                inv.monto_retenido_nc = Decimal("0")
                inv.bloqueada_para_pago = False
                inv.requiere_nc = False
                if inv.saldo_pendiente_brl is not None:
                    inv.saldo_pendiente_brl = Decimal("0")
            else:
                inv.estado = "parcial"

            if inv.saldo_pendiente_brl is not None and inv.total and inv.total > 0 and inv.estado != "pagada":
                proporcion = min(Decimal("1"), total_amort / inv.total)
                amort_brl = (inv.total_brl or Decimal("0")) * proporcion
                inv.saldo_pendiente_brl = max(Decimal("0"), (inv.saldo_pendiente_brl or Decimal("0")) - amort_brl)

            # Registrar compatibilidad con SupplierInvoicePayment
            db.add(SupplierInvoicePayment(
                invoice_id=inv.id,
                payment_method="orden_de_pago",
                monto=alloc.monto_aplicado,
                moneda="PYG",
                fecha_pago=payload.fecha_pago or _today(),
                referencia=f"{order.numero_orden} (OP)",
                estado="conciliado",
            ))

            # Si la factura correspondía a un comprobante de gasto (insumo/servicio), actualizar Expense
            if inv.estado == "pagada":
                from api.src.petty_cash.models import Expense
                exp_res = await db.execute(
                    select(Expense).where(Expense.supplier_invoice_id == inv.id, Expense.anulado == False)
                )
                for exp_item in exp_res.scalars().all():
                    exp_item.fecha_pago = payload.fecha_pago or _today()
                    exp_item.pagado_por = uuid.UUID(user_id) if user_id else None
                    exp_item.pagado_at = datetime.now(timezone.utc)
                    exp_item.estado = "liquidado"
                    exp_item.forma_pago_resumen = f"OP #{order.numero_orden}"

    # 4.1 Procesar Facturas Legales si vienen en la liquidación
    if payload.legal_invoices and len(payload.legal_invoices) > 0:
        await _process_payment_order_legal_invoices(
            db=db,
            order=order,
            supplier=supplier,
            legal_invoices=payload.legal_invoices,
        )

    # 5. Marcar Orden como Pagada
    order.estado = "pagado"
    order.fecha_pago = payload.fecha_pago or _today()
    if payload.recibo_proveedor:
        order.recibo_proveedor = payload.recibo_proveedor
    if payload.observaciones:
        order.observaciones = (order.observaciones or "") + ("\n" if order.observaciones else "") + payload.observaciones
    order.paid_by = uuid.UUID(user_id) if user_id else None

    # 5.0 Contabilización automática de Diferencia de Cambio / Redondeo a Favor
    diff_val = Decimal(str(order.diferencia_cambio or 0))
    if diff_val < Decimal("0"):
        monto_a_favor = abs(diff_val)
        try:
            async with db.begin_nested():
                from api.src.integrated_finance.auto_posting import PostingEngine
                engine = PostingEngine(db, str(order.company_id))
                await engine.ensure_accounts()
                # Asegurar cuenta 4.1.03 (Diferencia de Cambio / Descuentos Obtenidos a Favor)
                if "4.1.03" not in engine._accounts:
                    from api.src.integrated_finance.models import AccountPlan
                    res_acc = await db.execute(
                        select(AccountPlan.id).where(
                            AccountPlan.company_id == order.company_id,
                            AccountPlan.codigo == "4.1.03"
                        )
                    )
                    acc_id = res_acc.scalar_one_or_none()
                    if acc_id:
                        engine._accounts["4.1.03"] = acc_id
                
                # Debe: 2.1.01 (Cuentas por Pagar Proveedores) -> Disminuye el pasivo
                # Haber: 4.1.03 (Diferencia de Cambio / Descuentos a Favor) -> Reconoce ganancia/ingreso
                lines_asiento = [
                    ("2.1.01", "debe", monto_a_favor),
                    ("4.1.03", "haber", monto_a_favor),
                ]
                sup_nombre = supplier.razon_social if supplier else "Proveedor"
                await engine.post(
                    fecha=order.fecha_pago or _today(),
                    concepto=f"Ajuste por Redondeo / Diferencia de Cambio a Favor en OP {order.numero_orden} - {sup_nombre}",
                    referencia_tipo="op_diff_cambio",
                    referencia_id=order.id,
                    lines=lines_asiento,
                )
                logger.info("Asiento de diferencia de cambio a favor posteado para OP %s: %s Gs", order.numero_orden, monto_a_favor)
        except Exception as e_post:
            logger.warning("No se pudo postear asiento de diferencia de cambio para OP %s: %s", order.numero_orden, e_post)

    # 5.1 Si la Orden correspondía a Nómina o Finiquito de SueldOK, notificar el desembolso a SueldOK
    if getattr(order, "subtipo", None) in ("nomina_salarios", "finiquito") and getattr(order, "sueldok_sync_id", None):
        try:
            import httpx
            import asyncio
            from api.src.sueldok.service import SUELDOK_BASE_URL, SUELDOK_SYSTEM_KEY
            entity_type = "payroll" if order.subtipo == "nomina_salarios" else "liquidation"
            forma_pago_disp = (payload.disbursements[0].forma_pago if payload.disbursements else "transferencia")
            confirm_payload = {
                "apiKey": SUELDOK_SYSTEM_KEY,
                "entityType": entity_type,
                "entityId": str(order.sueldok_sync_id),
                "status": "confirmed",
                "externalReference": order.numero_orden,
                "paymentVoucher": payload.recibo_proveedor or order.numero_orden,
                "paymentMethod": forma_pago_disp,
                "disbursedAt": int(datetime.now(timezone.utc).timestamp() * 1000),
            }
            async def _notify_sueldok(ep_url: str, ep_body: dict[str, Any]) -> None:
                try:
                    async with httpx.AsyncClient(timeout=10.0) as cl:
                        headers = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
                        await cl.post(ep_url, json=ep_body, headers=headers)
                except Exception as n_err:
                    import logging
                    logging.getLogger("financial").warning(f"Error confirmando en SueldOK: {n_err}")

            webhook_url = f"{SUELDOK_BASE_URL.rstrip('/')}/http/api/financial/confirm"
            asyncio.create_task(_notify_sueldok(webhook_url, confirm_payload))
        except Exception as _e_hook:
            import logging
            logging.getLogger("financial").warning(f"Error despachando webhook a SueldOK: {_e_hook}")


async def disburse_supplier_payment_order(
    db: AsyncSession,
    company_id: str,
    order_id: str,
    data: SupplierPaymentOrderDisburse,
    user_id: str | None = None,
    user_nombre: str | None = None
) -> dict:
    """Paso 2: Liquidar y desembolsar fondos para una Orden de Pago en estado 'registrado'."""
    cid = uuid.UUID(company_id)
    ord_id = uuid.UUID(order_id)

    q = select(SupplierPaymentOrder).where(SupplierPaymentOrder.id == ord_id, SupplierPaymentOrder.company_id == cid)
    order = (await db.execute(q)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Orden de Pago no encontrada.")

    if order.estado not in ("registrado", "aguardando_pago", "pendiente"):
        raise HTTPException(
            status_code=400,
            detail=f"La orden no puede ser liquidada porque su estado actual es '{order.estado}'."
        )

    supplier = None
    if order.supplier_id:
        sup_res = await db.execute(select(Supplier).where(Supplier.id == order.supplier_id))
        supplier = sup_res.scalar_one_or_none()
        if not supplier and (order.subtipo or "proveedor") == "proveedor":
            raise HTTPException(status_code=404, detail="Proveedor de la orden no encontrado.")

    # Si se proporcionaron nuevas allocations para una orden de proveedor en estado registrado
    if data.allocations and len(data.allocations) > 0 and (order.subtipo or "proveedor") == "proveedor":
        inv_ids = [a.invoice_id for a in data.allocations]
        invoices_res = await db.execute(
            select(SupplierInvoice).where(
                SupplierInvoice.id.in_(inv_ids),
                SupplierInvoice.company_id == cid,
                SupplierInvoice.supplier_id == order.supplier_id
            )
        )
        invoices_by_id = {inv.id: inv for inv in invoices_res.scalars().all()}
        if len(invoices_by_id) != len(inv_ids):
            raise HTTPException(
                status_code=400,
                detail="Una o más facturas seleccionadas no pertenecen a este proveedor o no existen."
            )

        # Eliminar allocations anteriores para reasignar las seleccionadas
        await db.execute(
            delete(SupplierPaymentOrderAllocation)
            .where(SupplierPaymentOrderAllocation.payment_order_id == order.id)
        )

        nuevo_monto_total = Decimal("0")
        nuevo_monto_retenido = Decimal("0")
        auto_redondeo_exceso = Decimal("0")

        for alloc_in in data.allocations:
            inv = invoices_by_id[alloc_in.invoice_id]
            aplicado = alloc_in.monto_aplicado
            retencion = alloc_in.monto_retencion or Decimal("0")

            if aplicado <= Decimal("0"):
                raise HTTPException(
                    status_code=400,
                    detail=f"El monto a amortizar de la factura {inv.numero_factura} debe ser mayor a 0."
                )
            if retencion < Decimal("0"):
                raise HTTPException(
                    status_code=400,
                    detail=f"La retención de la factura {inv.numero_factura} no puede ser negativa."
                )
            if retencion > aplicado:
                raise HTTPException(
                    status_code=400,
                    detail=f"La retención no puede superar el monto amortizado de la factura {inv.numero_factura}."
                )

            total_amortizar = aplicado
            if total_amortizar > inv.saldo_pendiente:
                diff_exceso = total_amortizar - inv.saldo_pendiente
                if diff_exceso <= Decimal("20000") and Decimal(str(getattr(data, "diferencia_redondeo", 0) or 0)) == Decimal("0"):
                    auto_redondeo_exceso += diff_exceso
                    total_amortizar = inv.saldo_pendiente
                    aplicado = inv.saldo_pendiente
                else:
                    raise HTTPException(
                        status_code=400,
                        detail=f"El monto a amortizar supera el saldo pendiente de la factura {inv.numero_factura}."
                    )

            saldo_anterior = inv.saldo_pendiente
            saldo_restante = saldo_anterior - total_amortizar

            nuevo_monto_total += aplicado
            nuevo_monto_retenido += retencion

            db.add(SupplierPaymentOrderAllocation(
                payment_order_id=order.id,
                invoice_id=inv.id,
                monto_aplicado=aplicado,
                monto_retencion=retencion,
                saldo_anterior=saldo_anterior,
                saldo_restante=saldo_restante,
            ))

        monto_neto = nuevo_monto_total - nuevo_monto_retenido
        diff_redondeo = Decimal(str(getattr(data, "diferencia_redondeo", 0) or 0)) + auto_redondeo_exceso
        monto_neto_efectivo = monto_neto + diff_redondeo

        order.monto_total = nuevo_monto_total
        order.monto_retenido = nuevo_monto_retenido
        order.monto_neto = monto_neto_efectivo
        order.diferencia_cambio = diff_redondeo
        await db.flush()

    await _execute_disbursements_internal(
        db=db,
        order=order,
        supplier=supplier,
        payload=data,
        user_id=user_id,
        user_nombre=user_nombre,
    )
    await db.commit()
    return await get_supplier_payment_order_detail(db, company_id, order_id)


async def list_supplier_payment_orders(
    db: AsyncSession,
    company_id: str,
    supplier_id: str | None = None,
    subtipo: str | None = None,
    estado: str | None = None,
    forma_pago: str | None = None,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    limit: int = 100,
    offset: int = 0
) -> dict:
    """Lista las Órdenes de Pago a proveedores y RH con filtros y metadatos calculados."""
    cid = uuid.UUID(company_id)
    query = (
        select(
            SupplierPaymentOrder,
            Supplier.razon_social.label("supplier_nombre"),
            Supplier.ruc.label("supplier_ruc"),
            func.count(SupplierPaymentOrderAllocation.id).label("total_facturas")
        )
        .join(Supplier, Supplier.id == SupplierPaymentOrder.supplier_id, isouter=True)
        .join(SupplierPaymentOrderAllocation, SupplierPaymentOrderAllocation.payment_order_id == SupplierPaymentOrder.id, isouter=True)
        .where(SupplierPaymentOrder.company_id == cid)
        .group_by(SupplierPaymentOrder.id, Supplier.razon_social, Supplier.ruc)
    )

    if supplier_id:
        query = query.where(SupplierPaymentOrder.supplier_id == uuid.UUID(supplier_id))
    if subtipo:
        query = query.where(SupplierPaymentOrder.subtipo == subtipo)
    if estado:
        query = query.where(SupplierPaymentOrder.estado == estado)
    if fecha_desde:
        query = query.where(SupplierPaymentOrder.fecha_emision >= fecha_desde)
    if fecha_hasta:
        query = query.where(SupplierPaymentOrder.fecha_emision <= fecha_hasta)

    query = query.order_by(SupplierPaymentOrder.created_at.desc()).limit(limit).offset(offset)
    results = (await db.execute(query)).all()

    orders_list = []
    order_ids = [r.SupplierPaymentOrder.id for r in results]

    # Pre-cargar resumen de formas de pago y divisas
    disb_map = {}
    disb_currency_map = {}
    if order_ids:
        disb_q = select(
            SupplierPaymentOrderDisbursement.payment_order_id,
            SupplierPaymentOrderDisbursement.forma_pago,
            SupplierPaymentOrderDisbursement.moneda,
            SupplierPaymentOrderDisbursement.monto,
            SupplierPaymentOrderDisbursement.tipo_cambio,
            SupplierPaymentOrderDisbursement.monto_pyg,
            SupplierPaymentOrderDisbursement.es_cheque_diferido
        ).where(SupplierPaymentOrderDisbursement.payment_order_id.in_(order_ids))
        disb_rows = (await db.execute(disb_q)).all()
        for d in disb_rows:
            fp_label = d.forma_pago.replace("_", " ").title()
            if d.forma_pago == "cheque" and d.es_cheque_diferido:
                fp_label = "Cheque Dif."

            # Si el desembolso fue en divisa extranjera, enriquecer la etiqueta con el importe en moneda
            if d.moneda and d.moneda != "PYG" and float(d.monto or 0) > 0:
                simbolo = "R$" if d.moneda == "BRL" else "US$" if d.moneda == "USD" else d.moneda
                m_val = float(d.monto)
                m_str = f"{m_val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") if d.moneda == "BRL" else f"{m_val:,.2f}"
                fp_label = f"{fp_label} ({simbolo} {m_str})"

                curr_info = disb_currency_map.setdefault(d.payment_order_id, {
                    "moneda": d.moneda,
                    "monto": Decimal("0"),
                    "tipo_cambio": d.tipo_cambio or Decimal("1")
                })
                curr_info["monto"] += Decimal(str(d.monto or 0))
                if d.tipo_cambio:
                    curr_info["tipo_cambio"] = d.tipo_cambio

            disb_map.setdefault(d.payment_order_id, []).append(fp_label)

    for r in results:
        o = getattr(r, "SupplierPaymentOrder", None) or (r if hasattr(r, "numero_orden") else r[0])
        sup_nombre = getattr(r, "supplier_nombre", None) or o.beneficiario_nombre or (
            f"Nómina {o.periodo_nomina}" if o.periodo_nomina else "Proveedor General"
        )
        sup_ruc = getattr(r, "supplier_ruc", None) or o.beneficiario_documento or "-"
        tot_fac = getattr(r, "total_facturas", 0) or 0

        fps = list(dict.fromkeys(disb_map.get(o.id, [])))
        if forma_pago and forma_pago not in [f.lower().replace(" ", "_") for f in fps]:
            continue

        curr_info = disb_currency_map.get(o.id)
        moneda_desembolso = curr_info["moneda"] if curr_info else (o.moneda if o.moneda != "PYG" else None)
        monto_desembolso_moneda = float(curr_info["monto"]) if curr_info else None
        tipo_cambio_desembolso = float(curr_info["tipo_cambio"]) if curr_info else None

        orders_list.append({
            "id": str(o.id),
            "company_id": str(o.company_id),
            "supplier_id": str(o.supplier_id) if o.supplier_id else None,
            "subtipo": o.subtipo or "proveedor",
            "beneficiario_nombre": o.beneficiario_nombre,
            "beneficiario_documento": o.beneficiario_documento,
            "periodo_nomina": o.periodo_nomina,
            "sueldok_sync_id": o.sueldok_sync_id,
            "supplier_nombre": sup_nombre,
            "supplier_ruc": sup_ruc,
            "numero_orden": o.numero_orden,
            "fecha_emision": o.fecha_emision.isoformat() if o.fecha_emision else None,
            "fecha_pago": o.fecha_pago.isoformat() if o.fecha_pago else None,
            "estado": o.estado,
            "moneda": o.moneda,
            "monto_total": float(o.monto_total),
            "monto_retenido": float(o.monto_retenido),
            "monto_neto": float(o.monto_neto),
            "diferencia_cambio": float(o.diferencia_cambio or 0),
            "observaciones": o.observaciones,
            "recibo_proveedor": o.recibo_proveedor,
            "created_at": o.created_at.isoformat() if o.created_at else None,
            "updated_at": o.updated_at.isoformat() if o.updated_at else None,
            "total_facturas": tot_fac,
            "formas_pago_resumen": ", ".join(fps) if fps else ("Pendiente de pago" if o.estado == "registrado" else "-"),
            "moneda_desembolso": moneda_desembolso,
            "monto_desembolso_moneda": monto_desembolso_moneda,
            "tipo_cambio_desembolso": tipo_cambio_desembolso,
        })

    return {"items": orders_list, "total": len(orders_list)}


async def get_supplier_payment_order_detail(
    db: AsyncSession,
    company_id: str,
    order_id: str
) -> dict | None:
    """Obtiene el detalle completo de una Orden de Pago con facturas y desembolsos."""
    cid = uuid.UUID(company_id)
    ord_id = uuid.UUID(order_id)

    q = (
        select(
            SupplierPaymentOrder,
            Supplier.razon_social.label("supplier_nombre"),
            Supplier.ruc.label("supplier_ruc"),
            Supplier.acuerdo_pago_tipo,
            Supplier.acuerdo_pago_notas,
            Supplier.plazo_credito_factura_dias,
            Supplier.plazo_credito_cheque_dias,
            Supplier.formas_pago_acordadas,
        )
        .join(Supplier, Supplier.id == SupplierPaymentOrder.supplier_id, isouter=True)
        .where(SupplierPaymentOrder.id == ord_id, SupplierPaymentOrder.company_id == cid)
    )
    row = (await db.execute(q)).first()
    if not row:
        return None

    if hasattr(row, "SupplierPaymentOrder"):
        o = row.SupplierPaymentOrder
        sup_nombre = getattr(row, "supplier_nombre", None)
        sup_ruc = getattr(row, "supplier_ruc", None)
        sup_acuerdo_tipo = getattr(row, "acuerdo_pago_tipo", None)
        sup_acuerdo_notas = getattr(row, "acuerdo_pago_notas", None)
        sup_p_fac = getattr(row, "plazo_credito_factura_dias", None)
        sup_p_chq = getattr(row, "plazo_credito_cheque_dias", None)
        sup_formas = getattr(row, "formas_pago_acordadas", None)
    elif hasattr(row, "numero_orden"):
        o = row
        sup_nombre = getattr(row, "supplier_nombre", None)
        sup_ruc = getattr(row, "supplier_ruc", None)
        sup_acuerdo_tipo = getattr(row, "acuerdo_pago_tipo", None)
        sup_acuerdo_notas = getattr(row, "acuerdo_pago_notas", None)
        sup_p_fac = getattr(row, "plazo_credito_factura_dias", None)
        sup_p_chq = getattr(row, "plazo_credito_cheque_dias", None)
        sup_formas = getattr(row, "formas_pago_acordadas", None)
    else:
        o = row[0]
        sup_nombre = getattr(row, "supplier_nombre", None)
        sup_ruc = getattr(row, "supplier_ruc", None)
        sup_acuerdo_tipo = getattr(row, "acuerdo_pago_tipo", None)
        sup_acuerdo_notas = getattr(row, "acuerdo_pago_notas", None)
        sup_p_fac = getattr(row, "plazo_credito_factura_dias", None)
        sup_p_chq = getattr(row, "plazo_credito_cheque_dias", None)
        sup_formas = getattr(row, "formas_pago_acordadas", None)

    # Cargar Allocations enriquecidas con monto original y notas de crédito asociadas
    alloc_q = (
        select(
            SupplierPaymentOrderAllocation,
            SupplierInvoice.numero_factura,
            SupplierInvoice.timbrado,
            SupplierInvoice.fecha_emision,
            SupplierInvoice.fecha_vencimiento,
            SupplierInvoice.total.label("monto_factura_original")
        )
        .join(SupplierInvoice, SupplierInvoice.id == SupplierPaymentOrderAllocation.invoice_id)
        .where(SupplierPaymentOrderAllocation.payment_order_id == o.id)
    )
    alloc_rows = (await db.execute(alloc_q)).all()

    inv_ids = []
    for a in alloc_rows:
        alloc_obj = getattr(a, "SupplierPaymentOrderAllocation", None) or (a if hasattr(a, "monto_aplicado") else a[0])
        if getattr(alloc_obj, "invoice_id", None):
            inv_ids.append(alloc_obj.invoice_id)

    nc_by_inv: dict[uuid.UUID, list[dict]] = {}
    if inv_ids:
        nc_app_q = (
            select(
                SupplierCreditNoteApplication.invoice_id,
                SupplierCreditNoteApplication.monto_aplicado,
                SupplierCreditNote.id.label("nc_id"),
                SupplierCreditNote.numero.label("nc_numero"),
                SupplierCreditNote.timbrado.label("nc_timbrado"),
                SupplierCreditNote.motivo.label("nc_motivo"),
                SupplierCreditNote.fecha.label("nc_fecha")
            )
            .join(SupplierCreditNote, SupplierCreditNote.id == SupplierCreditNoteApplication.credit_note_id)
            .where(SupplierCreditNoteApplication.invoice_id.in_(inv_ids))
        )
        nc_app_res = await db.execute(nc_app_q)
        for nc_row in nc_app_res.all():
            nc_by_inv.setdefault(nc_row.invoice_id, []).append({
                "id": str(nc_row.nc_id),
                "numero": nc_row.nc_numero,
                "timbrado": nc_row.nc_timbrado,
                "motivo": nc_row.nc_motivo or "Nota de crédito",
                "monto_aplicado": float(nc_row.monto_aplicado or 0),
                "fecha": nc_row.nc_fecha.isoformat() if nc_row.nc_fecha else None
            })

    allocations_data = []
    for a in alloc_rows:
        alloc_obj = getattr(a, "SupplierPaymentOrderAllocation", None) or (a if hasattr(a, "monto_aplicado") else a[0])
        num_fac = getattr(a, "numero_factura", None)
        timbrado = getattr(a, "timbrado", None)
        fech_em = getattr(a, "fecha_emision", None)
        fech_vc = getattr(a, "fecha_vencimiento", None)
        monto_orig = getattr(a, "monto_factura_original", None)
        inv_ncs = nc_by_inv.get(alloc_obj.invoice_id, [])
        total_nc = sum(nc["monto_aplicado"] for nc in inv_ncs)

        allocations_data.append({
            "id": str(alloc_obj.id),
            "invoice_id": str(alloc_obj.invoice_id),
            "numero_factura": num_fac,
            "timbrado": timbrado,
            "fecha_emision": fech_em.isoformat() if fech_em else None,
            "fecha_vencimiento": fech_vc.isoformat() if fech_vc else None,
            "monto_factura_original": float(monto_orig) if monto_orig is not None else float(alloc_obj.saldo_anterior + alloc_obj.monto_aplicado),
            "notas_credito": inv_ncs,
            "total_nc_aplicadas": total_nc,
            "monto_aplicado": float(alloc_obj.monto_aplicado),
            "monto_retencion": float(alloc_obj.monto_retencion),
            "saldo_anterior": float(alloc_obj.saldo_anterior),
            "saldo_restante": float(alloc_obj.saldo_restante),
        })

    # Cargar Disbursements enriquecidos
    disb_q = (
        select(
            SupplierPaymentOrderDisbursement,
            BankAccount.banco.label("banco_nombre"),
            PettyCashFund.nombre.label("fondo_nombre"),
            SupplierCreditNote.numero.label("numero_nc"),
            SupplierCreditNote.timbrado.label("timbrado_nc"),
            SupplierCreditNote.fecha.label("fecha_nc"),
            SupplierCreditNote.motivo.label("motivo_nc"),
            SupplierCreditNote.monto.label("monto_total_nc"),
            SupplierCreditNote.numero_factura_origen.label("factura_origen_nc")
        )
        .join(BankAccount, BankAccount.id == SupplierPaymentOrderDisbursement.bank_account_id, isouter=True)
        .join(PettyCashFund, PettyCashFund.id == SupplierPaymentOrderDisbursement.petty_cash_fund_id, isouter=True)
        .join(SupplierCreditNote, SupplierCreditNote.id == SupplierPaymentOrderDisbursement.credit_note_id, isouter=True)
        .where(SupplierPaymentOrderDisbursement.payment_order_id == o.id)
    )
    disb_rows = (await db.execute(disb_q)).all()
    disbursements_data = []
    for d in disb_rows:
        disb_obj = getattr(d, "SupplierPaymentOrderDisbursement", None) or (d if hasattr(d, "forma_pago") else d[0])
        banco_nom = getattr(d, "banco_nombre", None) or getattr(disb_obj, "banco_cheque", None)
        fondo_nom = getattr(d, "fondo_nombre", None)
        num_nc = getattr(d, "numero_nc", None)
        timbrado_nc = getattr(d, "timbrado_nc", None)
        fecha_nc = getattr(d, "fecha_nc", None)
        motivo_nc = getattr(d, "motivo_nc", None)
        monto_total_nc = getattr(d, "monto_total_nc", None)
        factura_origen_nc = getattr(d, "factura_origen_nc", None)
        fech_ch_em = getattr(disb_obj, "fecha_cheque_emision", None)
        fech_ch_vc = getattr(disb_obj, "fecha_cheque_vencimiento", None)
        c_at = getattr(disb_obj, "created_at", None)

        disbursements_data.append({
            "id": str(disb_obj.id),
            "forma_pago": disb_obj.forma_pago,
            "monto": float(disb_obj.monto),
            "moneda": disb_obj.moneda,
            "tipo_cambio": float(disb_obj.tipo_cambio),
            "monto_pyg": float(disb_obj.monto_pyg),
            "bank_account_id": str(disb_obj.bank_account_id) if disb_obj.bank_account_id else None,
            "banco_nombre": banco_nom,
            "referencia_transferencia": disb_obj.referencia_transferencia,
            "cheque_id": str(disb_obj.cheque_id) if disb_obj.cheque_id else None,
            "numero_cheque": disb_obj.numero_cheque,
            "banco_cheque": disb_obj.banco_cheque,
            "fecha_cheque_emision": fech_ch_em.isoformat() if fech_ch_em else None,
            "fecha_cheque_vencimiento": fech_ch_vc.isoformat() if fech_ch_vc else None,
            "es_cheque_diferido": disb_obj.es_cheque_diferido,
            "titular_cheque": disb_obj.titular_cheque,
            "petty_cash_fund_id": str(disb_obj.petty_cash_fund_id) if disb_obj.petty_cash_fund_id else None,
            "fondo_nombre": fondo_nom,
            "credit_note_id": str(disb_obj.credit_note_id) if disb_obj.credit_note_id else None,
            "numero_nc": num_nc,
            "timbrado_nc": timbrado_nc,
            "fecha_nc": fecha_nc.isoformat() if fecha_nc else None,
            "motivo_nc": motivo_nc,
            "monto_total_nc": float(monto_total_nc) if monto_total_nc is not None else None,
            "factura_origen_nc": factura_origen_nc,
            "comprobante_url": disb_obj.comprobante_url,
            "observaciones": disb_obj.observaciones,
            "created_at": c_at.isoformat() if c_at else None,
        })

    fps = list(dict.fromkeys([str(d["forma_pago"]).replace("_", " ").title() for d in disbursements_data if d.get("forma_pago")]))

    foreign_disbs = [d for d in disbursements_data if d.get("moneda") and d.get("moneda") != "PYG" and float(d.get("monto") or 0) > 0]
    moneda_desembolso = foreign_disbs[0]["moneda"] if foreign_disbs else (o.moneda if o.moneda != "PYG" else None)
    monto_desembolso_moneda = sum(float(d.get("monto") or 0) for d in foreign_disbs) if foreign_disbs else None
    tipo_cambio_desembolso = foreign_disbs[0]["tipo_cambio"] if foreign_disbs else None

    credit_notes_applied = [
        {
            "id": d["credit_note_id"],
            "numero": d["numero_nc"] or "S/N",
            "timbrado": d.get("timbrado_nc") or "-",
            "fecha": d.get("fecha_nc"),
            "motivo": d.get("motivo_nc") or "Descuento / Devolución",
            "factura_origen": d.get("factura_origen_nc") or "-",
            "monto_total": d.get("monto_total_nc") or d["monto_pyg"],
            "monto_aplicado": d["monto_pyg"],
        }
        for d in disbursements_data if d["forma_pago"] == "nota_credito"
    ]

    sup_nombre = getattr(row, "supplier_nombre", None) or o.beneficiario_nombre or (
        f"Nómina {o.periodo_nomina}" if o.periodo_nomina else "Proveedor General"
    )
    sup_ruc = getattr(row, "supplier_ruc", None) or o.beneficiario_documento or "-"

    return {
        "id": str(o.id),
        "company_id": str(o.company_id),
        "supplier_id": str(o.supplier_id) if o.supplier_id else None,
        "subtipo": o.subtipo or "proveedor",
        "beneficiario_nombre": o.beneficiario_nombre,
        "beneficiario_documento": o.beneficiario_documento,
        "periodo_nomina": o.periodo_nomina,
        "sueldok_sync_id": o.sueldok_sync_id,
        "supplier_nombre": sup_nombre,
        "supplier_ruc": sup_ruc,
        "numero_orden": o.numero_orden,
        "fecha_emision": o.fecha_emision.isoformat() if o.fecha_emision else None,
        "fecha_pago": o.fecha_pago.isoformat() if o.fecha_pago else None,
        "estado": o.estado,
        "moneda": o.moneda,
        "monto_total": float(o.monto_total),
        "monto_retenido": float(o.monto_retenido),
        "monto_neto": float(o.monto_neto),
        "diferencia_cambio": float(o.diferencia_cambio or 0),
        "observaciones": o.observaciones,
        "recibo_proveedor": o.recibo_proveedor,
        "created_at": o.created_at.isoformat() if o.created_at else None,
        "updated_at": o.updated_at.isoformat() if o.updated_at else None,
        "total_facturas": len(allocations_data),
        "formas_pago_resumen": ", ".join(fps) if fps else ("Pendiente de pago" if o.estado == "registrado" else "-"),
        "moneda_desembolso": moneda_desembolso,
        "monto_desembolso_moneda": monto_desembolso_moneda,
        "tipo_cambio_desembolso": tipo_cambio_desembolso,
        "allocations": allocations_data,
        "disbursements": disbursements_data,
        "credit_notes_applied": credit_notes_applied,
        "acuerdo_pago_tipo": sup_acuerdo_tipo,
        "acuerdo_pago_notas": sup_acuerdo_notas,
        "plazo_credito_factura_dias": sup_p_fac,
        "plazo_credito_cheque_dias": sup_p_chq,
        "formas_pago_acordadas": sup_formas or [],
    }


async def update_supplier_payment_order(
    db: AsyncSession,
    company_id: str,
    order_id: str,
    data: SupplierPaymentOrderUpdate
) -> dict:
    """Actualiza datos administrativos de una Orden de Pago (Recibo Oficial, Observaciones, Fechas)."""
    cid = uuid.UUID(company_id)
    ord_id = uuid.UUID(order_id)
    q = select(SupplierPaymentOrder).where(SupplierPaymentOrder.id == ord_id, SupplierPaymentOrder.company_id == cid)
    order = (await db.execute(q)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Orden de Pago no encontrada.")

    if data.recibo_proveedor is not None:
        order.recibo_proveedor = data.recibo_proveedor.strip() or None
    if data.observaciones is not None:
        order.observaciones = data.observaciones.strip() or None
    if data.fecha_emision is not None:
        order.fecha_emision = data.fecha_emision
    if data.fecha_pago is not None:
        order.fecha_pago = data.fecha_pago

    await db.commit()
    return await get_supplier_payment_order_detail(db, company_id, order_id)


async def delete_supplier_payment_order(
    db: AsyncSession,
    company_id: str,
    order_id: str,
    user_id: str | None = None
) -> dict:
    """Elimina o anula una Orden de Pago revirtiendo facturas amortizadas y salidas de fondos si estaba pagada."""
    cid = uuid.UUID(company_id)
    ord_id = uuid.UUID(order_id)
    q = select(SupplierPaymentOrder).where(SupplierPaymentOrder.id == ord_id, SupplierPaymentOrder.company_id == cid)
    order = (await db.execute(q)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Orden de Pago no encontrada.")

    num_orden = order.numero_orden

    # Si estaba pagada o en proceso, revertir todas las amortizaciones y desembolsos
    if order.estado in ("pagado", "pagada", "parcial"):
        # 1. Revertir Desembolsos de forma atómica y completa primero
        await rollback_supplier_payment_order_disbursements(db, order, cid, user_id)

        # 2. Revertir Facturas (SupplierInvoice) y pagos/gastos asociados
        from api.src.petty_cash.models import Expense
        alloc_res = await db.execute(
            select(SupplierPaymentOrderAllocation).where(SupplierPaymentOrderAllocation.payment_order_id == order.id)
        )
        for alloc in alloc_res.scalars().all():
            sip_res = await db.execute(
                select(SupplierInvoicePayment).where(
                    SupplierInvoicePayment.invoice_id == alloc.invoice_id,
                    SupplierInvoicePayment.estado != "anulado",
                    SupplierInvoicePayment.referencia.ilike(f"{num_orden}%"),
                )
            )
            for sip in sip_res.scalars().all():
                sip.estado = "anulado"
                sip.referencia = ((sip.referencia or "") + f" [Anulado por eliminación de {num_orden}]")[:195]

            inv = await db.get(SupplierInvoice, alloc.invoice_id)
            if inv:
                restored_delta = max(
                    Decimal(str(alloc.monto_aplicado or 0)),
                    Decimal(str(alloc.saldo_anterior or 0)) - Decimal(str(alloc.saldo_restante or 0)),
                )
                if inv.total:
                    inv.saldo_pendiente = min(
                        Decimal(str(inv.total)),
                        Decimal(str(inv.saldo_pendiente or 0)) + restored_delta,
                    )
                else:
                    inv.saldo_pendiente = Decimal(str(inv.saldo_pendiente or 0)) + restored_delta

                if inv.total_brl is not None and inv.total and inv.total > 0:
                    if inv.saldo_pendiente >= Decimal(str(inv.total)):
                        inv.saldo_pendiente_brl = inv.total_brl
                    else:
                        inv.saldo_pendiente_brl = (
                            Decimal(str(inv.total_brl)) * (inv.saldo_pendiente / Decimal(str(inv.total)))
                        ).quantize(Decimal("0.01"))

                inv.estado = "pendiente" if inv.saldo_pendiente >= Decimal(str(inv.total or 0)) else "parcial"

                exp_inv_res = await db.execute(
                    select(Expense).where(
                        Expense.supplier_invoice_id == inv.id,
                        Expense.anulado == False,  # noqa: E712
                        Expense.estado == "liquidado",
                        Expense.forma_pago_resumen == f"OP #{num_orden}",
                    )
                )
                for exp_item in exp_inv_res.scalars().all():
                    exp_item.estado = "aprobado"
                    exp_item.fecha_pago = None
                    exp_item.pagado_por = None
                    exp_item.pagado_at = None
                    exp_item.forma_pago_resumen = None

    # Eliminar Allocations, Disbursements y la Orden
    await db.execute(
        delete(SupplierPaymentOrderAllocation).where(SupplierPaymentOrderAllocation.payment_order_id == order.id)
    )
    await db.execute(
        delete(SupplierPaymentOrderDisbursement).where(SupplierPaymentOrderDisbursement.payment_order_id == order.id)
    )
    await db.delete(order)
    await db.commit()
    return {"success": True, "message": f"Orden de Pago {num_orden} eliminada correctamente y saldos actualizados."}



async def get_cheques_available_for_disbursement(
    db: AsyncSession,
    company_id: str
) -> list[dict]:
    """Obtiene cheques emitidos pendientes/en cartera con saldo remanente disponible para ser vinculados a OPs."""
    cid = uuid.UUID(company_id)

    consumed_subq = (
        select(
            SupplierPaymentOrderDisbursement.cheque_id,
            func.coalesce(func.sum(SupplierPaymentOrderDisbursement.monto_pyg), 0).label("consumido_pyg")
        )
        .where(SupplierPaymentOrderDisbursement.cheque_id.isnot(None))
        .group_by(SupplierPaymentOrderDisbursement.cheque_id)
        .subquery()
    )

    stmt = (
        select(
            Cheque,
            func.coalesce(consumed_subq.c.consumido_pyg, 0).label("consumido")
        )
        .outerjoin(consumed_subq, Cheque.id == consumed_subq.c.cheque_id)
        .where(
            Cheque.company_id == cid,
            Cheque.tipo_cheque == "emitido",
            Cheque.estado.in_(["pendiente", "en_cartera", "entregado"]),
        )
        .order_by(Cheque.fecha_emision.desc(), Cheque.created_at.desc())
    )

    rows = (await db.execute(stmt)).all()
    results = []
    for ch, consumido in rows:
        monto_total = Decimal(str(ch.monto or 0))
        monto_consumido = Decimal(str(consumido or 0))
        disponible = monto_total - monto_consumido
        if disponible > Decimal("0"):
            results.append({
                "id": str(ch.id),
                "numero": ch.numero,
                "banco_emisor": ch.banco_emisor,
                "bank_account_id": str(ch.bank_account_id) if ch.bank_account_id else None,
                "beneficiario": ch.beneficiario,
                "monto_total": float(monto_total),
                "monto_consumido": float(monto_consumido),
                "saldo_disponible": float(disponible),
                "fecha_emision": ch.fecha_emision.isoformat() if ch.fecha_emision else None,
                "fecha_pago": ch.fecha_pago.isoformat() if ch.fecha_pago else None,
                "diferido": ch.diferido,
                "estado": ch.estado,
                "concepto": ch.concepto,
            })
    return results


async def create_multi_supplier_payment_batch(
    db: AsyncSession,
    company_id: str,
    payload: MultiSupplierPaymentBatchCreate,
    user_id: str | None = None,
    user_nombre: str | None = None
) -> dict:
    """Crea un Lote de Pago Multi-Proveedor (e.g. Lote Brasil / Cambista).
    Genera 1 Orden de Pago individual por cada proveedor con sus facturas amortizadas,
    y respalda todo el lote bajo UN SOLO instrumento de desembolso (Cheque único, Transferencia bancaria o Bóveda).
    """
    cid = uuid.UUID(company_id)
    if not payload.items:
        raise HTTPException(status_code=400, detail="Debe incluir al menos un proveedor en el lote.")

    # 1. Validar sumatorias
    total_desembolso_declarado = Decimal(str(payload.monto_total_desembolso_pyg))
    total_items_pyg = Decimal("0")

    for item in payload.items:
        if not item.allocations:
            raise HTTPException(status_code=400, detail=f"El proveedor {item.supplier_id} no tiene facturas asignadas.")
        total_item_alloc = sum(Decimal(str(a.monto_aplicado)) for a in item.allocations)
        if abs(total_item_alloc - Decimal(str(item.monto_pyg))) > Decimal("50"):
            raise HTTPException(
                status_code=400,
                detail=f"La suma de facturas para el proveedor (₲ {total_item_alloc:,.0f}) no coincide con su monto en Guaraníes (₲ {item.monto_pyg:,.0f})."
            )
        total_items_pyg += Decimal(str(item.monto_pyg))

    if total_desembolso_declarado <= Decimal("0"):
        raise HTTPException(status_code=400, detail="El monto total de desembolso debe ser mayor a 0.")

    # Diferencia de cambio total entre el instrumento emitido/desembolsado y la deuda neta de facturas:
    # diff_cambio_total > 0: El cheque/desembolso es MAYOR a la deuda (sobrecosto o pérdida por cotización cambiaria)
    # diff_cambio_total < 0: El cheque/desembolso es MENOR a la deuda (ganancia o descuento por cotización cambiaria)
    diff_cambio_total = total_desembolso_declarado - total_items_pyg

    fp = (payload.forma_pago or "").lower().strip()
    fecha_pago_efectiva = payload.fecha_pago or _today()

    # 2. Desembolso centralizado (Instrumento Financiero Único)
    cheque_obj: Cheque | None = None
    cheque_objs: list[Cheque] = []
    created_cheque_ids: set[uuid.UUID] = set()
    bank_acc_obj: BankAccount | None = None
    bt_batch: BankTransaction | None = None
    absorbed_batch: bool = False
    moneda_vault_batch = "PYG"
    total_vault_batch = Decimal("0")
    now_dt = datetime.now(timezone.utc)

    if fp == "cheque":
        # Normalizar a lista de cheques
        cheques_to_process = list(payload.cheques or [])
        if not cheques_to_process and (payload.cheque_id or payload.numero_cheque):
            from api.src.financial.schemas import MultiSupplierChequeItem
            cheques_to_process = [
                MultiSupplierChequeItem(
                    cheque_id=payload.cheque_id,
                    numero_cheque=payload.numero_cheque,
                    banco_cheque=payload.banco_cheque,
                    titular_cheque=payload.titular_cheque,
                    fecha_cheque_emision=payload.fecha_cheque_emision,
                    fecha_cheque_vencimiento=payload.fecha_cheque_vencimiento,
                    es_cheque_diferido=payload.es_cheque_diferido,
                    monto=total_desembolso_declarado,
                    bank_account_id=payload.bank_account_id,
                )
            ]

        if not cheques_to_process:
            raise HTTPException(status_code=400, detail="Debe especificar al menos un cheque para el pago.")

        total_cheques_sum = sum(Decimal(str(ch.monto)) for ch in cheques_to_process)
        if abs(total_cheques_sum - total_desembolso_declarado) > Decimal("50"):
            raise HTTPException(
                status_code=400,
                detail=f"La suma de los cheques (₲ {total_cheques_sum:,.0f}) no coincide con el total de desembolso (₲ {total_desembolso_declarado:,.0f})."
            )

        for ch_item in cheques_to_process:
            if ch_item.cheque_id:
                # Cheque existente
                ch_res = await db.execute(select(Cheque).where(Cheque.id == ch_item.cheque_id, Cheque.company_id == cid))
                c_obj = ch_res.scalar_one_or_none()
                if not c_obj:
                    raise HTTPException(status_code=404, detail="El cheque seleccionado no existe.")

                consumed_res = await db.execute(
                    select(func.coalesce(func.sum(SupplierPaymentOrderDisbursement.monto_pyg), 0))
                    .where(SupplierPaymentOrderDisbursement.cheque_id == c_obj.id)
                )
                consumed_monto = consumed_res.scalar_one() or Decimal("0")
                disponible = Decimal(str(c_obj.monto or 0)) - consumed_monto
                if Decimal(str(ch_item.monto)) > disponible:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Saldo insuficiente en cheque N° {c_obj.numero}. Total: ₲ {c_obj.monto:,.0f} | Disponible: ₲ {disponible:,.0f} | Requerido por lote: ₲ {Decimal(str(ch_item.monto)):,.0f}"
                    )

                db.add(ChequeHistorial(
                    cheque_id=c_obj.id,
                    estado_anterior=c_obj.estado,
                    estado_nuevo=c_obj.estado,
                    user_id=uuid.UUID(user_id) if user_id else None,
                    user_nombre=user_nombre or "Finanzas",
                    notas=f"Asignado a Lote Multi-Proveedor ({len(payload.items)} prov.) por ₲ {Decimal(str(ch_item.monto)):,.0f}",
                ))
                cheque_objs.append(c_obj)
            else:
                if not ch_item.numero_cheque:
                    raise HTTPException(status_code=400, detail="Debe indicar el número de cheque.")

                fecha_em = ch_item.fecha_cheque_emision or _today()
                fecha_venc = ch_item.fecha_cheque_vencimiento or fecha_em
                es_dif = bool(ch_item.es_cheque_diferido or (fecha_venc > fecha_em))

                banco_resuelto = ch_item.banco_cheque
                b_acct_id = ch_item.bank_account_id or payload.bank_account_id
                if (not banco_resuelto or banco_resuelto == "Banco") and b_acct_id:
                    ba_obj = await db.get(BankAccount, b_acct_id)
                    if ba_obj:
                        banco_resuelto = ba_obj.banco
                if not banco_resuelto:
                    banco_resuelto = "BANCO CONTINENTAL"

                c_obj = Cheque(
                    company_id=cid,
                    numero=ch_item.numero_cheque,
                    numero_confiable=True,
                    banco_emisor=banco_resuelto,
                    bank_account_id=b_acct_id,
                    beneficiario=ch_item.titular_cheque or payload.titular_cheque or f"Lote Brasil ({len(payload.items)} proveedores)",
                    tipo_cheque="emitido",
                    monto=Decimal(str(ch_item.monto)),
                    moneda="PYG",
                    fecha_emision=fecha_em,
                    fecha_entrega=_today(),
                    fecha_pago=fecha_venc,
                    diferido=es_dif,
                    estado="pendiente",
                    concepto=f"Lote Multi-Proveedor / Brasil ({len(payload.items)} proveedores)",
                    notas=payload.observaciones or f"Cheque por pago agrupado (Dif. Cambio: ₲ {diff_cambio_total:+,.0f})",
                    created_by=uuid.UUID(user_id) if user_id else None,
                )
                db.add(c_obj)
                await db.flush()
                created_cheque_ids.add(c_obj.id)

                db.add(ChequeHistorial(
                    cheque_id=c_obj.id,
                    estado_anterior=None,
                    estado_nuevo="pendiente",
                    user_id=uuid.UUID(user_id) if user_id else None,
                    user_nombre=user_nombre or "Finanzas",
                    notas=f"Emitido en Lote Multi-Proveedor ({len(payload.items)} prov.) por ₲ {Decimal(str(ch_item.monto)):,.0f}",
                ))
                cheque_objs.append(c_obj)

        cheque_obj = cheque_objs[0] if cheque_objs else None

    elif fp == "transferencia":
        if not payload.bank_account_id:
            raise HTTPException(status_code=400, detail="Debe seleccionar la cuenta bancaria de origen para la transferencia.")

        b_res = await db.execute(
            select(BankAccount).where(BankAccount.id == payload.bank_account_id, BankAccount.company_id == cid)
        )
        bank_acc_obj = b_res.scalar_one_or_none()
        if not bank_acc_obj:
            raise HTTPException(status_code=404, detail="Cuenta bancaria no encontrada.")

        bt_batch, absorbed_batch = await record_or_absorb_bank_tx(
            db,
            company_id=cid,
            bank_account=bank_acc_obj,
            fecha=fecha_pago_efectiva,
            tipo="debito",
            monto=total_desembolso_declarado,
            moneda="PYG",
            descripcion=f"Transferencia Lote Multi-Proveedor ({len(payload.items)} prov.)",
            referencia=payload.referencia_transferencia,
            contraparte=payload.titular_cheque or "Lote Proveedores",
            categoria="proveedores",
            conciliado=True,
        )
        await db.flush()

    elif fp == "boveda":
        moneda_batch = (payload.moneda_desembolso or "").upper().strip()
        if moneda_batch in ("PYG", "BRL", "USD"):
            moneda_vault_batch = moneda_batch
        elif moneda_batch == "":
            is_usd_batch = any((getattr(it, "moneda", "") or "").upper() == "USD" for it in payload.items)
            is_brl_batch = (not is_usd_batch) and any((getattr(it, "moneda", "") or "").upper() == "BRL" for it in payload.items)
            moneda_vault_batch = "USD" if is_usd_batch else ("BRL" if is_brl_batch else "PYG")
        else:
            raise HTTPException(status_code=400, detail=f"Moneda de desembolso no soportada para Bóveda: {moneda_batch}")

        if moneda_vault_batch in ("BRL", "USD"):
            incompatible = [
                (getattr(it, "moneda", "") or "PYG").upper()
                for it in payload.items
                if (getattr(it, "moneda", "") or "PYG").upper() != moneda_vault_batch
            ]
            if incompatible:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Desembolso de Bóveda en {moneda_vault_batch} requiere que todos los proveedores del lote "
                        f"estén expresados en {moneda_vault_batch} (se encontraron ítems en {', '.join(sorted(set(incompatible)))})."
                    ),
                )

        if moneda_vault_batch == "USD":
            total_vault_batch = payload.monto_total_desembolso_usd or sum(
                Decimal(str(it.monto_moneda)) for it in payload.items if (getattr(it, "moneda", "") or "").upper() == "USD"
            )
            if not total_vault_batch:
                total_vault_batch = sum(Decimal(str(it.monto_moneda)) for it in payload.items)
            bov_col = VaultEntry.monto_usd
        elif moneda_vault_batch == "BRL":
            total_vault_batch = payload.monto_total_desembolso_brl or sum(
                Decimal(str(it.monto_moneda)) for it in payload.items if (getattr(it, "moneda", "") or "").upper() == "BRL"
            )
            if not total_vault_batch:
                total_vault_batch = sum(Decimal(str(it.monto_moneda)) for it in payload.items)
            bov_col = VaultEntry.monto_brl
        else:
            total_vault_batch = total_desembolso_declarado
            bov_col = VaultEntry.monto_pyg

        if total_vault_batch <= Decimal("0"):
            raise HTTPException(status_code=400, detail="El monto total a egresar de Bóveda debe ser mayor a 0.")

        bov_saldo_res = await db.execute(
            select(func.coalesce(func.sum(bov_col), 0))
            .where(VaultEntry.company_id == cid, VaultEntry.estado == "en_boveda")
        )
        saldo_boveda = Decimal(str(bov_saldo_res.scalar_one() or 0))
        if saldo_boveda < total_vault_batch:
            if moneda_vault_batch == "USD":
                detail_msg = (
                    f"Saldo insuficiente de Dólares (US$) en Bóveda Central. "
                    f"Disponible: US$ {saldo_boveda:,.2f} | Solicitado por lote: US$ {total_vault_batch:,.2f}"
                )
            elif moneda_vault_batch == "BRL":
                detail_msg = (
                    f"Saldo insuficiente de Reales (R$) en Bóveda Central. "
                    f"Disponible: R$ {saldo_boveda:,.2f} | Solicitado por lote: R$ {total_vault_batch:,.2f}"
                )
            else:
                detail_msg = (
                    f"Saldo insuficiente en Bóveda Central. "
                    f"Disponible: ₲ {saldo_boveda:,.0f} | Solicitado: ₲ {total_vault_batch:,.0f}"
                )
            raise HTTPException(status_code=400, detail=detail_msg)

        # Pre-validar coherencia cambiaria de todos los ítems antes de crear OPs
        has_fx_items = any((getattr(it, "moneda", "") or "PYG").upper() in ("BRL", "USD") for it in payload.items)
        if moneda_vault_batch in ("BRL", "USD") or has_fx_items:
            pre_sum_dif = Decimal("0")
            pre_sum_vault = Decimal("0")
            for idx_pre, it_pre in enumerate(payload.items):
                it_mon_pre = (getattr(it_pre, "moneda", "") or "PYG").upper()
                m_pyg_pre = Decimal(str(it_pre.monto_pyg))
                if getattr(it_pre, "diferencia_cambio", None) is not None and it_pre.diferencia_cambio != Decimal("0"):
                    d_pre = Decimal(str(it_pre.diferencia_cambio))
                    if idx_pre < len(payload.items) - 1:
                        pre_sum_dif += d_pre
                elif diff_cambio_total != Decimal("0") and total_items_pyg > Decimal("0"):
                    if idx_pre == len(payload.items) - 1:
                        d_pre = diff_cambio_total - pre_sum_dif
                    else:
                        d_pre = (diff_cambio_total * m_pyg_pre / total_items_pyg).quantize(Decimal("1"))
                        pre_sum_dif += d_pre
                else:
                    d_pre = Decimal("0")
                m_disb_pre = m_pyg_pre + d_pre
                if moneda_vault_batch in ("BRL", "USD"):
                    if idx_pre == len(payload.items) - 1:
                        amt_pre = total_vault_batch - pre_sum_vault
                    else:
                        amt_pre = Decimal(str(it_pre.monto_moneda))
                        pre_sum_vault += amt_pre
                    target_mon_pre = moneda_vault_batch
                else:
                    if it_mon_pre not in ("BRL", "USD"):
                        continue
                    amt_pre = Decimal(str(it_pre.monto_moneda))
                    target_mon_pre = it_mon_pre

                if amt_pre <= Decimal("0"):
                    raise HTTPException(status_code=400, detail="El monto en moneda extranjera de cada proveedor debe ser mayor a 0.")
                tc_pre = (m_disb_pre / amt_pre).quantize(Decimal("0.01"))
                if target_mon_pre == "BRL" and (tc_pre < Decimal("500") or tc_pre > Decimal("3000")):
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Inconsistencia cambiaria en Bóveda R$: cotización ₲ {tc_pre:,.2f}/R$ "
                            f"fuera de rango razonable (500 - 3.000 Gs/R$). Verifique separadores y decimales."
                        ),
                    )
                if target_mon_pre == "USD" and (tc_pre < Decimal("4000") or tc_pre > Decimal("12000")):
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Inconsistencia cambiaria en Bóveda US$: cotización ₲ {tc_pre:,.2f}/US$ "
                            f"fuera de rango razonable (4.000 - 12.000 Gs/US$). Verifique separadores y decimales."
                        ),
                    )

    # 3. Iterar cada proveedor y generar su OP individual
    sum_dif_asignada = Decimal("0")
    sum_vault_asignado = Decimal("0")
    created_orders = []

    for idx, item in enumerate(payload.items):
        sup_res = await db.execute(select(Supplier).where(Supplier.id == item.supplier_id, Supplier.company_id == cid))
        sup = sup_res.scalar_one_or_none()
        if not sup:
            raise HTTPException(status_code=404, detail=f"Proveedor con ID {item.supplier_id} no encontrado.")

        num_orden = await _generate_order_number(db, cid)
        monto_item_pyg = Decimal(str(item.monto_pyg))
        monto_moneda = Decimal(str(item.monto_moneda))
        tc = Decimal(str(item.tipo_cambio or 1))

        # Calcular la diferencia de cambio imputada para este proveedor
        if getattr(item, "diferencia_cambio", None) is not None and item.diferencia_cambio != Decimal("0"):
            diff_item = Decimal(str(item.diferencia_cambio))
            if idx < len(payload.items) - 1:
                sum_dif_asignada += diff_item
        elif diff_cambio_total != Decimal("0") and total_items_pyg > Decimal("0"):
            if idx == len(payload.items) - 1:
                diff_item = diff_cambio_total - sum_dif_asignada
            else:
                diff_item = (diff_cambio_total * monto_item_pyg / total_items_pyg).quantize(Decimal("1"))
                sum_dif_asignada += diff_item
        else:
            diff_item = Decimal("0")

        total_ret = sum(Decimal(str(a.monto_retencion or 0)) for a in item.allocations)
        monto_disb_pyg = monto_item_pyg + diff_item

        dif_obs = f" [Dif. Cambio: ₲ {diff_item:+,.0f}]" if diff_item != Decimal("0") else ""
        op = SupplierPaymentOrder(
            company_id=cid,
            supplier_id=sup.id,
            numero_orden=num_orden,
            fecha_emision=_today(),
            fecha_pago=fecha_pago_efectiva,
            estado="pagado",
            moneda="PYG",
            monto_total=monto_item_pyg + total_ret,
            monto_retenido=total_ret,
            monto_neto=monto_item_pyg,
            diferencia_cambio=diff_item,
            observaciones=f"[Lote Multi-Proveedor / Brasil]{dif_obs} {item.observaciones or payload.observaciones or ''}".strip(),
            recibo_proveedor=item.recibo_proveedor,
            created_by=uuid.UUID(user_id) if user_id else None,
        )
        db.add(op)
        await db.flush()

        # Allocations y amortización de facturas
        for alloc in item.allocations:
            inv_res = await db.execute(
                select(SupplierInvoice).where(SupplierInvoice.id == alloc.invoice_id, SupplierInvoice.company_id == cid)
            )
            inv = inv_res.scalar_one_or_none()
            if not inv:
                raise HTTPException(status_code=404, detail=f"Factura {alloc.invoice_id} no encontrada.")

            m_aplicado = Decimal(str(alloc.monto_aplicado))
            m_ret = Decimal(str(alloc.monto_retencion or 0))
            saldo_ant = Decimal(str(inv.saldo_pendiente or inv.total))
            total_amort = m_aplicado
            saldo_rest = max(Decimal("0"), saldo_ant - total_amort)

            # Tolerancia de diferencia de cambio / centavos: si el saldo restante es un micro-remanente (<= 20.000 Gs)
            # se absorbe como Diferencia de Cambio para cerrar la factura como 'pagada'.
            diff_centavos = Decimal("0")
            if (item.moneda == "BRL" or payload.moneda_desembolso == "BRL") and Decimal("0") < saldo_rest <= Decimal("20000"):
                diff_centavos = saldo_rest
                saldo_rest = Decimal("0")
                op.diferencia_cambio = (op.diferencia_cambio or Decimal("0")) + diff_centavos

            db.add(SupplierPaymentOrderAllocation(
                payment_order_id=op.id,
                invoice_id=inv.id,
                monto_aplicado=m_aplicado,
                monto_retencion=m_ret,
                saldo_anterior=saldo_ant,
                saldo_restante=saldo_rest,
            ))

            inv.saldo_pendiente = saldo_rest
            if inv.saldo_pendiente_brl is not None and inv.total and inv.total > 0 and saldo_rest > Decimal("0"):
                proporcion = min(Decimal("1"), total_amort / inv.total)
                amort_brl = (inv.total_brl or Decimal("0")) * proporcion
                inv.saldo_pendiente_brl = max(Decimal("0"), (inv.saldo_pendiente_brl or Decimal("0")) - amort_brl)
            if inv.saldo_pendiente <= Decimal("0"):
                inv.saldo_pendiente = Decimal("0")
                inv.estado = "pagada"
                if inv.saldo_pendiente_brl is not None:
                    inv.saldo_pendiente_brl = Decimal("0")
            else:
                inv.estado = "parcial"

            db.add(SupplierInvoicePayment(
                invoice_id=inv.id,
                payment_method="orden_de_pago",
                monto=m_aplicado,
                moneda="PYG",
                fecha_pago=fecha_pago_efectiva,
                referencia=f"{op.numero_orden} (Lote Brasil)",
                estado="conciliado",
            ))

        # Disbursement individual vinculado a esta OP
        disb_moneda = item.moneda or "PYG"
        disb_monto = monto_moneda
        disb_tc = tc
        disb_detalles: dict[str, Any] | None = None

        if fp == "boveda":
            if moneda_vault_batch in ("USD", "BRL"):
                if idx == len(payload.items) - 1:
                    item_vault_amt = total_vault_batch - sum_vault_asignado
                else:
                    item_vault_amt = Decimal(str(item.monto_moneda))
                    sum_vault_asignado += item_vault_amt
            else:
                if idx == len(payload.items) - 1:
                    item_vault_amt = total_desembolso_declarado - sum_vault_asignado
                else:
                    item_vault_amt = monto_disb_pyg
                    sum_vault_asignado += item_vault_amt

            tc_effective = (
                (monto_disb_pyg / item_vault_amt).quantize(Decimal("0.01"))
                if (moneda_vault_batch in ("BRL", "USD") and item_vault_amt > Decimal("0"))
                else Decimal("1")
            )
            consumed, crm_id = await _consume_vault_fifo_for_op(
                db,
                cid,
                op.numero_orden,
                sup.razon_social,
                moneda_vault_batch,
                item_vault_amt,
                tc_effective,
                now_dt,
                user_id,
                user_nombre,
            )
            disb_moneda = moneda_vault_batch
            disb_monto = item_vault_amt
            if moneda_vault_batch == "PYG":
                disb_tc = Decimal("1")
            elif disb_tc <= Decimal("1") and moneda_vault_batch in ("BRL", "USD"):
                disb_tc = tc_effective
            disb_detalles = {
                "moneda_origen": moneda_vault_batch,
                "monto_moneda": str(item_vault_amt),
                "tipo_cambio": str(tc_effective),
                "vault_entries_consumed": consumed,
                "cash_register_movement_id": crm_id,
                "shared_batch": len(payload.items) > 1,
            }
        elif fp == "transferencia":
            disb_detalles = {
                "bank_transaction_id": str(bt_batch.id) if bt_batch else None,
                "absorbed_statement": bool(absorbed_batch),
                "shared_batch": len(payload.items) > 1,
            }
        elif fp == "cheque":
            disb_detalles = {
                "created_cheque": bool(cheque_obj and cheque_obj.id in created_cheque_ids),
                "created_cheque_ids": [str(cid_ch) for cid_ch in created_cheque_ids],
                "shared_batch": len(payload.items) > 1,
                "cheque_ids": [str(c.id) for c in cheque_objs],
            }

        disb = SupplierPaymentOrderDisbursement(
            payment_order_id=op.id,
            forma_pago=fp,
            monto=disb_monto,
            moneda=disb_moneda,
            tipo_cambio=disb_tc,
            monto_pyg=monto_disb_pyg,
            bank_account_id=payload.bank_account_id if fp == "transferencia" else (cheque_obj.bank_account_id if cheque_obj else None),
            referencia_transferencia=payload.referencia_transferencia if fp == "transferencia" else None,
            cheque_id=cheque_obj.id if cheque_obj else None,
            numero_cheque=cheque_obj.numero if cheque_obj else None,
            banco_cheque=cheque_obj.banco_emisor if cheque_obj else None,
            fecha_cheque_emision=cheque_obj.fecha_emision if cheque_obj else None,
            fecha_cheque_vencimiento=cheque_obj.fecha_pago if cheque_obj else None,
            es_cheque_diferido=cheque_obj.diferido if cheque_obj else False,
            titular_cheque=cheque_obj.beneficiario if cheque_obj else None,
            observaciones=f"Lote Multi-Proveedor{f' (Imputación Cheque: ₲ {monto_disb_pyg:,.0f}, Dif. Cambio: ₲ {diff_item:+,.0f})' if diff_item != Decimal('0') else ''} {item.observaciones or ''}".strip(),
            detalles=disb_detalles,
        )
        db.add(disb)

        # Si hubo diferencia de cambio, registrar renglón complementario de Diferencia de Cambio
        if diff_item != Decimal("0"):
            disb_dif = SupplierPaymentOrderDisbursement(
                payment_order_id=op.id,
                forma_pago="diferencia_cambio",
                monto=abs(diff_item),
                moneda="PYG",
                tipo_cambio=Decimal("1"),
                monto_pyg=diff_item,
                observaciones=f"Diferencia de Cambio Imputada ({'Sobrecosto / Pérdida Cambiaria' if diff_item > 0 else 'Ganancia Cambiaria Favorable'})",
            )
            db.add(disb_dif)

        created_orders.append({
            "order_id": str(op.id),
            "numero_orden": op.numero_orden,
            "supplier_id": str(sup.id),
            "supplier_nombre": sup.razon_social,
            "monto_pyg": float(monto_item_pyg),
            "monto_moneda": float(monto_moneda),
            "diferencia_cambio": float(diff_item),
            "moneda": item.moneda,
        })

    await db.commit()

    return {
        "success": True,
        "message": f"Se procesó con éxito el Lote Multi-Proveedor con {len(created_orders)} órdenes de pago.",
        "forma_pago": fp,
        "total_pyg": float(total_desembolso_declarado),
        "total_facturas_pyg": float(total_items_pyg),
        "diferencia_cambio_total": float(diff_cambio_total),
        "cheque_id": str(cheque_obj.id) if cheque_obj else None,
        "numero_cheque": cheque_obj.numero if cheque_obj else None,
        "order_ids": [o["order_id"] for o in created_orders],
        "orders": created_orders,
    }


async def get_batch_payment_report_data(
    db: AsyncSession,
    company_id: str,
    order_ids: list[str] | None = None,
    cheque_id: str | None = None,
) -> dict:
    """Recupera toda la información analítica de un conjunto de Órdenes de Pago
    generadas en un Lote Multi-Proveedor para emitir el acta PDF de uso interno.
    Soporta búsqueda por lista de order_ids o por cheque_id.
    """
    cid = uuid.UUID(company_id)
    uuids = []
    if order_ids:
        uuids = [uuid.UUID(oid.strip()) for oid in order_ids if oid.strip()]
    elif cheque_id:
        chq_uuid = uuid.UUID(cheque_id.strip())
        disbs_q = await db.execute(
            select(SupplierPaymentOrderDisbursement.payment_order_id)
            .where(SupplierPaymentOrderDisbursement.cheque_id == chq_uuid)
        )
        uuids = [r[0] for r in disbs_q.all()]

    if not uuids:
        raise HTTPException(status_code=400, detail="No se proporcionaron órdenes de pago ni un cheque válido para el lote.")

    stmt = (
        select(SupplierPaymentOrder)
        .where(SupplierPaymentOrder.company_id == cid, SupplierPaymentOrder.id.in_(uuids))
        .order_by(SupplierPaymentOrder.created_at.asc())
    )
    res = await db.execute(stmt)
    orders_db = list(res.scalars().all())
    if not orders_db:
        raise HTTPException(status_code=404, detail="No se encontraron órdenes de pago para el lote especificado.")

    orders_data = []
    instrument_data = {}
    total_desembolsado_pyg = Decimal("0")
    total_facturas_pyg = Decimal("0")
    total_diff_pyg = Decimal("0")
    total_moneda_extranjera = Decimal("0")
    moneda_ext = None
    fecha_operacion = None
    obs_list = []

    from api.src.cheques.models import Cheque
    from api.src.financial.models import BankAccount

    for o in orders_db:
        sup_res = await db.execute(select(Supplier).where(Supplier.id == o.supplier_id))
        sup = sup_res.scalar_one_or_none()

        allocs_res = await db.execute(
            select(SupplierPaymentOrderAllocation, SupplierInvoice)
            .join(SupplierInvoice, SupplierInvoice.id == SupplierPaymentOrderAllocation.invoice_id)
            .where(SupplierPaymentOrderAllocation.payment_order_id == o.id)
        )
        allocs_list = []
        for alloc, inv in allocs_res.all():
            allocs_list.append({
                "id": str(alloc.id),
                "invoice_id": str(alloc.invoice_id),
                "numero_factura": inv.numero_factura if inv else "Factura",
                "timbrado": inv.timbrado if inv else "",
                "monto_aplicado": float(alloc.monto_aplicado or 0),
                "monto_retencion": float(alloc.monto_retencion or 0),
                "saldo_anterior": float(alloc.saldo_anterior or 0),
                "saldo_restante": float(alloc.saldo_restante or 0),
            })
            total_facturas_pyg += Decimal(str(alloc.monto_aplicado or 0))

        disb_res = await db.execute(
            select(SupplierPaymentOrderDisbursement)
            .where(SupplierPaymentOrderDisbursement.payment_order_id == o.id)
        )
        disbs_db = list(disb_res.scalars().all())
        disbs_list = []
        for d in disbs_db:
            if d.forma_pago == "diferencia_cambio":
                continue
            disbs_list.append({
                "id": str(d.id),
                "forma_pago": d.forma_pago,
                "monto": float(d.monto or 0),
                "moneda": d.moneda,
                "tipo_cambio": float(d.tipo_cambio or 1),
                "monto_pyg": float(d.monto_pyg or 0),
                "numero_cheque": d.numero_cheque,
                "banco_cheque": d.banco_cheque,
                "titular_cheque": d.titular_cheque,
                "referencia_transferencia": d.referencia_transferencia,
            })
            if not instrument_data:
                instrument_data["tipo"] = d.forma_pago
                if d.forma_pago == "cheque":
                    instrument_data["numero_cheque"] = d.numero_cheque
                    instrument_data["banco_cheque"] = d.banco_cheque
                    instrument_data["titular_cheque"] = d.titular_cheque
                    instrument_data["fecha_emision"] = d.fecha_cheque_emision or o.fecha_emision
                    instrument_data["fecha_vencimiento"] = d.fecha_cheque_vencimiento or o.fecha_pago
                    instrument_data["es_diferido"] = d.es_cheque_diferido
                    if d.cheque_id:
                        chq_res = await db.execute(select(Cheque).where(Cheque.id == d.cheque_id))
                        chq_obj = chq_res.scalar_one_or_none()
                        if chq_obj:
                            instrument_data["numero_cheque"] = chq_obj.numero
                            instrument_data["banco_cheque"] = chq_obj.banco_emisor
                            instrument_data["titular_cheque"] = chq_obj.beneficiario
                            instrument_data["fecha_emision"] = chq_obj.fecha_emision
                            instrument_data["fecha_vencimiento"] = chq_obj.fecha_pago
                            instrument_data["es_diferido"] = chq_obj.diferido
                            if chq_obj.bank_account_id:
                                b_res = await db.execute(select(BankAccount).where(BankAccount.id == chq_obj.bank_account_id))
                                b_acc = b_res.scalar_one_or_none()
                                if b_acc:
                                    instrument_data["cuenta_bancaria"] = f"{b_acc.banco} ({b_acc.numero_cuenta or 'S/N'})"
                elif d.forma_pago == "transferencia":
                    instrument_data["referencia_transferencia"] = d.referencia_transferencia
                    instrument_data["titular_cheque"] = d.titular_cheque
                    if d.bank_account_id:
                        b_res = await db.execute(select(BankAccount).where(BankAccount.id == d.bank_account_id))
                        b_acc = b_res.scalar_one_or_none()
                        if b_acc:
                            instrument_data["banco"] = b_acc.banco
                            instrument_data["cuenta_bancaria"] = b_acc.numero_cuenta

            if d.moneda and d.moneda != "PYG":
                moneda_ext = d.moneda
                total_moneda_extranjera += Decimal(str(d.monto or 0))

        m_neto = Decimal(str(o.monto_neto or 0))
        m_diff = Decimal(str(o.diferencia_cambio or 0))
        total_desembolsado_pyg += m_neto
        total_diff_pyg += m_diff

        if o.observaciones:
            obs_clean = o.observaciones.replace("[Lote Multi-Proveedor / Brasil]", "").strip()
            if obs_clean and obs_clean not in obs_list:
                obs_list.append(obs_clean)

        if not fecha_operacion:
            fecha_operacion = o.fecha_pago or o.fecha_emision

        orders_data.append({
            "order_id": str(o.id),
            "numero_orden": o.numero_orden,
            "fecha_emision": str(o.fecha_emision),
            "fecha_pago": str(o.fecha_pago or o.fecha_emision),
            "estado": o.estado,
            "supplier_id": str(sup.id) if sup else "",
            "supplier_nombre": sup.razon_social if sup else "Proveedor",
            "supplier_ruc": sup.ruc if sup else "",
            "monto_pyg": float(m_neto),
            "monto_moneda": float(disbs_list[0]["monto"]) if disbs_list else float(m_neto),
            "moneda": disbs_list[0]["moneda"] if disbs_list else "PYG",
            "diferencia_cambio": float(m_diff),
            "recibo_proveedor": o.recibo_proveedor or "-",
            "allocations": allocs_list,
            "disbursements": disbs_list,
        })

    if instrument_data.get("tipo") == "cheque" and instrument_data.get("numero_cheque"):
        identificador = f"CHEQUE #{instrument_data['numero_cheque']}"
    else:
        identificador = f"LOTE-{orders_db[0].numero_orden}-AL-{orders_db[-1].numero_orden}"

    instrument_data["monto_pyg"] = float(total_desembolsado_pyg)

    return {
        "identificador": identificador,
        "fecha_operacion": fecha_operacion,
        "instrument": instrument_data,
        "observaciones_generales": " | ".join(obs_list) if obs_list else "Pago agrupado a proveedores procesado exitosamente.",
        "totales": {
            "total_desembolsado_pyg": float(total_desembolsado_pyg),
            "total_facturas_pyg": float(total_facturas_pyg),
            "total_diferencia_cambio_pyg": float(total_diff_pyg),
            "total_moneda_extranjera": float(total_moneda_extranjera) if total_moneda_extranjera > 0 else None,
            "moneda_extranjera": moneda_ext,
        },
        "orders": orders_data,
    }


async def list_unbilled_purchase_receipts(
    db: AsyncSession,
    company_id: str,
    supplier_id: str | None = None
) -> list[dict]:
    """Lista las recepciones / notas de control interno de depósito que aún no han sido facturadas legalmente."""
    cid = uuid.UUID(company_id)

    # Subconsulta de recepciones ya asociadas a una factura
    invoiced_subq = (
        select(SupplierInvoice.receipt_id)
        .where(SupplierInvoice.company_id == cid, SupplierInvoice.receipt_id.isnot(None))
        .subquery()
    )

    stmt = (
        select(PurchaseReceipt, Supplier.razon_social, Supplier.ruc)
        .outerjoin(Supplier, Supplier.id == PurchaseReceipt.supplier_id)
        .where(
            PurchaseReceipt.company_id == cid,
            PurchaseReceipt.estado != "facturado",
            PurchaseReceipt.estado != "cancelado",
            PurchaseReceipt.id.notin_(select(invoiced_subq))
        )
    )
    if supplier_id:
        stmt = stmt.where(PurchaseReceipt.supplier_id == uuid.UUID(supplier_id))

    stmt = stmt.order_by(PurchaseReceipt.fecha.desc())
    rows = (await db.execute(stmt)).all()

    results = []
    for r, sup_nombre, sup_ruc in rows:
        results.append({
            "id": str(r.id),
            "numero": r.numero,
            "proveedor_ref": r.proveedor_ref or "S/N",
            "supplier_id": str(r.supplier_id) if r.supplier_id else None,
            "supplier_nombre": sup_nombre or "Proveedor No Asignado",
            "supplier_ruc": sup_ruc or "-",
            "fecha": r.fecha.isoformat() if r.fecha else None,
            "total": float(r.total or 0),
            "observaciones": r.observaciones or "",
            "estado": r.estado,
        })
    return results


async def settle_vales_and_pay(
    db: AsyncSession,
    company_id: str,
    payload: SettleValesAndPayRequest,
    user_id: str | None = None,
    user_nombre: str | None = None
) -> dict:
    """Flujo de liquidación en ventanilla para frutihorti / entregas diarias por nota de control interno:
    1. Registra la Factura Legal emitida en el acto de cobro.
    2. Vincula y marca las Notas de Recepción / Vales como facturados.
    3. Emite la Orden de Pago (OP) y liquida en el acto con Bóveda, Fondo Fijo, Cheque o Transferencia.
    """
    cid = uuid.UUID(company_id)
    sup_res = await db.execute(select(Supplier).where(Supplier.id == payload.supplier_id, Supplier.company_id == cid))
    supplier = sup_res.scalar_one_or_none()
    if not supplier:
        raise HTTPException(status_code=404, detail="Proveedor no encontrado.")

    monto_factura = Decimal(str(payload.monto_total_factura))
    if monto_factura <= Decimal("0"):
        raise HTTPException(status_code=400, detail="El monto de la factura debe ser mayor a 0.")

    # 1. Verificar si la factura ya existe para este proveedor
    inv_check = await db.execute(
        select(SupplierInvoice).where(
            SupplierInvoice.company_id == cid,
            SupplierInvoice.supplier_id == supplier.id,
            SupplierInvoice.numero_factura == payload.numero_factura.strip()
        )
    )
    if inv_check.scalar_one_or_none():
        raise HTTPException(
            status_code=400,
            detail=f"Ya existe una factura registrada con el número '{payload.numero_factura}' para este proveedor."
        )

    # 2. Cargar y marcar las recepciones
    vales_refs = []
    total_vales = Decimal("0")
    primary_receipt_id = None

    if payload.receipt_ids:
        rc_res = await db.execute(
            select(PurchaseReceipt).where(
                PurchaseReceipt.id.in_(payload.receipt_ids),
                PurchaseReceipt.company_id == cid
            )
        )
        receipts = list(rc_res.scalars().all())
        for rc in receipts:
            rc.estado = "facturado"
            ref_str = rc.proveedor_ref or rc.numero
            vales_refs.append(ref_str)
            total_vales += Decimal(str(rc.total or 0))
            rc.observaciones = f"Facturado con Factura {payload.numero_factura} el {payload.fecha_factura}. {rc.observaciones or ''}".strip()
        if receipts:
            primary_receipt_id = receipts[0].id

    for v in payload.vales_adicionales:
        vales_refs.append(v.numero_vale or v.descripcion)
        total_vales += Decimal(str(v.monto or 0))

    # 3. Crear Factura Legal
    vales_summary = ", ".join(vales_refs) if vales_refs else "Entregas varias"
    invoice = SupplierInvoice(
        company_id=cid,
        supplier_id=supplier.id,
        numero_factura=payload.numero_factura.strip(),
        timbrado=payload.timbrado,
        cdc=payload.cdc,
        fecha_emision=payload.fecha_factura,
        fecha_recepcion=payload.fecha_factura,
        fecha_vencimiento=payload.fecha_factura,
        total=monto_factura,
        saldo_pendiente=Decimal("0"),
        moneda="PYG",
        tipo_cambio=Decimal("1"),
        receipt_id=primary_receipt_id,
        condicion=payload.condicion or "contado",
        tipo_comprobante="factura",
        estado="pagada",
        concepto=f"Liquidación Frutihorti / Vales: {vales_summary}"[:300],
        created_by=uuid.UUID(user_id) if user_id else None,
    )
    db.add(invoice)
    await db.flush()

    # 4. Crear Orden de Pago (OP)
    num_orden = await _generate_order_number(db, cid)
    op = SupplierPaymentOrder(
        company_id=cid,
        supplier_id=supplier.id,
        numero_orden=num_orden,
        fecha_emision=_today(),
        fecha_pago=payload.fecha_factura or _today(),
        estado="pagado",
        moneda="PYG",
        monto_total=monto_factura,
        monto_retenido=Decimal("0"),
        monto_neto=monto_factura,
        observaciones=f"[Liquidación Vales / Frutihorti] Factura {invoice.numero_factura} — Vales: {vales_summary}. {payload.observaciones or ''}".strip(),
        recibo_proveedor=payload.recibo_proveedor,
        created_by=uuid.UUID(user_id) if user_id else None,
    )
    db.add(op)
    await db.flush()

    # 5. Allocation & Pago Factura
    db.add(SupplierPaymentOrderAllocation(
        payment_order_id=op.id,
        invoice_id=invoice.id,
        monto_aplicado=monto_factura,
        monto_retencion=Decimal("0"),
        saldo_anterior=monto_factura,
        saldo_restante=Decimal("0"),
    ))

    db.add(SupplierInvoicePayment(
        invoice_id=invoice.id,
        payment_method="orden_de_pago",
        monto=monto_factura,
        moneda="PYG",
        fecha_pago=payload.fecha_factura or _today(),
        referencia=f"{op.numero_orden} (Liquidación Vales)",
        estado="conciliado",
    ))

    # 6. Desembolso
    disb_create = PaymentOrderDisbursementCreate(
        forma_pago=payload.forma_pago,
        monto=monto_factura,
        moneda="PYG",
        tipo_cambio=Decimal("1"),
        bank_account_id=payload.bank_account_id,
        referencia_transferencia=payload.referencia_transferencia,
        petty_cash_fund_id=payload.petty_cash_fund_id,
        cheque_id=payload.cheque_id,
        numero_cheque=payload.numero_cheque,
        banco_cheque=payload.banco_cheque,
        titular_cheque=payload.titular_cheque or supplier.razon_social,
        fecha_cheque_emision=payload.fecha_cheque_emision or _today(),
        fecha_cheque_vencimiento=payload.fecha_cheque_vencimiento or payload.fecha_cheque_emision or _today(),
        es_cheque_diferido=payload.es_cheque_diferido,
        monto_total_cheque=payload.monto_total_cheque,
        observaciones=f"Liquidación Vales Factura {invoice.numero_factura}",
    )

    disburse_payload = SupplierPaymentOrderDisburse(
        fecha_pago=payload.fecha_factura or _today(),
        recibo_proveedor=payload.recibo_proveedor,
        observaciones=f"Liquidación Vales Factura {invoice.numero_factura}",
        disbursements=[disb_create],
    )

    await _execute_disbursements_internal(
        db=db,
        order=op,
        supplier=supplier,
        payload=disburse_payload,
        user_id=user_id,
        user_nombre=user_nombre
    )

    await db.commit()

    return {
        "success": True,
        "message": f"Se liquidaron exitosamente las notas de entrega contra la Factura {invoice.numero_factura} y se emitió la Orden de Pago {op.numero_orden}.",
        "order_id": str(op.id),
        "numero_orden": op.numero_orden,
        "invoice_id": str(invoice.id),
        "numero_factura": invoice.numero_factura,
        "monto_total": float(monto_factura),
        "total_vales_liquidados": len(vales_refs),
    }


async def update_supplier_payment_agreement(
    db: AsyncSession,
    supplier_id: str,
    body: Any,
) -> dict | None:
    from api.src.purchases.models import Supplier
    import uuid
    res = await db.execute(select(Supplier).where(Supplier.id == uuid.UUID(supplier_id)))
    sup = res.scalar_one_or_none()
    if not sup:
        return None

    if body.plazo_credito_factura_dias is not None:
        sup.plazo_credito_factura_dias = body.plazo_credito_factura_dias
        sup.plazo_pago_dias = body.plazo_credito_factura_dias
    if body.plazo_credito_cheque_dias is not None:
        sup.plazo_credito_cheque_dias = body.plazo_credito_cheque_dias
    if body.formas_pago_acordadas is not None:
        sup.formas_pago_acordadas = body.formas_pago_acordadas
    if body.acuerdo_pago_tipo is not None:
        sup.acuerdo_pago_tipo = body.acuerdo_pago_tipo
    if body.acuerdo_pago_notas is not None:
        sup.acuerdo_pago_notas = body.acuerdo_pago_notas

    await db.flush()
    await db.refresh(sup)
    return {
        "id": str(sup.id),
        "razon_social": sup.razon_social,
        "plazo_pago_dias": sup.plazo_pago_dias,
        "plazo_credito_factura_dias": sup.plazo_credito_factura_dias,
        "plazo_credito_cheque_dias": sup.plazo_credito_cheque_dias,
        "formas_pago_acordadas": sup.formas_pago_acordadas or [],
        "acuerdo_pago_tipo": sup.acuerdo_pago_tipo or "contado",
        "acuerdo_pago_notas": sup.acuerdo_pago_notas or "",
    }



