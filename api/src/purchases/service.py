"""Purchases service — suppliers, orders, receipts, requisitions, forecasting, suggestions, budgets, reports"""

from api.src.common.cantidad import a_cantidad, de_bultos
from api.src.common.money import gs, iva_incluido
from sqlalchemy import select, text, case, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone, date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import json
import uuid
import math
import logging
from zoneinfo import ZoneInfo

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
)
from api.src.inventory.models import Stock, StockLot, InventoryMovement
from api.src.financial.models import SupplierInvoice
from api.src.integrated_finance import libro
from api.src.products.models import Product
from api.src.sales_orders.permisos import CONTROL_ESTRICTO, regla_empresa


# ── Helpers ───────────────────────────────────────────────────────────────────

def calculate_taxes(precio: Decimal, cantidad: Decimal, descuento_pct: Decimal, iva_tasa: Decimal) -> dict:
    # Precio de compra IVA incluido. Guaraníes enteros: el precio unitario se redondea hacia arriba ANTES de
    # multiplicar y cada importe derivado también; la diferencia con la factura del proveedor va en ajuste_redondeo.
    precio = gs(precio)
    total_bruto = gs(precio * Decimal(str(cantidad)))
    descuento_monto = gs(total_bruto * (Decimal(str(descuento_pct or 0)) / Decimal("100")))
    total_linea = total_bruto - descuento_monto
    iva_tasa = Decimal(str(iva_tasa))
    # IVA al más próximo (DNIT), única excepción al redondeo hacia arriba.
    iva = iva_incluido(total_linea, iva_tasa)
    base = total_linea - iva
    return {
        "precio_unitario": precio,
        "subtotal_bruto": total_bruto,
        "descuento_monto": descuento_monto,
        "iva_monto": total_linea - base,
        "total": total_linea,
        "base": base,
    }


async def generate_po_number(db: AsyncSession, prefijo: str = "OC") -> str:
    date_part = datetime.now().strftime("%Y%m%d")
    # Solo números propios "OC-...": el sync del legacy inserta compras con numero "C108858".
    # LIKE y no un rango: con la collation de la base la puntuación no cuenta al comparar texto.
    # shortcut: último+1 sin bloqueo (la UNIQUE evita duplicar), recorre ~100k filas.
    result = await db.execute(
        select(PurchaseOrder)
        .where(PurchaseOrder.numero.like(f"{prefijo}-%"))
        .order_by(PurchaseOrder.numero.desc()).limit(1)
    )
    last = result.scalar_one_or_none()
    seq = int(last.numero.split("-")[-1]) + 1 if last else 1
    return f"{prefijo}-{date_part}-{seq:06d}"


async def generate_receipt_number(db: AsyncSession) -> str:
    date_part = datetime.now().strftime("%Y%m%d")
    result = await db.execute(
        select(PurchaseReceipt).order_by(PurchaseReceipt.created_at.desc()).limit(1)
    )
    last = result.scalar_one_or_none()
    seq = int(last.numero.split("-")[-1]) + 1 if last else 1
    return f"REC-{date_part}-{seq:06d}"


async def generate_requisition_number(db: AsyncSession) -> str:
    date_part = datetime.now().strftime("%Y%m%d")
    result = await db.execute(
        select(PurchaseRequisition).order_by(PurchaseRequisition.created_at.desc()).limit(1)
    )
    last = result.scalar_one_or_none()
    seq = int(last.numero.split("-")[-1]) + 1 if last else 1
    return f"REQ-{date_part}-{seq:06d}"


async def generate_contract_number(db: AsyncSession) -> str:
    date_part = datetime.now().strftime("%Y%m%d")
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
) -> list[Supplier]:
    query = select(Supplier).where(Supplier.company_id == uuid.UUID(company_id))

    if solo_mercaderia:
        subq = (
            select(PurchaseOrder.supplier_id)
            .join(PurchaseOrderItem, PurchaseOrderItem.purchase_order_id == PurchaseOrder.id)
            .where(PurchaseOrder.supplier_id.is_not(None))
            .distinct()
        )
        query = query.where(Supplier.id.in_(subq))

    if search:
        query = query.where(
            (Supplier.razon_social.ilike(f"%{search}%")) |
            (Supplier.ruc.ilike(f"%{search}%")) |
            (Supplier.contacto_nombre.ilike(f"%{search}%"))
        )
    query = query.order_by(Supplier.razon_social)
    result = await db.execute(query)
    return list(result.scalars().all())


async def get_supplier(db: AsyncSession, supplier_id: str) -> Supplier | None:
    result = await db.execute(select(Supplier).where(Supplier.id == uuid.UUID(supplier_id)))
    return result.scalar_one_or_none()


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

def _ajustar_al_proveedor(order, landed: Decimal, data) -> None:
    if data.total_factura_proveedor is None:
        return
    ajuste = gs(Decimal(str(data.total_factura_proveedor))) - landed
    tope = sum(Decimal(str(i.cantidad)) for i in data.items) + len(data.items)  # máximo que explica el redondeo
    if abs(ajuste) > tope:
        raise ValueError(
            f"La factura del proveedor difiere en {ajuste:,.0f} Gs. de la suma de líneas: es demasiado para "
            f"ser redondeo (máx. {tope:,.0f} Gs.). Revisá precios y cantidades.".replace(",", ".")
        )
    order.ajuste_redondeo = ajuste
    order.total = landed + ajuste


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
        iva_tasa = item_data.iva_tasa if item_data.iva_tasa is not None else Decimal("10")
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
            precio_unitario=taxes["precio_unitario"],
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

    landed = gs(shipping_total + subtotal - descuento_total)
    order.costo_landed_total = landed
    order.total = landed
    # Manda el total de la factura del proveedor: la diferencia de redondeo va al final de la factura.
    _ajustar_al_proveedor(order, landed, data)

    # Distribuye el costo landed (flete + seguro + aduana + otros) proporcionalmente
    # al peso de cada linea sobre el neto de la orden, para tener un costo unitario
    # real de compra por producto (antes quedaba siempre vacio).
    net_base = subtotal - descuento_total
    if shipping_total > 0 and net_base > 0:
        for item, base in items_with_base:
            if item.cantidad and item.cantidad > 0:
                landed_share = shipping_total * (base / net_base)
                item.costo_unitario_estimado = gs(item.precio_unitario + landed_share / item.cantidad)
    else:
        for item, _base in items_with_base:
            item.costo_unitario_estimado = item.precio_unitario

    # Registrar automáticamente en SupplierPriceHistory para alimentar la comparativa de precios
    estricto = await regla_empresa(db, data.company_id, CONTROL_ESTRICTO) if data.update_default_supplier else False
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

            if getattr(data, "update_default_supplier", False):
                prod = await db.get(Product, item.product_id)
                if prod:
                    prod.supplier_id = data.supplier_id
                    if estricto:   # pedir no cambia el costo: cambia al recibir, y va sin IVA
                        continue
                    prod.ultimo_costo = item.precio_unitario
                    prod.costo_unitario = item.precio_unitario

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


