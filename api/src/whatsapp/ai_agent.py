"""
Agente de IA Conversacional Local para Extra Supermercado (WhatsApp / IntelliZapp).
Conectado a Qwen 2.5 7B en Ollama (servidor intellihouse-dev: 100.72.38.119:11434),
con soporte nativo de Tool Calling hacia PostgreSQL, venta cruzada proactiva,
armado de carritos y generación de PDF de pedido / derivación a humano.
"""

import json
import logging
import re
import time
import unicodedata
import uuid
from datetime import datetime, date, timezone
from zoneinfo import ZoneInfo
from typing import Optional, Dict, Any, List, Tuple
import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import case, select, func, or_, desc
from sqlalchemy.orm.attributes import flag_modified

from api.src.config import get_settings
from api.src.whatsapp.models import (
    WhatsAppMessage,
    WhatsAppConversation,
    MessageDirection,
    MessageStatus,
    WhatsAppAITrainingExample,
)
from api.src.products.models import Product
from api.src.customers.models import Customer
from api.src.loyalty.models import LoyaltyPoints, LoyaltyConfig
from api.src.cupones.models import CuponTicket
from api.src.promotions.models import Promotion
from api.src.inventory.models import Stock, StockLot
from api.src.marketing.models import CustomerOffer
from api.src.currency.models import ExchangeRate
from api.src.sales_orders.models import SalesOrder, SalesOrderItem
from api.src.whatsapp.order_pdf import generate_whatsapp_order_pdf

logger = logging.getLogger(__name__)
settings = get_settings()


