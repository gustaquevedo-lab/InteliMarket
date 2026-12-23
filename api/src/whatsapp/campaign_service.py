"""IntelliZapp — Campaign engine, automation, segmentation & analytics."""

from datetime import datetime, timezone, timedelta
from decimal import Decimal
import logging
from uuid import UUID
import re

from sqlalchemy import select, func, and_, or_, update, delete
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("whatsapp.campaigns")

from api.src.whatsapp.models import (
    WhatsAppCampaign, WhatsAppCampaignRecipient, WhatsAppAutomationRule,
    WhatsAppTemplate, WhatsAppConfig, WhatsAppConversation, WhatsAppMessage,
    CampaignStatus, CampaignRecipientStatus, AutomationTriggerEvent,
    MessageDirection, MessageStatus,
)
from api.src.whatsapp.service import make_twilio_call, format_wa_template, get_wa_template
from api.src.whatsapp.meta_cloud_client import meta_cloud_client, is_meta_configured


# ═══════════════════════════════════════════════════════════════
# CAMPAIGNS
# ═══════════════════════════════════════════════════════════════

async def list_campaigns(db: AsyncSession, tenant_id: UUID, status: str | None = None):
    q = select(WhatsAppCampaign).where(WhatsAppCampaign.tenant_id == tenant_id)
    if status:
        q = q.where(WhatsAppCampaign.status == status)
    q = q.order_by(WhatsAppCampaign.created_at.desc()).limit(100)
    r = await db.execute(q)
    return r.scalars().all()


async def get_campaign(db: AsyncSession, campaign_id: UUID):
    r = await db.execute(select(WhatsAppCampaign).where(WhatsAppCampaign.id == campaign_id))
    return r.scalar_one_or_none()


async def create_campaign(db: AsyncSession, tenant_id: UUID, data: dict) -> WhatsAppCampaign:
    obj = WhatsAppCampaign(tenant_id=tenant_id, **data)
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj


async def update_campaign(db: AsyncSession, campaign_id: UUID, data: dict) -> WhatsAppCampaign:
    r = await db.execute(select(WhatsAppCampaign).where(WhatsAppCampaign.id == campaign_id))
    obj = r.scalar_one_or_none()
    if not obj:
        raise ValueError("Campaña no encontrada")
    for k, v in data.items():
        if v is not None:
            setattr(obj, k, v)
    obj.updated_at = func.now()
    await db.commit()
    await db.refresh(obj)
    return obj


async def delete_campaign(db: AsyncSession, campaign_id: UUID):
    r = await db.execute(select(WhatsAppCampaign).where(WhatsAppCampaign.id == campaign_id))
    obj = r.scalar_one_or_none()
    if not obj:
        raise ValueError("Campaña no encontrada")
    # Delete recipients first
    await db.execute(
        delete(WhatsAppCampaignRecipient).where(WhatsAppCampaignRecipient.campaign_id == campaign_id)
    )
    await db.delete(obj)
    await db.commit()


async def launch_campaign(db: AsyncSession, campaign_id: UUID):
    """Resolve segment → create recipients → mark as sending."""
    r = await db.execute(select(WhatsAppCampaign).where(WhatsAppCampaign.id == campaign_id))
    campaign = r.scalar_one_or_none()
    if not campaign:
        raise ValueError("Campaña no encontrada")
    if campaign.status in (CampaignStatus.sending, CampaignStatus.completed):
        raise ValueError("La campaña ya está en ejecución o completada")

    recipients = await _resolve_segment(db, campaign.tenant_id, campaign.segment_filters or {})
    if not recipients:
        raise ValueError("El segmento no devolvió destinatarios")

    # Bulk create recipients
    for rec in recipients:
        db.add(WhatsAppCampaignRecipient(
            campaign_id=campaign.id,
            tenant_id=campaign.tenant_id,
            customer_id=rec.get("customer_id"),
            contact_phone=rec["phone"],
            contact_name=rec.get("name"),
            status=CampaignRecipientStatus.pending,
        ))

    campaign.total_recipients = len(recipients)
    campaign.status = CampaignStatus.scheduled
    if not campaign.scheduled_at:
        campaign.scheduled_at = datetime.now(timezone.utc)
    await db.commit()
    return {"recipients_created": len(recipients)}


