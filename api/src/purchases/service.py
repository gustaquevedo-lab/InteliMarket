"""Purchases service — suppliers, orders, receipts, requisitions, forecasting, suggestions, budgets, reports"""

from sqlalchemy import select, text, case, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from datetime import datetime, timezone, date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import uuid
from uuid import UUID
import math
import logging
import re
from typing import Any, Optional

logger = logging.getLogger(__name__)

from fastapi import HTTPException
from api.src.purchases.models import (
    Supplier, PurchaseOrder, PurchaseOrderItem, PurchaseOrderHistory,
    PurchaseReceipt, PurchaseReceiptItem,
    PurchaseRequisition, PurchaseRequisitionItem,
    SupplierContract, SupplierContractItem,
    SupplierEvaluation, SupplierPriceHistory,
    ForecastRule, ForecastProjection,
    PurchaseSuggestion, PurchaseBudget,
    PurchaseRfq, PurchaseRfqItem, PurchaseRfqResponse, PurchaseRfqResponseItem,
    SupplierNcRequest,
    ConsignmentSettlement, ConsignmentSettlementItem,
)
from api.src.purchases.schemas import (
    SupplierCreate, SupplierUpdate,
    POCreate, POUpdate, POItemInput,
    ReceiptCreate,
    RequisitionCreate, RequisitionUpdate, RequisitionItemInput,
    ContractCreate, ContractUpdate, ContractItemInput,
    EvaluationCreate,
    ForecastRuleCreate, ForecastRuleUpdate,
    BudgetCreate, BudgetUpdate,
    RfqCreate, RfqResponseSubmit,
    ConsignmentSettlementCreate, ConsignmentSettlementItemCreate,
)
from api.src.inventory.models import Stock, StockLot, InventoryMovement
from api.src.financial.models import SupplierInvoice, SupplierInvoiceItem
from api.src.products.models import Product
from api.src.purchases.utils import normalize_invoice_number, invoice_numbers_match


# ── Helpers ───────────────────────────────────────────────────────────────────

def calculate_taxes(precio: Decimal, cantidad: Decimal, descuento_pct: Decimal, iva_tasa: Decimal) -> dict:
    # En Paraguay y retail de supermercados, los precios de compra se pactan IVA INCLUIDO.
    # El total de la línea es precio * cantidad menos descuento.
    # El IVA se liquida a partir del total (IVA 10% = Total/11, IVA 5% = Total/21), no se adiciona encima.
    total_bruto = precio * cantidad
    descuento_monto = total_bruto * (descuento_pct / Decimal("100"))
    total_linea = total_bruto - descuento_monto
    if iva_tasa == Decimal("10"):
        iva_monto = (total_linea / Decimal("11")).quantize(Decimal("1"), rounding="ROUND_HALF_UP")
        base = total_linea - iva_monto
    elif iva_tasa == Decimal("5"):
        iva_monto = (total_linea / Decimal("21")).quantize(Decimal("1"), rounding="ROUND_HALF_UP")
        base = total_linea - iva_monto
    else:
        iva_monto = Decimal("0")
        base = total_linea

    return {
        "subtotal_bruto": total_bruto.quantize(Decimal("1")),
        "descuento_monto": descuento_monto.quantize(Decimal("1")),
        "iva_monto": iva_monto,
        "total": total_linea.quantize(Decimal("1")),
        "base": base.quantize(Decimal("1")),
    }


async def generate_po_number(db: AsyncSession) -> str:
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    result = await db.execute(
        select(PurchaseOrder).order_by(PurchaseOrder.created_at.desc()).limit(1)
    )
    last = result.scalar_one_or_none()
    seq = int(last.numero.split("-")[-1]) + 1 if last else 1
    return f"OC-{date_part}-{seq:06d}"


async def generate_receipt_number(db: AsyncSession) -> str:
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    result = await db.execute(
        select(PurchaseReceipt).order_by(PurchaseReceipt.created_at.desc()).limit(1)
    )
    last = result.scalar_one_or_none()
    seq = int(last.numero.split("-")[-1]) + 1 if last else 1
    return f"REC-{date_part}-{seq:06d}"


async def generate_requisition_number(db: AsyncSession) -> str:
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    result = await db.execute(
        select(PurchaseRequisition).order_by(PurchaseRequisition.created_at.desc()).limit(1)
    )
    last = result.scalar_one_or_none()
    seq = int(last.numero.split("-")[-1]) + 1 if last else 1
    return f"REQ-{date_part}-{seq:06d}"


async def generate_contract_number(db: AsyncSession) -> str:
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    result = await db.execute(
        select(SupplierContract).order_by(SupplierContract.created_at.desc()).limit(1)
    )
    last = result.scalar_one_or_none()
    seq = int(last.numero.split("-")[-1]) + 1 if last else 1
    return f"CTR-{date_part}-{seq:06d}"


async def add_po_history(db: AsyncSession, po_id: str, estado_anterior: str, estado_nuevo: str,
                         cambiado_por: str | None = None, cambiado_por_nombre: str | None = None,
                         observaciones: str | None = None):
    entry = PurchaseOrderHistory(
        purchase_order_id=uuid.UUID(po_id),
        estado_anterior=estado_anterior,
        estado_nuevo=estado_nuevo,
        cambiado_por=uuid.UUID(cambiado_por) if cambiado_por else None,
        cambiado_por_nombre=cambiado_por_nombre,
        observaciones=observaciones,
    )
    db.add(entry)


# ── Suppliers ─────────────────────────────────────────────────────────────────

async def create_supplier(db: AsyncSession, data: SupplierCreate) -> Supplier:
    supplier = Supplier(**data.model_dump())
    db.add(supplier)
    await db.flush()
    await db.refresh(supplier)
    return supplier


async def list_suppliers(
    db: AsyncSession,
    company_id: str,
    search: str | None = None,
    solo_mercaderia: bool = False,
    con_productos: bool = False,
) -> list[Supplier]:
    prod_cnt_subq = (
        select(func.count(Product.id))
        .where(Product.supplier_id == Supplier.id, Product.activo == True)
        .correlate(Supplier)
        .scalar_subquery()
    )

    query = select(Supplier, prod_cnt_subq.label("total_productos")).where(Supplier.company_id == uuid.UUID(company_id))

    if con_productos:
        subq_prods = select(Product.supplier_id).where(Product.supplier_id.is_not(None), Product.activo == True).distinct()
        query = query.where(Supplier.id.in_(subq_prods))
    elif solo_mercaderia:
        subq_prods = select(Product.supplier_id).where(Product.supplier_id.is_not(None), Product.activo == True).distinct()
        subq_po = (
            select(PurchaseOrder.supplier_id)
            .join(PurchaseOrderItem, PurchaseOrderItem.purchase_order_id == PurchaseOrder.id)
            .where(PurchaseOrder.supplier_id.is_not(None))
            .distinct()
        )
        query = query.where(
            (Supplier.id.in_(subq_prods)) | (Supplier.id.in_(subq_po))
        )

    if search:
        query = query.where(
            (Supplier.razon_social.ilike(f"%{search}%")) |
            (Supplier.ruc.ilike(f"%{search}%")) |
            (Supplier.contacto_nombre.ilike(f"%{search}%")) |
            (Supplier.nombre_fantasia.ilike(f"%{search}%"))
        )
    query = query.order_by(Supplier.razon_social)
    result = await db.execute(query)
    suppliers: list[Supplier] = []
    for sup, cnt in result.all():
        setattr(sup, "total_productos", int(cnt or 0))
        suppliers.append(sup)
    return suppliers


async def get_supplier(db: AsyncSession, supplier_id: str) -> Supplier | None:
    result = await db.execute(select(Supplier).where(Supplier.id == uuid.UUID(supplier_id)))
    sup = result.scalar_one_or_none()
    if sup:
        cnt = await db.scalar(
            select(func.count(Product.id)).where(Product.supplier_id == sup.id, Product.activo == True)
        )
        setattr(sup, "total_productos", int(cnt or 0))
    return sup


async def update_supplier(db: AsyncSession, supplier_id: str, data: SupplierUpdate) -> Supplier | None:
    supplier = await get_supplier(db, supplier_id)
    if not supplier:
        return None
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(supplier, key, value)
    await db.flush()
    await db.refresh(supplier)
    return supplier


async def delete_supplier(db: AsyncSession, supplier_id: str) -> bool:
    supplier = await get_supplier(db, supplier_id)
    if not supplier:
        return False
    supplier.activo = False
    await db.flush()
    return True


# ── Purchase Orders ───────────────────────────────────────────────────────────

async def create_purchase_order(db: AsyncSession, data: POCreate) -> PurchaseOrder:
    numero = await generate_po_number(db)
    subtotal = Decimal("0")
    descuento_total = Decimal("0")
    iva_10 = Decimal("0")
    iva_5 = Decimal("0")

    order = PurchaseOrder(
        company_id=data.company_id,
        supplier_id=data.supplier_id,
        numero=numero,
        fecha_entrega_estimada=data.fecha_entrega_estimada,
        estado="borrador",
        moneda=data.moneda,
        tipo_cambio=data.tipo_cambio,
        subtotal=Decimal("0"),
        total=Decimal("0"),
        observaciones=data.observaciones,
        user_id=data.user_id,
        tipo_compra=data.tipo_compra,
        prioridad=data.prioridad,
        condiciones_pago=data.condiciones_pago,
        dias_validez=data.dias_validez,
        shipping_cost=data.shipping_cost,
        insurance_cost=data.insurance_cost,
        customs_cost=data.customs_cost,
        otros_costos=data.otros_costos,
        created_by_name=data.created_by_name,
        seguimiento_numero=data.seguimiento_numero,
    )
    db.add(order)
    await db.flush()

    items_with_base: list[tuple[PurchaseOrderItem, Decimal]] = []
    for item_data in data.items:
        iva_tasa = item_data.iva_tasa or Decimal("10")
        taxes = calculate_taxes(
            item_data.precio_unitario,
            item_data.cantidad,
            item_data.descuento_pct,
            iva_tasa,
        )

        if iva_tasa == Decimal("10"):
            iva_10 += taxes["iva_monto"]
        elif iva_tasa == Decimal("5"):
            iva_5 += taxes["iva_monto"]

        subtotal += taxes["subtotal_bruto"]
        descuento_total += taxes["descuento_monto"]

        item = PurchaseOrderItem(
            purchase_order_id=order.id,
            product_id=item_data.product_id,
            variant_id=item_data.variant_id,
            descripcion=item_data.descripcion,
            cantidad=item_data.cantidad,
            precio_unitario=item_data.precio_unitario,
            descuento_pct=item_data.descuento_pct,
            iva_tasa=iva_tasa,
            total=taxes["total"],
            warehouse_id=item_data.warehouse_id,
            fecha_entrega_esperada=item_data.fecha_entrega_esperada,
        )
        db.add(item)
        items_with_base.append((item, taxes["subtotal_bruto"] - taxes["descuento_monto"]))

    shipping_total = data.shipping_cost + data.insurance_cost + data.customs_cost + data.otros_costos
    order.subtotal = subtotal.quantize(Decimal("1"))
    order.descuento_total = descuento_total.quantize(Decimal("1"))
    order.iva_10 = iva_10
    order.iva_5 = iva_5

    landed = shipping_total + subtotal - descuento_total
    order.costo_landed_total = landed.quantize(Decimal("1"))
    order.total = landed.quantize(Decimal("1"))

    # Distribuye el costo landed (flete + seguro + aduana + otros) proporcionalmente
    # al peso de cada linea sobre el neto de la orden, para tener un costo unitario
    # real de compra por producto (antes quedaba siempre vacio).
    net_base = subtotal - descuento_total
    if shipping_total > 0 and net_base > 0:
        for item, base in items_with_base:
            if item.cantidad and item.cantidad > 0:
                landed_share = shipping_total * (base / net_base)
                item.costo_unitario_estimado = (item.precio_unitario + landed_share / item.cantidad).quantize(Decimal("1"))
    else:
        for item, _base in items_with_base:
            item.costo_unitario_estimado = item.precio_unitario

    # Registrar automáticamente en SupplierPriceHistory para alimentar la comparativa de precios
    for item, _base in items_with_base:
        if item.product_id and item.precio_unitario:
            ph = SupplierPriceHistory(
                company_id=data.company_id,
                supplier_id=data.supplier_id,
                product_id=item.product_id,
                precio=item.precio_unitario,
                moneda=data.moneda or "PYG",
                fecha=datetime.now(timezone.utc),
                purchase_order_id=order.id,
                notas=f"OC #{order.numero}",
            )
            db.add(ph)

            prod = await db.get(Product, item.product_id)
            if prod:
                if getattr(data, "update_default_supplier", False):
                    if data.supplier_id:
                        prod.supplier_id = data.supplier_id
                    prod.costo_unitario = item.precio_unitario
                if item.precio_unitario and item.precio_unitario > Decimal("0"):
                    prod.ultimo_costo = item.precio_unitario

    await db.flush()
    await db.refresh(order)
    await _attach_suppliers(db, [order])
    return order


async def _attach_suppliers(db: AsyncSession, orders: list) -> None:
    # POResponse/ReceiptResponse esperan un campo "supplier" embebido (asi lo
    # consume el frontend), pero PurchaseOrder no tiene relationship() a
    # Supplier (ni FK real) — se busca y se pega como atributo simple, en un
    # solo select por lote en vez de un select por orden.
    ids = {o.supplier_id for o in orders if getattr(o, "supplier_id", None)}
    if not ids:
        for o in orders:
            o.supplier = None
        return
    result = await db.execute(select(Supplier).where(Supplier.id.in_(ids)))
    by_id = {s.id: s for s in result.scalars().all()}
    for o in orders:
        o.supplier = by_id.get(getattr(o, "supplier_id", None))


async def _attach_receipt_users(db: AsyncSession, receipts: list) -> None:
    """Asocia el nombre real del usuario receptor en lote para no devolver user_id huérfano."""
    from api.src.auth.models import User

    ids = {getattr(r, "user_id", None) for r in receipts if getattr(r, "user_id", None)}
    if not ids:
        for r in receipts:
            r.user_name = None
        return
    result = await db.execute(select(User.id, User.nombre).where(User.id.in_(ids)))
    by_id = {row.id: row.nombre for row in result.all()}
    for r in receipts:
        uid = getattr(r, "user_id", None)
        r.user_name = by_id.get(uid) if uid else None


async def list_purchase_orders(
    db: AsyncSession,
    company_id: str,
    supplier_id: str | None = None,
    estado: str | None = None,
    estados: str | None = None,
) -> list[PurchaseOrder]:
    """Lista órdenes de compra de la empresa filtrando opcionalmente por proveedor o uno/varios estados."""
    query = select(PurchaseOrder).where(PurchaseOrder.company_id == uuid.UUID(company_id))
    if supplier_id:
        query = query.where(PurchaseOrder.supplier_id == uuid.UUID(supplier_id))
    raw_states = estados or estado
    if raw_states:
        state_list = [s.strip() for s in raw_states.split(",") if s.strip()]
        if len(state_list) == 1:
            query = query.where(PurchaseOrder.estado == state_list[0])
        elif len(state_list) > 1:
            query = query.where(PurchaseOrder.estado.in_(state_list))
    query = query.order_by(func.coalesce(PurchaseOrder.updated_at, PurchaseOrder.fecha).desc())
    result = await db.execute(query)
    orders = list(result.scalars().all())
    await _attach_suppliers(db, orders)
    return orders


async def get_purchase_order(db: AsyncSession, po_id: str) -> PurchaseOrder | None:
    result = await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == uuid.UUID(po_id)))
    order = result.scalar_one_or_none()
    if order:
        await _attach_suppliers(db, [order])
    return order


async def get_purchase_order_with_items(db: AsyncSession, po_id: str) -> PurchaseOrder | None:
    result = await db.execute(
        select(PurchaseOrder)
        .options(selectinload(PurchaseOrder.items))
        .where(PurchaseOrder.id == uuid.UUID(po_id))
    )
    order = result.scalar_one_or_none()
    if order:
        await _attach_suppliers(db, [order])
        if order.items:
            from api.src.products.models import Product
            p_ids = [it.product_id for it in order.items if it.product_id]
            if p_ids:
                p_res = await db.execute(
                    select(Product.id, Product.codigo_barra, Product.sku, Product.nombre, Product.unidad_medida)
                    .where(Product.id.in_(p_ids))
                )
                p_map = {row.id: row for row in p_res.all()}
                for it in order.items:
                    prod = p_map.get(it.product_id)
                    if prod:
                        it.codigo_barra = prod.codigo_barra
                        it.sku = prod.sku
                        it.unidad_medida = prod.unidad_medida or "UN"
                        if not it.descripcion:
                            it.descripcion = prod.nombre
    return order


async def update_purchase_order(db: AsyncSession, po_id: str, data: POUpdate, force: bool = False) -> PurchaseOrder | None:
    order = await get_purchase_order(db, po_id)
    if not order:
        return None

    recs = (await db.execute(select(PurchaseReceipt).where(PurchaseReceipt.purchase_order_id == order.id))).scalars().all()
    active_recs = [r for r in recs if r.estado != "cancelado"]

    if not force:
        if order.estado in ("cancelado", "recibido", "facturado"):
            raise HTTPException(
                status_code=400,
                detail=f"No se puede modificar una orden en estado '{order.estado}'."
            )

        # Si ya tiene recepciones activas en muelle, bloquear para proteger inventario
        if active_recs:
            raise HTTPException(
                status_code=400,
                detail=f"No se puede modificar la orden {order.numero}: ya tiene recepciones activas en muelle. Active la edición forzada si necesita corregirla."
            )

    order.updated_at = datetime.now(timezone.utc)
    update_fields = data.model_dump(exclude_unset=True, exclude={"items"})
    if active_recs:
        # Jamás degradar una OC con recepciones activas a borrador/confirmado al editarla
        update_fields.pop("estado", None)
    for key, value in update_fields.items():
        setattr(order, key, value)

    if data.items is not None:
        # Preservar las cantidades ya recibidas de recepciones activas para esta orden
        received_by_product: dict[str, Decimal] = {}
        rec_items_res = await db.execute(
            select(PurchaseReceiptItem.product_id, func.sum(PurchaseReceiptItem.cantidad_recibida))
            .join(PurchaseReceipt, PurchaseReceipt.id == PurchaseReceiptItem.receipt_id)
            .where(PurchaseReceipt.purchase_order_id == order.id, PurchaseReceipt.estado != "cancelado")
            .group_by(PurchaseReceiptItem.product_id)
        )
        for pid, qty_rec in rec_items_res.all():
            if pid:
                received_by_product[str(pid)] = Decimal(str(qty_rec or 0))

        existing = await db.execute(
            select(PurchaseOrderItem).where(PurchaseOrderItem.purchase_order_id == order.id)
        )
        for item in existing.scalars().all():
            if item.product_id and (item.cantidad_recibida or Decimal("0")) > Decimal("0"):
                pid_str = str(item.product_id)
                received_by_product[pid_str] = max(
                    received_by_product.get(pid_str, Decimal("0")),
                    Decimal(str(item.cantidad_recibida or 0))
                )
            await db.delete(item)

        subtotal = descuento_total = iva_10 = iva_5 = Decimal("0")
        newly_added_items = []
        for item_data in data.items:
            iva_tasa = item_data.iva_tasa or Decimal("10")
            taxes = calculate_taxes(item_data.precio_unitario, item_data.cantidad, item_data.descuento_pct, iva_tasa)
            if iva_tasa == Decimal("10"):
                iva_10 += taxes["iva_monto"]
            elif iva_tasa == Decimal("5"):
                iva_5 += taxes["iva_monto"]
            subtotal += taxes["subtotal_bruto"]
            descuento_total += taxes["descuento_monto"]

            cant_rec = received_by_product.get(str(item_data.product_id), Decimal("0"))
            item = PurchaseOrderItem(
                purchase_order_id=order.id,
                product_id=item_data.product_id,
                variant_id=item_data.variant_id,
                descripcion=item_data.descripcion,
                cantidad=item_data.cantidad,
                cantidad_recibida=cant_rec,
                precio_unitario=item_data.precio_unitario,
                descuento_pct=item_data.descuento_pct,
                iva_tasa=iva_tasa,
                total=taxes["total"],
                warehouse_id=item_data.warehouse_id,
                fecha_entrega_esperada=item_data.fecha_entrega_esperada,
            )
            db.add(item)
            newly_added_items.append(item)

        # Si la orden ya cuenta con recepciones previas, el estado debe reflejar lo recibido
        if received_by_product:
            all_received = bool(newly_added_items) and all(
                (it.cantidad_recibida or Decimal("0")) >= (it.cantidad - Decimal("0.0001"))
                for it in newly_added_items
            )
            any_received = any(
                (it.cantidad_recibida or Decimal("0")) > Decimal("0")
                for it in newly_added_items
            )
            if all_received and newly_added_items:
                order.estado = "completado"
            elif any_received and order.estado not in ("cancelado", "facturado"):
                order.estado = "parcial"

        shipping = (order.shipping_cost or Decimal("0")) + (order.insurance_cost or Decimal("0")) + (order.customs_cost or Decimal("0")) + (order.otros_costos or Decimal("0"))
        order.subtotal = subtotal.quantize(Decimal("1"))
        order.descuento_total = descuento_total.quantize(Decimal("1"))
        order.iva_10 = iva_10
        order.iva_5 = iva_5
        landed = shipping + subtotal - descuento_total
        order.costo_landed_total = landed.quantize(Decimal("1"))
        order.total = landed.quantize(Decimal("1"))

        # Registrar historial de precios y actualizar proveedor habitual si solicitado
        for item_data in data.items:
            if item_data.product_id and item_data.precio_unitario and order.supplier_id:
                ph = SupplierPriceHistory(
                    company_id=order.company_id,
                    supplier_id=order.supplier_id,
                    product_id=item_data.product_id,
                    precio=item_data.precio_unitario,
                    moneda=order.moneda or "PYG",
                    fecha=datetime.now(timezone.utc),
                    purchase_order_id=order.id,
                    notas=f"OC #{order.numero} (actualizada)",
                )
                db.add(ph)

                prod = await db.get(Product, item_data.product_id)
                if prod:
                    if getattr(data, "update_default_supplier", False):
                        if order.supplier_id:
                            prod.supplier_id = order.supplier_id
                        prod.costo_unitario = item_data.precio_unitario
                    if item_data.precio_unitario and item_data.precio_unitario > Decimal("0"):
                        prod.ultimo_costo = item_data.precio_unitario
    else:
        # data.items is None: recalcular desde recepciones activas y nunca degradar estado recibido
        if active_recs:
            rec_items_res = await db.execute(
                select(PurchaseReceiptItem.product_id, func.sum(PurchaseReceiptItem.cantidad_recibida))
                .join(PurchaseReceipt, PurchaseReceipt.id == PurchaseReceiptItem.receipt_id)
                .where(PurchaseReceipt.purchase_order_id == order.id, PurchaseReceipt.estado != "cancelado")
                .group_by(PurchaseReceiptItem.product_id)
            )
            rec_by_prod = {str(pid): Decimal(str(q or 0)) for pid, q in rec_items_res.all() if pid}
            items_check = (await db.execute(
                select(PurchaseOrderItem)
                .where(PurchaseOrderItem.purchase_order_id == order.id)
                .execution_options(populate_existing=True)
            )).scalars().all()
            for it in items_check:
                if it.product_id and str(it.product_id) in rec_by_prod:
                    it.cantidad_recibida = max(Decimal(str(it.cantidad_recibida or 0)), rec_by_prod[str(it.product_id)])
            if items_check and all((it.cantidad_recibida or Decimal("0")) >= (it.cantidad - Decimal("0.0001")) for it in items_check):
                if order.estado not in ("cancelado", "facturado"):
                    order.estado = "completado"
            elif order.estado not in ("cancelado", "facturado", "completado"):
                order.estado = "parcial"
        else:
            items_check = (await db.execute(
                select(PurchaseOrderItem)
                .where(PurchaseOrderItem.purchase_order_id == order.id)
                .execution_options(populate_existing=True)
            )).scalars().all()
            if items_check and all((it.cantidad_recibida or Decimal("0")) >= (it.cantidad - Decimal("0.0001")) for it in items_check):
                if order.estado not in ("cancelado", "facturado"):
                    order.estado = "completado"

    await db.flush()
    await db.refresh(order)
    await _attach_suppliers(db, [order])
    return order