async def list_purchase_orders(
    db: AsyncSession,
    company_id: str,
    supplier_id: str | None = None,
    estado: str | None = None,
    dias: int | None = None,
    search: str | None = None,
) -> list[PurchaseOrder]:
    query = select(PurchaseOrder).where(PurchaseOrder.company_id == uuid.UUID(company_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        query = query.where(or_(
            PurchaseOrder.numero.ilike(like),
            PurchaseOrder.numero_factura.ilike(like),
            PurchaseOrder.supplier_id.in_(select(Supplier.id).where(or_(Supplier.razon_social.ilike(like), Supplier.ruc.ilike(like)))),
        )).limit(500)
    elif dias:
        # Son 110.000 ordenes desde que existe el sistema anterior: mandarlas todas tardaba 8 s y frenaba al resto.
        query = query.where(or_(
            PurchaseOrder.estado.not_in(["recibido", "facturado", "cancelado"]),
            PurchaseOrder.fecha >= datetime.now(timezone.utc) - timedelta(days=dias),
        ))
    if supplier_id:
        query = query.where(PurchaseOrder.supplier_id == uuid.UUID(supplier_id))
    if estado:
        query = query.where(PurchaseOrder.estado == estado)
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


async def update_purchase_order(db: AsyncSession, po_id: str, data: POUpdate) -> PurchaseOrder | None:
    order = await get_purchase_order(db, po_id)
    if not order:
        return None

    if order.estado in ("cancelado", "recibido", "facturado"):
        raise HTTPException(
            status_code=400,
            detail=f"No se puede modificar una orden en estado '{order.estado}'."
        )

    # Si ya tiene recepciones activas en muelle, bloquear para proteger inventario
    recs = (await db.execute(select(PurchaseReceipt).where(PurchaseReceipt.purchase_order_id == order.id))).scalars().all()
    active_recs = [r for r in recs if r.estado != "cancelado"]
    if active_recs:
        raise HTTPException(
            status_code=400,
            detail=f"No se puede modificar la orden {order.numero}: ya tiene recepciones activas en muelle."
        )

    update_fields = data.model_dump(exclude_unset=True, exclude={"items", "total_factura_proveedor", "update_default_supplier"})
    for key, value in update_fields.items():
        setattr(order, key, value)

    if data.items is not None:
        existing = await db.execute(
            select(PurchaseOrderItem).where(PurchaseOrderItem.purchase_order_id == order.id)
        )
        for item in existing.scalars().all():
            await db.delete(item)

        subtotal = descuento_total = iva_10 = iva_5 = Decimal("0")
        for item_data in data.items:
            iva_tasa = item_data.iva_tasa if item_data.iva_tasa is not None else Decimal("10")
            taxes = calculate_taxes(item_data.precio_unitario, item_data.cantidad, item_data.descuento_pct, iva_tasa)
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
                precio_unitario=taxes["precio_unitario"],
                descuento_pct=item_data.descuento_pct,
                iva_tasa=iva_tasa,
                total=taxes["total"],
                warehouse_id=item_data.warehouse_id,
                fecha_entrega_esperada=item_data.fecha_entrega_esperada,
            )
            db.add(item)

        shipping = (order.shipping_cost or Decimal("0")) + (order.insurance_cost or Decimal("0")) + (order.customs_cost or Decimal("0")) + (order.otros_costos or Decimal("0"))
        order.subtotal = subtotal.quantize(Decimal("1"))
        order.descuento_total = descuento_total.quantize(Decimal("1"))
        order.iva_10 = iva_10
        order.iva_5 = iva_5
        landed = shipping + subtotal - descuento_total
        order.costo_landed_total = gs(landed)
        order.total = gs(landed)
        order.ajuste_redondeo = Decimal("0")
        _ajustar_al_proveedor(order, gs(landed), data)

        # Registrar historial de precios y actualizar proveedor habitual si solicitado
        estricto = await regla_empresa(db, order.company_id, CONTROL_ESTRICTO) if getattr(data, "update_default_supplier", False) else False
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

                if getattr(data, "update_default_supplier", False):
                    prod = await db.get(Product, item_data.product_id)
                    if prod:
                        prod.supplier_id = order.supplier_id
                        if estricto:
                            continue
                        prod.ultimo_costo = item_data.precio_unitario
                        prod.costo_unitario = item_data.precio_unitario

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
    if order.estado not in ("borrador", "confirmado", "enviado", "enviada", "cancelado") and await regla_empresa(db, order.company_id, CONTROL_ESTRICTO):
        raise HTTPException(status_code=400, detail=f"La compra {order.numero} ya entró: es parte del stock y del libro de compras. Se anula la recepción, no se borra.")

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


async def confirm_purchase_order(db: AsyncSession, po_id: str, user_id: str | None = None, user_name: str | None = None) -> PurchaseOrder | None:
    result = await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == uuid.UUID(po_id)))
    order = result.scalar_one_or_none()
    if not order or order.estado != "borrador":
        return None

    items_result = await db.execute(select(PurchaseOrderItem).where(PurchaseOrderItem.purchase_order_id == order.id))
    items = list(items_result.scalars().all())
    if not items:
        return None

    old_estado = order.estado
    order.estado = "confirmado"
    await add_po_history(db, po_id, old_estado, "confirmado", user_id, user_name, "Orden confirmada")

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
    return order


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


async def get_po_items(db: AsyncSession, po_id: str) -> list[dict]:
    from api.src.products.models import Product
    stmt = (
        select(
            PurchaseOrderItem,
            Product.sku,
            Product.codigo_barra,
            Product.unidad_medida,
            Product.unidades_por_caja,
        )
        .outerjoin(Product, Product.id == PurchaseOrderItem.product_id)
        .where(PurchaseOrderItem.purchase_order_id == uuid.UUID(po_id))
        .order_by(PurchaseOrderItem.created_at.asc())
    )
    result = await db.execute(stmt)
    items = []
    for poi, sku, barcode, unidad, por_caja in result.all():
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
            "unidades_por_caja": por_caja,
        })
    return items


async def get_po_history(db: AsyncSession, po_id: str) -> list[PurchaseOrderHistory]:
    result = await db.execute(
        select(PurchaseOrderHistory)
        .where(PurchaseOrderHistory.purchase_order_id == uuid.UUID(po_id))
        .order_by(PurchaseOrderHistory.created_at.desc())
    )
    return list(result.scalars().all())


# ── Purchase Receipts ─────────────────────────────────────────────────────────

RECEIPT_PRICE_TOLERANCE = Decimal("0.05")  # 5% de desvio vs. el precio pactado en la OC


def validate_dock_shelf_life(
    fecha_vencimiento: date | datetime | None,
    vida_util_minima_dias: int = 0,
    current_date: date | None = None,
) -> dict[str, Any]:
    """Valida si la fecha de vencimiento de un producto cumple con la vida útil mínima exigida al proveedor (ej. Chortitzer)."""
    if not fecha_vencimiento:
        return {"valido": True, "dias_restantes": None, "alerta": None}

    if isinstance(fecha_vencimiento, datetime):
        fecha_venc = fecha_vencimiento.date()
    else:
        fecha_venc = fecha_vencimiento

    hoy = current_date or date.today()
    dias_restantes = (fecha_venc - hoy).days

    if dias_restantes < 0:
        return {
            "valido": False,
            "dias_restantes": dias_restantes,
            "alerta": f"Producto VENCIDO. Fecha de vencimiento: {fecha_venc.isoformat()} ({abs(dias_restantes)} días atrás)",
        }

    if vida_util_minima_dias > 0 and dias_restantes < vida_util_minima_dias:
        return {
            "valido": False,
            "dias_restantes": dias_restantes,
            "alerta": (
                f"Vida útil insuficiente: {dias_restantes} días restantes vs {vida_util_minima_dias} mínimos requeridos"
            ),
        }

    return {"valido": True, "dias_restantes": dias_restantes, "alerta": None}