async def _resolve_segment(db: AsyncSession, tenant_id: UUID, filters: dict) -> list[dict]:
    """Resolve segment filters into a list of {phone, name, customer_id} dicts.

    Supported filters:
      - zona: list[str] — customer zone/neighborhood
      - producto_comprado: list[str] — product IDs they've bought
      - frecuencia_min: int — minimum purchase frequency (in last 90d)
      - monto_min: int — minimum total purchased (in last 90d)
      - dias_inactivo: int — days since last purchase
      - con_credito: bool — has credit limit
    """
    from api.src.customers.models import Customer
    from api.src.companies.models import Company
    from api.src.sales.models import Sale

    comp_res = await db.execute(select(Company.id).where(Company.tenant_id == tenant_id).limit(1))
    cid = comp_res.scalar_one_or_none() or tenant_id
    q = select(Customer).where(Customer.company_id == cid)

    zona = filters.get("zona")
    if zona:
        q = q.where(Customer.ciudad.in_(zona))

    r = await db.execute(q)
    customers = r.scalars().all()

    # If no filters, default to customers with phones
    if not filters or not any(k for k in filters if k != "con_credito"):
        return [
            {"customer_id": c.id, "phone": c.telefono, "name": c.razon_social}
            for c in customers if c.telefono
        ][:5000]

    results = []
    ninety_days_ago = datetime.now(timezone.utc).date() - timedelta(days=90)

    for c in customers:
        if not c.telefono:
            continue

        # Frequency filter
        freq_min = filters.get("frecuencia_min")
        if freq_min:
            r = await db.execute(
                select(func.count(Sale.id))
                .where(
                    Sale.customer_id == c.id,
                    Sale.fecha >= ninety_days_ago,
                    Sale.estado == "confirmado",
                )
            )
            freq = r.scalar() or 0
            if freq < freq_min:
                continue

        # Amount filter
        monto_min = filters.get("monto_min")
        if monto_min:
            r = await db.execute(
                select(func.coalesce(func.sum(Sale.total), 0))
                .where(
                    Sale.customer_id == c.id,
                    Sale.fecha >= ninety_days_ago,
                    Sale.estado == "confirmado",
                )
            )
            total = r.scalar() or Decimal("0")
            if total < monto_min:
                continue

        # Inactivity filter
        dias_inactivo = filters.get("dias_inactivo")
        if dias_inactivo:
            r = await db.execute(
                select(func.max(Sale.fecha))
                .where(Sale.customer_id == c.id, Sale.estado == "confirmado")
            )
            last_date = r.scalar()
            if last_date:
                last_dt = last_date.date() if hasattr(last_date, "date") else last_date
                days_since = (datetime.now(timezone.utc).date() - last_dt).days
                if days_since < dias_inactivo:
                    continue
            else:
                continue  # Never bought

        results.append({
            "customer_id": c.id,
            "phone": c.telefono,
            "name": c.razon_social,
        })

        if len(results) >= 5000:
            break

    return results


