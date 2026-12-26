"""Ventas QR Bancard -- QR dinamico via API HTTPS directa (generate-qr-express
/ revert), mostrado en la pantalla del Electron. Especificacion: "Qr en API
de Comercios v1.2 Vuelto QR" (Bancard/GlobalSI). Config real (public/private
key, commerce_code, branch_code, credenciales del callback) vive en
payment_integration_configs, provider='bancard_qr' -- ver payment_integrations
para el patron de guardado/saneado."""

import base64
import secrets
import uuid
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.bancard_qr.models import BancardQrTransaction
from api.src.payment_integrations import service as pi_service


class BancardQrConfigError(Exception):
    pass


class BancardQrApiError(Exception):
    def __init__(self, message: str, detail: dict | None = None):
        super().__init__(message)
        self.detail = detail or {}


async def _get_config(db: AsyncSession, company_id: str) -> dict:
    row = await pi_service.get_config(db, company_id, "bancard_qr")
    if not row or not row.config:
        raise BancardQrConfigError("No hay credenciales de Bancard QR configuradas para esta empresa")
    cfg = row.config
    required = ["base_url", "commerce_code", "branch_code", "public_key", "private_key"]
    missing = [k for k in required if not cfg.get(k)]
    if missing:
        raise BancardQrConfigError(f"Config de Bancard QR incompleta, faltan: {', '.join(missing)}")
    return cfg


def _basic_auth_header(public_key: str, private_key: str) -> str:
    # Prefijo "apps/" obligatorio antes de la clave publica, segun spec.
    raw = f"apps/{public_key}:{private_key}"
    token = base64.b64encode(raw.encode("utf-8")).decode("ascii")
    return f"Basic {token}"


async def generate_qr(db: AsyncSession, company_id: str, amount: int, description: str | None, punto_emision: str | None, cajero_id: str | None) -> BancardQrTransaction:
    cfg = await _get_config(db, company_id)
    auth_header = _basic_auth_header(cfg["public_key"], cfg["private_key"])
    url = f"{cfg['base_url']}/commerces/{cfg['commerce_code']}/branches/{cfg['branch_code']}/selling/generate-qr-express"

    payload: dict = {"amount": amount}
    if description:
        payload["description"] = description[:150]

    async with httpx.AsyncClient(timeout=30) as client:
        try:
            resp = await client.post(url, json=payload, headers={"Authorization": auth_header, "Content-Type": "application/json"})
        except httpx.RequestError as e:
            raise BancardQrApiError(f"No se pudo conectar con Bancard: {e}")

    if resp.status_code >= 400:
        raise BancardQrApiError(f"Bancard rechazo la generacion del QR (HTTP {resp.status_code})", detail=_safe_json(resp))

    body = _safe_json(resp)
    if body.get("status") != "success":
        raise BancardQrApiError("Bancard no confirmo la generacion del QR", detail=body)

    qr = body.get("qr_express") or {}
    hook_alias = qr.get("hook_alias")
    if not hook_alias:
        raise BancardQrApiError("La respuesta de Bancard no trajo hook_alias", detail=body)

    txn = BancardQrTransaction(
        id=uuid.uuid4(),
        company_id=uuid.UUID(str(company_id)),
        hook_alias=hook_alias,
        amount=amount,
        description=description,
        qr_url=qr.get("url"),
        qr_data=qr.get("qr_data"),
        status="pending",
        punto_emision=punto_emision,
        cajero_id=uuid.UUID(str(cajero_id)) if cajero_id else None,
    )
    db.add(txn)
    await db.commit()
    await db.refresh(txn)
    return txn


async def get_by_hook_alias(db: AsyncSession, company_id: str, hook_alias: str) -> BancardQrTransaction | None:
    result = await db.execute(
        select(BancardQrTransaction).where(
            BancardQrTransaction.company_id == uuid.UUID(str(company_id)),
            BancardQrTransaction.hook_alias == hook_alias,
        )
    )
    return result.scalar_one_or_none()


