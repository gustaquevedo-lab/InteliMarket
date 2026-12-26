import math
from decimal import Decimal
from datetime import datetime, timezone
import uuid

from sqlalchemy import select, text, func
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.sales_orders.models import SalesOrder, SalesOrderItem
from api.src.sales_orders.schemas import SalesOrderCreate, SalesOrderUpdate
from api.src.customers.models import Customer
from api.src.products.models import Product
from api.src.inventory.models import Stock
from api.src.distribuidora.pricing_policy import resolve_customer_product_prices

RESERVED_STATES = ("borrador", "pendiente_aprobacion", "aprobado", "en_preparacion", "listo")


async def _attach_customers(db: AsyncSession, orders: list[SalesOrder]) -> list[SalesOrder]:
    customer_ids = {o.customer_id for o in orders if o.customer_id}
    if not customer_ids:
        return orders
    result = await db.execute(select(Customer).where(Customer.id.in_(customer_ids)))
    customers_by_id = {c.id: c for c in result.scalars().all()}
    for o in orders:
        c = customers_by_id.get(o.customer_id)
        o.customer = (
            {"id": c.id, "razon_social": c.razon_social, "ruc": c.ruc, "ci": c.ci} if c else None
        )
    return orders


def _calculate_taxes(item: dict) -> dict:
    # Mismo cálculo que ventas: guaraníes enteros hacia arriba en cada paso, precio con IVA incluido.
    from api.src.sales.service import calculate_taxes
    return calculate_taxes(item)


async def generate_order_number(db: AsyncSession, company_id: str) -> str:
    """Regla 01-18: secuencia propia PV-YYYYMMDD-NNNNNN, ignorando 'F3018688' y 'P<hex>' migrados."""
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    try:
        await db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext('so_seq:' || :cid))"),
            {"cid": str(company_id)},
        )
    except Exception:
        pass
    res = await db.execute(
        text(
            "SELECT COALESCE(MAX(CAST(split_part(numero, '-', 3) AS BIGINT)), 0) "
            "FROM sales_orders "
            "WHERE company_id = :cid AND numero ~ '^PV-[0-9]{8}-[0-9]+$'"
        ),
        {"cid": str(company_id)},
    )
    max_seq = int(res.scalar() or 0)
    return f"PV-{date_part}-{max_seq + 1:06d}"


async def reserve_stock_for_order(db: AsyncSession, warehouse_id: uuid.UUID, items_qty: dict[uuid.UUID, Decimal]) -> None:
    """Regla 01-02: reserva stock en `stock.cantidad_reservada` sin descontar `stock.cantidad`."""
    if not items_qty:
        return
    product_ids = list(items_qty.keys())
    res = await db.execute(
        select(Stock)
        .where(Stock.warehouse_id == warehouse_id, Stock.product_id.in_(product_ids))
        .with_for_update()
    )
    stock_by_prod = {s.product_id: s for s in res.scalars().all()}
    for pid, qty in items_qty.items():
        qty_int = int(math.ceil(float(qty)))
        if qty_int <= 0:
            continue
        st = stock_by_prod.get(pid)
        if not st:
            raise ValueError(f"Stock disponible insuficiente para producto {pid}: disponible=0, solicitado={qty_int}")
        disponible = max(0, int(st.cantidad or 0) - int(st.cantidad_reservada or 0))
        if disponible < qty_int:
            raise ValueError(
                f"Stock disponible insuficiente para producto {pid}: disponible={disponible}, solicitado={qty_int}"
            )
    for pid, qty in items_qty.items():
        qty_int = int(math.ceil(float(qty)))
        if qty_int <= 0:
            continue
        st = stock_by_prod[pid]
        st.cantidad_reservada = int(st.cantidad_reservada or 0) + qty_int