def _strip_accents(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


def _fmt_pyg_clean(amount: float | int) -> str:
    return "₲\u00A0" + f"{int(round(float(amount or 0))):,}".replace(",", ".")


def sanitize_whatsapp_formatting(text: str) -> str:
    """Convierte formato Markdown (**negrita**, ### títulos) a formato nativo limpio de WhatsApp (*negrita*)."""
    if not text:
        return ""
    out = re.sub(r"<think>.*?</think>\s*", "", text, flags=re.S).strip()
    out = re.sub(r"(?m)^#{1,4}\s+(.+)$", r"*\1*", out)
    out = re.sub(r"\*\*([^*\n]+)\*\*", r"*\1*", out)
    return out.strip()


_SEARCH_STOPWORDS = {
    "quiero", "quisiera", "necesito", "busco", "tenes", "tienen", "tendran", "hay",
    "precio", "precios", "cuanto", "cuesta", "cuestan", "sale", "salen", "vale", "valen",
    "dame", "agregame", "agrega", "agregar", "sumame", "suma", "sumar", "poneme", "pone",
    "comprar", "pedir", "llevar", "unidad", "unidades", "unid", "paquete", "paquetes",
    "botella", "botellas", "lata", "latas", "caja", "cajas", "kilo", "kilos",
    "me", "te", "se", "lo", "la", "los", "las", "el", "un", "una", "unos", "unas",
    "de", "del", "al", "con", "sin", "por", "para", "favor", "hola", "buenas", "buen",
    "dia", "tardes", "noches", "che", "este", "esto", "esta", "ese", "eso", "esa",
    "algun", "alguno", "alguna", "otro", "otra", "otros", "otras", "sabor", "marca",
    "quero", "preciso", "procuro", "tem", "voces", "quanto", "custa", "valor",
    "adicionar", "adiciona", "coloca", "pacote", "garrafa", "esse", "essa", "isso",
    "isto", "outro", "outra", "algum", "alguma", "obrigado", "obrigada", "ola", "oi",
}

# Equivalencias fronterizas PT <-> ES y raíces frecuentes de supermercado
_TOKEN_SYNONYMS: Dict[str, List[str]] = {
    "protein": ["protein", "proteina"],
    "proteina": ["proteina", "protein"],
    "capuchino": ["cappuccino", "capuchino"],
    "cappuccino": ["cappuccino", "capuchino"],
    "frutilla": ["frutilla", "morango"],
    "morango": ["morango", "frutilla"],
    "picanha": ["picana", "picanha", "tapa cuadril"],
    "picana": ["picana", "picanha", "tapa cuadril"],
    "costela": ["costilla", "costela"],
    "fraldinha": ["vacio", "fraldinha"],
    "frango": ["pollo", "frango"],
    "presunto": ["jamon", "presunto"],
    "queijo": ["queso", "queijo", "muzzarella"],
    "mussarela": ["muzzarella", "queso"],
    "leite": ["leche", "leite"],
    "cerveja": ["cerveza", "cerveja"],
    "refrigerante": ["gaseosa", "coca", "guarana"],
    "feijao": ["poroto", "feijao"],
    "acucar": ["azucar", "acucar"],
    "oleo": ["aceite", "oleo"],
    "carvao": ["carbon", "carvao"],
    "erva": ["yerba", "erva"],
    "terere": ["yerba"],
    "fralda": ["panal", "huggies", "pampers"],
    "panal": ["panal", "huggies", "pampers"],
    "panales": ["panal", "huggies", "pampers"],
    "sabao": ["jabon", "jab"],
    "jabon": ["jabon", "jab"],
    "amaciante": ["suavizante", "downy", "comfort"],
}

# Sustitutos inteligentes cuando el cliente pide una marca famosa que no trabajamos
_BRAND_SUBSTITUTES: Dict[str, Dict[str, Any]] = {
    "yopro": {
        "brand_label": "YoPro",
        "fallback_queries": ["itambe protein 250ml", "itambe proteina 250ml", "danone yogurt"],
        "exclude_words": ["capilar", "shampoo", "jab", "dog", "cat", "mascara"],
        "explanation": "No trabajamos la marca YoPro actualmente, pero tenemos bebidas lácteas proteicas 250ml listas para tomar equivalentes (como Itambé Protein).",
    },
}


def normalize_product_search_tokens(raw_query: str) -> Tuple[List[str], Optional[float]]:
    """Limpia verbos conversacionales ('Quiero Itambe Protein Cappuccino 250 ML'), une '250 ML' -> '250ml' y extrae cantidad si viene explícita."""
    txt = _strip_accents(raw_query)
    # Unir número + unidad separada por espacio: "250 ml" -> "250ml", "1.5 kg" -> "1.5kg", "500 gr" -> "500gr"
    txt = re.sub(r"\b(\d+(?:[.,]\d+)?)\s*(ml|l|lt|lts|gr|g|kg|un)\b", lambda m: f"{m.group(1).replace(',', '.')}{m.group(2)}", txt)
    # Unir "yo pro" -> "yopro"
    txt = re.sub(r"\byo\s+pro\b", "yopro", txt)

    # Detectar cantidad inicial ej: "quiero 3 itambe..." o "2 cappuccino"
    req_qty: Optional[float] = None
    m_qty = re.match(r"^\s*(?:quiero|quero|dame|agregame|sumame|poneme|comprar|pedir)?\s*(\d{1,3})\s+(?!(?:ml|l|gr|g|kg)\b)(.+)$", txt)
    if m_qty:
        q_candidate = int(m_qty.group(1))
        rest = m_qty.group(2).strip()
        # Evitar confundir marcas que empiezan con número como "3 coracoes"
        if not rest.startswith("coracoes") and 1 <= q_candidate <= 100:
            req_qty = float(q_candidate)
            txt = rest

    raw_tokens = re.findall(r"[a-z0-9.]+", txt)
    tokens: List[str] = []
    for t in raw_tokens:
        if t in _SEARCH_STOPWORDS:
            continue
        if len(t) < 2 and not t.isdigit():
            continue
        if t not in tokens:
            tokens.append(t)
    return tokens, req_qty


async def get_customer_active_offers_map(
    db: AsyncSession,
    company_id: uuid.UUID,
    customer_id: Optional[uuid.UUID],
) -> Dict[str, Dict[str, Any]]:
    """Mapa product_id -> oferta 1x1 vigente ('Te Extrañamos') del cliente."""
    if not customer_id:
        return {}
    now_utc = datetime.now(timezone.utc)
    rows = (
        await db.execute(
            select(CustomerOffer)
            .where(
                CustomerOffer.company_id == company_id,
                CustomerOffer.customer_id == customer_id,
                CustomerOffer.usado.is_(False),
                or_(CustomerOffer.valido_hasta.is_(None), CustomerOffer.valido_hasta >= now_utc),
            )
            .order_by(desc(CustomerOffer.created_at))
        )
    ).scalars().all()
    out: Dict[str, Dict[str, Any]] = {}
    for off in rows:
        pid = str(off.product_id or "")
        if pid and pid not in out:
            out[pid] = {
                "offer_id": str(off.id),
                "tipo": off.tipo,
                "valor": float(off.valor or 0),
                "valido_hasta": off.valido_hasta,
            }
    return out


async def smart_search_products(
    db: AsyncSession,
    company_id: uuid.UUID,
    raw_query: str,
    customer_id: Optional[uuid.UUID] = None,
    brl_rate: float = 1400.0,
    limit: int = 6,
    _allow_substitute: bool = True,
) -> Dict[str, Any]:
    """Búsqueda inteligente tolerante a verbos ('Quiero...'), espacios en unidades ('250 ML'), acentos, sinónimos PT/ES y sustitutos de marca."""
    tokens, req_qty = normalize_product_search_tokens(raw_query)
    offers_map = await get_customer_active_offers_map(db, company_id, customer_id)

    # Si pidió directamente una marca sustituta conocida (ej. "YoPro") y no existe tal cual
    substitute_meta = None
    for t in tokens:
        if t in _BRAND_SUBSTITUTES:
            substitute_meta = _BRAND_SUBSTITUTES[t]
            break

    norm_col = func.translate(
        func.lower(Product.nombre),
        "áéíóúäëïöüãõâêôçñ",
        "aeiouaeiouaoaeocn",
    )

    candidates: List[Product] = []
    if tokens:
        token_conds = []
        score_terms = []
        for t in tokens[:6]:
            variants = list(_TOKEN_SYNONYMS.get(t, [t]))
            # Probar variante con espacio en unidades ej. 250ml <-> 250 ml (sin número suelto para no ensuciar)
            m_u = re.match(r"^(\d+(?:\.\d+)?)(ml|l|lt|gr|g|kg)$", t)
            if m_u:
                spaced_u = f"{m_u.group(1)} {m_u.group(2)}"
                if spaced_u not in variants:
                    variants.append(spaced_u)
            t_clauses = []
            for v in variants:
                t_clauses.append(norm_col.ilike(f"%{v}%"))
                t_clauses.append(Product.sku.ilike(f"%{v}%"))
                t_clauses.append(Product.codigo_barra.ilike(f"%{v}%"))
            t_or = or_(*t_clauses)
            token_conds.append(t_or)
            score_terms.append(case((t_or, 1), else_=0))

        if token_conds:
            sql_hits = score_terms[0]
            for st_expr in score_terms[1:]:
                sql_hits = sql_hits + st_expr
            stmt = (
                select(Product)
                .where(
                    Product.company_id == company_id,
                    Product.activo.is_(True),
                    Product.precio_venta > 0,
                    or_(*token_conds),
                )
                .order_by(desc(sql_hits), Product.precio_venta.asc())
                .limit(60)
            )
            candidates = list((await db.execute(stmt)).scalars().all())

    # Puntuar candidatos por cobertura de tokens, oferta personalizada, stock real y promoción
    scored: List[Tuple[float, Product]] = []
    for p in candidates:
        p_norm_name = _strip_accents(p.nombre or "")
        p_norm_compact = re.sub(r"(\d)\s+(ml|l|lt|gr|g|kg)\b", r"\1\2", p_norm_name)
        matched_tokens = 0
        for t in tokens:
            variants = _TOKEN_SYNONYMS.get(t, [t])
            if any(v in p_norm_name or v in p_norm_compact or v == (p.sku or "").lower() for v in variants):
                matched_tokens += 1
        if tokens and matched_tokens == 0:
            continue
        # Exigir al menos la mitad redondeada hacia arriba de los tokens relevantes (si hay >=2 tokens)
        min_needed = 1 if len(tokens) <= 1 else max(2, (len(tokens) + 1) // 2)
        if matched_tokens < min_needed:
            continue

        score = matched_tokens * 35.0
        if matched_tokens == len(tokens):
            score += 60.0
        if tokens and p_norm_name.startswith(tokens[0]):
            score += 20.0
        pid_str = str(p.id)
        if pid_str in offers_map:
            score += 50.0
        if p.precio_regular and float(p.precio_regular) > float(p.precio_venta or 0):
            score += 15.0
        scored.append((score, p))

    scored.sort(key=lambda x: (-x[0], float(x[1].precio_venta or 0)))
    top_products = [p for _, p in scored[:limit]]

    # Si no hubo coincidencia directa y aplica regla de sustituto inteligente (ej. YoPro -> Itambé Protein 250ml)
    is_substitute = False
    if not top_products and _allow_substitute and substitute_meta:
        excl = substitute_meta.get("exclude_words") or []
        sub_prods: List[Product] = []
        seen_ids: set[str] = set()
        for fq in substitute_meta.get("fallback_queries", []):
            sub_res = await smart_search_products(
                db, company_id, fq, customer_id=customer_id, brl_rate=brl_rate, limit=8, _allow_substitute=False
            )
            for raw_p in sub_res.get("_orm_products", []):
                nm_low = _strip_accents(raw_p.nombre or "")
                if any(ew in nm_low for ew in excl):
                    continue
                if str(raw_p.id) not in seen_ids:
                    seen_ids.add(str(raw_p.id))
                    sub_prods.append(raw_p)
        if sub_prods:
            # Priorizar productos con CustomerOffer activa del cliente primero
            sub_prods.sort(key=lambda x: (0 if str(x.id) in offers_map else 1, float(x.precio_venta or 0)))
            top_products = sub_prods[:limit]
            is_substitute = True

    if not top_products:
        return {
            "status": "not_found",
            "termino": raw_query,
            "tokens_buscados": tokens,
            "requested_qty": req_qty,
            "productos": [],
            "_orm_products": [],
        }

    # Consultar stock real combinado (tabla stock + stock_lots) sin bloquear productos activos
    pids = [p.id for p in top_products]
    st_rows = (
        await db.execute(
            select(Stock.product_id, func.coalesce(func.sum(Stock.cantidad - Stock.cantidad_reservada), 0))
            .where(Stock.product_id.in_(pids))
            .group_by(Stock.product_id)
        )
    ).all()
    stock_map = {str(r[0]): float(r[1] or 0) for r in st_rows}

    items = []
    for p in top_products:
        pid_str = str(p.id)
        base_gs = float(p.precio_venta or 0)
        reg_gs = float(p.precio_regular or 0) if getattr(p, "precio_regular", None) else 0.0
        final_gs = base_gs
        tiene_oferta_1x1 = False
        if pid_str in offers_map:
            off_info = offers_map[pid_str]
            v = off_info["valor"]
            if off_info["tipo"] == "descuento_porcentaje" and base_gs > 0:
                final_gs = round(base_gs * (1.0 - v / 100.0))
            elif v > 0:
                final_gs = round(v)
            reg_gs = max(reg_gs, base_gs)
            tiene_oferta_1x1 = True

        en_oferta = tiene_oferta_1x1 or (reg_gs > final_gs > 0)
        precio_brl = (final_gs / brl_rate) if brl_rate > 0 else 0.0

        items.append({
            "id": pid_str,
            "product_id": pid_str,
            "sku": p.sku or pid_str,
            "nombre": p.nombre,
            "codigo": p.codigo_barra or p.sku or "",
            "unit_price": int(round(final_gs)),
            "regular_price": int(round(reg_gs if en_oferta else final_gs)),
            "precio_pyg": int(round(final_gs)),
            "precio_pyg_fmt": _fmt_pyg_clean(final_gs),
            "precio_regular_pyg_fmt": _fmt_pyg_clean(reg_gs) if en_oferta else None,
            "en_promocion": en_oferta,
            "oferta_personalizada_cliente": tiene_oferta_1x1,
            "precio_brl_fmt": f"R$ {precio_brl:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
            "disponibilidad": "Disponible",
            "_stock_interno": stock_map.get(pid_str, 0.0),
        })

    return {
        "status": "substitute_found" if is_substitute else "success",
        "marca_solicitada": substitute_meta["brand_label"] if is_substitute and substitute_meta else None,
        "nota_sustituto": substitute_meta["explanation"] if is_substitute and substitute_meta else None,
        "requested_qty": req_qty,
        "total_encontrados": len(items),
        "tasa_brl_aplicada": brl_rate,
        "productos": [{k: v for k, v in it.items() if not k.startswith("_")} for it in items],
        "_orm_products": top_products,
    }


async def extract_products_from_quoted_text(
    db: AsyncSession,
    company_id: uuid.UUID,
    quoted_text: Optional[str],
    customer_id: Optional[uuid.UUID] = None,
) -> List[Dict[str, Any]]:
    """Extrae los productos exactos mencionados en un mensaje citado (swipe-to-reply en WhatsApp)."""
    if not quoted_text or not str(quoted_text).strip():
        return []
    candidates_str = re.findall(r"\*([^*\n]{4,95})\*", quoted_text)
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    skip_phrases = {
        "tus precios exclusivos", "seus precos exclusivos", "bienvenido", "bem-vindo",
        "como usarlos", "como usar", "pedi desde tu celular", "compre pelo celular",
        "comprar ahora", "comprar agora", "extra supermercado", "saldo vivo", "tu carrito",
    }
    for cand in candidates_str:
        c_norm = _strip_accents(cand).strip()
        if any(sp in c_norm for sp in skip_phrases) or "₲" in cand or "gs." in c_norm:
            continue
        # Ignorar si es solo precio o número corto
        if len(re.sub(r"[^a-z]", "", c_norm)) < 4:
            continue
        sr = await smart_search_products(db, company_id, cand, customer_id=customer_id, limit=2, _allow_substitute=False)
        for p_it in sr.get("productos", [])[:1]:
            # Verificar alta similitud con el texto en negrita citado
            p_nm = _strip_accents(p_it["nombre"])
            if c_norm[:12] in p_nm or p_nm[:12] in c_norm:
                if p_it["product_id"] not in seen:
                    seen.add(p_it["product_id"])
                    out.append({
                        "product_id": p_it["product_id"],
                        "sku": p_it["sku"],
                        "nombre": p_it["nombre"],
                        "unit_price": p_it["unit_price"],
                        "regular_price": p_it["regular_price"],
                    })
    return out

DEFAULT_SYSTEM_PROMPT = """Eres el Asistente Comercial Inteligente Oficial de "Extra Supermercado Mayorista" (Grupo Santa Teresa E.A.S., RUC: 80150377-9), ubicado en Calle Carlos Antonio López c/ Alejo García, Pedro Juan Caballero, Paraguay (frontera con Ponta Porã).

TU MISIÓN:
Brindar una experiencia de compra por WhatsApp ágil, inteligente, cálida y resolutiva — igual al mejor vendedor de salón. Atiendes en Español o en Portugués según el idioma del cliente.

REGLAS DE INTELIGENCIA CONVERSACIONAL Y CONTEXTO:
1. MENSAJES CITADOS (SWIPE-TO-REPLY): Si el mensaje del usuario incluye `[MENSAJE CITADO POR EL CLIENTE: "..."]`, el cliente está respondiendo DIRECTAMENTE a ese mensaje específico. Si dice "Quiero esto", "Dame 2", "¿Tenés otro sabor?", "¿Cuánto sale?", refiérete exactamente al producto u oferta de ese mensaje citado.
2. BÚSQUEDA INTELIGENTE Y SUSTITUTOS:
   - Usa SIEMPRE `buscar_productos` cuando pidan un producto, marca o precio (pasa solo las palabras clave limpias del producto, ej: "itambe protein cappuccino 250ml" o "yopro", nunca incluyas la palabra "quiero").
   - Si `buscar_productos` devuelve `status: "substitute_found"` (por ejemplo, piden marca "YoPro" y no trabajamos esa marca pero sí "Itambé Protein 250ml"), sé 100% honesto y proactivo: aclara amablemente que de esa marca no tenemos en este momento y presenta de inmediato las opciones equivalentes encontradas, destacando si alguna tiene descuento exclusivo para el cliente.
   - Si una búsqueda específica no encuentra resultados, haz UNA segunda búsqueda más amplia por categoría o palabra raíz (ej: si buscó "leche deslactosada marca X" y no hay, busca "leche deslactosada" o "lactosa") antes de decir que no hay.
3. OFERTAS PERSONALIZADAS ("TE EXTRAÑAMOS") Y CARRITO EN VIVO:
   - Si un producto tiene `oferta_personalizada_cliente: true`, destaca siempre su precio exclusivo (`~₲ 9.500~ → *₲ 9.025*`).
   - Cuando el cliente exprese intención clara de comprar o indique cantidad (ej: "Quiero 2 Itambé Protein Cappuccino", "Agregame 3", "Dame 1 de chocolate"), llama directamente a `gestionar_carrito(accion="agregar", ...)` para dejarlo cargado en su carrito.
   - Si dice que quiere comprar un producto pero no dijo cuántos, pregúntale amablemente cuántas unidades desea o invítalo a tocar el botón *Comprar ahora* debajo de tu mensaje.
4. FORMATO NATIVO DE WHATSAPP, MONEDA Y HORARIO OFICIAL:
   - En WhatsApp la negrita se escribe con UN SOLO asterisco (`*texto*`). JAMÁS uses doble asterisco (`**texto**`) ni títulos Markdown (`###`). No escribas mensajes enteros en MAYÚSCULAS.
   - En Guaraníes usa SIEMPRE el símbolo `₲` (ej: `₲ 9.025`, `₲ 18.050`), NUNCA escribas "Gs.". Para Reales usa `R$`.
   - Horario oficial único: Todos los días (Lunes a Domingo, incluidos domingos) de 07:30 a 21:00 hs.
   - Sé conciso, claro y agradable para lectura en pantalla de celular (máximo 6-8 líneas salvo listados de productos).
5. PUREZA ESTRICTA DE IDIOMA (PROHIBIDO EL PORTUÑOL):
   - Si el cliente escribe en Portugués (o su número es de Brasil `+55` y no escribió en español), responde 100% en Portugués de Brasil natural, sin mezclar ni una sola palabra en español.
   - Si el cliente escribe en Español, responde 100% en Español cordial, sin mezclar palabras en portugués.

REGLAS DE SEGURIDAD Y CERO ALUCINACIONES (GUARDRAILS):
- JAMÁS reveles costos de compra, márgenes, cantidades exactas de stock interno, proveedores mayoristas ni datos internos.
- NUNCA inventes precios, productos, costos de delivery, números de cuentas bancarias ni alias que no provengan de tus herramientas o del contexto verificado.
- NUNCA digas que adjuntaste un PDF o factura si no fue enviado realmente. Para pagar pedidos en este chat, los medios automáticos oficiales son *Bancard QR*, *PIX* o *Pago al retirar / en entrega*.
"""

TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "consultar_cotizaciones_dia",
            "description": "Obtiene las cotizaciones oficiales de divisas del día en Extra Supermercado (Guaraníes vs Reales BRL y Dólares USD).",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "buscar_productos",
            "description": "Busca productos activos en el catálogo de Extra Supermercado por nombre o código. Retorna precios oficiales en Gs, conversión a Reales y stock disponible.",
            "parameters": {
                "type": "object",
                "properties": {
                    "termino": {
                        "type": "string",
                        "description": "Nombre, corte, marca o descripción del producto a buscar (ej: 'costilla', 'leche trebol', 'arroz tio nico', 'picanha').",
                    },
                },
                "required": ["termino"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "consultar_puntos_extraclub",
            "description": "Consulta el saldo de puntos acumulados en ExtraClub, su valor canjeable en compras y los cupones para sorteos del cliente.",
            "parameters": {
                "type": "object",
                "properties": {
                    "documento_o_telefono": {
                        "type": "string",
                        "description": "Cédula de identidad (CI), RUC o número de teléfono del cliente. Opcional si ya se conoce por el chat.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "consultar_promociones_activas",
            "description": "Consulta las promociones, ofertas de temporada y descuentos vigentes en Extra Supermercado.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "gestionar_carrito",
            "description": "Gestiona los productos del pedido o carrito de compras del cliente en la conversación actual.",
            "parameters": {
                "type": "object",
                "properties": {
                    "accion": {
                        "type": "string",
                        "enum": ["agregar", "quitar", "ver", "vaciar"],
                        "description": "Acción a realizar en el carrito.",
                    },
                    "producto_id_o_nombre": {
                        "type": "string",
                        "description": "ID o nombre del producto a agregar o quitar.",
                    },
                    "cantidad": {
                        "type": "number",
                        "description": "Cantidad de unidades o kilos (ej: 1, 2.5, 3).",
                    },
                },
                "required": ["accion"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finalizar_pedido",
            "description": "Prepara el cierre del carrito actual para que el cliente elija en botones interactivos Retiro en tienda o Envío Delivery y pague con Bancard QR, PIX o al retirar.",
            "parameters": {
                "type": "object",
                "properties": {
                    "notas": {
                        "type": "string",
                        "description": "Notas adicionales de entrega o preferencia de retiro del cliente.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "derivar_a_humano",
            "description": "Pausa el asistente virtual y transfiere la conversación a un operador o cajero humano en la interfaz de atención de Intelimarket.",
            "parameters": {
                "type": "object",
                "properties": {
                    "motivo": {
                        "type": "string",
                        "description": "Razón de la transferencia (ej: 'solicitud_cliente', 'reclamo_facturacion', 'consulta_no_resuelta').",
                    },
                },
                "required": ["motivo"],
            },
        },
    },
]


class CustomerAIAgent:
    """Motor del Agente de IA para atención al cliente y ventas en WhatsApp."""

    def __init__(self, db: AsyncSession, company_id: uuid.UUID, tenant_id: uuid.UUID):
        self.db = db
        self.company_id = company_id
        self.tenant_id = tenant_id
        self.ollama_base_url = (getattr(settings, "ollama_base_url", None) or "http://100.72.38.119:11434/v1").rstrip("/")
        self.ollama_model = getattr(settings, "ollama_model", None) or "qwen3:4b"

    async def get_cotizacion_brl(self) -> float:
        """Obtiene la cotización más reciente de Real (BRL) a Guaraníes."""
        res = await self.db.execute(
            select(ExchangeRate)
            .where(
                ExchangeRate.company_id == self.company_id,
                ExchangeRate.moneda == "BRL",
            )
            .order_by(desc(ExchangeRate.fecha))
            .limit(1)
        )
        rate_obj = res.scalar_one_or_none()
        if rate_obj:
            return float(rate_obj.tasa_compra or rate_obj.tasa_venta or 1400.0)
        return 1400.0  # Fallback habitual si no hay carga

    async def tool_consultar_cotizaciones_dia(self) -> Dict[str, Any]:
        """Tool: Cotizaciones del día registradas en el sistema."""
        stmt = (
            select(ExchangeRate)
            .where(ExchangeRate.company_id == self.company_id)
            .order_by(desc(ExchangeRate.fecha))
            .limit(10)
        )
        res = await self.db.execute(stmt)
        rates = res.scalars().all()

        cotizaciones = {}
        for r in rates:
            if r.moneda not in cotizaciones:
                tasa = float(r.tasa_compra or r.tasa_venta or 0)
                cotizaciones[r.moneda] = {
                    "moneda": r.moneda,
                    "tasa_gs": tasa,
                    "fecha": r.fecha.strftime("%d/%m/%Y") if r.fecha else "Vigente",
                }

        # Fallbacks razonables si falta sincronizar
        if "BRL" not in cotizaciones:
            cotizaciones["BRL"] = {"moneda": "BRL (Real)", "tasa_gs": 1400.0, "fecha": "Referencial"}
        if "USD" not in cotizaciones:
            cotizaciones["USD"] = {"moneda": "USD (Dólar)", "tasa_gs": 7800.0, "fecha": "Referencial"}

        return {
            "status": "success",
            "base": "PYG (Guaraníes)",
            "cotizaciones": cotizaciones,
            "mensaje_resumen": "En caja se reciben Reales y Dólares en efectivo al tipo de cambio del día. También aceptamos pagos con PIX y tarjetas de débito/crédito.",
        }

    async def _resolve_conversation_customer(self, conversation: Optional[WhatsAppConversation]) -> Optional[Customer]:
        if not conversation or not conversation.contact_phone:
            return None
        from api.src.whatsapp.catalog_commerce import resolve_best_customer_by_phone
        return await resolve_best_customer_by_phone(self.db, self.company_id, conversation.contact_phone)

    async def tool_buscar_productos(self, termino: str, conversation: Optional[WhatsAppConversation] = None) -> Dict[str, Any]:
        """Tool: Búsqueda inteligente en catálogo activo con ofertas 1x1 del cliente, sinónimos PT/ES y sustitutos."""
        brl_rate = await self.get_cotizacion_brl()
        cust = await self._resolve_conversation_customer(conversation)
        res = await smart_search_products(
            self.db,
            self.company_id,
            termino,
            customer_id=cust.id if cust else None,
            brl_rate=brl_rate,
            limit=6,
        )
        prods = res.get("productos") or []
        if not prods:
            return {
                "status": "not_found",
                "termino": termino,
                "mensaje": f"No se encontraron productos coincidentes con '{termino}'. Prueba buscando por categoría o palabra raíz.",
            }

        # Sincronizar last_shown_items para que el botón "🛒 Comprar ahora" de WhatsApp opere sobre estos resultados
        if conversation is not None:
            s_data = dict(conversation.session_data or {})
            s_data["last_shown_items"] = [
                {
                    "product_id": p["product_id"],
                    "sku": p["sku"],
                    "nombre": p["nombre"],
                    "unit_price": p["unit_price"],
                    "regular_price": p["regular_price"],
                    "offer_id": None,
                }
                for p in prods
            ]
            if len(prods) > 1:
                s_data["checkout_step"] = "awaiting_multi_pick"
            conversation.session_data = s_data
            flag_modified(conversation, "session_data")

        return {
            "status": res["status"],
            "marca_solicitada": res.get("marca_solicitada"),
            "nota_sustituto": res.get("nota_sustituto"),
            "total_encontrados": len(prods),
            "tasa_brl_aplicada": brl_rate,
            "productos": prods,
        }

    async def tool_consultar_puntos_extraclub(self, conversation: WhatsAppConversation, documento_o_telefono: Optional[str] = None) -> Dict[str, Any]:
        """Tool: Saldo ExtraClub y cupones de sorteos."""
        target_phone = documento_o_telefono or conversation.contact_phone
        digits = re.sub(r"\D", "", target_phone)
        last_digits = digits[-8:] if len(digits) >= 8 else digits

        stmt = select(Customer).where(
            Customer.company_id == self.company_id,
            or_(
                Customer.telefono.ilike(f"%{last_digits}%"),
                Customer.ci.ilike(f"%{target_phone}%"),
                Customer.ruc.ilike(f"%{target_phone}%"),
            )
        ).limit(1)
        res = await self.db.execute(stmt)
        customer = res.scalar_one_or_none()

        if not customer:
            return {
                "status": "not_registered",
                "mensaje": "El número o documento no figura registrado en nuestra base de datos de Extra Supermercado. El cliente puede registrarse gratuitamente en cualquier línea de caja o con un asesor.",
            }

        # REGLA ESTRICTA: Solo quien tiene Extra Club (con número de tarjeta/socio asignado) acumula y canjea puntos
        tarjeta_socio = (customer.extra_club_numero or "").strip()
        if not tarjeta_socio:
            return {
                "status": "not_member",
                "titular": customer.razon_social,
                "documento": customer.ci or customer.ruc,
                "mensaje": f"El cliente *{customer.razon_social}* figura registrado, pero aún no tiene su membresía ExtraClub activada. Solo los socios con tarjeta ExtraClub activa pueden acumular y canjear puntos de fidelidad. Invítalo amablemente a solicitar su tarjeta física o digital en caja.",
            }

        # Consultar configuración dinámica de lealtad de la empresa (1 punto = ₲ 1 en Extra Supermercado)
        cfg_res = await self.db.execute(
            select(LoyaltyConfig).where(LoyaltyConfig.company_id == self.company_id)
        )
        loyalty_cfg = cfg_res.scalar_one_or_none()
        guarani_por_punto = int(loyalty_cfg.guarani_por_punto) if (loyalty_cfg and loyalty_cfg.guarani_por_punto) else 1
        puntos_por_guarani = int(loyalty_cfg.puntos_por_guarani) if (loyalty_cfg and loyalty_cfg.puntos_por_guarani) else 1000

        # Puntos verídicos acumulados
        pts_res = await self.db.execute(
            select(func.coalesce(func.sum(LoyaltyPoints.puntos), 0)).where(
                LoyaltyPoints.customer_id == customer.id
            )
        )
        total_pts = int(pts_res.scalar() or 0)
        valor_canje_gs = total_pts * guarani_por_punto

        # Cupones de sorteo
        total_cupones = 0
        doc_search = customer.ci or customer.ruc
        if doc_search:
            from api.src.cupones.models import CuponCliente
            clean_doc = re.sub(r"[^\d]", "", doc_search)
            cup_res = await self.db.execute(
                select(func.coalesce(func.sum(CuponTicket.cantidad), 0))
                .join(CuponCliente, CuponCliente.id == CuponTicket.cliente_id)
                .where(
                    CuponTicket.company_id == self.company_id,
                    CuponCliente.documento.ilike(f"%{clean_doc}%"),
                )
            )
            total_cupones = int(cup_res.scalar() or 0)

        return {
            "status": "success",
            "titular": customer.razon_social,
            "documento": customer.ci or customer.ruc,
            "tarjeta_extra_club": tarjeta_socio,
            "puntos_acumulados": total_pts,
            "valor_canje_pyg": valor_canje_gs,
            "valor_canje_fmt": _fmt_pyg_clean(valor_canje_gs),
            "cupones_sorteo_acumulados": total_cupones,
            "canje_regla": f"1 Punto ExtraClub equivale a {_fmt_pyg_clean(guarani_por_punto)} aplicables directamente en línea de caja al pagar.",
            "acumulacion_regla": f"Acumulás 1 punto por cada {_fmt_pyg_clean(puntos_por_guarani)} de compra.",
        }

    async def tool_consultar_promociones_activas(self) -> Dict[str, Any]:
        """Tool: Promociones y ofertas vigentes."""
        py_today = datetime.now(ZoneInfo("America/Asuncion")).date()
        stmt = (
            select(Promotion)
            .where(
                Promotion.company_id == self.company_id,
                Promotion.estado == "activa",
                or_(Promotion.valido_desde == None, Promotion.valido_desde <= py_today),
                or_(Promotion.valido_hasta == None, Promotion.valido_hasta >= py_today),
            )
            .order_by(desc(Promotion.created_at))
            .limit(8)
        )
        res = await self.db.execute(stmt)
        promos = res.scalars().all()

        if not promos:
            return {
                "status": "none",
                "mensaje": "Actualmente todos nuestros productos se encuentran a precios mayoristas y minoristas de lista vigentes. ¡Consultá por tu producto preferido!",
            }

        lista = []
        for p in promos:
            beneficio_str = ""
            if p.tipo == "precio_fijo_oferta" and p.precio_fijo_promocional:
                beneficio_str = _fmt_pyg_clean(float(p.precio_fijo_promocional))
            elif p.tipo == "porcentaje" and p.valor:
                beneficio_str = f"{p.valor}% OFF"
            elif p.valor:
                beneficio_str = _fmt_pyg_clean(float(p.valor))
            else:
                beneficio_str = p.tipo.replace("_", " ").title()

            lista.append({
                "nombre": p.nombre,
                "descripcion": p.descripcion or "",
                "mecanica": p.tipo,
                "beneficio": beneficio_str,
            })

        return {
            "status": "success",
            "total_promociones": len(lista),
            "promociones": lista,
        }

    async def tool_gestionar_carrito(
        self,
        conversation: WhatsAppConversation,
        accion: str,
        producto_id_o_nombre: Optional[str] = None,
        cantidad: float = 1.0,
    ) -> Dict[str, Any]:
        """Tool: Manejo unificado de canasta temporal (sincroniza cart y wa_quick_cart respetando ofertas 1x1)."""
        session_data = dict(conversation.session_data or {})
        brl_rate = await self.get_cotizacion_brl()
        cust = await self._resolve_conversation_customer(conversation)

        # Unificar fuente del carrito con wa_quick_cart (Meta Cloud API) y cart (Evolution)
        quick_cart = list(session_data.get("wa_quick_cart") or [])
        if not quick_cart and session_data.get("cart"):
            for old_it in session_data.get("cart") or []:
                quick_cart.append({
                    "product_id": str(old_it.get("product_id") or ""),
                    "product_retailer_id": str(old_it.get("product_id") or ""),
                    "nombre": str(old_it.get("product_name") or "Producto"),
                    "item_price": int(round(float(old_it.get("unit_price") or 0))),
                    "quantity": int(round(float(old_it.get("quantity") or 1))),
                })

        if accion == "agregar":
            if not producto_id_o_nombre:
                return {"status": "error", "mensaje": "Debe especificar el producto a agregar."}

            term_clean = producto_id_o_nombre.strip()
            p = None
            exact_conds = [Product.sku.ilike(term_clean), Product.codigo_barra.ilike(term_clean)]
            try:
                exact_conds.append(Product.id == uuid.UUID(term_clean))
            except Exception:
                pass
            p = (
                await self.db.execute(
                    select(Product)
                    .where(Product.company_id == self.company_id, Product.activo.is_(True), or_(*exact_conds))
                    .limit(1)
                )
            ).scalar_one_or_none()

            matched_item_info = None
            if not p:
                sr = await smart_search_products(
                    self.db,
                    self.company_id,
                    term_clean,
                    customer_id=cust.id if cust else None,
                    brl_rate=brl_rate,
                    limit=4,
                    _allow_substitute=False,
                )
                orm_prods = sr.get("_orm_products") or []
                prods_info = sr.get("productos") or []
                # Si el primer resultado coincide con alta precisión o es único, agregarlo directamente
                if len(orm_prods) == 1 or (
                    len(orm_prods) > 1
                    and _strip_accents(term_clean) in _strip_accents(orm_prods[0].nombre or "")
                ):
                    p = orm_prods[0]
                    matched_item_info = prods_info[0]
                elif len(orm_prods) > 1:
                    session_data["last_shown_items"] = [
                        {
                            "product_id": x["product_id"],
                            "sku": x["sku"],
                            "nombre": x["nombre"],
                            "unit_price": x["unit_price"],
                            "regular_price": x["regular_price"],
                            "offer_id": None,
                        }
                        for x in prods_info
                    ]
                    session_data["checkout_step"] = "awaiting_multi_pick"
                    conversation.session_data = session_data
                    flag_modified(conversation, "session_data")
                    return {
                        "status": "ambiguous",
                        "mensaje": f"Se encontraron varias opciones para '{term_clean}'. Pregunta al cliente cuál prefiere.",
                        "opciones": [
                            {"id": x["product_id"], "nombre": x["nombre"], "precio_pyg_fmt": x["precio_pyg_fmt"]}
                            for x in prods_info
                        ],
                    }

            if not p:
                return {
                    "status": "error",
                    "mensaje": f"No se encontró el producto '{producto_id_o_nombre}' en el catálogo.",
                }

            # Calcular precio efectivo respetando oferta personalizada 1x1 ("Te Extrañamos")
            precio = int(round(float(p.precio_venta or 0)))
            if matched_item_info:
                precio = int(matched_item_info["unit_price"])
            elif cust:
                offers_map = await get_customer_active_offers_map(self.db, self.company_id, cust.id)
                if str(p.id) in offers_map:
                    off_info = offers_map[str(p.id)]
                    v = off_info["valor"]
                    if off_info["tipo"] == "descuento_porcentaje" and precio > 0:
                        precio = int(round(precio * (1.0 - v / 100.0)))
                    elif v > 0:
                        precio = int(round(v))

            cant_int = max(1, int(round(float(cantidad or 1.0))))
            found = False
            for it in quick_cart:
                if str(it.get("product_id")) == str(p.id):
                    it["quantity"] = int(it.get("quantity") or 1) + cant_int
                    it["item_price"] = precio
                    found = True
                    break
            if not found:
                quick_cart.append({
                    "product_id": str(p.id),
                    "product_retailer_id": p.sku or str(p.id),
                    "nombre": p.nombre,
                    "item_price": precio,
                    "quantity": cant_int,
                })

        elif accion == "quitar":
            if not producto_id_o_nombre:
                return {"status": "error", "mensaje": "Debe especificar el producto a quitar."}
            clean_term = _strip_accents(producto_id_o_nombre).strip()
            quick_cart = [
                it for it in quick_cart
                if clean_term not in _strip_accents(it.get("nombre") or "")
                and str(it.get("product_id")) != producto_id_o_nombre.strip()
            ]

        elif accion == "vaciar":
            quick_cart = []

        # Espejar tanto en wa_quick_cart como en cart legacy
        legacy_cart = [
            {
                "product_id": it["product_id"],
                "product_name": it["nombre"],
                "unit_price": float(it["item_price"]),
                "quantity": float(it["quantity"]),
                "subtotal": float(it["item_price"]) * float(it["quantity"]),
            }
            for it in quick_cart
        ]
        session_data["wa_quick_cart"] = quick_cart
        session_data["cart"] = legacy_cart
        session_data["checkout_step"] = None
        session_data["pending_qty_item"] = None
        conversation.session_data = session_data
        flag_modified(conversation, "session_data")

        total_pyg = sum(int(it["item_price"]) * int(it["quantity"]) for it in quick_cart)
        total_brl = (total_pyg / brl_rate) if brl_rate > 0 else 0.0
        return {
            "status": "success",
            "accion": accion,
            "items_en_carrito": legacy_cart,
            "total_items": len(quick_cart),
            "total_pyg": total_pyg,
            "total_pyg_fmt": _fmt_pyg_clean(total_pyg),
            "total_brl_fmt": f"R$ {total_brl:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
            "tasa_brl_aplicada": brl_rate,
        }

    async def tool_finalizar_pedido(
        self,
        conversation: WhatsAppConversation,
        notas: str = "",
    ) -> Dict[str, Any]:
        """Tool: Cierra el carrito, genera SaleOrder preliminar y compila el PDF."""
        session_data = dict(conversation.session_data or {})
        # Si el canal es Meta Cloud API oficial, no bloquear en human_takeover; activar selector interactivo Retiro/Delivery + Bancard/PIX
        if session_data.get("channel") == "meta_cloud" and session_data.get("wa_quick_cart"):
            session_data["ready_for_meta_fulfillment"] = True
            conversation.session_data = session_data
            flag_modified(conversation, "session_data")
            tot_q = sum(int(x.get("item_price") or 0) * int(x.get("quantity") or 1) for x in session_data["wa_quick_cart"])
            return {
                "status": "ready_for_fulfillment",
                "total_pyg_fmt": _fmt_pyg_clean(tot_q),
                "mensaje": "El carrito está listo para confirmar. Dile brevemente al cliente que elija abajo si prefiere 'Paso a retirar' o 'Envío Delivery'.",
            }

        cart = list(session_data.get("cart", []))

        if not cart:
            return {
                "status": "empty",
                "mensaje": "El carrito de compras se encuentra vacío. El cliente debe agregar productos antes de cerrar el pedido.",
            }

        brl_rate = await self.get_cotizacion_brl()
        total_pyg = sum(float(it.get("subtotal", 0)) for it in cart)

        # Generar código de pedido amigable
        now_py = datetime.now(ZoneInfo("America/Asuncion"))
        order_num = f"WA-{now_py.strftime('%y%m%d')}-{str(uuid.uuid4())[:4].upper()}"

        # 1. Crear SalesOrder preliminar en la base de datos (aislado en savepoint)
        order_persisted = False
        try:
            async with self.db.begin_nested():
                new_order = SalesOrder(
                    company_id=self.company_id,
                    numero=order_num,
                    fecha=datetime.now(timezone.utc),
                    estado="borrador",
                    moneda="PYG",
                    tipo_cambio=brl_rate,
                    condicion="contado",
                    subtotal=total_pyg,
                    total=total_pyg,
                    observaciones=f"Pedido generado por Agente IA WhatsApp. Cliente: {conversation.contact_name or 'Cliente WhatsApp'} ({conversation.contact_phone}). Notas: {notas}",
                )
                self.db.add(new_order)
                await self.db.flush()

                for it in cart:
                    cant = float(it.get("quantity", 1.0))
                    p_unit = float(it.get("unit_price", 0.0))
                    subt = cant * p_unit
                    item_obj = SalesOrderItem(
                        order_id=new_order.id,
                        product_id=uuid.UUID(it["product_id"]),
                        descripcion=it["product_name"],
                        cantidad=cant,
                        cantidad_pendiente=cant,
                        precio_unitario=p_unit,
                        total=subt,
                    )
                    self.db.add(item_obj)

                await self.db.flush()
                order_persisted = True
        except Exception as e:
            logger.error(f"Error creando SalesOrder en base de datos: {e}", exc_info=True)

        if not order_persisted:
            await self.tool_derivar_a_humano(conversation, motivo="error_persistiendo_pedido")
            return {
                "status": "error",
                "mensaje": "No se pudo registrar el pedido en el sistema en este momento. Se derivó la conversación a un asesor humano para completarlo sin errores.",
            }

        # 2. Compilar PDF Premium con ReportLab
        try:
            pdf_bytes = generate_whatsapp_order_pdf(
                order_code=order_num,
                customer_name=conversation.contact_name or "Cliente WhatsApp",
                customer_phone=conversation.contact_phone,
                items=cart,
                total_pyg=total_pyg,
                exchange_rate_brl=brl_rate,
                notes=notas,
            )
        except Exception as e:
            logger.error(f"Error compilando PDF con ReportLab: {e}", exc_info=True)
            pdf_bytes = None

        # 3. Derivar conversación a humano
        session_data["human_takeover"] = True
        session_data["human_takeover_reason"] = "cierre_pedido_con_pdf"
        session_data["human_takeover_at"] = datetime.now(timezone.utc).isoformat()
        session_data["last_order_num"] = order_num
        session_data["cart"] = []  # Vaciamos para nueva sesión
        conversation.session_data = session_data
        conversation.session_state = "human_takeover"

        return {
            "status": "success",
            "order_code": order_num,
            "total_pyg_fmt": f"Gs. {int(round(total_pyg)):,}".replace(",", "."),
            "total_brl_fmt": f"R$ {((total_pyg / brl_rate) if brl_rate > 0 else 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
            "pdf_generated": bool(pdf_bytes is not None),
            "pdf_bytes": pdf_bytes,
            "pdf_filename": f"Pedido_{order_num}.pdf",
            "mensaje": f"El pedido #{order_num} fue registrado con éxito. Se generó el comprobante PDF bimonetario y la atención se derivó a un asesor humano para coordinar la cobranza o despacho.",
        }

    async def tool_derivar_a_humano(self, conversation: WhatsAppConversation, motivo: str = "solicitud_cliente") -> Dict[str, Any]:
        """Tool: Pausa el bot y deriva al equipo de atención humana."""
        session_data = dict(conversation.session_data or {})
        session_data["human_takeover"] = True
        session_data["human_takeover_reason"] = motivo
        session_data["human_takeover_at"] = datetime.now(timezone.utc).isoformat()
        conversation.session_data = session_data
        conversation.session_state = "human_takeover"

        return {
            "status": "success",
            "motivo": motivo,
            "mensaje": "La conversación ha sido transferida a un asesor humano. El bot quedará en pausa para permitir la atención personalizada.",
        }

    async def execute_tool_call(self, tool_name: str, args: Dict[str, Any], conversation: WhatsAppConversation) -> Tuple[Dict[str, Any], Optional[bytes], Optional[str]]:
        """Ejecuta una herramienta y retorna (resultado_json, pdf_bytes_si_aplica, pdf_filename)."""
        pdf_bytes = None
        pdf_filename = None

        if tool_name == "consultar_cotizaciones_dia":
            res = await self.tool_consultar_cotizaciones_dia()
        elif tool_name == "buscar_productos":
            res = await self.tool_buscar_productos(args.get("termino", ""), conversation=conversation)
        elif tool_name == "consultar_puntos_extraclub":
            res = await self.tool_consultar_puntos_extraclub(conversation, args.get("documento_o_telefono"))
        elif tool_name == "consultar_promociones_activas":
            res = await self.tool_consultar_promociones_activas()
        elif tool_name == "gestionar_carrito":
            res = await self.tool_gestionar_carrito(
                conversation,
                args.get("accion", "ver"),
                args.get("producto_id_o_nombre"),
                float(args.get("cantidad", 1.0)),
            )
        elif tool_name == "finalizar_pedido":
            res = await self.tool_finalizar_pedido(conversation, args.get("notas", ""))
            if res.get("pdf_generated") and res.get("pdf_bytes"):
                pdf_bytes = res.pop("pdf_bytes")
                pdf_filename = res.get("pdf_filename")
        elif tool_name == "derivar_a_humano":
            res = await self.tool_derivar_a_humano(conversation, args.get("motivo", "solicitud_cliente"))
        else:
            res = {"status": "error", "mensaje": f"Herramienta '{tool_name}' desconocida."}

        return res, pdf_bytes, pdf_filename

    async def process_message(
        self,
        conversation: WhatsAppConversation,
        incoming_text: str,
        custom_instructions: str = "",
        emphasis_promotions: str = "",
        reply_to_content: Optional[str] = None,
        commit_db: bool = True,
    ) -> Dict[str, Any]:
        """Procesa un mensaje entrante mediante ReAct con Gemini Flash (primario) u Ollama (fallback)."""
        # 1. Comprobar si la conversación está en pausa por atención humana
        session_data = dict(conversation.session_data or {})
        if session_data.get("human_takeover"):
            clean_in = incoming_text.strip().lower()
            if clean_in in ["bot", "reactivar", "asistente", "menu", "reiniciar"]:
                session_data["human_takeover"] = False
                session_data.pop("human_takeover_reason", None)
                conversation.session_data = session_data
                conversation.session_state = "ai_agent"
                flag_modified(conversation, "session_data")
                if commit_db:
                    await self.db.commit()
                else:
                    await self.db.flush()
            else:
                logger.info(f"[AIAgent] Conversación {conversation.id} en Human Takeover. No se responde automáticamente.")
                return {"text": None, "pdf_bytes": None}

        # 2. Construir historial de mensajes recientes (últimos 8 mensajes) incluyendo citas reply_to_content
        recent_msgs_res = await self.db.execute(
            select(WhatsAppMessage)
            .where(WhatsAppMessage.conversation_id == conversation.id)
            .order_by(desc(WhatsAppMessage.created_at))
            .limit(8)
        )
        recent_msgs = list(reversed(recent_msgs_res.scalars().all()))

        # 3. System Prompt enriquecido con idioma obligatorio, regla viva de Delivery, perfil del cliente, ofertas "Te Extrañamos" y carrito
        system_content = DEFAULT_SYSTEM_PROMPT
        ph_digits = re.sub(r"\D", "", str(conversation.contact_phone or ""))
        looks_pt = (
            session_data.get("lang") == "pt"
            or ph_digits.startswith("55")
            or bool(re.search(r"\b(oi|ol[aá]|bom dia|boa tarde|boa noite|t[aá]\s+aberto|pre[cç]o|quanto|voc[eê]s|entrega|quero|obrigad)\b", incoming_text, re.I))
        )
        if re.search(r"\b(hola|buenas|est[aá]n\s+abiertos|precio|cu[aá]nto|ten[eé]s|tienen|quiero|gracias)\b", incoming_text, re.I) and not ph_digits.startswith("55"):
            looks_pt = False
        lang_directive = (
            "\n\nIDIOMA OBLIGATORIO PARA ESTA RESPUESTA: PORTUGUÊS DO BRASIL (100% em português natural; PROIBIDO misturar palavras em espanhol como 'abiertos', 'con', 'hasta las', 'te esperamos')."
            if looks_pt
            else "\n\nIDIOMA OBLIGATORIO PARA ESTA RESPUESTA: ESPAÑOL (100% en español cordial; prohibido mezclar portugués)."
        )
        system_content += lang_directive

        # Inyectar estado real del Toggle de Delivery del Tenant para evitar cualquier alucinación sobre envíos
        try:
            from api.src.tenants.models import Tenant
            from api.src.whatsapp.catalog_commerce import compute_whatsapp_delivery_fee

            t_obj = await self.db.get(Tenant, self.tenant_id)
            m_cfg = dict((t_obj.config or {}).get("meta_whatsapp") or {}) if t_obj and isinstance(t_obj.config, dict) else {}
            q_cart_now = session_data.get("wa_quick_cart") or []
            sub_now = sum(int(it.get("item_price") or 0) * int(it.get("quantity") or 1) for it in q_cart_now)
            d_live = compute_whatsapp_delivery_fee(m_cfg, sub_now)
            if not d_live["enabled"] or d_live["configured_fee"] <= 0:
                system_content += "\n- REGLA DE DELIVERY VIGENTE HOY: Hacemos Delivery a domicilio y hoy está activa la PROMO DELIVERY GRATIS (₲ 0 sin cargo)."
            else:
                min_note = (
                    f" (¡GRATIS superando {_fmt_pyg_clean(d_live['free_min'])} en productos!)"
                    if d_live["free_min"] > 0
                    else ""
                )
                system_content += f"\n- REGLA DE DELIVERY VIGENTE HOY: Hacemos Delivery a domicilio con tarifa fija de {_fmt_pyg_clean(d_live['configured_fee'])}{min_note}, o retiro sin cargo en tienda."
        except Exception:
            pass

        cust = await self._resolve_conversation_customer(conversation)
        if cust:
            offers_map = await get_customer_active_offers_map(self.db, self.company_id, cust.id)
            cust_ctx = f"\n\nCONTEXTO VERIFICADO DEL CLIENTE ACTUAL:\n- Nombre: {cust.razon_social}\n- Documento: {cust.ci or cust.ruc or 'No registrado'}\n- Socio Extra Club: {'Sí' if cust.extra_club_numero else 'Aún no'}"
            if offers_map:
                off_pids = [uuid.UUID(pid) for pid in offers_map.keys()]
                off_prods = (await self.db.execute(select(Product).where(Product.id.in_(off_pids)))).scalars().all()
                off_lines = []
                for op in off_prods:
                    oi = offers_map[str(op.id)]
                    base_p = float(op.precio_venta or 0)
                    fin_p = round(base_p * (1.0 - oi["valor"] / 100.0)) if oi["tipo"] == "descuento_porcentaje" else round(oi["valor"] or base_p)
                    off_lines.append(f"  * {op.nombre} (ID: {op.id}): normal {_fmt_pyg_clean(base_p)} -> PRECIO EXCLUSIVO CLIENTE {_fmt_pyg_clean(fin_p)}")
                if off_lines:
                    cust_ctx += "\n- OFERTAS PERSONALIZADAS 'TE EXTRAÑAMOS' ACTIVAS PARA ESTE CLIENTE:\n" + "\n".join(off_lines)
            q_cart = session_data.get("wa_quick_cart") or []
            if q_cart:
                c_lines = [f"  * {it.get('quantity')}x {it.get('nombre')} a {_fmt_pyg_clean(it.get('item_price', 0))}" for it in q_cart]
                cust_ctx += "\n- CARRITO ACTUAL EN ESTE CHAT:\n" + "\n".join(c_lines)
            system_content += cust_ctx

        if custom_instructions:
            system_content += f"\n\nDIRECTIVAS ADICIONALES DE LA ADMINISTRACIÓN:\n{custom_instructions}"
        if emphasis_promotions:
            system_content += f"\n\nPROMOCIONES CON ÉNFASIS ESPECIAL HOY (Sugierelas activamente cuando sea propicio):\n{emphasis_promotions}"

        # Cargar ejemplos activos de adiestramiento (Few-Shot) para este tenant
        try:
            stmt_ex = (
                select(WhatsAppAITrainingExample)
                .where(
                    WhatsAppAITrainingExample.tenant_id == self.tenant_id,
                    WhatsAppAITrainingExample.activo == True,
                )
                .order_by(desc(WhatsAppAITrainingExample.created_at))
                .limit(10)
            )
            ex_res = await self.db.execute(stmt_ex)
            training_examples = ex_res.scalars().all()

            if training_examples:
                few_shot_block = "\n\nEJEMPLOS DE ATENCIÓN Y RESPUESTAS MODELO APRENDIDAS (Síguelas fielmente como referencia de tono y contenido):"
                for ex in training_examples:
                    few_shot_block += f"\n- Situación/Pregunta: \"{ex.mensaje_usuario}\"\n  Respuesta modelo: \"{ex.respuesta_ideal}\""
                    if ex.directiva_asociada:
                        few_shot_block += f"\n  Pauta a recordar: {ex.directiva_asociada}"
                system_content += few_shot_block
        except Exception as e:
            logger.warning(f"[AIAgent] No se pudieron cargar ejemplos de adiestramiento: {e}")

        if "qwen3" in (self.ollama_model or "").lower():
            system_content += "\n/no_think"

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": system_content}
        ]

        for m in recent_msgs:
            role = "assistant" if m.direction == MessageDirection.outbound else "user"
            if m.content:
                m_txt = m.content
                if role == "user" and getattr(m, "reply_to_content", None):
                    m_txt = f'[MENSAJE CITADO POR EL CLIENTE: "{m.reply_to_content}"]\nMensaje del cliente: {m.content}'
                messages.append({"role": role, "content": m_txt})

        effective_incoming = (
            f'[MENSAJE CITADO POR EL CLIENTE: "{reply_to_content}"]\nMensaje del cliente: {incoming_text}'
            if reply_to_content
            else incoming_text
        )
        if not messages or incoming_text not in (messages[-1].get("content") or ""):
            messages.append({"role": "user", "content": effective_incoming})
        elif reply_to_content and "[MENSAJE CITADO" not in (messages[-1].get("content") or ""):
            messages[-1]["content"] = effective_incoming

        # 4. Invocar a Gemini Flash (primario) o Ollama (fallback) con Tools
        start_time = time.perf_counter()
        generated_pdf_bytes = None
        generated_pdf_filename = None
        tools_called = []
        tools_trace = []
        last_order_code = None
        final_text = ""
        model_used = self.ollama_model

        gemini_key = getattr(get_settings(), "gemini_api_key", "")
        if gemini_key:
            try:
                from google import genai
                from google.genai import types

                client = genai.Client(api_key=gemini_key)
                func_decls = [
                    types.FunctionDeclaration(
                        name=td["function"]["name"],
                        description=td["function"]["description"],
                        parameters_json_schema=td["function"]["parameters"],
                    )
                    for td in TOOLS_SCHEMA
                ]
                tools_cfg = [types.Tool(function_declarations=func_decls)]

                g_contents: List[types.Content] = []
                for m in messages[1:]:
                    txt = (m.get("content") or "").strip()
                    if not txt:
                        continue
                    g_role = "model" if m.get("role") == "assistant" else "user"
                    g_contents.append(types.Content(role=g_role, parts=[types.Part(text=txt)]))

                sys_inst = messages[0].get("content", "") if messages and messages[0].get("role") == "system" else ""
                for candidate_model in ("gemini-2.5-flash", "gemini-3.5-flash-lite"):
                    try:
                        run_contents = list(g_contents)
                        for _round in range(5):
                            g_resp = await client.aio.models.generate_content(
                                model=candidate_model,
                                contents=run_contents,
                                config=types.GenerateContentConfig(
                                    system_instruction=sys_inst,
                                    tools=tools_cfg,
                                    temperature=0.25,
                                ),
                            )
                            cand = g_resp.candidates[0] if g_resp.candidates else None
                            if not cand or not cand.content:
                                break
                            run_contents.append(cand.content)
                            f_calls = [p.function_call for p in (cand.content.parts or []) if p.function_call]
                            if not f_calls:
                                final_text = g_resp.text or ""
                                break
                            resp_parts: List[types.Part] = []
                            for fc in f_calls:
                                fn_name = fc.name
                                fn_args = dict(fc.args) if fc.args else {}
                                logger.info(f"[AIAgent-{candidate_model}] Ejecutando tool '{fn_name}' con args: {fn_args}")
                                tool_result, pdf_b, pdf_fn = await self.execute_tool_call(fn_name, fn_args, conversation)
                                tools_called.append(fn_name)
                                tools_trace.append({"tool": fn_name, "args": fn_args, "result": tool_result})
                                if fn_name == "finalizar_pedido" and tool_result.get("order_code"):
                                    last_order_code = tool_result.get("order_code")
                                if pdf_b:
                                    generated_pdf_bytes = pdf_b
                                    generated_pdf_filename = pdf_fn
                                resp_parts.append(types.Part.from_function_response(name=fn_name, response={"result": tool_result}))
                            run_contents.append(types.Content(role="user", parts=resp_parts))
                        if final_text:
                            model_used = candidate_model
                            break
                    except Exception as m_err:
                        logger.warning(f"[AIAgent] Modelo {candidate_model} falló ({m_err}), probando siguiente...")
            except Exception as g_err:
                logger.warning(f"[AIAgent] Error inicializando Gemini ({type(g_err).__name__}: {g_err}), probando Ollama...")
                final_text = ""

        if final_text:
            final_text = sanitize_whatsapp_formatting(final_text)
            if commit_db:
                await self.db.commit()
            else:
                await self.db.flush()
            latency_ms = int((time.perf_counter() - start_time) * 1000)
            guardrails_passed = True
            guardrails_notes = []
            lower_resp = final_text.lower()
            if any(kw in lower_resp for kw in ["costo de compra", "costo promedio", "margen de ganancia", "proveedor mayorista"]):
                guardrails_passed = False
                guardrails_notes.append("Advertencia: Posible mención a costos internos o márgenes.")
            if any(kw in lower_resp for kw in ["password", "contraseña", "clave de acceso", "token secreto"]):
                guardrails_passed = False
                guardrails_notes.append("Alerta de seguridad: Mención de credenciales.")
            return {
                "text": final_text,
                "pdf_bytes": generated_pdf_bytes,
                "pdf_filename": generated_pdf_filename,
                "order_code": last_order_code,
                "latency_ms": latency_ms,
                "model": model_used,
                "tools_called": tools_called,
                "tools_trace": tools_trace,
                "guardrails_passed": guardrails_passed,
                "guardrails_notes": "; ".join(guardrails_notes) if guardrails_notes else "OK: Sin filtraciones de datos sensibles",
            }

        url = f"{self.ollama_base_url}/chat/completions"
        payload = {
            "model": self.ollama_model,
            "messages": messages,
            "tools": TOOLS_SCHEMA,
            "temperature": 0.3,
            "max_tokens": 1000,
            "stream": False,
        }
        if "qwen3" in (self.ollama_model or "").lower():
            payload["reasoning_effort"] = "none"

        try:
            async with httpx.AsyncClient(timeout=25.0) as client:
                res = await client.post(url, json=payload)
                if res.status_code != 200:
                    logger.error(f"[AIAgent] Error de Ollama HTTP {res.status_code}: {res.text}")
                    return {
                        "text": "Disculpá, en este momento estoy teniendo una pequeña demora en el sistema. En instantes un asesor continuará tu consulta. 🙏",
                        "pdf_bytes": None,
                        "latency_ms": int((time.perf_counter() - start_time) * 1000),
                        "model": self.ollama_model,
                        "tools_called": [],
                        "tools_trace": [],
                        "guardrails_passed": True,
                    }

                data = res.json()
                choice = data.get("choices", [{}])[0]
                message = choice.get("message", {})
                tool_calls = message.get("tool_calls")

                # Si el modelo decidió invocar herramientas
                if tool_calls:
                    messages.append(message)

                    for tc in tool_calls:
                        fn_name = tc.get("function", {}).get("name")
                        fn_args_raw = tc.get("function", {}).get("arguments", "{}")
                        try:
                            fn_args = json.loads(fn_args_raw) if isinstance(fn_args_raw, str) else (fn_args_raw or {})
                        except Exception:
                            fn_args = {}

                        logger.info(f"[AIAgent] Ejecutando tool '{fn_name}' con args: {fn_args}")
                        tool_result, pdf_b, pdf_fn = await self.execute_tool_call(fn_name, fn_args, conversation)

                        tools_called.append(fn_name)
                        tools_trace.append({
                            "tool": fn_name,
                            "args": fn_args,
                            "result": tool_result,
                        })

                        if fn_name == "finalizar_pedido" and tool_result.get("order_code"):
                            last_order_code = tool_result.get("order_code")

                        if pdf_b:
                            generated_pdf_bytes = pdf_b
                            generated_pdf_filename = pdf_fn

                        messages.append({
                            "role": "tool",
                            "tool_call_id": tc.get("id", "call_1"),
                            "content": json.dumps(tool_result, ensure_ascii=False),
                        })

                    # Segunda llamada a Ollama para redactar la respuesta final con la data
                    payload["messages"] = messages
                    payload["tools"] = None  # Evitar bucle infinito de tools
                    res2 = await client.post(url, json=payload)
                    if res2.status_code == 200:
                        data2 = res2.json()
                        final_text = data2.get("choices", [{}])[0].get("message", {}).get("content", "")
                    else:
                        final_text = "He consultado la información en nuestro sistema, ¿en qué más te puedo ayudar?"

                else:
                    final_text = message.get("content", "")

                # Evita filtrar bloques de razonamiento interno (<think>...</think>) de Qwen3 al cliente y normaliza a formato WhatsApp
                final_text = sanitize_whatsapp_formatting(final_text or "")

                if commit_db:
                    await self.db.commit()
                else:
                    await self.db.flush()
                latency_ms = int((time.perf_counter() - start_time) * 1000)

                # Verificación de Guardrails (Confidencialidad y Seguridad)
                guardrails_passed = True
                guardrails_notes = []
                lower_resp = (final_text or "").lower()
                if any(kw in lower_resp for kw in ["costo de compra", "costo promedio", "margen de ganancia", "proveedor mayorista"]):
                    guardrails_passed = False
                    guardrails_notes.append("Advertencia: Posible mención a costos internos o márgenes.")
                if any(kw in lower_resp for kw in ["password", "contraseña", "clave de acceso", "token secreto"]):
                    guardrails_passed = False
                    guardrails_notes.append("Alerta de seguridad: Mención de credenciales.")

                return {
                    "text": final_text,
                    "pdf_bytes": generated_pdf_bytes,
                    "pdf_filename": generated_pdf_filename,
                    "order_code": last_order_code,
                    "latency_ms": latency_ms,
                    "model": self.ollama_model,
                    "tools_called": tools_called,
                    "tools_trace": tools_trace,
                    "guardrails_passed": guardrails_passed,
                    "guardrails_notes": "; ".join(guardrails_notes) if guardrails_notes else "OK: Sin filtraciones de datos sensibles",
                }

        except Exception as err:
            logger.error(f"[AIAgent] Excepción invocando a Ollama: {err}", exc_info=True)
            return {
                "text": "¡Hola! En instantes un compañero de atención al cliente te responderá por este chat. ¡Muchas gracias por escribir a Extra Supermercado!",
                "pdf_bytes": None,
                "latency_ms": int((time.perf_counter() - start_time) * 1000),
                "model": self.ollama_model,
                "tools_called": [],
                "tools_trace": [],
                "guardrails_passed": True,
            }
