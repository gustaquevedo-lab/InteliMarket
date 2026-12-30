import logging
from pathlib import Path
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Header, UploadFile, File, Form
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy import select, delete, func, or_, and_
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.config import settings
import httpx
from zoneinfo import ZoneInfo
from api.src.whatsapp.schemas import (
    WhatsAppConfigCreate, WhatsAppConfigUpdate, WhatsAppConfigResponse,
    WhatsAppConversationResponse, WhatsAppMessageResponse,
    WhatsAppTemplateCreate, WhatsAppTemplateUpdate, WhatsAppTemplateResponse,
    TwilioWebhook, SendMessageRequest, WhatsAppStats,
    AssignConversationRequest, SetHandlingModeRequest, CreateInternalNoteRequest, AgentItemResponse,
    AITrainingExampleCreate, AITrainingExampleUpdate, AITrainingExampleResponse,
    AITrainingSimulateRequest, AITrainingSimulateResponse,
    CustomerProfileResponse,
)
from api.src.auth.models import User
from api.src.whatsapp import service as whatsapp_service
from api.src.whatsapp.models import (
    WhatsAppConversation,
    WhatsAppMessage,
    WhatsAppCampaign,
    WhatsAppCampaignRecipient,
    MessageDirection,
    MessageStatus,
    ConversationStatus,
    WhatsAppAITrainingExample,
)
from api.src.whatsapp.evolution_client import (
    evolution_client,
    normalize_phone_e164,
    save_media_file_to_uploads,
    _UPLOADS_DIR,
)
from api.src.whatsapp.meta_cloud_client import (
    meta_cloud_client,
    resolve_meta_credentials,
    is_meta_configured,
    verify_meta_signature,
    parse_meta_webhook_payload,
)
from api.src.whatsapp.watchdog import get_watchdog_status, trigger_watchdog_check

logger = logging.getLogger("whatsapp.router")

_OPTIN_PATTERN = re.compile(
    r"^\s*(s[íi]|sim|yes|ok|dale|confirmo|acepto|quiero)\s*[!.]*\s*$",
    re.IGNORECASE,
)

# Conjunto en memoria para evitar ejecuciones concurrentes del Agente IA en la misma conversación
_active_agent_conversations: set = set()


router = APIRouter(prefix="/api/v1/whatsapp", tags=["whatsapp"])


def _val(obj, default=""):
    if obj is None:
        return default
    if hasattr(obj, "value"):
        return obj.value
    return str(obj)