async def release_stock_for_order(db: AsyncSession, order: SalesOrder) -> None:
    """Regla 01-02: libera `stock.cantidad_reservada` (piso 0) al cancelar, rechazar o facturar."""
    if not order.warehouse_id:
        return
    items_res = await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))
    qty_by_prod: dict[uuid.UUID, int] = {}
    for it in items_res.scalars().all():
        qty_by_prod[it.product_id] = qty_by_prod.get(it.product_id, 0) + int(math.ceil(float(it.cantidad or 0)))
    if not qty_by_prod:
        return
    res = await db.execute(
        select(Stock)
        .where(Stock.warehouse_id == order.warehouse_id, Stock.product_id.in_(list(qty_by_prod.keys())))
        .with_for_update()
    )
    for st in res.scalars().all():
        liberar = qty_by_prod.get(st.product_id, 0)
        st.cantidad_reservada = max(0, int(st.cantidad_reservada or 0) - liberar)


PLAZOS_DIAS = (8, 15, 30)
PLAZO_MAX_OFICINA = 90


async def validar_plazo(db: AsyncSession, company_id, customer_id, condicion: str | None, plazo_dias: int,
                        libre: bool = False) -> None:
    """Regla 01-16: crédito a 8/15/30 días o al plazo propio del cliente; la oficina (`libre`) escribe cualquier plazo
    hasta 90 días, como en Pedidos.exe (32 y 45 días son de uso diario)."""
    if (condicion or "").lower() != "credito":
        raise ValueError("El plazo de pago solo aplica a pedidos a crédito")
    if plazo_dias in PLAZOS_DIAS or (libre and 1 <= plazo_dias <= PLAZO_MAX_OFICINA):
        return
    cuenta = None
    if customer_id:
        from api.src.credit_accounts.service import get_credit_account_by_customer
        cuenta = await get_credit_account_by_customer(db, str(company_id), str(customer_id))
    if not cuenta or plazo_dias <= 0 or plazo_dias != cuenta.dias_plazo:
        raise ValueError("Plazo no permitido: usar 8, 15, 30 o los días del cliente")