async def send_campaign_batch(db: AsyncSession, campaign_id: UUID, batch_size: int = 50):
    """Send pending recipients in batch via Twilio."""
    r = await db.execute(select(WhatsAppCampaign).where(WhatsAppCampaign.id == campaign_id))
    campaign = r.scalar_one_or_none()
    if not campaign:
        return {"sent": 0, "errors": 0}

    # Configuración de Evolution API y guardrails anti-baneo
    from api.src.whatsapp.evolution_client import (
        evolution_client,
        apply_spintax,
        human_campaign_pause,
    )

    allowed, guard_reason = evolution_client.check_campaign_guardrails()
    if not allowed:
        return {"sent": 0, "errors": 0, "paused": True, "detail": guard_reason}

    # Resolve template
    template_content = campaign.message_template
    if not template_content and campaign.template_id:
        t_r = await db.execute(select(WhatsAppTemplate).where(WhatsAppTemplate.id == campaign.template_id))
        tmpl = t_r.scalar_one_or_none()
        if tmpl:
            template_content = tmpl.content

    if not template_content:
        return {"sent": 0, "errors": 0, "error": "No hay template definido"}

    # Get pending recipients
    r = await db.execute(
        select(WhatsAppCampaignRecipient)
        .where(
            WhatsAppCampaignRecipient.campaign_id == campaign_id,
            WhatsAppCampaignRecipient.status == CampaignRecipientStatus.pending,
        )
        .limit(batch_size)
    )
    pending = r.scalars().all()
    if not pending:
        # Mark campaign as completed
        campaign.status = CampaignStatus.completed
        campaign.completed_at = datetime.now(timezone.utc)
        await db.commit()
        return {"sent": 0, "errors": 0, "done": True}

    seg_filters = campaign.segment_filters if isinstance(campaign.segment_filters, dict) else {}
    use_meta_channel = seg_filters.get("provider") == "meta_cloud" or bool(seg_filters.get("meta_template_name"))
    meta_cfg = {}
    if use_meta_channel:
        from api.src.tenants.models import Tenant
        tenant_obj = await db.get(Tenant, campaign.tenant_id)
        if tenant_obj and isinstance(tenant_obj.config, dict):
            meta_cfg = dict(tenant_obj.config.get("meta_whatsapp") or {})
        use_meta_channel = is_meta_configured(meta_cfg)

    sent = 0
    errors = 0
    consecutive_errors = 0
    for rec in pending:
        if not use_meta_channel:
            allowed, guard_reason = evolution_client.check_campaign_guardrails()
            if not allowed:
                campaign.error_message = guard_reason
                break

        try:
            # Replace variables and spintax in template
            content = template_content
            if rec.contact_name:
                content = content.replace("{cliente}", rec.contact_name)
            if rec.customer_id:
                content = content.replace("{cliente_id}", str(rec.customer_id))
            content = apply_spintax(content)

            if use_meta_channel:
                meta_tpl = seg_filters.get("meta_template_name")
                meta_lang = seg_filters.get("meta_template_language") or "es"
                if meta_tpl:
                    evo_resp = await meta_cloud_client.send_template_message(
                        rec.contact_phone,
                        meta_tpl,
                        language_code=meta_lang,
                        body_params=[rec.contact_name or "Cliente", content],
                        cfg_override=meta_cfg,
                    )
                else:
                    evo_resp = await meta_cloud_client.send_text_message(
                        rec.contact_phone, content, cfg_override=meta_cfg
                    )
                if not evo_resp.get("success"):
                    raise RuntimeError(evo_resp.get("detail", "Error enviando vía Meta Cloud API"))
            else:
                evo_resp = await evolution_client.send_text_message(rec.contact_phone, content)
                if not evo_resp.get("success"):
                    if evo_resp.get("status") == "sin_whatsapp_activo":
                        rec.status = CampaignRecipientStatus.failed.value
                        rec.error_message = "Número sin WhatsApp activo (omitido)"
                        errors += 1
                        await db.flush()
                        continue
                    raise RuntimeError(evo_resp.get("detail", "Error enviando vía Evolution API"))

                evolution_client.record_campaign_send()
            consecutive_errors = 0
            rec.status = CampaignRecipientStatus.sent.value
            rec.sent_at = datetime.now(timezone.utc)
            rec.error_message = None
            sent += 1

            # Create a conversation entry if doesn't exist
            from api.src.whatsapp.service import get_or_create_conversation
            conv = await get_or_create_conversation(db, campaign.tenant_id, rec.contact_phone, rec.contact_name)
            msg = WhatsAppMessage(
                tenant_id=campaign.tenant_id,
                conversation_id=conv.id,
                direction=MessageDirection.outbound.value,
                content=content,
                message_id=evo_resp.get("message_id"),
                status=MessageStatus.sent.value,
                command="campaign",
            )
            db.add(msg)
            await human_campaign_pause(sent)
        except Exception as e:
            rec.status = CampaignRecipientStatus.failed.value
            rec.error_message = str(e)[:500]
            errors += 1
            consecutive_errors += 1
            if consecutive_errors >= 5:
                campaign.error_message = "Campaña pausada automáticamente por errores consecutivos (circuit breaker anti-baneo)."
                await db.flush()
                break

        await db.flush()

    campaign.sent_count = (campaign.sent_count or 0) + sent
    await db.commit()

    return {"sent": sent, "errors": errors, "remaining": len(pending) - sent - errors}