async def revert_qr(db: AsyncSession, company_id: str, hook_alias: str) -> BancardQrTransaction:
    txn = await get_by_hook_alias(db, company_id, hook_alias)
    if not txn:
        raise BancardQrApiError("QR no encontrado")
    if txn.status == "confirmed":
        raise BancardQrApiError("Este QR ya fue pagado, no se puede reversar")

    cfg = await _get_config(db, company_id)
    auth_header = _basic_auth_header(cfg["public_key"], cfg["private_key"])
    url = f"{cfg['base_url']}/commerces/{cfg['commerce_code']}/branches/{cfg['branch_code']}/selling/payments/revert/{hook_alias}"

    async with httpx.AsyncClient(timeout=30) as client:
        try:
            resp = await client.put(url, headers={"Authorization": auth_header})
        except httpx.RequestError as e:
            raise BancardQrApiError(f"No se pudo conectar con Bancard para reversar: {e}")

    body = _safe_json(resp)
    reverse = body.get("reverse") or body.get("payment") or {}

    # Independientemente del resultado exacto de Bancard, el QR ya no debe
    # poder confirmarse del lado del comercio -- si el callback de un pago ya
    # en curso llega despues, handle_callback() debe rechazarlo igual (ver
    # nota de la spec: "debe responder con error" si ya se pidio la reversa).
    txn.status = "reverted"
    txn.reverted = True
    txn.response_code = reverse.get("response_code")
    txn.response_description = reverse.get("response_description")
    await db.commit()
    await db.refresh(txn)
    return txn


async def handle_callback(db: AsyncSession, payload: dict) -> dict:
    """Procesa la notificacion de pago de Bancard. Debe responder en <5s,
    sin ningun trabajo pesado -- solo persistir el resultado."""
    payment = payload.get("payment") or {}
    hook_alias = payment.get("hook_alias")

    if not hook_alias:
        return {"status": "error", "messages": [{"level": "error", "key": "ConfirmedError", "description": "Falta hook_alias en la notificacion"}]}

    result = await db.execute(select(BancardQrTransaction).where(BancardQrTransaction.hook_alias == hook_alias))
    txn = result.scalar_one_or_none()
    if not txn:
        return {"status": "error", "messages": [{"level": "error", "key": "ConfirmedError", "description": f"No se encontro una venta QR con hook_alias {hook_alias}"}]}

    if txn.reverted:
        # Ya se pidio la reversa de este QR -- no se puede dar la venta por
        # buena aunque Bancard reporte el pago como confirmado (ver
        # recomendacion 3 de la spec).
        return {"status": "error", "messages": [{"level": "error", "key": "ConfirmedError", "description": "El comercio ya habia solicitado la reversa de este QR"}]}

    status = payment.get("status")
    try:
        txn.status = "confirmed" if status == "confirmed" else "failed"
        txn.response_code = payment.get("response_code")
        txn.response_description = payment.get("response_description")
        txn.ticket_number = str(payment.get("ticket_number") or "") or None
        txn.authorization_code = payment.get("authorization_code")
        txn.account_type = payment.get("account_type")
        txn.card_last_numbers = str(payment.get("card_last_numbers") or "") or None
        txn.bin = payment.get("bin")
        payer = payment.get("payer") or {}
        txn.payer_name = payer.get("name")
        txn.payer_lastname = payer.get("lastname")
        txn.raw_callback = str(payload)
        if txn.status == "confirmed":
            txn.confirmed_at = datetime.now(timezone.utc)
        await db.commit()
    except Exception:
        # Si Bancard notifico un pago EXITOSO pero no pudimos persistirlo de
        # nuestro lado (caida de DB, etc.), hay que responder error explicito
        # -- con eso Bancard revierte el pago automaticamente (escenario 2 de
        # su spec de "recepcion fallida"). Un 500 generico de FastAPI no
        # cumple el contrato esperado (status/messages).
        await db.rollback()
        return {"status": "error", "messages": [{"level": "error", "key": "ConfirmedError", "description": "No se pudo procesar la notificacion del lado del comercio"}]}

    # Si es un cobro del canal WhatsApp (punto_emision == 'WA' o Pedido WA-...), actualizar pedido y avisar en background (<50ms response a Bancard)
    if txn.status == "confirmed" and (txn.punto_emision == "WA" or "WA-" in (txn.description or "")):
        import asyncio
        asyncio.create_task(_notify_whatsapp_bancard_paid_bg(str(txn.hook_alias), txn.ticket_number, txn.description))

    return {"status": "success", "messages": [{"level": "success", "key": "Confirmed", "description": "Pago recibido con exito"}]}


