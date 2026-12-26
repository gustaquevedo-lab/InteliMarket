from decimal import Decimal
from datetime import datetime, timezone
import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.sales_orders.models import SalesOrder, SalesOrderItem
from api.src.sales_orders.schemas import SalesOrderCreate, SalesOrderUpdate


def _calculate_taxes(item: dict) -> dict:
    precio = Decimal(str(item["precio_unitario"]))
    cantidad = Decimal(str(item["cantidad"]))
    descuento_pct = Decimal(str(item.get("descuento_pct", 0)))
    iva_tasa = Decimal(str(item.get("iva_tasa", 10)))

    subtotal_bruto = precio * cantidad
    descuento_monto = subtotal_bruto * (descuento_pct / Decimal("100"))
    # Mismo fix que sales/service.py::calculate_taxes -- el precio ya
    # incluye el IVA, no hay que sumarlo de nuevo encima.
    total = (subtotal_bruto - descuento_monto).quantize(Decimal("1"), rounding="ROUND_HALF_UP")

    if iva_tasa == Decimal("0"):
        iva_monto = Decimal("0")
        base = total
    else:
        base = (total / (Decimal("1") + iva_tasa / Decimal("100"))).quantize(Decimal("1"), rounding="ROUND_HALF_UP")
        iva_monto = total - base

    return {
        "subtotal_bruto": subtotal_bruto.quantize(Decimal("1")),
        "descuento_monto": descuento_monto.quantize(Decimal("1")),
        "iva_monto": iva_monto,
        "total": total,
        "base": base,
    }


async def generate_order_number(db: AsyncSession, company_id: str) -> str:
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    result = await db.execute(
        select(SalesOrder).where(SalesOrder.company_id == company_id).order_by(SalesOrder.created_at.desc()).limit(1)
    )
    last = result.scalar_one_or_none()
    seq = int(last.numero.split("-")[-1]) + 1 if last else 1
    return f"PV-{date_part}-{seq:06d}"


async def create_order(db: AsyncSession, data: SalesOrderCreate) -> SalesOrder:
    numero = await generate_order_number(db, str(data.company_id))

    subtotal = Decimal("0")
    descuento_total = Decimal("0")
    base_gravada_10 = Decimal("0")
    base_gravada_5 = Decimal("0")
    base_exenta = Decimal("0")
    iva_10 = Decimal("0")
    iva_5 = Decimal("0")

    order = SalesOrder(
        company_id=data.company_id,
        branch_id=data.branch_id,
        customer_id=data.customer_id,
        numero=numero,
        estado="borrador",
        prioridad=data.prioridad,
        moneda=data.moneda,
        tipo_cambio=data.tipo_cambio,
        condicion=data.condicion,
        fecha_entrega_solicitada=data.fecha_entrega_solicitada,
        observaciones=data.observaciones,
        direccion_entrega=data.direccion_entrega,
        vendedor_id=data.vendedor_id,
        user_id=data.user_id,
    )
    db.add(order)
    await db.flush()

    for item_data in data.items:
        taxes = _calculate_taxes(item_data.model_dump())

        item = SalesOrderItem(
            order_id=order.id,
            product_id=item_data.product_id,
            variant_id=item_data.variant_id,
            descripcion=item_data.descripcion,
            cantidad=item_data.cantidad,
            cantidad_pendiente=item_data.cantidad,
            precio_unitario=item_data.precio_unitario,
            descuento_pct=item_data.descuento_pct,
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

    await db.flush()
    await db.refresh(order)
    return order


async def get_order(db: AsyncSession, order_id: str) -> SalesOrder | None:
    result = await db.execute(select(SalesOrder).where(SalesOrder.id == uuid.UUID(order_id)))
    return result.scalar_one_or_none()


async def _serialize_order_dict(db: AsyncSession, order: SalesOrder, include_items: bool = False) -> dict:
    from api.src.customers.models import Customer
    import re

    base = {c.name: getattr(order, c.name) for c in order.__table__.columns}
    cust_name = None
    cust_doc = None
    cust_phone = None
    if order.customer_id:
        c_row = await db.get(Customer, order.customer_id)
        if c_row:
            cust_name = c_row.razon_social
            cust_doc = c_row.ci or c_row.ruc
            cust_phone = c_row.telefono
    obs = order.observaciones or ""
    if not cust_name:
        m_n = re.search(r"Cliente:\s*([^·\n]+)", obs)
        if m_n:
            cust_name = m_n.group(1).strip()
    if not cust_phone:
        m_p = re.search(r"Tel:\s*\+?(\d{8,15})", obs)
        if m_p:
            cust_phone = f"+{m_p.group(1)}"
    base["customer_nombre"] = cust_name
    base["customer_doc"] = cust_doc
    base["customer_telefono"] = cust_phone
    if include_items:
        items_result = await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))
        base["items"] = list(items_result.scalars().all())
    return base


