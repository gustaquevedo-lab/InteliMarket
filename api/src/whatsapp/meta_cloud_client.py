"""
Cliente ligero para Meta WhatsApp Cloud API (Modo Híbrido junto a Evolution API).
InteliMarket — Extra Supermercado
"""

import hashlib
import hmac
import logging
import re
from typing import Any, Dict, List, Optional

import httpx

from api.src.config import settings

logger = logging.getLogger("meta_whatsapp_cloud")


def _digits_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", str(phone or ""))
    if digits.startswith("09") and len(digits) == 10:
        digits = "595" + digits[1:]
    return digits


def resolve_meta_credentials(cfg_override: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """Combina credenciales de Tenant.config['meta_whatsapp'] con fallback a .env/Settings."""
    ov = cfg_override if isinstance(cfg_override, dict) else {}
    return {
        "access_token": str(ov.get("access_token") or settings.meta_wa_access_token or "").strip(),
        "phone_number_id": str(ov.get("phone_number_id") or settings.meta_wa_phone_number_id or "").strip(),
        "waba_id": str(ov.get("waba_id") or settings.meta_wa_waba_id or "").strip(),
        "verify_token": str(ov.get("verify_token") or settings.meta_wa_verify_token or "extra_supermercado_meta_verify").strip(),
        "app_secret": str(ov.get("app_secret") or settings.meta_wa_app_secret or "").strip(),
        "api_version": str(ov.get("api_version") or settings.meta_wa_api_version or "v21.0").strip(),
    }


def is_meta_configured(cfg_override: Optional[Dict[str, Any]] = None) -> bool:
    creds = resolve_meta_credentials(cfg_override)
    return bool(creds["access_token"] and creds["phone_number_id"])


def verify_meta_signature(raw_body: bytes, signature_header: Optional[str], app_secret: str) -> bool:
    """Valida X-Hub-Signature-256 enviado por Meta Webhooks."""
    if not app_secret:
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    received = signature_header.split("=", 1)[1].strip()
    return hmac.compare_digest(expected.lower(), received.lower())


def parse_meta_webhook_payload(payload: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """Normaliza eventos entrantes de Meta Cloud API a mensajes, reacciones y estados."""
    messages: List[Dict[str, Any]] = []
    reactions: List[Dict[str, Any]] = []
    statuses: List[Dict[str, Any]] = []

    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            metadata = value.get("metadata") or {}
            phone_number_id = str(metadata.get("phone_number_id") or "")

            contacts_map: Dict[str, str] = {}
            for c in value.get("contacts") or []:
                wa_id = str(c.get("wa_id") or "")
                profile_name = str((c.get("profile") or {}).get("name") or "")
                if wa_id:
                    contacts_map[wa_id] = profile_name

            for st in value.get("statuses") or []:
                errors = st.get("errors") or []
                err_msg = None
                if errors and isinstance(errors, list):
                    e0 = errors[0] or {}
                    err_msg = e0.get("title") or e0.get("message") or str(e0)
                statuses.append({
                    "message_id": st.get("id"),
                    "status": st.get("status"),
                    "recipient_id": st.get("recipient_id"),
                    "timestamp": st.get("timestamp"),
                    "error": err_msg,
                    "phone_number_id": phone_number_id,
                })

            for m in value.get("messages") or []:
                m_type = m.get("type") or "text"
                from_phone = _digits_phone(m.get("from") or "")
                push_name = contacts_map.get(from_phone) or contacts_map.get(str(m.get("from") or "")) or from_phone
                msg_id = m.get("id")
                ctx = m.get("context") or {}
                reply_to_id = ctx.get("id")

                if m_type == "reaction":
                    react = m.get("reaction") or {}
                    reactions.append({
                        "from_phone": from_phone,
                        "target_message_id": react.get("message_id"),
                        "emoji": react.get("emoji") or "",
                        "phone_number_id": phone_number_id,
                    })
                    continue

                content = ""
                media_type = None
                button_id = None
                order_items = None
                flow_data = None
                location_data = None
                referral = m.get("referral") if isinstance(m.get("referral"), dict) else None
                if m_type == "text":
                    content = str((m.get("text") or {}).get("body") or "")
                elif m_type == "button":
                    btn = m.get("button") or {}
                    content = str(btn.get("text") or btn.get("payload") or "")
                    button_id = str(btn.get("payload") or btn.get("text") or "").strip()
                elif m_type == "interactive":
                    inter = m.get("interactive") or {}
                    if inter.get("type") == "nfm_reply" or inter.get("nfm_reply"):
                        import json as _json
                        nfm = inter.get("nfm_reply") or {}
                        raw_resp = nfm.get("response_json") or "{}"
                        try:
                            flow_data = _json.loads(raw_resp) if isinstance(raw_resp, str) else raw_resp
                        except Exception:
                            flow_data = {}
                        doc_preview = (flow_data or {}).get("documento") or ""
                        content = f"💳 Formulario Extra Club completado ({doc_preview})".strip()
                        button_id = "nfm_extraclub_submit"
                    else:
                        b_rep = inter.get("button_reply") or {}
                        l_rep = inter.get("list_reply") or {}
                        content = str(b_rep.get("title") or l_rep.get("title") or b_rep.get("id") or l_rep.get("id") or "")
                        button_id = str(b_rep.get("id") or l_rep.get("id") or content).strip()
                elif m_type == "order":
                    ord_obj = m.get("order") or {}
                    order_items = ord_obj.get("product_items") or []
                    content = f"🛒 Pedido de Catálogo WhatsApp ({len(order_items)} ítem(s))"
                elif m_type in ("image", "video", "audio", "document", "sticker"):
                    media_obj = m.get(m_type) or {}
                    media_type = m_type
                    caption = str(media_obj.get("caption") or "").strip()
                    labels = {"image": "📷 Imagen", "video": "🎬 Video", "audio": "🎵 Audio", "document": "📄 Documento", "sticker": "💟 Sticker"}
                    content = caption or labels.get(m_type, f"[{m_type}]")
                elif m_type == "location":
                    loc = m.get("location") or {}
                    location_data = {
                        "latitude": loc.get("latitude"),
                        "longitude": loc.get("longitude"),
                        "name": str(loc.get("name") or "").strip(),
                        "address": str(loc.get("address") or "").strip(),
                    }
                    content = f"📍 Ubicación: {loc.get('name') or ''} ({loc.get('latitude')}, {loc.get('longitude')})".strip()
                    media_type = "location"
                else:
                    content = f"[{m_type}]"

                messages.append({
                    "message_id": msg_id,
                    "from_phone": from_phone,
                    "push_name": push_name,
                    "content": content,
                    "message_type": m_type,
                    "button_id": button_id,
                    "flow_data": flow_data,
                    "location": location_data,
                    "referral": referral,
                    "order_items": order_items,
                    "media_type": media_type,
                    "reply_to_message_id": reply_to_id,
                    "phone_number_id": phone_number_id,
                })

    return {"messages": messages, "reactions": reactions, "statuses": statuses}


class MetaCloudClient:
    """Cliente async para Meta Graph API (WhatsApp Business Cloud API)."""

    def _base_url(self, creds: Dict[str, str]) -> str:
        return f"https://graph.facebook.com/{creds['api_version']}"

    def _headers(self, creds: Dict[str, str]) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {creds['access_token']}",
            "Content-Type": "application/json",
        }

    async def get_status(self, cfg_override: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        creds = resolve_meta_credentials(cfg_override)
        if not creds["access_token"] or not creds["phone_number_id"]:
            return {
                "configured": False,
                "connected": False,
                "state": "unconfigured",
                "display_phone_number": None,
                "verified_name": None,
                "quality_rating": None,
            }
        url = f"{self._base_url(creds)}/{creds['phone_number_id']}?fields=display_phone_number,verified_name,quality_rating,code_verification_status"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url, headers=self._headers(creds))
                data = resp.json()
                if resp.status_code != 200:
                    err = (data.get("error") or {}).get("message") or resp.text
                    return {
                        "configured": True,
                        "connected": False,
                        "state": "error",
                        "detail": err,
                    }
                return {
                    "configured": True,
                    "connected": True,
                    "state": "open",
                    "display_phone_number": data.get("display_phone_number"),
                    "verified_name": data.get("verified_name"),
                    "quality_rating": data.get("quality_rating"),
                }
        except Exception as exc:
            logger.warning(f"Error consultando estado Meta Cloud API: {exc}")
            return {
                "configured": True,
                "connected": False,
                "state": "error",
                "detail": str(exc),
            }

    async def send_text_message(
        self,
        phone: str,
        text_body: str,
        cfg_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        creds = resolve_meta_credentials(cfg_override)
        if not creds["access_token"] or not creds["phone_number_id"]:
            return {"success": False, "status": "unconfigured", "detail": "Meta Cloud API no configurado aún"}
        to_phone = _digits_phone(phone)
        if len(to_phone) < 8:
            return {"success": False, "status": "invalid_phone", "detail": "Teléfono inválido"}
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone,
            "type": "text",
            "text": {"preview_url": True, "body": text_body},
        }
        return await self._post_message(creds, payload)

    async def send_template_message(
        self,
        phone: str,
        template_name: str,
        language_code: str = "es",
        body_params: Optional[List[str]] = None,
        header_image_url: Optional[str] = None,
        header_media_id: Optional[str] = None,
        lto_expiration_ms: Optional[int] = None,
        cfg_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        creds = resolve_meta_credentials(cfg_override)
        if not creds["access_token"] or not creds["phone_number_id"]:
            return {"success": False, "status": "unconfigured", "detail": "Meta Cloud API no configurado aún"}
        to_phone = _digits_phone(phone)
        if len(to_phone) < 8:
            return {"success": False, "status": "invalid_phone", "detail": "Teléfono inválido"}
        components: List[Dict[str, Any]] = []
        if header_media_id:
            components.append({
                "type": "header",
                "parameters": [{"type": "image", "image": {"id": str(header_media_id)}}],
            })
        elif header_image_url:
            components.append({
                "type": "header",
                "parameters": [{"type": "image", "image": {"link": str(header_image_url)}}],
            })
        if body_params:
            components.append({
                "type": "body",
                "parameters": [{"type": "text", "text": str(p)} for p in body_params],
            })
        if lto_expiration_ms:
            components.append({
                "type": "limited_time_offer",
                "parameters": [
                    {
                        "type": "limited_time_offer",
                        "limited_time_offer": {"expiration_time_ms": int(lto_expiration_ms)},
                    }
                ],
            })
        payload: Dict[str, Any] = {
            "messaging_product": "whatsapp",
            "to": to_phone,
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": language_code},
            },
        }
        if components:
            payload["template"]["components"] = components
        return await self._post_message(creds, payload)

    async def upload_media(
        self,
        file_bytes: bytes,
        mime_type: str = "image/png",
        filename: str = "tarjeta_extra_club.png",
        cfg_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Sube imagen/PDF binario a Meta Cloud Media API y devuelve media_id."""
        creds = resolve_meta_credentials(cfg_override)
        if not creds["access_token"] or not creds["phone_number_id"]:
            return {"success": False, "detail": "Meta Cloud API no configurado"}
        url = f"{self._base_url(creds)}/{creds['phone_number_id']}/media"
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {creds['access_token']}"},
                    data={"messaging_product": "whatsapp", "type": mime_type},
                    files={"file": (filename, file_bytes, mime_type)},
                )
                data = resp.json()
                if resp.status_code not in (200, 201) or not data.get("id"):
                    err = (data.get("error") or {}).get("message") or resp.text
                    return {"success": False, "detail": err, "data": data}
                return {"success": True, "media_id": str(data["id"])}
        except Exception as exc:
            logger.error(f"Error subiendo media a Meta Cloud API: {exc}")
            return {"success": False, "detail": str(exc)}

    async def send_document_message(
        self,
        phone: str,
        media_id: str,
        filename: str,
        caption: Optional[str] = None,
        cfg_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Envía un documento PDF oficial (ej. Factura Autoimpresor 001-020-XXXXXXX) dentro de la ventana de 24h."""
        creds = resolve_meta_credentials(cfg_override)
        if not creds["access_token"] or not creds["phone_number_id"]:
            return {"success": False, "detail": "Meta Cloud API no configurado"}
        to_phone = _digits_phone(phone)
        doc_obj: Dict[str, Any] = {
            "id": str(media_id),
            "filename": filename[:120],
        }
        if caption:
            doc_obj["caption"] = caption[:1024]
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone,
            "type": "document",
            "document": doc_obj,
        }
        return await self._post_message(creds, payload)

    async def send_catalog_message(
        self,
        phone: str,
        body_text: str,
        footer_text: Optional[str] = None,
        thumbnail_product_retailer_id: Optional[str] = None,
        cfg_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Envía mensaje interactivo nativo de Catálogo WhatsApp (a $0 dentro de ventana de 24h)."""
        creds = resolve_meta_credentials(cfg_override)
        if not creds["access_token"] or not creds["phone_number_id"]:
            return {"success": False, "status": "unconfigured", "detail": "Meta Cloud API no configurado aún"}
        to_phone = _digits_phone(phone)
        if len(to_phone) < 8:
            return {"success": False, "status": "invalid_phone", "detail": "Teléfono inválido"}
        action: Dict[str, Any] = {"name": "catalog_message"}
        if thumbnail_product_retailer_id:
            action["parameters"] = {"thumbnail_product_retailer_id": str(thumbnail_product_retailer_id)}
        interactive: Dict[str, Any] = {
            "type": "catalog_message",
            "body": {"text": body_text[:1024]},
            "action": action,
        }
        if footer_text:
            interactive["footer"] = {"text": footer_text[:60]}
        payload: Dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone,
            "type": "interactive",
            "interactive": interactive,
        }
        return await self._post_message(creds, payload)

    async def send_interactive_buttons(
        self,
        phone: str,
        body_text: str,
        buttons: List[Dict[str, str]],
        header_text: Optional[str] = None,
        footer_text: Optional[str] = None,
        header_image_media_id: Optional[str] = None,
        cfg_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Envía mensaje interactivo con hasta 3 botones (soporta imagen HD en cabecera para Opción C)."""
        creds = resolve_meta_credentials(cfg_override)
        if not creds["access_token"] or not creds["phone_number_id"]:
            return {"success": False, "status": "unconfigured", "detail": "Meta Cloud API no configurado"}
        to_phone = _digits_phone(phone)
        if len(to_phone) < 8:
            return {"success": False, "status": "invalid_phone", "detail": "Teléfono inválido"}

        action_buttons = []
        for idx, b in enumerate((buttons or [])[:3]):
            btn_id = str(b.get("id") or f"btn_{idx + 1}")[:256]
            btn_title = str(b.get("title") or "Opción")[:20]
            action_buttons.append({
                "type": "reply",
                "reply": {"id": btn_id, "title": btn_title},
            })

        interactive: Dict[str, Any] = {
            "type": "button",
            "body": {"text": body_text[:1024]},
            "action": {"buttons": action_buttons},
        }
        if header_image_media_id:
            interactive["header"] = {"type": "image", "image": {"id": header_image_media_id}}
        elif header_text:
            interactive["header"] = {"type": "text", "text": header_text[:60]}
        if footer_text:
            interactive["footer"] = {"text": footer_text[:60]}

        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone,
            "type": "interactive",
            "interactive": interactive,
        }
        return await self._post_message(creds, payload)

    async def send_flow_message(
        self,
        phone: str,
        flow_id: str,
        body_text: str,
        cta_text: str,
        screen_id: str,
        header_text: Optional[str] = None,
        mode: str = "published",
        cfg_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Abre un formulario nativo WhatsApp Flow dentro del chat."""
        creds = resolve_meta_credentials(cfg_override)
        if not creds["access_token"] or not creds["phone_number_id"]:
            return {"success": False, "detail": "Meta Cloud API no configurado"}
        to_phone = _digits_phone(phone)
        interactive: Dict[str, Any] = {
            "type": "flow",
            "body": {"text": body_text[:1024]},
            "footer": {"text": "Extra Supermercado · Extra Club"},
            "action": {
                "name": "flow",
                "parameters": {
                    "flow_message_version": "3",
                    "flow_token": f"extraclub_{to_phone}",
                    "flow_id": str(flow_id),
                    "flow_cta": cta_text[:20],
                    "flow_action": "navigate",
                    "mode": mode,
                    "flow_action_payload": {"screen": screen_id},
                },
            },
        }
        if header_text:
            interactive["header"] = {"type": "text", "text": header_text[:60]}
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone,
            "type": "interactive",
            "interactive": interactive,
        }
        return await self._post_message(creds, payload)

    async def send_lto_template_message(
        self,
        phone: str,
        template_name: str,
        language_code: str,
        body_params: List[str],
        expiration_time_ms: int,
        header_image_url: str = "https://superextra.com.py/og_landing.jpg",
        cfg_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Envía plantilla MARKETING con Reloj Regresivo en Vivo (Limited-Time Offer)."""
        creds = resolve_meta_credentials(cfg_override)
        if not creds["access_token"] or not creds["phone_number_id"]:
            return {"success": False, "status": "unconfigured", "detail": "Meta Cloud API no configurado"}
        to_phone = _digits_phone(phone)
        if len(to_phone) < 8:
            return {"success": False, "status": "invalid_phone", "detail": "Teléfono inválido"}

        components: List[Dict[str, Any]] = [
            {
                "type": "header",
                "parameters": [{"type": "image", "image": {"link": header_image_url}}],
            },
            {
                "type": "limited_time_offer",
                "parameters": [
                    {
                        "type": "limited_time_offer",
                        "limited_time_offer": {"expiration_time_ms": int(expiration_time_ms)},
                    }
                ],
            },
            {
                "type": "body",
                "parameters": [{"type": "text", "text": str(p)} for p in body_params],
            },
        ]
        payload = {
            "messaging_product": "whatsapp",
            "to": to_phone,
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": language_code},
                "components": components,
            },
        }
        return await self._post_message(creds, payload)

    async def send_location_request(
        self,
        phone: str,
        body_text: str,
        cfg_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Solicita al cliente su ubicación GPS con el botón nativo de WhatsApp."""
        creds = resolve_meta_credentials(cfg_override)
        if not creds["access_token"] or not creds["phone_number_id"]:
            return {"success": False, "status": "unconfigured", "detail": "Meta Cloud API no configurado"}
        to_phone = _digits_phone(phone)
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone,
            "type": "interactive",
            "interactive": {
                "type": "location_request_message",
                "body": {"text": body_text[:1024]},
                "action": {"name": "send_location"},
            },
        }
        return await self._post_message(creds, payload)

    async def _post_message(self, creds: Dict[str, str], payload: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self._base_url(creds)}/{creds['phone_number_id']}/messages"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, headers=self._headers(creds), json=payload)
                data = resp.json()
                if resp.status_code not in (200, 201):
                    err = (data.get("error") or {}).get("message") or resp.text
                    return {"success": False, "status": "meta_error", "detail": err, "data": data}
                msgs = data.get("messages") or []
                msg_id = msgs[0].get("id") if msgs else None
                return {"success": True, "provider": "meta_cloud", "message_id": msg_id, "data": data}
        except Exception as exc:
            logger.error(f"Error enviando mensaje Meta Cloud API: {exc}")
            return {"success": False, "status": "network_error", "detail": str(exc)}

    async def list_templates(self, cfg_override: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        creds = resolve_meta_credentials(cfg_override)
        if not creds["access_token"] or not creds["waba_id"]:
            return {"configured": False, "items": []}
        url = f"{self._base_url(creds)}/{creds['waba_id']}/message_templates?fields=name,status,category,language,components&limit=50"
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get(url, headers=self._headers(creds))
                data = resp.json()
                if resp.status_code != 200:
                    err = (data.get("error") or {}).get("message") or resp.text
                    return {"configured": True, "error": err, "items": []}
                return {"configured": True, "items": data.get("data") or []}
        except Exception as exc:
            return {"configured": True, "error": str(exc), "items": []}

    async def create_template(
        self,
        name: str,
        category: str,
        language: str,
        body_text: str,
        examples: Optional[List[str]] = None,
        cfg_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        creds = resolve_meta_credentials(cfg_override)
        if not creds["access_token"] or not creds["waba_id"]:
            return {"success": False, "detail": "Falta WABA_ID o Access Token de Meta"}
        slug_name = re.sub(r"[^a-z0-9_]", "_", name.strip().lower()).strip("_")
        body_comp: Dict[str, Any] = {"type": "BODY", "text": body_text}
        if examples:
            body_comp["example"] = {"body_text": [examples]}
        payload = {
            "name": slug_name,
            "category": category.upper(),
            "language": language,
            "components": [body_comp],
        }
        url = f"{self._base_url(creds)}/{creds['waba_id']}/message_templates"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, headers=self._headers(creds), json=payload)
                data = resp.json()
                if resp.status_code not in (200, 201):
                    err = (data.get("error") or {}).get("message") or resp.text
                    return {"success": False, "detail": err, "data": data}
                return {"success": True, "data": data, "name": slug_name}
        except Exception as exc:
            return {"success": False, "detail": str(exc)}


meta_cloud_client = MetaCloudClient()
