from decimal import Decimal
from datetime import datetime, timedelta, timezone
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


async def notify_ready_and_ask_billing(
    db: AsyncSession,
    order_id: str,
) -> dict:
    """
    Marca la bolsa del pedido pagado como armada y consulta al cliente por WhatsApp ($0 ventana 24h)
    si desea su Factura Oficial 001-020 con RUC (su RUC registrado u otro RUC) o Sin Nombre (44444401-7).
    Cuando el cliente responde, el webhook emite automáticamente la factura 001-020 y le envía su Pase QR + PDF.
    """
    import re
    from sqlalchemy.orm.attributes import flag_modified
    from api.src.companies.models import Company
    from api.src.tenants.models import Tenant
    from api.src.customers.models import Customer
    from api.src.customers.router import lookup_ruc
    from api.src.whatsapp.meta_cloud_client import meta_cloud_client
    from api.src.whatsapp import service as whatsapp_service
    from api.src.whatsapp.models import WhatsAppMessage, MessageDirection, MessageStatus

    order = await get_order(db, order_id)
    if not order:
        raise ValueError("Pedido no encontrado")

    if order.sale_id and order.factura_numero:
        return await get_order_with_items(db, str(order.id))

    is_paid = await _verify_if_order_actually_paid(db, order)
    if not is_paid:
        raise ValueError(
            "Este pedido aún NO registra pago digital acreditado. Si es 'Pagar al retirar', usá 'Bolsa Lista (Cobrar en Caja)'."
        )

    cust = await db.get(Customer, order.customer_id) if order.customer_id else None
    cust_phone = re.sub(r"\D", "", (cust.telefono if cust and cust.telefono else "") or "")
    if not cust_phone:
        m_ph = re.search(r"Tel:\s*\+?(\d{8,15})", order.observaciones or "")
        if m_ph:
            cust_phone = m_ph.group(1)
    if not cust_phone:
        raise ValueError("El pedido no tiene un teléfono WhatsApp asociado. Usá 'Facturar Manual' para elegir RUC o Sin Nombre.")

    # Detectar si el cliente ya tiene RUC o Cédula válida en su ficha (distinto de S/R o 44444401-7)
    known_ruc = None
    known_name = None
    if cust:
        raw_doc = (cust.ruc or cust.ci or "").strip()
        if raw_doc and raw_doc.upper() != "S/R" and not raw_doc.startswith("44444401"):
            try:
                lkp = await lookup_ruc(raw_doc, db)
                known_ruc = lkp.get("ruc") or raw_doc
                known_name = (cust.razon_social or lkp.get("razon_social") or "").strip() or None
            except Exception:
                known_ruc = raw_doc
                known_name = (cust.razon_social or "").strip() or None

    comp = await db.get(Company, order.company_id)
    tenant = await db.get(Tenant, comp.tenant_id) if comp else None
    if not tenant:
        raise ValueError("Tenant no encontrado para despacho WhatsApp.")
    meta_cfg = dict((tenant.config or {}).get("meta_whatsapp") or {}) if isinstance(tenant.config, dict) else {}
    is_pt = cust_phone.startswith("55")

    if known_ruc and known_name:
        saved_btn_title = (
            (f"🧾 RUC {known_ruc}" if len(f"🧾 RUC {known_ruc}") <= 20 else "🧾 Meu RUC salvo")
            if is_pt
            else (f"🧾 RUC {known_ruc}" if len(f"🧾 RUC {known_ruc}") <= 20 else "🧾 Mi RUC registrado")
        )
        msg_body = (
            f"🎉 *Seu pedido {order.numero} já está separado e pronto!*\n\n"
            f"Para emitir sua *Nota Fiscal Oficial* e enviar seu *QR de Retirada*, como prefere sua nota? 👇\n\n"
            f"• Titular salvo: *{known_name}*\n"
            f"• RUC / Doc.: *{known_ruc}*"
            if is_pt
            else f"🎉 *¡Tu pedido {order.numero} ya está armado y listo!*\n\n"
            f"Para emitir tu *Factura Oficial* y enviarte tu *QR de Retiro*, ¿cómo querés que salga tu factura? 👇\n\n"
            f"• Titular registrado: *{known_name}*\n"
            f"• RUC / Doc.: *{known_ruc}*"
        )
        btns = (
            [
                {"id": "btn_bill_use_saved", "title": saved_btn_title},
                {"id": "btn_bill_other_ruc", "title": "🏢 Informar outro"},
                {"id": "btn_bill_sin_nombre", "title": "👤 Sem Nome"},
            ]
            if is_pt
            else [
                {"id": "btn_bill_use_saved", "title": saved_btn_title},
                {"id": "btn_bill_other_ruc", "title": "🏢 Cargar otro RUC"},
                {"id": "btn_bill_sin_nombre", "title": "👤 Sin Nombre"},
            ]
        )
    else:
        msg_body = (
            f"🎉 *Seu pedido {order.numero} já está separado e pronto!*\n\n"
            f"Para emitir sua *Nota Fiscal Oficial* e enviar seu *QR de Retirada*, deseja nota com *RUC* ou *Sem Nome*? 👇"
            if is_pt
            else f"🎉 *¡Tu pedido {order.numero} ya está armado y listo!*\n\n"
            f"Para emitir tu *Factura Oficial* y enviarte tu *QR de Retiro*, ¿querés tu factura con *RUC* o *Sin Nombre*? 👇"
        )
        btns = (
            [
                {"id": "btn_bill_other_ruc", "title": "🧾 Informar RUC"},
                {"id": "btn_bill_sin_nombre", "title": "👤 Sem Nome"},
            ]
            if is_pt
            else [
                {"id": "btn_bill_other_ruc", "title": "🧾 Cargar mi RUC"},
                {"id": "btn_bill_sin_nombre", "title": "👤 Sin Nombre"},
            ]
        )

    conv = await whatsapp_service.get_or_create_conversation(
        db, tenant.id, cust_phone, name=cust.razon_social if cust else cust_phone
    )
    # Meta bloquea silenciosamente (status=failed 131047) cualquier mensaje interactivo/libre fuera de la ventana de 24h.
    last_inbound_at = (
        await db.execute(
            select(WhatsAppMessage.created_at)
            .where(
                WhatsAppMessage.conversation_id == conv.id,
                WhatsAppMessage.direction == MessageDirection.inbound,
            )
            .order_by(WhatsAppMessage.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    now_utc = datetime.now(timezone.utc)
    in_24h_window = bool(last_inbound_at and (now_utc - last_inbound_at) < timedelta(hours=23, minutes=50))

    dispatch_mode = "interactive_24h"
    if in_24h_window:
        send_res = await meta_cloud_client.send_interactive_buttons(
            phone=cust_phone,
            body_text=msg_body,
            buttons=btns,
            footer_text="Extra Supermercado Mayorista",
            cfg_override=meta_cfg,
        )
        logged_content = msg_body
    else:
        dispatch_mode = "template_reengage"
        first_name = ((cust.razon_social if cust else "") or "Cliente").split(",")[0].split(" ")[0].strip().title() or "Cliente"
        lang_code = "pt_BR" if is_pt else "es"
        # Intentar primero la plantilla UTILITY 'actualizacion_pedido_extra' (más barata, transaccional)
        used_tpl = "actualizacion_pedido_extra"
        send_res = await meta_cloud_client.send_template_message(
            phone=cust_phone,
            template_name="actualizacion_pedido_extra",
            language_code=lang_code,
            body_params=[first_name, order.numero],
            cfg_override=meta_cfg,
        )
        if not send_res.get("success"):
            used_tpl = "pedido_listo_extra"
            send_res = await meta_cloud_client.send_template_message(
                phone=cust_phone,
                template_name="pedido_listo_extra",
                language_code=lang_code,
                body_params=[first_name, order.numero],
                cfg_override=meta_cfg,
            )
        if send_res.get("success"):
            logged_content = f"[Plantilla UTILITY {used_tpl} ({lang_code})] {first_name} · Pedido {order.numero} listo para factura y retiro"
        else:
            # Respaldo temporal mientras Meta aprueba la plantilla UTILITY
            used_tpl = "ofertas_extra_mayorista"
            tpl_summary = (
                f"seu pedido {order.numero} esta pronto! Responda esta mensagem com seu RUC ou 'Sem nome' para receber sua Nota Fiscal e QR de retirada"
                if is_pt
                else f"tu pedido {order.numero} ya esta listo! Responde este mensaje con tu RUC o 'Sin nombre' para enviarte tu Factura y QR de retiro"
            )
            send_res = await meta_cloud_client.send_template_message(
                phone=cust_phone,
                template_name="ofertas_extra_mayorista",
                language_code=lang_code,
                body_params=[first_name, tpl_summary],
                cfg_override=meta_cfg,
            )
            logged_content = f"[Plantilla {used_tpl} ({lang_code}) — reapertura 24h] {first_name}: {tpl_summary}"

    if not send_res.get("success"):
        raise ValueError(f"No se pudo enviar la consulta por WhatsApp: {send_res.get('detail') or 'Error de Meta API'}")

    order.estado = "en_preparacion"
    order.billing_mode = "esperando_cliente"
    order.updated_at = now_utc

    c_sess = dict(conv.session_data or {})
    c_sess["awaiting_billing_order_id"] = str(order.id)
    c_sess["awaiting_billing_order_numero"] = order.numero
    c_sess["awaiting_billing_step"] = "choose_mode"
    c_sess["awaiting_billing_known_ruc"] = known_ruc
    c_sess["awaiting_billing_known_name"] = known_name
    c_sess["awaiting_billing_candidate_ruc"] = None
    c_sess["awaiting_billing_candidate_name"] = None
    conv.session_data = c_sess
    flag_modified(conv, "session_data")

    db.add(
        WhatsAppMessage(
            tenant_id=tenant.id,
            conversation_id=conv.id,
            direction=MessageDirection.outbound,
            content=logged_content,
            message_id=send_res.get("message_id"),
            status=MessageStatus.sent,
            sender_type="bot",
            sender_name="Facturación Extra Supermercado",
        )
    )
    await db.commit()
    result = await get_order_with_items(db, str(order.id))
    if isinstance(result, dict):
        result["dispatch_mode"] = dispatch_mode
    return result


async def invoice_and_notify_whatsapp_order(
    db: AsyncSession,
    order_id: str,
    user_id: str | None = None,
    punto_emision: str = "001-020",
    send_pickup_whatsapp: bool = True,
    billing_mode: str | None = None,
    billing_ruc: str | None = None,
    billing_razon_social: str | None = None,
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
    cust_dir = (cust.direccion or cust.ciudad if cust else None) or order.direccion_entrega or "PEDRO JUAN CABALLERO"
    cust_phone = re.sub(r"\D", "", (cust.telefono if cust and cust.telefono else "") or "")
    if not cust_phone:
        m_ph = re.search(r"Tel:\s*\+?(\d{8,15})", order.observaciones or "")
        if m_ph:
            cust_phone = m_ph.group(1)

    # Resolver modalidad fiscal elegida por el cliente o por Supervisión: "sin_nombre" vs "con_ruc"
    eff_mode = (billing_mode or order.billing_mode or "").strip().lower()
    req_ruc = (billing_ruc or order.billing_ruc or "").strip()
    req_name = (billing_razon_social or order.billing_razon_social or "").strip()

    sale_customer_id = order.customer_id
    sale_cust_name: str | None = None
    sale_cust_doc: str | None = None

    if eff_mode == "sin_nombre" or req_ruc.startswith("44444401"):
        cust_name = "SIN NOMBRE"
        cust_doc = "44444401-7"
        sale_customer_id = None
        sale_cust_name = None
        sale_cust_doc = None
        order.billing_mode = "sin_nombre"
        order.billing_ruc = "44444401-7"
        order.billing_razon_social = "SIN NOMBRE"
    elif req_ruc:
        from api.src.customers.router import lookup_ruc

        resolved_ruc = req_ruc
        resolved_name = req_name
        try:
            lkp = await lookup_ruc(req_ruc, db)
            resolved_ruc = lkp.get("ruc") or req_ruc
            if not resolved_name:
                resolved_name = (lkp.get("razon_social") or lkp.get("nombre") or "").strip()
        except Exception:
            pass
        if not resolved_name:
            resolved_name = (cust.razon_social if cust else None) or "CLIENTE"
        cust_name = resolved_name.upper()
        cust_doc = resolved_ruc
        order.billing_mode = "con_ruc"
        order.billing_ruc = cust_doc
        order.billing_razon_social = cust_name

        # Verificar si el RUC elegido coincide con el cliente titular del pedido o es otro RUC (ej. empresa del cliente)
        req_digits = re.sub(r"\D", "", cust_doc.split("-")[0])
        cust_digits = re.sub(r"\D", "", ((cust.ruc or cust.ci or "").split("-")[0])) if cust else ""
        if cust and (not cust_digits or cust.ruc in (None, "", "S/R")):
            # El socio no tenía RUC cargado en su ficha: completar su propia ficha
            cust.ruc = cust_doc
            if not cust.razon_social or cust.razon_social.upper().startswith("CLIENTE"):
                cust.razon_social = cust_name
            sale_customer_id = cust.id
            sale_cust_name = cust_name
            sale_cust_doc = cust_doc
        elif cust and req_digits and req_digits == cust_digits:
            sale_customer_id = cust.id
            sale_cust_name = cust_name
            sale_cust_doc = cust_doc
        else:
            # Facturar a un tercero/empresa sin pisar la ficha personal Extra Club del comprador
            sale_customer_id = None
            sale_cust_name = cust_name
            sale_cust_doc = cust_doc
    else:
        raw_c_doc = (cust.ruc or cust.ci if cust else "") or ""
        if cust and raw_c_doc.strip() and raw_c_doc.strip().upper() != "S/R" and not raw_c_doc.strip().startswith("44444401"):
            from api.src.customers.router import lookup_ruc

            try:
                lkp_c = await lookup_ruc(raw_c_doc, db)
                cust_doc = lkp_c.get("ruc") or raw_c_doc.strip()
            except Exception:
                cust_doc = raw_c_doc.strip()
            cust_name = (cust.razon_social or "CONSUMIDOR FINAL").upper()
            sale_customer_id = cust.id
            sale_cust_name = cust_name
            sale_cust_doc = cust_doc
            order.billing_mode = "con_ruc"
            order.billing_ruc = cust_doc
            order.billing_razon_social = cust_name
        else:
            cust_name = "SIN NOMBRE"
            cust_doc = "44444401-7"
            sale_customer_id = None
            sale_cust_name = None
            sale_cust_doc = None
            order.billing_mode = "sin_nombre"
            order.billing_ruc = "44444401-7"
            order.billing_razon_social = "SIN NOMBRE"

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
        customer_id=sale_customer_id,
        customer_nombre=sale_cust_name,
        customer_doc=sale_cust_doc,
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
        observaciones=f"Canal Oficial WhatsApp · Pedido {order.numero} · {payment_human} · Facturado a: {cust_name} ({cust_doc})",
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

    # Si el socio pidió factura "Sin Nombre" o a RUC de su empresa, acreditar igualmente sus puntos Extra Club y canjear su oferta 1-a-1 personal
    if order.customer_id and sale.customer_id != order.customer_id:
        try:
            async with db.begin_nested():
                loyalty_clone = sale_payload.model_copy(update={"customer_id": order.customer_id})
                await sales_service._award_loyalty_points(db, sale, loyalty_clone)
                await sales_service._redeem_customer_offers(db, sale, loyalty_clone)
        except Exception as loy_err:
            log.warning(f"Advertencia acreditando puntos/ofertas a socio {order.customer_id}: {loy_err}")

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
    if cust_phone and send_pickup_whatsapp:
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

            # Resolver código/SKU real para la columna CÓDIGO (igual a FacturaA4Modal.tsx)
            from api.src.products.models import Product as _ProdCod
            prod_codes: dict[str, str] = {}
            p_uuids = [si.product_id for si in sale_items_inputs if si.product_id]
            if p_uuids:
                cod_rows = (
                    await db.execute(
                        select(_ProdCod.id, _ProdCod.sku, _ProdCod.codigo_barra).where(_ProdCod.id.in_(p_uuids))
                    )
                ).all()
                for _pid, _sku, _bar in cod_rows:
                    prod_codes[str(_pid)] = str(_sku or _bar or "—")

            # Generar y adjuntar PDF oficial de Factura Autoimpresor 001-020
            pdf_bytes = generate_autoimpresor_invoice_pdf(
                factura_numero=sale.numero,
                order_numero=order.numero,
                customer_name=cust_name,
                customer_doc=cust_doc,
                customer_address=cust_dir,
                items=[
                    {
                        "cantidad": float(si.cantidad),
                        "codigo": prod_codes.get(str(si.product_id), "SERV") if si.product_id else "DELIV",
                        "descripcion": si.descripcion or "Producto",
                        "precio_unitario": float(si.precio_unitario),
                        "total": float((Decimal(str(si.cantidad)) * Decimal(str(si.precio_unitario))).quantize(Decimal("1"))),
                        "iva_tasa": float(si.iva_tasa if si.iva_tasa is not None else 10),
                    }
                    for si in sale_items_inputs
                ],
                total_pyg=tot_int,
                iva_10=int(round(float(sale.iva_10 or 0))),
                iva_5=int(round(float(sale.iva_5 or 0))),
                payment_label=payment_human,
                pickup_pin=pin4,
                fecha_emision_utc=sale.created_at,
                customer_phone=f"+{cust_phone}" if cust_phone else None,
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
        if not order and len(parts) >= 2:
            order = (
                await db.execute(
                    select(SalesOrder).where(SalesOrder.company_id == cid, SalesOrder.numero == parts[1]).limit(1)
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
    if order.estado in ("devuelto", "cancelado", "rechazado"):
        nc_msg = f" (Nota de Crédito {order.nota_credito_numero})" if order.nota_credito_numero else ""
        return {
            "valid": False,
            "not_found": False,
            "already_delivered": True,
            "detail": f"⛔ ALERTA: ESTE PEDIDO FUE ANULADO / DEVUELTO{nc_msg}. NO ENTREGAR MERCADERÍA.",
            "order": serialized,
        }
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


async def _verify_if_order_actually_paid(db: AsyncSession, order: SalesOrder) -> bool:
    """Reconciliación en vivo contra Bancard QR y PlugPay PIX para impedir borrar un pedido que ya recibió plata."""
    from sqlalchemy import or_
    from api.src.bancard_qr.models import BancardQrTransaction

    if order.payment_status == "pagado" or order.sale_id is not None:
        return True

    pay_method = (order.payment_method or "").lower()
    pay_ref = (order.payment_ref or "").strip()

    b_tx = (
        await db.execute(
            select(BancardQrTransaction)
            .where(
                BancardQrTransaction.company_id == order.company_id,
                BancardQrTransaction.status == "confirmed",
                or_(
                    BancardQrTransaction.hook_alias == pay_ref if pay_ref else False,
                    BancardQrTransaction.description.ilike(f"%{order.numero}%"),
                ),
            )
            .order_by(BancardQrTransaction.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if b_tx:
        order.payment_status = "pagado"
        order.payment_method = "bancard_qr"
        order.payment_ref = b_tx.hook_alias
        order.payment_ticket = b_tx.ticket_number or b_tx.hook_alias
        await db.commit()
        return True

    if pay_method == "plugpay_pix" and pay_ref:
        from api.src.plugpay import service as plugpay_service

        try:
            st_pix = await plugpay_service.get_pix_status(db, str(order.company_id), pay_ref)
            code_p = st_pix.get("status") if isinstance(st_pix, dict) else None
            if code_p is None and isinstance(st_pix, dict):
                code_p = st_pix.get("Status")
            if code_p == 1 or str(code_p).lower() in ("1", "approved", "paid", "confirmed"):
                order.payment_status = "pagado"
                await db.commit()
                return True
        except Exception:
            pass

    return False


async def delete_unpaid_order(
    db: AsyncSession,
    order_id: str,
    notify_customer: bool = False,
    motivo: str | None = None,
) -> dict:
    """
    Elimina físicamente un pedido que AÚN NO FUE PAGADO ni FACTURADO.
    Si detecta pago acreditado o factura emitida, bloquea el borrado y exige Devolución / Nota de Crédito.
    """
    import re
    from sqlalchemy.orm.attributes import flag_modified
    from api.src.companies.models import Company
    from api.src.tenants.models import Tenant
    from api.src.customers.models import Customer
    from api.src.whatsapp.models import WhatsAppConversation, WhatsAppMessage, MessageDirection, MessageStatus
    from api.src.whatsapp.meta_cloud_client import meta_cloud_client

    order = await get_order(db, order_id)
    if not order:
        raise ValueError("Pedido no encontrado")

    if order.sale_id or order.factura_numero:
        raise ValueError(
            f"Este pedido ya tiene la Factura Oficial {order.factura_numero or ''} emitida. "
            "No puede eliminarse; utilizá 'Devolución / Nota de Crédito (001-020)'."
        )

    is_paid = await _verify_if_order_actually_paid(db, order)
    if is_paid:
        raise ValueError(
            "Este pedido ya registra un pago digital acreditado (Bancard QR / PIX). "
            "Por normativa contable y fiscal no puede eliminarse; utilizá 'Devolución / Nota de Crédito (001-020)'."
        )

    order_num = order.numero
    cust = await db.get(Customer, order.customer_id) if order.customer_id else None
    cust_phone = re.sub(r"\D", "", (cust.telefono if cust and cust.telefono else "") or "")
    if not cust_phone:
        m_ph = re.search(r"Tel:\s*\+?(\d{8,15})", order.observaciones or "")
        if m_ph:
            cust_phone = m_ph.group(1)

    comp = await db.get(Company, order.company_id)
    tenant = await db.get(Tenant, comp.tenant_id) if comp else None

    if tenant and cust_phone:
        tail = cust_phone[-8:] if len(cust_phone) >= 8 else cust_phone
        conv = (
            await db.execute(
                select(WhatsAppConversation)
                .where(
                    WhatsAppConversation.tenant_id == tenant.id,
                    WhatsAppConversation.contact_phone.ilike(f"%{tail}%"),
                )
                .order_by(WhatsAppConversation.last_message_at.desc().nullslast(), WhatsAppConversation.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if conv and isinstance(conv.session_data, dict):
            s_data = dict(conv.session_data)
            if str(s_data.get("pending_order_id") or "") == str(order.id):
                s_data["pending_order_id"] = None
                s_data["pending_order_numero"] = None
                s_data["pending_payment_ref"] = None
                conv.session_data = s_data
                flag_modified(conv, "session_data")

        if notify_customer:
            try:
                meta_cfg = dict((tenant.config or {}).get("meta_whatsapp") or {}) if isinstance(tenant.config, dict) else {}
                is_pt = cust_phone.startswith("55")
                mot_line = f"\n📝 Motivo: _{motivo.strip()}_" if motivo and motivo.strip() else ""
                cancel_txt = (
                    f"ℹ️ *Pedido {order_num} cancelado*\n\n"
                    f"Informamos que seu pedido não pago *{order_num}* foi cancelado.{mot_line}\n"
                    f"Se desejar fazer um novo pedido no *Extra Supermercado Mayorista*, é só nos chamar por aqui! 🛒"
                    if is_pt
                    else f"ℹ️ *Pedido {order_num} anulado*\n\n"
                    f"Te informamos que tu pedido pendiente de pago *{order_num}* fue anulado.{mot_line}\n"
                    f"Cuando quieras hacer un nuevo pedido en *Extra Supermercado Mayorista*, escribinos por acá 🛒"
                )
                r_c = await meta_cloud_client.send_text_message(cust_phone, cancel_txt, cfg_override=meta_cfg)
                if conv and r_c.get("success"):
                    db.add(
                        WhatsAppMessage(
                            tenant_id=tenant.id,
                            conversation_id=conv.id,
                            direction=MessageDirection.outbound,
                            content=cancel_txt,
                            message_id=r_c.get("message_id"),
                            status=MessageStatus.sent,
                            sender_type="bot",
                            sender_name="Atención al Cliente Extra",
                        )
                    )
            except Exception:
                pass

    await db.delete(order)
    await db.commit()
    return {"deleted": True, "numero": order_num}


async def get_order_refundable_items(db: AsyncSession, order_id: str) -> dict:
    """
    Devuelve las líneas disponibles para Devolución / Nota de Crédito de un pedido pagado.
    Soporta tanto pedidos ya facturados en 001-020 como pedidos pagados pendientes de facturar.
    """
    from api.src.sales.models import Sale, SaleItem
    from api.src.returns import service as returns_service

    order = await get_order(db, order_id)
    if not order:
        raise ValueError("Pedido no encontrado")

    if order.sale_id:
        sale = await db.get(Sale, order.sale_id)
        s_items = list(
            (await db.execute(select(SaleItem).where(SaleItem.sale_id == order.sale_id))).scalars().all()
        )
        ya_dev = await returns_service.get_returned_quantities(db, order.sale_id)
        lines = []
        for si in s_items:
            orig = Decimal(str(si.cantidad or 0))
            prev_ret = ya_dev.get(str(si.id), Decimal("0"))
            disp = max(Decimal("0"), orig - prev_ret)
            lines.append({
                "key": str(si.id),
                "sale_item_id": str(si.id),
                "product_id": str(si.product_id) if si.product_id else None,
                "descripcion": si.descripcion or "Producto",
                "cantidad_original": float(orig),
                "cantidad_ya_devuelta": float(prev_ret),
                "cantidad_disponible": float(disp),
                "precio_unitario": float(si.precio_unitario or 0),
                "iva_tasa": float(si.iva_tasa if si.iva_tasa is not None else 10),
            })
        return {
            "order_id": str(order.id),
            "numero": order.numero,
            "requires_auto_invoice": False,
            "factura_numero": sale.numero if sale else order.factura_numero,
            "nota_credito_existente": order.nota_credito_numero,
            "lines": lines,
        }

    o_items = list(
        (await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))).scalars().all()
    )
    lines = [
        {
            "key": f"oi:{oi.id}",
            "sale_item_id": None,
            "product_id": str(oi.product_id) if oi.product_id else None,
            "descripcion": oi.descripcion or "Producto",
            "cantidad_original": float(oi.cantidad or 0),
            "cantidad_ya_devuelta": 0.0,
            "cantidad_disponible": float(oi.cantidad or 0),
            "precio_unitario": float(oi.precio_unitario or 0),
            "iva_tasa": float(oi.iva_tasa if oi.iva_tasa is not None else 10),
        }
        for oi in o_items
    ]
    deliv_fee = float(order.costo_delivery or 0)
    if deliv_fee > 0:
        lines.append({
            "key": "delivery_service",
            "sale_item_id": None,
            "product_id": None,
            "descripcion": "SERVICIO DE DELIVERY A DOMICILIO",
            "cantidad_original": 1.0,
            "cantidad_ya_devuelta": 0.0,
            "cantidad_disponible": 1.0,
            "precio_unitario": deliv_fee,
            "iva_tasa": 10.0,
        })
    return {
        "order_id": str(order.id),
        "numero": order.numero,
        "requires_auto_invoice": True,
        "factura_numero": None,
        "nota_credito_existente": order.nota_credito_numero,
        "lines": lines,
    }


async def process_whatsapp_order_return_and_nc(
    db: AsyncSession,
    order_id: str,
    user_id: str | None = None,
    motivo: str = "devolucion_voluntaria",
    motivo_detalle: str | None = None,
    selected_items: list[dict] | None = None,
    send_whatsapp_nc: bool = True,
) -> dict:
    """
    Procesa la devolución total o parcial de un pedido WhatsApp PAGADO:
    1) Si aún no tenía Factura 001-020, emite primero la Factura Oficial 001-020 (sin enviar pase QR de retiro).
    2) Crea y aprueba la Devolución oficial reponiendo stock y emitiendo la Nota de Crédito Oficial 001-020.
    3) Invalida el QR/PIN de retiro si la devolución es total, y envía el PDF de la Nota de Crédito al WhatsApp del cliente.
    """
    import logging
    import re
    from api.src.companies.models import Company
    from api.src.companies.service import get_canonical_company_info
    from api.src.tenants.models import Tenant
    from api.src.customers.models import Customer
    from api.src.sales.models import Sale, SaleItem
    from api.src.returns.schemas import ReturnCreate, ReturnItemInput, ReturnApprove
    from api.src.returns import service as returns_service, pdf_reports
    from api.src.whatsapp.order_pdf import generate_autoimpresor_invoice_pdf
    from api.src.whatsapp.meta_cloud_client import meta_cloud_client
    from api.src.whatsapp import service as whatsapp_service
    from api.src.whatsapp.models import WhatsAppMessage, MessageDirection, MessageStatus

    log = logging.getLogger("sales_orders.wa_return")
    order = await get_order(db, order_id)
    if not order:
        raise ValueError("Pedido no encontrado")

    is_paid = await _verify_if_order_actually_paid(db, order)
    if not is_paid and not order.sale_id:
        raise ValueError(
            "Este pedido no registra pago acreditado ni factura emitida. Podés eliminarlo directamente con 'Eliminar Pedido'."
        )

    auto_invoiced = False
    if not order.sale_id:
        await invoice_and_notify_whatsapp_order(
            db,
            order_id=str(order.id),
            user_id=user_id,
            punto_emision="001-020",
            send_pickup_whatsapp=False,
        )
        auto_invoiced = True
        order = await get_order(db, order_id)
        if not order or not order.sale_id:
            raise ValueError("No se pudo emitir la factura previa 001-020 para respaldar la Nota de Crédito.")

    sale = await db.get(Sale, order.sale_id)
    if not sale:
        raise ValueError("No se encontró la venta asociada al pedido.")

    sale_items = list(
        (await db.execute(select(SaleItem).where(SaleItem.sale_id == sale.id))).scalars().all()
    )
    ya_devuelto = await returns_service.get_returned_quantities(db, sale.id)

    ret_inputs: list[ReturnItemInput] = []
    if selected_items:
        used_sale_item_ids: set[str] = set()
        for req in selected_items:
            req_qty = Decimal(str(req.get("cantidad") or 0)).quantize(Decimal("0.001"))
            if req_qty <= Decimal("0"):
                continue
            matched_si = None
            req_sid = req.get("sale_item_id")
            if req_sid:
                matched_si = next((s for s in sale_items if str(s.id) == str(req_sid)), None)
            if not matched_si:
                req_pid = req.get("product_id")
                req_desc = str(req.get("descripcion") or "").strip().upper()
                for s in sale_items:
                    if str(s.id) in used_sale_item_ids:
                        continue
                    if req_pid and s.product_id and str(s.product_id) == str(req_pid):
                        matched_si = s
                        break
                    if not req_pid and not s.product_id and (s.descripcion or "").strip().upper() == req_desc:
                        matched_si = s
                        break
            if not matched_si:
                continue
            used_sale_item_ids.add(str(matched_si.id))
            disp = max(Decimal("0"), Decimal(str(matched_si.cantidad)) - ya_devuelto.get(str(matched_si.id), Decimal("0")))
            if disp <= Decimal("0"):
                continue
            final_qty = min(req_qty, disp)
            ret_inputs.append(
                ReturnItemInput(
                    sale_item_id=matched_si.id,
                    product_id=matched_si.product_id,
                    variant_id=matched_si.variant_id,
                    descripcion=matched_si.descripcion,
                    cantidad=final_qty,
                    precio_unitario=matched_si.precio_unitario,
                    iva_tasa=matched_si.iva_tasa if matched_si.iva_tasa is not None else Decimal("10"),
                    motivo_detalle=motivo_detalle,
                    condicion=str(req.get("condicion") or "buen_estado"),
                )
            )
    else:
        for s in sale_items:
            disp = max(Decimal("0"), Decimal(str(s.cantidad)) - ya_devuelto.get(str(s.id), Decimal("0")))
            if disp <= Decimal("0"):
                continue
            ret_inputs.append(
                ReturnItemInput(
                    sale_item_id=s.id,
                    product_id=s.product_id,
                    variant_id=s.variant_id,
                    descripcion=s.descripcion,
                    cantidad=disp,
                    precio_unitario=s.precio_unitario,
                    iva_tasa=s.iva_tasa if s.iva_tasa is not None else Decimal("10"),
                    motivo_detalle=motivo_detalle,
                    condicion="buen_estado",
                )
            )

    if not ret_inputs:
        raise ValueError("No quedan ítems disponibles para devolver en esta factura (ya fue devuelta en su totalidad).")

    uid_uuid = None
    if user_id:
        try:
            uid_uuid = uuid.UUID(str(user_id))
        except Exception:
            uid_uuid = None

    clean_motivo = motivo if motivo in returns_service.RETURN_MOTIVOS else "devolucion_voluntaria"
    ret_create = ReturnCreate(
        company_id=order.company_id,
        branch_id=order.branch_id,
        sale_id=sale.id,
        customer_id=order.customer_id,
        tipo="devolucion",
        motivo=clean_motivo,
        motivo_detalle=(motivo_detalle or f"Devolución pedido WhatsApp {order.numero}").strip(),
        moneda="PYG",
        tipo_cambio=Decimal("1"),
        items=ret_inputs,
        observaciones=f"Devolución / Nota de Crédito WhatsApp · Pedido {order.numero} · Factura {sale.numero}",
        user_id=uid_uuid,
    )
    created_ret = await returns_service.create_return(db, ret_create)
    approved_ret = await returns_service.approve_return(
        db,
        str(created_ret.id),
        ReturnApprove(aprobado_por=str(uid_uuid) if uid_uuid else None),
    )
    if not approved_ret:
        raise ValueError("No se pudo aprobar la devolución ni generar la Nota de Crédito.")

    nc_num = getattr(approved_ret, "nota_credito_numero", None)
    nc_err = getattr(approved_ret, "nota_credito_error", None)
    if nc_err and not nc_num:
        raise ValueError(f"Error al numerar Nota de Crédito en 001-020: {nc_err}")

    await db.refresh(sale)
    order.return_id = approved_ret.id
    order.nota_credito_numero = nc_num
    if sale.estado == "devuelto":
        order.estado = "devuelto"
        order.pickup_pin = None
        order.pickup_token = None
    order.observaciones = (
        f"{order.observaciones or ''}\n"
        f"[↩️ DEVOLUCIÓN {approved_ret.numero} · NC {nc_num or 'S/N'} · ₲ {int(approved_ret.total or 0):,}]".replace(",", ".")
    ).strip()
    order.updated_at = datetime.now(timezone.utc)
    await db.commit()

    if send_whatsapp_nc:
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
                is_pt = cust_phone.startswith("55")
                company_info = await get_canonical_company_info(db, str(order.company_id))
                ret_pdf_data = await returns_service.get_return_pdf_data(db, str(approved_ret.id), str(order.company_id))

                conv = (
                    await whatsapp_service.get_or_create_conversation(
                        db, tenant.id, cust_phone, name=cust.razon_social if cust else cust_phone
                    )
                    if tenant
                    else None
                )

                if auto_invoiced:
                    inv_pdf = generate_autoimpresor_invoice_pdf(
                        factura_numero=sale.numero,
                        order_numero=order.numero,
                        customer_name=(cust.razon_social if cust else None) or "CONSUMIDOR FINAL",
                        customer_doc=(cust.ruc or cust.ci if cust else None) or "44444401-7",
                        customer_address=(cust.direccion if cust else None) or order.direccion_entrega or "PEDRO JUAN CABALLERO",
                        items=[
                            {
                                "cantidad": float(si.cantidad),
                                "descripcion": si.descripcion or "Producto",
                                "precio_unitario": float(si.precio_unitario),
                                "total": float(si.total),
                                "iva_tasa": float(si.iva_tasa if si.iva_tasa is not None else 10),
                            }
                            for si in sale_items
                        ],
                        total_pyg=int(round(float(sale.total or 0))),
                        iva_10=int(round(float(sale.iva_10 or 0))),
                        iva_5=int(round(float(sale.iva_5 or 0))),
                        payment_label=f"PAGO DIGITAL ({order.payment_method or 'QR/PIX'})",
                        pickup_pin=None,
                        fecha_emision_utc=sale.created_at,
                    )
                    up_inv = await meta_cloud_client.upload_media(
                        inv_pdf, mime_type="application/pdf", filename=f"Factura_{sale.numero}.pdf", cfg_override=meta_cfg
                    )
                    if up_inv.get("success"):
                        await meta_cloud_client.send_document_message(
                            phone=cust_phone,
                            media_id=up_inv["media_id"],
                            filename=f"Factura_{sale.numero}.pdf",
                            caption=(
                                f"🧾 Nota Fiscal {sale.numero} (emitida para regularização com Nota de Crédito)"
                                if is_pt
                                else f"🧾 Factura Oficial {sale.numero} (emitida como respaldo fiscal de tu Nota de Crédito)"
                            ),
                            cfg_override=meta_cfg,
                        )

                if ret_pdf_data:
                    nc_pdf_bytes = pdf_reports.generate_nota_credito_pdf(
                        company_info, ret_pdf_data, copy_type="ORIGINAL: CLIENTE"
                    )
                    nc_filename = f"Nota_Credito_{nc_num or approved_ret.numero}.pdf"
                    up_nc = await meta_cloud_client.upload_media(
                        nc_pdf_bytes, mime_type="application/pdf", filename=nc_filename, cfg_override=meta_cfg
                    )
                    tot_nc_int = int(round(float(approved_ret.total or 0)))
                    tot_nc_fmt = "₲\u00A0" + f"{tot_nc_int:,}".replace(",", ".")
                    det_line = f"\n📝 Detalle: _{motivo_detalle.strip()}_" if motivo_detalle and motivo_detalle.strip() else ""
                    nc_caption = (
                        f"↩️ *Nota de Crédito Oficial {nc_num or approved_ret.numero} — Pedido {order.numero}*\n"
                        f"🧾 Ref. Nota Fiscal: *{sale.numero}*\n"
                        f"💰 Valor creditado: *{tot_nc_fmt}*{det_line}"
                        if is_pt
                        else f"↩️ *Nota de Crédito Oficial {nc_num or approved_ret.numero} — Pedido {order.numero}*\n"
                        f"🧾 Modifica Factura: *{sale.numero}*\n"
                        f"💰 Monto acreditado: *{tot_nc_fmt}*{det_line}"
                    )
                    if up_nc.get("success"):
                        r_nc = await meta_cloud_client.send_document_message(
                            phone=cust_phone,
                            media_id=up_nc["media_id"],
                            filename=nc_filename,
                            caption=nc_caption,
                            cfg_override=meta_cfg,
                        )
                    else:
                        r_nc = await meta_cloud_client.send_text_message(cust_phone, nc_caption, cfg_override=meta_cfg)
                    if conv and r_nc.get("success"):
                        db.add(
                            WhatsAppMessage(
                                tenant_id=tenant.id,
                                conversation_id=conv.id,
                                direction=MessageDirection.outbound,
                                content=f"[PDF {nc_filename}] {nc_caption}",
                                message_id=r_nc.get("message_id"),
                                status=MessageStatus.sent,
                                sender_type="bot",
                                sender_name="Facturación Extra Supermercado",
                            )
                        )
                        await db.commit()
            except Exception as wa_err:
                log.warning(f"No se pudo enviar PDF de Nota de Crédito {nc_num} por WhatsApp: {wa_err}")

    updated_order = await get_order_with_items(db, str(order.id))
    return {
        "order": updated_order,
        "return_id": str(approved_ret.id),
        "return_numero": approved_ret.numero,
        "factura_numero": sale.numero,
        "nota_credito_numero": nc_num,
        "auto_invoiced": auto_invoiced,
        "total_acreditado": float(approved_ret.total or 0),
    }