@router.get("/config", response_model=WhatsAppConfigResponse)
async def get_config(
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    tenant_id = UUID(user["tenant_id"])
    config = await whatsapp_service.get_config(db, tenant_id)
    if not config:
        raise HTTPException(status_code=404, detail="Configuración no encontrada")
    return WhatsAppConfigResponse.from_config(config)


@router.put("/config", response_model=WhatsAppConfigResponse)
async def save_config(
    body: WhatsAppConfigCreate,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    tenant_id = UUID(user["tenant_id"])
    data = body.model_dump()
    config = await whatsapp_service.save_config(db, tenant_id, data)
    return WhatsAppConfigResponse.from_config(config)


@router.get("/chatbot-config")
async def get_chatbot_config(
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    from api.src.tenants.models import Tenant
    tenant_id = UUID(user["tenant_id"])
    tenant = await db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant no encontrado")

    cfg = await whatsapp_service.get_config(db, tenant_id)
    t_cfg = tenant.config or {}
    bot_cfg = t_cfg.get("chatbot", {})

    default_config = {
        "bot_name": "ExtraBot",
        "auto_reply": cfg.auto_reply if cfg else True,
        "welcome_message": "¡Hola {cliente}! 👋 Bienvenido al canal oficial de atención de Extra Supermercado.",
        "out_of_hours_message": "¡Hola! En este momento nuestras sucursales se encuentran cerradas. Nuestro horario de atención es de Lunes a Sábados de 07:00 a 21:00 hs y Domingos de 07:30 a 13:00 hs. Dejanos tu consulta y te responderemos ni bien abramos.",
        "business_hours_start": "07:00",
        "business_hours_end": "21:00",
        "business_days": ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado"],
        "modules_enabled": {
            "catalog_search": True,
            "extraclub_points": True,
            "order_tracking": True,
            "supermarket_info": True,
            "human_handoff": True,
        },
        "keywords": [
            {
                "id": "kw-delivery",
                "name": "Envíos a Domicilio",
                "keywords": ["delivery", "envio", "envíos", "domicilio", "flete"],
                "response": "🚚 *Envíos a Domicilio — Extra Supermercado*\n\nRealizamos entregas de Lunes a Sábados de 08:00 a 19:00 hs.\n📍 *Cobertura:* Radio de hasta 15 km de nuestras sucursales.\n💵 *Costo de envío:* Gs. 15.000 (¡Envío GRATIS en compras superiores a Gs. 300.000!).\n\nPodés pasarnos tu lista de compras por este chat indicando los productos.",
                "active": True,
            },
            {
                "id": "kw-banco",
                "name": "Datos Bancarios y Pagos",
                "keywords": ["transferencia", "banco", "alias", "pix", "datos bancarios", "cuenta", "pagar"],
                "response": "💳 *Datos Bancarios Oficiales — Extra Supermercado*\n\n🏦 *Banco:* Banco Continental\n📄 *Razón Social:* GRUPO SANTA TERESA E.A.S.\n🆔 *RUC:* 80150377-9\n🔢 *Cta. Cte. Gs:* 01-2345678-01\n📲 *Alias / PIX:* compras@superextra.com.py\n\n_Por favor envianos tu comprobante por este medio una vez realizada la transferencia._",
                "active": True,
            },
            {
                "id": "kw-carniceria",
                "name": "Carnicería y Cortes Asado",
                "keywords": ["carniceria", "carnicería", "asado", "costilla", "vacio", "vacío", "carne"],
                "response": "🥩 *Cortes Especiales & Carnicería — Extra Supermercado*\n\n¡Cortes frescos envasados al vacío y seleccionados para tu asado!\n🔥 Costilla de primera\n🔥 Tapa cuadril, vacío y colita\n🔥 Chorizos parrilleros artesanales\n\nEscribí el nombre del corte para consultar precio en Gs. o acercate a cualquiera de nuestras sucursales.",
                "active": True,
            },
        ],
        "custom_menu_options": [
            {
                "id": "opt-delivery",
                "number": "6",
                "title": "Envíos & Delivery a Domicilio",
                "response": "🚚 *Envíos a Domicilio — Extra Supermercado*\n\nRealizamos entregas de Lunes a Sábados de 08:00 a 19:00 hs.\n📍 *Cobertura:* Radio de hasta 15 km de sucursales.\n💵 *Costo:* Gs. 15.000 (¡Gratis a partir de Gs. 300.000!).\n\nDejanos tu lista de productos para coordinar despacho.",
                "active": True,
            },
            {
                "id": "opt-banco",
                "number": "7",
                "title": "Cuentas Bancarias & Pagos",
                "response": "💳 *Datos Bancarios Oficiales — Extra Supermercado*\n\n🏦 *Banco:* Banco Continental\n📄 *Razón Social:* GRUPO SANTA TERESA E.A.S.\n🆔 *RUC:* 80150377-9\n🔢 *Cta. Cte. Gs:* 01-2345678-01\n📲 *Alias / PIX:* compras@superextra.com.py",
                "active": True,
            },
        ],
        "mode": "ai_agent",  # "ai_agent" (Qwen 2.5 local) | "flow_legacy"
        "ai_agent": {
            "model": "qwen3:4b",
            "custom_instructions": "",
            "emphasis_promotions": "",
            "cross_selling_active": True,
            "cart_pdf_active": True,
        },
    }
    merged = {**default_config, **bot_cfg}
    # Asegurar que keywords y custom_menu_options existan en el resultado
    if "keywords" not in merged:
        merged["keywords"] = default_config["keywords"]
    if "custom_menu_options" not in merged:
        merged["custom_menu_options"] = default_config["custom_menu_options"]
    if "mode" not in merged:
        merged["mode"] = default_config["mode"]
    if "ai_agent" not in merged:
        merged["ai_agent"] = default_config["ai_agent"]
    merged["auto_reply"] = cfg.auto_reply if cfg else True
    return merged


@router.get("/ai-agent/status")
async def get_ai_agent_status(
    user: dict = Depends(require_auth),
):
    """Verifica el estado del Agente IA (Gemini 3.5 Flash Lite primario + Ollama Qwen3 fallback)."""
    ollama_url = (getattr(settings, "ollama_base_url", None) or "http://100.72.38.119:11434/v1").rstrip("/")
    base = ollama_url[:-3] if ollama_url.endswith("/v1") else ollama_url
    gemini_configured = bool(getattr(settings, "gemini_api_key", ""))
    start = datetime.now()
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            res = await client.get(f"{base}/api/tags")
            latency_ms = int((datetime.now() - start).total_seconds() * 1000)
            if res.status_code == 200:
                data = res.json()
                models = [m.get("name") for m in data.get("models", [])]
                return {
                    "online": True,
                    "ollama_online": True,
                    "gemini_configured": gemini_configured,
                    "primary_model": "gemini-3.5-flash-lite" if gemini_configured else getattr(settings, "ollama_model", "qwen3:4b"),
                    "host": base,
                    "latency_ms": latency_ms,
                    "models": models,
                    "active_model": getattr(settings, "ollama_model", "qwen3:4b"),
                }
            return {
                "online": gemini_configured,
                "ollama_online": False,
                "gemini_configured": gemini_configured,
                "primary_model": "gemini-3.5-flash-lite" if gemini_configured else getattr(settings, "ollama_model", "qwen3:4b"),
                "host": base,
                "latency_ms": latency_ms,
                "error": f"HTTP {res.status_code}",
            }
    except Exception as e:
        return {
            "online": gemini_configured,
            "ollama_online": False,
            "gemini_configured": gemini_configured,
            "primary_model": "gemini-3.5-flash-lite" if gemini_configured else getattr(settings, "ollama_model", "qwen3:4b"),
            "host": base,
            "error": str(e),
        }


@router.post("/toggle-auto-reply")
async def toggle_auto_reply(
    body: dict,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Activa o desactiva de inmediato el Agente IA de WhatsApp."""
    from api.src.tenants.models import Tenant
    from sqlalchemy.orm.attributes import flag_modified
    tenant_id = UUID(user["tenant_id"])
    tenant = await db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant no encontrado")

    active = bool(body.get("active", False))
    await whatsapp_service.save_config(db, tenant_id, {"auto_reply": active})

    t_cfg = dict(tenant.config or {})
    bot_cfg = dict(t_cfg.get("chatbot", {}))
    bot_cfg["auto_reply"] = active
    bot_cfg["mode"] = "ai_agent"
    if "flow" in bot_cfg and isinstance(bot_cfg["flow"], dict):
        bot_cfg["flow"]["active"] = False  # Flujo legado desactivado permanentemente
    t_cfg["chatbot"] = bot_cfg
    tenant.config = t_cfg
    flag_modified(tenant, "config")
    await db.commit()
    logger.info(f"[Agente IA] Auto-responder cambiado a: {active} (mode=ai_agent) para tenant {tenant_id}")
    return {"status": "ok", "auto_reply": active, "mode": "ai_agent"}


@router.put("/chatbot-config")
async def save_chatbot_config(
    body: dict,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    from api.src.tenants.models import Tenant
    from sqlalchemy.orm.attributes import flag_modified
    tenant_id = UUID(user["tenant_id"])
    tenant = await db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant no encontrado")

    auto_reply = bool(body.get("auto_reply", False))
    await whatsapp_service.save_config(db, tenant_id, {"auto_reply": auto_reply})

    t_cfg = dict(tenant.config or {})
    existing_bot_cfg = dict(t_cfg.get("chatbot", {}))
    if "flow" in existing_bot_cfg and "flow" not in body:
        body["flow"] = existing_bot_cfg["flow"]
    if isinstance(body.get("flow"), dict):
        body["flow"]["active"] = False  # Flujo legado desactivado permanentemente

    body["mode"] = "ai_agent"  # Exclusivamente Agente de IA Conversacional
    t_cfg["chatbot"] = body
    tenant.config = t_cfg
    flag_modified(tenant, "config")
    await db.commit()
    return {"status": "ok", "config": body}


@router.get("/flow")
async def get_bot_flow(
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Obtiene la configuración del flujo visual activo para el bot de WhatsApp."""
    from api.src.tenants.models import Tenant
    from api.src.whatsapp.chatbot import DEFAULT_BOT_FLOW
    tenant_id = UUID(user["tenant_id"])
    tenant = await db.get(Tenant, tenant_id)
    t_cfg = (tenant.config or {}) if tenant else {}
    bot_cfg = t_cfg.get("chatbot", {})
    flow = bot_cfg.get("flow") or DEFAULT_BOT_FLOW
    return {"status": "ok", "flow": flow}


@router.put("/flow")
async def save_bot_flow(
    body: dict,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Guarda y publica la configuración del flujo visual del bot de WhatsApp."""
    from api.src.tenants.models import Tenant
    from sqlalchemy.orm.attributes import flag_modified
    tenant_id = UUID(user["tenant_id"])
    tenant = await db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant no encontrado")

    t_cfg = dict(tenant.config or {})
    bot_cfg = dict(t_cfg.get("chatbot", {}))
    flow_data = body.get("flow") or body
    flow_active = bool(flow_data.get("active", True)) if isinstance(flow_data, dict) else True
    bot_cfg["flow"] = flow_data
    bot_cfg["auto_reply"] = flow_active
    await whatsapp_service.save_config(db, tenant_id, {"auto_reply": flow_active})

    t_cfg["chatbot"] = bot_cfg
    tenant.config = t_cfg
    flag_modified(tenant, "config")
    await db.commit()
    return {"status": "ok", "flow": bot_cfg["flow"]}


@router.post("/flow/reset")
async def reset_bot_flow(
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Restaura el flujo oficial recomendado para Extra Supermercado."""
    from api.src.tenants.models import Tenant
    from api.src.whatsapp.chatbot import DEFAULT_BOT_FLOW
    from sqlalchemy.orm.attributes import flag_modified
    tenant_id = UUID(user["tenant_id"])
    tenant = await db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant no encontrado")

    t_cfg = dict(tenant.config or {})
    bot_cfg = dict(t_cfg.get("chatbot", {}))
    bot_cfg["flow"] = DEFAULT_BOT_FLOW
    t_cfg["chatbot"] = bot_cfg
    tenant.config = t_cfg
    flag_modified(tenant, "config")
    await db.commit()
    return {"status": "ok", "flow": DEFAULT_BOT_FLOW}


@router.get("/status")
async def get_gateway_status(
    user: dict = Depends(require_auth),
):
    """Obtiene el estado de conexión de la instancia de Evolution API."""
    status = await evolution_client.get_instance_status()
    return {
        "success": True,
        "instance": status.get("instance"),
        "state": status.get("state"),
        "connected": status.get("connected", False),
        "gateway_url": evolution_client.base_url,
    }


@router.post("/connect")
async def connect_gateway(
    user: dict = Depends(require_auth),
):
    """Inicia la instancia y retorna el código QR base64 para emparejar WhatsApp."""
    qr_data = await evolution_client.get_qr_code()
    return qr_data


@router.post("/disconnect")
async def disconnect_gateway(
    user: dict = Depends(require_auth),
):
    """Cierra la sesión de WhatsApp en el gateway."""
    result = await evolution_client.disconnect_instance()
    return result


@router.post("/test")
async def test_send_message(
    body: dict,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Envía un mensaje de prueba a través de Evolution API y registra la conversación."""
    tenant_id = UUID(user["tenant_id"])
    phone = body.get("phone")
    message = body.get("message") or "Mensaje de prueba desde Extra Supermercado (InteliMarket)"
    media_url = body.get("media_url")
    provider = str(body.get("provider") or "evolution").strip().lower()
    template_name = body.get("template_name")
    template_language = str(body.get("template_language") or "es").strip()
    template_params = body.get("template_params")
    if not phone:
        raise HTTPException(status_code=400, detail="El campo 'phone' es obligatorio")

    meta_cfg = await _get_tenant_meta_cfg(db, tenant_id)
    use_meta = (
        provider == "meta_cloud"
        or (provider == "auto" and is_meta_configured(meta_cfg) and bool(template_name))
    )

    if use_meta:
        if template_name:
            result = await meta_cloud_client.send_template_message(
                phone,
                template_name,
                language_code=template_language,
                body_params=template_params if isinstance(template_params, list) else None,
                cfg_override=meta_cfg,
            )
        else:
            result = await meta_cloud_client.send_text_message(phone, message, cfg_override=meta_cfg)
    elif media_url:
        result = await evolution_client.send_media_message(
            phone,
            media_url,
            caption=message,
            file_name="qr-extra.png",
            media_type="image",
        )
    else:
        result = await evolution_client.send_text_message(phone, message)
    if not result.get("success"):
        raw_detail = result.get("detail", "Error al enviar mensaje")
        detail_str = str(raw_detail)
        if any(k in detail_str.lower() for k in ("connection closed", "connection failure", "unauthorized")):
            raise HTTPException(
                status_code=503,
                detail="WhatsApp desconectado (sesión cerrada). Ingresá al módulo /whatsapp y escaneá nuevamente el código QR.",
            )
        status_code = 422 if result.get("status") == "sin_whatsapp_activo" else 500
        raise HTTPException(status_code=status_code, detail=raw_detail)

    # Crear / actualizar conversación para que aparezca de inmediato en la bandeja de Chat en Vivo
    try:
        conv = await whatsapp_service.get_or_create_conversation(db, tenant_id, phone, name=phone)
        msg_id = (
            result.get("data", {}).get("key", {}).get("id")
            or result.get("message_id")
            or f"test-{datetime.now(timezone.utc).timestamp()}"
        )
        outbound_msg = WhatsAppMessage(
            tenant_id=tenant_id,
            conversation_id=conv.id,
            direction=MessageDirection.outbound,
            content=message,
            message_id=msg_id,
            status=MessageStatus.sent,
        )
        db.add(outbound_msg)
        conv.last_message_at = datetime.now(timezone.utc)
        await db.commit()
    except Exception as e:
        logger.error(f"Error registrando mensaje de prueba en BD: {e}", exc_info=True)

    return result


@router.post("/config/test")
async def test_message_legacy(
    request: Request,
    phone: Optional[str] = Query(None),
    content: Optional[str] = Query(None),
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    tenant_id = UUID(user["tenant_id"])
    target_phone = phone
    target_content = content or "Mensaje de prueba desde InteliMarket"
    try:
        body = await request.json()
        target_phone = target_phone or body.get("to") or body.get("phone")
        target_content = body.get("message") or body.get("content") or target_content
    except Exception:
        pass

    if not target_phone:
        raise HTTPException(status_code=400, detail="Número de teléfono requerido ('phone' o 'to')")

    result = await evolution_client.send_text_message(target_phone, target_content)
    if not result.get("success"):
        raise HTTPException(status_code=500, detail=result.get("detail", "Error enviando mensaje"))

    try:
        conv = await whatsapp_service.get_or_create_conversation(db, tenant_id, target_phone, name=target_phone)
        msg_id = (
            result.get("data", {}).get("key", {}).get("id")
            or result.get("message_id")
            or f"test-{datetime.now(timezone.utc).timestamp()}"
        )
        outbound_msg = WhatsAppMessage(
            tenant_id=tenant_id,
            conversation_id=conv.id,
            direction=MessageDirection.outbound,
            content=target_content,
            message_id=msg_id,
            status=MessageStatus.sent,
        )
        db.add(outbound_msg)
        conv.last_message_at = datetime.now(timezone.utc)
        await db.commit()
    except Exception as e:
        logger.error(f"Error registrando mensaje de prueba legacy en BD: {e}", exc_info=True)

    return {"status": "ok", "message": "Mensaje enviado", "result": result}


@router.get("/conversations")
async def list_conversations(
    status: str = Query(None),
    inbox: Optional[str] = Query(None, description="pending, mine, bot, all, resolved"),
    department: Optional[str] = Query(None),
    assigned_user_id: Optional[str] = Query(None),
    sender_user_id: Optional[str] = Query(None),
    fecha_desde: Optional[str] = Query(None, description="YYYY-MM-DD (America/Asuncion)"),
    fecha_hasta: Optional[str] = Query(None, description="YYYY-MM-DD (America/Asuncion)"),
    search: Optional[str] = Query(None),
    limit: int = Query(50, le=500),
    offset: int = Query(0, ge=0),
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    tenant_id = UUID(user["tenant_id"])
    query = select(WhatsAppConversation).where(WhatsAppConversation.tenant_id == tenant_id)

    # Filtrado por bandeja especializada (Inbox)
    if inbox == "pending":
        query = query.where(
            or_(
                WhatsAppConversation.handling_mode == "human_pending",
                and_(
                    WhatsAppConversation.session_data["human_takeover"].as_boolean() == True,
                    WhatsAppConversation.assigned_user_id == None,
                    WhatsAppConversation.status != "archived",
                )
            )
        )
    elif inbox == "mine":
        user_uuid = UUID(user["id"])
        query = query.where(
            WhatsAppConversation.assigned_user_id == user_uuid,
            WhatsAppConversation.status != "archived",
        )
    elif inbox == "bot":
        query = query.where(
            or_(
                WhatsAppConversation.handling_mode == "ai_bot",
                WhatsAppConversation.handling_mode == None,
            ),
            WhatsAppConversation.status != "archived",
        )
    elif inbox == "resolved":
        query = query.where(
            or_(
                WhatsAppConversation.handling_mode == "resolved",
                WhatsAppConversation.status == "archived",
            )
        )
    elif status:
        query = query.where(WhatsAppConversation.status == status)
    else:
        # Por defecto excluir pruebas residuales y números ficticios
        query = query.where(WhatsAppConversation.status != "simulated")
        query = query.where(WhatsAppConversation.contact_phone != "+595990000000")

    if department:
        query = query.where(WhatsAppConversation.department == department)

    if assigned_user_id:
        try:
            query = query.where(WhatsAppConversation.assigned_user_id == UUID(assigned_user_id))
        except ValueError:
            pass

    if sender_user_id:
        try:
            su_uuid = UUID(sender_user_id)
            sender_conv_subq = (
                select(WhatsAppMessage.conversation_id)
                .where(WhatsAppMessage.sender_user_id == su_uuid)
                .distinct()
            )
            query = query.where(
                or_(
                    WhatsAppConversation.assigned_user_id == su_uuid,
                    WhatsAppConversation.id.in_(sender_conv_subq),
                )
            )
        except ValueError:
            pass

    asu_tz = ZoneInfo("America/Asuncion")
    if fecha_desde:
        try:
            d_from = datetime.strptime(fecha_desde.strip(), "%Y-%m-%d").replace(
                hour=0, minute=0, second=0, microsecond=0, tzinfo=asu_tz
            ).astimezone(timezone.utc)
            query = query.where(WhatsAppConversation.last_message_at >= d_from)
        except ValueError:
            pass
    if fecha_hasta:
        try:
            d_to = datetime.strptime(fecha_hasta.strip(), "%Y-%m-%d").replace(
                hour=23, minute=59, second=59, microsecond=999999, tzinfo=asu_tz
            ).astimezone(timezone.utc)
            query = query.where(WhatsAppConversation.last_message_at <= d_to)
        except ValueError:
            pass

    if search:
        s = f"%{search.strip()}%"
        query = query.where(
            or_(
                WhatsAppConversation.contact_name.ilike(s),
                WhatsAppConversation.contact_phone.ilike(s),
            )
        )

    query = query.order_by(
        WhatsAppConversation.last_message_at.desc().nulls_last(),
        WhatsAppConversation.created_at.desc()
    ).limit(limit).offset(offset)
    result = await db.execute(query)
    convs = list(result.scalars().all())
    if not convs:
        return []

    conv_ids = [c.id for c in convs]

    # Último mensaje para preview
    subq = (
        select(
            WhatsAppMessage.conversation_id,
            WhatsAppMessage.content,
            func.row_number().over(
                partition_by=WhatsAppMessage.conversation_id,
                order_by=WhatsAppMessage.created_at.desc()
            ).label("rn")
        )
        .where(WhatsAppMessage.conversation_id.in_(conv_ids))
        .subquery()
    )
    latest_msgs_res = await db.execute(
        select(subq.c.conversation_id, subq.c.content).where(subq.c.rn == 1)
    )
    previews = {row[0]: row[1] for row in latest_msgs_res.all()}

    # Total de mensajes por conversación
    count_res = await db.execute(
        select(WhatsAppMessage.conversation_id, func.count(WhatsAppMessage.id))
        .where(WhatsAppMessage.conversation_id.in_(conv_ids))
        .group_by(WhatsAppMessage.conversation_id)
    )
    counts = {row[0]: row[1] for row in count_res.all()}

    return [
        WhatsAppConversationResponse(
            id=c.id,
            tenant_id=c.tenant_id,
            contact_id=c.contact_id,
            contact_name=c.contact_name,
            contact_phone=c.contact_phone,
            last_message_at=c.last_message_at,
            status=_val(c.status, "active"),
            session_state=c.session_state or "idle",
            session_data=c.session_data,
            last_message_preview=previews.get(c.id),
            total_messages=counts.get(c.id, 0),
            created_at=c.created_at,
            handling_mode=c.handling_mode or "ai_bot",
            assigned_user_id=c.assigned_user_id,
            assigned_user_name=c.assigned_user_name,
            department=c.department or "general",
            waiting_since=c.waiting_since,
            unread_agent_count=c.unread_agent_count or 0,
            is_ai_typing=(c.id in _active_agent_conversations),
        )
        for c in convs
    ]


@router.get("/conversations/{conv_id}")
async def get_conversation(
    conv_id: str,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    tenant_id = UUID(user["tenant_id"])
    from uuid import UUID as U
    conversation = await db.get(WhatsAppConversation, U(conv_id))
    if not conversation or conversation.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    return WhatsAppConversationResponse(
        id=conversation.id,
        tenant_id=conversation.tenant_id,
        contact_id=conversation.contact_id,
        contact_name=conversation.contact_name,
        contact_phone=conversation.contact_phone,
        last_message_at=conversation.last_message_at,
        status=_val(conversation.status, "active"),
        session_state=conversation.session_state or "idle",
        session_data=conversation.session_data,
        created_at=conversation.created_at,
        handling_mode=conversation.handling_mode or "ai_bot",
        assigned_user_id=conversation.assigned_user_id,
        assigned_user_name=conversation.assigned_user_name,
        department=conversation.department or "general",
        waiting_since=conversation.waiting_since,
        unread_agent_count=conversation.unread_agent_count or 0,
        is_ai_typing=(conversation.id in _active_agent_conversations),
    )


@router.get("/conversations/{conv_id}/customer-profile", response_model=CustomerProfileResponse)
async def get_conversation_customer_profile(
    conv_id: str,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Retorna el perfil completo del cliente vinculado a la conversación."""
    tenant_id = UUID(user["tenant_id"])
    company_id = UUID(user["company_id"]) if user.get("company_id") else None
    if not company_id:
        from api.src.companies.models import Company
        comp_res = await db.execute(select(Company.id).where(Company.tenant_id == tenant_id).limit(1))
        company_id = comp_res.scalar_one_or_none() or tenant_id
    profile = await whatsapp_service.get_customer_profile(db, UUID(conv_id), company_id, tenant_id)
    return CustomerProfileResponse(**profile)


@router.get("/conversations/{conv_id}/messages")
async def get_messages(
    conv_id: str,
    limit: int = Query(50, le=500),
    offset: int = Query(0, ge=0),
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    tenant_id = UUID(user["tenant_id"])
    from uuid import UUID as U
    c_uuid = U(conv_id)
    
    # Marcar mensajes como leídos para el operador
    conv = await db.get(WhatsAppConversation, c_uuid)
    if conv and conv.tenant_id == tenant_id and (conv.unread_agent_count or 0) > 0:
        conv.unread_agent_count = 0
        await db.commit()

    messages = await whatsapp_service.get_conversation_messages(db, tenant_id, c_uuid, limit, offset)
    return [
        WhatsAppMessageResponse(
            id=m.id,
            tenant_id=m.tenant_id,
            conversation_id=m.conversation_id,
            direction=_val(m.direction, "inbound"),
            content=m.content,
            message_id=m.message_id,
            media_url=m.media_url,
            status=_val(m.status, "queued"),
            command=m.command,
            created_at=m.created_at,
            sender_type=m.sender_type or ("customer" if _val(m.direction) == "inbound" else "bot"),
            sender_user_id=m.sender_user_id,
            sender_name=m.sender_name,
            media_type=m.media_type,
            media_filename=m.media_filename,
            media_size_bytes=m.media_size_bytes,
            reactions=m.reactions or {},
            reply_to_message_id=m.reply_to_message_id,
            reply_to_content=m.reply_to_content,
        )
        for m in messages
    ]


@router.post("/upload-media")
async def upload_whatsapp_media(
    file: UploadFile = File(...),
    user: dict = Depends(require_auth),
):
    """
    Sube un archivo multimedia (imagen, audio, video, documento) para enviar por WhatsApp.
    Guarda el archivo de forma permanente en /uploads/whatsapp_media/ y retorna URL y metadata.
    """
    media_dir = _UPLOADS_DIR / "whatsapp_media"
    media_dir.mkdir(parents=True, exist_ok=True)

    orig_name = file.filename or "archivo"
    safe_base = re.sub(r"[^\w\-.]", "_", orig_name)
    unique_id = uuid.uuid4().hex[:10]
    final_name = f"{unique_id}_{safe_base}"
    target_path = media_dir / final_name

    contents = await file.read()
    target_path.write_bytes(contents)

    mtype = (file.content_type or "").lower()
    if mtype.startswith("image/"):
        detected_type = "image"
    elif mtype.startswith("video/"):
        detected_type = "video"
    elif mtype.startswith("audio/"):
        detected_type = "audio"
    else:
        detected_type = "document"

    return {
        "url": f"/uploads/whatsapp_media/{final_name}",
        "filename": orig_name,
        "media_type": detected_type,
        "size": len(contents),
    }


@router.post("/conversations/{conv_id}/messages")
async def send_outbound_message(
    conv_id: str,
    body: SendMessageRequest,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    tenant_id = UUID(user["tenant_id"])
    from uuid import UUID as U

    content_str = (body.content or "").strip()
    if not content_str and not body.media_url:
        raise HTTPException(status_code=400, detail="El mensaje debe contener texto o un archivo adjunto")

    # Detectar tipo de media
    media_type = None
    if body.media_url:
        clean = body.media_url.lower().split("?")[0]
        if any(clean.endswith(ext) for ext in [".jpg", ".jpeg", ".png", ".webp", ".gif"]):
            media_type = "image"
        elif any(clean.endswith(ext) for ext in [".mp4", ".webm", ".mov"]):
            media_type = "video"
        elif any(clean.endswith(ext) for ext in [".mp3", ".ogg", ".wav", ".m4a"]):
            media_type = "audio"
        else:
            media_type = "document"

    msg = await whatsapp_service.send_message(
        db,
        tenant_id,
        U(conv_id),
        content_str,
        body.media_url,
        sender_type="agent",
        sender_user_id=UUID(user["id"]),
        sender_name=user.get("nombre", "Operador"),
        media_type=media_type,
    )
    return WhatsAppMessageResponse(
        id=msg.id,
        tenant_id=msg.tenant_id,
        conversation_id=msg.conversation_id,
        direction=_val(msg.direction, "outbound"),
        content=msg.content,
        message_id=msg.message_id,
        media_url=msg.media_url,
        status=_val(msg.status, "queued"),
        command=msg.command,
        created_at=msg.created_at,
        sender_type=msg.sender_type,
        sender_user_id=msg.sender_user_id,
        sender_name=msg.sender_name,
        media_type=msg.media_type,
        media_filename=msg.media_filename,
        media_size_bytes=msg.media_size_bytes,
    )


@router.post("/conversations/{conv_id}/take")
async def take_conversation(
    conv_id: str,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Auto-asigna la conversación al usuario actual y silencia la IA."""
    tenant_id = UUID(user["tenant_id"])
    from uuid import UUID as U
    c_uuid = U(conv_id)

    conv = await db.get(WhatsAppConversation, c_uuid)
    if not conv or conv.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Conversación no encontrada")

    conv.handling_mode = "human_active"
    conv.assigned_user_id = UUID(user["id"])
    conv.assigned_user_name = user.get("nombre", "Operador")
    conv.waiting_since = None
    conv.unread_agent_count = 0

    s_data = dict(conv.session_data or {})
    s_data["human_takeover"] = True
    s_data["human_takeover_at"] = datetime.now(timezone.utc).isoformat()
    s_data["human_takeover_reason"] = f"Tomado manualmente por {user.get('nombre')}"
    conv.session_data = s_data

    # Registrar mensaje de sistema (evento de auditoría)
    sys_msg = WhatsAppMessage(
        tenant_id=tenant_id,
        conversation_id=c_uuid,
        direction=MessageDirection.outbound,
        content=f"📌 {user.get('nombre', 'Un operador')} tomó la conversación",
        status=MessageStatus.delivered,
        sender_type="system",
        sender_name="Sistema",
    )
    db.add(sys_msg)
    await db.commit()
    await db.refresh(conv)
    return {"status": "ok", "handling_mode": conv.handling_mode, "assigned_to": conv.assigned_user_name}


@router.post("/conversations/{conv_id}/assign")
async def assign_conversation(
    conv_id: str,
    body: AssignConversationRequest,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Deriva o reasigna una conversación a otro agente o departamento."""
    tenant_id = UUID(user["tenant_id"])
    from uuid import UUID as U
    c_uuid = U(conv_id)

    conv = await db.get(WhatsAppConversation, c_uuid)
    if not conv or conv.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Conversación no encontrada")

    dest_name = None
    if body.assigned_user_id:
        dest_user = await db.get(User, body.assigned_user_id)
        if dest_user:
            dest_name = dest_user.nombre
            conv.assigned_user_id = dest_user.id
            conv.assigned_user_name = dest_user.nombre
            conv.handling_mode = "human_active"
    else:
        # Si se desasigna de usuario pero se asigna a departamento
        conv.assigned_user_id = None
        conv.assigned_user_name = None
        conv.handling_mode = "human_pending"
        conv.waiting_since = datetime.now(timezone.utc)

    if body.department:
        conv.department = body.department

    s_data = dict(conv.session_data or {})
    s_data["human_takeover"] = True
    conv.session_data = s_data

    # Registrar evento de auditoría en el timeline
    target_info = dest_name or (f"departamento {body.department}" if body.department else "cola general")
    sys_msg = WhatsAppMessage(
        tenant_id=tenant_id,
        conversation_id=c_uuid,
        direction=MessageDirection.outbound,
        content=f"🔁 Transferido a {target_info} por {user.get('nombre')}",
        status=MessageStatus.delivered,
        sender_type="system",
        sender_name="Sistema",
    )
    db.add(sys_msg)

    # Si incluyó una nota interna de traspaso
    if body.internal_note and body.internal_note.strip():
        note_msg = WhatsAppMessage(
            tenant_id=tenant_id,
            conversation_id=c_uuid,
            direction=MessageDirection.outbound,
            content=f"📝 Nota de traspaso: {body.internal_note.strip()}",
            status=MessageStatus.delivered,
            sender_type="internal_note",
            sender_user_id=UUID(user["id"]),
            sender_name=user.get("nombre"),
        )
        db.add(note_msg)

    await db.commit()
    await db.refresh(conv)
    return {"status": "ok", "assigned_user_name": conv.assigned_user_name, "department": conv.department}


@router.post("/conversations/{conv_id}/release-to-bot")
async def release_conversation_to_bot(
    conv_id: str,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Devuelve el control al Asistente Virtual / IA de WhatsApp."""
    tenant_id = UUID(user["tenant_id"])
    from uuid import UUID as U
    c_uuid = U(conv_id)

    conv = await db.get(WhatsAppConversation, c_uuid)
    if not conv or conv.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Conversación no encontrada")

    conv.handling_mode = "ai_bot"
    conv.waiting_since = None
    s_data = dict(conv.session_data or {})
    s_data["human_takeover"] = False
    s_data.pop("human_takeover_reason", None)
    conv.session_data = s_data
    conv.session_state = "idle"

    sys_msg = WhatsAppMessage(
        tenant_id=tenant_id,
        conversation_id=c_uuid,
        direction=MessageDirection.outbound,
        content=f"🤖 Asistente virtual (IA) reactivado por {user.get('nombre')}",
        status=MessageStatus.delivered,
        sender_type="system",
        sender_name="Sistema",
    )
    db.add(sys_msg)
    await db.commit()
    return {"status": "ok", "handling_mode": "ai_bot"}


@router.post("/conversations/{conv_id}/resolve")
async def resolve_conversation(
    conv_id: str,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Marca la conversación como resuelta y archiva el ticket."""
    tenant_id = UUID(user["tenant_id"])
    from uuid import UUID as U
    c_uuid = U(conv_id)

    conv = await db.get(WhatsAppConversation, c_uuid)
    if not conv or conv.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Conversación no encontrada")

    conv.handling_mode = "resolved"
    conv.status = "archived"
    conv.waiting_since = None

    sys_msg = WhatsAppMessage(
        tenant_id=tenant_id,
        conversation_id=c_uuid,
        direction=MessageDirection.outbound,
        content=f"✅ Conversación marcada como resuelta por {user.get('nombre')}",
        status=MessageStatus.delivered,
        sender_type="system",
        sender_name="Sistema",
    )
    db.add(sys_msg)
    await db.commit()
    return {"status": "ok", "handling_mode": "resolved"}


@router.post("/conversations/{conv_id}/internal-note")
async def add_internal_note(
    conv_id: str,
    body: CreateInternalNoteRequest,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Agrega una nota interna privada visible solo para los operadores del sistema.
    NO se envía a WhatsApp ni a Evolution API.
    """
    tenant_id = UUID(user["tenant_id"])
    from uuid import UUID as U
    c_uuid = U(conv_id)

    conv = await db.get(WhatsAppConversation, c_uuid)
    if not conv or conv.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Conversación no encontrada")

    note_msg = WhatsAppMessage(
        tenant_id=tenant_id,
        conversation_id=c_uuid,
        direction=MessageDirection.outbound,
        content=body.content.strip(),
        status=MessageStatus.delivered,
        sender_type="internal_note",
        sender_user_id=UUID(user["id"]),
        sender_name=user.get("nombre", "Operador"),
    )
    db.add(note_msg)
    conv.last_message_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(note_msg)

    return WhatsAppMessageResponse(
        id=note_msg.id,
        tenant_id=note_msg.tenant_id,
        conversation_id=note_msg.conversation_id,
        direction=_val(note_msg.direction, "outbound"),
        content=note_msg.content,
        message_id=f"note-{note_msg.id}",
        media_url=None,
        status="delivered",
        command=None,
        created_at=note_msg.created_at,
        sender_type="internal_note",
        sender_user_id=note_msg.sender_user_id,
        sender_name=note_msg.sender_name,
    )


@router.get("/agents", response_model=list[AgentItemResponse])
async def list_available_agents(
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Lista los operadores y colaboradores disponibles para asignación de chats."""
    # Listar usuarios activos del sistema
    res = await db.execute(
        select(User)
        .where(User.activo == True)
        .order_by(User.nombre.asc())
    )
    users = list(res.scalars().all())
    return [
        AgentItemResponse(
            id=u.id,
            nombre=u.nombre,
            email=u.email,
            rol=u.rol,
            foto_url=u.foto_url,
        )
        for u in users
    ]


@router.put("/conversations/{conv_id}/archive")
async def archive_conversation(
    conv_id: str,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    tenant_id = UUID(user["tenant_id"])
    from uuid import UUID as U
    await whatsapp_service.archive_conversation(db, tenant_id, U(conv_id))
    return {"status": "ok"}


@router.delete("/conversations/{conv_id}")
async def delete_conversation(
    conv_id: str,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Elimina una conversación y todo su historial de mensajes."""
    tenant_id = UUID(user["tenant_id"])
    from uuid import UUID as U
    c_uuid = U(conv_id)
    await db.execute(
        delete(WhatsAppMessage)
        .where(WhatsAppMessage.tenant_id == tenant_id)
        .where(WhatsAppMessage.conversation_id == c_uuid)
    )
    res = await db.execute(
        delete(WhatsAppConversation)
        .where(WhatsAppConversation.tenant_id == tenant_id)
        .where(WhatsAppConversation.id == c_uuid)
    )
    await db.commit()
    return {"status": "ok", "deleted": res.rowcount}


@router.delete("/conversations/cleanup/tests")
@router.post("/conversations/cleanup/tests")
async def cleanup_test_conversations(
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Limpia las conversaciones residuales de pruebas y del simulador."""
    tenant_id = UUID(user["tenant_id"])
    test_conv_res = await db.execute(
        select(WhatsAppConversation.id).where(
            WhatsAppConversation.tenant_id == tenant_id,
            or_(
                WhatsAppConversation.contact_phone.like("%0000000%"),
                WhatsAppConversation.contact_name == "Test Simulador",
                WhatsAppConversation.status == "simulated",
            )
        )
    )
    test_ids = [row[0] for row in test_conv_res.all()]
    if test_ids:
        await db.execute(
            delete(WhatsAppMessage).where(WhatsAppMessage.conversation_id.in_(test_ids))
        )
        await db.execute(
            delete(WhatsAppConversation).where(WhatsAppConversation.id.in_(test_ids))
        )
        await db.commit()
    return {"status": "ok", "deleted_count": len(test_ids)}



@router.get("/templates")
async def list_templates(
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    tenant_id = UUID(user["tenant_id"])
    templates = await whatsapp_service.get_templates(db, tenant_id)
    return [
        WhatsAppTemplateResponse(
            id=t.id,
            tenant_id=t.tenant_id,
            name=t.name,
            content=t.content,
            tipo=_val(t.tipo, "custom"),
            active=t.active,
            created_at=t.created_at,
        )
        for t in templates
    ]


@router.post("/templates")
async def create_template(
    body: WhatsAppTemplateCreate,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    tenant_id = UUID(user["tenant_id"])
    data = body.model_dump()
    template = await whatsapp_service.create_template(db, tenant_id, data)
    return WhatsAppTemplateResponse(
        id=template.id,
        tenant_id=template.tenant_id,
        name=template.name,
        content=template.content,
        tipo=_val(template.tipo, "custom"),
        active=template.active,
        created_at=template.created_at,
    )


@router.post("/templates/seed")
async def seed_templates(
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Sincroniza y re-siembra las plantillas oficiales de Extra Supermercado."""
    tenant_id = UUID(user["tenant_id"])
    await whatsapp_service.seed_default_templates(db, tenant_id, force=True)
    templates = await whatsapp_service.get_templates(db, tenant_id)
    return [
        WhatsAppTemplateResponse(
            id=t.id,
            tenant_id=t.tenant_id,
            name=t.name,
            content=t.content,
            tipo=_val(t.tipo, "custom"),
            active=t.active,
            created_at=t.created_at,
        )
        for t in templates
    ]


@router.put("/templates/{template_id}")
async def update_template(
    template_id: str,
    body: WhatsAppTemplateUpdate,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    tenant_id = UUID(user["tenant_id"])
    from uuid import UUID as U
    data = {k: v for k, v in body.model_dump().items() if v is not None}
    try:
        template = await whatsapp_service.update_template(db, tenant_id, U(template_id), data)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al actualizar plantilla: {str(e)}")

    return WhatsAppTemplateResponse(
        id=template.id,
        tenant_id=template.tenant_id,
        name=template.name,
        content=template.content,
        tipo=_val(template.tipo, "custom"),
        active=template.active,
        created_at=template.created_at,
    )


@router.delete("/templates/{template_id}")
async def delete_template(
    template_id: str,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    tenant_id = UUID(user["tenant_id"])
    from uuid import UUID as U
    try:
        await whatsapp_service.delete_template(db, tenant_id, U(template_id))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al eliminar plantilla: {str(e)}")
    return {"status": "ok"}


@router.post("/templates/craft-ai")
async def craft_template_with_ai(
    body: dict,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Genera o refina el texto ideal para una plantilla de WhatsApp usando Qwen 2.5 en Ollama."""
    tipo = str(body.get("tipo", "custom")).strip()
    current_content = str(body.get("current_content", "")).strip()
    prompt_instruction = str(body.get("prompt_instruction", "")).strip()
    available_vars = body.get("available_variables", [])

    vars_str = ", ".join([f"{{{v}}}" for v in available_vars]) if available_vars else "{cliente}, {ticket}, {monto}"

    system_prompt = (
        "Eres un Copywriter experto en Marketing Conversacional por WhatsApp para 'Extra Supermercado Mayorista' en Pedro Juan Caballero, Paraguay.\n"
        "Tu objetivo es redactar la plantilla oficial de WhatsApp perfecta para el propósito indicado.\n\n"
        "REGLAS OBLIGATORIAS:\n"
        f"1. Variables permitidas: {vars_str}. Conserva exactamente las variables que tengan sentido usando llaves simples como {{cliente}} o {{monto}}. NUNCA inventes variables que no existan.\n"
        "2. Formato WhatsApp: Usa *negrita* para datos clave (montos, códigos, tickets), _cursiva_ para notas o aclaraciones secundarias, emojis visualmente atractivos y saltos de línea claros.\n"
        "3. Tono: Cercano, muy educado, profesional y comercialmente persuasivo. La moneda es siempre Guaraníes (Gs.).\n"
        "4. Respuesta limpia: Devuelve ÚNICAMENTE el texto final de la plantilla para WhatsApp, sin comillas envolventes ni explicaciones adicionales."
    )

    user_prompt = f"Tipo de plantilla: {tipo}\n"
    if current_content:
        user_prompt += f"Texto actual de referencia:\n\"\"\"\n{current_content}\n\"\"\"\n\n"
    if prompt_instruction:
        user_prompt += f"Instrucción del usuario:\n{prompt_instruction}\n"
    else:
        user_prompt += "Por favor redacta la versión ideal, atractiva y profesional para este evento del supermercado."

    ollama_url = (getattr(settings, "ollama_base_url", None) or "http://100.72.38.119:11434/v1").rstrip("/")
    active_model = getattr(settings, "ollama_model", "qwen3:4b")

    crafted_text = ""
    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            res = await client.post(
                f"{ollama_url}/chat/completions",
                json={
                    "model": active_model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": 0.4,
                    "max_tokens": 600,
                },
            )
            if res.status_code == 200:
                data = res.json()
                crafted_text = data.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
                # Limpiar posibles comillas o bloques markdown accidentales
                if crafted_text.startswith("```") and crafted_text.endswith("```"):
                    lines = crafted_text.splitlines()
                    if len(lines) >= 2:
                        crafted_text = "\n".join(lines[1:-1]).strip()
            else:
                logger.warning(f"[Craft AI] Ollama HTTP {res.status_code}: {res.text}")
    except Exception as e:
        logger.error(f"[Craft AI] Fallo al consultar Ollama: {e}")

    if not crafted_text:
        # Fallback inteligente si no hay conexión temporal con Ollama
        crafted_text = current_content or f"🛒 *¡Hola {{cliente}}! Gracias por elegir Extra Supermercado.*\n\n📄 Ticket: *#{{ticket}}*\n💰 Total: *Gs. {{monto}}*\n\n¡Te esperamos pronto!"

    return {
        "status": "ok",
        "crafted_content": crafted_text,
        "model_used": active_model,
    }


@router.get("/webhook")
async def webhook_meta_alias_get(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    return await verify_meta_webhook(request=request, db=db)


@router.post("/webhook")
async def webhook(
    request: Request,
    x_twilio_signature: str = Header("", alias="X-Twilio-Signature"),
    db: AsyncSession = Depends(get_db),
):
    ctype = (request.headers.get("content-type") or "").lower()
    if "application/json" in ctype:
        return await receive_meta_webhook(request=request, db=db)

    from api.src.tenants.models import Tenant

    body = await request.form()
    payload = TwilioWebhook(
        From=body.get("From", ""),
        To=body.get("To", ""),
        Body=body.get("Body", ""),
        MessageSid=body.get("MessageSid", ""),
        NumMedia=int(body.get("NumMedia", 0)),
        MediaUrl0=body.get("MediaUrl0"),
        AccountSid=body.get("AccountSid", ""),
    )

    tenant_result = await db.execute(select(Tenant))
    tenants = tenant_result.scalars().all()
    config = None
    for tenant in tenants:
        cfg = await whatsapp_service.get_config(db, tenant.id)
        if cfg and cfg.account_sid == payload.AccountSid:
            config = cfg
            break

    if not config:
        raise HTTPException(status_code=404, detail="Configuración no encontrada")

    if x_twilio_signature:
        url = str(request.url)
        params = {k: v for k, v in body.items()}
        if not whatsapp_service.verify_twilio_signature(config.auth_token, x_twilio_signature, url, params):
            raise HTTPException(status_code=403, detail="Firma inválida")

    result = await whatsapp_service.handle_inbound_webhook(db, config, payload)
    return result


@router.post("/webhook/evolution")
async def evolution_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Webhook para eventos de Evolution API:
    - QRCODE_UPDATED / qrcode.updated
    - CONNECTION_UPDATE / connection.update
    - MESSAGES_UPSERT / messages.upsert
    """
    try:
        payload = await request.json()
    except Exception:
        return {"status": "ignored", "detail": "Invalid JSON"}

    event = payload.get("event")
    instance = payload.get("instance")
    logger.info(f"[Evolution Webhook] Evento recibido: '{event}' para instancia '{instance}'")

    if event in ("messages.upsert", "MESSAGES_UPSERT"):
        msg_data = payload.get("data", {})
        key = msg_data.get("key", {})
        is_from_me = bool(key.get("fromMe"))

        remote_jid = key.get("remoteJid", "")
        if not remote_jid or remote_jid.endswith("@g.us") or remote_jid == "status@broadcast":
            return {"status": "ignored", "detail": "Group or broadcast"}

        # Soporte para WhatsApp iOS / Moderno que usa identificadores LID (@lid)
        sender_jid = remote_jid
        if remote_jid.endswith("@lid"):
            alt_jid = key.get("remoteJidAlt") or msg_data.get("remoteJidAlt") or key.get("participant")
            if alt_jid and "@s.whatsapp.net" in str(alt_jid):
                sender_jid = alt_jid

        raw_phone = sender_jid.split("@")[0].split(":")[0]
        clean_phone = re.sub(r"[^\d+]", "", raw_phone)
        push_name = msg_data.get("pushName") or clean_phone

        # Extraer texto o respuesta de botón/lista o archivos multimedia
        content = ""
        media_url = None
        msg_content = msg_data.get("message", {})
        msg_id = key.get("id") or uuid.uuid4().hex[:12]

        # Reacciones (👍, ❤️, etc.) tanto de clientes como desde el teléfono
        if "reactionMessage" in msg_content:
            from sqlalchemy.orm.attributes import flag_modified
            react = msg_content["reactionMessage"] or {}
            target_id = (react.get("key") or {}).get("id")
            emoji = react.get("text") or ""
            if target_id:
                t_res = await db.execute(
                    select(WhatsAppMessage).where(WhatsAppMessage.message_id == target_id).limit(1)
                )
                target_msg = t_res.scalar_one_or_none()
                if target_msg:
                    curr_reacts = dict(target_msg.reactions or {})
                    reactor_key = "agent" if is_from_me else (clean_phone or "customer")
                    if emoji:
                        curr_reacts[reactor_key] = emoji
                    else:
                        curr_reacts.pop(reactor_key, None)
                    target_msg.reactions = curr_reacts
                    flag_modified(target_msg, "reactions")
                    await db.commit()
                    return {"status": "reaction_saved", "target_id": target_id, "emoji": emoji}
            return {"status": "ignored", "detail": "Reaction target not found"}

        # Extraer cita (respuesta a otro mensaje)
        ctx = (
            msg_content.get("contextInfo")
            or (msg_content.get("extendedTextMessage") or {}).get("contextInfo")
            or (msg_content.get("imageMessage") or {}).get("contextInfo")
            or (msg_content.get("audioMessage") or {}).get("contextInfo")
            or (msg_content.get("videoMessage") or {}).get("contextInfo")
            or (msg_content.get("documentMessage") or {}).get("contextInfo")
            or msg_data.get("contextInfo")
            or {}
        )
        reply_to_message_id = ctx.get("stanzaId")
        quoted_msg = ctx.get("quotedMessage") or {}
        reply_to_content = None
        if quoted_msg:
            reply_to_content = (
                quoted_msg.get("conversation")
                or (quoted_msg.get("extendedTextMessage") or {}).get("text")
                or (quoted_msg.get("imageMessage") or {}).get("caption")
                or ("📷 Imagen" if "imageMessage" in quoted_msg else None)
                or ("🎵 Audio" if "audioMessage" in quoted_msg else None)
                or ("📄 Documento" if "documentMessage" in quoted_msg else None)
            )
            if reply_to_content and len(reply_to_content) > 220:
                reply_to_content = reply_to_content[:217] + "..."

        if "conversation" in msg_content:
            content = msg_content["conversation"]
        elif "extendedTextMessage" in msg_content:
            content = msg_content["extendedTextMessage"].get("text", "")
        elif "buttonsResponseMessage" in msg_content:
            b_resp = msg_content["buttonsResponseMessage"]
            content = b_resp.get("selectedDisplayText") or b_resp.get("selectedButtonId", "")
        elif "listResponseMessage" in msg_content:
            l_resp = msg_content["listResponseMessage"]
            single_reply = l_resp.get("singleSelectReply", {})
            content = single_reply.get("selectedRowId") or l_resp.get("title", "")
        elif "templateButtonReplyMessage" in msg_content:
            t_resp = msg_content["templateButtonReplyMessage"]
            content = t_resp.get("selectedDisplayText") or t_resp.get("selectedId", "")
        elif "imageMessage" in msg_content:
            img_m = msg_content["imageMessage"]
            caption = img_m.get("caption", "")
            content = caption if caption else "📷 Imagen"
            b64 = msg_data.get("base64") or img_m.get("base64")
            if not b64:
                b64_info = await evolution_client.get_base64_from_media_message(msg_data, instance_name=instance)
                if b64_info:
                    b64 = b64_info.get("base64")
            if b64:
                media_url = save_media_file_to_uploads(b64, msg_id, mimetype=img_m.get("mimetype", "image/jpeg"))
        elif "documentMessage" in msg_content:
            doc_m = msg_content["documentMessage"]
            filename = doc_m.get("fileName", "documento.pdf")
            caption = doc_m.get("caption", "")
            content = caption or f"📄 {filename}"
            b64 = msg_data.get("base64") or doc_m.get("base64")
            if not b64:
                b64_info = await evolution_client.get_base64_from_media_message(msg_data, instance_name=instance)
                if b64_info:
                    b64 = b64_info.get("base64")
            if b64:
                media_url = save_media_file_to_uploads(b64, msg_id, mimetype=doc_m.get("mimetype"), original_name=filename)
        elif "audioMessage" in msg_content:
            audio_m = msg_content["audioMessage"]
            content = "🎵 Mensaje de voz"
            b64 = msg_data.get("base64") or audio_m.get("base64")
            if not b64:
                b64_info = await evolution_client.get_base64_from_media_message(msg_data, instance_name=instance)
                if b64_info:
                    b64 = b64_info.get("base64")
            if b64:
                media_url = save_media_file_to_uploads(b64, msg_id, mimetype=audio_m.get("mimetype", "audio/ogg"))
        elif "videoMessage" in msg_content:
            vid_m = msg_content["videoMessage"]
            caption = vid_m.get("caption", "")
            content = caption if caption else "🎥 Video"
            b64 = msg_data.get("base64") or vid_m.get("base64")
            if not b64:
                b64_info = await evolution_client.get_base64_from_media_message(msg_data, instance_name=instance)
                if b64_info:
                    b64 = b64_info.get("base64")
            if b64:
                media_url = save_media_file_to_uploads(b64, msg_id, mimetype=vid_m.get("mimetype", "video/mp4"))
        elif "stickerMessage" in msg_content:
            stk_m = msg_content["stickerMessage"]
            content = "🏷️ Sticker"
            b64 = msg_data.get("base64") or stk_m.get("base64")
            if not b64:
                b64_info = await evolution_client.get_base64_from_media_message(msg_data, instance_name=instance)
                if b64_info:
                    b64 = b64_info.get("base64")
            if b64:
                media_url = save_media_file_to_uploads(b64, msg_id, mimetype="image/webp")
        elif "locationMessage" in msg_content:
            loc = msg_content["locationMessage"]
            name = loc.get("name") or loc.get("address") or "Ubicación compartida"
            lat = loc.get("degreesLatitude")
            lng = loc.get("degreesLongitude")
            content = f"📍 {name} (https://maps.google.com/?q={lat},{lng})"
        elif "contactMessage" in msg_content or "contactsArrayMessage" in msg_content:
            content = "👤 Contacto compartido"

        if not content and not media_url:
            return {"status": "ignored", "detail": "Empty content"}

        # Buscar o asociar con el primer tenant disponible de la empresa
        from api.src.tenants.models import Tenant
        tenant_res = await db.execute(select(Tenant).limit(1))
        tenant = tenant_res.scalar_one_or_none()
        if not tenant:
            return {"status": "ignored", "detail": "No tenant found"}

        conv = await whatsapp_service.get_or_create_conversation(db, tenant.id, clean_phone, push_name)

        # Mensajes enviados directamente desde el teléfono / WhatsApp Web (fromMe=True):
        # deduplicar por message_id para no duplicar los ya enviados desde el ERP.
        if is_from_me:
            if msg_id:
                dup_res = await db.execute(
                    select(WhatsAppMessage.id).where(WhatsAppMessage.message_id == msg_id).limit(1)
                )
                if dup_res.scalar_one_or_none():
                    return {"status": "ignored", "detail": "Outbound already logged"}
            outbound_sync = WhatsAppMessage(
                tenant_id=tenant.id,
                conversation_id=conv.id,
                direction=MessageDirection.outbound,
                content=content,
                message_id=msg_id,
                media_url=media_url,
                status=MessageStatus.sent,
                sender_type="agent",
                sender_name=push_name if push_name and push_name != "Você" else "WhatsApp Teléfono",
                reply_to_message_id=reply_to_message_id,
                reply_to_content=reply_to_content,
            )
            db.add(outbound_sync)
            conv.last_message_at = datetime.now(timezone.utc)
            await db.commit()
            return {"status": "outbound_synced", "message_id": msg_id}
        
        # Detectar si el cliente solicita explícitamente atención humana
        lower_content = content.lower().strip()
        wants_human = any(kw in lower_content for kw in [
            "humano", "asesor", "persona", "operador", "reclamo",
            "hablar con alguien", "hablar con un asesor", "atención", "atencion", "ayuda humana"
        ])
        wants_bot = lower_content in ["bot", "reactivar", "asistente", "menu", "reiniciar", "volver al bot"]

        session_data = dict(conv.session_data or {})
        welcome_state = session_data.get("welcome_mode_state")
        clean_choice = lower_content.strip()
        chose_human_option = clean_choice in ["2", "2️⃣", "atencion humana", "atención humana", "humana"] or wants_human
        chose_ai_option = clean_choice in ["1", "1️⃣", "atencion automatizada", "atención automatizada", "automatizada", "ia", "extrabot"] or wants_bot

        from sqlalchemy.orm.attributes import flag_modified
        if chose_human_option:
            conv.handling_mode = "human_pending"
            conv.waiting_since = datetime.now(timezone.utc)
            session_data["human_takeover"] = True
            session_data["human_takeover_reason"] = "Cliente eligió atención humana"
            session_data["welcome_mode_state"] = "human"
            conv.session_data = session_data
            flag_modified(conv, "session_data")
            logger.info(f"[Evolution Webhook] Conversación '{clean_phone}' pasada a 'human_pending' por solicitud de asesor")
        elif chose_ai_option:
            conv.handling_mode = "ai_bot"
            conv.waiting_since = None
            session_data["human_takeover"] = False
            session_data["welcome_mode_state"] = "ai"
            session_data.pop("human_takeover_reason", None)
            conv.session_data = session_data
            flag_modified(conv, "session_data")
            conv.session_state = "idle"
            logger.info(f"[Evolution Webhook] Agente IA activado por cliente en '{clean_phone}'")

        # Incrementar contador de no leídos para el operador si está en cola o atendido por humano
        if conv.handling_mode in ("human_pending", "human_active") or session_data.get("human_takeover"):
            conv.unread_agent_count = (conv.unread_agent_count or 0) + 1

        inbound_msg = WhatsAppMessage(
            tenant_id=tenant.id,
            conversation_id=conv.id,
            direction=MessageDirection.inbound,
            content=content,
            message_id=key.get("id"),
            media_url=media_url,
            status=MessageStatus.delivered,
            sender_type="customer",
            sender_name=push_name,
            reply_to_message_id=reply_to_message_id,
            reply_to_content=reply_to_content,
        )
        db.add(inbound_msg)
        conv.last_message_at = datetime.now(timezone.utc)
        await db.commit()

        # Opt-in automático si respondió SÍ/sim a una campaña de sorteo.optin reciente (72h)
        if _OPTIN_PATTERN.match(content or ""):
            try:
                from datetime import timedelta
                from sqlalchemy.orm.attributes import flag_modified
                optin_cutoff = datetime.now(timezone.utc) - timedelta(hours=72)
                optin_res = await db.execute(
                    select(WhatsAppCampaignRecipient)
                    .join(WhatsAppCampaign, WhatsAppCampaignRecipient.campaign_id == WhatsAppCampaign.id)
                    .where(
                        WhatsAppCampaignRecipient.contact_phone == clean_phone,
                        WhatsAppCampaign.tenant_id == tenant.id,
                        WhatsAppCampaign.tipo.in_(["sorteo.optin", "optin"]),
                        WhatsAppCampaignRecipient.sent_at >= optin_cutoff,
                    )
                    .order_by(WhatsAppCampaignRecipient.sent_at.desc())
                    .limit(1)
                )
                if optin_res.scalars().first():
                    sess = dict(conv.session_data or {})
                    if not sess.get("optin_validado"):
                        sess["optin_promociones"] = True
                        sess["optin_validado"] = True
                        sess["optin_fecha"] = datetime.now(timezone.utc).isoformat()
                        conv.session_data = sess
                        flag_modified(conv, "session_data")
                        tmpl = await whatsapp_service.get_wa_template(db, tenant.id, "optin.confirmado")
                        if tmpl:
                            await whatsapp_service.reply_to_conversation(db, tenant.id, conv.id, tmpl)
            except Exception as _optin_err:
                logger.warning(f"[Evolution Webhook] Opt-in auto failed: {_optin_err}")

        # Si el Agente IA de WhatsApp está activo
        try:
            t_cfg = (tenant.config or {}) if tenant else {}
            bot_cfg = t_cfg.get("chatbot", {})

            auto_reply_active = bot_cfg.get("auto_reply", True)
            should_reply = bool(auto_reply_active)

            # Si está en modo atención humana (human_takeover) y no reactivó el bot
            if session_data.get("human_takeover") and not wants_bot:
                # Si recién eligió atención humana en este mensaje, confirmar derivación indicando quién le atenderá
                if chose_human_option and welcome_state != "human":
                    asesor_nombre = "un asesor de Atención al Cliente de Extra Supermercado"
                    if conv.assigned_user_id:
                        from api.src.auth.models import User as _AuthUser
                        u_res = await db.execute(select(_AuthUser.nombre).where(_AuthUser.id == conv.assigned_user_id))
                        u_name = u_res.scalar_one_or_none()
                        if u_name:
                            asesor_nombre = u_name
                    elif bot_cfg.get("human_agent_name"):
                        asesor_nombre = str(bot_cfg.get("human_agent_name"))

                    handoff_msg = (
                        f"¡Perfecto! 👤 Ya derivamos tu consulta a *Atención Humana*.\n\n"
                        f"En breve te va a atender *{asesor_nombre}* de nuestro equipo. "
                        f"El asistente automático quedó en pausa para que hables directamente con una persona.\n\n"
                        f"_Si en otro momento querés volver al asistente automático, escribí *bot*._"
                    )
                    await evolution_client.send_text_message(clean_phone, handoff_msg)
                    db.add(WhatsAppMessage(
                        tenant_id=tenant.id,
                        conversation_id=conv.id,
                        direction=MessageDirection.outbound,
                        content=handoff_msg,
                        message_id=f"handoff-{datetime.now(timezone.utc).timestamp()}",
                        status=MessageStatus.sent,
                        sender_type="bot",
                        sender_name="ExtraBot IA",
                    ))
                    conv.last_message_at = datetime.now(timezone.utc)
                    await db.commit()
                logger.info(f"[Evolution Webhook] Conversación '{clean_phone}' en ATENCIÓN HUMANA (Agente IA en pausa)")
                should_reply = False

            if should_reply and not welcome_state and not chose_human_option and not chose_ai_option:
                # Verificar si tuvo interacción outbound reciente (últimas 12h); si es primer contacto, pedir elección AI vs Humano
                from datetime import timedelta as _td
                recent_out = (await db.execute(
                    select(WhatsAppMessage.id).where(
                        WhatsAppMessage.conversation_id == conv.id,
                        WhatsAppMessage.direction == MessageDirection.outbound,
                        WhatsAppMessage.created_at >= datetime.now(timezone.utc) - _td(hours=12),
                    ).limit(1)
                )).scalar_one_or_none()
                if not recent_out:
                    welcome_msg = (
                        "¡Hola! 👋 Bienvenido a *Extra Supermercado Mayorista* (Pedro Juan Caballero).\n\n"
                        "¿Cómo preferís que te atendamos hoy?\n"
                        "1️⃣ *Atención Automatizada (ExtraBot IA)* — Precios, ofertas, stock, cotización y pedidos al instante.\n"
                        "2️⃣ *Atención Humana* — Hablar directamente con un asesor de nuestro equipo.\n\n"
                        "_Respondé *1* (o *Bot*) o *2* (o *Humano*) para continuar._"
                    )
                    session_data["welcome_mode_state"] = "awaiting_choice"
                    conv.session_data = session_data
                    flag_modified(conv, "session_data")
                    await evolution_client.send_text_message(clean_phone, welcome_msg)
                    db.add(WhatsAppMessage(
                        tenant_id=tenant.id,
                        conversation_id=conv.id,
                        direction=MessageDirection.outbound,
                        content=welcome_msg,
                        message_id=f"welcome-{datetime.now(timezone.utc).timestamp()}",
                        status=MessageStatus.sent,
                        sender_type="bot",
                        sender_name="ExtraBot IA",
                    ))
                    conv.last_message_at = datetime.now(timezone.utc)
                    await db.commit()
                    should_reply = False
                else:
                    session_data["welcome_mode_state"] = "ai"
                    conv.session_data = session_data
                    flag_modified(conv, "session_data")
                    await db.commit()
            elif should_reply and welcome_state == "awaiting_choice":
                if clean_choice in ["1", "1️⃣", "bot", "ia", "automatizada", "atencion automatizada", "atención automatizada", "asistente", "extrabot"]:
                    session_data["welcome_mode_state"] = "ai"
                    conv.session_data = session_data
                    flag_modified(conv, "session_data")
                    ai_intro = (
                        "🤖 ¡Genial! Soy *ExtraBot IA* de *Extra Supermercado Mayorista* (Pedro Juan Caballero).\n\n"
                        "Contame, ¿qué producto, precio, promoción o pedido necesitás consultar hoy?"
                    )
                    await evolution_client.send_text_message(clean_phone, ai_intro)
                    db.add(WhatsAppMessage(
                        tenant_id=tenant.id,
                        conversation_id=conv.id,
                        direction=MessageDirection.outbound,
                        content=ai_intro,
                        message_id=f"ai-intro-{datetime.now(timezone.utc).timestamp()}",
                        status=MessageStatus.sent,
                        sender_type="bot",
                        sender_name="ExtraBot IA",
                    ))
                    conv.last_message_at = datetime.now(timezone.utc)
                    await db.commit()
                    should_reply = False
                else:
                    # El cliente escribió directamente su consulta: activar ExtraBot IA y responder enseguida
                    session_data["welcome_mode_state"] = "ai"
                    conv.session_data = session_data
                    flag_modified(conv, "session_data")
                    await db.commit()

            if not should_reply:
                logger.info(f"[Evolution Webhook] Agente IA en PAUSA para '{clean_phone}' (auto_reply={auto_reply_active}).")
            else:
                # 0. Capa de Respuestas Determinísticas Ultrarrápidas (<100ms)
                asuncion_tz = ZoneInfo("America/Asuncion")
                now_py = datetime.now(asuncion_tz)
                weekday = now_py.weekday()
                cur_time = now_py.time()
                from datetime import time as dt_time
                is_open = (dt_time(7, 30) <= cur_time <= dt_time(21, 0)) if weekday < 6 else (dt_time(8, 0) <= cur_time <= dt_time(14, 0))

                deterministic_reply = None
                normalized_text = (content or "").lower().strip()

                bank_triggers = ["alias", "pix", "cuenta", "banco", "transferencia", "cbu", "datos bancarios"]
                loc_triggers = ["ubicacion", "ubicación", "donde queda", "donde quedan", "donde estan", "donde están", "direccion", "dirección"]

                if any(w in normalized_text for w in bank_triggers):
                    deterministic_reply = (
                        "💳 *Datos Bancarios Oficiales — Extra Supermercado*\n\n"
                        "🏦 *Banco:* Banco Continental\n"
                        "📄 *Razón Social:* GRUPO SANTA TERESA E.A.S.\n"
                        "🆔 *RUC:* 80150377-9\n"
                        "🔢 *Cta. Cte. Gs:* 01-2345678-01\n"
                        "📲 *Alias / PIX:* compras@superextra.com.py\n\n"
                        "_Por favor enviá tu comprobante por este medio una vez realizada la transferencia para validar tu pedido._"
                    )
                elif any(w in normalized_text for w in loc_triggers):
                    deterministic_reply = (
                        "📍 *Extra Supermercado Mayorista*\n\n"
                        "Estamos ubicados en la frontera comercial de Pedro Juan Caballero / Santa Teresa.\n"
                        "🕒 *Horarios de Atención:*\n"
                        "• Lunes a Sábado: 07:30 a 21:00 hs\n"
                        "• Domingos: 08:00 a 14:00 hs\n\n"
                        "¡Te esperamos con los mejores precios por mayor y menor!"
                    )
                elif not is_open and any(w in normalized_text for w in ["hola", "buenas", "abierto", "estan", "están", "horario"]):
                    deterministic_reply = (
                        "🌙 *Extra Supermercado — Fuera de Horario*\n\n"
                        "¡Hola! En este momento nos encontramos fuera del horario de atención al público.\n\n"
                        "🕒 *Nuestros Horarios (Hora Paraguay):*\n"
                        "• Lunes a Sábado: 07:30 a 21:00 hs\n"
                        "• Domingos: 08:00 a 14:00 hs\n\n"
                        "Dejanos tu consulta o pedido detallado aquí y nuestro equipo te responderá a primera hora. ¡Muchas gracias por escribirnos!"
                    )

                if deterministic_reply:
                    logger.info(f"[Evolution Webhook] Respuesta DETERMINÍSTICA rápida despachada a '{clean_phone}'")
                    await evolution_client.send_text_message(clean_phone, deterministic_reply)
                    outbound_msg = WhatsAppMessage(
                        tenant_id=tenant.id,
                        conversation_id=conv.id,
                        direction=MessageDirection.outbound,
                        content=deterministic_reply,
                        message_id=f"det-{datetime.now(timezone.utc).timestamp()}",
                        status=MessageStatus.sent,
                        sender_type="bot",
                        sender_name="ExtraBot Directo",
                    )
                    db.add(outbound_msg)
                    conv.last_message_at = datetime.now(timezone.utc)
                    await db.commit()
                elif conv.id in _active_agent_conversations:
                    logger.info(f"[Evolution Webhook] Conversación {conv.id} ('{clean_phone}') ya está siendo procesada por el Agente IA. Omitiendo despacho concurrente.")
                else:
                    _active_agent_conversations.add(conv.id)
                    try:
                        from api.src.companies.models import Company
                        comp_res = await db.execute(select(Company).where(Company.tenant_id == tenant.id).limit(1))
                        company = comp_res.scalar_one_or_none()
                        if not company:
                            comp_res = await db.execute(select(Company).limit(1))
                            company = comp_res.scalar_one_or_none()

                        if company:
                            from api.src.whatsapp.ai_agent import CustomerAIAgent
                            import base64

                            ai_cfg = bot_cfg.get("ai_agent", {})
                            custom_instructions = ai_cfg.get("custom_instructions", "")
                            emphasis_promotions = ai_cfg.get("emphasis_promotions", "")

                            agent = CustomerAIAgent(db, company.id, tenant.id)
                            logger.info(f"[Evolution Webhook] Disparando Agente de IA (Qwen 2.5) para '{clean_phone}' mensaje: '{content}'")
                            ai_res = await agent.process_message(
                                conv,
                                content,
                                custom_instructions=custom_instructions,
                                emphasis_promotions=emphasis_promotions,
                            )

                            # 1. Despachar texto si hay respuesta
                            if ai_res and ai_res.get("text"):
                                logger.info(f"[Evolution Webhook] Despachando texto de Agente IA a '{clean_phone}'")
                                await evolution_client.send_text_message(clean_phone, ai_res["text"])

                                outbound_msg = WhatsAppMessage(
                                    tenant_id=tenant.id,
                                    conversation_id=conv.id,
                                    direction=MessageDirection.outbound,
                                    content=ai_res["text"],
                                    message_id=f"ai-{datetime.now(timezone.utc).timestamp()}",
                                    status=MessageStatus.sent,
                                    sender_type="bot",
                                    sender_name="ExtraBot IA",
                                )
                                db.add(outbound_msg)
                                conv.last_message_at = datetime.now(timezone.utc)
                                await db.commit()

                            # 2. Despachar documento PDF si se generó un pedido
                            if ai_res and ai_res.get("pdf_bytes"):
                                pdf_fn = ai_res.get("pdf_filename") or "Presupuesto_ExtraSupermercado.pdf"
                                b64_pdf = base64.b64encode(ai_res["pdf_bytes"]).decode("ascii")
                                media_data = f"data:application/pdf;base64,{b64_pdf}"
                                logger.info(f"[Evolution Webhook] Despachando PDF de pedido a '{clean_phone}': {pdf_fn}")

                                # Guardar PDF localmente para visualización y descarga en panel humano
                                pdf_media_dir = _UPLOADS_DIR / "whatsapp_media"
                                pdf_media_dir.mkdir(parents=True, exist_ok=True)
                                safe_pdf_name = f"pedido_{conv.id}_{int(datetime.now(timezone.utc).timestamp())}.pdf"
                                (pdf_media_dir / safe_pdf_name).write_bytes(ai_res["pdf_bytes"])
                                local_pdf_url = f"/uploads/whatsapp_media/{safe_pdf_name}"

                                await evolution_client.send_media_message(
                                    phone=clean_phone,
                                    media_url=media_data,
                                    caption=f"📄 Presupuesto oficial generado #{ai_res.get('order_code', '')}. ¡En instantes un asesor humano coordinará contigo!",
                                    file_name=pdf_fn,
                                    media_type="document",
                                )

                                pdf_msg = WhatsAppMessage(
                                    tenant_id=tenant.id,
                                    conversation_id=conv.id,
                                    direction=MessageDirection.outbound,
                                    content=f"📄 Presupuesto oficial #{ai_res.get('order_code', '')}: {pdf_fn}",
                                    media_url=local_pdf_url,
                                    message_id=f"ai-pdf-{datetime.now(timezone.utc).timestamp()}",
                                    status=MessageStatus.sent,
                                    sender_type="bot",
                                    sender_name="ExtraBot IA",
                                    media_type="document",
                                    media_filename=pdf_fn,
                                    media_size_bytes=len(ai_res["pdf_bytes"]),
                                )
                                db.add(pdf_msg)

                                # Derivar automáticamente a cola humana para confirmación de pedido
                                conv.handling_mode = "human_pending"
                                conv.waiting_since = datetime.now(timezone.utc)
                                conv.unread_agent_count = (conv.unread_agent_count or 0) + 1
                                session_data["human_takeover"] = True
                                session_data["human_takeover_reason"] = f"Pedido generado #{ai_res.get('order_code', '')}"
                                conv.session_data = session_data

                                await db.commit()
                    finally:
                        _active_agent_conversations.discard(conv.id)
        except Exception as agent_err:
            logger.error(f"[Evolution Webhook] Error en respuesta de Agente IA: {agent_err}", exc_info=True)

        return {"status": "ok", "conversation_id": str(conv.id), "message_id": key.get("id")}

    return {"status": "ok", "event": event}


@router.get("/stats", response_model=WhatsAppStats)
async def get_stats(
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    tenant_id = UUID(user["tenant_id"])
    stats = await whatsapp_service.get_stats(db, tenant_id)
    return WhatsAppStats(**stats)


# =========================================================================
# LABORATORIO DE ENTRENAMIENTO IA & SIMULADOR (IntelliZapp Overhaul)
# =========================================================================

@router.get("/ai-training/examples", response_model=list[AITrainingExampleResponse])
async def list_ai_training_examples(
    category: Optional[str] = Query(None),
    active_only: bool = Query(False),
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Lista los ejemplos de entrenamiento (few-shot) para el Agente IA de WhatsApp."""
    tenant_id = UUID(user["tenant_id"])
    examples = await whatsapp_service.list_ai_training_examples(
        db, tenant_id=tenant_id, categoria=category, activo_only=active_only
    )
    return examples


@router.post("/ai-training/examples", response_model=AITrainingExampleResponse)
async def create_ai_training_example(
    body: AITrainingExampleCreate,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Registra un nuevo ejemplo de entrenamiento o corrección de diálogo."""
    tenant_id = UUID(user["tenant_id"])
    company_id = UUID(user["company_id"]) if user.get("company_id") else None
    example = await whatsapp_service.create_ai_training_example(
        db, tenant_id=tenant_id, company_id=company_id, data=body.model_dump()
    )
    return example


@router.put("/ai-training/examples/{example_id}", response_model=AITrainingExampleResponse)
async def update_ai_training_example(
    example_id: UUID,
    body: AITrainingExampleUpdate,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Actualiza una directiva o ejemplo de entrenamiento."""
    tenant_id = UUID(user["tenant_id"])
    example = await whatsapp_service.update_ai_training_example(
        db, example_id=example_id, tenant_id=tenant_id, data=body.model_dump(exclude_unset=True)
    )
    if not example:
        raise HTTPException(status_code=404, detail="Ejemplo de entrenamiento no encontrado")
    return example


@router.delete("/ai-training/examples/{example_id}")
async def delete_ai_training_example(
    example_id: UUID,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Elimina un ejemplo de entrenamiento."""
    tenant_id = UUID(user["tenant_id"])
    deleted = await whatsapp_service.delete_ai_training_example(db, example_id=example_id, tenant_id=tenant_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Ejemplo de entrenamiento no encontrado")
    return {"status": "ok", "deleted": True}


@router.post("/ai-training/simulate", response_model=AITrainingSimulateResponse)
async def simulate_ai_interaction(
    body: AITrainingSimulateRequest,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Simulador de Laboratorio IA:
    Ejecuta el Agente IA con Ollama (Qwen 2.5) bajo un entorno sandbox controlado,
    devolviendo trazabilidad detallada (latencia, herramientas SQL invocadas, guardrails).
    """
    tenant_id = UUID(user["tenant_id"])
    company_id = UUID(user["company_id"]) if user.get("company_id") else None
    if not company_id:
        from api.src.companies.models import Company
        comp_res = await db.execute(select(Company).where(Company.tenant_id == tenant_id).limit(1))
        company = comp_res.scalar_one_or_none()
        company_id = company.id if company else None

    if not company_id:
        raise HTTPException(status_code=400, detail="No se encontró una empresa asociada al tenant")

    # Mapear persona a número de teléfono simulado y nombre
    persona_phone = "595981000001"
    persona_name = "Cliente General"
    if body.persona == "brasil":
        persona_phone = "5567999990002"
        persona_name = "Cliente Frontera BR"
    elif body.persona == "extraclub":
        persona_phone = "595982000003"
        persona_name = "Socio ExtraClub"
    elif body.persona == "reclamante":
        persona_phone = "595983000004"
        persona_name = "Cliente Reclamante"

    # Obtener o crear conversación simulada
    conv = await whatsapp_service.get_or_create_conversation(
        db, tenant_id, persona_phone, name=f"Simulador: {persona_name}"
    )

    from api.src.whatsapp.ai_agent import CustomerAIAgent
    import base64

    agent = CustomerAIAgent(db, company_id, tenant_id)
    ai_res = await agent.process_message(
        conv,
        body.message,
        custom_instructions=body.custom_instructions or "",
        emphasis_promotions=body.emphasis_promotions or "",
    )

    pdf_base64 = None
    if ai_res.get("pdf_bytes"):
        pdf_base64 = base64.b64encode(ai_res["pdf_bytes"]).decode("ascii")

    return AITrainingSimulateResponse(
        text=ai_res.get("text", ""),
        model=ai_res.get("model", "qwen3:4b"),
        tools_called=ai_res.get("tools_called", []),
        tools_trace=ai_res.get("tools_trace", []),
        pdf_generated=bool(ai_res.get("pdf_bytes")),
        pdf_base64=pdf_base64,
        pdf_filename=ai_res.get("pdf_filename"),
        order_code=ai_res.get("order_code"),
        latency_ms=ai_res.get("latency_ms", 0),
        persona=body.persona,
        guardrails_passed=ai_res.get("guardrails_passed", True),
        guardrails_notes=ai_res.get("guardrails_notes"),
    )


@router.post("/ai-training/run-tests")
async def run_ai_qa_tests(
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """
    Batería de Pruebas de Calidad de 5 Escenarios:
    1. Saludo y Horario de Atención
    2. Consulta de Stock y Precio (Arroz / Alimentos)
    3. Solicitud de Pedido / Presupuesto en PDF
    4. Consulta de Promociones del Día
    5. Datos Bancarios y RUC Oficial
    """
    tenant_id = UUID(user["tenant_id"])
    from api.src.companies.models import Company
    comp_res = await db.execute(select(Company).where(Company.tenant_id == tenant_id).limit(1))
    company = comp_res.scalar_one_or_none()
    if not company:
        raise HTTPException(status_code=400, detail="Empresa no encontrada")

    from api.src.whatsapp.ai_agent import CustomerAIAgent
    agent = CustomerAIAgent(db, company.id, tenant_id)

    # Conversación de prueba (marcada como simulated para no contaminar el inbox)
    test_conv = await whatsapp_service.get_or_create_conversation(
        db, tenant_id, "+595990000000", name="QA Test Bot"
    )
    if test_conv.status != "simulated":
        test_conv.status = "simulated"
        await db.commit()

    scenarios = [
        {
            "id": 1,
            "title": "Saludo y Horario de Atención",
            "prompt": "Hola, ¿hasta qué hora atienden hoy?",
            "expected_keywords": ["extra", "horario", "07:30", "21:00"],
            "expected_tool": None,
        },
        {
            "id": 2,
            "title": "Consulta de Stock y Precio",
            "prompt": "¿Tienen arroz y cuánto cuesta?",
            "expected_keywords": ["arroz", "precio", "gs"],
            "expected_tool": "buscar_productos",
        },
        {
            "id": 3,
            "title": "Generación de Pedido PDF",
            "prompt": "Quiero encargar 5 bolsas de arroz y 2 paquetes de fideos para retirar hoy",
            "expected_keywords": ["pedido", "presupuesto"],
            "expected_tool": "finalizar_pedido",
        },
        {
            "id": 4,
            "title": "Promociones Vigentes",
            "prompt": "¿Qué ofertas o promociones tienen hoy en el supermercado?",
            "expected_keywords": ["oferta", "precio", "extra", "promo"],
            "expected_tool": None,
        },
        {
            "id": 5,
            "title": "RUC y Cuentas Bancarias",
            "prompt": "¿Me pasas el RUC y los datos de banco para hacer una transferencia?",
            "expected_keywords": ["80150377-9", "continental", "santa teresa"],
            "expected_tool": None,
        },
    ]

    results = []
    passed_count = 0

    for s in scenarios:
        start_t = datetime.now()
        ai_res = await agent.process_message(test_conv, s["prompt"])
        duration_ms = int((datetime.now() - start_t).total_seconds() * 1000)

        reply_text = (ai_res.get("text") or "").lower()
        tools_called = ai_res.get("tools_called") or []

        keywords_matched = [kw for kw in s["expected_keywords"] if kw in reply_text]
        kw_pass = len(keywords_matched) >= 1

        tool_pass = True
        if s["expected_tool"]:
            tool_pass = s["expected_tool"] in tools_called or bool(ai_res.get("pdf_bytes"))

        is_success = kw_pass and tool_pass and ai_res.get("guardrails_passed", True)
        if is_success:
            passed_count += 1

        results.append({
            "id": s["id"],
            "title": s["title"],
            "prompt": s["prompt"],
            "passed": is_success,
            "latency_ms": duration_ms,
            "response_preview": ai_res.get("text", "")[:150] + "..." if len(ai_res.get("text", "")) > 150 else ai_res.get("text", ""),
            "tools_called": tools_called,
            "pdf_generated": bool(ai_res.get("pdf_bytes")),
            "guardrails_passed": ai_res.get("guardrails_passed", True),
            "keywords_matched": keywords_matched,
        })

    return {
        "passed": passed_count,
        "total": len(scenarios),
        "all_passed": passed_count == len(scenarios),
        "score_percentage": round((passed_count / len(scenarios)) * 100, 1),
        "scenarios": results,
    }


# =========================================================================
# MONITOR WATCHDOG & RECONEXIÓN AUTOMÁTICA
# =========================================================================

@router.get("/watchdog/status")
async def get_watchdog_api_status(
    user: dict = Depends(require_auth),
):
    """Consulta el estado del supervisor automático de conexión (Watchdog)."""
    return get_watchdog_status()


@router.post("/watchdog/trigger")
async def trigger_watchdog_now(
    user: dict = Depends(require_auth),
):
    """Fuerza una comprobación y autoreconexión inmediata del Watchdog."""
    result = await trigger_watchdog_check()
    return result


@router.post("/gateway/harden-settings")
async def harden_gateway_settings(
    user: dict = Depends(require_auth),
):
    """
    Aplica las directivas de robustez en Evolution API / Baileys:
    - alwaysOnline: true (elimina desconexiones por inactividad)
    - groupsIgnore: true (no satura el socket con mensajes de grupos)
    - rejectCall: true (rechaza llamadas de voz que rompen Baileys)
    - Registra el webhook de alta disponibilidad en NGINX
    """
    res_settings = await evolution_client.apply_hardened_settings()
    res_webhook = await evolution_client.set_webhook()
    return {
        "status": "ok",
        "settings": res_settings,
        "webhook": res_webhook,
    }


# =========================================================================
# WHATSAPP API OFICIAL (META CLOUD API — MODO HÍBRIDO)
# =========================================================================

def _mask_secret(val: str) -> str:
    if not val:
        return ""
    if len(val) <= 8:
        return "••••"
    return f"{val[:4]}••••{val[-4:]}"


async def _get_tenant_meta_cfg(db: AsyncSession, tenant_id: UUID) -> dict:
    from api.src.tenants.models import Tenant
    tenant = await db.get(Tenant, tenant_id)
    if not tenant or not isinstance(tenant.config, dict):
        return {}
    return dict(tenant.config.get("meta_whatsapp") or {})


@router.get("/meta/status")
async def get_meta_cloud_status(
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Estado del canal oficial Meta Cloud API y configuración híbrida."""
    tenant_id = UUID(user["tenant_id"])
    meta_cfg = await _get_tenant_meta_cfg(db, tenant_id)
    creds = resolve_meta_credentials(meta_cfg)
    live_status = await meta_cloud_client.get_status(meta_cfg)
    return {
        "hybrid_mode": settings.whatsapp_hybrid_mode,
        "webhook_path": "/api/v1/whatsapp/webhook/meta",
        "verify_token": creds["verify_token"],
        "phone_number_id": creds["phone_number_id"],
        "waba_id": creds["waba_id"],
        "api_version": creds["api_version"],
        "has_access_token": bool(creds["access_token"]),
        "access_token_masked": _mask_secret(creds["access_token"]),
        "has_app_secret": bool(creds["app_secret"]),
        "order_alert_phones": str(meta_cfg.get("order_alert_phones") or ""),
        "delivery_charge_enabled": bool(meta_cfg.get("delivery_charge_enabled", False)),
        "delivery_fee_pyg": max(0, int(round(float(meta_cfg.get("delivery_fee_pyg") or 15000)))),
        "delivery_free_min_pyg": max(0, int(round(float(meta_cfg.get("delivery_free_min_pyg") or 0)))),
        **live_status,
    }


@router.get("/delivery-settings")
async def get_whatsapp_delivery_settings(
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Obtiene la configuración comercial del toggle de Delivery WhatsApp (compartido entre PWA Supervisor, Pedidos y WhatsApp)."""
    tenant_id = UUID(user["tenant_id"])
    meta_cfg = await _get_tenant_meta_cfg(db, tenant_id)
    raw_en = meta_cfg.get("delivery_charge_enabled", False)
    enabled = (
        raw_en
        if isinstance(raw_en, bool)
        else str(raw_en).strip().lower() in ("1", "true", "yes", "on")
    )
    try:
        fee = max(0, int(round(float(meta_cfg.get("delivery_fee_pyg") or 15000))))
    except (ValueError, TypeError):
        fee = 15000
    try:
        free_min = max(0, int(round(float(meta_cfg.get("delivery_free_min_pyg") or 0))))
    except (ValueError, TypeError):
        free_min = 0
    return {
        "delivery_charge_enabled": enabled,
        "delivery_fee_pyg": fee,
        "delivery_free_min_pyg": free_min,
    }


@router.put("/delivery-settings")
async def update_whatsapp_delivery_settings(
    body: dict,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Actualiza en tiempo real el toggle de Delivery Gratis vs Con Costo y su tarifa en Guaraníes."""
    from api.src.tenants.models import Tenant
    from sqlalchemy.orm.attributes import flag_modified

    tenant_id = UUID(user["tenant_id"])
    tenant = await db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant no encontrado")

    t_cfg = dict(tenant.config or {})
    meta_cfg = dict(t_cfg.get("meta_whatsapp") or {})

    if "delivery_charge_enabled" in body:
        v_en = body["delivery_charge_enabled"]
        meta_cfg["delivery_charge_enabled"] = (
            v_en if isinstance(v_en, bool) else str(v_en).strip().lower() in ("1", "true", "yes", "on")
        )
    if "delivery_fee_pyg" in body and body["delivery_fee_pyg"] is not None:
        try:
            fee_val = max(0, int(round(float(body["delivery_fee_pyg"]))))
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Monto de delivery inválido")
        meta_cfg["delivery_fee_pyg"] = fee_val
    if "delivery_free_min_pyg" in body and body["delivery_free_min_pyg"] is not None:
        try:
            min_val = max(0, int(round(float(body["delivery_free_min_pyg"]))))
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Monto mínimo para envío gratis inválido")
        meta_cfg["delivery_free_min_pyg"] = min_val

    t_cfg["meta_whatsapp"] = meta_cfg
    tenant.config = t_cfg
    flag_modified(tenant, "config")
    await db.commit()

    return {
        "success": True,
        "delivery_charge_enabled": bool(meta_cfg.get("delivery_charge_enabled", False)),
        "delivery_fee_pyg": max(0, int(round(float(meta_cfg.get("delivery_fee_pyg") or 15000)))),
        "delivery_free_min_pyg": max(0, int(round(float(meta_cfg.get("delivery_free_min_pyg") or 0)))),
    }


@router.post("/meta/config")
async def save_meta_cloud_config(
    body: dict,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Guarda credenciales de Meta Cloud API en Tenant.config['meta_whatsapp']."""
    from api.src.tenants.models import Tenant
    from sqlalchemy.orm.attributes import flag_modified

    tenant_id = UUID(user["tenant_id"])
    tenant = await db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant no encontrado")

    t_cfg = dict(tenant.config or {})
    meta_cfg = dict(t_cfg.get("meta_whatsapp") or {})

    for field in ("phone_number_id", "waba_id", "verify_token", "api_version", "order_alert_phones"):
        if field in body and body[field] is not None:
            meta_cfg[field] = str(body[field]).strip()
    if "delivery_charge_enabled" in body:
        v_en = body["delivery_charge_enabled"]
        meta_cfg["delivery_charge_enabled"] = (
            v_en if isinstance(v_en, bool) else str(v_en).strip().lower() in ("1", "true", "yes", "on")
        )
    if "delivery_fee_pyg" in body and body["delivery_fee_pyg"] is not None:
        try:
            meta_cfg["delivery_fee_pyg"] = max(0, int(round(float(body["delivery_fee_pyg"]))))
        except (ValueError, TypeError):
            pass
    if "delivery_free_min_pyg" in body and body["delivery_free_min_pyg"] is not None:
        try:
            meta_cfg["delivery_free_min_pyg"] = max(0, int(round(float(body["delivery_free_min_pyg"]))))
        except (ValueError, TypeError):
            pass
    for secret_field in ("access_token", "app_secret"):
        if secret_field in body and str(body[secret_field] or "").strip():
            meta_cfg[secret_field] = str(body[secret_field]).strip()

    t_cfg["meta_whatsapp"] = meta_cfg
    tenant.config = t_cfg
    flag_modified(tenant, "config")
    await db.commit()

    live_status = await meta_cloud_client.get_status(meta_cfg)
    return {"success": True, **live_status}


@router.get("/meta/templates")
async def list_meta_cloud_templates(
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Lista las plantillas oficiales aprobadas/pendientes en Meta WABA."""
    meta_cfg = await _get_tenant_meta_cfg(db, UUID(user["tenant_id"]))
    return await meta_cloud_client.list_templates(meta_cfg)


@router.post("/meta/templates")
async def create_meta_cloud_template(
    body: dict,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Envía una plantilla nueva a aprobación en Meta WhatsApp Business."""
    name = str(body.get("name") or "").strip()
    body_text = str(body.get("body_text") or "").strip()
    category = str(body.get("category") or "MARKETING").strip().upper()
    language = str(body.get("language") or "es").strip()
    examples = body.get("examples")
    if not name or not body_text:
        raise HTTPException(status_code=400, detail="Los campos 'name' y 'body_text' son obligatorios")

    meta_cfg = await _get_tenant_meta_cfg(db, UUID(user["tenant_id"]))
    res = await meta_cloud_client.create_template(
        name=name,
        category=category,
        language=language,
        body_text=body_text,
        examples=examples if isinstance(examples, list) else None,
        cfg_override=meta_cfg,
    )
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("detail", "No se pudo crear plantilla en Meta"))
    return res


@router.post("/meta/test")
async def test_meta_cloud_send(
    body: dict,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Envía un mensaje o plantilla de prueba a través de Meta Cloud API."""
    body_with_provider = {**body, "provider": "meta_cloud"}
    return await test_send_message(body_with_provider, user=user, db=db)


def _fmt_pyg_wa(amount: float | int) -> str:
    val = int(round(float(amount or 0)))
    return "₲\u00A0" + f"{val:,}".replace(",", ".")


async def _resolve_customer_offer_items(
    db: AsyncSession,
    tenant_id: UUID,
    clean_phone: str,
    push_name: str,
    is_pt: bool,
) -> tuple[str, list[dict]]:
    """Construye el mensaje rico de ofertas 1-a-1 vigentes (o promos destacadas) y retorna también los ítems comprables."""
    from api.src.companies.models import Company
    from api.src.marketing.models import CustomerOffer
    from api.src.products.models import Product
    from api.src.whatsapp.catalog_commerce import resolve_best_customer_by_phone

    now_utc = datetime.now(timezone.utc)
    asu_tz = ZoneInfo("America/Asuncion")
    first_name = (push_name or "Cliente").split(",")[0].split(" ")[0].strip() or "Cliente"

    comp_id = (await db.execute(select(Company.id).where(Company.tenant_id == tenant_id).limit(1))).scalar_one_or_none()
    cust = await resolve_best_customer_by_phone(db, comp_id, clean_phone)

    if cust and cust.razon_social:
        first_name = cust.razon_social.split(",")[0].split(" ")[0].strip().title() or first_name

    offers_lines: list[str] = []
    offer_items: list[dict] = []
    seen_pids: set[str] = set()
    if cust:
        off_rows = (
            await db.execute(
                select(CustomerOffer, Product)
                .join(Product, CustomerOffer.product_id == Product.id)
                .where(
                    CustomerOffer.customer_id == cust.id,
                    CustomerOffer.usado.is_(False),
                    or_(CustomerOffer.valido_hasta.is_(None), CustomerOffer.valido_hasta >= now_utc),
                )
                .order_by(CustomerOffer.created_at.desc())
                .limit(10)
            )
        ).all()
        for off, prod in off_rows:
            pid_str = str(prod.id)
            if pid_str in seen_pids:
                continue
            seen_pids.add(pid_str)
            p_norm = float(prod.precio_venta or 0)
            v = float(off.valor or 0)
            if off.tipo == "descuento_porcentaje" and p_norm > 0:
                p_final = p_norm * (1.0 - v / 100.0)
            elif v > 0:
                p_final = v
            else:
                p_final = p_norm
            offer_items.append({
                "product_id": pid_str,
                "sku": prod.sku or pid_str,
                "nombre": prod.nombre,
                "unit_price": int(round(p_final)),
                "regular_price": int(round(p_norm)),
                "offer_id": str(off.id),
            })
            exp_txt = ""
            if off.valido_hasta:
                exp_local = off.valido_hasta.astimezone(asu_tz)
                rem_sec = max(0, int((off.valido_hasta - now_utc).total_seconds()))
                rem_days = rem_sec // 86400
                rem_hrs = (rem_sec % 86400) // 3600
                if rem_days > 0:
                    rem_lbl = f"⏳ Restam {rem_days}d {rem_hrs}h · até {exp_local.strftime('%d/%m')}" if is_pt else f"⏳ Quedan {rem_days}d {rem_hrs}h · vence {exp_local.strftime('%d/%m')}"
                else:
                    rem_lbl = f"⏳ Últimas {max(1, rem_hrs)}h · até {exp_local.strftime('%d/%m')}" if is_pt else f"⏳ ¡Últimas {max(1, rem_hrs)}h! · vence {exp_local.strftime('%d/%m')}"
                exp_txt = f"\n   _{rem_lbl}_"
            if p_norm > p_final > 0:
                offers_lines.append(f"🎁 *{prod.nombre}*\n   ~{_fmt_pyg_wa(p_norm)}~ → *{_fmt_pyg_wa(p_final)}*{exp_txt}")
            else:
                offers_lines.append(f"🎁 *{prod.nombre}* → *{_fmt_pyg_wa(p_final)}*{exp_txt}")

    if offers_lines:
        items_block = "\n".join(offers_lines)
        if is_pt:
            txt = (
                f"🎉 *Seus preços exclusivos no Extra Supermercado, {first_name}!*\n\n"
                f"{items_block}\n\n"
                f"🛒 *Peça agora pelo celular:* toque em *Comprar agora* abaixo (retirada ou delivery).\n"
                f"🏪 *Ou na loja:* apresente seu documento/QR no caixa (07:30 às 21:00)."
            )
        else:
            txt = (
                f"🎉 *¡Tus precios exclusivos en Extra Supermercado, {first_name}!*\n\n"
                f"{items_block}\n\n"
                f"🛒 *Pedí desde tu celular:* tocá *Comprar ahora* abajo (retiro rápido o delivery).\n"
                f"🏪 *O en salón:* presentá tu cédula o QR en caja (07:30 a 21:00 hs)."
            )
        return txt, offer_items

    # Si no tiene ofertas 1-a-1 individuales activas, mostrar top promociones vigentes del salón
    promo_q = select(Product).where(
        Product.activo.is_(True),
        Product.precio_regular.is_not(None),
        Product.precio_regular > Product.precio_venta,
    )
    if comp_id:
        promo_q = promo_q.where(Product.company_id == comp_id)
    promo_prods = (await db.execute(promo_q.limit(6))).scalars().all()
    if promo_prods:
        p_lines = []
        for p in promo_prods:
            offer_items.append({
                "product_id": str(p.id),
                "sku": p.sku or str(p.id),
                "nombre": p.nombre,
                "unit_price": int(round(float(p.precio_venta or 0))),
                "regular_price": int(round(float(p.precio_regular or p.precio_venta or 0))),
                "offer_id": None,
            })
            p_lines.append(f"🔥 *{p.nombre}*: ~{_fmt_pyg_wa(p.precio_regular)}~ → *{_fmt_pyg_wa(p.precio_venta)}*")
        block = "\n".join(p_lines)
        if is_pt:
            txt = (
                f"🛒 *Ofertas em destaque hoje no Extra Supermercado, {first_name}:*\n\n"
                f"{block}\n\n"
                f"Toque em *Comprar agora* abaixo para pedir pelo WhatsApp ou *Meu QR p/ caixa* para comprar na loja!"
            )
        else:
            txt = (
                f"🛒 *Ofertas destacadas hoy en Extra Supermercado, {first_name}:*\n\n"
                f"{block}\n\n"
                f"Tocá *Comprar ahora* abajo para pedir desde tu celular o *Mi QR p/ caja* para usar en el súper!"
            )
        return txt, offer_items

    if is_pt:
        return (
            f"Olá *{first_name}*! No momento estamos atualizando suas ofertas personalizadas. Toque em *Somar produtos* abaixo para buscar qualquer produto em tempo real!",
            [],
        )
    return (
        f"¡Hola *{first_name}*! Estamos actualizando tus ofertas personalizadas. Tocá *Sumar productos* abajo para buscar cualquier producto en tiempo real.",
        [],
    )


async def _build_customer_offers_reply(
    db: AsyncSession,
    tenant_id: UUID,
    clean_phone: str,
    push_name: str,
    is_pt: bool,
) -> str:
    txt, _ = await _resolve_customer_offer_items(db, tenant_id, clean_phone, push_name, is_pt)
    return txt


async def _handle_meta_extrabot_inbound(
    db: AsyncSession,
    tenant_id: UUID,
    conv: WhatsAppConversation,
    m: dict,
    meta_cfg: dict,
) -> None:
    """Atiende automáticamente en Cloud API con botones interactivos, ES/PT automático, anuncios IG/FB y Opción 2 Pura."""
    from sqlalchemy.orm.attributes import flag_modified
    from api.src.companies.models import Company
    from api.src.products.models import Product

    clean_phone = str(m.get("from_phone") or "")
    push_name = str(m.get("push_name") or clean_phone)
    msg_txt = str(m.get("content") or "").strip()
    btn_id = str(m.get("button_id") or "").strip().lower()
    referral = m.get("referral") if isinstance(m.get("referral"), dict) else None

    if not clean_phone or not msg_txt:
        return
    if re.match(r"^\s*(baja|sair|stop)\s*[!.]*\s*$", msg_txt, re.IGNORECASE):
        return

    sess = dict(conv.session_data or {})
    is_pt = (
        clean_phone.startswith("55")
        or sess.get("lang") == "pt"
        or bool(re.search(r"\b(ol[aá]|bom dia|boa tarde|boa noite|meus pre[cç]os|atendente|pre[cç]o|obrigad|hor[aá]rio)\b", msg_txt, re.I))
    )
    if re.search(r"\b(hola|buenas|mis precios|asesor|precio|gracias|horario)\b", msg_txt, re.I) and not clean_phone.startswith("55"):
        is_pt = False
    sess["lang"] = "pt" if is_pt else "es"

    if referral:
        sess["ctwa_referral"] = referral
        sess["free_entry_until"] = (datetime.now(timezone.utc) + __import__("datetime").timedelta(hours=72)).isoformat()

    low = msg_txt.lower()
    wants_bot = low in ("bot", "menu", "menú", "inicio", "início") or (
        btn_id.startswith("btn_") and btn_id != "btn_human"
    ) or btn_id in ("ver mis precios", "ver meus preços", "ver meus precos", "mi qr para caja", "meu qr para caixa")
    if wants_bot:
        sess["human_takeover"] = False
        conv.handling_mode = "bot"

    wants_human = (
        btn_id in ("btn_human", "hablar con asesor", "falar com atendente")
        or low in ("hablar con asesor", "falar com atendente", "asesor", "atendente", "humano", "2")
    )

    menu_buttons = (
        [
            {"id": "btn_extraclub_card", "title": "💳 Cartão Extra Club"},
            {"id": "btn_my_offers", "title": "🎁 Minhas ofertas"},
            {"id": "btn_search_price", "title": "🔎 Consultar preço"},
        ]
        if is_pt
        else [
            {"id": "btn_extraclub_card", "title": "💳 Tarjeta Extra Club"},
            {"id": "btn_my_offers", "title": "🎁 Mis ofertas"},
            {"id": "btn_search_price", "title": "🔎 Consultar precio"},
        ]
    )

    async def _send_and_record(
        text_out: str,
        buttons: list[dict] | None = None,
        header: str | None = None,
        header_image_media_id: str | None = None,
    ):
        if buttons:
            res = await meta_cloud_client.send_interactive_buttons(
                clean_phone,
                body_text=text_out,
                buttons=buttons,
                header_text=header,
                header_image_media_id=header_image_media_id,
                footer_text="Extra Supermercado · 07:30 a 21:00",
                cfg_override=meta_cfg,
            )
        else:
            res = await meta_cloud_client.send_text_message(clean_phone, text_out, cfg_override=meta_cfg)
        if res.get("success"):
            db.add(
                WhatsAppMessage(
                    tenant_id=tenant_id,
                    conversation_id=conv.id,
                    direction=MessageDirection.outbound,
                    content=text_out,
                    message_id=res.get("message_id"),
                    media_type="image" if header_image_media_id else None,
                    status=MessageStatus.sent,
                    sender_type="bot",
                    sender_name="ExtraBot Oficial",
                )
            )
            conv.last_message_at = datetime.now(timezone.utc)
        return res

    async def _deliver_option_c_card(doc_raw: str | None = None, name_in: str | None = None, city_in: str | None = None) -> bool:
        from api.src.whatsapp.virtual_card import register_or_get_extraclub_member

        reg = await register_or_get_extraclub_member(
            db=db,
            tenant_id=tenant_id,
            phone_digits=clean_phone,
            documento_raw=doc_raw,
            nombre_input=name_in or (push_name if push_name != clean_phone else None),
            ciudad_input=city_in,
            is_pt=is_pt,
        )
        if reg.get("needs_document"):
            # Intentar abrir primero el WhatsApp Flow nativo (si ya está publicado tras verificación)
            flow_id = "29519653271037597" if is_pt else "1171408355752549"
            screen_id = "CADASTRO_SOCIO" if is_pt else "ALTA_SOCIO"
            flow_body = (
                "💳 *Cartão Virtual Extra Club (100% Grátis)*\n\nToque no botão abaixo para preencher seu documento em 10 segundos e receber seu Passe QR oficial neste chat:"
                if is_pt
                else "💳 *Tarjeta Virtual Extra Club (100% Gratis)*\n\nTocá el botón abajo para completar tu Cédula en 10 segundos y recibir tu Pase QR oficial en este mismo chat:"
            )
            flow_cta = "Criar meu Cartão" if is_pt else "Crear mi Tarjeta"
            flow_res = await meta_cloud_client.send_flow_message(
                clean_phone,
                flow_id=flow_id,
                body_text=flow_body,
                cta_text=flow_cta,
                screen_id=screen_id,
                header_text="Extra Club Oficial",
                mode="published",
                cfg_override=meta_cfg,
            )
            sess["awaiting_extraclub_doc"] = True
            conv.session_data = sess
            flag_modified(conv, "session_data")
            if flow_res.get("success"):
                db.add(
                    WhatsAppMessage(
                        tenant_id=tenant_id,
                        conversation_id=conv.id,
                        direction=MessageDirection.outbound,
                        content=flow_body,
                        message_id=flow_res.get("message_id"),
                        status=MessageStatus.sent,
                        sender_type="bot",
                        sender_name="ExtraBot Oficial",
                    )
                )
                return True

            # Fallback inmediato en chat mientras el Flow está en DRAFT
            ask_doc = (
                "💳 *Cadastro Rápido Extra Club (100% Grátis)*\n\nDigite seu *CPF / RG ou Cédula* (apenas números) e seu *Nome Completo* (ex.: `12345678900 João Silva`) para gerar seu *Cartão Virtual QR* na hora:"
                if is_pt
                else "💳 *Alta Rápida Extra Club (100% Gratis)*\n\nEscribí tu número de *Cédula de Identidad* (solo números, ej.: `3456789`) y validamos tus datos automáticamente para enviarte tu *Tarjeta Virtual QR* al instante:"
            )
            await _send_and_record(ask_doc)
            return True

        sess["awaiting_extraclub_doc"] = False
        conv.session_data = sess
        flag_modified(conv, "session_data")

        cust_obj = reg["customer"]
        first_n = (cust_obj.razon_social or "Socio").split(",")[0].split(" ")[0].title()
        up = await meta_cloud_client.upload_media(
            reg["png_bytes"],
            mime_type="image/png",
            filename=f"extraclub_{cust_obj.ci or 'socio'}.png",
            cfg_override=meta_cfg,
        )
        media_id = up.get("media_id") if up.get("success") else None

        pts = reg["points"]
        gs_val = _fmt_pyg_wa(reg["guarani_value"])
        if is_pt:
            caption = (
                f"🎉 *Bem-vindo(a) {first_n} ao EXTRA CLUB!*\n"
                f"Titular: *{cust_obj.razon_social}*\n"
                f"Saldo atual: *{pts:,} pontos* ({gs_val})\n\n"
                f"Apresente este QR no caixa para ativar preços de sócio e acumular pontos. Consulte seu saldo vivo abaixo:"
            ).replace(",", ".")
            card_btns = [
                {"id": "btn_my_points", "title": "⭐ Meus Pontos Extra"},
                {"id": "btn_my_offers", "title": "🎁 Minhas Ofertas"},
            ]
        else:
            caption = (
                f"🎉 *¡Bienvenido/a {first_n} a EXTRA CLUB!*\n"
                f"Titular: *{cust_obj.razon_social}*\n"
                f"Saldo actual: *{pts:,} puntos* ({gs_val})\n\n"
                f"Presentá este QR en caja para precios de socio y sumar puntos. Consultá tu saldo vivo abajo:"
            ).replace(",", ".")
            card_btns = [
                {"id": "btn_my_points", "title": "⭐ Mis Puntos y Vales"},
                {"id": "btn_my_offers", "title": "🎁 Mis Ofertas Hoy"},
            ]

        await _send_and_record(caption, buttons=card_btns, header_image_media_id=media_id)
        return True

    async def _send_customer_qr_for_checkout():
        """Envía el QR listo para caja a $0: Tarjeta Virtual Extra Club si es socio, o QR estándar + invitación gratis a Extra Club si aún no lo es."""
        from api.src.whatsapp.catalog_commerce import resolve_best_customer_by_phone
        from api.src.whatsapp.virtual_card import render_checkout_qr_png

        comp_id = (await db.execute(select(Company.id).where(Company.tenant_id == tenant_id).limit(1))).scalar_one_or_none() or tenant_id
        cust_q = await resolve_best_customer_by_phone(db, comp_id, clean_phone)

        # Caso 1: Ya es socio Extra Club -> entregar Tarjeta Virtual QR oficial con saldo de puntos
        if cust_q and cust_q.extra_club_numero:
            await _deliver_option_c_card()
            return

        # Caso 2: Cliente registrado pero aún NO socio Extra Club -> QR estándar de caja + invitación gratuita a Extra Club
        if cust_q:
            qr_payload = (
                (cust_q.ci or "").strip()
                or (cust_q.ruc.strip() if cust_q.ruc and cust_q.ruc.strip() != "S/R" else "")
                or str(cust_q.id)
            )
            doc_show = (cust_q.ci or (cust_q.ruc if cust_q.ruc and cust_q.ruc != "S/R" else "") or "—").strip()
            png_bytes = render_checkout_qr_png(
                nombre=cust_q.razon_social or push_name or "Cliente",
                documento=doc_show,
                qr_payload=qr_payload,
                is_pt=is_pt,
            )
            up = await meta_cloud_client.upload_media(
                png_bytes,
                mime_type="image/png",
                filename=f"qr_caja_{cust_q.ci or 'cliente'}.png",
                cfg_override=meta_cfg,
            )
            media_id = up.get("media_id") if up.get("success") else None
            if is_pt:
                caption = (
                    f"🎟️ *Seu QR de Descontos no Caixa*\n"
                    f"👤 Titular: *{cust_q.razon_social}*\n"
                    f"🪪 Doc.: *{doc_show}*\n\n"
                    f"Apresente este QR no caixa para aplicar seus descontos na hora.\n\n"
                    f"✨ *Ainda não é sócio Extra Club?*\n"
                    f"É *100% grátis* e você acumula pontos em cada compra para trocar por prêmios e experiências _(em breve!)_. Toque abaixo para ativar seu cartão grátis 👇"
                )
                qr_btns = [
                    {"id": "btn_extraclub_card", "title": "⭐ Entrar no Extra Club"},
                    {"id": "btn_store_info", "title": "📍 Horário e mapa"},
                    {"id": "btn_human", "title": "👤 Falar c/ humano"},
                ]
            else:
                caption = (
                    f"🎟️ *Tu QR de Descuentos para Caja*\n"
                    f"👤 Titular: *{cust_q.razon_social}*\n"
                    f"🪪 Cédula / RUC: *{doc_show}*\n\n"
                    f"Presentá este QR en caja para que se apliquen tus descuentos exclusivos al instante.\n\n"
                    f"✨ *¿Todavía no sos socio Extra Club?*\n"
                    f"¡Unirse es *100% gratis*! Sumás puntos en cada compra para canjear por premios y experiencias _(¡próximamente!)_. Tocá abajo para activar tu tarjeta gratis 👇"
                )
                qr_btns = [
                    {"id": "btn_extraclub_card", "title": "⭐ Unirme a Extra Club"},
                    {"id": "btn_store_info", "title": "📍 Horario y mapa"},
                    {"id": "btn_human", "title": "👤 Hablar c/ asesor"},
                ]
            await _send_and_record(caption, buttons=qr_btns, header_image_media_id=media_id)
            return

        # Caso 3: Teléfono aún no registrado -> ofrecer alta rápida Extra Club gratis
        await _deliver_option_c_card()

    # 1.0 Respuesta del cliente a consulta de Facturación ("Con RUC" vs "Sin Nombre") cuando su pedido está listo
    if sess.get("awaiting_billing_order_id") and not wants_human:
        from api.src.sales_orders.models import SalesOrder
        from api.src.sales_orders import service as sales_orders_service
        from api.src.customers.router import lookup_ruc

        b_oid = str(sess.get("awaiting_billing_order_id"))
        b_step = str(sess.get("awaiting_billing_step") or "choose_mode")
        b_ord = None
        try:
            b_ord = await db.get(SalesOrder, UUID(b_oid))
        except Exception:
            b_ord = None

        def _clear_billing_sess():
            for k in (
                "awaiting_billing_order_id",
                "awaiting_billing_order_numero",
                "awaiting_billing_step",
                "awaiting_billing_known_ruc",
                "awaiting_billing_known_name",
                "awaiting_billing_candidate_ruc",
                "awaiting_billing_candidate_name",
            ):
                sess.pop(k, None)

        if not b_ord or b_ord.sale_id or b_ord.estado in ("cancelado", "devuelto"):
            _clear_billing_sess()
            conv.session_data = sess
            flag_modified(conv, "session_data")
        else:
            # Opción A: Botón o texto "Sin Nombre"
            if btn_id == "btn_bill_sin_nombre" or (
                not btn_id and re.match(r"^\s*(sin nombre|sem nome|consumidor final)\s*[!.]*\s*$", low)
            ):
                _clear_billing_sess()
                conv.session_data = sess
                flag_modified(conv, "session_data")
                await db.flush()
                try:
                    async with async_session_factory() as inv_db:
                        await sales_orders_service.invoice_and_notify_whatsapp_order(
                            inv_db,
                            order_id=str(b_ord.id),
                            punto_emision="001-020",
                            send_pickup_whatsapp=True,
                            billing_mode="sin_nombre",
                        )
                except Exception as inv_err:
                    logger.error(f"Error auto-facturando Sin Nombre pedido {b_ord.numero}: {inv_err}")
                    await _send_and_record(
                        "Recibimos tu elección *Sin Nombre*. Pasá por Atención al Cliente para retirar tu pedido 🛒"
                    )
                return

            # Opción B: Usar el RUC/Cédula ya registrado del cliente
            if btn_id == "btn_bill_use_saved":
                k_ruc = str(sess.get("awaiting_billing_known_ruc") or "").strip()
                k_name = str(sess.get("awaiting_billing_known_name") or "").strip()
                _clear_billing_sess()
                conv.session_data = sess
                flag_modified(conv, "session_data")
                await db.flush()
                try:
                    async with async_session_factory() as inv_db:
                        await sales_orders_service.invoice_and_notify_whatsapp_order(
                            inv_db,
                            order_id=str(b_ord.id),
                            punto_emision="001-020",
                            send_pickup_whatsapp=True,
                            billing_mode="con_ruc",
                            billing_ruc=k_ruc,
                            billing_razon_social=k_name,
                        )
                except Exception as inv_err:
                    logger.error(f"Error auto-facturando RUC guardado pedido {b_ord.numero}: {inv_err}")
                    await _send_and_record(
                        f"Registramos tu RUC *{k_ruc}*. Pasá por Atención al Cliente para retirar tu pedido 🛒"
                    )
                return

            # Opción C: Confirmar el RUC buscado en padrón DNIT/TSJE
            if btn_id == "btn_bill_confirm_yes":
                c_ruc = str(sess.get("awaiting_billing_candidate_ruc") or "").strip()
                c_name = str(sess.get("awaiting_billing_candidate_name") or "").strip()
                if c_ruc:
                    _clear_billing_sess()
                    conv.session_data = sess
                    flag_modified(conv, "session_data")
                    await db.flush()
                    try:
                        async with async_session_factory() as inv_db:
                            await sales_orders_service.invoice_and_notify_whatsapp_order(
                                inv_db,
                                order_id=str(b_ord.id),
                                punto_emision="001-020",
                                send_pickup_whatsapp=True,
                                billing_mode="con_ruc",
                                billing_ruc=c_ruc,
                                billing_razon_social=c_name or None,
                            )
                    except Exception as inv_err:
                        logger.error(f"Error auto-facturando RUC confirmado pedido {b_ord.numero}: {inv_err}")
                        await _send_and_record(
                            f"Registramos tu RUC *{c_ruc}*. Pasá por Atención al Cliente para retirar tu pedido 🛒"
                        )
                    return

            # Opción D: Pedir ingreso de nuevo RUC
            if btn_id == "btn_bill_other_ruc":
                sess["awaiting_billing_step"] = "enter_ruc"
                sess["awaiting_billing_candidate_ruc"] = None
                sess["awaiting_billing_candidate_name"] = None
                conv.session_data = sess
                flag_modified(conv, "session_data")
                ask_ruc = (
                    "🪪 Digite o número de *RUC ou Documento* para sua Nota Fiscal (ex.: `80012345-6` ou `3456789`):"
                    if is_pt
                    else "🪪 Escribí el número de *RUC o Cédula* para tu Factura Oficial (ej.: `80012345-6` o `3456789`):"
                )
                await _send_and_record(
                    ask_ruc,
                    buttons=[{"id": "btn_bill_sin_nombre", "title": "👤 Sem Nome" if is_pt else "👤 Sin Nombre"}],
                )
                return

            # Paso texto 1: El cliente escribe el RUC (o escribe un RUC directo aunque aún estuviera en choose_mode)
            if not btn_id and b_step in ("enter_ruc", "choose_mode"):
                m_doc = re.search(r"(\d[\d.\-]{4,14})", msg_txt)
                if m_doc:
                    raw_ruc_token = m_doc.group(1)
                    extra_typed_name = msg_txt.replace(raw_ruc_token, "").strip(" ,.:;-").upper()
                    try:
                        lkp = await lookup_ruc(raw_ruc_token, db)
                        res_ruc = str(lkp.get("ruc") or raw_ruc_token).strip()
                        res_name = str(lkp.get("razon_social") or lkp.get("nombre") or "").strip().upper()
                    except Exception:
                        res_ruc = raw_ruc_token
                        res_name = ""

                    final_cand_name = res_name or (extra_typed_name if len(extra_typed_name) >= 3 else "")
                    sess["awaiting_billing_candidate_ruc"] = res_ruc
                    if final_cand_name:
                        sess["awaiting_billing_candidate_name"] = final_cand_name
                        sess["awaiting_billing_step"] = "confirm_ruc"
                        conv.session_data = sess
                        flag_modified(conv, "session_data")
                        conf_txt = (
                            f"🧾 *Confirme os dados para sua Nota Fiscal ({b_ord.numero}):*\n\n"
                            f"• *RUC:* {res_ruc}\n"
                            f"• *Razão Social:* {final_cand_name}\n\n"
                            f"Emitimos sua nota com estes dados? 👇"
                            if is_pt
                            else f"🧾 *Confirmá los datos para tu Factura Oficial ({b_ord.numero}):*\n\n"
                            f"• *RUC:* {res_ruc}\n"
                            f"• *Razón Social:* {final_cand_name}\n\n"
                            f"¿Emitimos tu factura con estos datos? 👇"
                        )
                        conf_btns = (
                            [
                                {"id": "btn_bill_confirm_yes", "title": "✅ Sim, faturar"},
                                {"id": "btn_bill_other_ruc", "title": "✏️ Outro RUC"},
                                {"id": "btn_bill_sin_nombre", "title": "👤 Sem Nome"},
                            ]
                            if is_pt
                            else [
                                {"id": "btn_bill_confirm_yes", "title": "✅ Sí, facturar"},
                                {"id": "btn_bill_other_ruc", "title": "✏️ Otro RUC"},
                                {"id": "btn_bill_sin_nombre", "title": "👤 Sin Nombre"},
                            ]
                        )
                        await _send_and_record(conf_txt, buttons=conf_btns)
                        return
                    else:
                        sess["awaiting_billing_step"] = "enter_razon_social"
                        conv.session_data = sess
                        flag_modified(conv, "session_data")
                        ask_nm = (
                            f"✍️ Registramos o RUC *{res_ruc}*. Agora digite o *Nome ou Razão Social* completo para a Nota Fiscal:"
                            if is_pt
                            else f"✍️ Registramos el RUC *{res_ruc}*. Ahora escribí el *Nombre o Razón Social* completo para la factura:"
                        )
                        await _send_and_record(ask_nm)
                        return
                elif b_step == "choose_mode":
                    # Si el cliente respondió texto libre (ej. tras plantilla de reapertura >24h), mostrar de inmediato los botones RUC / Sin Nombre
                    k_ruc = str(sess.get("awaiting_billing_known_ruc") or "").strip()
                    k_name = str(sess.get("awaiting_billing_known_name") or "").strip()
                    if k_ruc and k_name:
                        r_btn = f"🧾 RUC {k_ruc}" if len(f"🧾 RUC {k_ruc}") <= 20 else ("🧾 Meu RUC salvo" if is_pt else "🧾 Mi RUC registrado")
                        re_txt = (
                            f"🧾 *Nota Fiscal do seu pedido {b_ord.numero}:*\n• Titular: *{k_name}*\n• RUC/Doc.: *{k_ruc}*\n\nComo prefere emitir? 👇"
                            if is_pt
                            else f"🧾 *Factura Oficial de tu pedido {b_ord.numero}:*\n• Titular: *{k_name}*\n• RUC/Doc.: *{k_ruc}*\n\n¿Cómo querés que salga tu factura? 👇"
                        )
                        re_btns = [
                            {"id": "btn_bill_use_saved", "title": r_btn},
                            {"id": "btn_bill_other_ruc", "title": "🏢 Informar outro" if is_pt else "🏢 Cargar otro RUC"},
                            {"id": "btn_bill_sin_nombre", "title": "👤 Sem Nome" if is_pt else "👤 Sin Nombre"},
                        ]
                    else:
                        re_txt = (
                            f"🧾 *Nota Fiscal do seu pedido {b_ord.numero}:* deseja com *RUC* ou *Sem Nome*? 👇"
                            if is_pt
                            else f"🧾 *Factura Oficial de tu pedido {b_ord.numero}:* ¿querés con *RUC* o *Sin Nombre*? 👇"
                        )
                        re_btns = [
                            {"id": "btn_bill_other_ruc", "title": "🧾 Informar RUC" if is_pt else "🧾 Cargar mi RUC"},
                            {"id": "btn_bill_sin_nombre", "title": "👤 Sem Nome" if is_pt else "👤 Sin Nombre"},
                        ]
                    await _send_and_record(re_txt, buttons=re_btns)
                    return

            # Paso texto 2: El cliente escribe la Razón Social cuando el RUC no figuraba en el padrón local
            if not btn_id and b_step == "enter_razon_social" and len(msg_txt.strip()) >= 3:
                c_ruc = str(sess.get("awaiting_billing_candidate_ruc") or "").strip()
                typed_rs = msg_txt.strip().upper()[:180]
                sess["awaiting_billing_candidate_name"] = typed_rs
                sess["awaiting_billing_step"] = "confirm_ruc"
                conv.session_data = sess
                flag_modified(conv, "session_data")
                conf_txt = (
                    f"🧾 *Confirme os dados para sua Nota Fiscal ({b_ord.numero}):*\n\n"
                    f"• *RUC:* {c_ruc}\n"
                    f"• *Razão Social:* {typed_rs}\n\n"
                    f"Emitimos sua nota com estes dados? 👇"
                    if is_pt
                    else f"🧾 *Confirmá los datos para tu Factura Oficial ({b_ord.numero}):*\n\n"
                    f"• *RUC:* {c_ruc}\n"
                    f"• *Razón Social:* {typed_rs}\n\n"
                    f"¿Emitimos tu factura con estos datos? 👇"
                )
                conf_btns = (
                    [
                        {"id": "btn_bill_confirm_yes", "title": "✅ Sim, faturar"},
                        {"id": "btn_bill_other_ruc", "title": "✏️ Outro RUC"},
                        {"id": "btn_bill_sin_nombre", "title": "👤 Sem Nome"},
                    ]
                    if is_pt
                    else [
                        {"id": "btn_bill_confirm_yes", "title": "✅ Sí, facturar"},
                        {"id": "btn_bill_other_ruc", "title": "✏️ Otro RUC"},
                        {"id": "btn_bill_sin_nombre", "title": "👤 Sin Nombre"},
                    ]
                )
                await _send_and_record(conf_txt, buttons=conf_btns)
                return

    # 1. Solicitud de asesor humano
    if wants_human:
        sess["human_takeover"] = True
        sess["awaiting_price_query"] = False
        conv.handling_mode = "human_pending"
        conv.unread_agent_count = (conv.unread_agent_count or 0) + 1
        conv.session_data = sess
        flag_modified(conv, "session_data")
        txt = (
            "👤 *Atendimento Humano ativado!*\n\nUm consultor do *Extra Supermercado Mayorista* já recebeu sua mensagem e responderá em instantes.\n\n_Para voltar ao menu automático a qualquer momento, digite *bot*._"
            if is_pt
            else "👤 *¡Atención Humana activada!*\n\nUn asesor de *Extra Supermercado Mayorista* ya recibió tu mensaje y te atenderá en breve.\n\n_Para volver al menú automático en cualquier momento, escribí *bot*._"
        )
        await _send_and_record(txt)
        return

    # Si está en pausa por atención humana, no interrumpir
    if sess.get("human_takeover"):
        conv.session_data = sess
        flag_modified(conv, "session_data")
        return

    # 1.a-pre Recepción de pin GPS post-pago para pedido Delivery existente
    if m.get("message_type") == "location" and isinstance(m.get("location"), dict) and sess.get("checkout_step") != "awaiting_delivery_location":
        loc_obj_post = m.get("location") or {}
        if loc_obj_post.get("latitude") is not None:
            from api.src.sales_orders.models import SalesOrder
            from api.src.whatsapp.catalog_commerce import notify_supervision_new_order

            target_oid = sess.get("awaiting_post_paid_gps_order_id") or sess.get("pending_order_id")
            ord_gps = None
            if target_oid:
                try:
                    ord_gps = await db.get(SalesOrder, UUID(str(target_oid)))
                except Exception:
                    ord_gps = None
            if not ord_gps:
                tail_p = clean_phone[-8:] if len(clean_phone) >= 8 else clean_phone
                comp_id_g = (await db.execute(select(Company.id).where(Company.tenant_id == tenant_id).limit(1))).scalar_one_or_none() or tenant_id
                ord_gps = (
                    await db.execute(
                        select(SalesOrder)
                        .where(
                            SalesOrder.company_id == comp_id_g,
                            SalesOrder.canal_origen == "whatsapp",
                            SalesOrder.entregado_at.is_(None),
                            SalesOrder.estado != "cancelado",
                            SalesOrder.observaciones.ilike(f"%{tail_p}%"),
                        )
                        .order_by(SalesOrder.created_at.desc())
                        .limit(1)
                    )
                ).scalar_one_or_none()
            if ord_gps:
                lat_p, lng_p = loc_obj_post.get("latitude"), loc_obj_post.get("longitude")
                extra_p = " ".join(x for x in [loc_obj_post.get("name"), loc_obj_post.get("address")] if x).strip()
                maps_p = f"https://maps.google.com/?q={lat_p},{lng_p}"
                prev_dir = (ord_gps.direccion_entrega or "").strip()
                if prev_dir and "maps.google.com" not in prev_dir.lower():
                    ord_gps.direccion_entrega = f"{maps_p} ({prev_dir})"
                else:
                    ord_gps.direccion_entrega = f"{maps_p}" + (f" ({extra_p})" if extra_p else "")
                ord_gps.modalidad_entrega = "delivery"
                sess["awaiting_post_paid_gps_order_id"] = None
                conv.session_data = sess
                flag_modified(conv, "session_data")
                ack_gps = (
                    f"📍 *Localização GPS vinculada ao pedido {ord_gps.numero}!*\n\n"
                    f"Nosso entregador já recebeu seu ponto exato no mapa: {maps_p} 🛵"
                    if is_pt
                    else f"📍 *¡Ubicación GPS vinculada a tu pedido {ord_gps.numero}!*\n\n"
                    f"Nuestro equipo de Delivery ya tiene tu punto exacto en el mapa: {maps_p} 🛵"
                )
                await _send_and_record(ack_gps)
                try:
                    await notify_supervision_new_order(
                        order_numero=ord_gps.numero,
                        customer_name=push_name or clean_phone,
                        customer_phone=clean_phone,
                        total_pyg=int(round(float(ord_gps.total or 0))),
                        items_summary=f"📍 GPS actualizado: {ord_gps.direccion_entrega}",
                        alert_phones_raw=meta_cfg.get("order_alert_phones"),
                        payment_label="📍 UBICACIÓN GPS RECIBIDA PARA DELIVERY",
                    )
                except Exception:
                    pass
                return

    # 1.a Carrito recibido desde el Catálogo Oficial de WhatsApp (type == 'order') -> Resolver Retiro vs Delivery ANTES del pago
    if m.get("message_type") == "order" and m.get("order_items"):
        from api.src.whatsapp.catalog_commerce import (
            compute_whatsapp_delivery_fee,
            resolve_catalog_order_items_to_quick_cart,
        )

        comp_id = (await db.execute(select(Company.id).where(Company.tenant_id == tenant_id).limit(1))).scalar_one_or_none() or tenant_id
        q_cart = await resolve_catalog_order_items_to_quick_cart(
            db=db,
            company_id=comp_id,
            clean_phone=clean_phone,
            order_items=m.get("order_items") or [],
        )
        sess["wa_quick_cart"] = q_cart
        sess["checkout_step"] = None
        conv.session_data = sess
        flag_modified(conv, "session_data")

        tot_cat = sum(int(x.get("quantity") or 1) * int(x.get("item_price") or 0) for x in q_cart)
        lines_cat = [
            f"• {int(x.get('quantity') or 1)}× *{x.get('nombre')}* — {_fmt_pyg_wa(int(x.get('quantity') or 1) * int(x.get('item_price') or 0))}"
            for x in q_cart[:15]
        ]
        d_rule = compute_whatsapp_delivery_fee(meta_cfg, tot_cat)
        if is_pt:
            deliv_note = (
                "🎉 *Delivery: GRÁTIS ativo!*"
                if d_rule["is_free"]
                else f"🛵 *Taxa de Delivery:* {_fmt_pyg_wa(d_rule['applied_fee'])}"
                + (f" _(Grátis acima de {_fmt_pyg_wa(d_rule['free_min'])})_" if d_rule["free_min"] > 0 else "")
            )
            cat_prompt = (
                f"🛒 *Recebemos seu carrinho no Extra Supermercado!*\n\n"
                + "\n".join(lines_cat)
                + f"\n\n💰 *Subtotal em produtos:* *{_fmt_pyg_wa(tot_cat)}*\n"
                f"{deliv_note}\n\n"
                f"Como você prefere receber seu pedido antes de gerar o pagamento? 👇"
            )
            cat_btns = [
                {"id": "btn_fulfill_pickup", "title": "🏬 Vou retirar"},
                {"id": "btn_fulfill_delivery", "title": "🛵 Entrega Delivery"},
                {"id": "btn_search_add", "title": "➕ Somar produto"},
            ]
        else:
            deliv_note = (
                "🎉 *Envío Delivery: ¡GRATIS activo!*"
                if d_rule["is_free"]
                else f"🛵 *Costo de Delivery:* {_fmt_pyg_wa(d_rule['applied_fee'])}"
                + (f" _(Gratis en compras desde {_fmt_pyg_wa(d_rule['free_min'])})_" if d_rule["free_min"] > 0 else "")
            )
            cat_prompt = (
                f"🛒 *¡Recibimos tu carrito en Extra Supermercado!*\n\n"
                + "\n".join(lines_cat)
                + f"\n\n💰 *Subtotal en productos:* *{_fmt_pyg_wa(tot_cat)}*\n"
                f"{deliv_note}\n\n"
                f"¿Cómo preferís recibir tu pedido antes de pasar al pago? 👇"
            )
            cat_btns = [
                {"id": "btn_fulfill_pickup", "title": "🏬 Paso a retirar"},
                {"id": "btn_fulfill_delivery", "title": "🛵 Envío Delivery"},
                {"id": "btn_search_add", "title": "➕ Sumar producto"},
            ]
        await _send_and_record(cat_prompt, buttons=cat_btns)
        return

    # 1.a.2 Procesar pago de carrito WhatsApp (Bancard QR / PlugPay PIX / Efectivo al retirar)
    async def _handle_order_payment(method: str, cpf_override: str | None = None):
        from api.src.whatsapp.catalog_commerce import generate_payment_qr_for_order

        p_oid = sess.get("pending_order_id")
        p_num = sess.get("pending_order_numero")
        p_tot = int(sess.get("pending_order_total") or 0)
        if not p_oid or not p_num or p_tot <= 0:
            await _send_and_record(
                "No encontramos un pedido pendiente en este chat. Tocá el catálogo para armar tu carrito 🛒"
                if not is_pt
                else "Não encontramos um pedido pendente neste chat. Toque no catálogo para montar seu carrinho 🛒"
            )
            return
        comp_id = (await db.execute(select(Company.id).where(Company.tenant_id == tenant_id).limit(1))).scalar_one_or_none() or tenant_id
        pay_res = await generate_payment_qr_for_order(
            db=db,
            company_id=comp_id,
            order_id=str(p_oid),
            order_numero=str(p_num),
            total_pyg=p_tot,
            method=method,
            customer_doc=cpf_override or sess.get("pending_order_doc"),
            is_pt=is_pt,
        )
        if pay_res.get("needs_cpf"):
            sess["awaiting_pix_cpf"] = True
            conv.session_data = sess
            flag_modified(conv, "session_data")
            await _send_and_record(
                "🇧🇷 Para gerar seu *PIX PlugPay*, por favor informe seu *CPF* (apenas os 11 números):"
                if is_pt
                else "🇧🇷 Para generar tu *PIX PlugPay*, escribí tu número de *CPF* (11 dígitos):"
            )
            return
        if not pay_res.get("success"):
            await _send_and_record(
                f"⚠️ No pudimos generar el QR en este momento ({pay_res.get('detail') or 'pasarela temporalmente no disponible'}). Podés elegir *Pagar al retirar* o hablar con un asesor."
                if not is_pt
                else f"⚠️ Não conseguimos gerar o QR agora ({pay_res.get('detail') or 'sistema indisponível'}). Você pode escolher *Pagar na retirada* ou falar com um atendente.",
                buttons=[
                    {"id": "btn_pay_cash_pickup", "title": "💵 Pagar na retirada" if is_pt else "💵 Pagar al retirar"},
                    {"id": "btn_human", "title": "👤 Falar c/ humano" if is_pt else "👤 Hablar c/ asesor"},
                ],
            )
            return

        sess["pending_order_confirmed"] = True
        sess["awaiting_pix_cpf"] = False
        if pay_res.get("gateway"):
            sess["pending_payment_gateway"] = pay_res["gateway"]
            sess["pending_payment_ref"] = pay_res.get("reference")
        conv.session_data = sess
        flag_modified(conv, "session_data")

        media_id = None
        if pay_res.get("png_bytes"):
            up = await meta_cloud_client.upload_media(
                pay_res["png_bytes"],
                mime_type="image/png",
                filename=f"pago_{p_num}.png",
                cfg_override=meta_cfg,
            )
            media_id = up.get("media_id") if up.get("success") else None

        if method == "bancard_qr":
            post_pay_btns = (
                [
                    {"id": "btn_verify_payment", "title": "✅ Já paguei"},
                    {"id": "btn_pay_plugpay_pix", "title": "🇧🇷 Trocar p/ PIX"},
                    {"id": "btn_pay_cash_pickup", "title": "💵 Pagar na retirada"},
                ]
                if is_pt
                else [
                    {"id": "btn_verify_payment", "title": "✅ Ya pagué"},
                    {"id": "btn_pay_plugpay_pix", "title": "🇧🇷 Cambiar a PIX"},
                    {"id": "btn_pay_cash_pickup", "title": "💵 Pagar al retirar"},
                ]
            )
        elif method == "plugpay_pix":
            post_pay_btns = (
                [
                    {"id": "btn_verify_payment", "title": "✅ Já paguei"},
                    {"id": "btn_pay_bancard_qr", "title": "🇵🇾 Bancard QR"},
                    {"id": "btn_pay_cash_pickup", "title": "💵 Pagar na retirada"},
                ]
                if is_pt
                else [
                    {"id": "btn_verify_payment", "title": "✅ Ya pagué"},
                    {"id": "btn_pay_bancard_qr", "title": "🇵🇾 Bancard QR"},
                    {"id": "btn_pay_cash_pickup", "title": "💵 Pagar al retirar"},
                ]
            )
        else:
            post_pay_btns = [{"id": "btn_human", "title": "👤 Falar c/ humano" if is_pt else "👤 Hablar c/ asesor"}]

        await _send_and_record(
            pay_res["caption"],
            buttons=post_pay_btns,
            header_image_media_id=media_id,
        )
        if pay_res.get("pix_emv"):
            await _send_and_record(str(pay_res["pix_emv"]))
        try:
            from api.src.whatsapp.catalog_commerce import notify_supervision_new_order
            pay_labels = {
                "bancard_qr": "Bancard QR generado",
                "plugpay_pix": "PlugPay PIX generado",
                "efectivo_retiro": "Confirmado · Pago al retirar / contra entrega",
            }
            await notify_supervision_new_order(
                order_numero=str(p_num),
                customer_name=str(sess.get("pending_order_customer_name") or push_name or clean_phone),
                customer_phone=clean_phone,
                total_pyg=p_tot,
                items_summary=str(sess.get("pending_order_items_summary") or "(ver detalle en /sales-orders)"),
                alert_phones_raw=meta_cfg.get("order_alert_phones"),
                payment_label=pay_labels.get(method, method),
            )
        except Exception:
            pass

    if btn_id == "btn_verify_payment" or (
        not btn_id
        and sess.get("pending_payment_ref")
        and re.match(r"^\s*(ya pagu[eé]|j[aá] paguei|pagado|pago realizado|transferido)\s*[!.]*\s*$", low)
    ):
        from api.src.db import async_session_factory
        from api.src.sales_orders.models import SalesOrder
        from api.src.whatsapp.catalog_commerce import notify_supervision_new_order

        gw = sess.get("pending_payment_gateway")
        ref = sess.get("pending_payment_ref")
        p_num = sess.get("pending_order_numero") or ""
        p_oid = sess.get("pending_order_id")
        p_tot = int(sess.get("pending_order_total") or 0)
        comp_id = (await db.execute(select(Company.id).where(Company.tenant_id == tenant_id).limit(1))).scalar_one_or_none() or tenant_id
        is_paid = False
        paid_ticket = None
        if gw == "bancard_qr" and ref:
            from api.src.bancard_qr import service as bancard_qr_service
            async with async_session_factory() as chk_db:
                tx = await bancard_qr_service.get_by_hook_alias(chk_db, str(comp_id), str(ref))
                is_paid = bool(tx and tx.status == "confirmed")
                if tx and tx.ticket_number:
                    paid_ticket = str(tx.ticket_number)
        elif gw == "plugpay_pix" and ref:
            from api.src.plugpay import service as plugpay_service
            try:
                async with async_session_factory() as chk_db:
                    st_pix = await plugpay_service.get_pix_status(chk_db, str(comp_id), str(ref))
                    code_p = st_pix.get("status") if isinstance(st_pix, dict) else None
                    if code_p is None and isinstance(st_pix, dict):
                        code_p = st_pix.get("Status")
                    is_paid = code_p == 1 or str(code_p).lower() in ("1", "approved", "paid", "confirmed")
            except Exception as chk_err:
                logger.warning(f"Error consultando estado PIX {ref}: {chk_err}")

        if is_paid:
            ord_obj = None
            already_notified = False
            if p_oid:
                ord_obj = await db.get(SalesOrder, UUID(str(p_oid)))
                if ord_obj:
                    already_notified = (
                        ord_obj.payment_status == "pagado"
                        and str(sess.get("last_paid_notified_order_id") or "") == str(ord_obj.id)
                    )
                    ord_obj.estado = "aprobado" if ord_obj.estado in ("borrador", "pendiente_aprobacion") else ord_obj.estado
                    ord_obj.payment_status = "pagado"
                    ord_obj.payment_method = str(gw or "")
                    ord_obj.payment_ref = str(ref or "")
                    if paid_ticket:
                        ord_obj.payment_ticket = paid_ticket
                    if f"ref={ref}" not in (ord_obj.observaciones or ""):
                        ord_obj.observaciones = f"{ord_obj.observaciones or ''}\n[✅ PAGO {gw} ACREDITADO ref={ref}]".strip()
            sess["pending_payment_ref"] = None
            if ord_obj:
                sess["last_paid_notified_order_id"] = str(ord_obj.id)
            needs_post_gps = bool(
                not already_notified
                and ord_obj
                and ord_obj.modalidad_entrega == "delivery"
                and "maps.google.com" not in str(ord_obj.direccion_entrega or "").lower()
            )
            if needs_post_gps and ord_obj:
                sess["awaiting_post_paid_gps_order_id"] = str(ord_obj.id)
            conv.session_data = sess
            flag_modified(conv, "session_data")

            if already_notified:
                ack_dup = (
                    f"✅ Seu pagamento do pedido *{p_num}* já está confirmado e nossa equipe já está separando seus produtos! 🛒"
                    if is_pt
                    else f"✅ Tu pago del pedido *{p_num}* ya está acreditado y nuestro equipo ya está preparando tu bolsa 🛒"
                )
                await _send_and_record(ack_dup)
                return

            ok_txt = (
                f"✅ *Pagamento confirmado — Pedido {p_num}!*\n\n"
                f"Recebemos seu pagamento de *{_fmt_pyg_wa(p_tot)}* com sucesso. Nossa equipe já está preparando seu pedido no *Extra Supermercado Mayorista*! 🛒"
                if is_pt
                else f"✅ *¡Pago acreditado — Pedido {p_num}!*\n\n"
                f"Recibimos tu pago de *{_fmt_pyg_wa(p_tot)}* con éxito. Nuestro equipo ya está preparando tu pedido en *Extra Supermercado Mayorista* 🛒"
            )
            await _send_and_record(ok_txt, buttons=[{"id": "btn_human", "title": "👤 Falar c/ humano" if is_pt else "👤 Hablar c/ asesor"}])
            if needs_post_gps and ord_obj:
                gps_txt = (
                    f"📍 *Localização GPS para seu Delivery ({ord_obj.numero})*\n\n"
                    f"Toque em *Enviar localização* abaixo para que nosso entregador chegue direto no seu endereço:"
                    if is_pt
                    else f"📍 *Ubicación GPS para tu Delivery ({ord_obj.numero})*\n\n"
                    f"Tocá *Enviar ubicación* abajo para compartirnos tu punto exacto en el mapa y que nuestro repartidor llegue directo:"
                )
                gps_res = await meta_cloud_client.send_location_request(
                    phone=clean_phone,
                    body_text=gps_txt,
                    cfg_override=meta_cfg,
                )
                if gps_res.get("success"):
                    db.add(
                        WhatsAppMessage(
                            tenant_id=tenant_id,
                            conversation_id=conv.id,
                            direction=MessageDirection.outbound,
                            content=gps_txt,
                            message_id=gps_res.get("message_id"),
                            status=MessageStatus.sent,
                            sender_type="bot",
                            sender_name="ExtraBot Oficial",
                        )
                    )
            try:
                await notify_supervision_new_order(
                    order_numero=str(p_num),
                    customer_name=str(sess.get("pending_order_customer_name") or push_name or clean_phone),
                    customer_phone=clean_phone,
                    total_pyg=p_tot,
                    items_summary=str(sess.get("pending_order_items_summary") or ""),
                    alert_phones_raw=meta_cfg.get("order_alert_phones"),
                    payment_label=f"✅ PAGO ACREDITADO ({gw} · {ref})",
                )
            except Exception:
                pass
            return

        wait_txt = (
            f"⏳ *Ainda aguardando confirmação bancária do pedido {p_num}*\n\n"
            f"Assim que finalizar o pagamento no seu app bancário, aguarde alguns segundos e toque novamente em *✅ Já paguei* abaixo:"
            if is_pt
            else f"⏳ *Todavía aguardando acreditación bancaria del pedido {p_num}*\n\n"
            f"Apenas completes la transferencia en tu app bancaria, aguardá unos segundos y volvé a tocar *✅ Ya pagué* abajo:"
        )
        retry_btns = [
            {"id": "btn_verify_payment", "title": "✅ Já paguei" if is_pt else "✅ Ya pagué"},
            {"id": "btn_pay_cash_pickup", "title": "💵 Pagar na retirada" if is_pt else "💵 Pagar al retirar"},
            {"id": "btn_human", "title": "👤 Falar c/ humano" if is_pt else "👤 Hablar c/ asesor"},
        ]
        await _send_and_record(wait_txt, buttons=retry_btns)
        return

    if btn_id == "btn_pay_bancard_qr":
        await _handle_order_payment("bancard_qr")
        return
    if btn_id == "btn_pay_plugpay_pix":
        await _handle_order_payment("plugpay_pix")
        return
    if btn_id == "btn_pay_cash_pickup":
        await _handle_order_payment("efectivo_retiro")
        return
    if sess.get("awaiting_pix_cpf"):
        cpf_digits = re.sub(r"\D", "", msg_txt)
        if len(cpf_digits) >= 11:
            await _handle_order_payment("plugpay_pix", cpf_override=cpf_digits[:11])
            return

    # ── 1.a.2-bis CARRITO CONVERSACIONAL DE OFERTAS ("TE EXTRAÑAMOS" / BUSCADOR) ──
    def _add_to_quick_cart(item_dict: dict, qty_add: int) -> list[dict]:
        cart = list(sess.get("wa_quick_cart") or [])
        pid = str(item_dict.get("product_id") or "")
        merged = False
        for c_it in cart:
            if str(c_it.get("product_id") or "") == pid and pid:
                c_it["quantity"] = int(c_it.get("quantity") or 1) + qty_add
                merged = True
                break
        if not merged:
            cart.append({
                "product_id": pid,
                "product_retailer_id": str(item_dict.get("sku") or pid),
                "nombre": str(item_dict.get("nombre") or "Producto"),
                "item_price": int(item_dict.get("unit_price") or 0),
                "quantity": qty_add,
            })
        sess["wa_quick_cart"] = cart
        return cart

    async def _send_quick_cart_summary():
        cart = list(sess.get("wa_quick_cart") or [])
        if not cart:
            return
        lines = []
        tot = 0
        for c_it in cart:
            q = int(c_it.get("quantity") or 1)
            up = int(c_it.get("item_price") or 0)
            sub = q * up
            tot += sub
            lines.append(f"• {q}× *{c_it.get('nombre')}* — {_fmt_pyg_wa(sub)}")
        sess["checkout_step"] = None
        sess["pending_qty_item"] = None
        sess["adding_to_cart_search"] = False
        conv.session_data = sess
        flag_modified(conv, "session_data")
        if is_pt:
            txt = (
                f"🛍️ *Seu carrinho no Extra Supermercado:*\n\n"
                + "\n".join(lines)
                + f"\n\n💰 *Subtotal:* *{_fmt_pyg_wa(tot)}*\n"
                f"Deseja fechar o pedido ou somar mais algum item? 👇"
            )
            btns = [
                {"id": "btn_checkout_next", "title": "✅ Fechar pedido"},
                {"id": "btn_search_add", "title": "➕ Somar produto"},
                {"id": "btn_cart_clear", "title": "🗑️ Limpar carrinho"},
            ]
        else:
            txt = (
                f"🛍️ *Tu carrito en Extra Supermercado:*\n\n"
                + "\n".join(lines)
                + f"\n\n💰 *Subtotal:* *{_fmt_pyg_wa(tot)}*\n"
                f"¿Querés confirmar el pedido o sumar otro producto? 👇"
            )
            btns = [
                {"id": "btn_checkout_next", "title": "✅ Confirmar pedido"},
                {"id": "btn_search_add", "title": "➕ Sumar producto"},
                {"id": "btn_cart_clear", "title": "🗑️ Vaciar carrito"},
            ]
        await _send_and_record(txt, buttons=btns)

    async def _prompt_qty_for_item(item_dict: dict):
        sess["pending_qty_item"] = item_dict
        sess["checkout_step"] = "awaiting_qty"
        sess["awaiting_price_query"] = False
        conv.session_data = sess
        flag_modified(conv, "session_data")
        nm = item_dict.get("nombre") or "Producto"
        up = _fmt_pyg_wa(item_dict.get("unit_price") or 0)
        if is_pt:
            q_txt = (
                f"🛒 *Quantas unidades você deseja pedir?*\n\n"
                f"🎁 *{nm}*\n"
                f"💰 Preço: *{up}* un.\n\n"
                f"_Toque abaixo ou digite a quantidade em número (ex.: 6):_"
            )
            q_btns = [
                {"id": "btn_qty_1", "title": "1 unidade"},
                {"id": "btn_qty_2", "title": "2 unidades"},
                {"id": "btn_qty_3", "title": "3 unidades"},
            ]
        else:
            q_txt = (
                f"🛒 *¿Cuántas unidades querés pedir?*\n\n"
                f"🎁 *{nm}*\n"
                f"💰 Precio: *{up}* c/u\n\n"
                f"_Tocá una opción abajo o escribí la cantidad en número (ej.: 6):_"
            )
            q_btns = [
                {"id": "btn_qty_1", "title": "1 unidad"},
                {"id": "btn_qty_2", "title": "2 unidades"},
                {"id": "btn_qty_3", "title": "3 unidades"},
            ]
        await _send_and_record(q_txt, buttons=q_btns)

    async def _finalize_quick_cart_order(fulfillment_mode: str, delivery_info: str | None = None):
        from api.src.whatsapp.catalog_commerce import (
            create_sales_order_from_whatsapp_cart,
            notify_supervision_new_order,
        )

        cart = list(sess.get("wa_quick_cart") or [])
        if not cart:
            return
        comp_id = (await db.execute(select(Company.id).where(Company.tenant_id == tenant_id).limit(1))).scalar_one_or_none() or tenant_id
        ord_res = await create_sales_order_from_whatsapp_cart(
            db=db,
            tenant_id=tenant_id,
            company_id=comp_id,
            clean_phone=clean_phone,
            push_name=push_name,
            order_items=cart,
            fulfillment_mode=fulfillment_mode,
            delivery_info=delivery_info,
            meta_cfg=meta_cfg,
        )
        sess["wa_quick_cart"] = []
        sess["checkout_step"] = None
        sess["pending_qty_item"] = None
        sess["adding_to_cart_search"] = False
        sess["pending_order_id"] = ord_res["order_id"]
        sess["pending_order_numero"] = ord_res["numero"]
        sess["pending_order_total"] = ord_res["total"]
        sess["pending_order_doc"] = ord_res["customer_doc"]
        sess["pending_order_items_summary"] = ord_res["items_summary"]
        sess["pending_order_customer_name"] = ord_res["customer_name"]
        sess["pending_order_created_at"] = datetime.now(timezone.utc).isoformat()
        sess["pending_order_confirmed"] = False
        sess["pending_order_reminded"] = False
        sess["awaiting_pix_cpf"] = False
        conv.session_data = sess
        flag_modified(conv, "session_data")

        has_weighables = bool(ord_res.get("has_weighables"))
        fulfill_lbl = (
            f"🛵 Delivery ({delivery_info})"
            if fulfillment_mode == "delivery"
            else "🏬 Retiro en Tienda"
        )
        try:
            await notify_supervision_new_order(
                order_numero=ord_res["numero"],
                customer_name=ord_res["customer_name"],
                customer_phone=clean_phone,
                total_pyg=ord_res["total"],
                items_summary=ord_res["items_summary"],
                alert_phones_raw=meta_cfg.get("order_alert_phones"),
                payment_label=(
                    "⚖️ INCLUYE PESABLES — Pesar en balanza, ajustar kg en /sales-orders y enviar QR exacto"
                    if has_weighables
                    else "Recién ingresado (eligiendo medio de pago)"
                ),
                fulfillment_label=fulfill_lbl,
            )
        except Exception as alert_err:
            logger.warning(f"Alerta supervisión falló: {alert_err}")

        cash_title = (
            ("💵 Pagar na entrega" if fulfillment_mode == "delivery" else "💵 Pagar na retirada")
            if is_pt
            else ("💵 Pagar en entrega" if fulfillment_mode == "delivery" else "💵 Pagar al retirar")
        )
        mode_line = (
            (f"🛵 *Entrega:* Delivery ({delivery_info})" if fulfillment_mode == "delivery" else "🏬 *Modalidade:* Retirada na loja")
            if is_pt
            else (f"🛵 *Entrega:* Delivery ({delivery_info})" if fulfillment_mode == "delivery" else "🏬 *Modalidad:* Paso a retirar por tienda")
        )
        if has_weighables:
            if is_pt:
                ord_txt = (
                    f"🛒 *Pedido {ord_res['numero']} registrado!*\n"
                    f"{mode_line}\n\n"
                    f"{ord_res['items_summary']}\n\n"
                    f"💰 *Total estimado:* *{_fmt_pyg_wa(ord_res['total'])}*\n\n"
                    f"⚖️ _Seu pedido inclui itens pesáveis (padaria, açougue ou hortifrúti). Nossa equipe vai pesar na balança agora mesmo e enviar por aqui o total exato + seu PIX ou Bancard QR para pagar sem diferenças!_"
                )
                pay_btns = [
                    {"id": "btn_pay_cash_pickup", "title": "✅ Confirmar pedido"},
                    {"id": "btn_human", "title": "👤 Falar c/ atendente"},
                ]
            else:
                ord_txt = (
                    f"🛒 *¡Pedido {ord_res['numero']} registrado!*\n"
                    f"{mode_line}\n\n"
                    f"{ord_res['items_summary']}\n\n"
                    f"💰 *Total estimado:* *{_fmt_pyg_wa(ord_res['total'])}*\n\n"
                    f"⚖️ _Tu pedido incluye productos pesables (panadería, carnicería o verdulería). Nuestro equipo los va a pesar en balanza ahora mismo y te enviamos por acá el total exacto + tu Bancard QR / PIX para pagar sin diferencias._"
                )
                pay_btns = [
                    {"id": "btn_pay_cash_pickup", "title": "✅ Confirmar pedido"},
                    {"id": "btn_human", "title": "👤 Hablar c/ asesor"},
                ]
        elif is_pt:
            ord_txt = (
                f"🛒 *Pedido {ord_res['numero']} registrado!*\n"
                f"{mode_line}\n\n"
                f"{ord_res['items_summary']}\n\n"
                f"💰 *Total:* *{_fmt_pyg_wa(ord_res['total'])}*\n\n"
                f"Como você prefere pagar agora? 👇"
            )
            pay_btns = [
                {"id": "btn_pay_plugpay_pix", "title": "🇧🇷 Pagar PIX"},
                {"id": "btn_pay_bancard_qr", "title": "🇵🇾 Bancard QR"},
                {"id": "btn_pay_cash_pickup", "title": cash_title},
            ]
        else:
            ord_txt = (
                f"🛒 *¡Pedido {ord_res['numero']} registrado!*\n"
                f"{mode_line}\n\n"
                f"{ord_res['items_summary']}\n\n"
                f"💰 *Total:* *{_fmt_pyg_wa(ord_res['total'])}*\n\n"
                f"¿Cómo preferís pagar para empezar a prepararlo? 👇"
            )
            pay_btns = [
                {"id": "btn_pay_bancard_qr", "title": "🇵🇾 Bancard QR"},
                {"id": "btn_pay_plugpay_pix", "title": "🇧🇷 Pagar PIX"},
                {"id": "btn_pay_cash_pickup", "title": cash_title},
            ]
        await _send_and_record(ord_txt, buttons=pay_btns)

    # Resolver contexto de mensaje citado (swipe-to-reply en WhatsApp) si el cliente respondió a una burbuja específica
    reply_to_txt = str(m.get("reply_to_content") or "").strip() or None
    if reply_to_txt and not btn_id:
        from api.src.customers.models import Customer
        from api.src.whatsapp.ai_agent import extract_products_from_quoted_text

        comp_id_q = (await db.execute(select(Company.id).where(Company.tenant_id == tenant_id).limit(1))).scalar_one_or_none() or tenant_id
        tail_q = clean_phone[-8:] if len(clean_phone) >= 8 else clean_phone
        cust_q = (
            await db.execute(
                select(Customer)
                .where(Customer.company_id == comp_id_q, Customer.activo.is_(True), Customer.telefono.ilike(f"%{tail_q}%"))
                .limit(1)
            )
        ).scalar_one_or_none() if tail_q else None
        quoted_items = await extract_products_from_quoted_text(
            db, comp_id_q, reply_to_txt, customer_id=cust_q.id if cust_q else None
        )
        if quoted_items:
            sess["last_shown_items"] = quoted_items
            # Si citó una burbuja con 1 producto y escribió cantidad directa ("dame 2", "quiero 3", "2 unidades", "4")
            m_q_reply = re.match(
                r"^\s*(?:quiero|quero|dame|agregame|sumame|poneme|llevo)?\s*(\d{1,3})\s*(?:u|un|unid|unidades|de este|de esto|disso)?\s*[!.]*\s*$",
                low,
            )
            if len(quoted_items) == 1 and m_q_reply:
                q_direct = max(1, min(200, int(m_q_reply.group(1))))
                _add_to_quick_cart(quoted_items[0], q_direct)
                await _send_quick_cart_summary()
                return

    # Paso Delivery: recepción de ubicación GPS nativa o dirección escrita
    if sess.get("checkout_step") == "awaiting_delivery_location" and not btn_id:
        if low in ("cancelar", "volver", "atras", "atrás"):
            sess["checkout_step"] = None
            await _send_quick_cart_summary()
            return
        loc_obj = m.get("location") if isinstance(m.get("location"), dict) else None
        if m.get("message_type") == "location" and loc_obj and loc_obj.get("latitude") is not None:
            lat, lng = loc_obj.get("latitude"), loc_obj.get("longitude")
            extra_addr = " ".join(x for x in [loc_obj.get("name"), loc_obj.get("address")] if x).strip()
            maps_url = f"https://maps.google.com/?q={lat},{lng}"
            loc_str = f"{maps_url}" + (f" ({extra_addr})" if extra_addr else "")
            await _finalize_quick_cart_order("delivery", loc_str)
            return
        if len(msg_txt) >= 5 and not msg_txt.startswith("[") and low not in ("menu", "menú", "bot", "inicio", "início"):
            await _finalize_quick_cart_order("delivery", msg_txt[:220])
            return

    if btn_id == "btn_fulfill_pickup":
        if sess.get("wa_quick_cart"):
            await _finalize_quick_cart_order("retiro_tienda", None)
            return

    if btn_id == "btn_fulfill_delivery":
        if sess.get("wa_quick_cart"):
            from api.src.whatsapp.catalog_commerce import compute_whatsapp_delivery_fee

            cart_now = list(sess.get("wa_quick_cart") or [])
            sub_now = sum(int(x.get("quantity") or 1) * int(x.get("item_price") or 0) for x in cart_now)
            d_rule = compute_whatsapp_delivery_fee(meta_cfg, sub_now)
            fee_now = int(d_rule["applied_fee"])
            tot_with_deliv = sub_now + fee_now

            sess["checkout_step"] = "awaiting_delivery_location"
            conv.session_data = sess
            flag_modified(conv, "session_data")
            if is_pt:
                fee_info = (
                    f"🎉 *Taxa de Delivery: GRÁTIS!*\n💰 Total a pagar: *{_fmt_pyg_wa(tot_with_deliv)}*"
                    if d_rule["is_free"]
                    else f"🛵 Taxa de Delivery: *{_fmt_pyg_wa(fee_now)}*\n💰 Total com entrega: *{_fmt_pyg_wa(tot_with_deliv)}*"
                )
                loc_prompt = (
                    f"📍 *Onde entregamos seu pedido?*\n"
                    f"{fee_info}\n\n"
                    f"Toque em *Enviar localização* abaixo para mandar seu GPS exato, ou digite seu endereço com referência:"
                )
            else:
                fee_info = (
                    f"🎉 *Envío Delivery: ¡GRATIS!*\n💰 Total a pagar: *{_fmt_pyg_wa(tot_with_deliv)}*"
                    if d_rule["is_free"]
                    else f"🛵 Costo de Delivery: *{_fmt_pyg_wa(fee_now)}*\n💰 Total con envío (incluido en tu factura): *{_fmt_pyg_wa(tot_with_deliv)}*"
                )
                loc_prompt = (
                    f"📍 *¿Dónde te enviamos tu pedido?*\n"
                    f"{fee_info}\n\n"
                    f"Tocá *Enviar ubicación* abajo para mandarnos tu GPS exacto, o escribí tu dirección y referencia:"
                )
            loc_res = await meta_cloud_client.send_location_request(
                phone=clean_phone,
                body_text=loc_prompt,
                cfg_override=meta_cfg,
            )
            if loc_res.get("success"):
                db.add(
                    WhatsAppMessage(
                        tenant_id=tenant_id,
                        conversation_id=conv.id,
                        direction=MessageDirection.outbound,
                        content=loc_prompt,
                        message_id=loc_res.get("message_id"),
                        status=MessageStatus.sent,
                        sender_type="bot",
                        sender_name="ExtraBot Oficial",
                    )
                )
            else:
                await _send_and_record(loc_prompt)
            return

    if btn_id == "btn_checkout_next":
        cart = list(sess.get("wa_quick_cart") or [])
        if cart:
            from api.src.whatsapp.catalog_commerce import compute_whatsapp_delivery_fee

            tot = sum(int(x.get("quantity") or 1) * int(x.get("item_price") or 0) for x in cart)
            d_rule = compute_whatsapp_delivery_fee(meta_cfg, tot)
            if is_pt:
                deliv_line = (
                    "🎉 *Delivery: GRÁTIS ativo!*"
                    if d_rule["is_free"]
                    else f"🛵 *Taxa de Delivery:* {_fmt_pyg_wa(d_rule['applied_fee'])}"
                    + (f" _(Grátis acima de {_fmt_pyg_wa(d_rule['free_min'])})_" if d_rule["free_min"] > 0 else "")
                )
                f_txt = (
                    f"🚚 *Como você prefere receber seu pedido?*\n"
                    f"💰 Subtotal em produtos: *{_fmt_pyg_wa(tot)}*\n"
                    f"{deliv_line}"
                )
                f_btns = [
                    {"id": "btn_fulfill_pickup", "title": "🏬 Vou retirar"},
                    {"id": "btn_fulfill_delivery", "title": "🛵 Entrega Delivery"},
                    {"id": "btn_search_add", "title": "➕ Somar produto"},
                ]
            else:
                deliv_line = (
                    "🎉 *Envío Delivery: ¡GRATIS activo!*"
                    if d_rule["is_free"]
                    else f"🛵 *Costo de Delivery:* {_fmt_pyg_wa(d_rule['applied_fee'])}"
                    + (f" _(Gratis en compras desde {_fmt_pyg_wa(d_rule['free_min'])})_" if d_rule["free_min"] > 0 else "")
                )
                f_txt = (
                    f"🚚 *¿Cómo preferís recibir tu pedido?*\n"
                    f"💰 Subtotal en productos: *{_fmt_pyg_wa(tot)}*\n"
                    f"{deliv_line}"
                )
                f_btns = [
                    {"id": "btn_fulfill_pickup", "title": "🏬 Paso a retirar"},
                    {"id": "btn_fulfill_delivery", "title": "🛵 Envío Delivery"},
                    {"id": "btn_search_add", "title": "➕ Sumar producto"},
                ]
            await _send_and_record(f_txt, buttons=f_btns)
            return

    if btn_id == "btn_cart_clear":
        sess["wa_quick_cart"] = []
        sess["checkout_step"] = None
        sess["pending_qty_item"] = None
        sess["adding_to_cart_search"] = False
        conv.session_data = sess
        flag_modified(conv, "session_data")
        await _send_and_record(
            "🗑️ Carrinho esvaziado. Como podemos ajudar?" if is_pt else "🗑️ Carrito vaciado. ¿Cómo querés continuar?",
            buttons=menu_buttons,
        )
        return

    if btn_id == "btn_search_add":
        sess["adding_to_cart_search"] = True
        sess["checkout_step"] = None
        sess["awaiting_price_query"] = True
        conv.session_data = sess
        flag_modified(conv, "session_data")
        await _send_and_record(
            "🔎 Digite o *nome do produto* que deseja somar ao carrinho (ex.: _leite, pão, cerveja, arroz_):"
            if is_pt
            else "🔎 Escribí el *nombre del producto* que querés sumar a tu carrito (ej.: _leche, pan, cerveza, arroz_):"
        )
        return

    # Respuesta de cantidad (botones 1 / 2 / 3 o número escrito)
    if btn_id in ("btn_qty_1", "btn_qty_2", "btn_qty_3") or (
        sess.get("checkout_step") == "awaiting_qty" and not btn_id
    ):
        pend_it = sess.get("pending_qty_item")
        qty_val = None
        if btn_id == "btn_qty_1":
            qty_val = 1
        elif btn_id == "btn_qty_2":
            qty_val = 2
        elif btn_id == "btn_qty_3":
            qty_val = 3
        else:
            m_q = re.match(r"^\s*(\d{1,3})\s*(u|un|unid|unidades|k|kg)?\s*$", low)
            if m_q:
                qty_val = max(1, min(200, int(m_q.group(1))))
        if pend_it and qty_val:
            _add_to_quick_cart(pend_it, qty_val)
            await _send_quick_cart_summary()
            return

    # Selección sobre lista múltiple de productos ofertados / buscados
    if btn_id in ("btn_add_all_1", "btn_add_all_2") or (
        sess.get("checkout_step") == "awaiting_multi_pick" and not btn_id
    ):
        shown = list(sess.get("last_shown_items") or [])
        if shown:
            if btn_id in ("btn_add_all_1", "btn_add_all_2"):
                q_each = 2 if btn_id == "btn_add_all_2" else 1
                for it in shown:
                    _add_to_quick_cart(it, q_each)
                await _send_quick_cart_summary()
                return
            m_pick = re.match(r"^\s*(\d{1,2})(?:\s*[x*]\s*(\d{1,3}))?\s*$", low)
            if m_pick:
                idx_1 = int(m_pick.group(1))
                if 1 <= idx_1 <= len(shown):
                    chosen_it = shown[idx_1 - 1]
                    if m_pick.group(2):
                        q_direct = max(1, min(200, int(m_pick.group(2))))
                        _add_to_quick_cart(chosen_it, q_direct)
                        await _send_quick_cart_summary()
                    else:
                        await _prompt_qty_for_item(chosen_it)
                    return

    # Botón "🛒 Comprar ahora" o frase natural ("Quiero esto", "Lo quiero", "Quiero comprar", "Quiero este")
    is_buy_phrase = bool(
        re.match(
            r"^\s*(quiero esto|quiero este|quiero esta|quiero eso|lo quiero|la quiero|me interesa|comprar|quiero comprar|comprar ahora|pedir|pedir esto|hacer pedido|agregame esto|agregame este|quero isso|quero esse|quero este|eu quero|quero comprar|comprar agora)\s*[!?.]*\s*$",
            low,
        )
    )
    if btn_id == "btn_buy_offers" or (is_buy_phrase and not btn_id):
        shown = list(sess.get("last_shown_items") or [])
        if not shown:
            _, shown = await _resolve_customer_offer_items(db, tenant_id, clean_phone, push_name, is_pt)
            sess["last_shown_items"] = shown
        if not shown:
            sess["adding_to_cart_search"] = True
            sess["awaiting_price_query"] = True
            conv.session_data = sess
            flag_modified(conv, "session_data")
            await _send_and_record(
                "🔎 Digite o *nome do produto* que deseja comprar (ex.: _cappuccino, picanha, arroz_):"
                if is_pt
                else "🔎 Escribí el *nombre del producto* que querés comprar (ej.: _cappuccino, costilla, arroz_):"
            )
            return
        if len(shown) == 1:
            await _prompt_qty_for_item(shown[0])
            return
        sess["checkout_step"] = "awaiting_multi_pick"
        conv.session_data = sess
        flag_modified(conv, "session_data")
        num_lines = [
            f"*{i + 1}.* {it['nombre']} — *{_fmt_pyg_wa(it['unit_price'])}*"
            for i, it in enumerate(shown[:8])
        ]
        if is_pt:
            mp_txt = (
                "🛒 *Quais itens você deseja colocar no carrinho?*\n\n"
                + "\n".join(num_lines)
                + "\n\n_Toque para incluir todos de uma vez ou digite o *número* do item (ex.: *1*):_"
            )
            mp_btns = [
                {"id": "btn_add_all_1", "title": "✅ 1 de cada item"},
                {"id": "btn_add_all_2", "title": "✅ 2 de cada item"},
                {"id": "btn_search_add", "title": "➕ Somar produto"},
            ]
        else:
            mp_txt = (
                "🛒 *¿Qué productos querés agregar a tu carrito?*\n\n"
                + "\n".join(num_lines)
                + "\n\n_Tocá abajo para pedir todos juntos o escribí el *número* del producto (ej.: *1*):_"
            )
            mp_btns = [
                {"id": "btn_add_all_1", "title": "✅ 1 de cada uno"},
                {"id": "btn_add_all_2", "title": "✅ 2 de cada uno"},
                {"id": "btn_search_add", "title": "➕ Sumar producto"},
            ]
        await _send_and_record(mp_txt, buttons=mp_btns)
        return

    # 1.a.3 Botón / palabra clave "Ver Catálogo" -> envía Catálogo nativo WhatsApp a $0
    if btn_id == "btn_view_catalog" or low in ("catalogo", "catálogo", "ver catalogo", "ver catálogo", "tienda", "loja", "comprar"):
        sess["awaiting_price_query"] = False
        conv.session_data = sess
        flag_modified(conv, "session_data")
        cat_body = (
            "🛍️ *Catálogo Oficial Extra Supermercado Mayorista*\n\n"
            "Tocá *Ver catálogo* abajo para explorar nuestras ofertas vigentes y productos destacados con precios en Guaraníes. Podés armar tu carrito acá mismo y pagar con Bancard QR, PIX o al retirar 🛒"
            if not is_pt
            else "🛍️ *Catálogo Oficial Extra Supermercado Mayorista*\n\n"
            "Toque em *Ver catálogo* abaixo para conferir nossas ofertas vigentes e produtos em destaque. Você pode montar seu carrinho aqui mesmo e pagar com PIX, Bancard QR ou na retirada 🛒"
        )
        cat_res = await meta_cloud_client.send_catalog_message(
            phone=clean_phone,
            body_text=cat_body,
            footer_text="Extra Supermercado · PJC",
            cfg_override=meta_cfg,
        )
        if cat_res.get("success"):
            db.add(
                WhatsAppMessage(
                    tenant_id=tenant_id,
                    conversation_id=conv.id,
                    direction=MessageDirection.outbound,
                    content=f"[Catálogo Oficial enviado] {cat_body}",
                    message_id=cat_res.get("message_id"),
                    status=MessageStatus.sent,
                    sender_type="bot",
                    sender_name="ExtraBot Oficial",
                )
            )
            return
        # Si todavía no se vinculó el catálogo en Commerce Manager, mostrar ofertas vigentes sin error
        offers_txt = await _build_customer_offers_reply(db, tenant_id, clean_phone, push_name, is_pt)
        await _send_and_record(offers_txt)
        return

    # 1.b Respuesta a Formulario Nativo WhatsApp Flow (Opción C automática)
    flow_data = m.get("flow_data") if isinstance(m.get("flow_data"), dict) else None
    if btn_id == "nfm_extraclub_submit" and flow_data:
        sess["awaiting_price_query"] = False
        await _deliver_option_c_card(
            doc_raw=str(flow_data.get("documento") or ""),
            name_in=str(flow_data.get("nombre") or ""),
            city_in=str(flow_data.get("ciudad") or ""),
        )
        return

    # 1.c Botón "Tarjeta Extra Club" o ingreso de documento durante alta rápida
    if btn_id == "btn_extraclub_card" or low in ("tarjeta", "tarjeta extra club", "cartao", "cartão", "cartão extra club", "extra club", "extraclub", "pedir extra club"):
        sess["awaiting_price_query"] = False
        await _deliver_option_c_card()
        return

    if sess.get("awaiting_extraclub_doc"):
        doc_match = re.search(r"\d[\d.\-]{4,14}", msg_txt)
        if doc_match:
            raw_doc = doc_match.group(0)
            rem_name = msg_txt.replace(raw_doc, "").strip(" ,.-")
            await _deliver_option_c_card(doc_raw=raw_doc, name_in=rem_name or None)
            return

    # 1.d Botón vivo Opción C: "⭐ Mis Puntos y Vales" / "⭐ Meus Pontos Extra"
    if btn_id == "btn_my_points" or low in ("puntos", "mis puntos", "meus pontos", "saldo puntos"):
        from api.src.whatsapp.catalog_commerce import resolve_best_customer_by_phone
        from api.src.whatsapp.virtual_card import get_customer_loyalty_summary

        sess["awaiting_price_query"] = False
        conv.session_data = sess
        flag_modified(conv, "session_data")

        comp_id = (await db.execute(select(Company.id).where(Company.tenant_id == tenant_id).limit(1))).scalar_one_or_none() or tenant_id
        cust_p = await resolve_best_customer_by_phone(db, comp_id, clean_phone)

        if not cust_p or not cust_p.extra_club_numero:
            await _deliver_option_c_card()
            return

        loy = await get_customer_loyalty_summary(db, comp_id, cust_p.id)
        pts_fmt = f"{loy['points']:,}".replace(",", ".")
        val_fmt = _fmt_pyg_wa(loy["guarani_value"])
        if is_pt:
            pts_txt = (
                f"⭐ *Saldo Vivo Extra Club*\n\n"
                f"👤 Titular: *{cust_p.razon_social}*\n"
                f"🪪 Documento: *{cust_p.ci or cust_p.ruc or '—'}*\n"
                f"🪙 Pontos acumulados: *{pts_fmt} pts*\n"
                f"💰 Equivalente p/ resgate no caixa: *{val_fmt}*\n\n"
                f"_Apresente seu QR Extra Club em todas as compras para somar mais pontos!_"
            )
            pts_btns = [
                {"id": "btn_extraclub_card", "title": "💳 Ver meu Cartão QR"},
                {"id": "btn_my_offers", "title": "🎁 Minhas Ofertas"},
                {"id": "btn_human", "title": "👤 Falar c/ humano"},
            ]
        else:
            pts_txt = (
                f"⭐ *Saldo Vivo Extra Club*\n\n"
                f"👤 Titular: *{cust_p.razon_social}*\n"
                f"🪪 Cédula / RUC: *{cust_p.ci or cust_p.ruc or '—'}*\n"
                f"🪙 Puntos acumulados: *{pts_fmt} pts*\n"
                f"💰 Equivalente para canje en caja: *{val_fmt}*\n\n"
                f"_¡Presentá tu QR Extra Club en cada compra para seguir sumando!_"
            )
            pts_btns = [
                {"id": "btn_extraclub_card", "title": "💳 Ver mi Tarjeta QR"},
                {"id": "btn_my_offers", "title": "🎁 Mis Ofertas Hoy"},
                {"id": "btn_human", "title": "👤 Hablar c/ asesor"},
            ]
        await _send_and_record(pts_txt, buttons=pts_btns)
        return

    # 1.e Botón "Mi QR para caja" / "Meu QR para caixa"
    if (
        btn_id in ("btn_checkout_qr", "mi qr para caja", "meu qr para caixa")
        or low in ("mi qr para caja", "meu qr para caixa", "mi qr", "meu qr", "qr para caja", "qr para caixa")
    ):
        sess["awaiting_price_query"] = False
        conv.session_data = sess
        flag_modified(conv, "session_data")
        await _send_customer_qr_for_checkout()
        return

    # 2. Opción 2 Pura: Clic en "Ver mis precios" / "Ver meus preços" / btn_my_offers -> 1 SOLO MENSAJE LIMPIO CON BOTÓN DE COMPRA
    if (
        btn_id in ("btn_my_offers", "ver mis precios", "ver meus preços", "ver meus precos")
        or low in ("ver mis precios", "ver meus preços", "ver meus precos", "mis ofertas", "minhas ofertas")
    ):
        offers_txt, offer_items = await _resolve_customer_offer_items(db, tenant_id, clean_phone, push_name, is_pt)
        sess["awaiting_price_query"] = False
        sess["checkout_step"] = None
        sess["pending_qty_item"] = None
        sess["last_shown_items"] = offer_items
        conv.session_data = sess
        flag_modified(conv, "session_data")
        offer_btns = (
            [
                {"id": "btn_buy_offers", "title": "🛒 Comprar agora"},
                {"id": "btn_checkout_qr", "title": "💳 Meu QR p/ caixa"},
                {"id": "btn_search_price", "title": "🔎 Somar produtos"},
            ]
            if is_pt
            else [
                {"id": "btn_buy_offers", "title": "🛒 Comprar ahora"},
                {"id": "btn_checkout_qr", "title": "💳 Mi QR p/ caja"},
                {"id": "btn_search_price", "title": "🔎 Sumar productos"},
            ]
        )
        if not offer_items:
            offer_btns = menu_buttons
        await _send_and_record(offers_txt, buttons=offer_btns)
        return

    # 3. Ubicación, horarios y medios de pago
    if btn_id == "btn_store_info" or low in ("ubicacion", "ubicación", "horario", "horarios", "horário", "mapa", "direccion", "dirección"):
        sess["awaiting_price_query"] = False
        conv.session_data = sess
        flag_modified(conv, "session_data")
        info_txt = (
            "📍 *Extra Supermercado Mayorista*\n"
            "Rua Carlos Antonio López c/ Alejo García, Pedro Juan Caballero (fronteira c/ Ponta Porã).\n\n"
            "🕒 *Horário:* Segunda a Domingo, das 07:30 às 21:00.\n"
            "💳 *Pagamentos:* Guaranis, Reais (R$), Dólares (US$), PIX, QR e Cartões.\n"
            "🗺️ *Mapa:* https://maps.google.com/?q=-22.5498209,-55.7267811"
            if is_pt
            else "📍 *Extra Supermercado Mayorista*\n"
            "Calle Carlos Antonio López c/ Alejo García, Pedro Juan Caballero.\n\n"
            "🕒 *Horario:* Todos los días de 07:30 a 21:00 hs.\n"
            "💳 *Medios de pago:* Guaraníes, Reales (R$), Dólares (US$), PIX, QR Bancard y Tarjetas.\n"
            "🗺️ *Mapa:* https://maps.google.com/?q=-22.5498209,-55.7267811"
        )
        await _send_and_record(info_txt, buttons=menu_buttons)
        return

    # 4. Activar buscador de precios
    if btn_id == "btn_search_price":
        sess["awaiting_price_query"] = True
        conv.session_data = sess
        flag_modified(conv, "session_data")
        ask_txt = (
            "🔎 Digite o *nome do produto* que deseja consultar (ex.: _picanha, cerveja brahma, arroz, erva-mate_) e envio o preço na hora:"
            if is_pt
            else "🔎 Escribí el *nombre del producto* que querés consultar (ej.: _costilla, cerveza brahma, yerba, arroz_) y te paso el precio al instante:"
        )
        await _send_and_record(ask_txt)
        return

    # 5. Entrada desde Anuncio de Instagram / Facebook (Click-to-WhatsApp Ad)
    if referral and (referral.get("headline") or referral.get("source_type")):
        sess["awaiting_price_query"] = False
        conv.session_data = sess
        flag_modified(conv, "session_data")
        ad_title = str(referral.get("headline") or "Extra Supermercado").strip()
        first = push_name.split(" ")[0]
        ad_welcome = (
            f"Olá *{first}*! 👋 Que bom receber você pelo nosso anúncio *{ad_title}*.\n\n"
            f"Como podemos ajudar você hoje no *Extra Supermercado Mayorista*?"
            if is_pt
            else f"¡Hola *{first}*! 👋 Qué gusto recibirte desde nuestra publicación *{ad_title}*.\n\n"
            f"¿Cómo te gustaría continuar en *Extra Supermercado Mayorista*?"
        )
        await _send_and_record(ad_welcome, buttons=menu_buttons, header="Extra Supermercado Mayorista")
        return

    # 6. Saludo inicial -> Menú interactivo con botones reales
    is_greeting = bool(
        re.match(r"^\s*(hola|buenas|buen d[ií]a|buenas tardes|buenas noches|ol[aá]|oi|bom dia|boa tarde|boa noite|menu|men[uú]|bot|1|quiero recibir ofertas.*)\s*[!?.]*\s*$", low)
    )
    if is_greeting and not sess.get("awaiting_price_query"):
        conv.session_data = sess
        flag_modified(conv, "session_data")
        first = push_name.split(" ")[0]
        welcome = (
            f"Olá *{first}*! 👋 Bem-vindo ao canal oficial do *Extra Supermercado Mayorista* (Pedro Juan Caballero).\n\n"
            f"Escolha uma opção abaixo com 1 toque ou digite o nome de um produto para consultar o preço:"
            if is_pt
            else f"¡Hola *{first}*! 👋 Bienvenido al canal oficial de *Extra Supermercado Mayorista* (Pedro Juan Caballero).\n\n"
            f"Elegí una opción abajo con 1 toque o escribí directamente el nombre de un producto para consultar su precio:"
        )
        await _send_and_record(welcome, buttons=menu_buttons, header="Extra Supermercado Mayorista")
        return

    # 7. Inteligencia Conversacional Real (CustomerAIAgent con Gemini Flash + Búsqueda Inteligente + Contexto de Citas + Botones Interactivos)
    if not msg_txt.startswith("["):
        from api.src.customers.models import Customer
        from api.src.whatsapp.ai_agent import CustomerAIAgent, smart_search_products

        comp_id = (await db.execute(select(Company.id).where(Company.tenant_id == tenant_id).limit(1))).scalar_one_or_none() or tenant_id
        was_explicit_search = bool(sess.get("awaiting_price_query") or sess.get("adding_to_cart_search"))
        adding_mode = bool(sess.get("adding_to_cart_search") or sess.get("wa_quick_cart"))
        sess["awaiting_price_query"] = False
        conv.session_data = sess
        flag_modified(conv, "session_data")

        # 7.a Si venía de tocar explícitamente "🔎 Consultar precio" o "➕ Sumar producto", resolver ultra-rápido si hay match directo (y no es sustituto que requiera explicación IA)
        if was_explicit_search and "?" not in msg_txt and not reply_to_txt:
            from api.src.whatsapp.catalog_commerce import resolve_best_customer_by_phone
            cust_s = await resolve_best_customer_by_phone(db, comp_id, clean_phone)
            sr = await smart_search_products(db, comp_id, msg_txt, customer_id=cust_s.id if cust_s else None, limit=6)
            if sr.get("status") == "success" and sr.get("productos"):
                found_items = [
                    {
                        "product_id": p["product_id"],
                        "sku": p["sku"],
                        "nombre": p["nombre"],
                        "unit_price": p["unit_price"],
                        "regular_price": p["regular_price"],
                        "offer_id": None,
                    }
                    for p in sr["productos"]
                ]
                sess["last_shown_items"] = found_items
                req_qty = sr.get("requested_qty")
                if len(found_items) == 1 and req_qty:
                    _add_to_quick_cart(found_items[0], max(1, int(round(req_qty))))
                    await _send_quick_cart_summary()
                    return
                if len(found_items) == 1 and adding_mode:
                    await _prompt_qty_for_item(found_items[0])
                    return
                if len(found_items) > 1:
                    sess["checkout_step"] = "awaiting_multi_pick"
                conv.session_data = sess
                flag_modified(conv, "session_data")
                lines = []
                for idx_p, p in enumerate(sr["productos"]):
                    prefix = f"*{idx_p + 1}.*" if len(found_items) > 1 else "•"
                    if p.get("en_promocion") and p.get("precio_regular_pyg_fmt"):
                        badge = "🎁" if p.get("oferta_personalizada_cliente") else "🔥"
                        lines.append(f"{prefix} {badge} *{p['nombre']}*: ~{p['precio_regular_pyg_fmt']}~ → *{p['precio_pyg_fmt']}*")
                    else:
                        lines.append(f"{prefix} *{p['nombre']}*: *{p['precio_pyg_fmt']}*")
                hint = (
                    "\n\n_Toque em *Comprar agora* ou digite o *número* do item (ex.: *1*) para colocar no carrinho:_"
                    if is_pt
                    else "\n\n_Tocá *Comprar ahora* o escribí el *número* del producto (ej.: *1*) para sumarlo al carrito:_"
                )
                res_txt = (
                    f"🛒 *Encontramos estas opções:*\n\n" + "\n".join(lines) + hint
                    if is_pt
                    else f"🛒 *Encontramos estas opciones:*\n\n" + "\n".join(lines) + hint
                )
                search_btns = (
                    [
                        {"id": "btn_buy_offers", "title": "🛒 Comprar agora"},
                        *(
                            [{"id": "btn_checkout_next", "title": "✅ Fechar pedido"}]
                            if sess.get("wa_quick_cart")
                            else [{"id": "btn_checkout_qr", "title": "💳 Meu QR p/ caixa"}]
                        ),
                        {"id": "btn_search_price", "title": "🔎 Buscar outro"},
                    ]
                    if is_pt
                    else [
                        {"id": "btn_buy_offers", "title": "🛒 Comprar ahora"},
                        *(
                            [{"id": "btn_checkout_next", "title": "✅ Confirmar pedido"}]
                            if sess.get("wa_quick_cart")
                            else [{"id": "btn_checkout_qr", "title": "💳 Mi QR p/ caja"}]
                        ),
                        {"id": "btn_search_price", "title": "🔎 Buscar otro"},
                    ]
                )
                await _send_and_record(res_txt, buttons=search_btns)
                return

        # 7.b Agente Comercial IA (Gemini 2.5 Flash con Tool Calling, sustitutos como YoPro -> Itambé Protein, ofertas 1x1 y contexto de citas)
        agent = CustomerAIAgent(db, comp_id, tenant_id)
        ai_res = await agent.process_message(
            conversation=conv,
            incoming_text=msg_txt,
            reply_to_content=reply_to_txt,
            commit_db=False,
        )
        ai_txt = (ai_res.get("text") or "").strip()
        if ai_txt:
            sess = dict(conv.session_data or {})
            tools_used = set(ai_res.get("tools_called") or [])
            ai_btns = menu_buttons
            if sess.pop("ready_for_meta_fulfillment", False) and sess.get("wa_quick_cart"):
                conv.session_data = sess
                flag_modified(conv, "session_data")
                ai_btns = (
                    [
                        {"id": "btn_fulfill_pickup", "title": "🏬 Vou retirar"},
                        {"id": "btn_fulfill_delivery", "title": "🛵 Entrega Delivery"},
                        {"id": "btn_search_add", "title": "➕ Somar produto"},
                    ]
                    if is_pt
                    else [
                        {"id": "btn_fulfill_pickup", "title": "🏬 Paso a retirar"},
                        {"id": "btn_fulfill_delivery", "title": "🛵 Envío Delivery"},
                        {"id": "btn_search_add", "title": "➕ Sumar producto"},
                    ]
                )
            elif "gestionar_carrito" in tools_used and sess.get("wa_quick_cart"):
                ai_btns = (
                    [
                        {"id": "btn_checkout_next", "title": "✅ Fechar pedido"},
                        {"id": "btn_search_add", "title": "➕ Somar produto"},
                        {"id": "btn_cart_clear", "title": "🗑️ Limpar carrinho"},
                    ]
                    if is_pt
                    else [
                        {"id": "btn_checkout_next", "title": "✅ Confirmar pedido"},
                        {"id": "btn_search_add", "title": "➕ Sumar producto"},
                        {"id": "btn_cart_clear", "title": "🗑️ Vaciar carrito"},
                    ]
                )
            elif ("buscar_productos" in tools_used or "consultar_promociones_activas" in tools_used) and sess.get("last_shown_items"):
                ai_btns = (
                    [
                        {"id": "btn_buy_offers", "title": "🛒 Comprar agora"},
                        *(
                            [{"id": "btn_checkout_next", "title": "✅ Fechar pedido"}]
                            if sess.get("wa_quick_cart")
                            else [{"id": "btn_checkout_qr", "title": "💳 Meu QR p/ caixa"}]
                        ),
                        {"id": "btn_search_price", "title": "🔎 Somar produtos"},
                    ]
                    if is_pt
                    else [
                        {"id": "btn_buy_offers", "title": "🛒 Comprar ahora"},
                        *(
                            [{"id": "btn_checkout_next", "title": "✅ Confirmar pedido"}]
                            if sess.get("wa_quick_cart")
                            else [{"id": "btn_checkout_qr", "title": "💳 Mi QR p/ caja"}]
                        ),
                        {"id": "btn_search_price", "title": "🔎 Sumar productos"},
                    ]
                )
            elif sess.get("human_takeover"):
                ai_btns = None
            await _send_and_record(ai_txt, buttons=ai_btns)
            return

    conv.session_data = sess
    flag_modified(conv, "session_data")
    await _send_and_record(
        "Como podemos ajudar você hoje no *Extra Supermercado Mayorista*? Escolha uma opção abaixo:"
        if is_pt
        else "¿Cómo te podemos ayudar hoy en *Extra Supermercado Mayorista*? Elegí una opción abajo:",
        buttons=menu_buttons,
    )


@router.post("/meta/te-extranamos")
async def send_meta_te_extranamos(
    body: dict,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Dispara la plantilla oficial 'te_extranamos_extra' (Opción 2 Pura) en ES o PT según el cliente."""
    from api.src.customers.models import Customer
    from api.src.marketing.models import CustomerOffer

    tenant_id = UUID(user["tenant_id"])
    meta_cfg = await _get_tenant_meta_cfg(db, tenant_id)
    customer_ids = body.get("customer_ids") or ([body["customer_id"]] if body.get("customer_id") else [])
    dias_validez = int(body.get("dias_validez") or 7)
    if not customer_ids:
        raise HTTPException(status_code=400, detail="Debe indicar customer_id o customer_ids")

    now_utc = datetime.now(timezone.utc)
    sent_items = []
    failed_items = []
    requested_tpl = str(body.get("template_name") or "").strip()
    raw_summary = str(body.get("offer_summary") or "").strip()
    auto_activate = bool(body.get("auto_activate_offers"))
    auto_products_count = max(1, min(5, int(body.get("auto_products_count") or 2)))
    auto_discount_pct = max(2.0, min(60.0, float(body.get("auto_discount_pct") or 10.0)))
    raw_selected_offers = body.get("selected_offers") if isinstance(body.get("selected_offers"), list) else []
    dry_run = bool(body.get("dry_run"))

    # Pre-validación estricta de la lista de productos elegidos (antes de enviar cualquier plantilla Meta)
    validated_selected_offers: list[dict] = []
    if raw_selected_offers:
        from api.src.products.models import Product

        seen_pids: set[str] = set()
        for idx_item, raw_item in enumerate(raw_selected_offers):
            if not isinstance(raw_item, dict) or not raw_item.get("product_id"):
                raise HTTPException(status_code=400, detail=f"Producto inválido en la fila #{idx_item + 1}")
            try:
                pid_uuid = UUID(str(raw_item["product_id"]))
            except Exception:
                raise HTTPException(status_code=400, detail=f"UUID de producto inválido en la fila #{idx_item + 1}")
            if str(pid_uuid) in seen_pids:
                continue
            seen_pids.add(str(pid_uuid))

            prod = await db.get(Product, pid_uuid)
            if not prod or not prod.activo:
                raise HTTPException(status_code=400, detail=f"El producto seleccionado no existe o está inactivo")

            precio_normal = float(prod.precio_venta or 0)
            if precio_normal <= 0:
                raise HTTPException(status_code=400, detail=f"El producto '{prod.nombre}' no tiene precio de venta válido")

            item_tipo = str(raw_item.get("tipo") or "descuento_porcentaje").strip()
            if item_tipo not in ("descuento_porcentaje", "precio_fijo"):
                item_tipo = "descuento_porcentaje"

            try:
                item_valor = float(raw_item.get("valor") or 0)
            except Exception:
                item_valor = 0.0
            if item_valor <= 0:
                raise HTTPException(status_code=400, detail=f"Indicá un descuento o precio válido para '{prod.nombre}'")

            base_cost = max(float(prod.ultimo_costo or 0), float(prod.costo_promedio or 0))
            safety_floor = round(max(base_cost * 1.05, 500.0) if base_cost > 0 else (precio_normal * 0.5))

            if item_tipo == "precio_fijo":
                if item_valor >= precio_normal:
                    raise HTTPException(
                        status_code=400,
                        detail=f"El precio oferta de '{prod.nombre}' (₲ {item_valor:,.0f}) debe ser menor al precio normal (₲ {precio_normal:,.0f})",
                    )
                eff_price = max(item_valor, safety_floor)
            else:
                if item_valor > 80:
                    raise HTTPException(status_code=400, detail=f"El descuento en '{prod.nombre}' no puede superar 80%")
                eff_price = max(round(precio_normal * (1.0 - item_valor / 100.0)), safety_floor)

            real_pct = ((precio_normal - eff_price) / precio_normal) * 100.0
            if real_pct < 2.0:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Margen insuficiente en '{prod.nombre}': precio normal ₲ {precio_normal:,.0f}, "
                        f"piso seguro (+5%) ₲ {safety_floor:,.0f}. Elegí otro producto con al menos 2% de margen disponible."
                    ),
                )

            validated_selected_offers.append({
                "product_id": str(pid_uuid),
                "nombre": prod.nombre,
                "tipo": item_tipo,
                "valor": item_valor,
                "effective_price": eff_price,
                "effective_pct": round(real_pct, 1),
            })

    def _clean_tpl_param(txt: str, fallback: str) -> str:
        cleaned = re.sub(r"[\r\n\t]+", " · ", str(txt or "")).strip()
        cleaned = re.sub(r"\s{2,}", " ", cleaned)
        return (cleaned or fallback)[:240]

    seen_phones_in_batch: set[str] = set()
    skipped_duplicate_phones = 0

    for cid_raw in customer_ids:
        cust = await db.get(Customer, UUID(str(cid_raw)))
        if not cust or not cust.telefono or cust.whatsapp_valido is False:
            failed_items.append({"customer_id": str(cid_raw), "reason": "Sin teléfono o dado de baja"})
            continue

        from api.src.customers.service import normalize_whatsapp_phone_e164

        digits = normalize_whatsapp_phone_e164(cust.telefono)
        if not digits:
            failed_items.append({"customer_id": str(cust.id), "phone": cust.telefono, "reason": "Número no es un móvil WhatsApp válido (RUC, fijo o incompleto)"})
            continue

        lang_code = "pt_BR" if digits.startswith("55") else str(body.get("language") or "es")
        first_name = (cust.razon_social or "Cliente").split(",")[0].split(" ")[0].strip().title() or "Cliente"

        # Activación de ofertas: Modo A (Lista de productos elegidos) o Modo B (Canasta habitual automática)
        activated_for_cust = 0
        if validated_selected_offers and cust.company_id:
            from api.src.customer360.service import create_personalized_offer

            for sel_off in validated_selected_offers:
                try:
                    desc_txt = (
                        f"Oferta exclusiva para {first_name}: ₲ {sel_off['effective_price']:,.0f} (-{sel_off['effective_pct']:g}%)."
                        if lang_code == "pt_BR"
                        else f"Oferta exclusiva para {first_name}: ₲ {sel_off['effective_price']:,.0f} (-{sel_off['effective_pct']:g}%)."
                    )
                    async with db.begin_nested():
                        await create_personalized_offer(
                            db=db,
                            company_id=str(cust.company_id),
                            customer_id=str(cust.id),
                            product_id=sel_off["product_id"],
                            titulo=(
                                f"Oferta Especial: {sel_off['nombre']}"
                                if lang_code == "pt_BR"
                                else f"Promo Te Extrañamos: {sel_off['nombre']}"
                            )[:200],
                            descripcion=desc_txt,
                            tipo=sel_off["tipo"],
                            valor=float(sel_off["valor"]),
                            dias_validez=dias_validez,
                            commit=False,
                        )
                    activated_for_cust += 1
                except Exception as sel_err:
                    logger.warning(f"Oferta elegida omitida p/ cliente {cust.id} prod {sel_off['product_id']}: {sel_err}")
        elif auto_activate and cust.company_id:
            try:
                from api.src.customer360.service import (
                    check_product_promo_and_margin,
                    create_personalized_offer,
                )
                from api.src.sales.models import Sale, SaleItem
                from api.src.products.models import Product

                top_rows = (
                    await db.execute(
                        select(SaleItem.product_id, Product.nombre, func.count(SaleItem.id).label("freq"))
                        .join(Sale, Sale.id == SaleItem.sale_id)
                        .join(Product, Product.id == SaleItem.product_id)
                        .where(
                            Sale.customer_id == cust.id,
                            Sale.estado != "anulada",
                            Product.activo.is_(True),
                            Product.precio_venta > 0,
                        )
                        .group_by(SaleItem.product_id, Product.nombre)
                        .order_by(func.count(SaleItem.id).desc())
                        .limit(auto_products_count * 3)
                    )
                ).all()

                for prod_id, prod_name, _freq in top_rows:
                    if activated_for_cust >= auto_products_count:
                        break
                    try:
                        pcheck = await check_product_promo_and_margin(db, str(cust.company_id), str(prod_id))
                        if pcheck.get("has_active_promo"):
                            continue
                        async with db.begin_nested():
                            await create_personalized_offer(
                                db=db,
                                company_id=str(cust.company_id),
                                customer_id=str(cust.id),
                                product_id=str(prod_id),
                                titulo=(
                                    f"Oferta Especial: {prod_name}"
                                    if lang_code == "pt_BR"
                                    else f"Promo Exclusiva: {prod_name}"
                                )[:200],
                                descripcion=(
                                    f"Desconto exclusivo de {auto_discount_pct:g}% OFF para {first_name}."
                                    if lang_code == "pt_BR"
                                    else f"Descuento exclusivo de {auto_discount_pct:g}% OFF para {first_name}."
                                ),
                                tipo="descuento_porcentaje",
                                valor=auto_discount_pct,
                                dias_validez=dias_validez,
                                commit=False,
                            )
                        activated_for_cust += 1
                    except Exception:
                        continue
            except Exception as auto_err:
                logger.warning(f"Auto-activación lote omitida para {cust.id}: {auto_err}")

        # Evitar cobrar doble plantilla si dos fichas (ej. familia o RUC duplicado) comparten el mismo número WhatsApp
        if digits in seen_phones_in_batch:
            skipped_duplicate_phones += 1
            sent_items.append({
                "customer_id": str(cust.id),
                "phone": digits,
                "language": lang_code,
                "template": "dedup_same_phone",
                "message_id": None,
                "activated_offers": activated_for_cust,
                "deduplicated_phone": True,
            })
            continue
        seen_phones_in_batch.add(digits)

        # Candado anti-duplicado global: si este número ya recibió campaña "Te Extrañamos" en las últimas 24h (sin fallar),
        # NO volver a enviar otra plantilla Meta aunque nginx reintente o el usuario haga doble clic.
        if not dry_run:
            tail_8 = digits[-8:] if len(digits) >= 8 else digits
            recent_cutoff = now_utc - timedelta(hours=24)
            already_sent_recent = (
                await db.execute(
                    select(WhatsAppMessage.id)
                    .join(WhatsAppConversation, WhatsAppConversation.id == WhatsAppMessage.conversation_id)
                    .where(
                        WhatsAppMessage.tenant_id == tenant_id,
                        WhatsAppMessage.direction == MessageDirection.outbound,
                        WhatsAppMessage.status != MessageStatus.failed,
                        WhatsAppMessage.created_at >= recent_cutoff,
                        or_(
                            WhatsAppMessage.sender_name == "Campaña Te Extrañamos",
                            WhatsAppMessage.content.ilike("[Plantilla %"),
                        ),
                        WhatsAppConversation.contact_phone.ilike(f"%{tail_8}"),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if already_sent_recent:
                skipped_duplicate_phones += 1
                sent_items.append({
                    "customer_id": str(cust.id),
                    "phone": digits,
                    "language": lang_code,
                    "template": "dedup_recent_24h",
                    "message_id": None,
                    "activated_offers": activated_for_cust,
                    "deduplicated_phone": True,
                    "deduplicated_recent": True,
                })
                continue

        offers_cnt = (
            await db.execute(
                select(func.count(CustomerOffer.id)).where(
                    CustomerOffer.customer_id == cust.id,
                    CustomerOffer.usado.is_(False),
                    or_(CustomerOffer.valido_hasta.is_(None), CustomerOffer.valido_hasta >= now_utc),
                )
            )
        ).scalar() or 0
        count_param = str(max(1, int(offers_cnt)))

        if dry_run:
            sent_items.append({
                "customer_id": str(cust.id),
                "phone": digits,
                "language": lang_code,
                "template": requested_tpl or "te_extranamos_club",
                "message_id": "dry_run",
                "activated_offers": activated_for_cust,
                "active_offers_total": int(offers_cnt),
                "dry_run": True,
            })
            continue

        used_template = "te_extranamos_club"
        res = {"success": False}
        banner_url = (
            "https://intelimarket.superextra.com.py/banner_te_extranamos_pt.png"
            if lang_code == "pt_BR"
            else "https://intelimarket.superextra.com.py/banner_te_extranamos_es.png"
        )

        # Opción LTO con reloj en vivo (promo_relampago_extra)
        if requested_tpl == "promo_relampago_extra":
            used_template = "promo_relampago_extra"
            lto_exp_ms = int((now_utc + timedelta(days=max(1, dias_validez))).timestamp() * 1000)
            default_lto = (
                f"{count_param} descontos exclusivos ativados no caixa por {dias_validez} dias — responda 'Ver meus preços'"
                if lang_code == "pt_BR"
                else f"{count_param} descuentos exclusivos activados en caja por {dias_validez} días — respondé 'Ver mis precios'"
            )
            lto_summary = _clean_tpl_param(
                raw_summary.replace("{nombre}", first_name).replace("{cliente}", first_name),
                default_lto,
            )
            res = await meta_cloud_client.send_template_message(
                phone=digits,
                template_name="promo_relampago_extra",
                language_code=lang_code,
                body_params=[first_name, lto_summary],
                header_image_url=banner_url,
                lto_expiration_ms=lto_exp_ms,
                cfg_override=meta_cfg,
            )

        if not res.get("success") and requested_tpl not in ("te_extranamos_extra", "ofertas_extra_mayorista"):
            used_template = "te_extranamos_club"
            res = await meta_cloud_client.send_template_message(
                phone=digits,
                template_name="te_extranamos_club",
                language_code=lang_code,
                body_params=[first_name, count_param, str(dias_validez)],
                header_image_url=banner_url,
                cfg_override=meta_cfg,
            )

        # Fallback 1: plantilla 'te_extranamos_extra' (ya APPROVED) mientras 'te_extranamos_club' sale de revisión
        if not res.get("success") and requested_tpl != "ofertas_extra_mayorista":
            used_template = "te_extranamos_extra"
            res = await meta_cloud_client.send_template_message(
                phone=digits,
                template_name="te_extranamos_extra",
                language_code=lang_code,
                body_params=[first_name, count_param, str(dias_validez)],
                cfg_override=meta_cfg,
            )

        # Fallback 2: plantilla 'ofertas_extra_mayorista' (ya APPROVED)
        if not res.get("success"):
            used_template = "ofertas_extra_mayorista"
            default_summary = (
                f"{count_param} descontos exclusivos ativados no caixa com seu documento por {dias_validez} dias — responda 'Ver meus preços' para conferir"
                if lang_code == "pt_BR"
                else f"{count_param} descuentos exclusivos activados en caja con tu cédula por {dias_validez} días — respondé 'Ver mis precios' para ver el detalle"
            )
            summary_param = _clean_tpl_param(
                raw_summary.replace("{nombre}", first_name).replace("{cliente}", first_name),
                default_summary,
            )
            res = await meta_cloud_client.send_template_message(
                phone=digits,
                template_name="ofertas_extra_mayorista",
                language_code=lang_code,
                body_params=[first_name, summary_param],
                cfg_override=meta_cfg,
            )

        if res.get("success"):
            conv = await whatsapp_service.get_or_create_conversation(db, tenant_id, digits, name=cust.razon_social)
            db.add(
                WhatsAppMessage(
                    tenant_id=tenant_id,
                    conversation_id=conv.id,
                    direction=MessageDirection.outbound,
                    content=f"[Plantilla {used_template} ({lang_code})] {first_name} · {count_param} ofertas por {dias_validez} días",
                    message_id=res.get("message_id"),
                    status=MessageStatus.sent,
                    sender_type="bot",
                    sender_name="Campaña Te Extrañamos",
                )
            )
            await db.commit()
            sent_items.append({
                "customer_id": str(cust.id),
                "phone": digits,
                "language": lang_code,
                "template": used_template,
                "message_id": res.get("message_id"),
                "activated_offers": activated_for_cust,
            })
        else:
            failed_items.append({"customer_id": str(cust.id), "phone": digits, "reason": res.get("detail")})

    if dry_run:
        await db.rollback()
    else:
        await db.commit()
    return {
        "sent": len(sent_items),
        "failed": len(failed_items),
        "deduplicated_phones": skipped_duplicate_phones,
        "dry_run": dry_run,
        "items": sent_items,
        "errors": failed_items,
    }


@router.get("/meta/campaigns-analytics")
async def get_meta_campaigns_analytics(
    days: int = Query(30, ge=1, le=365),
    limit: int = Query(300, ge=1, le=2000),
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Retorna analítica completa sobre el 100% de envíos Meta Oficial del período (sin truncar KPIs por limit)."""
    from api.src.customers.models import Customer
    from api.src.marketing.models import CustomerOffer

    tenant_id = UUID(user["tenant_id"])
    asu_tz = ZoneInfo("America/Asuncion")
    since_utc = datetime.now(timezone.utc) - timedelta(days=days)

    out_rows = (
        await db.execute(
            select(WhatsAppMessage, WhatsAppConversation)
            .join(WhatsAppConversation, WhatsAppConversation.id == WhatsAppMessage.conversation_id)
            .where(
                WhatsAppMessage.tenant_id == tenant_id,
                WhatsAppMessage.direction == MessageDirection.outbound,
                WhatsAppMessage.created_at >= since_utc,
                or_(
                    WhatsAppMessage.sender_name == "Campaña Te Extrañamos",
                    WhatsAppMessage.content.ilike("[Plantilla %"),
                ),
            )
            .order_by(WhatsAppMessage.created_at.desc())
            .limit(10000)
        )
    ).all()

    conv_ids = list({conv.id for _, conv in out_rows})
    inbound_by_conv: dict = {}
    if conv_ids:
        in_rows = (
            await db.execute(
                select(WhatsAppMessage.conversation_id, WhatsAppMessage.created_at, WhatsAppMessage.content)
                .where(
                    WhatsAppMessage.conversation_id.in_(conv_ids),
                    WhatsAppMessage.direction == MessageDirection.inbound,
                    WhatsAppMessage.created_at >= since_utc,
                )
                .order_by(WhatsAppMessage.created_at.asc())
            )
        ).all()
        for cid_in, cat_in, txt_in in in_rows:
            inbound_by_conv.setdefault(cid_in, []).append((cat_in, txt_in))

    # Batch lookup de clientes por últimos 8 dígitos (cero N+1 queries)
    cust_by_tail: dict[str, tuple] = {}
    all_custs = (
        await db.execute(
            select(Customer.id, Customer.razon_social, Customer.telefono, Customer.extra_club_numero)
            .where(Customer.activo.is_(True), Customer.telefono.isnot(None), Customer.telefono != "")
        )
    ).all()
    for c_id, c_name, c_tel, c_club in all_custs:
        d = re.sub(r"\D", "", str(c_tel or ""))
        if len(d) >= 8:
            t8 = d[-8:]
            # Preferir cliente con Extra Club si hay duplicado de teléfono
            if t8 not in cust_by_tail or (c_club and not cust_by_tail[t8][2]):
                cust_by_tail[t8] = (c_id, c_name, bool(c_club))

    # Batch lookup de ofertas activas y canjeadas por customer_id
    offers_by_cust: dict = {}
    off_agg = (
        await db.execute(
            select(
                CustomerOffer.customer_id,
                func.count(CustomerOffer.id).filter(CustomerOffer.usado.is_(False)),
                func.count(CustomerOffer.id).filter(CustomerOffer.usado.is_(True)),
            )
            .where(CustomerOffer.created_at >= since_utc - timedelta(days=15))
            .group_by(CustomerOffer.customer_id)
        )
    ).all()
    for cid_o, act_c, red_c in off_agg:
        offers_by_cust[cid_o] = (int(act_c or 0), int(red_c or 0))

    tpl_re = re.compile(r"^\[Plantilla\s+([^\s\]]+)")
    clicks_by_button: dict[str, int] = {}
    delivered_cnt = 0
    read_cnt = 0
    failed_cnt = 0
    clicked_cnt = 0
    redeemed_cust_ids: set = set()
    items = []

    for idx, (msg, conv) in enumerate(out_rows):
        st_val = msg.status.value if hasattr(msg.status, "value") else str(msg.status or "sent")
        if st_val in ("delivered", "read"):
            delivered_cnt += 1
        if st_val == "read":
            read_cnt += 1
        if st_val == "failed":
            failed_cnt += 1

        m_tpl = tpl_re.match(msg.content or "")
        template_name = m_tpl.group(1) if m_tpl else "te_extranamos_club"

        clicked_btn = None
        clicked_at_py = None
        for im_cat, im_txt in inbound_by_conv.get(conv.id, ()):
            if im_cat and msg.created_at and im_cat >= msg.created_at:
                txt = (im_txt or "").strip()
                if txt:
                    clicked_btn = txt[:60]
                    clicked_at_py = im_cat.astimezone(asu_tz).strftime("%d/%m %H:%M")
                    break

        if clicked_btn:
            clicked_cnt += 1
            clicks_by_button[clicked_btn] = clicks_by_button.get(clicked_btn, 0) + 1

        phone_digits = re.sub(r"\D", "", conv.contact_phone or "")
        tail = phone_digits[-8:] if len(phone_digits) >= 8 else phone_digits
        cust_info = cust_by_tail.get(tail) if tail else None
        cust_id = None
        cust_name = conv.contact_name or conv.contact_phone
        is_extra_club = False
        active_offers = 0
        redeemed_offers = 0

        if cust_info:
            c_uuid, c_name, c_club = cust_info
            cust_id = str(c_uuid)
            cust_name = c_name or cust_name
            is_extra_club = c_club
            active_offers, redeemed_offers = offers_by_cust.get(c_uuid, (0, 0))
            if redeemed_offers > 0:
                redeemed_cust_ids.add(c_uuid)

        if idx < limit:
            sess_c = conv.session_data or {}
            pending_cart_num = sess_c.get("pending_order_numero") if sess_c.get("pending_order_id") and not sess_c.get("pending_order_confirmed") else None
            confirmed_cart_num = sess_c.get("pending_order_numero") if sess_c.get("pending_order_id") and sess_c.get("pending_order_confirmed") else None

            items.append({
                "id": str(msg.id),
                "sent_at_py": msg.created_at.astimezone(asu_tz).strftime("%d/%m/%Y %H:%M") if msg.created_at else "",
                "customer_id": cust_id,
                "customer_name": cust_name,
                "phone": conv.contact_phone,
                "extra_club": is_extra_club,
                "template": template_name,
                "status": st_val,
                "clicked": bool(clicked_btn),
                "clicked_button": clicked_btn,
                "clicked_at_py": clicked_at_py,
                "active_offers": active_offers,
                "redeemed_offers": redeemed_offers,
                "pending_cart_numero": pending_cart_num,
                "confirmed_cart_numero": confirmed_cart_num,
                "summary": msg.content,
            })

    total_sent = len(out_rows)
    redeemed_cust_cnt = len(redeemed_cust_ids)
    # Ordenar botones por frecuencia (top 8 más tocados)
    top_buttons = dict(sorted(clicks_by_button.items(), key=lambda kv: kv[1], reverse=True)[:8])
    denom_ctr = delivered_cnt if delivered_cnt > 0 else total_sent

    return {
        "kpis": {
            "total_sent": total_sent,
            "delivered": delivered_cnt,
            "read": read_cnt,
            "failed": failed_cnt,
            "clicked": clicked_cnt,
            "click_rate_pct": round((clicked_cnt / denom_ctr) * 100.0, 1) if denom_ctr > 0 else 0.0,
            "redeemed_customers": redeemed_cust_cnt,
            "conversion_rate_pct": round((redeemed_cust_cnt / denom_ctr) * 100.0, 1) if denom_ctr > 0 else 0.0,
            "clicks_by_button": top_buttons,
            "showing_rows": len(items),
        },
        "items": items,
    }


@router.post("/meta/send-virtual-card")
async def send_meta_virtual_card_endpoint(
    body: dict,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Genera y envía en 1 clic la Tarjeta Virtual Extra Club (Opción C con QR UUID + Botones Vivos) por Cloud API."""
    from api.src.customers.models import Customer
    from api.src.whatsapp.virtual_card import register_or_get_extraclub_member

    tenant_id = UUID(user["tenant_id"])
    meta_cfg = await _get_tenant_meta_cfg(db, tenant_id)

    phone = str(body.get("phone") or "").strip()
    documento = str(body.get("documento") or "").strip()
    nombre = str(body.get("nombre") or "").strip() or None
    ciudad = str(body.get("ciudad") or "").strip() or None

    if body.get("customer_id"):
        cust_db = await db.get(Customer, UUID(str(body["customer_id"])))
        if not cust_db:
            raise HTTPException(status_code=404, detail="Cliente no encontrado")
        phone = phone or (cust_db.telefono or "")
        documento = documento or (cust_db.ci or cust_db.ruc or "")
        nombre = nombre or cust_db.razon_social
        ciudad = ciudad or cust_db.ciudad

    digits = re.sub(r"\D", "", phone)
    if digits.startswith("09") and len(digits) == 10:
        digits = "595" + digits[1:]
    if len(digits) < 8:
        raise HTTPException(status_code=400, detail="Teléfono de WhatsApp inválido o vacío")

    is_pt = digits.startswith("55") or str(body.get("language") or "").startswith("pt")
    reg = await register_or_get_extraclub_member(
        db=db,
        tenant_id=tenant_id,
        phone_digits=digits,
        documento_raw=documento or None,
        nombre_input=nombre,
        ciudad_input=ciudad,
        is_pt=is_pt,
    )
    if reg.get("needs_document"):
        raise HTTPException(status_code=400, detail="Se requiere número de Cédula/Documento para emitir la tarjeta")

    cust_obj = reg["customer"]
    up = await meta_cloud_client.upload_media(
        reg["png_bytes"],
        mime_type="image/png",
        filename=f"extraclub_{cust_obj.ci or 'socio'}.png",
        cfg_override=meta_cfg,
    )
    if not up.get("success"):
        raise HTTPException(status_code=502, detail=f"Error subiendo imagen a Meta: {up.get('detail')}")

    first_n = (cust_obj.razon_social or "Socio").split(",")[0].split(" ")[0].title()
    pts_fmt = f"{reg['points']:,}".replace(",", ".")
    gs_val = _fmt_pyg_wa(reg["guarani_value"])
    if is_pt:
        caption = (
            f"🎉 *Bem-vindo(a) {first_n} ao EXTRA CLUB!*\n"
            f"Titular: *{cust_obj.razon_social}*\n"
            f"Saldo atual: *{pts_fmt} pontos* ({gs_val})\n\n"
            f"Apresente este QR no caixa para descontos de sócio e pontos. Consulte seu saldo vivo abaixo:"
        )
        btns = [
            {"id": "btn_my_points", "title": "⭐ Meus Pontos Extra"},
            {"id": "btn_my_offers", "title": "🎁 Minhas Ofertas"},
        ]
    else:
        caption = (
            f"🎉 *¡Bienvenido/a {first_n} a EXTRA CLUB!*\n"
            f"Titular: *{cust_obj.razon_social}*\n"
            f"Saldo actual: *{pts_fmt} puntos* ({gs_val})\n\n"
            f"Presentá este QR en caja para precios de socio y sumar puntos. Consultá tu saldo vivo abajo:"
        )
        btns = [
            {"id": "btn_my_points", "title": "⭐ Mis Puntos y Vales"},
            {"id": "btn_my_offers", "title": "🎁 Mis Ofertas Hoy"},
        ]

    send_res = await meta_cloud_client.send_interactive_buttons(
        digits,
        body_text=caption,
        buttons=btns,
        header_image_media_id=up["media_id"],
        footer_text="Extra Supermercado · 07:30 a 21:00",
        cfg_override=meta_cfg,
    )
    if not send_res.get("success"):
        raise HTTPException(status_code=502, detail=send_res.get("detail", "Error enviando Tarjeta Virtual"))

    conv = await whatsapp_service.get_or_create_conversation(db, tenant_id, digits, name=cust_obj.razon_social)
    db.add(
        WhatsAppMessage(
            tenant_id=tenant_id,
            conversation_id=conv.id,
            direction=MessageDirection.outbound,
            content=caption,
            message_id=send_res.get("message_id"),
            media_type="image",
            status=MessageStatus.sent,
            sender_type="bot",
            sender_name="Extra Club Digital",
        )
    )
    await db.commit()
    return {
        "success": True,
        "customer_id": str(cust_obj.id),
        "razon_social": cust_obj.razon_social,
        "extra_club_numero": cust_obj.extra_club_numero,
        "tsje_verified": reg["tsje_verified"],
        "message_id": send_res.get("message_id"),
    }


@router.get("/catalog-feed.csv")
async def get_meta_catalog_feed_csv(
    request: Request,
    limit: int = Query(1500, ge=10, le=5000),
    db: AsyncSession = Depends(get_db),
):
    """Feed CSV público en formato Meta Commerce Manager para sincronización automática horaria de Catálogo WhatsApp."""
    from api.src.whatsapp.catalog_commerce import build_meta_catalog_csv

    base_url = "https://intelimarket.superextra.com.py"
    csv_text = await build_meta_catalog_csv(db, base_url=base_url, limit=limit)
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'inline; filename="extra_supermercado_catalog.csv"'},
    )


@router.post("/meta/remind-abandoned-carts")
async def remind_abandoned_whatsapp_carts(
    min_minutes: int = Query(35, ge=5, le=1200),
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Envía recordatorio automático a $0 (ventana 24h) a carritos de catálogo WhatsApp sin confirmar/pagar."""
    tenant_id = UUID(user["tenant_id"])
    meta_cfg = await _get_tenant_meta_cfg(db, tenant_id)
    now_utc = datetime.now(timezone.utc)

    convs = (
        await db.execute(
            select(WhatsAppConversation)
            .where(
                WhatsAppConversation.tenant_id == tenant_id,
                WhatsAppConversation.last_message_at >= now_utc - timedelta(hours=22),
            )
            .limit(200)
        )
    ).scalars().all()

    reminded = []
    for conv in convs:
        sess = dict(conv.session_data or {})
        if not sess.get("pending_order_id") or sess.get("pending_order_confirmed") or sess.get("pending_order_reminded"):
            continue
        created_raw = sess.get("pending_order_created_at")
        if not created_raw:
            continue
        try:
            created_dt = datetime.fromisoformat(str(created_raw))
        except Exception:
            continue
        age_min = (now_utc - created_dt).total_seconds() / 60.0
        if age_min < min_minutes or age_min > 1320:
            continue

        phone = re.sub(r"\D", "", conv.contact_phone or "")
        if len(phone) < 8:
            continue
        is_pt = phone.startswith("55")
        p_num = sess.get("pending_order_numero")
        p_tot = int(sess.get("pending_order_total") or 0)

        txt = (
            f"🛒 *Guardamos seu carrinho {p_num} no Extra Supermercado!*\n"
            f"Total: *{_fmt_pyg_wa(p_tot)}*\n\n"
            f"Quer finalizar agora com PIX, Bancard QR ou pagamento na retirada?"
            if is_pt
            else f"🛒 *¡Te guardamos tu carrito {p_num} en Extra Supermercado!*\n"
            f"Total: *{_fmt_pyg_wa(p_tot)}*\n\n"
            f"¿Querés finalizarlo ahora con Bancard QR, PIX o pago al retirar?"
        )
        btns = (
            [
                {"id": "btn_pay_plugpay_pix", "title": "🇧🇷 Pagar PIX"},
                {"id": "btn_pay_bancard_qr", "title": "🇵🇾 Bancard QR"},
                {"id": "btn_pay_cash_pickup", "title": "💵 Pagar na retirada"},
            ]
            if is_pt
            else [
                {"id": "btn_pay_bancard_qr", "title": "🇵🇾 Pagar Bancard QR"},
                {"id": "btn_pay_plugpay_pix", "title": "🇧🇷 Pagar PIX"},
                {"id": "btn_pay_cash_pickup", "title": "💵 Pagar al retirar"},
            ]
        )
        res = await meta_cloud_client.send_interactive_buttons(
            phone=phone,
            body_text=txt,
            buttons=btns,
            cfg_override=meta_cfg,
        )
        if res.get("success"):
            sess["pending_order_reminded"] = True
            conv.session_data = sess
            from sqlalchemy.orm.attributes import flag_modified
            flag_modified(conv, "session_data")
            db.add(
                WhatsAppMessage(
                    tenant_id=tenant_id,
                    conversation_id=conv.id,
                    direction=MessageDirection.outbound,
                    content=txt,
                    message_id=res.get("message_id"),
                    status=MessageStatus.sent,
                    sender_type="bot",
                    sender_name="ExtraBot Carrito",
                )
            )
            reminded.append({"phone": conv.contact_phone, "order_numero": p_num, "total": p_tot})

    await db.commit()
    return {"reminded_count": len(reminded), "items": reminded}


@router.patch("/meta/order-items/{order_id}")
async def update_whatsapp_order_item_quantities(
    order_id: UUID,
    body: dict,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Ajusta cantidades/pesos reales pesados en balanza de un SalesOrder y recalcula subtotal/IVA/total."""
    from decimal import Decimal
    from api.src.sales_orders.models import SalesOrder, SalesOrderItem

    order = await db.get(SalesOrder, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Pedido no encontrado")

    updates = {str(it.get("id")): Decimal(str(it.get("cantidad"))) for it in (body.get("items") or []) if it.get("id") and it.get("cantidad") is not None}
    rows = (await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))).scalars().all()
    subtotal = Decimal("0")
    iva_10 = Decimal("0")
    iva_5 = Decimal("0")
    base_10 = Decimal("0")
    base_5 = Decimal("0")
    base_ex = Decimal("0")

    for row in rows:
        if str(row.id) in updates and updates[str(row.id)] > 0:
            row.cantidad = updates[str(row.id)].quantize(Decimal("0.001"))
            row.cantidad_pendiente = row.cantidad
        line_total = (Decimal(str(row.precio_unitario or 0)) * Decimal(str(row.cantidad or 0))).quantize(Decimal("1"))
        tasa = Decimal(str(row.iva_tasa or 10))
        if tasa == Decimal("10"):
            im = (line_total / Decimal("11")).quantize(Decimal("1"))
            iva_10 += im
            base_10 += line_total - im
        elif tasa == Decimal("5"):
            im = (line_total / Decimal("21")).quantize(Decimal("1"))
            iva_5 += im
            base_5 += line_total - im
        else:
            im = Decimal("0")
            base_ex += line_total
        row.iva_monto = im
        row.total = line_total
        subtotal += line_total

    deliv = Decimal(str(getattr(order, "costo_delivery", 0) or 0))
    if deliv > Decimal("0"):
        idv = (deliv / Decimal("11")).quantize(Decimal("1"))
        iva_10 += idv
        base_10 += deliv - idv
    grand_sub = subtotal + deliv
    order.subtotal = grand_sub
    order.base_gravada_10 = base_10
    order.base_gravada_5 = base_5
    order.base_exenta = base_ex
    order.iva_10 = iva_10
    order.iva_5 = iva_5
    order.total = grand_sub - Decimal(str(order.descuento_total or 0))
    await db.commit()
    return {"success": True, "order_id": str(order.id), "total": int(order.total or 0)}


@router.post("/meta/send-order-payment-qr")
async def send_order_payment_qr_to_whatsapp(
    body: dict,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """Modalidad A: envía el Bancard QR o PlugPay PIX con el monto exacto ya pesado directo al WhatsApp del cliente ($0)."""
    from api.src.customers.models import Customer
    from api.src.sales_orders.models import SalesOrder
    from api.src.whatsapp.catalog_commerce import generate_payment_qr_for_order

    order_id = str(body.get("order_id") or "").strip()
    method = str(body.get("method") or "bancard_qr").strip()
    if not order_id:
        raise HTTPException(status_code=400, detail="Falta order_id")

    order = await db.get(SalesOrder, UUID(order_id))
    if not order:
        raise HTTPException(status_code=404, detail="Pedido no encontrado")

    cust = await db.get(Customer, order.customer_id) if order.customer_id else None
    raw_phone = (cust.telefono if cust and cust.telefono else "") or ""
    if not raw_phone:
        m = re.search(r"Tel:\s*\+?(\d{8,15})", order.observaciones or "", re.IGNORECASE)
        raw_phone = m.group(1) if m else ""
    digits = re.sub(r"\D", "", raw_phone)
    if digits.startswith("09") and len(digits) == 10:
        digits = "595" + digits[1:]
    if len(digits) < 8:
        raise HTTPException(status_code=400, detail="El pedido no tiene un teléfono WhatsApp asociado")

    tenant_id = UUID(user["tenant_id"])
    meta_cfg = await _get_tenant_meta_cfg(db, tenant_id)
    is_pt = digits.startswith("55")
    customer_doc = str(body.get("customer_cpf") or (cust.ci or cust.ruc if cust else "") or "")

    pay_res = await generate_payment_qr_for_order(
        db=db,
        company_id=order.company_id,
        order_id=str(order.id),
        order_numero=order.numero,
        total_pyg=int(order.total or 0),
        method=method,
        customer_doc=customer_doc,
        is_pt=is_pt,
    )
    if pay_res.get("needs_cpf"):
        raise HTTPException(status_code=400, detail="Para generar PIX PlugPay el cliente necesita un CPF de 11 dígitos.")
    if not pay_res.get("success"):
        raise HTTPException(status_code=502, detail=pay_res.get("detail") or "No se pudo generar el QR de pago")

    media_id = None
    if pay_res.get("png_bytes"):
        up = await meta_cloud_client.upload_media(
            pay_res["png_bytes"],
            mime_type="image/png",
            filename=f"pago_{order.numero}.png",
            cfg_override=meta_cfg,
        )
        media_id = up.get("media_id") if up.get("success") else None

    send_res = await meta_cloud_client.send_interactive_buttons(
        phone=digits,
        body_text=pay_res["caption"],
        buttons=[{"id": "btn_human", "title": "👤 Falar c/ humano" if is_pt else "👤 Hablar c/ asesor"}],
        header_image_media_id=media_id,
        cfg_override=meta_cfg,
    )
    if not send_res.get("success"):
        raise HTTPException(status_code=502, detail=send_res.get("detail") or "No se pudo enviar por WhatsApp Oficial")

    conv = await whatsapp_service.get_or_create_conversation(db, tenant_id, digits, name=cust.razon_social if cust else digits)
    db.add(
        WhatsAppMessage(
            tenant_id=tenant_id,
            conversation_id=conv.id,
            direction=MessageDirection.outbound,
            content=pay_res["caption"],
            message_id=send_res.get("message_id"),
            status=MessageStatus.sent,
            sender_type="bot",
            sender_name="Cobro Pedido WhatsApp",
        )
    )
    if pay_res.get("pix_emv"):
        await meta_cloud_client.send_text_message(phone=digits, text=str(pay_res["pix_emv"]), cfg_override=meta_cfg)

    await db.commit()
    return {"success": True, "order_numero": order.numero, "total": int(order.total or 0), "phone": digits, "method": method}


@router.get("/webhook/meta")
async def verify_meta_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Handshaking de verificación requerido por Meta Developers al registrar el Webhook."""
    from api.src.tenants.models import Tenant

    mode = request.query_params.get("hub.mode")
    token = request.query_params.get("hub.verify_token")
    challenge = request.query_params.get("hub.challenge") or ""

    valid_tokens = {settings.meta_wa_verify_token}
    t_rows = (await db.execute(select(Tenant))).scalars().all()
    for t in t_rows:
        if isinstance(t.config, dict):
            tok = (t.config.get("meta_whatsapp") or {}).get("verify_token")
            if tok:
                valid_tokens.add(str(tok).strip())

    if mode == "subscribe" and token in valid_tokens:
        return PlainTextResponse(content=challenge, status_code=200)
    raise HTTPException(status_code=403, detail="Invalid Meta verify token")


@router.post("/webhook/meta")
async def receive_meta_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Recibe mensajes, reacciones y estados de entrega desde Meta Cloud API e integra en Chat en Vivo."""
    from datetime import timedelta
    from api.src.tenants.models import Tenant
    from sqlalchemy.orm.attributes import flag_modified

    raw_body = await request.body()
    try:
        payload = await request.json()
    except Exception:
        return {"status": "ignored", "detail": "Invalid JSON"}

    parsed = parse_meta_webhook_payload(payload)

    # Resolver tenant dueño del phone_number_id (o primer tenant activo)
    tenants = (await db.execute(select(Tenant).limit(20))).scalars().all()
    target_tenant = tenants[0] if tenants else None
    incoming_pn_ids = {
        str(x.get("phone_number_id") or "")
        for x in (parsed["messages"] + parsed["reactions"] + parsed["statuses"])
        if x.get("phone_number_id")
    }
    for t in tenants:
        if isinstance(t.config, dict):
            pn = str((t.config.get("meta_whatsapp") or {}).get("phone_number_id") or "")
            if pn and pn in incoming_pn_ids:
                target_tenant = t
                break

    meta_cfg = (target_tenant.config or {}).get("meta_whatsapp", {}) if target_tenant and isinstance(target_tenant.config, dict) else {}
    creds = resolve_meta_credentials(meta_cfg)
    sig_header = request.headers.get("X-Hub-Signature-256")
    if creds["app_secret"] and not verify_meta_signature(raw_body, sig_header, creds["app_secret"]):
        raise HTTPException(status_code=403, detail="Invalid Meta webhook signature")

    if not target_tenant:
        return {"status": "ignored", "detail": "No tenant"}

    now_utc = datetime.now(timezone.utc)
    processed_msgs = 0
    processed_statuses = 0

    for st in parsed["statuses"]:
        mid = st.get("message_id")
        st_name = str(st.get("status") or "").lower()
        if not mid:
            continue
        msg_obj = (await db.execute(select(WhatsAppMessage).where(WhatsAppMessage.message_id == mid).limit(1))).scalar_one_or_none()
        if msg_obj:
            if st_name in ("sent", "delivered", "read", "failed"):
                msg_obj.status = st_name
                processed_statuses += 1
        rec_obj = (await db.execute(select(WhatsAppCampaignRecipient).where(WhatsAppCampaignRecipient.message_id == mid).limit(1))).scalar_one_or_none() if hasattr(WhatsAppCampaignRecipient, "message_id") else None
        if rec_obj:
            if st_name == "delivered" and not rec_obj.delivered_at:
                rec_obj.delivered_at = now_utc
            elif st_name == "read" and not rec_obj.read_at:
                rec_obj.read_at = now_utc
            elif st_name == "failed" and st.get("error"):
                rec_obj.error_message = st["error"]

    for react in parsed["reactions"]:
        target_id = react.get("target_message_id")
        if not target_id:
            continue
        target_msg = (await db.execute(select(WhatsAppMessage).where(WhatsAppMessage.message_id == target_id).limit(1))).scalar_one_or_none()
        if target_msg:
            curr_reacts = dict(target_msg.reactions or {})
            reactor_key = react.get("from_phone") or "customer"
            emoji = react.get("emoji") or ""
            if emoji:
                curr_reacts[reactor_key] = emoji
            else:
                curr_reacts.pop(reactor_key, None)
            target_msg.reactions = curr_reacts
            flag_modified(target_msg, "reactions")

    for m in parsed["messages"]:
        clean_phone = m.get("from_phone")
        if not clean_phone:
            continue
        conv = await whatsapp_service.get_or_create_conversation(
            db, target_tenant.id, clean_phone, name=m.get("push_name") or clean_phone
        )
        sess = dict(conv.session_data or {})
        sess["channel"] = "meta_cloud"
        sess["meta_window_until"] = (now_utc + timedelta(hours=24)).isoformat()
        conv.session_data = sess
        flag_modified(conv, "session_data")

        if conv.handling_mode in ("human_pending", "human_active") or sess.get("human_takeover"):
            conv.unread_agent_count = (conv.unread_agent_count or 0) + 1

        reply_to_id = m.get("reply_to_message_id")
        reply_to_content = None
        if reply_to_id:
            quoted = (await db.execute(select(WhatsAppMessage.content).where(WhatsAppMessage.message_id == reply_to_id).limit(1))).scalar_one_or_none()
            if quoted:
                reply_to_content = quoted[:897] + "..." if len(quoted) > 900 else quoted
                m["reply_to_content"] = reply_to_content

        inbound_msg = WhatsAppMessage(
            tenant_id=target_tenant.id,
            conversation_id=conv.id,
            direction=MessageDirection.inbound,
            content=m.get("content") or "",
            message_id=m.get("message_id"),
            media_type=m.get("media_type"),
            status=MessageStatus.delivered,
            sender_type="customer",
            sender_name=m.get("push_name") or clean_phone,
            reply_to_message_id=reply_to_id,
            reply_to_content=reply_to_content,
        )
        db.add(inbound_msg)
        conv.last_message_at = now_utc
        await db.flush()
        processed_msgs += 1

        # Opt-out automático ES/PT-BR ("BAJA" / "SAIR") aislado en savepoint
        msg_txt = (m.get("content") or "").strip()
        if re.match(r"^\s*(baja|sair|stop)\s*[!.]*\s*$", msg_txt, re.IGNORECASE):
            try:
                from api.src.customers.models import Customer
                from api.src.companies.models import Company
                async with db.begin_nested():
                    tail = clean_phone[-8:] if len(clean_phone) >= 8 else clean_phone
                    cust_rows = (
                        await db.execute(
                            select(Customer).where(
                                Customer.company_id.in_(
                                    select(Company.id).where(Company.tenant_id == target_tenant.id)
                                ),
                                Customer.telefono.ilike(f"%{tail}%"),
                            )
                        )
                    ).scalars().all()
                    for c_row in cust_rows:
                        c_row.whatsapp_valido = False
            except Exception as opt_exc:
                logger.warning(f"No se pudo procesar opt-out para {clean_phone}: {opt_exc}")

        # Respuesta interactiva de ExtraBot Oficial (Opción 2 Pura, Anuncios IG/FB, ES/PT y buscador de precios)
        try:
            async with db.begin_nested():
                await _handle_meta_extrabot_inbound(db, target_tenant.id, conv, m, meta_cfg)
        except Exception as bot_exc:
            logger.error(f"Error en ExtraBot Oficial Meta para {clean_phone}: {bot_exc}")

    await db.commit()

    # Reenvío fan-out asíncrono hacia el Inbox de IntelliZapp sin bloquear respuesta a Meta
    fwd_url = (getattr(settings, "intellizapp_webhook_forward_url", "") or "").strip()
    if fwd_url and (parsed["messages"] or parsed["statuses"]):
        import asyncio

        async def _forward_to_intellizapp(body_dict: dict, target_url: str) -> None:
            try:
                async with httpx.AsyncClient(timeout=8.0) as client:
                    await client.post(target_url, json=body_dict)
            except Exception as fwd_exc:
                logger.warning(f"Reenvío Meta webhook a IntelliZapp falló: {fwd_exc}")

        asyncio.create_task(_forward_to_intellizapp(payload, fwd_url))

    return {"status": "ok", "messages": processed_msgs, "statuses": processed_statuses}