async def create_order(db: AsyncSession, data: SalesOrderCreate, plazo_libre: bool = False) -> SalesOrder:
    # Idempotencia por id determinístico (client_op_id) — regla 01-26
    if data.id is not None:
        existing = (await db.execute(select(SalesOrder).where(SalesOrder.id == data.id))).scalar_one_or_none()
        if existing:
            return existing

    if data.plazo_dias is not None:
        await validar_plazo(db, data.company_id, data.customer_id, data.condicion, data.plazo_dias, plazo_libre)

    # Agregar cantidades por producto para reserva y escalas por cantidad (01-02, 01-04)
    qty_by_product: dict[uuid.UUID, Decimal] = {}
    for item_data in data.items:
        qty_by_product[item_data.product_id] = qty_by_product.get(item_data.product_id, Decimal("0")) + Decimal(str(item_data.cantidad))

    # Precio de servidor por política y escala (01-03, 01-04)
    server_prices: dict[uuid.UUID, Decimal] = {}
    if data.usar_precios_servidor and data.customer_id and qty_by_product:
        server_prices = await resolve_customer_product_prices(db, data.company_id, data.customer_id, qty_by_product)

    # Reservar stock antes de grabar (no toca `stock.cantidad`)
    if data.warehouse_id and qty_by_product:
        await reserve_stock_for_order(db, data.warehouse_id, qty_by_product)

    numero = await generate_order_number(db, str(data.company_id))

    subtotal = Decimal("0")
    descuento_total = Decimal("0")
    base_gravada_10 = Decimal("0")
    base_gravada_5 = Decimal("0")
    base_exenta = Decimal("0")
    iva_10 = Decimal("0")
    iva_5 = Decimal("0")

    order = SalesOrder(
        id=data.id or uuid.uuid4(),
        company_id=data.company_id,
        branch_id=data.branch_id,
        warehouse_id=data.warehouse_id,
        customer_id=data.customer_id,
        numero=numero,
        estado=data.estado or "borrador",
        prioridad=data.prioridad,
        moneda=data.moneda,
        tipo_cambio=data.tipo_cambio,
        condicion=data.condicion,
        plazo_dias=data.plazo_dias,
        fecha_entrega_solicitada=data.fecha_entrega_solicitada,
        observaciones=data.observaciones,
        direccion_entrega=data.direccion_entrega,
        vendedor_id=data.vendedor_id,
        vendedor_codigo=data.vendedor_codigo,
        origen=data.origen or "oficina",
        client_op_id=data.client_op_id,
        retencion_motivo=data.retencion_motivo,
        retencion_detalle=data.retencion_detalle,
        user_id=data.user_id,
    )
    db.add(order)
    await db.flush()

    for item_data in data.items:
        item_dict = item_data.model_dump()
        if item_data.product_id in server_prices:
            item_dict["precio_unitario"] = server_prices[item_data.product_id]
        taxes = _calculate_taxes(item_dict)

        item = SalesOrderItem(
            order_id=order.id,
            product_id=item_data.product_id,
            variant_id=item_data.variant_id,
            descripcion=item_data.descripcion,
            cantidad=item_data.cantidad,
            cantidad_pendiente=item_data.cantidad,
            precio_unitario=taxes["precio_unitario"],
            descuento_unitario=item_data.descuento_unitario or Decimal("0"),
            descuento_pct=item_data.descuento_pct,
            actividad_id=item_data.actividad_id,
            costo_unitario=item_data.costo_unitario,
            iva_tasa=item_data.iva_tasa,
            iva_monto=taxes["iva_monto"],
            total=taxes["total"],
        )
        db.add(item)

        subtotal += taxes["subtotal_bruto"]
        descuento_total += taxes["descuento_monto"]
        tasa = Decimal(str(item_data.iva_tasa))
        if tasa == Decimal("10"):
            base_gravada_10 += taxes["base"]
            iva_10 += taxes["iva_monto"]
        elif tasa == Decimal("5"):
            base_gravada_5 += taxes["base"]
            iva_5 += taxes["iva_monto"]
        else:
            base_exenta += taxes["base"]

    order.subtotal = subtotal
    order.descuento_total = descuento_total
    order.base_gravada_10 = base_gravada_10
    order.base_gravada_5 = base_gravada_5
    order.base_exenta = base_exenta
    order.iva_10 = iva_10
    order.iva_5 = iva_5
    order.total = subtotal - descuento_total

    # Control único de crédito y contado (reglas 02-01, 02-04, 02-06, 02-08, 05-15)
    # Si el pedido no pasa, queda retenido con reserva de stock intacta y entra a la cola de aprobación.
    if data.evaluar_credito and order.customer_id:
        from api.src.credit_accounts.service import (
            evaluate_credit_control,
            get_approval_tiers_config,
            compute_required_approval_level,
            create_approval_request,
        )
        check = await evaluate_credit_control(
            db, str(data.company_id), str(order.customer_id), order.condicion or "contado", order.total
        )
        if not check.get("ok"):
            order.estado = "pendiente_aprobacion"
            prev_motivos = [m.strip() for m in (order.retencion_motivo or "").split(",") if m.strip()]
            codigo = check.get("codigo") or "credito"
            if codigo not in prev_motivos:
                prev_motivos.append(codigo)
                order.retencion_motivo = ", ".join(prev_motivos)
            credito_det = {
                "codigo": codigo,
                "mensaje": check.get("mensaje") or "Retenido por control de crédito",
                "tipo_credito": check.get("tipo_credito"),
                "condicion": order.condicion,
            }
            if isinstance(order.retencion_detalle, dict):
                order.retencion_detalle = {**order.retencion_detalle, "credito": credito_det}
            elif isinstance(order.retencion_detalle, list):
                order.retencion_detalle = order.retencion_detalle + [{"credito": credito_det}]
            else:
                order.retencion_detalle = credito_det

            tiers = await get_approval_tiers_config(db, str(data.company_id))
            exposicion = Decimal(str(check.get("saldo_utilizado") or 0)) + order.total
            nivel_req = compute_required_approval_level(exposicion, check.get("tipo_credito"), tiers)
            await create_approval_request(
                db,
                data.company_id,
                sale_id=None,
                order_id=order.id,
                customer_id=order.customer_id,
                credit_account_id=check.get("credit_account_id"),
                monto=order.total,
                limite_credito=check.get("limite_credito") or Decimal("0"),
                saldo_disponible=check.get("saldo_disponible") or Decimal("0"),
                motivo=codigo,
                detalle=credito_det,
                nivel_requerido=nivel_req,
            )

    await db.commit()
    await db.refresh(order)
    return order