async def get_order_with_items(db: AsyncSession, order_id: str) -> dict | None:
    order = await get_order(db, order_id)
    if not order:
        return None
    return await _serialize_order_dict(db, order, include_items=True)


async def list_orders(
    db: AsyncSession,
    company_id: str,
    customer_id: str | None = None,
    estado: str | None = None,
    canal_origen: str | None = None,
    include_items: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    from sqlalchemy import or_

    query = select(SalesOrder).where(SalesOrder.company_id == company_id)
    if customer_id:
        query = query.where(SalesOrder.customer_id == customer_id)
    if estado:
        query = query.where(SalesOrder.estado == estado)
    if canal_origen == "whatsapp":
        query = query.where(or_(SalesOrder.canal_origen == "whatsapp", SalesOrder.numero.like("WA-%")))
    elif canal_origen:
        query = query.where(SalesOrder.canal_origen == canal_origen)
    query = query.order_by(SalesOrder.created_at.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    orders = list(result.scalars().all())
    return [await _serialize_order_dict(db, o, include_items=include_items) for o in orders]


async def update_order(db: AsyncSession, order_id: str, data: SalesOrderUpdate) -> SalesOrder | None:
    order = await get_order(db, order_id)
    if not order or order.estado not in ("borrador", "pendiente_aprobacion"):
        return None

    if data.customer_id is not None:
        order.customer_id = data.customer_id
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
                precio_unitario=item_data.precio_unitario, descuento_pct=item_data.descuento_pct,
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
    await db.flush()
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


async def change_order_status(db: AsyncSession, order_id: str, estado: str, motivo: str | None = None) -> SalesOrder | None:
    order = await get_order(db, order_id)
    if not order:
        return None

    allowed = ORDER_FLOWS.get(order.estado, [])
    if estado not in allowed:
        return None

    order.estado = estado
    if estado == "aprobado":
        order.aprobado_por = None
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
    await db.flush()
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
    await db.flush()
    await db.refresh(order)
    return order


async def get_orders_kpi(db: AsyncSession, company_id: str) -> dict:
    result = await db.execute(select(SalesOrder).where(SalesOrder.company_id == company_id))
    orders = list(result.scalars().all())
    total = len(orders)
    pendientes = sum(1 for o in orders if o.estado in ("borrador", "pendiente_aprobacion"))
    en_curso = sum(1 for o in orders if o.estado in ("aprobado", "en_preparacion", "listo"))
    completados = sum(1 for o in orders if o.estado == "completado")
    cancelados = sum(1 for o in orders if o.estado == "cancelado")
    total_monto = sum(int(o.total or 0) for o in orders)
    return {
        "total": total,
        "pendientes": pendientes,
        "en_curso": en_curso,
        "completados": completados,
        "cancelados": cancelados,
        "total_monto": total_monto,
    }


async def _generate_unique_pickup_pin(db: AsyncSession, company_id: uuid.UUID) -> str:
    import random

    for _ in range(30):
        pin = f"{random.randint(1000, 9999)}"
        exists = (
            await db.execute(
                select(SalesOrder.id).where(
                    SalesOrder.company_id == company_id,
                    SalesOrder.pickup_pin == pin,
                    SalesOrder.entregado_at.is_(None),
                    SalesOrder.estado != "cancelado",
                ).limit(1)
            )
        ).scalar_one_or_none()
        if not exists:
            return pin
    return f"{random.randint(100000, 999999)}"


async def invoice_and_notify_whatsapp_order(
    db: AsyncSession,
    order_id: str,
    user_id: str | None = None,
    punto_emision: str = "001-020",
) -> dict:
    """
    Factura en 1 clic un pedido WhatsApp YA PAGADO por Bancard QR o PlugPay PIX usando
    el Punto de Emisión exclusivo 001-020 (sin abrir sesión de cajera ni tocar efectivo de Bóveda),
    descuenta stock, acredita puntos Extra Club, consume ofertas 1-a-1 y envía al WhatsApp del cliente
    su PDF Oficial de Factura Autoimpresor + Pase QR/PIN de Retiro de un solo uso.
    """
    import logging
    import re
    from sqlalchemy import or_
    from api.src.companies.models import Company
    from api.src.tenants.models import Tenant
    from api.src.customers.models import Customer
    from api.src.bancard_qr.models import BancardQrTransaction
    from api.src.plugpay.models import PlugpayTransaction
    from api.src.sales.schemas import SaleCreate, SaleItemInput, SalePaymentInput
    from api.src.sales import service as sales_service
    from api.src.sales.router import fire_sale_side_effects
    from api.src.whatsapp.order_pdf import generate_autoimpresor_invoice_pdf
    from api.src.whatsapp.virtual_card import render_pickup_pass_png
    from api.src.whatsapp.meta_cloud_client import meta_cloud_client
    from api.src.whatsapp import service as whatsapp_service
    from api.src.whatsapp.models import WhatsAppMessage, MessageDirection, MessageStatus

    log = logging.getLogger("sales_orders.wa_invoice")
    order = await get_order(db, order_id)
    if not order:
        raise ValueError("Pedido no encontrado")

    if order.sale_id and order.factura_numero:
        return await get_order_with_items(db, str(order.id))  # Idempotente si ya se facturó

    # Verificar acreditación real en Bancard QR o PlugPay PIX antes de permitir facturación digital 001-020
    pay_method = (order.payment_method or "").lower()
    pay_ref = (order.payment_ref or "").strip()
    pay_ticket = (order.payment_ticket or "").strip()
    is_verified_paid = order.payment_status == "pagado"

    if not is_verified_paid:
        # Intentar reconciliar contra bancard_qr_transactions o plugpay_transactions en vivo
        b_tx = (
            await db.execute(
                select(BancardQrTransaction).where(
                    BancardQrTransaction.company_id == order.company_id,
                    BancardQrTransaction.status == "confirmed",
                    or_(
                        BancardQrTransaction.hook_alias == pay_ref if pay_ref else False,
                        BancardQrTransaction.description.ilike(f"%{order.numero}%"),
                    ),
                ).order_by(BancardQrTransaction.created_at.desc()).limit(1)
            )
        ).scalar_one_or_none()
        if b_tx:
            is_verified_paid = True
            pay_method = "bancard_qr"
            pay_ref = b_tx.hook_alias
            pay_ticket = b_tx.ticket_number or pay_ref
            order.payment_status = "pagado"
            order.payment_method = pay_method
            order.payment_ref = pay_ref
            order.payment_ticket = pay_ticket
        elif pay_method == "plugpay_pix" and pay_ref:
            from api.src.plugpay import service as plugpay_service
            try:
                st_pix = await plugpay_service.get_pix_status(db, str(order.company_id), pay_ref)
                code_p = st_pix.get("status") if isinstance(st_pix, dict) else None
                if code_p is None and isinstance(st_pix, dict):
                    code_p = st_pix.get("Status")
                if code_p == 1 or str(code_p).lower() in ("1", "approved", "paid", "confirmed"):
                    is_verified_paid = True
                    order.payment_status = "pagado"
            except Exception:
                pass

    if not is_verified_paid:
        raise ValueError(
            "Este pedido aún NO registra pago digital acreditado (Bancard QR / PIX). "
            "Si el cliente eligió 'Pagar al retirar', usá 'Marcar Bolsa Preparada' y cobralo en Caja física al entregar."
        )

    items_rows = list((await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))).scalars().all())
    if not items_rows:
        raise ValueError("El pedido no contiene productos para facturar.")

    cust = await db.get(Customer, order.customer_id) if order.customer_id else None
    cust_name = (cust.razon_social if cust else None) or "CONSUMIDOR FINAL"
    cust_doc = (cust.ruc or cust.ci if cust else None) or "44444401-7"
    cust_dir = (cust.direccion or cust.ciudad if cust else None) or order.direccion_entrega or "PEDRO JUAN CABALLERO"
    cust_phone = re.sub(r"\D", "", (cust.telefono if cust and cust.telefono else "") or "")
    if not cust_phone:
        m_ph = re.search(r"Tel:\s*\+?(\d{8,15})", order.observaciones or "")
        if m_ph:
            cust_phone = m_ph.group(1)

    is_pix = "pix" in pay_method
    canonical_forma = "PIX" if is_pix else "QR"
    canonical_prov = "plugpay" if is_pix else "bancard"
    voucher_ref = pay_ticket or pay_ref or order.numero
    payment_human = (
        f"PIX PLUGPAY (Ref. {voucher_ref})"
        if is_pix
        else f"QR BANCARD (Boleta #{voucher_ref})"
    )

    uid_uuid = None
    if user_id:
        try:
            uid_uuid = uuid.UUID(str(user_id))
        except Exception:
            uid_uuid = None

    sale_items_inputs = [
        SaleItemInput(
            product_id=it.product_id,
            variant_id=it.variant_id,
            descripcion=it.descripcion,
            cantidad=it.cantidad,
            precio_unitario=it.precio_unitario,
            descuento_pct=it.descuento_pct or Decimal("0"),
            iva_tasa=it.iva_tasa if it.iva_tasa is not None else Decimal("10"),
        )
        for it in items_rows
    ]
    deliv_fee = Decimal(str(order.costo_delivery or 0)).quantize(Decimal("1"))
    if deliv_fee > Decimal("0"):
        sale_items_inputs.append(
            SaleItemInput(
                product_id=None,
                variant_id=None,
                descripcion="SERVICIO DE DELIVERY A DOMICILIO",
                cantidad=Decimal("1"),
                precio_unitario=deliv_fee,
                descuento_pct=Decimal("0"),
                iva_tasa=Decimal("10"),
            )
        )
    expected_sale_total = sum(
        (Decimal(str(si.cantidad)) * Decimal(str(si.precio_unitario))).quantize(Decimal("1"))
        for si in sale_items_inputs
    )
    paid_amount = expected_sale_total if expected_sale_total > Decimal("0") else Decimal(str(order.total or 0))

    sale_payload = SaleCreate(
        company_id=order.company_id,
        branch_id=order.branch_id,
        customer_id=order.customer_id,
        customer_nombre=cust_name,
        customer_doc=cust_doc,
        customer_direccion=cust_dir,
        customer_telefono=cust_phone or None,
        punto_emision=punto_emision,
        tipo_comprobante="factura",
        condicion="contado",
        moneda="PYG",
        tipo_cambio=Decimal("1"),
        es_administrativa=True,
        destino_pago="transferencia",
        destino_referencia=f"{payment_human} · Pedido {order.numero}",
        observaciones=f"Canal Oficial WhatsApp · Pedido {order.numero} · {payment_human}",
        user_id=uid_uuid,
        items=sale_items_inputs,
        payments=[
            SalePaymentInput(
                forma_pago=canonical_forma,
                proveedor=canonical_prov,
                monto=paid_amount,
                moneda="PYG",
                monto_pyg=paid_amount,
                referencia=voucher_ref,
            )
        ],
    )

    sale = await sales_service.create_sale(db, sale_payload)

    # Si fue cobrado con PlugPay PIX, vincular sale_id en plugpay_transactions
    if is_pix and pay_ref:
        await db.execute(
            update(PlugpayTransaction)
            .where(PlugpayTransaction.referencia_interna == pay_ref, PlugpayTransaction.sale_id.is_(None))
            .values(sale_id=sale.id)
        )

    pin4 = await _generate_unique_pickup_pin(db, order.company_id)
    token_str = f"RET:{order.numero}:{pin4}"

    order.sale_id = sale.id
    order.factura_numero = sale.numero
    order.pickup_pin = pin4
    order.pickup_token = token_str
    order.estado = "facturado"
    for it in items_rows:
        it.cantidad_facturada = it.cantidad
        it.cantidad_pendiente = Decimal("0")
    order.updated_at = datetime.now(timezone.utc)
    await db.commit()

    # Disparar efectos contables / SIFEN sin tumbar el pedido si alguno advierte
    try:
        await fire_sale_side_effects(db, sale, "factura")
        await db.commit()
    except Exception as side_err:
        log.warning(f"Advertencia en fire_sale_side_effects para venta {sale.numero}: {side_err}")

    # Enviar al WhatsApp del cliente ($0 dentro de ventana 24h): 1) Pase QR/PIN de Retiro, 2) PDF Factura Oficial Autoimpresor
    if cust_phone:
        try:
            comp = await db.get(Company, order.company_id)
            tenant = await db.get(Tenant, comp.tenant_id) if comp else None
            meta_cfg = dict((tenant.config or {}).get("meta_whatsapp") or {}) if tenant and isinstance(tenant.config, dict) else {}
            is_pt = cust_phone.startswith("55")
            tot_int = int(round(float(sale.total or 0)))
            tot_fmt = "₲\u00A0" + f"{tot_int:,}".replace(",", ".")

            pass_png = render_pickup_pass_png(
                order_numero=order.numero,
                factura_numero=sale.numero,
                customer_name=cust_name,
                pickup_pin=pin4,
                pickup_token=token_str,
                total_fmt=tot_fmt,
                is_pt=is_pt,
            )
            up_img = await meta_cloud_client.upload_media(
                pass_png, mime_type="image/png", filename=f"retiro_{order.numero}.png", cfg_override=meta_cfg
            )

            is_deliv = order.modalidad_entrega == "delivery"
            if is_pt:
                where_msg = (
                    f"🛵 *Seu pedido saiu para entrega!* Informe o *PIN {pin4}* (ou mostre este QR) ao entregador."
                    if is_deliv
                    else f"🏬 *Pronto para retirada sem fila!* Passe direto no *Balcão de Atendimento / Supervisão* mostrando este QR ou seu *PIN {pin4}*."
                )
                cap_pass = (
                    f"🎉 *Pedido {order.numero} Faturado e Pronto!*\n"
                    f"🧾 Nota Fiscal: *{sale.numero}*\n"
                    f"🔑 PIN de Retirada: *{pin4}*\n\n"
                    f"{where_msg}"
                )
            else:
                where_msg = (
                    f"🛵 *¡Tu pedido está listo para despacho Delivery!* Mostrá este QR o dictale tu *PIN {pin4}* al repartidor al recibirlo."
                    if is_deliv
                    else f"🏬 *¡Listo para retirar sin hacer fila en cajas!* Pasá directo por el *Mostrador de Atención al Cliente / Supervisión* mostrando este QR o tu *PIN {pin4}*."
                )
                cap_pass = (
                    f"🎉 *¡Tu pedido {order.numero} ya está facturado y listo!*\n"
                    f"🧾 Factura Oficial: *{sale.numero}*\n"
                    f"🔑 PIN de Retiro: *{pin4}*\n\n"
                    f"{where_msg}"
                )

            if up_img.get("success"):
                r_pass = await meta_cloud_client.send_interactive_buttons(
                    phone=cust_phone,
                    body_text=cap_pass,
                    buttons=[
                        {"id": "btn_store_info", "title": "📍 Horário e mapa" if is_pt else "📍 Horario y mapa"},
                        {"id": "btn_human", "title": "👤 Falar c/ humano" if is_pt else "👤 Hablar c/ asesor"},
                    ],
                    footer_text="Extra Supermercado Mayorista",
                    header_image_media_id=up_img["media_id"],
                    cfg_override=meta_cfg,
                )
            else:
                r_pass = await meta_cloud_client.send_text_message(cust_phone, cap_pass, cfg_override=meta_cfg)

            # Generar y adjuntar PDF oficial de Factura Autoimpresor 001-020
            pdf_bytes = generate_autoimpresor_invoice_pdf(
                factura_numero=sale.numero,
                order_numero=order.numero,
                customer_name=cust_name,
                customer_doc=cust_doc,
                customer_address=cust_dir,
                items=[
                    {
                        "cantidad": float(it.cantidad),
                        "descripcion": it.descripcion,
                        "precio_unitario": float(it.precio_unitario),
                        "total": float(it.total),
                        "iva_tasa": float(it.iva_tasa if it.iva_tasa is not None else 10),
                    }
                    for it in items_rows
                ],
                total_pyg=tot_int,
                iva_10=int(round(float(sale.iva_10 or 0))),
                iva_5=int(round(float(sale.iva_5 or 0))),
                payment_label=payment_human,
                pickup_pin=pin4,
                fecha_emision_utc=sale.created_at,
            )
            pdf_fname = f"Factura_{sale.numero}.pdf"
            up_pdf = await meta_cloud_client.upload_media(
                pdf_bytes, mime_type="application/pdf", filename=pdf_fname, cfg_override=meta_cfg
            )
            if up_pdf.get("success"):
                pdf_cap = (
                    f"🧾 Nota Fiscal Oficial Nº {sale.numero} · Extra Supermercado Mayorista"
                    if is_pt
                    else f"🧾 Factura Oficial Nº {sale.numero} (Timbrado 18545636) · Extra Supermercado Mayorista"
                )
                r_doc = await meta_cloud_client.send_document_message(
                    phone=cust_phone,
                    media_id=up_pdf["media_id"],
                    filename=pdf_fname,
                    caption=pdf_cap,
                    cfg_override=meta_cfg,
                )
            else:
                r_doc = {}

            if tenant:
                conv = await whatsapp_service.get_or_create_conversation(db, tenant.id, cust_phone, name=cust_name)
                if r_pass.get("success"):
                    db.add(WhatsAppMessage(
                        tenant_id=tenant.id,
                        conversation_id=conv.id,
                        direction=MessageDirection.outbound,
                        content=cap_pass,
                        message_id=r_pass.get("message_id"),
                        media_type="image",
                        status=MessageStatus.sent,
                        sender_type="bot",
                        sender_name="Facturación Digital 001-020",
                    ))
                if r_doc.get("success"):
                    db.add(WhatsAppMessage(
                        tenant_id=tenant.id,
                        conversation_id=conv.id,
                        direction=MessageDirection.outbound,
                        content=f"📄 {pdf_fname} enviado al cliente",
                        message_id=r_doc.get("message_id"),
                        media_type="document",
                        media_filename=pdf_fname,
                        status=MessageStatus.sent,
                        sender_type="bot",
                        sender_name="Facturación Digital 001-020",
                    ))
                await db.commit()
        except Exception as wa_err:
            log.warning(f"Factura {sale.numero} emitida OK, pero falló envío WhatsApp post-factura: {wa_err}")

    return await get_order_with_items(db, str(order.id))