# ═══════════════════════════════════════════════════════════════
# AUTOMATION RULES
# ═══════════════════════════════════════════════════════════════

async def seed_default_rules(db: AsyncSession, tenant_id: UUID):
    """Inicializa reglas automáticas estándar para Extra Supermercado."""
    defaults = [
        {
            "name": "Envío de Ticket Digital + Puntos ExtraClub",
            "trigger_event": AutomationTriggerEvent.sale_created.value,
            "message_template": "🛒 *¡Gracias por tu compra en Extra Supermercado!*\n\n📄 Ticket Digital: *#{NUMERO}*\n💰 Total: *Gs. {TOTAL}*\n⭐ Sumaste *{PUNTOS} Puntos ExtraClub*.\n\n¡Te esperamos pronto en nuestras sucursales!",
            "delay_minutes": 0,
            "active": True,
        },
        {
            "name": "Aviso de Pago y Acreditación de Saldo",
            "trigger_event": AutomationTriggerEvent.payment_received.value,
            "message_template": "💵 *Pago Acreditado — Extra Supermercado*\nConfirmamos la recepción de tu pago por *Gs. {MONTO}*. ¡Muchas gracias por tu puntualidad!",
            "delay_minutes": 0,
            "active": True,
        },
        {
            "name": "Alerta Preventiva de Cuota por Vencer",
            "trigger_event": AutomationTriggerEvent.payment_overdue.value,
            "message_template": "🔔 *Recordatorio de Cuota — Extra Supermercado*\nEstimado/a cliente, te informamos que tenés una cuota de crédito pendiente de pago.\nPodés abonar en caja de cualquier sucursal o por transferencia bancaria.",
            "delay_minutes": 0,
            "active": True,
        },
        {
            "name": "Alerta de Quiebre de Stock en Góndola",
            "trigger_event": AutomationTriggerEvent.stock_below_minimum.value,
            "message_template": "⚠️ *Alerta Interna de Salón*: El producto {PRODUCTO} ha alcanzado el umbral mínimo de reposición.",
            "delay_minutes": 0,
            "active": True,
        },
    ]
    for r_data in defaults:
        db.add(WhatsAppAutomationRule(tenant_id=tenant_id, **r_data))
    await db.commit()


async def list_automation_rules(db: AsyncSession, tenant_id: UUID, active_only: bool = False):
    q = select(WhatsAppAutomationRule).where(WhatsAppAutomationRule.tenant_id == tenant_id)
    if active_only:
        q = q.where(WhatsAppAutomationRule.active == True)
    q = q.order_by(WhatsAppAutomationRule.created_at.desc())
    r = await db.execute(q)
    rules = list(r.scalars().all())
    if not rules and not active_only:
        await seed_default_rules(db, tenant_id)
        r2 = await db.execute(q)
        rules = list(r2.scalars().all())
    return rules


async def get_automation_rule(db: AsyncSession, rule_id: UUID):
    r = await db.execute(select(WhatsAppAutomationRule).where(WhatsAppAutomationRule.id == rule_id))
    return r.scalar_one_or_none()


async def create_automation_rule(db: AsyncSession, tenant_id: UUID, data: dict) -> WhatsAppAutomationRule:
    obj = WhatsAppAutomationRule(tenant_id=tenant_id, **data)
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj


async def update_automation_rule(db: AsyncSession, rule_id: UUID, data: dict) -> WhatsAppAutomationRule:
    r = await db.execute(select(WhatsAppAutomationRule).where(WhatsAppAutomationRule.id == rule_id))
    obj = r.scalar_one_or_none()
    if not obj:
        raise ValueError("Regla no encontrada")
    for k, v in data.items():
        if v is not None:
            setattr(obj, k, v)
    obj.updated_at = func.now()
    await db.commit()
    await db.refresh(obj)
    return obj


async def delete_automation_rule(db: AsyncSession, rule_id: UUID):
    r = await db.execute(select(WhatsAppAutomationRule).where(WhatsAppAutomationRule.id == rule_id))
    obj = r.scalar_one_or_none()
    if not obj:
        raise ValueError("Regla no encontrada")
    await db.delete(obj)
    await db.commit()


async def trigger_automation(db: AsyncSession, tenant_id: UUID, event: str, context: dict):
    """Execute all automation rules that match the event.

    context must include:
      - customer_id (UUID)
      - customer_phone (str)
      - customer_name (str, optional)
      - plus any event-specific variables for template substitution
    """
    from api.src.whatsapp.service import get_or_create_conversation, reply_to_conversation

    try:
        trigger = AutomationTriggerEvent(event)
    except ValueError:
        return {"triggered": 0, "error": f"Evento desconocido: {event}"}

    r = await db.execute(
        select(WhatsAppAutomationRule).where(
            WhatsAppAutomationRule.tenant_id == tenant_id,
            WhatsAppAutomationRule.trigger_event == trigger.value,
            WhatsAppAutomationRule.active == True,
        )
    )
    rules = r.scalars().all()
    if not rules:
        return {"triggered": 0}

    triggered = 0
    phone = context.get("customer_phone", "")
    customer_name = context.get("customer_name", "Cliente")

    for rule in rules:
        try:
            # Resolve template
            template_content = rule.message_template
            if not template_content and rule.template_id:
                t_r = await db.execute(select(WhatsAppTemplate).where(WhatsAppTemplate.id == rule.template_id))
                tmpl = t_r.scalar_one_or_none()
                if tmpl:
                    template_content = tmpl.content

            if not template_content:
                continue

            # Replace variables
            content = template_content
            for k, v in context.items():
                if isinstance(v, str) or isinstance(v, (int, float, Decimal)):
                    content = content.replace(f"{{{k}}}", str(v))
            content = content.replace("{cliente}", customer_name)

            # Get config and send
            config_r = await db.execute(
                select(WhatsAppConfig).where(
                    WhatsAppConfig.tenant_id == tenant_id,
                    WhatsAppConfig.enabled == True,
                )
            )
            config = config_r.scalar_one_or_none()
            if not config:
                continue

            if rule.delay_minutes > 0:
                # For delayed sends, store in a queue table or handle via scheduler
                # For now, we send immediately
                pass

            twilio_resp = await make_twilio_call(phone, content, config)
            conv = await get_or_create_conversation(db, tenant_id, phone, customer_name)

            msg = WhatsAppMessage(
                tenant_id=tenant_id,
                conversation_id=conv.id,
                direction=MessageDirection.outbound,
                content=content,
                message_id=twilio_resp.get("sid"),
                status=MessageStatus.sent,
                command=f"auto:{event}",
            )
            db.add(msg)
            triggered += 1
        except Exception as err:
            logger.warning(f"Error ejecutando regla de automatización {rule.id} ({event}): {err}")

    await db.commit()
    return {"triggered": triggered, "total_rules": len(rules)}


# ═══════════════════════════════════════════════════════════════
# ANALYTICS
# ═══════════════════════════════════════════════════════════════