async def delete_purchase_order(db: AsyncSession, po_id: str, force: bool = False) -> dict:
    """Elimina una orden de compra, sus ítems y desenlaza recepciones/solicitudes vinculadas."""
    try:
        order_uuid = uuid.UUID(po_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="ID de orden de compra inválido")

    order = (await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == order_uuid))).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Orden de compra no encontrada")

    # 1. Verificar si tiene recepciones activas
    recs = (await db.execute(select(PurchaseReceipt).where(PurchaseReceipt.purchase_order_id == order_uuid))).scalars().all()
    active_recs = [r for r in recs if r.estado != "cancelado"]
    if active_recs and not force:
        rec_nums = ", ".join(r.numero for r in active_recs[:3])
        raise HTTPException(
            status_code=400,
            detail=f"No se puede eliminar la orden {order.numero}: tiene {len(active_recs)} recepción(es) activa(s) ({rec_nums}). Cancele las recepciones primero o use eliminación forzada."
        )

    # 2. Verificar solicitudes de NC activas
    nc_reqs = (await db.execute(select(SupplierNcRequest).where(SupplierNcRequest.purchase_order_id == order_uuid))).scalars().all()
    if nc_reqs and not force:
        raise HTTPException(
            status_code=400,
            detail=f"No se puede eliminar la orden {order.numero}: tiene solicitudes de Nota de Crédito asociadas. Resuelva o anule las solicitudes primero o use eliminación forzada."
        )

    # 3. Limpiar solicitudes de NC si force=True
    for nc in nc_reqs:
        await db.delete(nc)

    # 4. Desvincular o eliminar recepciones
    for r in recs:
        if force:
            if r.estado != "cancelado":
                try:
                    await cancel_receipt(db, str(r.id))
                except ValueError as e:
                    raise HTTPException(status_code=400, detail=str(e))
            await db.execute(text("UPDATE supplier_invoices SET receipt_id = NULL WHERE receipt_id = :rid"), {"rid": r.id})
            await db.execute(text("DELETE FROM supplier_nc_requests WHERE receipt_id = :rid"), {"rid": r.id})
            await db.execute(text("DELETE FROM purchase_receipt_items WHERE receipt_id = :rid"), {"rid": r.id})
            await db.execute(text("DELETE FROM nemuha_record_map WHERE target_table = 'purchase_receipts' AND target_id = :rid"), {"rid": str(r.id)})
            await db.delete(r)
        else:
            r.purchase_order_id = None

    # 5. Desvincular demandas insatisfechas de clientes
    await db.execute(
        text("UPDATE customer_lost_demands SET orden_compra_id = NULL WHERE orden_compra_id = :oid"),
        {"oid": order_uuid}
    )

    # 6. Eliminar items de la orden de compra
    await db.execute(
        text("DELETE FROM purchase_order_items WHERE purchase_order_id = :oid"),
        {"oid": order_uuid}
    )

    # 7. Eliminar historial de la orden de compra si existiera
    await db.execute(
        text("DELETE FROM purchase_order_history WHERE purchase_order_id = :oid"),
        {"oid": order_uuid}
    )

    # 8. Eliminar mapeo legado nemuha_record_map
    await db.execute(
        text("DELETE FROM nemuha_record_map WHERE target_table = 'purchase_orders' AND target_id = :oid"),
        {"oid": str(order_uuid)}
    )

    numero = order.numero
    await db.delete(order)
    await db.commit()

    return {"ok": True, "message": f"Orden de compra {numero} eliminada exitosamente", "numero": numero}