async def create_receipt(db: AsyncSession, data: ReceiptCreate) -> PurchaseReceipt:
    po = None
    if data.purchase_order_id:
        po_res = await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == data.purchase_order_id))
        po = po_res.scalar_one_or_none()

    company_id = data.company_id or (po.company_id if po else None) or uuid.UUID("00000000-0000-0000-0000-000000000010")
    supplier_id = data.supplier_id or (po.supplier_id if po else None)
    if not supplier_id:
        raise ValueError("Proveedor requerido para registrar la recepción")

    # Recuperar proveedor para validar reglas comerciales (vida útil mínima Chortitzer)
    supplier = await get_supplier(db, str(supplier_id))
    min_shelf_life = supplier.vida_util_minima_dias if supplier and supplier.vida_util_minima_dias else 0

    warehouse_id = data.warehouse_id
    if not warehouse_id and po:
        po_item_wh = await db.execute(
            select(PurchaseOrderItem.warehouse_id)
            .where(PurchaseOrderItem.purchase_order_id == po.id, PurchaseOrderItem.warehouse_id.isnot(None))
            .limit(1)
        )
        warehouse_id = po_item_wh.scalars().first()

    if not warehouse_id:
        if await regla_empresa(db, company_id, CONTROL_ESTRICTO):
            raise ValueError("Elegí el depósito al que entra la mercadería")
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
    total = sum((gs(item.cantidad_recibida * item.costo_unitario) for item in data.items), Decimal("0"))

    po_price_map: dict[str, Decimal] = {}
    if data.purchase_order_id:
        po_items_result = await db.execute(
            select(PurchaseOrderItem).where(PurchaseOrderItem.purchase_order_id == data.purchase_order_id)
        )
        po_price_map = {str(i.product_id): i.precio_unitario for i in po_items_result.scalars().all()}

    review_reasons: list[str] = []

    receipt = PurchaseReceipt(
        company_id=company_id,
        purchase_order_id=data.purchase_order_id,
        supplier_id=supplier_id,
        warehouse_id=warehouse_id,
        numero=numero,
        total=total.quantize(Decimal("1")),
        proveedor_ref=data.proveedor_ref,
        observaciones=data.observaciones,
        user_id=data.user_id,
    )
    db.add(receipt)
    await db.flush()

    for item_data in data.items:
        cost = item_data.costo_unitario
        qty = a_cantidad(item_data.cantidad_recibida)

        po_price = po_price_map.get(str(item_data.product_id))
        if po_price and po_price > 0:
            desvio = abs(cost - po_price) / po_price
            if desvio > RECEIPT_PRICE_TOLERANCE:
                review_reasons.append(
                    f"Precio de {item_data.product_id} recibido a {cost} vs {po_price} pactado en la OC ({(desvio * 100).quantize(Decimal('0.1'))}% de desvio)"
                )
        if item_data.fecha_vencimiento:
            check_shelf = validate_dock_shelf_life(item_data.fecha_vencimiento, min_shelf_life)
            if not check_shelf["valido"]:
                review_reasons.append(
                    f"Control de Calidad Muelle ({item_data.product_id}): {check_shelf['alerta']}"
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
            total=gs(cost * item_data.cantidad_recibida),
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
                cantidad=0,
                costo_unitario=cost,
            )
            db.add(stock_obj)
            await db.flush()

        old_cost = stock_obj.costo_unitario or Decimal("0")
        old_qty = stock_obj.cantidad

        # Regla 07-07 / 07-08 / 06-03: costo promedio ponderado GLOBAL (todos los depósitos), sin IVA.
        prod_row = await db.get(Product, item_data.product_id)
        if prod_row and getattr(prod_row, "tipo", "") != "servicio":
            exist_total_res = await db.execute(
                text("SELECT COALESCE(SUM(cantidad), 0) FROM stock WHERE product_id = :pid"),
                {"pid": item_data.product_id},
            )
            exist_total = Decimal(str(exist_total_res.scalar() or 0))
            tasa_prod = getattr(prod_row, "iva_tasa", None)
            iva_tasa = Decimal(str(tasa_prod if tasa_prod is not None else 10))
            costo_exacto = round(cost / (1 + iva_tasa / 100), 4)   # el promedio pondera el exacto y redondea una sola vez
            costo_neto_sin_iva = gs(costo_exacto)
            pp_ant = Decimal(str(prod_row.costo_promedio or 0))
            pp_nuevo = compute_weighted_average_cost(exist_total, pp_ant, Decimal(str(qty)), costo_exacto)
            prod_row.ultimo_costo = costo_neto_sin_iva
            prod_row.costo_promedio = pp_nuevo
            await db.execute(
                text("""
                    INSERT INTO product_cost_history
                        (company_id, product_id, existencia_anterior, costo_promedio_anterior,
                         cantidad_entrada, costo_neto_entrada, costo_promedio_nuevo, ultimo_costo_nuevo,
                         referencia_type, referencia_id, user_id)
                    VALUES
                        (:cid, :pid, :ex_ant, :pp_ant, :qty, :c_neto, :pp_nvo, :u_nvo, 'purchase_receipt', :rid, :uid)
                """),
                {
                    "cid": company_id,
                    "pid": item_data.product_id,
                    "ex_ant": float(exist_total),
                    "pp_ant": float(pp_ant),
                    "qty": float(qty),
                    "c_neto": float(costo_neto_sin_iva),
                    "pp_nvo": float(pp_nuevo),
                    "u_nvo": float(costo_neto_sin_iva),
                    "rid": receipt.id,
                    "uid": data.user_id,
                },
            )

        stock_obj.cantidad += qty
        if old_qty + qty > 0:
            stock_obj.costo_unitario = gs((old_cost * old_qty + cost * qty) / (old_qty + qty))
        stock_obj.updated_at = datetime.now(timezone.utc)

        stock_lot = StockLot(
            company_id=company_id,
            warehouse_id=warehouse_id,
            product_id=item_data.product_id,
            variant_id=item_data.variant_id,
            cantidad=qty,
            cantidad_disponible=qty,
            costo_unitario=cost,
            costo_total=cost * qty,
            referencia=f"{item_data.lote} - {receipt.numero}" if item_data.lote else receipt.numero,
            fecha_vencimiento=item_data.fecha_vencimiento,
        )
        db.add(stock_lot)

        movement = InventoryMovement(
            company_id=company_id,
            warehouse_id=warehouse_id,
            product_id=item_data.product_id,
            variant_id=item_data.variant_id,
            tipo="entrada_compra",
            cantidad=qty,
            costo_unitario=cost,
            referencia_type="purchase_receipt",
            referencia_id=receipt.id,
            user_id=data.user_id,
        )
        db.add(movement)

    if po:
            for item_data in data.items:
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
                select(PurchaseOrderItem).where(PurchaseOrderItem.purchase_order_id == data.purchase_order_id)
            )
            po_items = list(items_result.scalars().all())
            all_received = all(
                (item.cantidad_recibida or 0) >= item.cantidad
                for item in po_items
            )
            po.estado = "completado" if all_received else "parcial"

            if all_received and getattr(po, "fecha_entrega_estimada", None):
                for item_data in data.items:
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

    if po and po.ajuste_redondeo and {i.product_id: Decimal(str(i.cantidad)) for i in po_items} == {i.product_id: i.cantidad_recibida for i in data.items} \
            and all(i.costo_unitario == po_price_map.get(str(i.product_id)) for i in data.items):
        receipt.total += po.ajuste_redondeo   # entró entera y al precio pedido: la deuda es la de la factura del proveedor

    if review_reasons:
        receipt.requiere_revision = True
        receipt.motivo_revision = "; ".join(review_reasons)

    # Auto-vincular recepción a Cuentas por Pagar (SupplierInvoice) — 07-09: plazo 0 si no tiene, IVA real por línea, atómico.
    sup_res = await db.execute(select(Supplier).where(Supplier.id == supplier_id))
    sup = sup_res.scalar_one_or_none()
    plazo_dias = sup.plazo_pago_dias if (sup and sup.plazo_pago_dias is not None) else 0
    fecha_emision = date.today()
    fecha_vencimiento = fecha_emision + timedelta(days=plazo_dias)

    invoice_num = (data.proveedor_ref or receipt.numero).strip()
    iva_10_tot = Decimal("0")
    iva_5_tot = Decimal("0")
    for item_data in data.items:
        linea_tot = gs(item_data.costo_unitario * item_data.cantidad_recibida)
        prod_row = await db.get(Product, item_data.product_id)
        tasa = Decimal(str(getattr(prod_row, "iva_tasa", 10) if prod_row and getattr(prod_row, "iva_tasa", None) is not None else 10))
        if tasa == Decimal("10"):
            iva_10_tot += iva_incluido(linea_tot, 10)
        elif tasa == Decimal("5"):
            iva_5_tot += iva_incluido(linea_tot, 5)

    is_br_sup = bool(sup and (sup.tipo_proveedor in ("brasilero", "br") or (getattr(sup, "moneda_default", "") == "BRL"))) or (data.total_brl is not None)
    inv_moneda = "BRL" if is_br_sup else "PYG"
    inv_tc = data.tipo_cambio or Decimal("1")
    inv_total_brl = data.total_brl
    if is_br_sup and inv_total_brl is None and inv_tc > 1:
        inv_total_brl = (receipt.total / inv_tc).quantize(Decimal("0.01"))

    inv = SupplierInvoice(
        company_id=company_id,
        supplier_id=supplier_id,
        numero_factura=invoice_num,
        fecha_emision=fecha_emision,
        fecha_recepcion=fecha_emision,
        fecha_vencimiento=fecha_vencimiento,
        subtotal=receipt.total - iva_10_tot - iva_5_tot,
        descuento=Decimal("0"),
        iva_10=iva_10_tot,
        iva_5=iva_5_tot,
        total=receipt.total,
        saldo_pendiente=receipt.total,
        moneda=inv_moneda,
        tipo_cambio=inv_tc,
        total_brl=inv_total_brl,
        saldo_pendiente_brl=inv_total_brl,
        purchase_order_id=data.purchase_order_id,
        receipt_id=receipt.id,
        condicion="credito" if plazo_dias > 0 else "contado",
        tipo_comprobante="factura",
        estado="pendiente",
        concepto=f"Recepción de mercadería {receipt.numero}" + (f" - Ref: {data.proveedor_ref}" if data.proveedor_ref else ""),
        notas=data.observaciones,
        created_by=data.user_id,
    )
    db.add(inv)
    await db.flush()

    # Regla 07-15: asiento contable de compra al recibir
    if await libro.libro_activo(db, company_id):
        await libro.asentar_compra(db, inv.id)
    else:
        try:
            from api.src.integrated_finance.auto_posting import PostingEngine, ACC_INVENTARIO, ACC_IVA_CREDITO, ACC_CXP
            engine = PostingEngine(db, str(company_id))
            await engine.ensure_accounts()
            iva_tot = iva_10_tot + iva_5_tot
            neto_tot = receipt.total - iva_tot
            lines = []
            if neto_tot > 0 and ACC_INVENTARIO in engine._accounts:
                lines.append((ACC_INVENTARIO, "debe", neto_tot))
            if iva_tot > 0 and ACC_IVA_CREDITO in engine._accounts:
                lines.append((ACC_IVA_CREDITO, "debe", iva_tot))
            if receipt.total > 0 and ACC_CXP in engine._accounts:
                lines.append((ACC_CXP, "haber", receipt.total))
            if lines and sum(m for _, t, m in lines if t == "debe") == sum(m for _, t, m in lines if t == "haber"):
                posted = await engine.post(fecha_emision, f"Compra {invoice_num}", "supplier_invoice", inv.id, lines)
                if posted:
                    je_id = (await db.execute(
                        text("SELECT id FROM accounting_entries WHERE referencia_tipo = 'supplier_invoice' AND referencia_id = :rid LIMIT 1"),
                        {"rid": inv.id},
                    )).scalar()
                    if je_id:
                        inv.journal_entry_id = je_id
        except Exception as je_err:
            logger.warning("No se pudo postear asiento de compra %s: %s", inv.id, je_err)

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

    estricto = await regla_empresa(db, receipt.company_id, CONTROL_ESTRICTO)
    if estricto and (pago := (await db.execute(
        text("SELECT numero_factura FROM supplier_invoices WHERE receipt_id = :rid AND estado <> 'anulada' AND saldo_pendiente <> total LIMIT 1"),
        {"rid": str(receipt.id)},
    )).scalar()):
        raise ValueError(f"La factura {pago} ya tiene pagos: revertí el pago antes de anular la recepción")

    if await libro.libro_activo(db, receipt.company_id):
        for (inv_id,) in (await db.execute(
            text("SELECT id FROM supplier_invoices WHERE receipt_id = :rid"), {"rid": str(receipt.id)}
        )).fetchall():
            await libro.revertir(db, receipt.company_id, "compra", inv_id)

    for item in receipt.items:
        qty = a_cantidad(item.cantidad_recibida)

        # Con lote cargado la referencia es "lote - recepción"
        lots = (await db.execute(
            select(StockLot).where(
                StockLot.warehouse_id == receipt.warehouse_id,
                StockLot.product_id == item.product_id,
                StockLot.referencia.like(f"%{receipt.numero}") if estricto else StockLot.referencia == receipt.numero,
            )
        )).scalars().all()
        for lot in lots:
            if lot.cantidad_disponible != lot.cantidad:
                raise ValueError(
                    "No se puede anular: parte del stock de esta recepcion ya se vendio o se uso "
                    f"(disponible {lot.cantidad_disponible} de {lot.cantidad})"
                )

        stock_result = await db.execute(
            select(Stock).where(Stock.warehouse_id == receipt.warehouse_id, Stock.product_id == item.product_id).with_for_update()
        )
        stock_obj = stock_result.scalar_one_or_none()
        if estricto and (stock_obj.cantidad if stock_obj else 0) < qty:
            raise ValueError(f"No se puede anular: entraron {qty} y quedan {stock_obj.cantidad if stock_obj else 0} en el depósito")
        if stock_obj:
            stock_obj.cantidad = max(0, stock_obj.cantidad - qty)
            stock_obj.updated_at = datetime.now(timezone.utc)

        for lot in lots:
            await db.delete(lot)

        db.add(InventoryMovement(
            company_id=receipt.company_id,
            warehouse_id=receipt.warehouse_id,
            product_id=item.product_id,
            variant_id=item.variant_id,
            tipo="cancelacion_recepcion",
            cantidad=-qty,
            costo_unitario=item.costo_unitario,
            referencia_type="purchase_receipt",
            referencia_id=receipt.id,
            motivo=f"Anulacion de recepcion {receipt.numero}",
        ))

    if estricto:   # el costo vuelve al de antes, salvo que otra compra ya lo haya cambiado
        await db.execute(text("""
            UPDATE products p SET costo_promedio = h.costo_promedio_anterior,
                   ultimo_costo = COALESCE((SELECT a.ultimo_costo_nuevo FROM product_cost_history a
                       WHERE a.product_id = p.id AND a.referencia_id IS DISTINCT FROM :rid ORDER BY a.fecha DESC LIMIT 1), h.costo_promedio_anterior)
            FROM (SELECT DISTINCT ON (product_id) product_id, costo_promedio_anterior FROM product_cost_history
                  WHERE referencia_id = :rid ORDER BY product_id, existencia_anterior) h
            WHERE p.id = h.product_id AND NOT EXISTS (SELECT 1 FROM product_cost_history x WHERE x.product_id = p.id
                  AND x.fecha > (SELECT MAX(fecha) FROM product_cost_history WHERE referencia_id = :rid))"""), {"rid": receipt.id})

    if receipt.purchase_order_id:
        po_result = await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == receipt.purchase_order_id))
        po = po_result.scalar_one_or_none()
        if po:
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
                select(PurchaseOrderItem).where(PurchaseOrderItem.purchase_order_id == receipt.purchase_order_id)
            )
            po_items = list(items_result.scalars().all())
            all_received = all((i.cantidad_recibida or 0) >= i.cantidad for i in po_items)
            nothing_received = all((i.cantidad_recibida or 0) <= 0 for i in po_items)
            if po.estado != "cancelado":
                po.estado = "completado" if all_received else ("confirmado" if nothing_received else "parcial")

    # Regla 07-13: al cancelar la recepción también se anula su factura a pagar
    await db.execute(
        text("""
            UPDATE supplier_invoices
            SET estado = 'anulada', saldo_pendiente = 0, updated_at = NOW()
            WHERE receipt_id = :rid AND estado <> 'anulada'
        """),
        {"rid": receipt.id},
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
            precio_unitario=taxes["precio_unitario"],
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
                SELECT DATE(s.fecha) as dia, SUM((CASE WHEN si.total < 0 OR s.tipo_comprobante = 'notacredito' THEN -si.cantidad ELSE si.cantidad END)) as total_qty
                FROM sales s
                JOIN sale_items si ON si.sale_id = s.id
                WHERE s.company_id = :cid
                  AND si.product_id = :pid
                  AND s.estado IN ('confirmado', 'completada', 'completado', 'pagado')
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

def calculate_distributor_purchase_quantity(
    current_stock: Decimal,
    pending_orders_qty: Decimal = Decimal("0"),
    reorder_point: Decimal = Decimal("0"),
    pack_multiple: int | float = 1,
    min_order: int | float = 0,
    max_order: int | float = 999999,
    admite_bonificaciones: bool = False,
    regla_bonificacion: dict | None = None,
) -> dict:
    available_stock = current_stock - pending_orders_qty
    deficit = reorder_point - available_stock

    if deficit <= 0:
        return {
            "stock_disponible": available_stock,
            "deficit_neto": Decimal("0"),
            "cantidad_sugerida": Decimal("0"),
            "bultos": 0,
            "bonificacion_sugerida": Decimal("0"),
        }

    suggested_qty = deficit
    pack_multiple = max(1, int(pack_multiple))
    if pack_multiple > 1:
        packs = math.ceil(float(suggested_qty) / pack_multiple)
        suggested_qty = Decimal(str(packs * pack_multiple))
    else:
        packs = int(suggested_qty)

    if min_order > 0 and suggested_qty < Decimal(str(min_order)):
        suggested_qty = Decimal(str(min_order))
        if pack_multiple > 1:
            packs = math.ceil(float(suggested_qty) / pack_multiple)
            suggested_qty = Decimal(str(packs * pack_multiple))
        else:
            packs = int(suggested_qty)

    if max_order > 0 and suggested_qty > Decimal(str(max_order)):
        suggested_qty = Decimal(str(max_order))
        if pack_multiple > 1:
            packs = int(float(suggested_qty) // pack_multiple)
            suggested_qty = Decimal(str(packs * pack_multiple))
        else:
            packs = int(suggested_qty)

    bonus_qty = Decimal("0")
    if admite_bonificaciones and regla_bonificacion:
        cada = regla_bonificacion.get("cada", 0)
        bonifica = regla_bonificacion.get("bonifica", 0)
        if cada > 0 and bonifica > 0:
            veces = int(float(suggested_qty) // cada)
            bonus_qty = Decimal(str(veces * bonifica))

    return {
        "stock_disponible": available_stock,
        "deficit_neto": deficit,
        "cantidad_sugerida": suggested_qty,
        "bultos": packs,
        "bonificacion_sugerida": bonus_qty,
    }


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
                    SELECT DATE(s.fecha) as dia, SUM((CASE WHEN si.total < 0 OR s.tipo_comprobante = 'notacredito' THEN -si.cantidad ELSE si.cantidad END)) as total_qty
                    FROM sales s
                    JOIN sale_items si ON si.sale_id = s.id
                    WHERE s.company_id = :cid
                      AND si.product_id = :pid
                      AND s.estado IN ('confirmado', 'completada', 'completado', 'pagado')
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
            current_stock = Decimal(str(sum(s.cantidad for s in stocks)))

            # Preventa pendiente de Inteliforce / ventas en calle
            pending_orders_res = await db.execute(
                text("""
                    SELECT COALESCE(SUM(soi.cantidad), 0)
                    FROM sales_order_items soi
                    JOIN sales_orders so ON so.id = soi.order_id
                    WHERE so.company_id = :cid
                      AND soi.product_id = :pid
                      AND so.estado IN ('borrador', 'pendiente_aprobacion', 'aprobado', 'en_preparacion', 'listo')
                """),
                {"cid": company_id, "pid": pid},
            )
            pending_orders_qty = Decimal(str(pending_orders_res.scalar() or 0))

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

            # Reglas de proveedor comercial
            admite_bonif = False
            if preferred_supplier:
                supp_res = await db.execute(
                    select(Supplier.admite_bonificaciones).where(Supplier.id == preferred_supplier)
                )
                admite_bonif = bool(supp_res.scalar_one_or_none())

            calc_res = calculate_distributor_purchase_quantity(
                current_stock=current_stock,
                pending_orders_qty=pending_orders_qty,
                reorder_point=reorder_point,
                pack_multiple=multiple,
                min_order=min_order,
                max_order=max_order,
                admite_bonificaciones=admite_bonif,
            )

            if calc_res["cantidad_sugerida"] <= 0:
                continue

            suggested_qty = calc_res["cantidad_sugerida"]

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
    date_part = datetime.now().strftime("%Y%m%d")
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
            precio_unitario=taxes["precio_unitario"],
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

def pedido_por_cobertura(ventas_3m: Decimal, ventas_mes: Decimal, dias_habiles: int, dia_mes: int, dias_pedido: int,
                        stock: Decimal, por_caja: Decimal) -> tuple[Decimal, Decimal, int]:
    """La cuenta del pedido sugerido del sistema anterior. Devuelve (venta diaria, unidades, cajas).

    La venta diaria sale de los tres meses cerrados; si no hubo, del mes en curso. Se pide lo que falta para cubrir los
    días pedidos, siempre en cajas enteras; un producto que se vende y está en cero pide al menos una caja."""
    vendido, dias = (ventas_3m, dias_habiles) if ventas_3m else (ventas_mes, dia_mes)
    caja = por_caja if por_caja and por_caja > 0 else Decimal(1)
    diaria = (vendido / Decimal(max(dias, 1))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    falta = max(Decimal(0), diaria * dias_pedido - stock)
    if stock == 0 and vendido > 0 and falta < 1:
        falta = Decimal(1)
    cajas = math.ceil(falta / caja)
    return diaria, cajas * caja, cajas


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
    limit: int = 500,
    metodo: str | None = None,
    warehouse_id: str | None = None,
) -> dict:
    cid = company_id
    # "cobertura": la cuenta del sistema anterior; "inteligente": demanda reciente con stock de seguridad y factores
    metodo = metodo or ("cobertura" if await regla_empresa(db, company_id, CONTROL_ESTRICTO) else "inteligente")
    dias_hist = max(dias_historial_ventas, 7)
    
    # Etiquetas de los 4 meses anteriores en español (cronológico: M-4, M-3, M-2, M-1)
    month_names_es = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Set", "Oct", "Nov", "Dic"]
    today = datetime.now(ZoneInfo("America/Asuncion")).date()
    # como el sistema anterior: del primer día de hace tres meses al último del mes pasado, menos 12 domingos
    fin_mes = today.replace(day=1) - timedelta(days=1)
    ini_3m = (fin_mes.replace(day=1) - timedelta(days=1)).replace(day=1)
    ini_3m = (ini_3m - timedelta(days=1)).replace(day=1)
    dias_habiles = (fin_mes - ini_3m).days - 12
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
    
    where_clauses = ["p.company_id = :cid", "p.activo = true", "p.nombre NOT LIKE 'Producto legacy #%'"]
    params: dict = {"cid": cid, "days": dias_hist, "limit": limit}
    if metodo == "cobertura":
        where_clauses.append("p.tipo <> 'servicio'")
    dep_stock = dep_venta = ""
    if warehouse_id:
        params["wid"] = warehouse_id
        dep_stock, dep_venta = "WHERE warehouse_id = :wid", "AND s.warehouse_id = :wid"
    
    if supplier_id:
        params["supplier_id"] = supplier_id
        where_clauses.append("""
            (
                p.supplier_id = :supplier_id
                OR last_sup.last_sup_id = :supplier_id
                OR EXISTS (
                    SELECT 1 FROM purchase_order_items poi2
                    JOIN purchase_orders po2 ON po2.id = poi2.purchase_order_id
                    WHERE po2.supplier_id = :supplier_id AND poi2.product_id = p.id
                )
                OR EXISTS (
                    SELECT 1 FROM supplier_price_history sph2
                    WHERE sph2.supplier_id = :supplier_id AND sph2.product_id = p.id
                )
            )
        """)
        
    if categoria_id:
        params["cat_id"] = categoria_id
        where_clauses.append("p.categoria_id = :cat_id")
        
    if search and search.strip():
        params["search"] = f"%{search.strip()}%"
        where_clauses.append("(p.nombre ILIKE :search OR p.sku ILIKE :search OR p.codigo_barra ILIKE :search)")

    sql = f"""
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
            COALESCE(p.supplier_id, last_sup.last_sup_id) as last_sup_id,
            COALESCE(p_sup.razon_social, last_sup.last_sup_name) as last_sup_name,
            COALESCE(p.unidades_por_caja, 1) as por_caja,
            COALESCE(stk.reservado, 0) as reservado
        FROM products p
        LEFT JOIN suppliers p_sup ON p_sup.id = p.supplier_id
        LEFT JOIN (
            SELECT product_id, SUM(cantidad) as total_stock, SUM(cantidad_reservada) as reservado
            FROM stock
            {dep_stock}
            GROUP BY product_id
        ) stk ON stk.product_id = p.id
        LEFT JOIN (
            SELECT si.product_id, SUM((CASE WHEN si.total < 0 OR s.tipo_comprobante = 'notacredito' THEN -si.cantidad ELSE si.cantidad END)) as total_vendido
            FROM sale_items si
            JOIN sales s ON s.id = si.sale_id
            WHERE s.company_id = :cid
              AND s.estado IN ('confirmado', 'completada', 'completado', 'pagado')
              {dep_venta}
              AND s.fecha >= NOW() - make_interval(days => :days)
            GROUP BY si.product_id
        ) sales ON sales.product_id = p.id
        LEFT JOIN (
            SELECT 
                si.product_id,
                SUM(CASE WHEN s.fecha >= DATE_TRUNC('month', NOW()) THEN (CASE WHEN si.total < 0 OR s.tipo_comprobante = 'notacredito' THEN -si.cantidad ELSE si.cantidad END) ELSE 0 END) as v_mes_actual,
                SUM(CASE WHEN s.fecha >= DATE_TRUNC('month', NOW() - INTERVAL '1 month') AND s.fecha < DATE_TRUNC('month', NOW()) THEN (CASE WHEN si.total < 0 OR s.tipo_comprobante = 'notacredito' THEN -si.cantidad ELSE si.cantidad END) ELSE 0 END) as v_m1,
                SUM(CASE WHEN s.fecha >= DATE_TRUNC('month', NOW() - INTERVAL '2 month') AND s.fecha < DATE_TRUNC('month', NOW() - INTERVAL '1 month') THEN (CASE WHEN si.total < 0 OR s.tipo_comprobante = 'notacredito' THEN -si.cantidad ELSE si.cantidad END) ELSE 0 END) as v_m2,
                SUM(CASE WHEN s.fecha >= DATE_TRUNC('month', NOW() - INTERVAL '3 month') AND s.fecha < DATE_TRUNC('month', NOW() - INTERVAL '2 month') THEN (CASE WHEN si.total < 0 OR s.tipo_comprobante = 'notacredito' THEN -si.cantidad ELSE si.cantidad END) ELSE 0 END) as v_m3,
                SUM(CASE WHEN s.fecha >= DATE_TRUNC('month', NOW() - INTERVAL '4 month') AND s.fecha < DATE_TRUNC('month', NOW() - INTERVAL '3 month') THEN (CASE WHEN si.total < 0 OR s.tipo_comprobante = 'notacredito' THEN -si.cantidad ELSE si.cantidad END) ELSE 0 END) as v_m4,
                SUM(CASE WHEN (COALESCE(si.descuento_monto, 0) > 0 OR COALESCE(si.descuento_pct, 0) > 0) AND s.fecha >= DATE_TRUNC('month', NOW() - INTERVAL '4 month') THEN (CASE WHEN si.total < 0 OR s.tipo_comprobante = 'notacredito' THEN -si.cantidad ELSE si.cantidad END) ELSE 0 END) as v_promo_qty
            FROM sale_items si
            JOIN sales s ON s.id = si.sale_id
            WHERE s.company_id = :cid
              AND s.estado IN ('confirmado', 'completada', 'completado', 'pagado')
              {dep_venta}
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
            SELECT DISTINCT ON (poi_last.product_id)
                poi_last.product_id,
                po_last.supplier_id as last_sup_id,
                sup_last.razon_social as last_sup_name
            FROM purchase_order_items poi_last
            JOIN purchase_orders po_last ON po_last.id = poi_last.purchase_order_id
            JOIN suppliers sup_last ON sup_last.id = po_last.supplier_id
            WHERE po_last.company_id = :cid
            ORDER BY poi_last.product_id, po_last.fecha DESC
        ) last_sup ON last_sup.product_id = p.id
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
        LIMIT :limit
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
        costo_prom = Decimal(str(r[5]))
        costo_ult = Decimal(str(r[6]))
        costo_est = Decimal(str(r[7]))
        costo_unit = costo_ult if costo_ult > 0 else (costo_est if costo_est > 0 else costo_prom)
        iva_tasa = Decimal(str(r[8]))
        stock_actual = Decimal(str(r[10]))
        ventas_periodo = Decimal(str(r[11]))
        stock_en_transito = Decimal(str(r[12]))
        
        vm_actual = float(r[13])
        vm1 = float(r[14])
        vm2 = float(r[15])
        vm3 = float(r[16])
        vm4 = float(r[17])
        v_promo_qty = float(r[18])
        en_promo_flag = bool(r[19])
        ultimo_proveedor_id = str(r[20]) if r[20] else None
        ultimo_proveedor_nombre = str(r[21]) if r[21] else None
        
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
        por_caja, cajas = Decimal(str(r[22])), None
        if metodo == "cobertura":
            mult, promo_info = Decimal("1.0"), None
            explicaciones = [f"Venta de los 3 meses cerrados en {dias_habiles} días de trabajo, para {dias_cobertura} días, en cajas enteras"]
            demanda_diaria_base, pedido, cajas = pedido_por_cobertura(
                sum(Decimal(str(v)) for v in r[14:17]), Decimal(str(r[13])), dias_habiles, today.day, dias_cobertura, stock_actual, por_caja)
            demanda_ajustada = demanda_diaria_base
        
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

        # Días de stock restantes (autonomía basada en stock físico real)
        if demanda_ajustada > Decimal("0.001"):
            dias_restantes = (stock_actual / demanda_ajustada).quantize(Decimal("0.1"))
        else:
            dias_restantes = Decimal("999.0") if stock_actual > 0 else Decimal("0.0")
            
        dias_totales_objetivo = Decimal(str(dias_cobertura + (0 if metodo == "cobertura" else lead_time_dias)))
        target_stock = (demanda_ajustada * dias_totales_objetivo).quantize(Decimal("1"), rounding=ROUND_HALF_UP)

        if metodo == "cobertura" and demanda_ajustada <= 0:  # nadie lo compra: que esté en cero no es un quiebre
            autonomia_estado = "sobrestock" if stock_actual > 0 else "optimo"
        elif stock_actual <= 0 or stock_actual <= (demanda_ajustada * lead_time_dec) or stock_actual <= stock_seguridad:
            autonomia_estado = "critico"
            total_quiebres += 1
        elif stock_actual <= punto_reorden:
            autonomia_estado = "bajo"
            total_bajos += 1
        elif stock_actual <= target_stock:
            autonomia_estado = "optimo"
        else:
            autonomia_estado = "sobrestock"
            
        if solo_quiebre_o_bajo and autonomia_estado not in ("critico", "bajo"):
            continue
            
        # Cantidad sugerida: basada puramente en stock físico en góndola/depósito
        deficit = max(Decimal("0"), target_stock - stock_actual)
        cantidad_sugerida = deficit
        
        if metodo == "cobertura":
            cantidad_sugerida = pedido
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
            "stock_actual": float(stock_actual),
            "stock_en_transito": float(stock_en_transito),
            "ventas_periodo": float(ventas_periodo),
            "ventas_mes_actual": vm_actual,
            "ventas_mes_1": vm1,
            "ventas_mes_2": vm2,
            "ventas_mes_3": vm3,
            "ventas_mes_4": vm4,
            "costo_promedio": float(costo_prom),
            "ultimo_costo": float(costo_ult),
            "variacion_costo_pct": var_costo_pct,
            "pulso_tendencia": pulso_tendencia,
            "tiene_promocion_detectada": tiene_promo,
            "promocion_info": promo_info,
            "ultimo_proveedor_id": ultimo_proveedor_id,
            "ultimo_proveedor_nombre": ultimo_proveedor_nombre,
            "demanda_diaria_base": float(demanda_diaria_base),
            "multiplicador_estacional": float(mult),
            "demanda_diaria_ajustada": float(demanda_ajustada),
            "dias_stock_restantes": float(dias_restantes),
            "autonomia_estado": autonomia_estado,
            "stock_seguridad": float(stock_seguridad),
            "punto_reorden": float(punto_reorden),
            "target_stock": float(target_stock),
            "cantidad_sugerida": float(cantidad_sugerida),
            "unidades_por_caja": float(por_caja),
            "cajas_sugeridas": cajas,
            "stock_reservado": float(r[23]),
            "costo_unitario_estimado": float(costo_unit),
            "subtotal_estimado": float(subtotal_item),
            "iva_tasa": float(iva_tasa or 10),
            "explicacion_ia": explicacion_texto,
            "generada_automaticamente": True,
        })
        
    return {
        "metodo": metodo,
        "total_evaluados": len(rows),
        "total_quiebres": total_quiebres,
        "total_bajos": total_bajos,
        "total_sugeridos": total_sugeridos,
        "monto_total_estimado": float(monto_total_estimado),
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
    company_id: Optional[str] = None,
    estado: Optional[str] = None,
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


def compute_weighted_average_cost(
    exist_total: Decimal,
    pp_ant: Decimal,
    qty: Decimal,
    costo_neto_sin_iva: Decimal,
) -> Decimal:
    """Reglas 07-08 / 06-03 / 07-12: promedio ponderado GLOBAL (todos los depósitos), sin IVA.
    - qty <= 0 (NC / devolución / salida): no cambia el promedio.
    - exist_total = 0: toma el costo neto nuevo.
    - exist_total < 0: conserva el promedio anterior (asi lo hace el legacy: 792 de 792 en 2025-26).
    """
    ex = Decimal(str(exist_total or 0))
    pp = Decimal(str(pp_ant or 0))
    q = Decimal(str(qty or 0))
    cn = Decimal(str(costo_neto_sin_iva or 0))
    if q <= 0:
        return pp
    if ex == 0:
        return gs(cn)
    if ex < 0:
        return pp
    return gs((ex * pp + q * cn) / (ex + q))


async def list_supplier_timbrados(
    db: AsyncSession, company_id: str, supplier_id: str, only_active: bool = False
) -> list[dict]:
    where = ["company_id = :cid", "supplier_id = :sid"]
    if only_active:
        where.append("activo = true AND fecha_fin >= CURRENT_DATE")
    res = await db.execute(
        text(f"""
            SELECT id, company_id, supplier_id, timbrado, fecha_inicio, fecha_fin, activo, created_at
            FROM supplier_timbrados
            WHERE {' AND '.join(where)}
            ORDER BY fecha_fin DESC, created_at DESC
        """),
        {"cid": company_id, "sid": supplier_id},
    )
    return [dict(r._mapping) for r in res.fetchall()]


async def create_supplier_timbrado(
    db: AsyncSession, company_id: str, supplier_id: str, body: dict
) -> dict:
    timbrado = (body.get("timbrado") or "").strip()
    f_fin_raw = body.get("fecha_fin")
    f_ini_raw = body.get("fecha_inicio")
    if not timbrado or not f_fin_raw:
        raise ValueError("timbrado y fecha_fin son obligatorios")
    f_fin = date.fromisoformat(str(f_fin_raw))
    f_ini = date.fromisoformat(str(f_ini_raw)) if f_ini_raw else None
    activo = bool(body.get("activo", True)) and (f_fin >= date.today())
    res = await db.execute(
        text("""
            INSERT INTO supplier_timbrados (company_id, supplier_id, timbrado, fecha_inicio, fecha_fin, activo)
            VALUES (:cid, :sid, :timb, :fini, :ffin, :act)
            RETURNING id, company_id, supplier_id, timbrado, fecha_inicio, fecha_fin, activo, created_at
        """),
        {"cid": company_id, "sid": supplier_id, "timb": timbrado, "fini": f_ini, "ffin": f_fin, "act": activo},
    )
    row = res.first()
    await db.commit()
    return dict(row._mapping)


async def create_direct_purchase_invoice(
    db: AsyncSession, company_id: str, body: dict, user_id: str | None = None
) -> dict:
    """Reglas 07-01..07-06, 07-12, 07-14, 07-15, 07-20:
    Carga directa de factura de proveedor (1 paso): valida timbrado vigente, cuadre <= 10 Gs,
    unicidad, cajas/unidades, NC negativas (sin superar stock), gastos con cuenta contable y asiento."""
    supplier_id = body.get("supplier_id")
    warehouse_id = body.get("warehouse_id")
    numero_factura = (body.get("numero_factura") or "").strip()
    timbrado = (body.get("timbrado") or "").strip()
    tipo_comprobante = (body.get("tipo_comprobante") or "factura").strip().lower()
    f_doc_raw = body.get("fecha_documento")
    items = body.get("items") or []

    if not supplier_id or not numero_factura or not timbrado or not f_doc_raw:
        raise ValueError("supplier_id, numero_factura, timbrado y fecha_documento son obligatorios")
    fecha_doc = date.fromisoformat(str(f_doc_raw))
    fecha_reg = date.fromisoformat(str(body["fecha_registro"])) if body.get("fecha_registro") else date.today()
    vence = date.fromisoformat(str(body["fecha_vencimiento"])) if body.get("fecha_vencimiento") else None
    if vence and vence < fecha_doc:
        raise ValueError("El vencimiento no puede ser anterior a la fecha del documento")
    # Descuento que el proveedor factura aparte (PARESA): no baja el costo, va a su cuenta de descuentos obtenidos
    desc_aparte = bool(body.get("descuento_aparte"))

    # 1. Timbrado obligatorio y vigente (07-03)
    t_row = (await db.execute(
        text("""
            SELECT id, fecha_fin, activo FROM supplier_timbrados
            WHERE company_id = :cid AND supplier_id = :sid AND timbrado = :timb
            ORDER BY fecha_fin DESC LIMIT 1
        """),
        {"cid": company_id, "sid": str(supplier_id), "timb": timbrado},
    )).first()
    if not t_row:
        raise ValueError(f"El timbrado {timbrado} no está registrado para este proveedor")
    # Vale el que regia a la fecha del documento, aunque hoy ya haya vencido; dado de baja a mano, no
    # El legacy los acepta (PARESA factura con uno que figura vencido desde 2025): entra solo si se confirma
    vencido = (t_row.fecha_fin and t_row.fecha_fin < fecha_doc) or (not t_row.activo and t_row.fecha_fin >= date.today())
    if vencido and not body.get("confirmar_timbrado"):
        raise ValueError(f"El timbrado {timbrado} está vencido o inactivo (vence {t_row.fecha_fin})")

    # 2. Duplicado (07-04): permite factura + nota_credito/anulación con mismo número
    dup = (await db.execute(
        text("""
            SELECT id FROM supplier_invoices
            WHERE company_id = :cid AND supplier_id = :sid AND timbrado = :timb
              AND numero_factura = :num AND tipo_comprobante = :tipo AND estado <> 'anulada'
            LIMIT 1
        """),
        {"cid": company_id, "sid": str(supplier_id), "timb": timbrado, "num": numero_factura, "tipo": tipo_comprobante},
    )).first()
    if dup:
        raise FileExistsError(f"Ya existe {tipo_comprobante} {numero_factura} (timbrado {timbrado}) para este proveedor")

    # 3. Normalizar ítems (07-06 servicios con cuenta contable, 07-20 cajas->unidades)
    if not items:
        raise ValueError("Debe ingresar al menos una línea en la compra")
    cab = {t: gs(body.get(k) or 0) for t, k in ((0, "total_exenta"), (5, "total_gravada_5"), (10, "total_gravada_10"))}
    header_total = sum(cab.values())
    if tipo_comprobante == "nota_credito" and header_total > 0:
        cab = {t: -m for t, m in cab.items()}
        header_total = -header_total
    norm_items = []
    det = {0: Decimal(0), 5: Decimal(0), 10: Decimal(0)}
    cuentas: dict[tuple, Decimal] = {}  # (cuenta, tasa) -> importe con IVA
    for it in items:
        # Como viene en la factura: tantos bultos de tantas unidades, precio y descuento por bulto
        upe = Decimal(str(it.get("unidades_empaque") or 1))
        qty = Decimal(de_bultos(it.get("cantidad"), upe))
        precio = Decimal(str(it.get("precio_unitario") or 0)) / upe
        if it.get("total") is not None and qty:  # el importe impreso en la linea manda sobre precio x cantidad
            desc = precio - abs(Decimal(str(it["total"])) / qty)
        elif it.get("descuento_monto"):
            desc = Decimal(str(it["descuento_monto"])) / upe
        else:
            desc = precio * Decimal(str(it.get("descuento_pct") or 0)) / 100
        tasa = int(Decimal(str(it.get("iva_tasa") if it.get("iva_tasa") is not None else 10)))
        if tasa not in det:
            raise ValueError(f"Tasa de IVA inválida: {tasa}")
        pid = it.get("product_id")
        prod = await db.get(Product, uuid.UUID(str(pid))) if pid else None
        is_service = (tipo_comprobante == "gasto") or (prod is None) or (getattr(prod, "tipo", "") == "servicio")
        cuenta = (it.get("account_code") or getattr(prod, "cuenta_servicio", None) or "").strip() or None
        if is_service and not cuenta:
            raise ValueError("Las líneas de gasto o servicio requieren cuenta contable (account_code)"
                             + (f": {prod.nombre}" if prod else ""))
        if qty == 0:
            raise ValueError("Hay una línea sin cantidad")
        if not is_service and not warehouse_id:
            raise ValueError("Falta el depósito al que entra la mercadería")
        if tipo_comprobante == "nota_credito" and qty > 0:
            qty = -qty
        signo = -1 if qty < 0 else 1
        importe = lambda unit: gs(round(abs(qty) * unit, 4)) * signo  # el round quita la basura de dividir por bulto
        sub = importe(precio - desc)
        det[tasa] += sub
        if not is_service:
            cuenta = "mercaderias_exentas" if tasa == 0 else "mercaderias_gravadas"
        cuentas[(cuenta, tasa)] = cuentas.get((cuenta, tasa), 0) + sub
        if desc_aparte and desc:
            aparte = importe(precio) - sub
            cuentas[(cuenta, tasa)] += aparte
            cuentas[("compras_descuento_gonzalito", tasa)] = cuentas.get(("compras_descuento_gonzalito", tasa), 0) - aparte
        costo = precio if desc_aparte else sub / qty
        norm_items.append({
            "product": prod,
            "product_id": prod.id if prod else None,
            "qty": qty,
            "precio_bruto": precio,
            "neto_unit": costo,
            "descuento_pct": round(desc * 100 / precio, 2) if precio else Decimal(0),
            "iva_tasa": Decimal(tasa),
            "subtotal": sub,
            "is_service": is_service,
        })
    detail_total = sum(det.values())

    # 4. Cuadre cabecera vs detalle (07-02): 10 Gs, o 1 Gs por línea porque cada una se redondea hacia arriba
    tolerancia = max(10, len(items))
    if header_total == 0 and abs(detail_total) > tolerancia:
        raise ValueError("Faltan los totales de la factura (exentas, gravado 5% y gravado 10%): sin ellos no se puede controlar el detalle")
    for t in det:
        if abs(cab[t] - det[t]) > tolerancia:
            raise ValueError(f"Descuadre en {f'IVA {t}%' if t else 'exentas'}: la factura dice {cab[t]} y el detalle suma {det[t]} "
                             f"(tolerancia de {tolerancia} Gs)")
    # Manda el total del proveedor; el IVA sale de sus totales y no de sumar lineas redondeadas
    def _iva(monto, tasa):
        return iva_incluido(abs(monto), tasa) * (-1 if monto < 0 else 1) if tasa else Decimal(0)
    total = header_total
    iva_10, iva_5 = _iva(cab[10], 10), _iva(cab[5], 5)
    asiento_lineas: list[dict] = [{"cuenta": c, "monto": int(m - _iva(m, t))} for (c, t), m in cuentas.items()]
    resto = int(total - iva_10 - iva_5) - sum(x["monto"] for x in asiento_lineas)
    max(asiento_lineas, key=lambda x: abs(x["monto"]))["monto"] += resto

    # 5. Stock & costo promedio ponderado global (07-07, 07-08, 07-12)
    inv_id = uuid.uuid4()
    for ni in norm_items:
        if ni["is_service"] or not ni["product_id"] or not warehouse_id:
            continue
        qty_int = a_cantidad(ni["qty"])
        if qty_int == 0:
            continue
        st = (await db.execute(
            select(Stock).where(
                Stock.warehouse_id == uuid.UUID(str(warehouse_id)),
                Stock.product_id == ni["product_id"],
            ).with_for_update()
        )).scalar_one_or_none()
        # Nota de credito por mercaderia que nunca llego: el legacy la acepta sin existencia; aca se confirma
        if qty_int < 0 and (not st or st.cantidad < abs(qty_int)) and not body.get("confirmar_sin_existencia"):
            raise ValueError(
                f"Se devuelve más que la existencia actual de {ni['product'].nombre} ({st.cantidad if st else 0})"
            )
        exist_total = Decimal(str((await db.execute(
            text("SELECT COALESCE(SUM(cantidad), 0) FROM stock WHERE product_id = :pid"),
            {"pid": ni["product_id"]},
        )).scalar() or 0))
        divisor = 1 + ni["iva_tasa"] / 100
        costo_bruto_neto_iva = gs(round(ni["precio_bruto"] / divisor, 4))
        costo_exacto = round(ni["neto_unit"] / divisor, 4)  # el promedio pondera el exacto y redondea una sola vez
        costo_neto_sin_iva = gs(costo_exacto)
        prod = ni["product"]
        pp_ant = Decimal(str(prod.costo_promedio or 0))
        if qty_int > 0:
            pp_nuevo = compute_weighted_average_cost(exist_total, pp_ant, Decimal(str(qty_int)), costo_exacto)
            prod.ultimo_costo = costo_bruto_neto_iva
            prod.costo_promedio = pp_nuevo
            await db.execute(
                text("""
                    INSERT INTO product_cost_history
                        (company_id, product_id, existencia_anterior, costo_promedio_anterior,
                         cantidad_entrada, costo_neto_entrada, costo_promedio_nuevo, ultimo_costo_nuevo,
                         referencia_type, referencia_id, user_id)
                    VALUES (:cid, :pid, :ex, :pp, :q, :cn, :pn, :un, 'direct_invoice', :rid, :uid)
                """),
                {
                    "cid": company_id, "pid": prod.id, "ex": float(exist_total),
                    "pp": float(pp_ant), "q": float(qty_int), "cn": float(costo_neto_sin_iva),
                    "pn": float(pp_nuevo), "un": float(costo_bruto_neto_iva), "rid": inv_id, "uid": user_id,
                },
            )
        if not st:
            st = Stock(
                warehouse_id=uuid.UUID(str(warehouse_id)),
                product_id=ni["product_id"],
                cantidad=0,
                costo_unitario=costo_neto_sin_iva,
            )
            db.add(st)
            await db.flush()
        st.cantidad += qty_int
        st.updated_at = datetime.now(timezone.utc)
        db.add(InventoryMovement(
            company_id=uuid.UUID(str(company_id)),
            warehouse_id=uuid.UUID(str(warehouse_id)),
            product_id=ni["product_id"],
            tipo="entrada_compra" if qty_int > 0 else "devolucion_compra",
            cantidad=qty_int,
            costo_unitario=costo_neto_sin_iva,
            referencia_type="supplier_invoice_direct",
            motivo=f"Compra directa {numero_factura}",
            user_id=uuid.UUID(str(user_id)) if user_id else None,
        ))

    # 6. La compra con sus lineas, igual que las del legacy: de ahi leen el libro de IVA y los informes de compras
    sup = await db.get(Supplier, uuid.UUID(str(supplier_id)))
    plazo_dias = sup.plazo_pago_dias if (sup and sup.plazo_pago_dias is not None) else 0
    vence = vence or fecha_doc + timedelta(days=plazo_dias)
    uid = uuid.UUID(str(user_id)) if user_id else None
    po = PurchaseOrder(
        id=uuid.uuid4(), company_id=uuid.UUID(str(company_id)), supplier_id=uuid.UUID(str(supplier_id)),
        numero=await generate_po_number(db, "FC"), numero_factura=numero_factura, timbrado=timbrado,
        fecha_documento=fecha_doc, fecha=datetime.combine(fecha_reg, datetime.now().time()).astimezone(), estado="recibido", moneda="PYG",
        subtotal=total - iva_10 - iva_5, iva_10=iva_10, iva_5=iva_5, base_gravada_10=cab[10] - iva_10,
        base_gravada_5=cab[5] - iva_5, base_exenta=cab[0], total=total, ajuste_redondeo=total - detail_total,
        observaciones=(body.get("concepto") or f"{tipo_comprobante} {numero_factura}") + (" · timbrado vencido, confirmado" if vencido else ""), user_id=uid,
    )
    db.add(po)
    for ni in norm_items:
        if ni["product_id"]:
            db.add(PurchaseOrderItem(
                purchase_order_id=po.id, product_id=ni["product_id"], cantidad=ni["qty"], cantidad_recibida=ni["qty"],
                precio_unitario=gs(ni["precio_bruto"]), descuento_pct=ni["descuento_pct"], iva_tasa=ni["iva_tasa"],
                total=ni["subtotal"], warehouse_id=uuid.UUID(str(warehouse_id)) if warehouse_id else None,
            ))

    # 7. La deuda (saldo negativo permitido en NC 07-12; plazo 0 si no tiene 07-09)
    inv = SupplierInvoice(
        id=inv_id,
        company_id=uuid.UUID(str(company_id)),
        supplier_id=uuid.UUID(str(supplier_id)),
        purchase_order_id=po.id,
        numero_factura=numero_factura,
        timbrado=timbrado,
        fecha_emision=fecha_doc,
        fecha_recepcion=fecha_reg,
        fecha_vencimiento=vence,
        subtotal=total - iva_10 - iva_5,
        descuento=Decimal("0"),
        iva_10=iva_10,
        iva_5=iva_5,
        total=total,
        saldo_pendiente=total,
        moneda="PYG",
        tipo_cambio=Decimal("1"),
        condicion="credito" if vence > fecha_doc else "contado",
        tipo_comprobante=tipo_comprobante,
        estado="pendiente",
        concepto=body.get("concepto") or f"Compra directa {numero_factura}",
        created_by=uid,
    )
    db.add(inv)
    await db.flush()
    if await libro.libro_activo(db, inv.company_id):
        await db.execute(
            text("UPDATE supplier_invoices SET asiento_lineas = CAST(:l AS jsonb) WHERE id = :i"),
            {"l": json.dumps(asiento_lineas), "i": str(inv.id)},
        )
        await libro.asentar_compra(db, inv.id)
    return {
        "id": str(inv.id),
        "numero_factura": inv.numero_factura,
        "timbrado": inv.timbrado,
        "tipo_comprobante": inv.tipo_comprobante,
        "total": int(inv.total),
        "saldo_pendiente": int(inv.saldo_pendiente),
        "fecha_vencimiento": str(inv.fecha_vencimiento),
    }