async def get_campaign_analytics(db: AsyncSession, tenant_id: UUID) -> dict:
    total_r = await db.execute(
        select(func.count(WhatsAppCampaign.id))
        .where(WhatsAppCampaign.tenant_id == tenant_id)
    )
    total_campaigns = total_r.scalar() or 0

    active_r = await db.execute(
        select(func.count(WhatsAppCampaign.id))
        .where(
            WhatsAppCampaign.tenant_id == tenant_id,
            WhatsAppCampaign.status.in_(["scheduled", "sending"]),
        )
    )
    active_campaigns = active_r.scalar() or 0

    total_sent_r = await db.execute(
        select(func.coalesce(func.sum(WhatsAppCampaign.sent_count), 0))
        .where(WhatsAppCampaign.tenant_id == tenant_id)
    )
    total_messages_sent = total_sent_r.scalar() or 0

    total_delivered_r = await db.execute(
        select(func.coalesce(func.sum(WhatsAppCampaign.delivered_count), 0))
        .where(WhatsAppCampaign.tenant_id == tenant_id)
    )
    total_delivered = total_delivered_r.scalar() or 0

    total_replied_r = await db.execute(
        select(func.coalesce(func.sum(WhatsAppCampaign.replied_count), 0))
        .where(WhatsAppCampaign.tenant_id == tenant_id)
    )
    total_replied = total_replied_r.scalar() or 0

    # Automation rules
    rules_r = await db.execute(
        select(func.count(WhatsAppAutomationRule.id))
        .where(WhatsAppAutomationRule.tenant_id == tenant_id, WhatsAppAutomationRule.active == True)
    )
    active_rules = rules_r.scalar() or 0

    delivery_rate = (total_delivered / total_messages_sent * 100) if total_messages_sent > 0 else 0
    reply_rate = (total_replied / total_delivered * 100) if total_delivered > 0 else 0

    return {
        "total_campaigns": total_campaigns,
        "active_campaigns": active_campaigns,
        "total_messages_sent": total_messages_sent,
        "total_delivered": total_delivered,
        "total_replied": total_replied,
        "delivery_rate_pct": round(delivery_rate, 1),
        "reply_rate_pct": round(reply_rate, 1),
        "active_automation_rules": active_rules,
    }


async def get_campaign_recipients(db: AsyncSession, campaign_id: UUID, status: str | None = None, limit: int = 500):
    q = select(WhatsAppCampaignRecipient).where(WhatsAppCampaignRecipient.campaign_id == campaign_id)
    if status:
        q = q.where(WhatsAppCampaignRecipient.status == status)
    q = q.order_by(WhatsAppCampaignRecipient.created_at.desc()).limit(limit)
    r = await db.execute(q)
    return r.scalars().all()


# ═══════════════════════════════════════════════════════════════
# CHATBOT TEST / SIMULATOR
# ═══════════════════════════════════════════════════════════════

async def chatbot_test(
    db: AsyncSession,
    tenant_id: UUID,
    message: str,
    conversation_id: UUID | None = None,
    reset: bool = False,
) -> dict:
    """Process a test message through the real chatbot engine.
    Creates/retrieves a test conversation and returns the chatbot response.
    """
    from api.src.whatsapp.chatbot import ChatbotEngine, ChatbotFlow

    if conversation_id and not reset:
        r = await db.execute(
            select(WhatsAppConversation).where(
                WhatsAppConversation.id == conversation_id,
                WhatsAppConversation.tenant_id == tenant_id,
            )
        )
        conversation = r.scalar_one_or_none()
        if not conversation:
            conversation_id = None

    if not conversation_id:
        conversation = WhatsAppConversation(
            tenant_id=tenant_id,
            contact_name="Test Simulador",
            contact_phone="+595990000000",
            status="simulated",
            session_state="idle",
        )
        db.add(conversation)
        await db.commit()
        await db.refresh(conversation)

    engine = ChatbotEngine(db, tenant_id)
    response = await engine.process_message(conversation, message)

    conversation.session_state = response.get("next_state", "idle")
    await db.commit()

    return {
        "response_text": response.get("text", ""),
        "buttons": response.get("buttons", []),
        "next_state": response.get("next_state", "idle"),
        "state_description": ChatbotFlow.get_state_description(response.get("next_state", "idle")),
        "conversation_id": str(conversation.id),
    }