async def prepare_unpaid_whatsapp_order(db: AsyncSession, order_id: str) -> dict:
    """Marca como preparada una bolsa con 'Pago al retirar' y avisa al cliente que pase a abonar y retirar en Caja."""
    import re
    from api.src.companies.models import Company
    from api.src.tenants.models import Tenant
    from api.src.customers.models import Customer
    from api.src.whatsapp.meta_cloud_client import meta_cloud_client
    from api.src.whatsapp import service as whatsapp_service
    from api.src.whatsapp.models import WhatsAppMessage, MessageDirection, MessageStatus

    order = await get_order(db, order_id)
    if not order:
        raise ValueError("Pedido no encontrado")
    if not order.pickup_pin:
        order.pickup_pin = await _generate_unique_pickup_pin(db, order.company_id)
        order.pickup_token = f"RET:{order.numero}:{order.pickup_pin}"
    order.estado = "listo"
    order.updated_at = datetime.now(timezone.utc)
    await db.commit()

    cust = await db.get(Customer, order.customer_id) if order.customer_id else None
    cust_phone = re.sub(r"\D", "", (cust.telefono if cust and cust.telefono else "") or "")
    if not cust_phone:
        m_ph = re.search(r"Tel:\s*\+?(\d{8,15})", order.observaciones or "")
        if m_ph:
            cust_phone = m_ph.group(1)
    if cust_phone:
        comp = await db.get(Company, order.company_id)
        tenant = await db.get(Tenant, comp.tenant_id) if comp else None
        meta_cfg = dict((tenant.config or {}).get("meta_whatsapp") or {}) if tenant and isinstance(tenant.config, dict) else {}
        tot_fmt = "₲\u00A0" + f"{int(round(float(order.total or 0))):,}".replace(",", ".")
        is_pt = cust_phone.startswith("55")
        txt = (
            f"📦 *Seu pedido {order.numero} já está separado!*\n"
            f"💰 Total a pagar na retirada: *{tot_fmt}*\n"
            f"🔑 Código do pedido: *{order.pickup_pin}*\n\n"
            f"Passe no *Balcão de Atendimento / Caixa* informando seu código para pagar e retirar sem demora! 🛒"
            if is_pt
            else f"📦 *¡Tu pedido {order.numero} ya está separado y listo!*\n"
            f"💰 Total a abonar al retirar: *{tot_fmt}*\n"
            f"🔑 Código de retiro: *{order.pickup_pin}*\n\n"
            f"Pasá por *Atención al Cliente / Caja* indicando tu código para abonar y retirar tu bolsa al instante 🛒"
        )
        r_s = await meta_cloud_client.send_text_message(cust_phone, txt, cfg_override=meta_cfg)
        if tenant and r_s.get("success"):
            conv = await whatsapp_service.get_or_create_conversation(db, tenant.id, cust_phone, name=cust.razon_social if cust else cust_phone)
            db.add(WhatsAppMessage(
                tenant_id=tenant.id,
                conversation_id=conv.id,
                direction=MessageDirection.outbound,
                content=txt,
                message_id=r_s.get("message_id"),
                status=MessageStatus.sent,
                sender_type="bot",
                sender_name="ExtraBot Oficial",
            ))
            await db.commit()

    return await get_order_with_items(db, str(order.id))