async def get_order(db: AsyncSession, order_id: str) -> SalesOrder | None:
    result = await db.execute(select(SalesOrder).where(SalesOrder.id == uuid.UUID(order_id)))
    return result.scalar_one_or_none()


async def get_order_with_items(db: AsyncSession, order_id: str) -> dict | None:
    order = await get_order(db, order_id)
    if not order:
        return None
    items_result = await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))
    items = list(items_result.scalars().all())
    await _attach_customers(db, [order])

    product_ids = {item.product_id for item in items if item.product_id}
    products_by_id = {}
    if product_ids:
        prod_result = await db.execute(select(Product).where(Product.id.in_(product_ids)))
        products_by_id = {p.id: p for p in prod_result.scalars().all()}
    items_out = []
    for item in items:
        p = products_by_id.get(item.product_id)
        items_out.append({
            **{c.name: getattr(item, c.name) for c in item.__table__.columns},
            "product": {"id": p.id, "nombre": p.nombre, "sku": p.sku} if p else None,
        })

    return {
        **{c.name: getattr(order, c.name) for c in order.__table__.columns},
        "customer": order.customer,
        "items": items_out,
    }


async def list_orders(
    db: AsyncSession,
    company_id: str,
    customer_id: str | None = None,
    estado: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[SalesOrder]:
    query = select(SalesOrder).where(SalesOrder.company_id == company_id)
    if customer_id:
        query = query.where(SalesOrder.customer_id == customer_id)
    if estado:
        query = query.where(SalesOrder.estado == estado)
    query = query.order_by(SalesOrder.fecha.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    orders = list(result.scalars().all())
    await _attach_customers(db, orders)
    return orders


async def update_order(db: AsyncSession, order_id: str, data: SalesOrderUpdate, plazo_libre: bool = False) -> SalesOrder | None:
    order = await get_order(db, order_id)
    if not order or order.estado not in ("borrador", "pendiente_aprobacion"):
        return None

    if data.customer_id is not None:
        order.customer_id = data.customer_id
    if data.plazo_dias is not None:
        await validar_plazo(db, order.company_id, order.customer_id, order.condicion, data.plazo_dias, plazo_libre)
        order.plazo_dias = data.plazo_dias
    if data.fecha_entrega_solicitada is not None:
        order.fecha_entrega_solicitada = data.fecha_entrega_solicitada
    if data.prioridad is not None:
        order.prioridad = data.prioridad
    if data.observaciones is not None:
        order.observaciones = data.observaciones
    if data.direccion_entrega is not None:
        order.direccion_entrega = data.direccion_entrega

    if data.items is not None:
        existing = await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))
        for item in existing.scalars().all():
            await db.delete(item)

        subtotal = descuento_total = base_gravada_10 = base_gravada_5 = base_exenta = iva_10 = iva_5 = Decimal("0")
        for item_data in data.items:
            taxes = _calculate_taxes(item_data.model_dump())
            item = SalesOrderItem(
                order_id=order.id, product_id=item_data.product_id, variant_id=item_data.variant_id,
                descripcion=item_data.descripcion, cantidad=item_data.cantidad, cantidad_pendiente=item_data.cantidad,
                precio_unitario=taxes["precio_unitario"], descuento_pct=item_data.descuento_pct,
                iva_tasa=item_data.iva_tasa, iva_monto=taxes["iva_monto"], total=taxes["total"],
            )
            db.add(item)
            subtotal += taxes["subtotal_bruto"]
            descuento_total += taxes["descuento_monto"]
            tasa = Decimal(str(item_data.iva_tasa))
            if tasa == Decimal("10"):
                base_gravada_10 += taxes["base"]; iva_10 += taxes["iva_monto"]
            elif tasa == Decimal("5"):
                base_gravada_5 += taxes["base"]; iva_5 += taxes["iva_monto"]
            else:
                base_exenta += taxes["base"]

        order.subtotal = subtotal
        order.descuento_total = descuento_total
        order.base_gravada_10 = base_gravada_10
        order.base_gravada_5 = base_gravada_5
        order.base_exenta = base_exenta
        order.iva_10 = iva_10
        order.iva_5 = iva_5
        order.total = subtotal - descuento_total

    order.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(order)
    return order