async def _notify_whatsapp_bancard_paid_bg(hook_alias: str, ticket_number: str | None, description: str | None) -> None:
    """Actualiza SalesOrder como PAGADO y avisa automáticamente al cliente y a Supervisión cuando Bancard dispara el webhook."""
    import logging
    import re
    from sqlalchemy import or_
    from api.src.db import async_session_factory
    from api.src.auth.models import User  # noqa: F401
    from api.src.companies.models import Company
    from api.src.tenants.models import Tenant
    from api.src.customers.models import Customer
    from api.src.sales_orders.models import SalesOrder, SalesOrderItem
    from api.src.whatsapp.meta_cloud_client import meta_cloud_client
    from api.src.whatsapp import service as whatsapp_service
    from api.src.whatsapp.models import WhatsAppMessage, MessageDirection, MessageStatus
    from api.src.whatsapp.catalog_commerce import notify_supervision_new_order

    log = logging.getLogger("bancard_qr.wa_callback")
    try:
        m_num = re.search(r"(WA-\d{6}-\d{3,6})", str(description or ""))
        ord_num_hint = m_num.group(1) if m_num else None

        async with async_session_factory() as bg_db:
            conds = [SalesOrder.payment_ref == hook_alias]
            if ord_num_hint:
                conds.append(SalesOrder.numero == ord_num_hint)
            order = (
                await bg_db.execute(select(SalesOrder).where(or_(*conds)).order_by(SalesOrder.created_at.desc()).limit(1))
            ).scalar_one_or_none()
            if not order:
                return
            already_paid = order.payment_status == "pagado"
            order.payment_status = "pagado"
            order.payment_method = "bancard_qr"
            order.payment_ref = hook_alias
            if ticket_number:
                order.payment_ticket = str(ticket_number)
            if order.estado in ("borrador", "pendiente_aprobacion"):
                order.estado = "aprobado"
            if f"ref={hook_alias}" not in (order.observaciones or ""):
                t_lbl = f" boleta={ticket_number}" if ticket_number else ""
                order.observaciones = f"{order.observaciones or ''}\n[✅ PAGO bancard_qr ACREDITADO ref={hook_alias}{t_lbl}]".strip()
            await bg_db.commit()

            if already_paid:
                return

            comp = await bg_db.get(Company, order.company_id)
            tenant = await bg_db.get(Tenant, comp.tenant_id) if comp else None
            meta_cfg = dict((tenant.config or {}).get("meta_whatsapp") or {}) if tenant and isinstance(tenant.config, dict) else {}

            phone_digits = ""
            cust_name = "Cliente"
            if order.customer_id:
                cust = await bg_db.get(Customer, order.customer_id)
                if cust:
                    cust_name = cust.razon_social or cust_name
                    phone_digits = re.sub(r"\D", "", cust.telefono or "")
            if not phone_digits:
                m_ph = re.search(r"Tel:\s*\+?(\d{8,15})", order.observaciones or "")
                if m_ph:
                    phone_digits = m_ph.group(1)

            items = (await bg_db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))).scalars().all()
            tot_int = int(round(float(order.total or 0)))
            tot_fmt = "₲\u00A0" + f"{tot_int:,}".replace(",", ".")
            sum_lines = [
                f"• {int(it.cantidad)}× *{it.descripcion}* — ₲\u00A0{int(it.total):,}".replace(",", ".")
                for it in items
            ]
            deliv_fee_int = int(round(float(order.costo_delivery or 0)))
            if order.modalidad_entrega == "delivery":
                if deliv_fee_int > 0:
                    sum_lines.append(
                        f"• 1× *Servicio de Delivery* — ₲\u00A0{deliv_fee_int:,}".replace(",", ".")
                    )
                else:
                    sum_lines.append("• 🛵 *Servicio de Delivery* — GRATIS")
            summary = "\n".join(sum_lines)

            if phone_digits and tenant:
                from sqlalchemy.orm.attributes import flag_modified

                is_pt = phone_digits.startswith("55")
                bol_txt = f" (Boleta #{ticket_number})" if ticket_number else ""
                msg_txt = (
                    f"✅ *Pagamento confirmado automaticamente — Pedido {order.numero}!*\n\n"
                    f"Recebemos seu pagamento Bancard QR de *{tot_fmt}*{bol_txt}. Nossa equipe já está separando seu pedido e enviaremos sua *Nota Fiscal + QR de Retirada* por aqui assim que estiver pronto! 🛒"
                    if is_pt
                    else f"✅ *¡Pago acreditado automáticamente — Pedido {order.numero}!*\n\n"
                    f"Recibimos tu pago Bancard QR de *{tot_fmt}*{bol_txt}. Nuestro equipo ya está separando tu pedido y en minutos te enviamos por acá tu *Factura Oficial + QR de Retiro* apenas esté listo 🛒"
                )
                send_r = await meta_cloud_client.send_text_message(phone_digits, msg_txt, cfg_override=meta_cfg)
                conv = await whatsapp_service.get_or_create_conversation(bg_db, tenant.id, phone_digits, name=cust_name)
                c_sess = dict(conv.session_data or {})
                c_sess["pending_payment_ref"] = None
                c_sess["last_paid_notified_order_id"] = str(order.id)
                if send_r.get("success"):
                    bg_db.add(WhatsAppMessage(
                        tenant_id=tenant.id,
                        conversation_id=conv.id,
                        direction=MessageDirection.outbound,
                        content=msg_txt,
                        message_id=send_r.get("message_id"),
                        status=MessageStatus.sent,
                        sender_type="bot",
                        sender_name="ExtraBot Oficial",
                    ))

                # Si es Delivery y todavía no tiene pin GPS exacto, solicitar ubicación nativa automáticamente
                has_gps = "maps.google.com" in str(order.direccion_entrega or "").lower()
                if order.modalidad_entrega == "delivery" and not has_gps:
                    gps_prompt = (
                        f"📍 *Localização GPS para seu Delivery ({order.numero})*\n\n"
                        f"Toque em *Enviar localização* abaixo para que nosso entregador chegue direto no seu endereço:"
                        if is_pt
                        else f"📍 *Ubicación GPS para tu Delivery ({order.numero})*\n\n"
                        f"Tocá *Enviar ubicación* abajo para compartirnos tu punto exacto en el mapa y que nuestro repartidor llegue directo:"
                    )
                    gps_r = await meta_cloud_client.send_location_request(
                        phone=phone_digits,
                        body_text=gps_prompt,
                        cfg_override=meta_cfg,
                    )
                    c_sess["awaiting_post_paid_gps_order_id"] = str(order.id)
                    if gps_r.get("success"):
                        bg_db.add(WhatsAppMessage(
                            tenant_id=tenant.id,
                            conversation_id=conv.id,
                            direction=MessageDirection.outbound,
                            content=gps_prompt,
                            message_id=gps_r.get("message_id"),
                            status=MessageStatus.sent,
                            sender_type="bot",
                            sender_name="ExtraBot Oficial",
                        ))
                conv.session_data = c_sess
                flag_modified(conv, "session_data")
                await bg_db.commit()

            await notify_supervision_new_order(
                order_numero=order.numero,
                customer_name=cust_name,
                customer_phone=phone_digits,
                total_pyg=tot_int,
                items_summary=summary or "(ver detalle en PWA Extra Supervisor)",
                alert_phones_raw=meta_cfg.get("order_alert_phones"),
                payment_label=f"✅ PAGO BANCARD QR ACREDITADO (Boleta #{ticket_number or hook_alias}) — LISTO P/ FACTURAR EN PWA",
            )
    except Exception as exc:
        log.warning(f"Error en notificación background de pago WhatsApp {hook_alias}: {exc}")


def _safe_json(resp: httpx.Response) -> dict:
    try:
        return resp.json()
    except Exception:
        return {}