async def verify_pickup_code(db: AsyncSession, company_id: str, raw_code: str) -> dict:
    """Valida en PostgreSQL un QR (RET:WA-...:PIN) o PIN de 4 dígitos y previene doble retiro."""
    from zoneinfo import ZoneInfo
    from sqlalchemy import or_

    code = (raw_code or "").strip().upper()
    if not code:
        raise ValueError("Ingresá o escaneá un código QR o PIN de retiro.")

    cid = uuid.UUID(str(company_id))
    order = None
    if code.startswith("RET:"):
        parts = code.split(":")
        # Formato estricto RET:WA-261226-7696:4829
        if len(parts) >= 3:
            order = (
                await db.execute(
                    select(SalesOrder).where(
                        SalesOrder.company_id == cid,
                        SalesOrder.numero == parts[1],
                        SalesOrder.pickup_pin == parts[2],
                    ).limit(1)
                )
            ).scalar_one_or_none()
        if not order:
            order = (
                await db.execute(
                    select(SalesOrder).where(SalesOrder.company_id == cid, SalesOrder.pickup_token == code).limit(1)
                )
            ).scalar_one_or_none()
    elif len(code) == 4 and code.isdigit():
        # Buscar primero pendientes de entrega con ese PIN; si no, buscar entregados para alertar doble retiro
        matches = list(
            (
                await db.execute(
                    select(SalesOrder)
                    .where(SalesOrder.company_id == cid, SalesOrder.pickup_pin == code)
                    .order_by(SalesOrder.created_at.desc())
                    .limit(3)
                )
            ).scalars().all()
        )
        order = next((x for x in matches if x.entregado_at is None), matches[0] if matches else None)
    else:
        order = (
            await db.execute(
                select(SalesOrder).where(
                    SalesOrder.company_id == cid,
                    or_(SalesOrder.numero == code, SalesOrder.pickup_token == code),
                ).limit(1)
            )
        ).scalar_one_or_none()

    if not order:
        return {
            "valid": False,
            "not_found": True,
            "already_delivered": False,
            "detail": f"No existe ningún pedido activo con el código '{code}'. Verificá los 4 dígitos del PIN o escaneá el QR oficial.",
            "order": None,
        }

    serialized = await _serialize_order_dict(db, order, include_items=True)
    if order.entregado_at is not None or order.estado == "completado":
        tz_py = ZoneInfo("America/Asuncion")
        dt_str = order.entregado_at.astimezone(tz_py).strftime("%d/%m/%Y a las %H:%M hs") if order.entregado_at else "anteriormente"
        who = order.entregado_por_nombre or "Supervisión"
        return {
            "valid": False,
            "not_found": False,
            "already_delivered": True,
            "detail": f"⛔ ALERTA: ESTE PEDIDO YA FUE RETIRADO el {dt_str} (entregado por {who}). NO ENTREGAR MERCADERÍA POR SEGUNDA VEZ.",
            "order": serialized,
        }

    return {
        "valid": True,
        "not_found": False,
        "already_delivered": False,
        "detail": "✅ Código auténtico y vigente. Verificá los productos y confirmá la entrega.",
        "order": serialized,
    }


