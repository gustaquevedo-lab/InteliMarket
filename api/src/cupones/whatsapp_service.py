"""Evolution API WhatsApp Gateway Service for Cupones Sorteo"""

import httpx
import logging
from typing import Optional, Dict, Any
from api.src.config import settings

logger = logging.getLogger("cupones.whatsapp")


from api.src.whatsapp.evolution_client import evolution_client, normalize_phone_e164


async def send_cupon_whatsapp_confirmation(
    telefono: str,
    nombre: str,
    nro_ticket: str,
    cantidad_cupones: int,
    nombre_fantasia: str = "Extra Supermercado",
    template: Optional[str] = None,
    sorteo_nombre: Optional[str] = None,
    db: Any = None,
    company_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Envía mensaje humanizado de confirmación de cupones vía Evolution API,
    resolviendo prioritariamente la plantilla oficial 'cupon.sorteo' configurada por el usuario.
    """
    plural_cupon = "cupón" if cantidad_cupones == 1 else "cupones"
    sorteo_txt = sorteo_nombre or "GRAN SORTEO DE FIN DE AÑO"

    resolved_template = template
    if db and company_id:
        try:
            from uuid import UUID
            from api.src.whatsapp.service import get_wa_template
            official_tmpl = await get_wa_template(db, UUID(str(company_id)), "cupon.sorteo")
            if official_tmpl and official_tmpl.strip():
                resolved_template = official_tmpl
        except Exception as e:
            logger.warning(f"No se pudo consultar get_wa_template para cupones: {e}")

    if resolved_template and resolved_template.strip():
        from api.src.whatsapp.service import format_wa_template
        mensaje = format_wa_template(
            resolved_template,
            nombre=nombre.strip(),
            cliente=nombre.strip(),
            cantidad=f"{cantidad_cupones} {plural_cupon}",
            cupones_generados=str(cantidad_cupones),
            sorteo=sorteo_txt,
            campana_sorteo=sorteo_txt,
            ticket=nro_ticket,
            numero=nro_ticket,
            empresa=nombre_fantasia,
        )
    else:
        mensaje = (
            f"🎟️ *¡Sumaste cupones para el GRAN SORTEO DE FIN DE AÑO!*\n\n"
            f"¡Hola *{nombre.strip()}*! 👋\n"
            f"Registramos exitosamente *{cantidad_cupones} {plural_cupon}* con tu Ticket *#{nro_ticket}* en *{nombre_fantasia}*.\n"
            f"🏆 Participás automáticamente del *GRAN SORTEO DE FIN DE AÑO*.\n\n"
            f"🛒 ¡Muchas gracias por tu compra y mucha suerte! 🍀✨"
        )

    res = await evolution_client.send_text_message(telefono, mensaje)
    if res.get("success"):
        logger.info(f"WhatsApp de cupón enviado a {telefono} (Ticket #{nro_ticket})")
        return {"success": True, "status": "enviado", "response": res.get("data")}
    else:
        logger.warning(f"Fallo al enviar WhatsApp de cupón a {telefono}: {res.get('detail')}")
        return res