ORDER_FLOWS = {
    "borrador": ["pendiente_aprobacion", "cancelado"],
    "pendiente_aprobacion": ["aprobado", "rechazado", "borrador"],
    "aprobado": ["en_preparacion", "cancelado"],
    "rechazado": ["borrador", "cancelado"],
    "en_preparacion": ["listo", "cancelado"],
    "listo": ["facturado", "cancelado"],
    "facturado": ["completado", "cancelado"],
    "completado": [],
    "cancelado": [],
}


async def change_order_status(
    db: AsyncSession, order_id: str, estado: str, motivo: str | None = None, aprobado_por: str | None = None
) -> SalesOrder | None:
    order = await get_order(db, order_id)
    if not order:
        return None

    allowed = ORDER_FLOWS.get(order.estado, [])
    if estado not in allowed:
        return None

    prev_estado = order.estado
    if estado in ("cancelado", "rechazado", "facturado") and prev_estado in RESERVED_STATES:
        await release_stock_for_order(db, order)

    order.estado = estado
    if estado == "aprobado":
        order.aprobado_por = uuid.UUID(aprobado_por) if aprobado_por else None
        order.fecha_aprobacion = datetime.now(timezone.utc)
    if estado == "rechazado" and motivo:
        order.rechazado_motivo = motivo
    if estado == "facturado":
        for item in order.items:
            item.cantidad_facturada = item.cantidad
            item.cantidad_pendiente = Decimal("0")
    if estado == "completado":
        for item in order.items:
            item.cantidad_entregada = item.cantidad

    order.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(order)
    return order


async def approve_order(db: AsyncSession, order_id: str, aprobado_por: str) -> SalesOrder | None:
    order = await get_order(db, order_id)
    if not order or order.estado != "pendiente_aprobacion":
        return None
    order.estado = "aprobado"
    order.aprobado_por = uuid.UUID(aprobado_por) if isinstance(aprobado_por, str) else aprobado_por
    order.fecha_aprobacion = datetime.now(timezone.utc)
    order.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(order)
    return order


async def get_orders_kpi(db: AsyncSession, company_id: str) -> dict:
    result = await db.execute(
        select(
            func.count(SalesOrder.id),
            func.count(SalesOrder.id).filter(SalesOrder.estado.in_(("borrador", "pendiente_aprobacion"))),
            func.count(SalesOrder.id).filter(SalesOrder.estado.in_(("aprobado", "en_preparacion", "listo"))),
            func.count(SalesOrder.id).filter(SalesOrder.estado == "completado"),
            func.count(SalesOrder.id).filter(SalesOrder.estado == "cancelado"),
            func.coalesce(func.sum(SalesOrder.total), 0),
        ).where(SalesOrder.company_id == company_id)
    )
    total, pendientes, en_curso, completados, cancelados, total_monto = result.one()
    return {
        "total": total,
        "pendientes": pendientes,
        "en_curso": en_curso,
        "completados": completados,
        "cancelados": cancelados,
        "total_monto": int(total_monto),
    }