async def confirm_order_pickup(
    db: AsyncSession,
    order_id: str,
    delivered_by_name: str,
) -> dict:
    """Confirma la entrega física del pedido quemando el QR/PIN de un solo uso con bloqueo transaccional."""
    import re
    from zoneinfo import ZoneInfo
    from api.src.companies.models import Company
    from api.src.tenants.models import Tenant
    from api.src.customers.models import Customer
    from api.src.whatsapp.meta_cloud_client import meta_cloud_client
    from api.src.whatsapp import service as whatsapp_service
    from api.src.whatsapp.models import WhatsAppMessage, MessageDirection, MessageStatus

    order = (
        await db.execute(
            select(SalesOrder).where(SalesOrder.id == uuid.UUID(str(order_id))).with_for_update()
        )
    ).scalar_one_or_none()
    if not order:
        raise ValueError("Pedido no encontrado")

    if order.entregado_at is not None or order.estado == "completado":
        tz_py = ZoneInfo("America/Asuncion")
        dt_str = order.entregado_at.astimezone(tz_py).strftime("%d/%m/%Y %H:%M") if order.entregado_at else ""
        raise ValueError(f"⛔ Este pedido ya fue entregado ({dt_str} por {order.entregado_por_nombre or 'Supervisión'}).")

    if order.payment_status == "pagado" and not order.sale_id:
        raise ValueError("Este pedido ya fue pagado: emití primero su Factura (001-020) antes de confirmar la entrega.")

    now_utc = datetime.now(timezone.utc)
    order.estado = "completado"
    order.entregado_at = now_utc
    order.entregado_por_nombre = (delivered_by_name or "Supervisión")[:150]
    items_rows = list((await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))).scalars().all())
    for it in items_rows:
        it.cantidad_entregada = it.cantidad
    order.updated_at = now_utc
    await db.commit()

    # Enviar constancia de entrega al WhatsApp del cliente
    cust = await db.get(Customer, order.customer_id) if order.customer_id else None
    cust_phone = re.sub(r"\D", "", (cust.telefono if cust and cust.telefono else "") or "")
    if not cust_phone:
        m_ph = re.search(r"Tel:\s*\+?(\d{8,15})", order.observaciones or "")
        if m_ph:
            cust_phone = m_ph.group(1)
    if cust_phone:
        try:
            comp = await db.get(Company, order.company_id)
            tenant = await db.get(Tenant, comp.tenant_id) if comp else None
            meta_cfg = dict((tenant.config or {}).get("meta_whatsapp") or {}) if tenant and isinstance(tenant.config, dict) else {}
            tz_py = ZoneInfo("America/Asuncion")
            hr_local = now_utc.astimezone(tz_py).strftime("%d/%m/%Y %H:%M")
            is_pt = cust_phone.startswith("55")
            fac_line = f"\n🧾 Factura: *{order.factura_numero}*" if order.factura_numero else ""
            bye_txt = (
                f"🤝 *Pedido {order.numero} entregue com sucesso!* ({hr_local})\n"
                f"Muito obrigado por comprar no *Extra Supermercado Mayorista*! ❤️"
                if is_pt
                else f"🤝 *¡Pedido {order.numero} entregado con éxito!* ({hr_local} hs){fac_line}\n\n"
                f"¡Muchas gracias por tu compra en *Extra Supermercado Mayorista*! ❤️"
            )
            r_b = await meta_cloud_client.send_text_message(cust_phone, bye_txt, cfg_override=meta_cfg)
            if tenant and r_b.get("success"):
                conv = await whatsapp_service.get_or_create_conversation(db, tenant.id, cust_phone, name=cust.razon_social if cust else cust_phone)
                db.add(WhatsAppMessage(
                    tenant_id=tenant.id,
                    conversation_id=conv.id,
                    direction=MessageDirection.outbound,
                    content=bye_txt,
                    message_id=r_b.get("message_id"),
                    status=MessageStatus.sent,
                    sender_type="bot",
                    sender_name="Atención al Cliente Extra",
                ))
                await db.commit()
        except Exception:
            pass

    return await get_order_with_items(db, str(order.id))