async def get_monthly_purchase_threshold(db: AsyncSession, company_id: str) -> dict:
    """Calcula el umbral de compras mensual basado en el 80% de las ventas del mes calendario anterior,
    respetando estrictamente la zona horaria America/Asuncion."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("America/Asuncion")
    now_asuncion = datetime.now(tz)

    curr_year = now_asuncion.year
    curr_month = now_asuncion.month

    # Mes anterior
    if curr_month == 1:
        prev_month = 12
        prev_year = curr_year - 1
    else:
        prev_month = curr_month - 1
        prev_year = curr_year

    # Siguiente mes
    if curr_month == 12:
        next_month = 1
        next_year = curr_year + 1
    else:
        next_month = curr_month + 1
        next_year = curr_year

    d_prev = date(prev_year, prev_month, 1)
    d_curr = date(curr_year, curr_month, 1)
    d_next = date(next_year, next_month, 1)

    MESES_ES = [
        "", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
        "Julio", "Agosto", "Setiembre", "Octubre", "Noviembre", "Diciembre"
    ]
    mes_anterior_label = f"{MESES_ES[prev_month]} {prev_year}"
    mes_actual_label = f"{MESES_ES[curr_month]} {curr_year}"

    # 1. Ventas del mes anterior (estado != 'cancelado')
    stmt_sales = text("""
        SELECT COALESCE(SUM(total), 0)
        FROM sales
        WHERE company_id = :cid
          AND estado <> 'cancelado'
          AND (fecha AT TIME ZONE 'America/Asuncion') >= :start_prev
          AND (fecha AT TIME ZONE 'America/Asuncion') < :start_curr
    """)
    res_sales = await db.execute(stmt_sales, {
        "cid": uuid.UUID(company_id),
        "start_prev": d_prev,
        "start_curr": d_curr,
    })
    ventas_mes_anterior = Decimal(str(res_sales.scalar() or 0))

    # Umbral 80%
    umbral_compras = (ventas_mes_anterior * Decimal("0.80")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)

    # 2. Compras acumuladas del mes en curso (órdenes en confirmado, enviado, parcial, completado)
    stmt_pos = text("""
        SELECT COALESCE(SUM(total), 0)
        FROM purchase_orders
        WHERE company_id = :cid
          AND estado IN ('confirmado', 'enviado', 'parcial', 'completado')
          AND (fecha AT TIME ZONE 'America/Asuncion') >= :start_curr
          AND (fecha AT TIME ZONE 'America/Asuncion') < :start_next
    """)
    res_pos = await db.execute(stmt_pos, {
        "cid": uuid.UUID(company_id),
        "start_curr": d_curr,
        "start_next": d_next,
    })
    compras_mes_actual = Decimal(str(res_pos.scalar() or 0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)

    disponible = umbral_compras - compras_mes_actual
    pct_consumido = (
        round(float(compras_mes_actual) / float(umbral_compras) * 100, 2)
        if umbral_compras > 0 else (100.0 if compras_mes_actual > 0 else 0.0)
    )

    return {
        "company_id": company_id,
        "mes_anterior_label": mes_anterior_label,
        "mes_actual_label": mes_actual_label,
        "ventas_mes_anterior": int(ventas_mes_anterior),
        "porcentaje_umbral": 80,
        "umbral_compras": int(umbral_compras),
        "compras_mes_actual": int(compras_mes_actual),
        "disponible": int(disponible),
        "porcentaje_consumido": pct_consumido,
        "excedido": bool(compras_mes_actual > umbral_compras),
    }


async def confirm_purchase_order(
    db: AsyncSession,
    po_id: str,
    user_id: str | None = None,
    user_name: str | None = None,
    is_admin: bool = False,
) -> tuple[PurchaseOrder | None, str | None, bool]:
    result = await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == uuid.UUID(po_id)))
    order = result.scalar_one_or_none()
    if not order:
        return None, "Orden de compra no encontrada", False

    if order.estado not in ("borrador", "pendiente_autorizacion"):
        return None, f"La orden no se puede confirmar en estado '{order.estado}'", False

    # Proteger órdenes que ya tienen recepciones activas contra regreso a confirmado
    active_rec = (await db.execute(
        select(PurchaseReceipt.id).where(
            PurchaseReceipt.purchase_order_id == order.id,
            PurchaseReceipt.estado != "cancelado",
        ).limit(1)
    )).scalar_one_or_none()
    if active_rec:
        return None, f"La orden {order.numero} ya cuenta con recepciones físicas registradas y no puede volver a confirmarse.", False

    if order.estado == "pendiente_autorizacion" and not is_admin:
        return None, "Esta orden superó el umbral mensual del 80% y requiere autorización de Administración para ser confirmada.", True

    items_result = await db.execute(select(PurchaseOrderItem).where(PurchaseOrderItem.purchase_order_id == order.id))
    items = list(items_result.scalars().all())
    if not items:
        return None, "La orden no tiene ítems cargados", False

    # Verificación del umbral del 80% de ventas del mes anterior si no es administrador
    threshold = await get_monthly_purchase_threshold(db, str(order.company_id))
    monto_orden = Decimal(str(order.total or 0))
    nuevo_acumulado = Decimal(str(threshold["compras_mes_actual"])) + monto_orden
    umbral_80 = Decimal(str(threshold["umbral_compras"]))

    if nuevo_acumulado > umbral_80 and not is_admin:
        # El gerente no confirma cuando excedió el umbral: pasa a 'pendiente_autorizacion'
        old_estado = order.estado
        order.estado = "pendiente_autorizacion"
        exceso = nuevo_acumulado - umbral_80
        msg_historial = (
            f"Supera umbral del 80% de ventas del mes anterior "
            f"(Compras proyectadas: {nuevo_acumulado:,.0f} > Límite 80%: {umbral_80:,.0f}, exceso: {exceso:,.0f}). "
            f"Enviada a autorización de Administración."
        )
        await add_po_history(db, po_id, old_estado, "pendiente_autorizacion", user_id, user_name, msg_historial)
        await db.commit()
        await db.refresh(order)
        await _attach_suppliers(db, [order])
        return order, f"La orden supera el umbral mensual del 80% de compras (Total proyectado: {nuevo_acumulado:,.0f} / Límite: {umbral_80:,.0f}). Ha sido enviada a Administración para su autorización.", True

    # Confirmación autorizada (por entrar en el umbral o por ser Administración)
    old_estado = order.estado
    order.estado = "confirmado"
    if is_admin:
        order.aprobado_por = uuid.UUID(user_id) if user_id else None
        order.fecha_aprobacion = datetime.now(timezone.utc)

    obs_historial = (
        "Orden autorizada y confirmada por Administración (Excede umbral mensual 80%)"
        if old_estado == "pendiente_autorizacion" or nuevo_acumulado > umbral_80
        else "Orden confirmada"
    )
    await add_po_history(db, po_id, old_estado, "confirmado", user_id, user_name, obs_historial)

    try:
        from api.src.commercial_agreements.service import update_volume_tracking
        await update_volume_tracking(db, order)
    except Exception:
        logger.exception("No se pudo actualizar el volumen del acuerdo comercial para la OC %s", po_id)

    try:
        await update_budget_consumption(db, str(order.company_id))
    except Exception:
        logger.exception("No se pudo actualizar el consumo del presupuesto para la OC %s", po_id)

    await db.flush()
    await db.refresh(order)
    await _attach_suppliers(db, [order])
    return order, None, False


async def request_po_authorization(
    db: AsyncSession,
    po_id: str,
    user_id: str | None = None,
    user_name: str | None = None,
    motivo: str | None = None,
) -> tuple[PurchaseOrder | None, str | None]:
    result = await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == uuid.UUID(po_id)))
    order = result.scalar_one_or_none()
    if not order:
        return None, "Orden de compra no encontrada"

    if order.estado != "borrador":
        return None, f"Solo órdenes en borrador pueden solicitar autorización (estado actual: '{order.estado}')"

    old_estado = order.estado
    order.estado = "pendiente_autorizacion"
    nota = motivo or "Solicitud de autorización enviada a Administración por exceder umbral presupuestario"
    await add_po_history(db, po_id, old_estado, "pendiente_autorizacion", user_id, user_name, nota)
    await db.commit()
    await db.refresh(order)
    await _attach_suppliers(db, [order])
    return order, None


async def send_purchase_order(db: AsyncSession, po_id: str, seguimiento_numero: str | None = None,
                              user_id: str | None = None, user_name: str | None = None) -> PurchaseOrder | None:
    order = await get_purchase_order(db, po_id)
    if not order or order.estado not in ("confirmado",):
        return None

    old_estado = order.estado
    order.estado = "enviado"
    order.fecha_envio = datetime.now(timezone.utc)
    if seguimiento_numero:
        order.seguimiento_numero = seguimiento_numero
    await add_po_history(db, po_id, old_estado, "enviado", user_id, user_name, "Orden enviada al proveedor")

    await db.flush()
    await db.refresh(order)
    await _attach_suppliers(db, [order])
    return order


async def cancel_purchase_order(db: AsyncSession, po_id: str, motivo: str | None = None,
                                user_id: str | None = None, user_name: str | None = None) -> PurchaseOrder | None:
    order = await get_purchase_order(db, po_id)
    if not order or order.estado in ("completado", "parcial", "cancelado"):
        return None

    old_estado = order.estado
    order.estado = "cancelado"
    order.rechazado_motivo = motivo
    await add_po_history(db, po_id, old_estado, "cancelado", user_id, user_name, motivo or "Orden cancelada")

    try:
        await update_budget_consumption(db, str(order.company_id))
    except Exception:
        logger.exception("No se pudo actualizar el consumo del presupuesto para la OC %s", po_id)

    await db.flush()
    await db.refresh(order)
    await _attach_suppliers(db, [order])
    return order


async def close_purchase_order(
    db: AsyncSession,
    po_id: str,
    motivo: str | None = None,
    user_id: str | None = None,
    user_name: str | None = None,
) -> PurchaseOrder | None:
    """Cierra manualmente el saldo pendiente de una OC abierta (parcial/confirmado/enviado -> completado)."""
    order = await get_purchase_order(db, po_id)
    if not order or order.estado not in ("confirmado", "enviada", "enviado", "parcial"):
        return None

    old_estado = order.estado
    order.estado = "completado"
    order.updated_at = datetime.now(timezone.utc)
    if user_name:
        order.updated_by_name = user_name
    nota = (motivo or "").strip() or "Saldo pendiente cerrado manualmente (entrega definitiva)"
    await add_po_history(db, po_id, old_estado, "completado", user_id, user_name, nota)

    await db.flush()
    await db.refresh(order)
    await _attach_suppliers(db, [order])
    return order


async def get_po_items(db: AsyncSession, po_id: str) -> list[dict]:
    from api.src.products.models import Product
    stmt = (
        select(
            PurchaseOrderItem,
            Product.sku,
            Product.codigo_barra,
            Product.unidad_medida,
            Product.precio_venta,
            Product.precio_regular,
            Product.costo_promedio,
            Product.ultimo_costo,
        )
        .outerjoin(Product, Product.id == PurchaseOrderItem.product_id)
        .where(PurchaseOrderItem.purchase_order_id == uuid.UUID(po_id))
        .order_by(PurchaseOrderItem.created_at.asc())
    )
    result = await db.execute(stmt)
    rows = result.all()

    p_ids = list({poi.product_id for poi, *_ in rows if poi.product_id})
    tier_map: dict[uuid.UUID, tuple[int, Decimal]] = {}
    if p_ids:
        tier_res = await db.execute(
            text("""
                SELECT DISTINCT ON (product_id)
                    product_id, min_qty, precio_unitario
                FROM sp_tiered_prices
                WHERE product_id = ANY(:p_ids) AND activo = true
                ORDER BY product_id, min_qty ASC
            """),
            {"p_ids": p_ids},
        )
        for tr in tier_res.all():
            tier_map[tr.product_id] = (int(tr.min_qty), Decimal(str(tr.precio_unitario)))

    items = []
    for poi, sku, barcode, unidad, p_venta, p_regular, c_prom, u_costo in rows:
        t_info = tier_map.get(poi.product_id) if poi.product_id else None
        items.append({
            "id": poi.id,
            "purchase_order_id": poi.purchase_order_id,
            "product_id": poi.product_id,
            "variant_id": poi.variant_id,
            "descripcion": poi.descripcion,
            "cantidad": poi.cantidad,
            "cantidad_recibida": poi.cantidad_recibida,
            "precio_unitario": poi.precio_unitario,
            "descuento_pct": poi.descuento_pct,
            "iva_tasa": poi.iva_tasa,
            "total": poi.total,
            "costo_unitario_estimado": poi.costo_unitario_estimado,
            "fecha_entrega_esperada": poi.fecha_entrega_esperada,
            "fecha_entrega_real": poi.fecha_entrega_real,
            "warehouse_id": poi.warehouse_id,
            "created_at": poi.created_at,
            "sku": sku or "—",
            "codigo_barra": barcode or "—",
            "unidad_medida": unidad or "UN",
            "precio_venta": p_venta,
            "precio_regular": p_regular,
            "costo_promedio": c_prom,
            "ultimo_costo": u_costo,
            "precio_mayorista": t_info[1] if t_info else None,
            "precio_mayorista_min_qty": t_info[0] if t_info else None,
        })
    return items


async def get_po_history(db: AsyncSession, po_id: str) -> list[PurchaseOrderHistory]:
    result = await db.execute(
        select(PurchaseOrderHistory)
        .where(PurchaseOrderHistory.purchase_order_id == uuid.UUID(po_id))
        .order_by(PurchaseOrderHistory.created_at.desc())
    )
    return list(result.scalars().all())


async def apply_stage4_price_and_pvp_propagation(
    db: AsyncSession,
    po: PurchaseOrder,
    items_override: list[dict],
    propagate_costs: bool = True,
    invoice: Optional[SupplierInvoice] = None,
    user_id: Optional[str] = None,
    user_name: Optional[str] = None,
    tenant_id: Optional[str] = None,
) -> tuple[list[dict], list[tuple[uuid.UUID, dict]]]:
    """Propaga cambios de costo y/o PVP desde la consolidación contable (Etapa 4).

    - Si propagate_costs=True y cambió el costo unitario: actualiza OC, ítems de recepción
      activos, StockLot, InventoryMovement, Stock.costo_unitario (PPP), Product.ultimo_costo /
      costo_promedio y SupplierPriceHistory.
    - Si cambió PVP Salón (precio_venta) o PVP Mayorista (sp_tiered_prices): actualiza el
      catálogo respetando promociones activas y registra auditoría en price_variation_logs.
    - Si hubo cambios de costo o PVP, notifica al creador de la OC y principalmente a Jorge.
    """
    if not items_override:
        return [], []

    override_by_pid: dict[str, dict] = {}
    for raw in items_override:
        pid_str = str(raw.get("product_id") or "").strip()
        if pid_str:
            override_by_pid[pid_str] = raw
    if not override_by_pid:
        return [], []

    po_items = (await db.execute(
        select(PurchaseOrderItem).where(PurchaseOrderItem.purchase_order_id == po.id)
    )).scalars().all()
    po_items_map = {str(it.product_id): it for it in po_items if it.product_id}

    active_recs = (await db.execute(
        select(PurchaseReceipt)
        .options(selectinload(PurchaseReceipt.items))
        .where(
            PurchaseReceipt.purchase_order_id == po.id,
            PurchaseReceipt.estado != "cancelado",
        )
    )).scalars().all()

    now_utc = datetime.now(timezone.utc)
    actor_str = (user_name or "Digitación").strip()[:150]
    inv_label = invoice.numero_factura if invoice else po.numero
    changes_summary: list[dict] = []
    rec_items_touched = False
    po_items_touched = False
    affected_rec_ids: set[uuid.UUID] = set()

    for pid_str, ov in override_by_pid.items():
        try:
            pid_uuid = uuid.UUID(pid_str)
        except ValueError:
            continue

        prod = await db.get(Product, pid_uuid)
        if not prod:
            continue

        po_item = po_items_map.get(pid_str)
        old_cost = Decimal(str(po_item.precio_unitario)) if po_item else Decimal(str(prod.ultimo_costo or 0))
        new_cost_raw = ov.get("precio_unitario")
        new_cost = Decimal(str(new_cost_raw)).quantize(Decimal("1"), rounding=ROUND_HALF_UP) if new_cost_raw not in (None, "") else None
        cost_changed = bool(propagate_costs and new_cost is not None and new_cost > 0 and new_cost != old_cost.quantize(Decimal("1")))

        item_log: dict[str, Any] = {
            "product_id": pid_str,
            "nombre": prod.nombre,
            "cost_changed": False,
            "pvp_changed": False,
            "mayorista_changed": False,
        }

        if cost_changed and new_cost is not None:
            item_log["cost_changed"] = True
            item_log["old_cost"] = float(old_cost)
            item_log["new_cost"] = float(new_cost)

            if po_item:
                po_item.precio_unitario = new_cost
                taxes = calculate_taxes(
                    new_cost,
                    Decimal(str(po_item.cantidad or 0)),
                    Decimal(str(po_item.descuento_pct or 0)),
                    Decimal(str(po_item.iva_tasa or 10)),
                )
                po_item.total = taxes["total"]
                po_items_touched = True

            if po.supplier_id:
                db.add(SupplierPriceHistory(
                    company_id=po.company_id,
                    supplier_id=po.supplier_id,
                    product_id=pid_uuid,
                    precio=new_cost,
                    moneda=po.moneda or "PYG",
                    fecha=now_utc,
                    purchase_order_id=po.id,
                    notas=f"Ajuste Etapa 4 {inv_label}"[:200],
                ))

            # Propagar a recepciones activas, lotes, Kardex y Stock PPP por depósito
            wh_deltas: dict[uuid.UUID, Decimal] = {}
            for rec in active_recs:
                for ri in rec.items:
                    if str(ri.product_id) != pid_str:
                        continue
                    qty_rec = Decimal(str(ri.cantidad_recibida or 0))
                    old_rec_cost = Decimal(str(ri.costo_unitario or ri.precio_unitario or 0))
                    if qty_rec > 0 and old_rec_cost != new_cost:
                        wh_deltas[rec.warehouse_id] = wh_deltas.get(rec.warehouse_id, Decimal("0")) + qty_rec * (new_cost - old_rec_cost)
                    ri.precio_unitario = new_cost
                    ri.costo_unitario = new_cost
                    ri.total = (qty_rec * new_cost).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                    rec_items_touched = True
                    affected_rec_ids.add(rec.id)

                if rec.id in affected_rec_ids:
                    lots = (await db.execute(
                        select(StockLot).where(
                            StockLot.warehouse_id == rec.warehouse_id,
                            StockLot.product_id == pid_uuid,
                            or_(
                                StockLot.referencia == rec.numero,
                                StockLot.referencia.ilike(f"% - {rec.numero}"),
                            ),
                        )
                    )).scalars().all()
                    for lot in lots:
                        lot.costo_unitario = new_cost
                        lot.costo_total = (Decimal(str(lot.cantidad or 0)) * new_cost).quantize(Decimal("1"), rounding=ROUND_HALF_UP)

                    movs = (await db.execute(
                        select(InventoryMovement).where(
                            InventoryMovement.referencia_type == "purchase_receipt",
                            InventoryMovement.referencia_id == rec.id,
                            InventoryMovement.product_id == pid_uuid,
                        )
                    )).scalars().all()
                    for mov in movs:
                        mov.costo_unitario = new_cost

            for wh_id, delta_val in wh_deltas.items():
                stocks_wh = (await db.execute(
                    select(Stock).where(
                        Stock.warehouse_id == wh_id,
                        Stock.product_id == pid_uuid,
                    )
                )).scalars().all()
                for st in stocks_wh:
                    st_qty = Decimal(str(st.cantidad or 0))
                    if st_qty > Decimal("0"):
                        new_ppp = ((Decimal(str(st.costo_unitario or 0)) * st_qty) + delta_val) / st_qty
                        st.costo_unitario = max(Decimal("0"), new_ppp).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                    else:
                        st.costo_unitario = new_cost
                    st.updated_at = now_utc

            prod.ultimo_costo = new_cost
            all_stocks = (await db.execute(
                select(Stock).where(Stock.product_id == pid_uuid, Stock.cantidad > 0)
            )).scalars().all()
            tot_qty_all = sum((Decimal(str(s.cantidad or 0)) for s in all_stocks), Decimal("0"))
            if tot_qty_all > 0:
                tot_val_all = sum((Decimal(str(s.cantidad or 0)) * Decimal(str(s.costo_unitario or 0)) for s in all_stocks), Decimal("0"))
                prod.costo_promedio = (tot_val_all / tot_qty_all).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            else:
                prod.costo_promedio = new_cost
            prod.updated_at = now_utc

        # PVP Salón (respetando promo activa según regla de reversión de promociones)
        new_pvp_raw = ov.get("precio_venta")
        if new_pvp_raw not in (None, ""):
            new_pvp = Decimal(str(new_pvp_raw)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            has_promo = bool(prod.precio_regular is not None and Decimal(str(prod.precio_regular)) > 0)
            curr_pvp = Decimal(str(prod.precio_regular if has_promo else (prod.precio_venta or 0))).quantize(Decimal("1"))
            if new_pvp > 0 and new_pvp != curr_pvp:
                if has_promo:
                    prod.precio_regular = new_pvp
                else:
                    prod.precio_venta = new_pvp
                prod.updated_at = now_utc
                diff_m = new_pvp - curr_pvp
                diff_pct = ((diff_m / curr_pvp) * Decimal("100")).quantize(Decimal("0.01")) if curr_pvp > 0 else Decimal("0")
                await db.execute(
                    text("""
                        INSERT INTO price_variation_logs (
                            id, company_id, product_id, product_nombre, product_sku, product_barcode,
                            tipo, precio_anterior, precio_nuevo, diferencia_monto, diferencia_pct,
                            origen, usuario_id, usuario_nombre, motivo, created_at,
                            precio_minorista_anterior, precio_minorista_nuevo,
                            precio_escala_anterior, precio_escala_nuevo
                        ) VALUES (
                            :id, :company_id, :product_id, :nom, :sku, :bar,
                            'unitario', :p_ant, :p_nue, :diff_m, :diff_pct,
                            'consolidacion_etapa4', :uid, :usr, :motivo, :created_at,
                            :p_ant, :p_nue, 0, 0
                        )
                    """),
                    {
                        "id": str(uuid.uuid4()),
                        "company_id": po.company_id,
                        "product_id": pid_uuid,
                        "nom": (prod.nombre or "")[:255],
                        "sku": (prod.sku or "")[:100] if prod.sku else None,
                        "bar": (prod.codigo_barra or "")[:100] if prod.codigo_barra else None,
                        "p_ant": curr_pvp,
                        "p_nue": new_pvp,
                        "diff_m": diff_m,
                        "diff_pct": diff_pct,
                        "uid": uuid.UUID(str(user_id)) if user_id else None,
                        "usr": actor_str,
                        "motivo": f"Ajuste PVP en consolidación factura {inv_label}",
                        "created_at": now_utc,
                    },
                )
                item_log["pvp_changed"] = True
                item_log["old_pvp"] = float(curr_pvp)
                item_log["new_pvp"] = float(new_pvp)

        # PVP Mayorista (sp_tiered_prices)
        new_may_raw = ov.get("precio_mayorista")
        if new_may_raw not in (None, ""):
            new_may = Decimal(str(new_may_raw)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            tier_row = (await db.execute(
                text("""
                    SELECT id, min_qty, precio_unitario
                    FROM sp_tiered_prices
                    WHERE product_id = :pid AND activo = true
                    ORDER BY min_qty ASC
                    LIMIT 1
                """),
                {"pid": pid_uuid},
            )).first()
            curr_may = Decimal(str(tier_row.precio_unitario)).quantize(Decimal("1")) if tier_row else Decimal("0")
            if new_may > 0 and new_may != curr_may:
                if tier_row:
                    min_q = int(tier_row.min_qty)
                    await db.execute(
                        text("UPDATE sp_tiered_prices SET precio_unitario = :p, updated_at = :now WHERE id = :tid"),
                        {"p": new_may, "now": now_utc, "tid": tier_row.id},
                    )
                else:
                    min_q = 10
                    await db.execute(
                        text("""
                            INSERT INTO sp_tiered_prices (id, company_id, product_id, min_qty, precio_unitario, moneda, activo, created_at, updated_at)
                            VALUES (:id, :cid, :pid, :min_q, :p, 'PYG', true, :now, :now)
                        """),
                        {"id": str(uuid.uuid4()), "cid": po.company_id, "pid": pid_uuid, "min_q": min_q, "p": new_may, "now": now_utc},
                    )
                curr_pvp_ref = Decimal(str(prod.precio_venta or 0)).quantize(Decimal("1"))
                diff_m = new_may - curr_may
                diff_pct = ((diff_m / curr_may) * Decimal("100")).quantize(Decimal("0.01")) if curr_may > 0 else Decimal("0")
                await db.execute(
                    text("""
                        INSERT INTO price_variation_logs (
                            id, company_id, product_id, product_nombre, product_sku, product_barcode,
                            tipo, escala_min_qty, precio_anterior, precio_nuevo, diferencia_monto, diferencia_pct,
                            origen, usuario_id, usuario_nombre, motivo, created_at,
                            precio_minorista_anterior, precio_minorista_nuevo,
                            precio_escala_anterior, precio_escala_nuevo
                        ) VALUES (
                            :id, :company_id, :product_id, :nom, :sku, :bar,
                            'escala', :min_q, :p_ant, :p_nue, :diff_m, :diff_pct,
                            'consolidacion_etapa4', :uid, :usr, :motivo, :created_at,
                            :p_min, :p_min, :p_ant, :p_nue
                        )
                    """),
                    {
                        "id": str(uuid.uuid4()),
                        "company_id": po.company_id,
                        "product_id": pid_uuid,
                        "nom": (prod.nombre or "")[:255],
                        "sku": (prod.sku or "")[:100] if prod.sku else None,
                        "bar": (prod.codigo_barra or "")[:100] if prod.codigo_barra else None,
                        "min_q": min_q,
                        "p_ant": curr_may,
                        "p_nue": new_may,
                        "diff_m": diff_m,
                        "diff_pct": diff_pct,
                        "uid": uuid.UUID(str(user_id)) if user_id else None,
                        "usr": actor_str,
                        "motivo": f"Ajuste PVP Mayorista en consolidación factura {inv_label}",
                        "created_at": now_utc,
                        "p_min": curr_pvp_ref,
                    },
                )
                item_log["mayorista_changed"] = True
                item_log["old_mayorista"] = float(curr_may)
                item_log["new_mayorista"] = float(new_may)

        if item_log["cost_changed"] or item_log["pvp_changed"] or item_log["mayorista_changed"]:
            changes_summary.append(item_log)

    if rec_items_touched:
        for rec in active_recs:
            if rec.id in affected_rec_ids:
                rec.total = sum((Decimal(str(ri.total or 0)) for ri in rec.items), Decimal("0")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)

    if po_items_touched:
        sub = desc_tot = iva10 = iva5 = Decimal("0")
        for it in po_items:
            t = calculate_taxes(
                Decimal(str(it.precio_unitario or 0)),
                Decimal(str(it.cantidad or 0)),
                Decimal(str(it.descuento_pct or 0)),
                Decimal(str(it.iva_tasa or 10)),
            )
            sub += t["subtotal_bruto"]
            desc_tot += t["descuento_monto"]
            if Decimal(str(it.iva_tasa or 10)) == Decimal("10"):
                iva10 += t["iva_monto"]
            elif Decimal(str(it.iva_tasa or 10)) == Decimal("5"):
                iva5 += t["iva_monto"]
        shipping = Decimal(str(po.shipping_cost or 0)) + Decimal(str(po.insurance_cost or 0)) + Decimal(str(po.customs_cost or 0)) + Decimal(str(po.otros_costos or 0))
        po.subtotal = sub.quantize(Decimal("1"))
        po.descuento_total = desc_tot.quantize(Decimal("1"))
        po.iva_10 = iva10
        po.iva_5 = iva5
        landed = shipping + sub - desc_tot
        po.costo_landed_total = landed.quantize(Decimal("1"))
        po.total = landed.quantize(Decimal("1"))
        po.updated_at = now_utc

    pending_sse: list[tuple[uuid.UUID, dict]] = []
    if changes_summary:
        lines_txt = []
        for ch in changes_summary:
            parts = []
            if ch["cost_changed"]:
                parts.append(f"Costo {ch['old_cost']:,.0f}→{ch['new_cost']:,.0f}")
            if ch["pvp_changed"]:
                parts.append(f"PVP Salón {ch['old_pvp']:,.0f}→{ch['new_pvp']:,.0f}")
            if ch["mayorista_changed"]:
                parts.append(f"PVP May. {ch['old_mayorista']:,.0f}→{ch['new_mayorista']:,.0f}")
            lines_txt.append(f"{ch['nombre']}: {', '.join(parts)}")

        detail_str = " | ".join(lines_txt)
        await add_po_history(
            db,
            str(po.id),
            po.estado,
            po.estado,
            cambiado_por=user_id,
            cambiado_por_nombre=actor_str,
            observaciones=f"Etapa 4 ({inv_label}) propagó cambios de costo/PVP: {detail_str}",
        )

        # Notificación al creador de la OC y principalmente a Jorge
        try:
            async with db.begin_nested():
                from api.src.auth.models import User
                from api.src.companies.models import Company
                from api.src.notifications.models import Notification

                eff_tenant_id = None
                if tenant_id:
                    try:
                        eff_tenant_id = uuid.UUID(str(tenant_id))
                    except ValueError:
                        eff_tenant_id = None
                if not eff_tenant_id and po.company_id:
                    eff_tenant_id = (await db.execute(
                        select(Company.tenant_id).where(Company.id == po.company_id)
                    )).scalar_one_or_none()

                if eff_tenant_id:
                    recipient_ids: list[uuid.UUID] = []
                    if po.user_id:
                        recipient_ids.append(po.user_id)
                    jorge_rows = (await db.execute(
                        select(User.id).where(
                            User.activo == True,
                            or_(
                                User.email == "gerencia@superextra.com.py",
                                User.nombre.ilike("%JORGE%"),
                            ),
                        )
                    )).scalars().all()
                    for jid in jorge_rows:
                        if jid not in recipient_ids:
                            recipient_ids.append(jid)

                    notif_title = f"Cambio de Costo/PVP en OC {po.numero} ({inv_label})"[:500]
                    notif_body = (
                        f"En consolidación contable por {actor_str} se actualizaron {len(changes_summary)} ítem(s): "
                        + " ; ".join(lines_txt[:6])
                        + (" ..." if len(lines_txt) > 6 else "")
                    )
                    for uid in recipient_ids:
                        n_obj = Notification(
                            tenant_id=eff_tenant_id,
                            user_id=uid,
                            title=notif_title,
                            body=notif_body,
                            tipo="compra_precio_actualizado",
                            link="/purchases",
                        )
                        db.add(n_obj)
                        await db.flush()
                        pending_sse.append((uid, {
                            "id": str(n_obj.id),
                            "title": notif_title,
                            "body": notif_body,
                            "tipo": "compra_precio_actualizado",
                            "link": "/purchases",
                        }))
        except Exception:
            logger.exception("No se pudo generar notificación de cambio de costo/PVP para OC %s", po.numero)

    await db.flush()
    return changes_summary, pending_sse


# ── Purchase Receipts ─────────────────────────────────────────────────────────

RECEIPT_PRICE_TOLERANCE = Decimal("0.05")  # 5% de desvio vs. el precio pactado en la OC


async def create_receipt(db: AsyncSession, data: ReceiptCreate) -> PurchaseReceipt:
    po = None
    if data.purchase_order_id:
        po_res = await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == data.purchase_order_id))
        po = po_res.scalar_one_or_none()
        if po:
            if po.estado == "completado":
                raise HTTPException(
                    status_code=400,
                    detail=f"La orden de compra #{po.numero} ya se encuentra completada y recepcionada en su totalidad."
                )
            if po.estado == "cancelado":
                raise HTTPException(
                    status_code=400,
                    detail=f"La orden de compra #{po.numero} se encuentra cancelada."
                )

    company_id = data.company_id or (po.company_id if po else None) or UUID("00000000-0000-0000-0000-000000000010")
    supplier_id = data.supplier_id or (po.supplier_id if po else None)
    if not supplier_id:
        raise ValueError("Proveedor requerido para registrar la recepción")

    warehouse_id = data.warehouse_id
    if not warehouse_id and po:
        po_item_wh = await db.execute(
            select(PurchaseOrderItem.warehouse_id)
            .where(PurchaseOrderItem.purchase_order_id == po.id, PurchaseOrderItem.warehouse_id.isnot(None))
            .limit(1)
        )
        warehouse_id = po_item_wh.scalars().first()

    if not warehouse_id:
        from api.src.inventory.models import Warehouse
        wh_res = await db.execute(
            select(Warehouse.id)
            .where(Warehouse.company_id == company_id, Warehouse.activo.is_(True))
            .order_by(Warehouse.codigo.asc(), Warehouse.created_at.asc())
        )
        warehouse_id = wh_res.scalars().first()
        if not warehouse_id:
            wh_any = await db.execute(select(Warehouse.id).where(Warehouse.activo.is_(True)).limit(1))
            warehouse_id = wh_any.scalars().first()
        if not warehouse_id:
            raise ValueError("No se encontró ningún depósito activo para ingresar el stock recibido")

    numero = await generate_receipt_number(db)
    total = sum((item.cantidad_recibida * item.costo_unitario for item in data.items), Decimal("0"))

    if data.total_factura_impreso is not None and data.total_factura_impreso > 0:
        diff_redondeo = (data.total_factura_impreso - total).quantize(Decimal("1"))
        if abs(diff_redondeo) > Decimal("20000"):
            raise ValueError(
                f"La diferencia de redondeo ({diff_redondeo:+,} ₲) excede la tolerancia permitida de ₲ 20.000 entre la factura impresa y el total recibido"
            )

    po_price_map: dict[str, Decimal] = {}
    po_qty_map: dict[str, Decimal] = {}
    po_items_map: dict[str, PurchaseOrderItem] = {}
    if data.purchase_order_id:
        po_items_result = await db.execute(
            select(PurchaseOrderItem).where(PurchaseOrderItem.purchase_order_id == data.purchase_order_id)
        )
        for i in po_items_result.scalars().all():
            po_price_map[str(i.product_id)] = i.precio_unitario
            po_qty_map[str(i.product_id)] = Decimal(str(i.cantidad or 0))
            po_items_map[str(i.product_id)] = i

    review_reasons: list[str] = []

    receipt = PurchaseReceipt(
        company_id=company_id,
        purchase_order_id=data.purchase_order_id,
        supplier_id=supplier_id,
        warehouse_id=warehouse_id,
        numero=numero,
        total=total.quantize(Decimal("1")),
        proveedor_ref=normalize_invoice_number(data.proveedor_ref) or data.proveedor_ref,
        tipo_recepcion=getattr(data, "tipo_recepcion", "compra_directa") or "compra_directa",
        numero_remision=getattr(data, "numero_remision", None),
        observaciones=data.observaciones,
        user_id=data.user_id,
    )
    db.add(receipt)
    await db.flush()

    for item_data in data.items:
        cost = round(item_data.costo_unitario)
        qty = Decimal(str(item_data.cantidad_recibida or 0)).quantize(Decimal("0.001"))

        po_price = po_price_map.get(str(item_data.product_id))
        if po_price and po_price > 0:
            desvio = abs(cost - po_price) / po_price
            if desvio > RECEIPT_PRICE_TOLERANCE:
                desvio_pct = (Decimal(str(desvio)) * 100).quantize(Decimal('0.1'))
                review_reasons.append(
                    f"Precio de {item_data.product_id} recibido a {cost} vs {po_price} pactado en la OC ({desvio_pct}% de desvio)"
                )
        if item_data.cantidad_rechazada:
            review_reasons.append(f"Rechazo parcial de {item_data.cantidad_rechazada} unidades de {item_data.product_id}: {item_data.motivo_rechazo or 'sin motivo especificado'}")
        if getattr(item_data, "es_extraordinario", False):
            review_reasons.append(
                f"Adición extraordinaria en muelle de {qty} unidades de {item_data.product_id} "
                f"(Motivo: {getattr(item_data, 'autorizacion_motivo', None) or 'Sin motivo especificado'})"
            )

        receipt_item = PurchaseReceiptItem(
            receipt_id=receipt.id,
            product_id=item_data.product_id,
            variant_id=item_data.variant_id,
            cantidad_ordenada=item_data.cantidad_ordenada,
            cantidad_recibida=item_data.cantidad_recibida,
            precio_unitario=cost,
            costo_unitario=cost,
            total=(Decimal(str(cost)) * Decimal(str(item_data.cantidad_recibida))).quantize(Decimal("1")),
            batch_id=getattr(item_data, "batch_id", None),
            cantidad_rechazada=item_data.cantidad_rechazada,
            motivo_rechazo=item_data.motivo_rechazo,
            es_extraordinario=getattr(item_data, "es_extraordinario", False),
            autorizado_por=getattr(item_data, "autorizado_por", None),
            autorizacion_motivo=getattr(item_data, "autorizacion_motivo", None),
        )
        db.add(receipt_item)

        stock_result = await db.execute(
            select(Stock).where(
                Stock.warehouse_id == warehouse_id,
                Stock.product_id == item_data.product_id,
            )
        )
        stock_obj = stock_result.scalar_one_or_none()

        if not stock_obj:
            stock_obj = Stock(
                warehouse_id=warehouse_id,
                product_id=item_data.product_id,
                variant_id=item_data.variant_id,
                cantidad=Decimal("0"),
                costo_unitario=cost,
            )
            db.add(stock_obj)
            await db.flush()

        old_cost = Decimal(str(stock_obj.costo_unitario or 0))
        old_qty = Decimal(str(stock_obj.cantidad or 0))
        d_cost = Decimal(str(cost or 0))
        d_qty = qty
        stock_obj.cantidad = (old_qty + d_qty).quantize(Decimal("0.001"))
        if old_qty <= Decimal("0"):
            # Si el stock previo era <= 0 (quiebre o sobreventa), el stock negativo ya fue despachado/vendido.
            # Las nuevas unidades físicas que ingresan asumen limpiamente su costo de adquisición entrante.
            if d_cost > Decimal("0"):
                stock_obj.costo_unitario = d_cost.quantize(Decimal("1"), rounding="ROUND_HALF_UP")
        elif old_qty + d_qty > Decimal("0") and d_cost > Decimal("0"):
            stock_obj.costo_unitario = ((old_cost * old_qty + d_cost * d_qty) / (old_qty + d_qty)).quantize(Decimal("1"), rounding="ROUND_HALF_UP")
        stock_obj.updated_at = datetime.now(timezone.utc)

        ref_lote = f"REM:{data.numero_remision} - {receipt.numero}" if getattr(data, "numero_remision", None) else (
            f"{item_data.lote} - {receipt.numero}" if item_data.lote else receipt.numero
        )
        stock_lot = StockLot(
            company_id=company_id,
            warehouse_id=warehouse_id,
            product_id=item_data.product_id,
            variant_id=item_data.variant_id,
            cantidad=qty,
            cantidad_disponible=qty,
            costo_unitario=cost,
            costo_total=(Decimal(str(cost)) * qty).quantize(Decimal("1")),
            referencia=ref_lote,
            fecha_vencimiento=item_data.fecha_vencimiento,
        )
        db.add(stock_lot)

        prod_obj = await db.get(Product, item_data.product_id)
        if prod_obj:
            if supplier_id and not prod_obj.supplier_id:
                prod_obj.supplier_id = supplier_id
            if cost > Decimal("0"):
                prod_obj.ultimo_costo = cost
                if stock_obj and stock_obj.costo_unitario and stock_obj.costo_unitario > Decimal("0"):
                    prod_obj.costo_promedio = stock_obj.costo_unitario
                elif not prod_obj.costo_promedio or prod_obj.costo_promedio == Decimal("0"):
                    prod_obj.costo_promedio = cost

        mov_tipo = "entrada_consignacion" if receipt.tipo_recepcion == "consignacion_remision" else "entrada_compra"
        movement = InventoryMovement(
            company_id=company_id,
            warehouse_id=warehouse_id,
            product_id=item_data.product_id,
            variant_id=item_data.variant_id,
            tipo=mov_tipo,
            cantidad=qty,
            costo_unitario=cost,
            referencia_type="purchase_receipt",
            referencia_id=receipt.id,
            user_id=data.user_id,
        )
        db.add(movement)

    if po:
        prev_estado = po.estado
        for item_data in data.items:
            po_item = po_items_map.get(str(item_data.product_id))
            rec_qty = Decimal(str(item_data.cantidad_recibida or 0))
            if po_item:
                curr_rec = Decimal(str(po_item.cantidad_recibida or 0))
                po_item.cantidad_recibida = (curr_rec + rec_qty).quantize(Decimal("0.001"))

            await db.execute(
                text("""
                    UPDATE purchase_order_items
                    SET cantidad_recibida = COALESCE(cantidad_recibida, 0) + :recibida
                    WHERE purchase_order_id = :po_id AND product_id = :product_id
                """),
                {
                    "recibida": float(item_data.cantidad_recibida),
                    "po_id": data.purchase_order_id,
                    "product_id": item_data.product_id,
                }
            )

        items_result = await db.execute(
            select(PurchaseOrderItem)
            .where(PurchaseOrderItem.purchase_order_id == data.purchase_order_id)
            .execution_options(populate_existing=True)
        )
        po_items = list(items_result.scalars().all())
        all_received = bool(po_items) and all(
            Decimal(str(item.cantidad_recibida or 0)) >= (Decimal(str(item.cantidad or 0)) - Decimal("0.0001"))
            for item in po_items
        )
        cerrar_saldo = bool(getattr(data, "cerrar_saldo_pendiente", False))
        nuevo_estado = "completado" if (all_received or cerrar_saldo) else "parcial"
        po.estado = nuevo_estado
        po.updated_at = datetime.now(timezone.utc)

        receptor_nombre = None
        if data.user_id:
            from api.src.auth.models import User
            u_res = await db.execute(select(User.nombre).where(User.id == data.user_id))
            receptor_nombre = u_res.scalar_one_or_none()

        nota_rec = f"Recepción física {receipt.numero} ({nuevo_estado})"
        if cerrar_saldo and not all_received:
            nota_rec += " — Entrega definitiva (saldo pendiente cerrado en muelle)"
        await add_po_history(
            db,
            po_id=str(po.id),
            estado_anterior=prev_estado,
            estado_nuevo=nuevo_estado,
            cambiado_por=str(data.user_id) if data.user_id else None,
            cambiado_por_nombre=receptor_nombre,
            observaciones=nota_rec,
        )

        if (all_received or cerrar_saldo) and getattr(po, "fecha_entrega_estimada", None):
            for item_data in data.items:
                po_item = po_items_map.get(str(item_data.product_id))
                if po_item:
                    po_item.fecha_entrega_real = date.today()
                await db.execute(
                    text("""
                        UPDATE purchase_order_items
                        SET fecha_entrega_real = :hoy
                        WHERE purchase_order_id = :po_id AND product_id = :product_id
                    """),
                    {
                        "hoy": date.today(),
                        "po_id": data.purchase_order_id,
                        "product_id": item_data.product_id,
                    }
                )

    if review_reasons:
        receipt.requiere_revision = True
        receipt.motivo_revision = "; ".join(review_reasons)

    # Auto-vincular recepción a Cuentas por Pagar (SupplierInvoice)
    try:
        sup_res = await db.execute(select(Supplier).where(Supplier.id == supplier_id))
        sup = sup_res.scalar_one_or_none()
        plazo_dias = sup.plazo_pago_dias if (sup and sup.plazo_pago_dias) else 30
        fecha_emision = date.today()
        fecha_vencimiento = fecha_emision + timedelta(days=plazo_dias)

        has_digits = bool(data.proveedor_ref and re.search(r"\d", data.proveedor_ref))
        norm_ref = normalize_invoice_number(data.proveedor_ref) if (data.proveedor_ref and has_digits) else None
        invoice_num = norm_ref or (data.proveedor_ref.strip() if (data.proveedor_ref and has_digits) else f"AUTO-{receipt.numero}")

        # Verificar si ya existe una factura para este proveedor con este comprobante fiscal o para esta OC
        existing_inv = None
        if norm_ref or (data.proveedor_ref and has_digits):
            cands = list({c for c in [norm_ref, (data.proveedor_ref or "").strip()] if c})
            ex_res = await db.execute(
                select(SupplierInvoice).where(
                    SupplierInvoice.company_id == company_id,
                    SupplierInvoice.supplier_id == supplier_id,
                    SupplierInvoice.numero_factura.in_(cands),
                    SupplierInvoice.estado.not_in(["cancelada", "cancelado", "anulada"])
                )
            )
            existing_inv = ex_res.scalars().first()

        # Si aún no se encontró, buscar si existe una factura ya ingresada (ej. vía IMAP/DTE SIFEN) asociada a esta OC
        if not existing_inv and data.purchase_order_id:
            ex_po_res = await db.execute(
                select(SupplierInvoice).where(
                    SupplierInvoice.company_id == company_id,
                    SupplierInvoice.supplier_id == supplier_id,
                    SupplierInvoice.purchase_order_id == data.purchase_order_id,
                    SupplierInvoice.estado.not_in(["cancelada", "cancelado", "anulada"])
                ).order_by(SupplierInvoice.created_at.desc())
            )
            existing_inv = ex_po_res.scalars().first()

        if existing_inv:
            inv = existing_inv
            if not inv.receipt_id:
                inv.receipt_id = receipt.id
            if data.purchase_order_id and not inv.purchase_order_id:
                inv.purchase_order_id = data.purchase_order_id
            if norm_ref and not inv.numero_factura:
                inv.numero_factura = norm_ref
            await db.flush()
        else:
            tot_despachado = sum(
                (Decimal(str(itm.cantidad_recibida or 0)) + Decimal(str(itm.cantidad_rechazada or 0))) * (itm.costo_unitario or Decimal("0"))
                for itm in data.items
            ).quantize(Decimal("1"))
            tot_ordenado = sum(
                (po_qty_map.get(str(itm.product_id)) or Decimal(str(getattr(itm, "cantidad_ordenada", None) or itm.cantidad_recibida or 0))) * (itm.costo_unitario or Decimal("0"))
                for itm in data.items
            ).quantize(Decimal("1"))

            diff_redondeo = Decimal("0")
            if data.total_factura_impreso is not None and data.total_factura_impreso > 0:
                factura_total = data.total_factura_impreso.quantize(Decimal("1"))
                diff_redondeo = (factura_total - receipt.total).quantize(Decimal("1"))
            elif tot_ordenado > 0:
                # Regla canónica: si hay Orden de Compra, el total de la factura fiscal
                # corresponde al total pactado en la OC (valor facial impreso por el proveedor).
                # Jamás se infla sumándole averías/rechazos por encima de la OC.
                factura_total = tot_ordenado
            elif receipt.total > 0:
                factura_total = receipt.total
            else:
                factura_total = tot_despachado

            # El monto retenido es la discrepancia que requiere NC del proveedor (faltante o rechazo)
            monto_retenido_inicial = max(Decimal("0"), factura_total - receipt.total)
            # Regla canónica de inmutabilidad: la factura nace con su valor facial nominal total.
            # JAMÁS se pre-netea el saldo_pendiente a receipt.total, de lo contrario al aplicar la NC
            # el sistema descontaría el monto dos veces.
            saldo_a_pagar_inicial = factura_total

            iva_10 = (factura_total / Decimal("11")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)

            inv_moneda = "BRL" if (data.total_brl is not None and data.total_brl > 0 and getattr(data, "moneda", "") == "BRL") else "PYG"
            inv_tc = data.tipo_cambio or Decimal("1")
            inv_total_brl = data.total_brl if inv_moneda == "BRL" else None

            inv = SupplierInvoice(
                company_id=company_id,
                supplier_id=supplier_id,
                numero_factura=invoice_num,
                fecha_emision=fecha_emision,
                fecha_recepcion=fecha_emision,
                fecha_vencimiento=fecha_vencimiento,
                subtotal=factura_total - iva_10,
                descuento=Decimal("0"),
                iva_10=iva_10,
                iva_5=Decimal("0"),
                total=factura_total,
                saldo_pendiente=saldo_a_pagar_inicial,
                monto_retenido_nc=monto_retenido_inicial,
                requiere_nc=(monto_retenido_inicial > 0),
                bloqueada_para_pago=(monto_retenido_inicial > 0),
                motivo_bloqueo=f"Retención preventiva por faltante/rechazo en muelle: {monto_retenido_inicial:,.0f} Gs. (Pendiente de NC)" if monto_retenido_inicial > 0 else None,
                moneda=inv_moneda,
                tipo_cambio=inv_tc,
                total_brl=inv_total_brl,
                saldo_pendiente_brl=inv_total_brl,
                purchase_order_id=data.purchase_order_id,
                receipt_id=receipt.id,
                condicion="credito" if plazo_dias > 0 else "contado",
                tipo_comprobante="factura",
                estado="pendiente",
                concepto=(
                    f"Recepción de mercadería {receipt.numero}"
                    + (f" - Ref: {invoice_num}" if data.proveedor_ref else "")
                    + (f" [Ajuste Redondeo Factura: {diff_redondeo:+,} ₲]" if diff_redondeo != 0 else "")
                    + (f" [Retención Faltante/Rechazo Muelle: {monto_retenido_inicial:,.0f} ₲]" if monto_retenido_inicial > 0 else "")
                    + (f" - Obs: {data.observaciones}" if data.observaciones else "")
                ),
                created_by=data.user_id,
            )
            db.add(inv)
            await db.flush()

            # Registrar ítems detallados para la nueva factura
            for itm in data.items:
                cant_rec = Decimal(str(itm.cantidad_recibida or 0))
                cant_rech = Decimal(str(itm.cantidad_rechazada or 0))
                cant_ord = po_qty_map.get(str(itm.product_id)) or Decimal(str(getattr(itm, "cantidad_ordenada", None) or 0))
                
                # La cantidad facturada nominal debe reflejar la factura del proveedor (la OC).
                # Si no hay OC, refleja lo recibido o rechazado sin duplicar.
                if cant_ord > 0:
                    cant_fac = cant_ord
                elif cant_rec > 0:
                    cant_fac = cant_rec
                else:
                    cant_fac = cant_rech
                cost = itm.costo_unitario or Decimal("0")
                prod_id = itm.product_id

                db.add(SupplierInvoiceItem(
                    invoice_id=inv.id,
                    product_id=prod_id,
                    cantidad=cant_fac,
                    precio_unitario=cost,
                    descuento=Decimal("0"),
                    iva_tasa=Decimal("10"),
                    total=(cost * cant_fac).quantize(Decimal("1")),
                    descripcion=f"Producto {str(prod_id)[:8]}",
                ))
            await db.flush()

        # Ejecutar 3-way match
        if inv.purchase_order_id or inv.receipt_id:
            from api.src.purchases.matching_service import perform_3way_match
            try:
                async with db.begin_nested():
                    await perform_3way_match(db, str(inv.id), str(data.user_id) if data.user_id else None)
            except Exception as e:
                logger.warning(f"Error al ejecutar matching post-recepción factura {inv.id}: {e}")

    except Exception as e:
        logger.warning("No se pudo auto-vincular o crear factura en Cuentas por Pagar: %s", e)

    await db.flush()
    await db.refresh(receipt)
    return receipt


async def cancel_receipt(db: AsyncSession, receipt_id: str) -> PurchaseReceipt:
    result = await db.execute(
        select(PurchaseReceipt)
        .options(selectinload(PurchaseReceipt.items))
        .where(PurchaseReceipt.id == uuid.UUID(receipt_id))
    )
    receipt = result.scalar_one_or_none()
    if not receipt:
        raise ValueError("Recepcion no encontrada")
    if receipt.estado == "cancelado":
        raise ValueError("La recepcion ya esta cancelada")

    for item in receipt.items:
        qty_dec = Decimal(str(item.cantidad_recibida))

        lot_result = await db.execute(
            select(StockLot).where(
                StockLot.warehouse_id == receipt.warehouse_id,
                StockLot.product_id == item.product_id,
                (StockLot.referencia == receipt.numero) | (StockLot.referencia.ilike(f"% - {receipt.numero}")),
            )
        )
        lot = lot_result.scalar_one_or_none()
        if lot and lot.cantidad_disponible != lot.cantidad:
            raise ValueError(
                "No se puede anular: parte del stock de esta recepcion ya se vendio o se uso "
                f"(disponible {lot.cantidad_disponible} de {lot.cantidad})"
            )

        stock_result = await db.execute(
            select(Stock).where(Stock.warehouse_id == receipt.warehouse_id, Stock.product_id == item.product_id)
        )
        stock_obj = stock_result.scalar_one_or_none()
        if stock_obj:
            stock_obj.cantidad = max(Decimal("0"), Decimal(str(stock_obj.cantidad)) - qty_dec)
            stock_obj.updated_at = datetime.now(timezone.utc)

        if lot:
            await db.delete(lot)

        db.add(InventoryMovement(
            company_id=receipt.company_id,
            warehouse_id=receipt.warehouse_id,
            product_id=item.product_id,
            variant_id=item.variant_id,
            tipo="cancelacion_recepcion",
            cantidad=-qty_dec,
            costo_unitario=item.costo_unitario,
            referencia_type="purchase_receipt",
            referencia_id=receipt.id,
            motivo=f"Anulacion de recepcion {receipt.numero}",
        ))

    if receipt.purchase_order_id:
        po_result = await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == receipt.purchase_order_id))
        po = po_result.scalar_one_or_none()
        if po:
            prev_estado = po.estado
            for item in receipt.items:
                await db.execute(
                    text("""
                        UPDATE purchase_order_items
                        SET cantidad_recibida = GREATEST(0, COALESCE(cantidad_recibida, 0) - :recibida)
                        WHERE purchase_order_id = :po_id AND product_id = :product_id
                    """),
                    {
                        "recibida": float(item.cantidad_recibida),
                        "po_id": receipt.purchase_order_id,
                        "product_id": item.product_id,
                    },
                )
            items_result = await db.execute(
                select(PurchaseOrderItem)
                .where(PurchaseOrderItem.purchase_order_id == receipt.purchase_order_id)
                .execution_options(populate_existing=True)
            )
            po_items = list(items_result.scalars().all())
            all_received = bool(po_items) and all(
                Decimal(str(i.cantidad_recibida or 0)) >= (Decimal(str(i.cantidad or 0)) - Decimal("0.0001"))
                for i in po_items
            )
            nothing_received = all(
                Decimal(str(i.cantidad_recibida or 0)) <= Decimal("0")
                for i in po_items
            )
            if po.estado != "cancelado":
                nuevo_estado = "completado" if all_received else ("confirmado" if nothing_received else "parcial")
                po.estado = nuevo_estado
                po.updated_at = datetime.now(timezone.utc)
                if prev_estado != nuevo_estado:
                    await add_po_history(
                        db,
                        po_id=str(po.id),
                        estado_anterior=prev_estado,
                        estado_nuevo=nuevo_estado,
                        observaciones=f"Cancelación de recepción {receipt.numero} ({nuevo_estado})"
                    )

    receipt.estado = "cancelado"
    await db.flush()
    await db.refresh(receipt)
    return receipt


async def list_receipts(db: AsyncSession, company_id: str) -> list[PurchaseReceipt]:
    result = await db.execute(
        select(PurchaseReceipt)
        .where(PurchaseReceipt.company_id == uuid.UUID(company_id))
        .order_by(PurchaseReceipt.fecha.desc())
    )
    receipts = list(result.scalars().all())
    await _attach_suppliers(db, receipts)
    await _attach_receipt_users(db, receipts)
    return receipts


async def _attach_product_names(db: AsyncSession, items: list) -> None:
    # ReceiptItemResponse espera nombre/sku del producto embebidos (asi lo
    # consume el frontend), pero PurchaseReceiptItem.product_id no tiene FK
    # real a products -- se busca y se pega como atributo simple, en un solo
    # select por lote en vez de un select por item (mismo patron que
    # _attach_suppliers).
    from api.src.products.models import Product

    ids = {i.product_id for i in items if getattr(i, "product_id", None)}
    if not ids:
        return
    result = await db.execute(select(Product.id, Product.nombre, Product.sku).where(Product.id.in_(ids)))
    by_id = {row.id: row for row in result.all()}
    for i in items:
        row = by_id.get(i.product_id)
        i.producto_nombre = row.nombre if row else None
        i.producto_sku = row.sku if row else None


async def get_receipt(db: AsyncSession, receipt_id: str) -> PurchaseReceipt | None:
    result = await db.execute(
        select(PurchaseReceipt)
        .options(selectinload(PurchaseReceipt.items))
        .where(PurchaseReceipt.id == uuid.UUID(receipt_id))
    )
    receipt = result.scalar_one_or_none()
    if receipt:
        await _attach_suppliers(db, [receipt])
        await _attach_receipt_users(db, [receipt])
        await _attach_product_names(db, receipt.items)
    return receipt


async def get_receipt_items(db: AsyncSession, receipt_id: str) -> list[PurchaseReceiptItem]:
    result = await db.execute(
        select(PurchaseReceiptItem).where(PurchaseReceiptItem.receipt_id == uuid.UUID(receipt_id))
    )
    items = list(result.scalars().all())
    await _attach_product_names(db, items)
    return items


# ── Requisitions ──────────────────────────────────────────────────────────────

async def create_requisition(db: AsyncSession, data: RequisitionCreate) -> PurchaseRequisition:
    numero = await generate_requisition_number(db)
    subtotal = Decimal("0")

    req = PurchaseRequisition(
        company_id=data.company_id,
        numero=numero,
        estado="borrador",
        fecha_necesidad=data.fecha_necesidad,
        departamento=data.departamento,
        solicitante_id=data.solicitante_id,
        solicitante_nombre=data.solicitante_nombre,
        prioridad=data.prioridad,
        moneda=data.moneda,
        motivo=data.motivo,
        observaciones=data.observaciones,
        user_id=data.user_id,
    )
    db.add(req)
    await db.flush()

    for item_data in data.items:
        total_est = (item_data.precio_estimado or Decimal("0")) * item_data.cantidad_solicitada
        subtotal += total_est

        item = PurchaseRequisitionItem(
            requisition_id=req.id,
            product_id=item_data.product_id,
            variant_id=item_data.variant_id,
            descripcion=item_data.descripcion,
            cantidad_solicitada=item_data.cantidad_solicitada,
            precio_estimado=item_data.precio_estimado,
            total_estimado=total_est.quantize(Decimal("1")),
            observaciones=item_data.observaciones,
        )
        db.add(item)

    req.subtotal = subtotal.quantize(Decimal("1"))
    req.total = subtotal.quantize(Decimal("1"))

    await db.flush()
    await db.refresh(req)
    return req


async def list_requisitions(db: AsyncSession, company_id: str, estado: str | None = None) -> list[PurchaseRequisition]:
    query = select(PurchaseRequisition).where(PurchaseRequisition.company_id == uuid.UUID(company_id))
    if estado:
        query = query.where(PurchaseRequisition.estado == estado)
    query = query.order_by(PurchaseRequisition.fecha.desc())
    result = await db.execute(query)
    return list(result.scalars().all())


async def get_requisition(db: AsyncSession, req_id: str) -> PurchaseRequisition | None:
    result = await db.execute(
        select(PurchaseRequisition)
        .options(selectinload(PurchaseRequisition.items))
        .where(PurchaseRequisition.id == uuid.UUID(req_id))
    )
    return result.scalar_one_or_none()


async def update_requisition(db: AsyncSession, req_id: str, data: RequisitionUpdate) -> PurchaseRequisition | None:
    req = await get_requisition(db, req_id)
    if not req or req.estado not in ("borrador",):
        return None

    update_fields = data.model_dump(exclude_unset=True, exclude={"items"})
    for key, value in update_fields.items():
        setattr(req, key, value)

    if data.items is not None:
        existing = await db.execute(
            select(PurchaseRequisitionItem).where(PurchaseRequisitionItem.requisition_id == req.id)
        )
        for item in existing.scalars().all():
            await db.delete(item)

        subtotal = Decimal("0")
        for item_data in data.items:
            total_est = (item_data.precio_estimado or Decimal("0")) * item_data.cantidad_solicitada
            subtotal += total_est
            item = PurchaseRequisitionItem(
                requisition_id=req.id,
                product_id=item_data.product_id,
                variant_id=item_data.variant_id,
                descripcion=item_data.descripcion,
                cantidad_solicitada=item_data.cantidad_solicitada,
                precio_estimado=item_data.precio_estimado,
                total_estimado=total_est.quantize(Decimal("1")),
                observaciones=item_data.observaciones,
            )
            db.add(item)

        req.subtotal = subtotal.quantize(Decimal("1"))
        req.total = subtotal.quantize(Decimal("1"))

    await db.flush()
    await db.refresh(req)
    return req


async def approve_requisition(db: AsyncSession, req_id: str, aprobado_por: str | None = None) -> PurchaseRequisition | None:
    req = await get_requisition(db, req_id)
    if not req or req.estado not in ("borrador", "pendiente"):
        return None

    req.estado = "aprobado"
    req.aprobado_por = uuid.UUID(aprobado_por) if aprobado_por else None
    req.fecha_aprobacion = datetime.now(timezone.utc)

    for item in req.items:
        item.cantidad_aprobada = item.cantidad_solicitada

    await db.flush()
    await db.refresh(req)
    return req


async def reject_requisition(db: AsyncSession, req_id: str, motivo: str | None = None) -> PurchaseRequisition | None:
    req = await get_requisition(db, req_id)
    if not req or req.estado not in ("borrador", "pendiente"):
        return None

    req.estado = "rechazado"
    req.rechazado_motivo = motivo
    await db.flush()
    await db.refresh(req)
    return req


async def convert_requisition_to_po(db: AsyncSession, req_id: str, user_id: str | None = None,
                                    user_name: str | None = None,
                                    supplier_id: str | None = None) -> PurchaseOrder | None:
    req = await get_requisition(db, req_id)
    if not req or req.estado != "aprobado":
        return None

    from api.src.products.models import Product
    product_ids = [item.product_id for item in req.items]
    products_result = await db.execute(
        select(Product).where(Product.id.in_(product_ids))
    )
    products = {str(p.id): p for p in products_result.scalars().all()}

    if not supplier_id:
        first_item = req.items[0] if req.items else None
        if first_item:
            pref = await db.execute(
                text("""
                    SELECT proveedor_preferido_id FROM forecast_rules
                    WHERE company_id = :cid AND product_id = :pid AND activo = true
                    LIMIT 1
                """),
                {"cid": req.company_id, "pid": first_item.product_id},
            )
            row = pref.fetchone()
            if row and row[0]:
                supplier_id = str(row[0])

        if not supplier_id:
            last_po = await db.execute(
                text("""
                    SELECT po.supplier_id FROM purchase_order_items poi
                    JOIN purchase_orders po ON po.id = poi.purchase_order_id
                    WHERE poi.product_id = :pid AND po.company_id = :cid
                    ORDER BY po.fecha DESC LIMIT 1
                """),
                {"pid": req.items[0].product_id, "cid": req.company_id},
            )
            row = last_po.fetchone()
            if row:
                supplier_id = str(row[0])

    if not supplier_id:
        return None

    supplier_uuid = uuid.UUID(supplier_id)

    numero = await generate_po_number(db)
    subtotal = descuento_total = iva_10 = iva_5 = Decimal("0")

    order = PurchaseOrder(
        company_id=req.company_id,
        supplier_id=supplier_uuid,
        numero=numero,
        estado="borrador",
        moneda=req.moneda or "PYG",
        tipo_cambio=Decimal("1"),
        subtotal=Decimal("0"),
        total=Decimal("0"),
        observaciones=f"Generado desde requisición {req.numero}",
        user_id=user_id,
        prioridad=req.prioridad or "normal",
        created_by_name=user_name,
    )
    db.add(order)
    await db.flush()

    for req_item in req.items:
        prod = products.get(str(req_item.product_id))
        precio = req_item.precio_estimado or Decimal("0")
        cantidad = req_item.cantidad_aprobada or req_item.cantidad_solicitada
        iva_tasa = Decimal(str(prod.iva_tasa)) if prod else Decimal("10")

        taxes = calculate_taxes(precio, cantidad, Decimal("0"), iva_tasa)
        if iva_tasa == Decimal("10"):
            iva_10 += taxes["iva_monto"]
        elif iva_tasa == Decimal("5"):
            iva_5 += taxes["iva_monto"]
        subtotal += taxes["subtotal_bruto"]

        item = PurchaseOrderItem(
            purchase_order_id=order.id,
            product_id=req_item.product_id,
            variant_id=req_item.variant_id,
            descripcion=req_item.descripcion,
            cantidad=cantidad,
            precio_unitario=precio,
            descuento_pct=Decimal("0"),
            iva_tasa=iva_tasa,
            total=taxes["total"],
        )
        db.add(item)

    order.subtotal = subtotal.quantize(Decimal("1"))
    order.descuento_total = Decimal("0")
    order.iva_10 = iva_10
    order.iva_5 = iva_5
    order.total = (subtotal + iva_10 + iva_5).quantize(Decimal("1"))

    req.estado = "convertido"
    req.purchase_order_id = order.id

    await add_po_history(db, str(order.id), "borrador", "borrador", user_id, user_name,
                         f"Generado desde requisición {req.numero}")

    await db.flush()
    await db.refresh(order)
    await _attach_suppliers(db, [order])
    return order


# ── Forecasting ───────────────────────────────────────────────────────────────

async def create_forecast_rule(db: AsyncSession, data: ForecastRuleCreate) -> ForecastRule:
    rule = ForecastRule(**data.model_dump())
    db.add(rule)
    await db.flush()
    await db.refresh(rule)
    return rule


async def list_forecast_rules(db: AsyncSession, company_id: str) -> list[ForecastRule]:
    result = await db.execute(
        select(ForecastRule)
        .where(ForecastRule.company_id == uuid.UUID(company_id))
        .order_by(ForecastRule.nombre)
    )
    return list(result.scalars().all())


async def update_forecast_rule(db: AsyncSession, rule_id: str, data: ForecastRuleUpdate) -> ForecastRule | None:
    result = await db.execute(select(ForecastRule).where(ForecastRule.id == uuid.UUID(rule_id)))
    rule = result.scalar_one_or_none()
    if not rule:
        return None
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(rule, key, value)
    await db.flush()
    await db.refresh(rule)
    return rule


async def delete_forecast_rule(db: AsyncSession, rule_id: str) -> bool:
    result = await db.execute(select(ForecastRule).where(ForecastRule.id == uuid.UUID(rule_id)))
    rule = result.scalar_one_or_none()
    if not rule:
        return False
    await db.delete(rule)
    await db.flush()
    return True


async def run_forecast(db: AsyncSession, rule_id: str) -> dict:
    result = await db.execute(select(ForecastRule).where(ForecastRule.id == uuid.UUID(rule_id)))
    rule = result.scalar_one_or_none()
    if not rule:
        return {"error": "Regla no encontrada"}

    company_id = rule.company_id
    product_id_filter = rule.product_id
    days_history = rule.dias_historial or 90
    days_projection = rule.dias_proyeccion or 30
    projection_count = 0

    if product_id_filter:
        product_ids = [product_id_filter]
    elif rule.categoria_id:
        cat_result = await db.execute(
            text("SELECT id FROM products WHERE company_id = :cid AND categoria_id = :cat"),
            {"cid": company_id, "cat": rule.categoria_id},
        )
        product_ids = [r[0] for r in cat_result.fetchall()]
    else:
        return {"error": "La regla debe tener un producto o categoría asignada"}

    for pid in product_ids:
        sales_result = await db.execute(
            text("""
                SELECT DATE(s.fecha) as dia, SUM(si.cantidad) as total_qty
                FROM sales s
                JOIN sale_items si ON si.sale_id = s.id
                WHERE s.company_id = :cid
                  AND si.product_id = :pid
                  AND s.estado = 'confirmado'
                  AND s.fecha >= NOW() - make_interval(days => :days)
                GROUP BY DATE(s.fecha)
                ORDER BY dia
            """),
            {"cid": company_id, "pid": pid, "days": days_history},
        )
        daily_sales = sales_result.fetchall()

        if not daily_sales:
            continue

        total_qty = sum(float(r[1]) for r in daily_sales)
        avg_daily = total_qty / max(len(daily_sales), 1)

        confidence = min(Decimal(str(min(len(daily_sales) / days_history * 100, 99))).quantize(Decimal("0.1")), Decimal("99.0"))

        for d in range(1, days_projection + 1):
            proj_date = date.today().replace(day=1) + __import__('datetime').timedelta(days=d)
            proj = ForecastProjection(
                company_id=company_id,
                rule_id=rule.id,
                product_id=pid,
                fecha_proyeccion=proj_date,
                demanda_pronosticada=Decimal(str(round(avg_daily))),
                confianza=confidence,
            )
            db.add(proj)
            projection_count += 1

    rule.ultima_ejecucion = datetime.now(timezone.utc)
    await db.flush()
    return {"message": "Forecast ejecutado", "projections_created": projection_count}


# ── Purchase Suggestions ──────────────────────────────────────────────────────

async def generate_purchase_suggestions(db: AsyncSession, company_id: str) -> dict:
    rules_result = await db.execute(
        select(ForecastRule).where(
            ForecastRule.company_id == uuid.UUID(company_id),
            ForecastRule.activo == True,
        )
    )
    rules = list(rules_result.scalars().all())

    if not rules:
        return {"message": "No hay reglas de forecast activas", "suggestions": 0}

    suggestions_created = 0

    for rule in rules:
        product_ids = []
        if rule.product_id:
            product_ids = [rule.product_id]
        elif rule.categoria_id:
            cat_result = await db.execute(
                text("SELECT id FROM products WHERE company_id = :cid AND categoria_id = :cat AND activo = true"),
                {"cid": company_id, "cat": rule.categoria_id},
            )
            product_ids = [r[0] for r in cat_result.fetchall()]
        else:
            continue

        for pid in product_ids:
            days_history = rule.dias_historial or 90
            lead_time = rule.lead_time_dias or 7
            safety_stock_days = rule.stock_seguridad_dias or 7
            service_level = float(rule.nivel_servicio or 95)
            multiple = float(rule.multiplo_pedido or 1)
            min_order = float(rule.minimo_pedido or 0)
            max_order = float(rule.maximo_pedido or 999999)
            preferred_supplier = rule.proveedor_preferido_id

            sales_result = await db.execute(
                text("""
                    SELECT DATE(s.fecha) as dia, SUM(si.cantidad) as total_qty
                    FROM sales s
                    JOIN sale_items si ON si.sale_id = s.id
                    WHERE s.company_id = :cid
                      AND si.product_id = :pid
                      AND s.estado = 'confirmado'
                      AND s.fecha >= NOW() - make_interval(days => :days)
                    GROUP BY DATE(s.fecha)
                """),
                {"cid": company_id, "pid": pid, "days": days_history},
            )
            daily_sales = sales_result.fetchall()

            total_qty = sum(float(r[1]) for r in daily_sales)
            days_with_data = len(daily_sales)
            if days_with_data == 0:
                continue

            daily_avg = Decimal(str(total_qty / days_with_data))

            stock_result = await db.execute(
                select(Stock).where(Stock.product_id == pid)
            )
            stocks = list(stock_result.scalars().all())
            current_stock = sum((Decimal(str(s.cantidad or 0)) for s in stocks), Decimal("0"))

            z_factor = Decimal("1.645")
            if service_level >= 99:
                z_factor = Decimal("2.33")
            elif service_level >= 97:
                z_factor = Decimal("1.88")
            elif service_level >= 95:
                z_factor = Decimal("1.645")
            elif service_level >= 90:
                z_factor = Decimal("1.28")

            safety_stock = (daily_avg * Decimal(str(lead_time)) * z_factor / Decimal("2")).quantize(Decimal("1"), rounding="ROUND_HALF_UP")
            reorder_point = safety_stock + (daily_avg * Decimal(str(lead_time))).quantize(Decimal("1"), rounding="ROUND_HALF_UP")

            if current_stock >= reorder_point:
                continue

            suggested_qty = (reorder_point - current_stock).quantize(Decimal("1"), rounding="ROUND_HALF_UP")

            if multiple > 1:
                rounded = math.ceil(float(suggested_qty) / multiple) * multiple
                suggested_qty = Decimal(str(rounded))

            if min_order > 0 and suggested_qty < Decimal(str(min_order)):
                suggested_qty = Decimal(str(min_order))

            if max_order > 0 and suggested_qty > Decimal(str(max_order)):
                suggested_qty = Decimal(str(max_order))

            coverage_days = int(current_stock / daily_avg) if daily_avg > 0 else 0
            if coverage_days < lead_time:
                urgency = "alta"
            elif coverage_days < lead_time * 2:
                urgency = "media"
            else:
                urgency = "baja"

            data_quality = days_with_data / days_history
            confidence = min(Decimal(str(round(data_quality * 100, 1))), Decimal("99.0"))

            prod_result = await db.execute(
                text("SELECT nombre FROM products WHERE id = :pid"),
                {"pid": pid},
            )
            prod_name = prod_result.scalar()

            motivo = "stock_minimo"
            if urgency == "alta":
                motivo = "urgencia"
            elif current_stock <= safety_stock:
                motivo = "stock_seguridad"
            elif current_stock <= reorder_point:
                motivo = "punto_reorden"

            detalle = f"Stock actual: {current_stock}, Punto reorden: {reorder_point}, Stock seguridad: {safety_stock}, Demanda diaria: {daily_avg}"

            supplier_id = preferred_supplier
            if not supplier_id:
                last_supp = await db.execute(
                    text("""
                        SELECT po.supplier_id FROM purchase_order_items poi
                        JOIN purchase_orders po ON po.id = poi.purchase_order_id
                        WHERE poi.product_id = :pid AND po.company_id = :cid
                        ORDER BY po.fecha DESC LIMIT 1
                    """),
                    {"pid": pid, "cid": company_id},
                )
                row = last_supp.fetchone()
                if row:
                    supplier_id = row[0]

            price_est = None
            if supplier_id:
                price_result = await db.execute(
                    text("""
                        SELECT precio FROM supplier_price_history
                        WHERE supplier_id = :sid AND product_id = :pid
                        ORDER BY fecha DESC LIMIT 1
                    """),
                    {"sid": supplier_id, "pid": pid},
                )
                price_row = price_result.fetchone()
                if price_row:
                    price_est = Decimal(str(price_row[0]))

                if not price_est:
                    po_price = await db.execute(
                        text("""
                            SELECT poi.precio_unitario FROM purchase_order_items poi
                            JOIN purchase_orders po ON po.id = poi.purchase_order_id
                            WHERE po.supplier_id = :sid AND poi.product_id = :pid
                            ORDER BY po.fecha DESC LIMIT 1
                        """),
                        {"sid": supplier_id, "pid": pid},
                    )
                    price_row = po_price.fetchone()
                    if price_row:
                        price_est = Decimal(str(price_row[0]))

            total_est = (price_est * suggested_qty).quantize(Decimal("1")) if price_est else None

            suggestion = PurchaseSuggestion(
                company_id=uuid.UUID(company_id),
                product_id=pid,
                supplier_id=supplier_id,
                cantidad_sugerida=suggested_qty,
                precio_estimado=price_est,
                total_estimado=total_est,
                moneda="PYG",
                motivo=motivo,
                detalle=detalle,
                urgencia=urgency,
                confianza=confidence,
                stock_actual=current_stock,
                stock_seguridad=safety_stock,
                demanda_diaria_promedio=daily_avg,
                dias_cobertura=coverage_days,
                lead_time_dias=lead_time,
                estado="pendiente",
            )
            db.add(suggestion)
            suggestions_created += 1

    await db.flush()
    return {"message": "Sugerencias generadas", "suggestions": suggestions_created}


async def list_suggestions(db: AsyncSession, company_id: str, estado: str | None = None) -> list[PurchaseSuggestion]:
    query = select(PurchaseSuggestion).where(PurchaseSuggestion.company_id == uuid.UUID(company_id))
    if estado:
        query = query.where(PurchaseSuggestion.estado == estado)
    query = query.order_by(
        case(
            (PurchaseSuggestion.urgencia == "alta", 1),
            (PurchaseSuggestion.urgencia == "media", 2),
            (PurchaseSuggestion.urgencia == "baja", 3),
            else_=4,
        ),
        PurchaseSuggestion.created_at.desc(),
    )
    result = await db.execute(query)
    return list(result.scalars().all())


async def apply_suggestion(db: AsyncSession, suggestion_id: str, user_id: str | None = None,
                           user_name: str | None = None) -> PurchaseOrder | None:
    result = await db.execute(select(PurchaseSuggestion).where(PurchaseSuggestion.id == uuid.UUID(suggestion_id)))
    suggestion = result.scalar_one_or_none()
    if not suggestion or suggestion.estado != "pendiente":
        return None

    if not suggestion.supplier_id:
        raise ValueError("La sugerencia no tiene un proveedor asignado, no se puede generar la orden automáticamente")

    prod_result = await db.execute(
        text("SELECT nombre, iva_tasa FROM products WHERE id = :pid"),
        {"pid": suggestion.product_id},
    )
    product = prod_result.fetchone()
    if not product:
        return None

    from api.src.purchases.schemas import POCreate
    po_data = POCreate(
        company_id=suggestion.company_id,
        supplier_id=suggestion.supplier_id,
        moneda="PYG",
        items=[],
        observaciones=f"Generado desde sugerencia de compra #{suggestion.id}",
        user_id=uuid.UUID(user_id) if user_id else None,
    )

    numero = await generate_po_number(db)
    iva_tasa = Decimal(str(product[1])) if product[1] else Decimal("10")
    taxes = calculate_taxes(
        suggestion.precio_estimado or Decimal("0"),
        suggestion.cantidad_sugerida,
        Decimal("0"),
        iva_tasa,
    )

    order = PurchaseOrder(
        company_id=suggestion.company_id,
        supplier_id=suggestion.supplier_id,
        numero=numero,
        estado="borrador",
        moneda="PYG",
        tipo_cambio=Decimal("1"),
        subtotal=Decimal("0"),
        total=Decimal("0"),
        observaciones=f"Generado desde sugerencia de compra",
        user_id=uuid.UUID(user_id) if user_id else None,
        created_by_name=user_name,
        sugerencia_id=suggestion.id,
    )
    db.add(order)
    await db.flush()

    item = PurchaseOrderItem(
        purchase_order_id=order.id,
        product_id=suggestion.product_id,
        variant_id=suggestion.variant_id,
        descripcion=product[0],
        cantidad=suggestion.cantidad_sugerida,
        precio_unitario=suggestion.precio_estimado or Decimal("0"),
        descuento_pct=Decimal("0"),
        iva_tasa=iva_tasa,
        total=taxes["total"],
    )
    db.add(item)

    order.subtotal = taxes["subtotal_bruto"].quantize(Decimal("1"))
    order.descuento_total = Decimal("0")
    iva_amt = taxes["iva_monto"] if iva_tasa in (Decimal("5"), Decimal("10")) else Decimal("0")
    if iva_tasa == Decimal("10"):
        order.iva_10 = iva_amt
    elif iva_tasa == Decimal("5"):
        order.iva_5 = iva_amt
    order.total = (order.subtotal + iva_amt).quantize(Decimal("1"))

    suggestion.estado = "aplicado"
    suggestion.purchase_order_id = order.id

    await add_po_history(db, str(order.id), "borrador", "borrador", user_id, user_name,
                         "Generado automáticamente desde sugerencia de compra")

    await db.flush()
    await db.refresh(order)
    await _attach_suppliers(db, [order])
    return order


async def dismiss_suggestion(db: AsyncSession, suggestion_id: str) -> PurchaseSuggestion | None:
    result = await db.execute(select(PurchaseSuggestion).where(PurchaseSuggestion.id == uuid.UUID(suggestion_id)))
    suggestion = result.scalar_one_or_none()
    if not suggestion or suggestion.estado != "pendiente":
        return None
    suggestion.estado = "descartado"
    await db.flush()
    await db.refresh(suggestion)
    return suggestion


# ── Supplier Intelligence ─────────────────────────────────────────────────────

async def evaluate_supplier(db: AsyncSession, data: EvaluationCreate) -> SupplierEvaluation:
    scores = []
    if data.puntaje_calidad is not None:
        scores.append(float(data.puntaje_calidad))
    if data.puntaje_entrega is not None:
        scores.append(float(data.puntaje_entrega))
    if data.puntaje_precio is not None:
        scores.append(float(data.puntaje_precio))
    if data.puntaje_atencion is not None:
        scores.append(float(data.puntaje_atencion))

    puntaje_total = Decimal(str(round(sum(scores) / len(scores), 1))) if scores else Decimal("0")

    evaluation = SupplierEvaluation(
        company_id=data.company_id,
        supplier_id=data.supplier_id,
        periodo=data.periodo,
        puntaje_calidad=data.puntaje_calidad,
        puntaje_entrega=data.puntaje_entrega,
        puntaje_precio=data.puntaje_precio,
        puntaje_atencion=data.puntaje_atencion,
        puntaje_total=puntaje_total,
        ordenes_completadas=data.ordenes_completadas,
        ordenes_totales=data.ordenes_totales,
        entregas_a_tiempo=data.entregas_a_tiempo,
        entregas_totales=data.entregas_totales,
        comentarios=data.comentarios,
        user_id=data.user_id,
    )
    db.add(evaluation)
    await db.flush()
    await db.refresh(evaluation)
    return evaluation


async def get_supplier_evaluations(db: AsyncSession, supplier_id: str) -> list[SupplierEvaluation]:
    result = await db.execute(
        select(SupplierEvaluation)
        .where(SupplierEvaluation.supplier_id == uuid.UUID(supplier_id))
        .order_by(SupplierEvaluation.fecha.desc())
    )
    return list(result.scalars().all())


async def get_supplier_price_history(db: AsyncSession, supplier_id: str, product_id: str | None = None) -> list[SupplierPriceHistory]:
    query = select(SupplierPriceHistory).where(SupplierPriceHistory.supplier_id == uuid.UUID(supplier_id))
    if product_id:
        query = query.where(SupplierPriceHistory.product_id == uuid.UUID(product_id))
    query = query.order_by(SupplierPriceHistory.fecha.desc())
    result = await db.execute(query)
    return list(result.scalars().all())


async def get_product_supplier_comparison(
    db: AsyncSession,
    company_id: str | uuid.UUID,
    product_id: str | uuid.UUID,
) -> dict:
    """
    Consolida las ofertas y el historial de precios de todos los proveedores
    para un producto, determinando quién lo vende más barato y el ahorro potencial.
    """
    cid = uuid.UUID(str(company_id))
    pid = uuid.UUID(str(product_id))

    # 1. Producto base
    prod = await db.get(Product, pid)
    if not prod:
        raise HTTPException(status_code=404, detail="Producto no encontrado")

    habitual_sup_id = prod.supplier_id
    habitual_sup_nombre = None
    hab_sup = None
    if habitual_sup_id:
        hab_sup = await db.get(Supplier, habitual_sup_id)
        if hab_sup:
            habitual_sup_nombre = hab_sup.razon_social or hab_sup.nombre_fantasia

    suppliers_data: dict[str, dict] = {}

    # Registrar proveedor habitual base
    if habitual_sup_id:
        sid_str = str(habitual_sup_id)
        costo_base = prod.ultimo_costo or prod.costo_unitario or Decimal("0")
        suppliers_data[sid_str] = {
            "supplier_id": habitual_sup_id,
            "razon_social": habitual_sup_nombre or "Proveedor Habitual",
            "nombre_fantasia": getattr(hab_sup, "nombre_fantasia", None),
            "ruc": getattr(hab_sup, "ruc", None),
            "telefono": getattr(hab_sup, "telefono", None),
            "es_habitual": True,
            "ultimo_precio": Decimal(str(costo_base)),
            "mejor_precio": Decimal(str(costo_base)),
            "moneda": "PYG",
            "fecha_ultima_compra": None,
            "origen": "catalogo",
            "referencia_doc": "Ficha Técnica",
        }

    # 2. Órdenes de Compra
    po_query = (
        select(
            PurchaseOrder.supplier_id,
            PurchaseOrderItem.precio_unitario,
            PurchaseOrder.moneda,
            PurchaseOrder.fecha,
            PurchaseOrder.numero,
            Supplier.razon_social,
            Supplier.nombre_fantasia,
            Supplier.ruc,
            Supplier.telefono,
        )
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
        .outerjoin(Supplier, Supplier.id == PurchaseOrder.supplier_id)
        .where(
            PurchaseOrderItem.product_id == pid,
            PurchaseOrder.company_id == cid,
            PurchaseOrder.estado != "cancelado",
        )
        .order_by(PurchaseOrder.fecha.desc())
    )
    po_results = (await db.execute(po_query)).all()
    for row in po_results:
        sid = row.supplier_id
        if not sid:
            continue
        sid_str = str(sid)
        precio = Decimal(str(row.precio_unitario or 0))
        if precio <= 0:
            continue

        if sid_str not in suppliers_data:
            suppliers_data[sid_str] = {
                "supplier_id": sid,
                "razon_social": row.razon_social or "Proveedor",
                "nombre_fantasia": row.nombre_fantasia,
                "ruc": row.ruc,
                "telefono": row.telefono,
                "es_habitual": (sid == habitual_sup_id),
                "ultimo_precio": precio,
                "mejor_precio": precio,
                "moneda": row.moneda or "PYG",
                "fecha_ultima_compra": row.fecha,
                "origen": "orden_compra",
                "referencia_doc": f"OC #{row.numero}",
            }
        else:
            sd = suppliers_data[sid_str]
            if sd["fecha_ultima_compra"] is None or (row.fecha and row.fecha > sd["fecha_ultima_compra"]):
                sd["ultimo_precio"] = precio
                sd["fecha_ultima_compra"] = row.fecha
                sd["referencia_doc"] = f"OC #{row.numero}"
            if precio < sd["mejor_precio"]:
                sd["mejor_precio"] = precio
            if row.razon_social:
                sd["razon_social"] = row.razon_social
                sd["ruc"] = row.ruc
                sd["telefono"] = row.telefono

    # 3. Historial de Precios (SupplierPriceHistory)
    sph_query = (
        select(
            SupplierPriceHistory.supplier_id,
            SupplierPriceHistory.precio,
            SupplierPriceHistory.moneda,
            SupplierPriceHistory.fecha,
            SupplierPriceHistory.notas,
            Supplier.razon_social,
            Supplier.nombre_fantasia,
            Supplier.ruc,
            Supplier.telefono,
        )
        .outerjoin(Supplier, Supplier.id == SupplierPriceHistory.supplier_id)
        .where(
            SupplierPriceHistory.product_id == pid,
            SupplierPriceHistory.company_id == cid,
        )
        .order_by(SupplierPriceHistory.fecha.desc())
    )
    sph_results = (await db.execute(sph_query)).all()
    for row in sph_results:
        sid = row.supplier_id
        if not sid:
            continue
        sid_str = str(sid)
        precio = Decimal(str(row.precio or 0))
        if precio <= 0:
            continue
        if sid_str not in suppliers_data:
            suppliers_data[sid_str] = {
                "supplier_id": sid,
                "razon_social": row.razon_social or "Proveedor",
                "nombre_fantasia": row.nombre_fantasia,
                "ruc": row.ruc,
                "telefono": row.telefono,
                "es_habitual": (sid == habitual_sup_id),
                "ultimo_precio": precio,
                "mejor_precio": precio,
                "moneda": row.moneda or "PYG",
                "fecha_ultima_compra": row.fecha,
                "origen": "historial_precios",
                "referencia_doc": row.notas or "Historial",
            }
        else:
            sd = suppliers_data[sid_str]
            if precio < sd["mejor_precio"]:
                sd["mejor_precio"] = precio
            if row.razon_social and not sd.get("razon_social"):
                sd["razon_social"] = row.razon_social

    # 4. Acuerdos y Contratos de Proveedor
    contr_query = (
        select(
            SupplierContract.supplier_id,
            SupplierContractItem.precio_acordado,
            SupplierContractItem.moneda,
            SupplierContract.numero,
            SupplierContract.fecha_inicio,
            Supplier.razon_social,
            Supplier.nombre_fantasia,
            Supplier.ruc,
            Supplier.telefono,
        )
        .join(SupplierContract, SupplierContract.id == SupplierContractItem.contract_id)
        .outerjoin(Supplier, Supplier.id == SupplierContract.supplier_id)
        .where(
            SupplierContractItem.product_id == pid,
            SupplierContract.company_id == cid,
            SupplierContract.activo == True,
        )
    )
    contr_results = (await db.execute(contr_query)).all()
    for row in contr_results:
        sid = row.supplier_id
        if not sid:
            continue
        sid_str = str(sid)
        precio = Decimal(str(row.precio_acordado or 0))
        if precio <= 0:
            continue
        if sid_str not in suppliers_data:
            suppliers_data[sid_str] = {
                "supplier_id": sid,
                "razon_social": row.razon_social or "Proveedor",
                "nombre_fantasia": row.nombre_fantasia,
                "ruc": row.ruc,
                "telefono": row.telefono,
                "es_habitual": (sid == habitual_sup_id),
                "ultimo_precio": precio,
                "mejor_precio": precio,
                "moneda": row.moneda or "PYG",
                "fecha_ultima_compra": row.fecha_inicio,
                "origen": "contrato",
                "referencia_doc": f"Contrato #{row.numero}",
            }
        else:
            sd = suppliers_data[sid_str]
            if precio < sd["mejor_precio"]:
                sd["mejor_precio"] = precio
                sd["origen"] = "contrato"
                sd["referencia_doc"] = f"Contrato #{row.numero}"

    # Resolver nombres faltantes si los hay
    for sid_str, item in suppliers_data.items():
        if not item.get("razon_social") or item["razon_social"] in ("Proveedor", "Proveedor Habitual"):
            s_obj = await db.get(Supplier, item["supplier_id"])
            if s_obj:
                item["razon_social"] = s_obj.razon_social or s_obj.nombre_fantasia or "Proveedor"
                item["ruc"] = s_obj.ruc
                item["telefono"] = s_obj.telefono

    # Determinar costo de referencia
    costo_referencia = prod.ultimo_costo or prod.costo_unitario or Decimal("0")
    if habitual_sup_id and str(habitual_sup_id) in suppliers_data:
        hab_p = suppliers_data[str(habitual_sup_id)]["ultimo_precio"]
        if hab_p and hab_p > 0:
            costo_referencia = hab_p

    valid_items = list(suppliers_data.values())
    min_price: Decimal | None = None
    best_supplier: dict | None = None

    for it in valid_items:
        if it["mejor_precio"] > 0:
            if min_price is None or it["mejor_precio"] < min_price:
                min_price = it["mejor_precio"]
                best_supplier = it

    for it in valid_items:
        it["es_mas_barato"] = (min_price is not None and it["mejor_precio"] == min_price)
        if costo_referencia > 0 and it["mejor_precio"] < costo_referencia:
            diff = costo_referencia - it["mejor_precio"]
            it["ahorro_vs_habitual"] = diff
            it["ahorro_pct"] = ((diff / costo_referencia) * 100).quantize(Decimal("0.1"))
        else:
            it["ahorro_vs_habitual"] = Decimal("0")
            it["ahorro_pct"] = Decimal("0")

    # Ordenar: más barato primero
    valid_items.sort(key=lambda x: (x["mejor_precio"] if x["mejor_precio"] > 0 else Decimal("999999999999")))

    max_ahorro_gs = Decimal("0")
    max_ahorro_pct = Decimal("0")
    if best_supplier and costo_referencia > 0 and best_supplier["mejor_precio"] < costo_referencia:
        max_ahorro_gs = costo_referencia - best_supplier["mejor_precio"]
        max_ahorro_pct = ((max_ahorro_gs / costo_referencia) * 100).quantize(Decimal("0.1"))

    return {
        "product_id": pid,
        "nombre": prod.nombre,
        "sku": prod.sku,
        "codigo_barra": prod.codigo_barra,
        "costo_unitario_actual": prod.costo_unitario or Decimal("0"),
        "ultimo_costo": prod.ultimo_costo or Decimal("0"),
        "habitual_supplier_id": habitual_sup_id,
        "habitual_supplier_nombre": habitual_sup_nombre,
        "mejor_precio": min_price,
        "mejor_supplier_id": best_supplier["supplier_id"] if best_supplier else None,
        "mejor_supplier_nombre": best_supplier["razon_social"] if best_supplier else None,
        "ahorro_maximo_gs": max_ahorro_gs,
        "ahorro_maximo_pct": max_ahorro_pct,
        "proveedores": valid_items,
    }



async def get_supplier_performance(db: AsyncSession, supplier_id: str) -> dict:
    supplier = await get_supplier(db, supplier_id)
    if not supplier:
        return {"error": "Proveedor no encontrado"}

    evals_result = await db.execute(
        select(SupplierEvaluation)
        .where(SupplierEvaluation.supplier_id == uuid.UUID(supplier_id))
        .order_by(SupplierEvaluation.fecha.desc())
    )
    evaluations = list(evals_result.scalars().all())

    orders_result = await db.execute(
        select(PurchaseOrder).where(PurchaseOrder.supplier_id == uuid.UUID(supplier_id))
    )
    orders = list(orders_result.scalars().all())

    total_orders = len(orders)
    total_spent = sum(int(o.total or 0) for o in orders)
    completed = sum(1 for o in orders if o.estado in ("completado", "recibido"))
    on_time = sum(1 for o in orders if o.fecha_envio and o.fecha_entrega_estimada and o.fecha_envio.date() <= o.fecha_entrega_estimada)

    if evaluations:
        avg_quality = sum(float(e.puntaje_calidad or 0) for e in evaluations) / len(evaluations)
        avg_delivery = sum(float(e.puntaje_entrega or 0) for e in evaluations) / len(evaluations)
        avg_price = sum(float(e.puntaje_precio or 0) for e in evaluations) / len(evaluations)
        avg_attention = sum(float(e.puntaje_atencion or 0) for e in evaluations) / len(evaluations)
        overall = sum(float(e.puntaje_total or 0) for e in evaluations) / len(evaluations)
        last_eval = evaluations[0].fecha
    else:
        avg_quality = avg_delivery = avg_price = avg_attention = overall = 0
        last_eval = None

    on_time_rate = Decimal(str(round(on_time / completed * 100, 1))) if completed > 0 else None

    return {
        "supplier_id": supplier_id,
        "razon_social": supplier.razon_social,
        "total_orders": total_orders,
        "total_spent": Decimal(str(total_spent)),
        "on_time_rate": on_time_rate,
        "avg_quality_score": Decimal(str(round(avg_quality, 1))) if evaluations else None,
        "avg_delivery_score": Decimal(str(round(avg_delivery, 1))) if evaluations else None,
        "avg_price_score": Decimal(str(round(avg_price, 1))) if evaluations else None,
        "avg_attention_score": Decimal(str(round(avg_attention, 1))) if evaluations else None,
        "overall_rating": Decimal(str(round(overall, 1))) if evaluations else None,
        "last_evaluation_date": last_eval,
    }


# ── Supplier Contracts ────────────────────────────────────────────────────────

async def create_supplier_contract(db: AsyncSession, data: ContractCreate) -> SupplierContract:
    numero = await generate_contract_number(db)

    contract = SupplierContract(
        company_id=data.company_id,
        supplier_id=data.supplier_id,
        numero=numero,
        nombre=data.nombre,
        fecha_inicio=data.fecha_inicio,
        fecha_fin=data.fecha_fin,
        moneda=data.moneda,
        tipo_cambio_fijo=data.tipo_cambio_fijo,
        condiciones_pago=data.condiciones_pago,
        plazo_entrega_dias=data.plazo_entrega_dias,
        monto_minimo_mensual=data.monto_minimo_mensual,
        monto_maximo_mensual=data.monto_maximo_mensual,
        observaciones=data.observaciones,
        user_id=data.user_id,
    )
    db.add(contract)
    await db.flush()

    for item_data in data.items:
        item = SupplierContractItem(
            contract_id=contract.id,
            product_id=item_data.product_id,
            variant_id=item_data.variant_id,
            precio_acordado=item_data.precio_acordado,
            moneda=item_data.moneda,
            cantidad_minima=item_data.cantidad_minima,
            descuento_pct=item_data.descuento_pct,
        )
        db.add(item)

    await db.flush()
    await db.refresh(contract)
    return contract


async def list_supplier_contracts(db: AsyncSession, company_id: str) -> list[SupplierContract]:
    result = await db.execute(
        select(SupplierContract)
        .where(SupplierContract.company_id == uuid.UUID(company_id))
        .order_by(SupplierContract.created_at.desc())
    )
    return list(result.scalars().all())


async def get_supplier_contract(db: AsyncSession, contract_id: str) -> SupplierContract | None:
    result = await db.execute(select(SupplierContract).where(SupplierContract.id == uuid.UUID(contract_id)))
    contract = result.scalar_one_or_none()
    if contract:
        items_result = await db.execute(
            select(SupplierContractItem).where(SupplierContractItem.contract_id == contract.id)
        )
        contract.items = list(items_result.scalars().all())
    return contract


async def update_supplier_contract(db: AsyncSession, contract_id: str, data: ContractUpdate) -> SupplierContract | None:
    contract = await get_supplier_contract(db, contract_id)
    if not contract:
        return None

    update_fields = data.model_dump(exclude_unset=True, exclude={"items"})
    for key, value in update_fields.items():
        setattr(contract, key, value)

    if data.items is not None:
        existing = await db.execute(
            select(SupplierContractItem).where(SupplierContractItem.contract_id == contract.id)
        )
        for item in existing.scalars().all():
            await db.delete(item)

        for item_data in data.items:
            item = SupplierContractItem(
                contract_id=contract.id,
                product_id=item_data.product_id,
                variant_id=item_data.variant_id,
                precio_acordado=item_data.precio_acordado,
                moneda=item_data.moneda,
                cantidad_minima=item_data.cantidad_minima,
                descuento_pct=item_data.descuento_pct,
            )
            db.add(item)

    await db.flush()
    await db.refresh(contract)
    return contract


# ── Purchase Budgets ──────────────────────────────────────────────────────────

async def create_budget(db: AsyncSession, data: BudgetCreate) -> PurchaseBudget:
    budget = PurchaseBudget(
        company_id=data.company_id,
        nombre=data.nombre,
        anio=data.anio,
        mes=data.mes,
        tipo=data.tipo,
        moneda=data.moneda,
        monto_presupuestado=data.monto_presupuestado,
        monto_ejecutado=Decimal("0"),
        monto_disponible=data.monto_presupuestado,
        categoria_id=data.categoria_id,
        departamento=data.departamento,
        observaciones=data.observaciones,
        user_id=data.user_id,
    )
    db.add(budget)
    await db.flush()
    await db.refresh(budget)
    return budget


async def list_budgets(db: AsyncSession, company_id: str, anio: int | None = None) -> list[PurchaseBudget]:
    query = select(PurchaseBudget).where(PurchaseBudget.company_id == uuid.UUID(company_id))
    if anio:
        query = query.where(PurchaseBudget.anio == anio)
    query = query.order_by(PurchaseBudget.anio.desc(), PurchaseBudget.mes.asc().nullsfirst())
    result = await db.execute(query)
    return list(result.scalars().all())


async def get_budget(db: AsyncSession, budget_id: str) -> PurchaseBudget | None:
    result = await db.execute(select(PurchaseBudget).where(PurchaseBudget.id == uuid.UUID(budget_id)))
    return result.scalar_one_or_none()


async def update_budget(db: AsyncSession, budget_id: str, data: BudgetUpdate) -> PurchaseBudget | None:
    budget = await get_budget(db, budget_id)
    if not budget:
        return None
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(budget, key, value)
    budget.monto_disponible = budget.monto_presupuestado - (budget.monto_ejecutado or Decimal("0"))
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


async def get_budget_consumption(db: AsyncSession, company_id: str, anio: int | None = None) -> list[dict]:
    query = select(PurchaseBudget).where(PurchaseBudget.company_id == uuid.UUID(company_id))
    if anio:
        query = query.where(PurchaseBudget.anio == anio)
    query = query.where(PurchaseBudget.activo == True)
    result = await db.execute(query)
    budgets = list(result.scalars().all())

    return [
        {
            "budget_id": b.id,
            "nombre": b.nombre,
            "anio": b.anio,
            "mes": b.mes,
            "monto_presupuestado": b.monto_presupuestado,
            "monto_ejecutado": b.monto_ejecutado or Decimal("0"),
            "monto_disponible": b.monto_disponible or (b.monto_presupuestado - (b.monto_ejecutado or Decimal("0"))),
            "porcentaje_ejecutado": (b.monto_ejecutado / b.monto_presupuestado * Decimal("100")).quantize(Decimal("0.1"))
            if b.monto_presupuestado > 0 else Decimal("0"),
        }
        for b in budgets
    ]


async def update_budget_consumption(db: AsyncSession, company_id: str) -> None:
    """Recalcula monto_ejecutado real desde purchase_orders para cada presupuesto activo.

    Solo se recalculan los presupuestos SIN categoria_id ni departamento: una OC hoy no
    tiene forma de atribuirse a una categoria o departamento especifico (no hay ese dato
    en purchase_orders/items), asi que esos presupuestos segmentados quedan para carga
    manual en vez de pisarlos con el gasto total de la empresa (lo que antes hacia este
    UPDATE, incorrectamente, ademas de solo cubrir presupuestos mensuales exactos).
    """
    result = await db.execute(
        select(PurchaseBudget).where(
            PurchaseBudget.company_id == uuid.UUID(company_id),
            PurchaseBudget.activo == True,
            PurchaseBudget.categoria_id.is_(None),
            PurchaseBudget.departamento.is_(None),
        )
    )
    budgets = list(result.scalars().all())
    if not budgets:
        return

    for budget in budgets:
        if budget.mes:
            spend_result = await db.execute(
                text("""
                    SELECT COALESCE(SUM(total), 0) FROM purchase_orders
                    WHERE company_id = :cid AND estado IN ('confirmado', 'enviado', 'parcial', 'completado')
                      AND EXTRACT(YEAR FROM fecha) = :year AND EXTRACT(MONTH FROM fecha) = :month
                """),
                {"cid": company_id, "year": budget.anio, "month": budget.mes},
            )
        else:
            spend_result = await db.execute(
                text("""
                    SELECT COALESCE(SUM(total), 0) FROM purchase_orders
                    WHERE company_id = :cid AND estado IN ('confirmado', 'enviado', 'parcial', 'completado')
                      AND EXTRACT(YEAR FROM fecha) = :year
                """),
                {"cid": company_id, "year": budget.anio},
            )
        spend = Decimal(str(spend_result.scalar() or 0))
        budget.monto_ejecutado = spend
        budget.monto_disponible = budget.monto_presupuestado - spend

    await db.flush()
    await db.flush()


# ── Reports ───────────────────────────────────────────────────────────────────

async def get_spend_by_supplier(db: AsyncSession, company_id: str) -> list[dict]:
    result = await db.execute(
        text("""
            SELECT
                po.supplier_id,
                s.razon_social,
                COUNT(po.id) as cantidad_ordenes,
                COALESCE(SUM(po.total), 0) as total_gastado,
                po.moneda
            FROM purchase_orders po
            JOIN suppliers s ON s.id = po.supplier_id
            WHERE po.company_id = :cid
              AND po.estado IN ('confirmado', 'enviado', 'parcial', 'completado')
            GROUP BY po.supplier_id, s.razon_social, po.moneda
            ORDER BY total_gastado DESC
        """),
        {"cid": company_id},
    )
    rows = result.fetchall()
    return [
        {
            "supplier_id": str(r[0]),
            "razon_social": r[1],
            "cantidad_ordenes": r[2],
            "total_gastado": Decimal(str(r[3])),
            "moneda": r[4],
        }
        for r in rows
    ]


async def get_spend_by_category(db: AsyncSession, company_id: str) -> list[dict]:
    result = await db.execute(
        text("""
            SELECT
                p.categoria_id,
                COALESCE(pc.nombre, 'Sin categoría') as categoria_nombre,
                COUNT(DISTINCT poi.product_id) as cantidad_productos,
                COALESCE(SUM(poi.total), 0) as total_gastado
            FROM purchase_order_items poi
            JOIN purchase_orders po ON po.id = poi.purchase_order_id
            JOIN products p ON p.id = poi.product_id
            LEFT JOIN product_categories pc ON pc.id = p.categoria_id
            WHERE po.company_id = :cid
              AND po.estado IN ('confirmado', 'enviado', 'parcial', 'completado')
            GROUP BY p.categoria_id, pc.nombre
            ORDER BY total_gastado DESC
        """),
        {"cid": company_id},
    )
    rows = result.fetchall()
    return [
        {
            "category_id": str(r[0]) if r[0] else None,
            "categoria_nombre": r[1],
            "cantidad_productos": r[2],
            "total_gastado": Decimal(str(r[3])),
        }
        for r in rows
    ]


async def get_price_variance(db: AsyncSession, company_id: str) -> list[dict]:
    # MAX(po.id)/MAX(po.fecha) sobre columnas no numericas dentro del mismo GROUP BY no
    # funciona en Postgres para UUID (MAX(uuid) no existe) -- se resuelve el "ultimo
    # proveedor/fecha" por producto con una CTE aparte (DISTINCT ON por fecha), en vez
    # de un aggregate invalido dentro de una subquery correlacionada.
    result = await db.execute(
        text("""
            WITH product_stats AS (
                SELECT
                    poi.product_id,
                    p.nombre,
                    AVG(poi.precio_unitario) as avg_price,
                    MIN(poi.precio_unitario) as min_price,
                    MAX(poi.precio_unitario) as max_price
                FROM purchase_order_items poi
                JOIN purchase_orders po ON po.id = poi.purchase_order_id
                JOIN products p ON p.id = poi.product_id
                WHERE po.company_id = :cid
                  AND po.estado IN ('confirmado', 'enviado', 'parcial', 'completado')
                GROUP BY poi.product_id, p.nombre
                HAVING COUNT(poi.id) > 1
            ),
            last_purchase AS (
                SELECT DISTINCT ON (poi.product_id)
                    poi.product_id, po.fecha as last_purchase_date, s.razon_social as last_supplier
                FROM purchase_order_items poi
                JOIN purchase_orders po ON po.id = poi.purchase_order_id
                JOIN suppliers s ON s.id = po.supplier_id
                WHERE po.company_id = :cid
                  AND po.estado IN ('confirmado', 'enviado', 'parcial', 'completado')
                ORDER BY poi.product_id, po.fecha DESC
            )
            SELECT ps.product_id, ps.nombre, ps.avg_price, ps.min_price, ps.max_price,
                   lp.last_purchase_date, lp.last_supplier
            FROM product_stats ps
            LEFT JOIN last_purchase lp ON lp.product_id = ps.product_id
            ORDER BY (ps.max_price - ps.min_price) DESC
        """),
        {"cid": company_id},
    )
    rows = result.fetchall()
    return [
        {
            "product_id": str(r[0]),
            "nombre": r[1],
            "average_price": Decimal(str(round(r[2], 0))) if r[2] else Decimal("0"),
            "min_price": Decimal(str(r[3])) if r[3] else Decimal("0"),
            "max_price": Decimal(str(r[4])) if r[4] else Decimal("0"),
            "variance_pct": Decimal(str(round((r[4] - r[3]) / r[3] * 100, 1))) if r[3] and r[3] > 0 else Decimal("0"),
            "last_purchase_date": r[5],
            "last_supplier": r[6],
        }
        for r in rows
    ]


async def get_purchase_kpis(db: AsyncSession, company_id: str) -> dict:
    result = await db.execute(
        text("""
            SELECT
                COUNT(po.id) as total_pos,
                COALESCE(SUM(po.total), 0) as total_gastado,
                COALESCE(SUM(po.iva_10 + po.iva_5), 0) as total_iva,
                COALESCE(AVG(po.total), 0) as prom_pedido,
                COUNT(DISTINCT po.supplier_id) as proveedores_activos
            FROM purchase_orders po
            WHERE po.company_id = :cid
              AND po.estado IN ('confirmado', 'enviado', 'parcial', 'completado')
        """),
        {"cid": company_id},
    )
    row = result.fetchone()

    pending = await db.execute(
        text("""
            SELECT COUNT(*) FROM purchase_orders
            WHERE company_id = :cid AND estado IN ('borrador', 'confirmado', 'enviado')
        """),
        {"cid": company_id},
    )
    pending_count = pending.scalar() or 0

    delayed = await db.execute(
        text("""
            SELECT COUNT(*) FROM purchase_orders
            WHERE company_id = :cid
              AND estado IN ('confirmado', 'enviado', 'parcial')
              AND fecha_entrega_estimada < CURRENT_DATE
        """),
        {"cid": company_id},
    )
    delayed_count = delayed.scalar() or 0

    ahorro = await db.execute(
        text("""
            SELECT COALESCE(SUM(po.descuento_total), 0)
            FROM purchase_orders po
            WHERE po.company_id = :cid AND po.estado IN ('confirmado', 'enviado', 'parcial', 'completado')
        """),
        {"cid": company_id},
    )
    ahorro_total = ahorro.scalar() or 0

    cumplimiento = await db.execute(
        text("""
            SELECT
                CASE WHEN COUNT(*) > 0
                    THEN SUM(CASE WHEN po.estado = 'completado' THEN 1 ELSE 0 END)::decimal / COUNT(*) * 100
                    ELSE 0
                END
            FROM purchase_orders po
            WHERE po.company_id = :cid
        """),
        {"cid": company_id},
    )
    cumplimiento_rate = cumplimiento.scalar() or 0

    return {
        "total_pos": row[0],
        "total_gastado": Decimal(str(row[1])),
        "total_iva": Decimal(str(row[2])),
        "prom_pedido": Decimal(str(round(row[3], 0))),
        "proveedores_activos": row[4],
        "ordenes_pendientes": pending_count,
        "ordenes_atrasadas": delayed_count,
        "ahorro_estimado": Decimal(str(ahorro_total)),
        "cumplimiento_rate": Decimal(str(round(cumplimiento_rate, 1))),
    }


# ── RFQ / Cotizacion comparativa ────────────────────────────────────────────────

async def generate_rfq_number(db: AsyncSession) -> str:
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    result = await db.execute(select(PurchaseRfq).order_by(PurchaseRfq.created_at.desc()).limit(1))
    last = result.scalar_one_or_none()
    seq = int(last.numero.split("-")[-1]) + 1 if last else 1
    return f"RFQ-{date_part}-{seq:06d}"


async def _attach_rfq_response_suppliers(db: AsyncSession, responses: list) -> None:
    ids = {r.supplier_id for r in responses if getattr(r, "supplier_id", None)}
    if not ids:
        for r in responses:
            r.supplier = None
        return
    result = await db.execute(select(Supplier).where(Supplier.id.in_(ids)))
    by_id = {s.id: s for s in result.scalars().all()}
    for r in responses:
        r.supplier = by_id.get(r.supplier_id)


def _compute_rfq_response_totals(rfq: PurchaseRfq) -> None:
    qty_by_product = {str(i.product_id): i.cantidad_solicitada for i in rfq.items}
    for resp in rfq.responses:
        total = Decimal("0")
        for item in resp.items:
            qty = qty_by_product.get(str(item.product_id), Decimal("0"))
            total += item.precio_unitario * qty
        resp.total_cotizado = total if resp.items else None


async def get_rfq(db: AsyncSession, rfq_id: str) -> PurchaseRfq | None:
    result = await db.execute(
        select(PurchaseRfq)
        .options(
            selectinload(PurchaseRfq.items),
            selectinload(PurchaseRfq.responses).selectinload(PurchaseRfqResponse.items),
        )
        .where(PurchaseRfq.id == uuid.UUID(rfq_id))
    )
    rfq = result.scalar_one_or_none()
    if rfq:
        await _attach_rfq_response_suppliers(db, rfq.responses)
        _compute_rfq_response_totals(rfq)
    return rfq


async def list_rfqs(db: AsyncSession, company_id: str, estado: str | None = None) -> list[PurchaseRfq]:
    query = select(PurchaseRfq).where(PurchaseRfq.company_id == uuid.UUID(company_id))
    if estado:
        query = query.where(PurchaseRfq.estado == estado)
    query = query.order_by(PurchaseRfq.fecha.desc())
    result = await db.execute(query)
    return list(result.scalars().all())


async def create_rfq(db: AsyncSession, data: RfqCreate) -> PurchaseRfq | None:
    items_input = data.items
    if not items_input:
        if not data.requisition_id:
            return None
        req = await get_requisition(db, str(data.requisition_id))
        if not req or not req.items:
            return None
        items_input = [
            {
                "product_id": i.product_id, "variant_id": i.variant_id, "descripcion": i.descripcion,
                "cantidad_solicitada": i.cantidad_aprobada or i.cantidad_solicitada,
            }
            for i in req.items
        ]
    else:
        items_input = [i.model_dump() for i in items_input]

    if not items_input or len(data.supplier_ids) < 2:
        return None

    numero = await generate_rfq_number(db)
    rfq = PurchaseRfq(
        company_id=data.company_id,
        requisition_id=data.requisition_id,
        numero=numero,
        fecha_limite=data.fecha_limite,
        estado="enviada",
        motivo=data.motivo,
        observaciones=data.observaciones,
        user_id=data.user_id,
    )
    db.add(rfq)
    await db.flush()

    for item_data in items_input:
        db.add(PurchaseRfqItem(
            rfq_id=rfq.id,
            product_id=item_data["product_id"],
            variant_id=item_data.get("variant_id"),
            descripcion=item_data.get("descripcion"),
            cantidad_solicitada=item_data["cantidad_solicitada"],
        ))

    for sid in data.supplier_ids:
        db.add(PurchaseRfqResponse(rfq_id=rfq.id, supplier_id=sid, estado="invitada"))

    await db.flush()
    return await get_rfq(db, str(rfq.id))


async def submit_rfq_response(db: AsyncSession, rfq_id: str, supplier_id: str, data: RfqResponseSubmit) -> PurchaseRfq | None:
    rfq = await get_rfq(db, rfq_id)
    if not rfq or rfq.estado not in ("enviada", "evaluando"):
        return None

    resp = next((r for r in rfq.responses if str(r.supplier_id) == supplier_id), None)
    if not resp:
        return None

    item_by_product = {str(i.product_id): i for i in rfq.items}

    existing_items = await db.execute(select(PurchaseRfqResponseItem).where(PurchaseRfqResponseItem.response_id == resp.id))
    for existing in existing_items.scalars().all():
        await db.delete(existing)
    await db.flush()

    for item_data in data.items:
        rfq_item = item_by_product.get(str(item_data.product_id))
        if not rfq_item:
            continue
        db.add(PurchaseRfqResponseItem(
            response_id=resp.id,
            rfq_item_id=rfq_item.id,
            product_id=item_data.product_id,
            precio_unitario=item_data.precio_unitario,
            plazo_entrega_dias=item_data.plazo_entrega_dias,
        ))

    resp.estado = "respondida"
    resp.fecha_respuesta = datetime.now(timezone.utc)
    resp.plazo_entrega_dias = data.plazo_entrega_dias
    resp.observaciones = data.observaciones

    if rfq.estado == "enviada":
        rfq.estado = "evaluando"

    await db.flush()
    # Sin esto, el re-fetch de abajo reutiliza las colecciones .items ya cargadas
    # en memoria por el get_rfq() del principio de esta funcion (todavia vacias en
    # ese momento) en vez de traer los response_items recien insertados.
    db.expire_all()
    return await get_rfq(db, rfq_id)


async def award_rfq(db: AsyncSession, rfq_id: str, supplier_id: str,
                    user_id: str | None = None, user_name: str | None = None) -> PurchaseOrder | None:
    rfq = await get_rfq(db, rfq_id)
    if not rfq or rfq.estado not in ("evaluando", "enviada"):
        return None

    winner = next((r for r in rfq.responses if str(r.supplier_id) == supplier_id and r.estado == "respondida"), None)
    if not winner or not winner.items:
        return None

    from api.src.products.models import Product
    product_ids = [i.product_id for i in winner.items]
    products_result = await db.execute(select(Product).where(Product.id.in_(product_ids)))
    products = {str(p.id): p for p in products_result.scalars().all()}

    qty_by_product = {str(i.product_id): i.cantidad_solicitada for i in rfq.items}

    numero = await generate_po_number(db)
    subtotal = iva_10 = iva_5 = Decimal("0")

    order = PurchaseOrder(
        company_id=rfq.company_id,
        supplier_id=uuid.UUID(supplier_id),
        numero=numero,
        estado="borrador",
        moneda="PYG",
        tipo_cambio=Decimal("1"),
        subtotal=Decimal("0"),
        total=Decimal("0"),
        observaciones=f"Generado desde cotización {rfq.numero}",
        user_id=uuid.UUID(user_id) if user_id else None,
        created_by_name=user_name,
        fecha_entrega_estimada=(date.today() + timedelta(days=winner.plazo_entrega_dias)) if winner.plazo_entrega_dias else None,
    )
    db.add(order)
    await db.flush()

    for resp_item in winner.items:
        prod = products.get(str(resp_item.product_id))
        cantidad = qty_by_product.get(str(resp_item.product_id), Decimal("0"))
        iva_tasa = Decimal(str(prod.iva_tasa)) if prod and prod.iva_tasa else Decimal("10")
        taxes = calculate_taxes(resp_item.precio_unitario, cantidad, Decimal("0"), iva_tasa)
        if iva_tasa == Decimal("10"):
            iva_10 += taxes["iva_monto"]
        elif iva_tasa == Decimal("5"):
            iva_5 += taxes["iva_monto"]
        subtotal += taxes["subtotal_bruto"]

        item = PurchaseOrderItem(
            purchase_order_id=order.id,
            product_id=resp_item.product_id,
            cantidad=cantidad,
            precio_unitario=resp_item.precio_unitario,
            descuento_pct=Decimal("0"),
            iva_tasa=iva_tasa,
            total=taxes["total"],
            fecha_entrega_esperada=(date.today() + timedelta(days=resp_item.plazo_entrega_dias)) if resp_item.plazo_entrega_dias else None,
        )
        db.add(item)

    order.subtotal = subtotal.quantize(Decimal("1"))
    order.descuento_total = Decimal("0")
    order.iva_10 = iva_10
    order.iva_5 = iva_5
    order.total = (subtotal + iva_10 + iva_5).quantize(Decimal("1"))

    for r in rfq.responses:
        r.estado = "ganadora" if str(r.supplier_id) == supplier_id else "descartada"

    rfq.estado = "adjudicada"
    rfq.ganador_supplier_id = uuid.UUID(supplier_id)
    rfq.purchase_order_id = order.id

    await add_po_history(db, str(order.id), "borrador", "borrador", user_id, user_name,
                         f"Generado desde cotización {rfq.numero}")

    await db.flush()
    await db.refresh(order)
    await _attach_suppliers(db, [order])
    return order


# ── Smart Replenishment & Demand Forecast (AI) ────────────────────────────────

async def calculate_smart_replenishment_preview(
    db: AsyncSession,
    company_id: str,
    supplier_id: str | None = None,
    categoria_id: str | None = None,
    dias_cobertura: int = 30,
    lead_time_dias: int = 3,
    dias_historial_ventas: int = 30,
    factor_fin_semana: bool = False,
    factor_fin_mes: bool = False,
    factor_clima: str = "normal",
    factor_evento: str = "normal",
    solo_quiebre_o_bajo: bool = False,
    search: str | None = None,
    limit: int | None = 20000,
) -> dict:
    cid = company_id
    dias_hist = max(dias_historial_ventas, 7)
    
    # Etiquetas de los 4 meses anteriores en español (cronológico: M-4, M-3, M-2, M-1)
    month_names_es = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Set", "Oct", "Nov", "Dic"]
    today = date.today()
    cur_year = today.year
    cur_month = today.month
    
    mes_actual_label = month_names_es[cur_month - 1]
    meses_labels = []
    for i in [4, 3, 2, 1]:
        m = cur_month - i
        y = cur_year
        while m <= 0:
            m += 12
            y -= 1
        meses_labels.append(month_names_es[m - 1])
    
    where_clauses = ["p.company_id = :cid", "p.nombre NOT LIKE 'Producto legacy #%'"]
    params: dict = {"cid": cid, "days": dias_hist}
    limit_clause = ""
    if limit and limit > 0:
        params["limit"] = limit
        limit_clause = "LIMIT :limit"
    
    if supplier_id:
        params["supplier_id"] = supplier_id
        where_clauses.append("COALESCE(p.supplier_id, last_sup.last_sup_id) = :supplier_id")
        
    if categoria_id:
        params["cat_id"] = categoria_id
        where_clauses.append("p.categoria_id = :cat_id")
        
    if search and search.strip():
        params["search"] = f"%{search.strip()}%"
        where_clauses.append("(p.nombre ILIKE :search OR p.sku ILIKE :search OR p.codigo_barra ILIKE :search)")

    sql = f"""
        WITH all_purchases AS (
            SELECT 
                pri.product_id,
                pr.supplier_id,
                pr.fecha as fecha
            FROM purchase_receipt_items pri
            JOIN purchase_receipts pr ON pr.id = pri.receipt_id
            WHERE pr.company_id = :cid
              AND pr.estado != 'cancelado' 
              AND pr.supplier_id IS NOT NULL

            UNION ALL

            SELECT 
                poi.product_id,
                po.supplier_id,
                po.fecha as fecha
            FROM purchase_order_items poi
            JOIN purchase_orders po ON po.id = poi.purchase_order_id
            WHERE po.company_id = :cid
              AND po.estado != 'cancelado' 
              AND po.supplier_id IS NOT NULL

            UNION ALL

            SELECT 
                sii.product_id,
                si.supplier_id,
                COALESCE(si.fecha_emision::timestamptz, si.created_at) as fecha
            FROM supplier_invoice_items sii
            JOIN supplier_invoices si ON si.id = sii.invoice_id
            WHERE si.company_id = :cid
              AND si.supplier_id IS NOT NULL 
              AND sii.product_id IS NOT NULL
        ),
        last_sup_cte AS (
            SELECT DISTINCT ON (ap.product_id)
                ap.product_id,
                ap.supplier_id as last_sup_id,
                sup.razon_social as last_sup_name,
                ap.fecha as last_purchase_date
            FROM all_purchases ap
            JOIN suppliers sup ON sup.id = ap.supplier_id
            ORDER BY ap.product_id, ap.fecha DESC NULLS LAST
        )
        SELECT 
            p.id,
            p.nombre,
            p.sku,
            p.codigo_barra,
            p.unidad_medida,
            COALESCE(p.costo_promedio, 0) as costo_promedio,
            COALESCE(p.ultimo_costo, 0) as ultimo_costo,
            COALESCE(p.ultimo_costo, p.costo_promedio, 0) as costo_estimado,
            COALESCE(p.iva_tasa, 10) as iva_tasa,
            p.categoria_id,
            COALESCE(stk.total_stock, 0) as stock_actual,
            COALESCE(sales.total_vendido, 0) as total_vendido_periodo,
            COALESCE(po_transit.total_en_transito, 0) as stock_en_transito,
            COALESCE(sales_4m.v_mes_actual, 0) as v_mes_actual,
            COALESCE(sales_4m.v_m1, 0) as v_m1,
            COALESCE(sales_4m.v_m2, 0) as v_m2,
            COALESCE(sales_4m.v_m3, 0) as v_m3,
            COALESCE(sales_4m.v_m4, 0) as v_m4,
            COALESCE(sales_4m.v_promo_qty, 0) as v_promo_qty,
            COALESCE(promo_flag.en_promo_activa, false) as en_promo_flag,
            COALESCE(p.supplier_id, last_sup.last_sup_id) as proveedor_oficial_id,
            COALESCE(p_sup.razon_social, last_sup.last_sup_name, 'Sin Proveedor') as proveedor_oficial_nombre,
            COALESCE(p.precio_venta, 0) as precio_venta,
            sp_may.may_precio as precio_mayorista,
            sp_may.may_min_qty as precio_mayorista_min_qty,
            last_sup.last_sup_id as ultimo_proveedor_id,
            last_sup.last_sup_name as ultimo_proveedor_nombre,
            COALESCE(p.activo, true) as activo,
            cat.nombre as categoria_nombre
        FROM products p
        LEFT JOIN suppliers p_sup ON p_sup.id = p.supplier_id
        LEFT JOIN product_categories cat ON cat.id = p.categoria_id
        LEFT JOIN last_sup_cte last_sup ON last_sup.product_id = p.id
        LEFT JOIN (
            SELECT DISTINCT ON (product_id)
                product_id,
                min_qty as may_min_qty,
                precio_unitario as may_precio
            FROM sp_tiered_prices
            WHERE activo = true
            ORDER BY product_id, min_qty ASC
        ) sp_may ON sp_may.product_id = p.id
        LEFT JOIN (
            SELECT product_id, SUM(cantidad) as total_stock
            FROM stock
            GROUP BY product_id
        ) stk ON stk.product_id = p.id
        LEFT JOIN (
            SELECT si.product_id, SUM(si.cantidad) as total_vendido
            FROM sale_items si
            JOIN sales s ON s.id = si.sale_id
            WHERE s.company_id = :cid
              AND s.estado = 'confirmado'
              AND s.fecha >= NOW() - make_interval(days => :days)
            GROUP BY si.product_id
        ) sales ON sales.product_id = p.id
        LEFT JOIN (
            SELECT 
                si.product_id,
                SUM(CASE WHEN s.fecha >= DATE_TRUNC('month', NOW()) THEN si.cantidad ELSE 0 END) as v_mes_actual,
                SUM(CASE WHEN s.fecha >= DATE_TRUNC('month', NOW() - INTERVAL '1 month') AND s.fecha < DATE_TRUNC('month', NOW()) THEN si.cantidad ELSE 0 END) as v_m1,
                SUM(CASE WHEN s.fecha >= DATE_TRUNC('month', NOW() - INTERVAL '2 month') AND s.fecha < DATE_TRUNC('month', NOW() - INTERVAL '1 month') THEN si.cantidad ELSE 0 END) as v_m2,
                SUM(CASE WHEN s.fecha >= DATE_TRUNC('month', NOW() - INTERVAL '3 month') AND s.fecha < DATE_TRUNC('month', NOW() - INTERVAL '2 month') THEN si.cantidad ELSE 0 END) as v_m3,
                SUM(CASE WHEN s.fecha >= DATE_TRUNC('month', NOW() - INTERVAL '4 month') AND s.fecha < DATE_TRUNC('month', NOW() - INTERVAL '3 month') THEN si.cantidad ELSE 0 END) as v_m4,
                SUM(CASE WHEN (COALESCE(si.descuento_monto, 0) > 0 OR COALESCE(si.descuento_pct, 0) > 0) AND s.fecha >= DATE_TRUNC('month', NOW() - INTERVAL '4 month') THEN si.cantidad ELSE 0 END) as v_promo_qty
            FROM sale_items si
            JOIN sales s ON s.id = si.sale_id
            WHERE s.company_id = :cid
              AND s.estado = 'confirmado'
              AND s.fecha >= DATE_TRUNC('month', NOW() - INTERVAL '4 month')
            GROUP BY si.product_id
        ) sales_4m ON sales_4m.product_id = p.id
        LEFT JOIN (
            SELECT DISTINCT unnest(pr.producto_ids)::uuid as product_id, true as en_promo_activa
            FROM promotions pr
            WHERE pr.company_id = :cid
              AND (pr.estado = 'activa' OR pr.activo = true)
              AND pr.producto_ids IS NOT NULL
              AND (pr.valido_hasta IS NULL OR pr.valido_hasta >= CURRENT_DATE - INTERVAL '120 days')
        ) promo_flag ON promo_flag.product_id = p.id
        LEFT JOIN (
            SELECT poi.product_id, SUM(poi.cantidad - COALESCE(poi.cantidad_recibida, 0)) as total_en_transito
            FROM purchase_order_items poi
            JOIN purchase_orders po ON po.id = poi.purchase_order_id
            WHERE po.company_id = :cid
              AND po.estado IN ('enviada', 'confirmada', 'parcial')
              AND po.fecha >= NOW() - make_interval(days => 60)
              AND poi.cantidad > COALESCE(poi.cantidad_recibida, 0)
            GROUP BY poi.product_id
        ) po_transit ON po_transit.product_id = p.id
        WHERE {" AND ".join(where_clauses)}
        ORDER BY COALESCE(sales.total_vendido, 0) DESC
        {limit_clause}
    """
    
    result = await db.execute(text(sql), params)
    rows = result.fetchall()
    
    items = []
    total_quiebres = 0
    total_bajos = 0
    total_sugeridos = 0
    monto_total_estimado = Decimal("0")
    
    for r in rows:
        pid = r[0]
        nombre = r[1]
        sku = r[2]
        cod_barra = r[3]
        unidad = r[4] or "UN"
        is_unitario = (unidad or "UN").upper() == "UN"
        costo_prom = Decimal(str(r[5]))
        costo_ult = Decimal(str(r[6]))
        costo_est = Decimal(str(r[7]))
        costo_unit = costo_ult if costo_ult > 0 else (costo_est if costo_est > 0 else costo_prom)
        iva_tasa = Decimal(str(r[8]))
        stock_actual = Decimal(str(r[10]))
        ventas_periodo = Decimal(str(r[11]))
        stock_en_transito = Decimal(str(r[12]))
        
        vm_actual = float(round(Decimal(str(r[13] or 0)), 0 if is_unitario else 2)) if r[13] else 0.0
        vm1 = float(round(Decimal(str(r[14] or 0)), 0 if is_unitario else 2)) if r[14] else 0.0
        vm2 = float(round(Decimal(str(r[15] or 0)), 0 if is_unitario else 2)) if r[15] else 0.0
        vm3 = float(round(Decimal(str(r[16] or 0)), 0 if is_unitario else 2)) if r[16] else 0.0
        vm4 = float(round(Decimal(str(r[17] or 0)), 0 if is_unitario else 2)) if r[17] else 0.0
        v_promo_qty = float(round(Decimal(str(r[18] or 0)), 0 if is_unitario else 2)) if r[18] else 0.0
        en_promo_flag = bool(r[19])
        proveedor_oficial_id = str(r[20]) if r[20] else None
        proveedor_oficial_nombre = str(r[21]) if r[21] else None
        precio_venta = float(r[22]) if len(r) > 22 and r[22] is not None else 0.0
        precio_mayorista = float(r[23]) if len(r) > 23 and r[23] is not None else None
        precio_mayorista_min_qty = int(r[24]) if len(r) > 24 and r[24] is not None else None
        ultimo_proveedor_id = str(r[25]) if len(r) > 25 and r[25] else None
        ultimo_proveedor_nombre = str(r[26]) if len(r) > 26 and r[26] else None
        activo = bool(r[27]) if len(r) > 27 and r[27] is not None else True
        categoria_nombre = str(r[28]) if len(r) > 28 and r[28] else None
        
        # Variación porcentual de costo (Último costo vs Costo promedio)
        if costo_prom > Decimal("0") and costo_ult > Decimal("0"):
            var_costo_pct = float(round(((costo_ult - costo_prom) / costo_prom) * Decimal("100"), 1))
        else:
            var_costo_pct = 0.0
            
        # Pulso de venta (Tendencia comparando mes reciente con promedio de meses previos)
        prom_prev = (vm2 + vm3 + vm4) / 3.0 if (vm2 + vm3 + vm4) > 0 else vm1
        if prom_prev > 0:
            ratio_pulso = vm1 / prom_prev
            if ratio_pulso >= 1.25:
                pulso_tendencia = "acelerando"
            elif ratio_pulso <= 0.75:
                pulso_tendencia = "desacelerando"
            else:
                pulso_tendencia = "estable"
        else:
            pulso_tendencia = "estable"

        # Demanda diaria base y ajuste por promociones que nublan el análisis
        explicaciones = []
        tiene_promo = en_promo_flag or v_promo_qty > 0
        promo_info = None
        total_4m = vm1 + vm2 + vm3 + vm4
        
        ventas_periodo_calc = ventas_periodo
        if tiene_promo:
            if v_promo_qty > 0 and total_4m > 0 and (v_promo_qty / total_4m) >= 0.15:
                promo_info = f"Promo detectada ({int(v_promo_qty)} un. en oferta). Demanda normalizada para evitar sobre-compra."
                exceso_estimado = Decimal(str(v_promo_qty * 0.35))
                ventas_periodo_calc = max(Decimal("0"), ventas_periodo - (exceso_estimado / Decimal("4.0")))
                explicaciones.append("Demanda normalizada por promociones pasadas")
            elif en_promo_flag:
                promo_info = "Producto con promoción activa o reciente en tienda."

        demanda_diaria_base = (ventas_periodo_calc / Decimal(str(dias_hist))).quantize(Decimal("0.01"))
        
        # Multiplicadores de contexto
        mult = Decimal("1.0")
        nombre_lower = nombre.lower()
        is_bebida_o_asado = any(w in nombre_lower for w in ["cerv", "coca", "pepsi", "fanta", "agua", "vino", "carne", "costilla", "vacio", "carbon", "snack"])
        is_canasta_o_limp = any(w in nombre_lower for w in ["arroz", "aceite", "harina", "azucar", "fideo", "leche", "lavandina", "jabon", "detergente", "papel"])
        is_frio_item = any(w in nombre_lower for w in ["cafe", "te ", "choco", "sopa", "fideo", "harina", "puchero", "guiso"])
        is_calor_item = any(w in nombre_lower for w in ["hielo", "agua", "cerv", "gaseosa", "jugo", "helado"])
        
        if factor_fin_semana:
            if is_bebida_o_asado:
                mult *= Decimal("1.40")
                explicaciones.append("+40% Fin de semana (alta rotación)")
            else:
                mult *= Decimal("1.15")
                explicaciones.append("+15% Fin de semana")
                
        if factor_fin_mes:
            if is_canasta_o_limp:
                mult *= Decimal("1.35")
                explicaciones.append("+35% Cobro de salarios / Canasta básica")
            else:
                mult *= Decimal("1.10")
                explicaciones.append("+10% Fin de mes")
                
        if factor_clima == "calor":
            if is_calor_item:
                mult *= Decimal("1.30")
                explicaciones.append("+30% Ola de calor (bebidas/refrigerados)")
        elif factor_clima == "frio":
            if is_frio_item:
                mult *= Decimal("1.35")
                explicaciones.append("+35% Frente frío (infusiones/calientes/harinas)")
        elif factor_clima == "lluvia":
            if any(w in nombre_lower for w in ["pan", "harina", "aceite"]):
                mult *= Decimal("1.25")
                explicaciones.append("+25% Lluvia (panificados)")
                
        if factor_evento == "feriado":
            if is_bebida_o_asado:
                mult *= Decimal("1.35")
                explicaciones.append("+35% Feriado / Reuniones")
        elif factor_evento == "semana_santa":
            if any(w in nombre_lower for w in ["pesc", "queso", "harina", "almidon", "choclo"]):
                mult *= Decimal("1.60")
                explicaciones.append("+60% Tradición Semana Santa")
        elif factor_evento == "fin_de_ano":
            if any(w in nombre_lower for w in ["sidra", "panet", "cerv", "carne", "turron"]):
                mult *= Decimal("1.50")
                explicaciones.append("+50% Fiestas de Fin de Año")

        demanda_ajustada = (demanda_diaria_base * mult).quantize(Decimal("0.01"))
        
        # Parámetros Estadísticos de Inventario
        lead_time_dec = Decimal(str(lead_time_dias))
        sigma_estimado = demanda_ajustada * Decimal("0.35")
        import math
        sqrt_lead = Decimal(str(round(math.sqrt(float(lead_time_dias)), 2)))
        stock_seguridad = max(
            Decimal("1.0") if demanda_ajustada > 0 else Decimal("0.0"),
            (Decimal("1.65") * sigma_estimado * sqrt_lead).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        )
        
        punto_reorden = ((demanda_ajustada * lead_time_dec) + stock_seguridad).quantize(Decimal("1"), rounding=ROUND_HALF_UP)

        # Días de stock restantes (autonomía basada en stock físico real no negativo)
        effective_stock = max(Decimal("0"), stock_actual)
        if demanda_ajustada > Decimal("0.001"):
            dias_restantes = (effective_stock / demanda_ajustada).quantize(Decimal("0.1"))
        else:
            dias_restantes = Decimal("999.0") if effective_stock > 0 else Decimal("0.0")
            
        dias_totales_objetivo = Decimal(str(dias_cobertura + lead_time_dias))
        target_stock = (demanda_ajustada * dias_totales_objetivo).quantize(Decimal("1"), rounding=ROUND_HALF_UP)

        if effective_stock <= 0 or effective_stock <= (demanda_ajustada * lead_time_dec) or effective_stock <= stock_seguridad:
            autonomia_estado = "critico"
            total_quiebres += 1
        elif effective_stock <= punto_reorden:
            autonomia_estado = "bajo"
            total_bajos += 1
        elif effective_stock <= target_stock:
            autonomia_estado = "optimo"
        else:
            autonomia_estado = "sobrestock"
            
        if solo_quiebre_o_bajo and autonomia_estado not in ("critico", "bajo"):
            continue
            
        # Cantidad sugerida: basada en stock físico real disponible para reposición
        # (no inflar el pedido sumando agujeros históricos de ventas sin recepción)
        deficit = max(Decimal("0"), target_stock - effective_stock)
        cantidad_sugerida = deficit.quantize(Decimal("1"), rounding=ROUND_HALF_UP) if is_unitario else deficit
        
        if cantidad_sugerida > Decimal("0"):
            total_sugeridos += 1
            
        subtotal_item = (cantidad_sugerida * costo_unit).quantize(Decimal("1"))
        monto_total_estimado += subtotal_item
        
        explicacion_texto = "; ".join(explicaciones) if explicaciones else f"Demanda calculada sobre ventas reales ({dias_hist}d) y ritmo de 4 meses."
        
        items.append({
            "product_id": pid,
            "nombre": nombre,
            "sku": sku,
            "codigo_barra": cod_barra,
            "unidad_medida": unidad,
            "categoria_id": str(r[9]) if r[9] else None,
            "categoria_nombre": categoria_nombre,
            "stock_actual": float(stock_actual.quantize(Decimal("1"), rounding=ROUND_HALF_UP)) if is_unitario else float(stock_actual),
            "stock_deficit": float(abs(stock_actual)) if stock_actual < Decimal("0") else 0.0,
            "stock_en_transito": float(stock_en_transito.quantize(Decimal("1"), rounding=ROUND_HALF_UP)) if is_unitario else float(stock_en_transito),
            "ventas_periodo": float(ventas_periodo.quantize(Decimal("1"), rounding=ROUND_HALF_UP)) if is_unitario else float(ventas_periodo),
            "ventas_mes_actual": vm_actual,
            "ventas_mes_1": vm1,
            "ventas_mes_2": vm2,
            "ventas_mes_3": vm3,
            "ventas_mes_4": vm4,
            "costo_promedio": int(round(float(costo_prom))),
            "ultimo_costo": int(round(float(costo_ult))),
            "precio_venta": int(round(float(precio_venta))),
            "precio_mayorista": int(round(float(precio_mayorista))) if precio_mayorista is not None else None,
            "precio_mayorista_min_qty": precio_mayorista_min_qty,
            "variacion_costo_pct": var_costo_pct,
            "pulso_tendencia": pulso_tendencia,
            "tiene_promocion_detectada": tiene_promo,
            "promocion_info": promo_info,
            "proveedor_oficial_id": proveedor_oficial_id,
            "proveedor_oficial_nombre": proveedor_oficial_nombre,
            "ultimo_proveedor_id": ultimo_proveedor_id or proveedor_oficial_id,
            "ultimo_proveedor_nombre": ultimo_proveedor_nombre or proveedor_oficial_nombre,
            "demanda_diaria_base": float(demanda_diaria_base),
            "multiplicador_estacional": float(mult),
            "demanda_diaria_ajustada": float(demanda_ajustada),
            "dias_stock_restantes": float(dias_restantes),
            "autonomia_estado": autonomia_estado,
            "stock_seguridad": float(stock_seguridad),
            "punto_reorden": float(punto_reorden),
            "target_stock": float(target_stock),
            "cantidad_sugerida": float(cantidad_sugerida),
            "costo_unitario_estimado": int(round(float(costo_unit))),
            "subtotal_estimado": int(round(float(subtotal_item))),
            "iva_tasa": float(iva_tasa or 10),
            "explicacion_ia": explicacion_texto,
            "generada_automaticamente": True,
            "activo": activo,
        })
        
    return {
        "total_evaluados": len(rows),
        "total_quiebres": total_quiebres,
        "total_bajos": total_bajos,
        "total_sugeridos": total_sugeridos,
        "monto_total_estimado": int(round(float(monto_total_estimado))),
        "meses_labels": meses_labels,
        "mes_actual_label": mes_actual_label,
        "items": items,
    }


async def create_po_from_replenishment(db: AsyncSession, data) -> PurchaseOrder:
    from api.src.purchases.schemas import POCreate
    po_create_data = POCreate(
        company_id=data.company_id,
        supplier_id=data.supplier_id,
        fecha_entrega_estimada=data.fecha_entrega_estimada,
        moneda=data.moneda,
        prioridad=data.prioridad,
        condiciones_pago=data.condiciones_pago,
        observaciones=data.observaciones or "Generado mediante Asistente de Sugerencia de Compra IA",
        user_id=data.user_id,
        created_by_name=data.user_name,
        items=data.items,
    )
    return await create_purchase_order(db, po_create_data)


async def create_multi_po_from_replenishment(db: AsyncSession, data) -> dict:
    from api.src.purchases.schemas import POCreate
    created_orders = []
    
    for grp in data.orders:
        if not grp.items:
            continue
            
        items_payload = [
            {
                "product_id": it.product_id,
                "variant_id": it.variant_id,
                "descripcion": it.descripcion or "Item sugerido",
                "cantidad": it.cantidad,
                "precio_unitario": it.precio_unitario,
                "descuento_pct": it.descuento_pct or 0,
                "iva_tasa": it.iva_tasa or 10,
            }
            for it in grp.items
            if it.cantidad > 0
        ]
        
        if not items_payload:
            continue
            
        po_create_data = POCreate(
            company_id=data.company_id,
            supplier_id=grp.supplier_id,
            fecha_entrega_estimada=grp.fecha_entrega_estimada,
            moneda=grp.moneda or "PYG",
            prioridad=grp.prioridad or "normal",
            condiciones_pago=grp.condiciones_pago,
            observaciones=grp.observaciones or "Generado mediante Emisión Múltiple por Proveedor (Asistente IA)",
            user_id=data.user_id,
            created_by_name=data.user_name,
            items=items_payload,
        )
        order = await create_purchase_order(db, po_create_data)
        created_orders.append(order)
        
    return {
        "total_created": len(created_orders),
        "orders": created_orders
    }



async def list_lost_demand(
    db: AsyncSession,
    company_id: str | None = None,
    estado: str | None = None,
):
    from .models import CustomerLostDemand
    stmt = select(CustomerLostDemand)
    if company_id:
        stmt = stmt.where(CustomerLostDemand.company_id == company_id)
    if estado:
        stmt = stmt.where(CustomerLostDemand.estado == estado)
    stmt = stmt.order_by(CustomerLostDemand.created_at.desc())
    res = await db.execute(stmt)
    return res.scalars().all()


async def create_lost_demand(
    db: AsyncSession,
    data,
):
    from .models import CustomerLostDemand
    item = CustomerLostDemand(
        company_id=data.company_id,
        producto_nombre=data.producto_nombre,
        categoria=data.categoria,
        marca=data.marca,
        notas=data.notas,
        cliente_nombre=data.cliente_nombre,
        cliente_contacto=data.cliente_contacto,
        customer_id=data.customer_id,
        urgencia=data.urgencia or "normal",
        cajero_id=data.cajero_id,
        cajero_nombre=data.cajero_nombre,
        caja_id=data.caja_id,
        estado="PENDIENTE",
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


async def update_lost_demand(
    db: AsyncSession,
    demand_id: str,
    data,
):
    from .models import CustomerLostDemand
    stmt = select(CustomerLostDemand).where(CustomerLostDemand.id == demand_id)
    res = await db.execute(stmt)
    item = res.scalar_one_or_none()
    if not item:
        return None
    if data.estado is not None:
        item.estado = data.estado
    if data.notas is not None:
        item.notas = data.notas
    if data.orden_compra_id is not None:
        item.orden_compra_id = data.orden_compra_id
    await db.commit()
    await db.refresh(item)
    return item


# ── Consignment Settlements (Scan-Based Trading / VMI) ────────────────────────

async def generate_consignment_settlement_number(db: AsyncSession) -> str:
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    result = await db.execute(
        select(ConsignmentSettlement).order_by(ConsignmentSettlement.created_at.desc()).limit(1)
    )
    last = result.scalar_one_or_none()
    seq = int(last.numero.split("-")[-1]) + 1 if last and last.numero and "-" in last.numero else 1
    return f"LIQ-{date_part}-{seq:06d}"


async def preview_consignment_settlement(
    db: AsyncSession,
    company_id: str,
    supplier_id: str,
    fecha_desde: date,
    fecha_hasta: date,
) -> dict:
    from api.src.products.models import Product
    from api.src.inventory.models import Stock
    from api.src.sales.models import Sale, SaleItem

    c_uuid = UUID(company_id)
    s_uuid = UUID(supplier_id)

    sup = await db.get(Supplier, s_uuid)
    if not sup:
        raise ValueError("Proveedor no encontrado")

    prods_stmt = (
        select(Product)
        .where(
            Product.company_id == c_uuid,
            Product.supplier_id == s_uuid,
            Product.activo == True,
        )
        .order_by(Product.nombre.asc())
    )
    prods_res = await db.execute(prods_stmt)
    products = prods_res.scalars().all()

    if not products:
        receipt_prods_subq = (
            select(PurchaseReceiptItem.product_id)
            .join(PurchaseReceipt, PurchaseReceipt.id == PurchaseReceiptItem.receipt_id)
            .where(
                PurchaseReceipt.company_id == c_uuid,
                PurchaseReceipt.supplier_id == s_uuid,
                PurchaseReceipt.tipo_recepcion == "consignacion_remision",
            )
            .distinct()
        )
        prods_res = await db.execute(select(Product).where(Product.id.in_(receipt_prods_subq)))
        products = prods_res.scalars().all()

    start_dt = datetime.combine(fecha_desde, datetime.min.time(), tzinfo=timezone.utc)
    end_dt = datetime.combine(fecha_hasta, datetime.max.time(), tzinfo=timezone.utc)

    items_preview = []
    tot_recibidas = Decimal("0")
    tot_vendidas = Decimal("0")
    tot_devueltas = Decimal("0")
    tot_liquidadas = Decimal("0")
    tot_costo = Decimal("0")
    tot_venta = Decimal("0")

    for prod in products:
        stk_res = await db.execute(
            select(Stock.cantidad).where(Stock.product_id == prod.id).limit(1)
        )
        stk_actual = Decimal(str(stk_res.scalar() or 0))

        rec_stmt = (
            select(func.coalesce(func.sum(PurchaseReceiptItem.cantidad_recibida), 0))
            .join(PurchaseReceipt, PurchaseReceipt.id == PurchaseReceiptItem.receipt_id)
            .where(
                PurchaseReceipt.company_id == c_uuid,
                PurchaseReceipt.supplier_id == s_uuid,
                PurchaseReceipt.tipo_recepcion == "consignacion_remision",
                PurchaseReceiptItem.product_id == prod.id,
                PurchaseReceipt.fecha >= start_dt,
                PurchaseReceipt.fecha <= end_dt,
            )
        )
        rec_res = await db.execute(rec_stmt)
        entradas_remision = Decimal(str(rec_res.scalar() or 0))

        ventas_stmt = (
            select(
                func.coalesce(func.sum(SaleItem.cantidad), 0),
                func.coalesce(func.sum(SaleItem.total), 0),
            )
            .join(Sale, Sale.id == SaleItem.sale_id)
            .where(
                Sale.company_id == c_uuid,
                SaleItem.product_id == prod.id,
                Sale.fecha >= start_dt,
                Sale.fecha <= end_dt,
                Sale.estado != "cancelada",
            )
        )
        ventas_res = await db.execute(ventas_stmt)
        row_ventas = ventas_res.first()
        cant_vendida = Decimal(str(row_ventas[0] if row_ventas else 0))
        monto_vendido = Decimal(str(row_ventas[1] if row_ventas else 0))

        unidades_liquidar = cant_vendida
        costo_u = Decimal(str(prod.ultimo_costo or prod.costo_promedio or 0))
        precio_v = Decimal(str(prod.precio_venta or 0))

        costo_linea = (unidades_liquidar * costo_u).quantize(Decimal("1"))
        margen_linea = monto_vendido - costo_linea

        tot_recibidas += entradas_remision
        tot_vendidas += cant_vendida
        tot_liquidadas += unidades_liquidar
        tot_costo += costo_linea
        tot_venta += monto_vendido

        items_preview.append({
            "product_id": prod.id,
            "product_sku": prod.sku,
            "product_nombre": prod.nombre,
            "stock_actual": stk_actual,
            "entradas_remision": entradas_remision,
            "ventas_pos": cant_vendida,
            "devoluciones_rtv": Decimal("0"),
            "unidades_a_liquidar": unidades_liquidar,
            "costo_unitario": costo_u,
            "precio_venta": precio_v,
            "total_costo": costo_linea,
            "total_venta": monto_vendido,
            "margen_ganancia": margen_linea,
        })

    margen_total = tot_venta - tot_costo

    return {
        "supplier_id": sup.id,
        "supplier_nombre": sup.razon_social,
        "supplier_ruc": sup.ruc,
        "fecha_desde": fecha_desde,
        "fecha_hasta": fecha_hasta,
        "items": items_preview,
        "total_unidades_recibidas": tot_recibidas,
        "total_unidades_vendidas": tot_vendidas,
        "total_unidades_devueltas": tot_devueltas,
        "total_unidades_liquidadas": tot_liquidadas,
        "total_costo_liquidado": tot_costo,
        "total_recaudado_pos": tot_venta,
        "margen_ganancia": margen_total,
    }


async def create_consignment_settlement(
    db: AsyncSession,
    data: ConsignmentSettlementCreate,
) -> ConsignmentSettlement:
    from api.src.financial.models import SupplierInvoice
    from .models import ConsignmentSettlement

    numero = await generate_consignment_settlement_number(db)
    now_utc = datetime.now(timezone.utc)

    # Si no vinieron items explícitos, calcular con el preview
    items_to_save = data.items
    if not items_to_save:
        preview = await preview_consignment_settlement(
            db, str(data.company_id), str(data.supplier_id), data.fecha_desde, data.fecha_hasta
        )
        items_to_save = [
            ConsignmentSettlementItemCreate(**it) for it in preview["items"]
        ]

    tot_recibidas = sum((it.cantidad_recibida or Decimal("0") for it in items_to_save), Decimal("0"))
    tot_vendidas = sum((it.cantidad_vendida or Decimal("0") for it in items_to_save), Decimal("0"))
    tot_devueltas = sum((it.cantidad_devuelta or Decimal("0") for it in items_to_save), Decimal("0"))
    tot_liquidadas = sum((it.unidades_a_liquidar for it in items_to_save), Decimal("0"))
    tot_costo = sum((it.total_costo for it in items_to_save), Decimal("0")).quantize(Decimal("1"))
    tot_venta = sum((it.total_venta or Decimal("0") for it in items_to_save), Decimal("0")).quantize(Decimal("1"))
    margen_total = tot_venta - tot_costo

    invoice_id = None
    estado_settlement = "conciliado"

    if data.numero_factura_proveedor and tot_costo > Decimal("0"):
        invoice = SupplierInvoice(
            company_id=data.company_id,
            supplier_id=data.supplier_id,
            numero_factura=data.numero_factura_proveedor,
            timbrado=data.timbrado_factura or "",
            fecha_emision=data.fecha_hasta,
            fecha_recepcion=func.current_date(),
            fecha_vencimiento=data.fecha_vencimiento_factura or data.fecha_hasta,
            subtotal=tot_costo,
            total=tot_costo,
            saldo_pendiente=tot_costo,
            condicion="credito",
            concepto=f"Liquidación Consignación {numero} ({data.fecha_desde} a {data.fecha_hasta})",
            estado="pendiente",
            created_by=data.user_id,
        )
        db.add(invoice)
        await db.flush()
        invoice_id = invoice.id
        estado_settlement = "facturado"

    settlement = ConsignmentSettlement(
        company_id=data.company_id,
        supplier_id=data.supplier_id,
        numero=numero,
        fecha_desde=data.fecha_desde,
        fecha_hasta=data.fecha_hasta,
        estado=estado_settlement,
        total_unidades_recibidas=tot_recibidas,
        total_unidades_vendidas=tot_vendidas,
        total_unidades_devueltas=tot_devueltas,
        total_unidades_liquidadas=tot_liquidadas,
        total_costo_liquidado=tot_costo,
        total_recaudado_pos=tot_venta,
        margen_ganancia=margen_total,
        supplier_invoice_id=invoice_id,
        numero_factura_proveedor=data.numero_factura_proveedor,
        observaciones=data.observaciones,
        liquidado_por=data.user_id,
        fecha_liquidacion=now_utc,
    )
    db.add(settlement)
    await db.flush()

    for it in items_to_save:
        item_obj = ConsignmentSettlementItem(
            settlement_id=settlement.id,
            product_id=it.product_id,
            stock_inicial=it.stock_inicial or Decimal("0"),
            cantidad_recibida=it.cantidad_recibida or Decimal("0"),
            cantidad_vendida=it.cantidad_vendida or Decimal("0"),
            cantidad_devuelta=it.cantidad_devuelta or Decimal("0"),
            stock_final_teorico=it.stock_final_teorico or Decimal("0"),
            stock_fisico_remanente=it.stock_fisico_remanente or Decimal("0"),
            diferencia_merma=it.diferencia_merma or Decimal("0"),
            unidades_a_liquidar=it.unidades_a_liquidar,
            costo_unitario=it.costo_unitario,
            precio_venta_promedio=it.precio_venta_promedio or Decimal("0"),
            total_costo=it.total_costo,
            total_venta=it.total_venta or Decimal("0"),
            margen_ganancia=it.margen_ganancia or Decimal("0"),
        )
        db.add(item_obj)

    await db.commit()
    await db.refresh(settlement)
    return settlement


async def list_consignment_settlements(
    db: AsyncSession,
    company_id: str,
    supplier_id: str | None = None,
) -> list[ConsignmentSettlement]:
    from .models import ConsignmentSettlement
    c_uuid = UUID(company_id)
    stmt = (
        select(ConsignmentSettlement)
        .options(
            selectinload(ConsignmentSettlement.items).joinedload(ConsignmentSettlementItem.product),
            selectinload(ConsignmentSettlement.supplier),
        )
        .where(ConsignmentSettlement.company_id == c_uuid)
        .order_by(ConsignmentSettlement.created_at.desc())
    )
    if supplier_id:
        stmt = stmt.where(ConsignmentSettlement.supplier_id == UUID(supplier_id))
    result = await db.execute(stmt)
    return result.scalars().all()


async def get_consignment_settlement(
    db: AsyncSession,
    settlement_id: str,
) -> ConsignmentSettlement | None:
    from .models import ConsignmentSettlement
    stmt = (
        select(ConsignmentSettlement)
        .options(
            selectinload(ConsignmentSettlement.items).joinedload(ConsignmentSettlementItem.product),
            selectinload(ConsignmentSettlement.supplier),
        )
        .where(ConsignmentSettlement.id == UUID(settlement_id))
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def auto_link_receipts_to_invoices(db: AsyncSession, company_id: str) -> dict[str, Any]:
    """Escanea facturas de compras sin recepción asignada y las vincula inteligentemente
    con recepciones de muelle coincidentes (por proveedor y número de factura normalizado o por OC).
    """
    cid = UUID(str(company_id))

    # 1. Facturas de esta empresa sin receipt_id
    q_inv = select(SupplierInvoice).where(
        SupplierInvoice.company_id == cid,
        SupplierInvoice.receipt_id.is_(None)
    ).order_by(SupplierInvoice.created_at.desc())
    res_inv = await db.execute(q_inv)
    invoices = res_inv.scalars().all()

    # 2. Recepciones existentes no canceladas
    q_rec = select(PurchaseReceipt).where(
        PurchaseReceipt.company_id == cid,
        PurchaseReceipt.estado != "cancelado"
    ).order_by(PurchaseReceipt.created_at.desc())
    res_rec = await db.execute(q_rec)
    receipts = res_rec.scalars().all()

    vinculadas = 0
    detalles = []

    from api.src.purchases.matching_service import perform_3way_match

    for inv in invoices:
        matched_receipt = None
        for r in receipts:
            # 1. Si la factura ya tiene Orden de Compra asociada, la recepción DEBE pertenecer a esa misma OC
            if inv.purchase_order_id:
                if r.purchase_order_id == inv.purchase_order_id:
                    matched_receipt = r
                    break
            else:
                # 2. Solo si la factura no tiene OC, cotejar por proveedor y número de factura tolerante
                if r.supplier_id == inv.supplier_id and r.proveedor_ref:
                    if invoice_numbers_match(r.proveedor_ref, inv.numero_factura):
                        matched_receipt = r
                        break

        if matched_receipt:
            inv.receipt_id = matched_receipt.id
            if not inv.purchase_order_id and matched_receipt.purchase_order_id:
                inv.purchase_order_id = matched_receipt.purchase_order_id

            match_res = None
            try:
                match_res = await perform_3way_match(db, str(inv.id))
            except Exception as e:
                logger.warning(f"Error en match post-vinculacion factura {inv.id}: {e}")

            vinculadas += 1
            detalles.append({
                "invoice_id": str(inv.id),
                "numero_factura": inv.numero_factura,
                "receipt_id": str(matched_receipt.id),
                "receipt_numero": matched_receipt.numero,
                "proveedor_ref": matched_receipt.proveedor_ref,
                "estado_matching": match_res.get("estado_matching") if match_res else None,
            })

    if vinculadas > 0:
        await db.commit()

    return {
        "success": True,
        "total_evaluadas": len(invoices),
        "vinculadas": vinculadas,
        "detalles": detalles,
    }


async def get_3way_receipt_data(
    db: AsyncSession,
    order_id: Optional[str] = None,
    invoice_id: Optional[str] = None,
    receipt_id: Optional[str] = None,
) -> dict[str, Any]:
    """Compila toda la información de la tríada P2P (Orden de Compra, Recepción en Muelle, Factura Fiscal)
    y los precios/costos de los productos (Costo Factura, Costo Promedio PPP, PVP Salón, PVP Mayorista)
    para alimentar el comprobante oficial 'Acta de Recepción y Cierre de Compras'.
    """
    from api.src.financial.models import SupplierInvoice
    from api.src.purchases.models import PurchaseOrder, PurchaseOrderItem, PurchaseReceipt, PurchaseReceiptItem, Supplier
    from api.src.products.models import Product
    from api.src.inventory.models import Warehouse
    from api.src.auth.models import User
    from api.src.purchases.matching_service import perform_3way_match

    order = None
    receipt = None
    invoice = None

    # 1. Resolver por invoice_id si viene provisto
    if invoice_id:
        inv_uuid = uuid.UUID(str(invoice_id))
        inv_res = await db.execute(select(SupplierInvoice).where(SupplierInvoice.id == inv_uuid))
        invoice = inv_res.scalar_one_or_none()
        if invoice:
            if not order_id and invoice.purchase_order_id:
                order_id = str(invoice.purchase_order_id)
            if not receipt_id and invoice.receipt_id:
                receipt_id = str(invoice.receipt_id)

    # 2. Resolver por receipt_id si viene provisto
    if receipt_id and not receipt:
        rec_uuid = uuid.UUID(str(receipt_id))
        rec_res = await db.execute(
            select(PurchaseReceipt).options(selectinload(PurchaseReceipt.items)).where(PurchaseReceipt.id == rec_uuid)
        )
        receipt = rec_res.scalar_one_or_none()
        if receipt and not order_id and receipt.purchase_order_id:
            order_id = str(receipt.purchase_order_id)

    # 3. Resolver por order_id
    if order_id:
        po_uuid = uuid.UUID(str(order_id))
        po_res = await db.execute(
            select(PurchaseOrder).options(selectinload(PurchaseOrder.items)).where(PurchaseOrder.id == po_uuid)
        )
        order = po_res.scalar_one_or_none()

    # Si no teníamos receipt pero tenemos orden, buscar la recepción de esa orden
    if order and not receipt:
        rec_q = select(PurchaseReceipt).options(
            selectinload(PurchaseReceipt.items)
        ).where(
            PurchaseReceipt.purchase_order_id == order.id,
            PurchaseReceipt.estado != "cancelado"
        ).order_by(PurchaseReceipt.created_at.desc())
        rec_res = await db.execute(rec_q)
        receipt = rec_res.scalars().first()

    # Si no teníamos invoice pero tenemos orden o recepción, buscar la factura asociada
    if not invoice and (order or receipt):
        conditions = []
        if order:
            conditions.append(SupplierInvoice.purchase_order_id == order.id)
        if receipt:
            conditions.append(SupplierInvoice.receipt_id == receipt.id)
        if conditions:
            inv_res = await db.execute(
                select(SupplierInvoice).where(
                    or_(*conditions),
                    SupplierInvoice.estado.notin_(("cancelada", "cancelado", "anulada"))
                ).order_by(SupplierInvoice.created_at.desc())
            )
            invoice = inv_res.scalars().first()

    if not order and not receipt and not invoice:
        raise ValueError("No se encontró ningún comprobante para generar el acta de recepción")

    # 4. Datos del Proveedor
    supplier_obj = None
    sup_id = (order.supplier_id if order else None) or (receipt.supplier_id if receipt else None) or (invoice.supplier_id if invoice else None)
    if sup_id:
        sup_res = await db.execute(select(Supplier).where(Supplier.id == sup_id))
        supplier_obj = sup_res.scalar_one_or_none()

    # 5. Datos de Depósito y Receptor
    wh_name = "Depósito Central / Muelle"
    if receipt and receipt.warehouse_id:
        wh_res = await db.execute(select(Warehouse.nombre).where(Warehouse.id == receipt.warehouse_id))
        wh_val = wh_res.scalar_one_or_none()
        if wh_val:
            wh_name = wh_val

    receptor_name = "Muelle (Sin usuario)"
    if receipt and receipt.user_id:
        u_res = await db.execute(select(User.nombre).where(User.id == receipt.user_id))
        u_val = u_res.scalar_one_or_none()
        if u_val:
            receptor_name = f"{u_val} (Muelle)"

    contable_user_name = "Pendiente de Consolidación"
    if invoice:
        contable_uid = invoice.approved_by or (
            invoice.created_by if (not receipt or invoice.created_by != receipt.user_id) else None
        )
        if contable_uid:
            cu_res = await db.execute(select(User.nombre).where(User.id == contable_uid))
            cu_val = cu_res.scalar_one_or_none()
            if cu_val:
                contable_user_name = cu_val

    # 6. Datos del 3-Way Match
    match_info = {}
    if invoice:
        try:
            match_info = await perform_3way_match(db, str(invoice.id))
        except Exception as e:
            logger.warning(f"Error calculando 3-way match para PDF de {invoice.id}: {e}")
            match_info = {
                "estado_matching": "conforme" if not invoice.bloqueada_para_pago else "discrepancia",
                "bloqueada_para_pago": invoice.bloqueada_para_pago,
                "total_factura": float(invoice.total or 0),
                "total_recibido": float(receipt.total if receipt else (order.total if order else invoice.total)),
                "diferencia_redondeo": 0,
            }
    else:
        tot_rec = float(receipt.total) if receipt else (float(order.total) if order else 0)
        match_info = {
            "estado_matching": "match_perfecto",
            "bloqueada_para_pago": False,
            "total_recibido": tot_rec,
            "total_factura": tot_rec,
            "diferencia_redondeo": 0,
        }

    # 7. Compilación de Renglones e Información de Productos
    raw_items = []
    if receipt and receipt.items:
        raw_items = receipt.items
    elif order and order.items:
        raw_items = order.items

    prod_ids = [it.product_id for it in raw_items if it.product_id]
    prod_map = {}
    tier_map = {}
    if prod_ids:
        p_res = await db.execute(
            select(Product).where(Product.id.in_(prod_ids))
        )
        for p in p_res.scalars().all():
            prod_map[p.id] = p

        tier_res = await db.execute(
            text("""
                SELECT DISTINCT ON (product_id)
                    product_id, min_qty, precio_unitario
                FROM sp_tiered_prices
                WHERE product_id = ANY(:p_ids) AND activo = true
                ORDER BY product_id, min_qty ASC
            """),
            {"p_ids": prod_ids}
        )
        for r in tier_res:
            tier_map[r.product_id] = float(r.precio_unitario)

    items_list = []
    for it in raw_items:
        pid = it.product_id
        prod = prod_map.get(pid)

        cant = getattr(it, "cantidad_recibida", None)
        if cant is None or float(cant) == 0:
            cant = getattr(it, "cantidad_ordenada", None) or getattr(it, "cantidad", 0)

        costo_u = getattr(it, "costo_unitario", None)
        if costo_u is None:
            costo_u = getattr(it, "precio_unitario", 0)

        sku_val = (prod.sku if prod else None) or getattr(it, "sku", None) or "—"
        barcode_val = (prod.codigo_barra if prod else None) or getattr(it, "codigo_barra", None) or "—"
        desc_val = (prod.nombre if prod else None) or getattr(it, "descripcion", None) or "Ítem"
        um_val = (prod.unidad_medida if prod else None) or getattr(it, "unidad_medida", None) or "UN"

        costo_ppp_val = (float(prod.costo_promedio) if prod and prod.costo_promedio and prod.costo_promedio > 0 else None) or (float(prod.ultimo_costo) if prod and prod.ultimo_costo and prod.ultimo_costo > 0 else None) or float(costo_u or 0)
        pvp_val = float(prod.precio_venta or 0) if prod else 0.0
        pvp_may_val = tier_map.get(pid, 0.0)

        tasa_val = int(prod.iva_tasa) if prod and prod.iva_tasa else int(getattr(it, "iva_tasa", 10) or 10)

        items_list.append({
            "sku": sku_val,
            "codigo_barra": barcode_val,
            "descripcion": desc_val,
            "unidad_medida": um_val,
            "cantidad_recibida": float(cant or 0),
            "costo_factura": float(costo_u or 0),
            "costo_promedio": float(costo_ppp_val),
            "precio_venta": pvp_val,
            "precio_mayorista": pvp_may_val,
            "iva_tasa": tasa_val,
            "subtotal": float(Decimal(str(cant or 0)) * Decimal(str(costo_u or 0))),
        })

    order_dict = {
        "numero": order.numero if order else (f"OC-{receipt.numero}" if receipt else "S/N"),
        "fecha": order.fecha if order else (receipt.fecha if receipt else None),
        "created_at": order.created_at if order else (receipt.created_at if receipt else None),
        "condiciones_pago": order.condiciones_pago if order else "30 Días",
        "moneda": order.moneda if order else "PYG",
        "created_by_name": order.created_by_name if order else "Juan Gabriel Ruiz",
        "total": float(order.total or 0) if order else (float(receipt.total or 0) if receipt else 0),
        "observaciones": order.observaciones if order else None,
    }

    receipt_dict = {
        "numero": receipt.numero if receipt else "S/N",
        "proveedor_ref": receipt.proveedor_ref if receipt else (invoice.numero_factura if invoice else "—"),
        "fecha": receipt.fecha if receipt else None,
        "created_at": receipt.created_at if receipt else None,
        "warehouse_nombre": wh_name,
        "user_name": receptor_name,
        "total": float(receipt.total or 0) if receipt else (float(order.total or 0) if order else 0),
        "observaciones": receipt.observaciones if receipt else None,
    }

    invoice_dict = {
        "numero_factura": invoice.numero_factura if invoice else (receipt.proveedor_ref if receipt and receipt.proveedor_ref else "Pendiente de Asignación"),
        "timbrado": invoice.timbrado if invoice else "—",
        "fecha_emision": invoice.fecha_emision if invoice else None,
        "condicion": invoice.condicion if invoice else (order.condiciones_pago if order else "Crédito 30 Días"),
        "total": float(invoice.total or 0) if invoice else (float(receipt.total or 0) if receipt else 0),
        "total_factura_impreso": float(invoice.total or 0) if invoice else (float(receipt.total or 0) if receipt else 0),
        "bloqueada_para_pago": invoice.bloqueada_para_pago if invoice else False,
        "contable_user_name": contable_user_name,
    }

    supplier_dict = {
        "razon_social": supplier_obj.razon_social if supplier_obj else (order.supplier_name if order else "—"),
        "ruc": supplier_obj.ruc if supplier_obj else "—",
        "telefono": supplier_obj.telefono if supplier_obj else "—",
        "email": supplier_obj.email if supplier_obj else "—",
    }

    return {
        "order": order_dict,
        "receipt": receipt_dict,
        "invoice": invoice_dict,
        "supplier": supplier_dict,
        "matching": match_info,
        "items": items_list,
    }



