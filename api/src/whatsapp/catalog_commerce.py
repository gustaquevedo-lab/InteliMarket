"""
WhatsApp Commerce Engine para Extra Supermercado Mayorista:
- Feed CSV automático compatible con Meta Commerce Manager (/api/v1/whatsapp/catalog-feed.csv)
- Creación de Pedidos reales (SalesOrder) a partir de carritos recibidos vía webhook Meta (type='order')
- Generación de cobro en chat con Bancard QR (Paraguay) y PlugPay PIX (Brasil) a $0 dentro de ventana 24h
- Recuperación automática a $0 de carritos iniciados sin confirmar pago/entrega
"""
from __future__ import annotations

import csv
import io
import logging
import random
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import case, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("whatsapp.catalog_commerce")

ASU_TZ = ZoneInfo("America/Asuncion")

# Políticas de Meta Commerce: excluir alcohol, cerveza abreviada, tabaco, fármacos y químicos peligrosos
_PROHIBITED_RE = re.compile(
    r"\b("
    r"cerveza|cerveja|cerv|chopp|vino|vinho|whisky|whiskey|vodka|caña|cana\s+paraguaya|cachaca|cachaça|"
    r"gin|ron|rum|fernet|tequila|licor|champagne|espumante|sidra|aperitivo|campari|aperol|"
    r"skol|brahma|brahmita|pilsen|heineken|corona|coronita|budweiser|stella\s+artois|amstel|petra|bavaria|antarctica|"
    r"itaipava|bohemia|spaten|michelob|miller|patagonia|schin|conti|smirnoff|absolut|jack\s+daniels|johnnie\s+walker|chivas|ballantines|"
    r"red\s+label|black\s+label|old\s+parr|jagermeister|amarula|baileys|cynar|gancia|martini|"
    r"cigarrillo|cigarro|tabaco|vape|vaper|pod\s+descart|marlboro|lucky\s+strike|kent|pall\s+mall|"
    r"ibuprofeno|paracetamol|diclofenac|amoxicilina|omeprazol|ketorolac|jeringa|jarabe|comprimido|capsula|"
    r"acido\s+muriatico|veneno|raticida|herbicida|preservativo|condon"
    r")\b",
    re.IGNORECASE,
)

# Meta rechaza automáticamente títulos con la palabra "ALCOHOL" (incluso alcohol en gel / 70°); permitir solo "vinagre"
_ALCOHOL_WORD_RE = re.compile(r"\b(alcohol|álcool)\b", re.IGNORECASE)
_PET_RE = re.compile(r"\b(dog|cat|perro|gato|cachorro|mascota|racion|ração|whiskas|pedigree|pronto\s+cat|pronto\s+dog)\b", re.IGNORECASE)
_CLEANING_RE = re.compile(r"\b(jab|jabon|sabão|sabao|detergente|lavandina|ayudin|desinfectante|suavizante|limpia|limpa|cloro|esponja|escoba|mopa|aromatizante|sachet\s+aromat|suavitel|skip|ariel|omo|downy|cif|lysoform|poett|magistral)\b", re.IGNORECASE)
_AUTO_RE = re.compile(r"\b(rodabrill|pulir|silicona\s+auto|cera\s+auto|shampoo\s+auto|pretinho)\b", re.IGNORECASE)


def _format_meta_title(raw_title: str) -> str:
    """Convierte títulos ALL-CAPS de ERP a Title Case aceptado por Meta Commerce Manager."""
    words = []
    for w in raw_title.split():
        # Mantener unidades y empaques cortos tipo (12), 500ML, 1.5L, 250GR, 5KG
        if re.match(r"^\(?\d+([.,]\d+)?(ml|l|lt|gr|g|kg|un|u|cc|cm|m)?\)?$", w, re.I):
            words.append(w.upper())
        elif len(w) <= 2 and w.isalpha():
            words.append(w.upper() if w.upper() in ("PY", "BR", "LT", "ML", "KG", "GR", "XL", "XX") else w.lower())
        else:
            words.append(w.capitalize())
    return " ".join(words)[:150]

# Carnes, aves y pescados -> taxonomía exacta de alimento para evitar falsos positivos de "animales vivos" en Meta
_MEAT_RE = re.compile(
    r"\b("
    r"carne|carniceria|pollo|frango|pechuga|muslo|alita|pata\s+muslo|gallina|pato|pavo|"
    r"cerdo|porco|costilla|costela|bondiola|lomo|picanha|picaña|vacio|bife|cuadril|nalga|"
    r"paleta|carnaza|molida|peceto|tapa\s+cuadril|colita|rabadilla|asado|entraña|matambre|"
    r"vaca|vacuno|novillo|ternera|cordero|oveja|conejo|pescado|tilapia|surubi|salmon|merluza|camaron|"
    r"chorizo|morcilla|salchicha|embutido|hamburguesa|milanesa"
    r")\b",
    re.IGNORECASE,
)

# Pesables de fracción chica (250g): panadería, rotisería, fiambrería y quesos
_SMALL_FRACTION_RE = re.compile(
    r"\b("
    r"pan\b|pan\s+frances|frances|felipe|coquito|chipa|factura|medialuna|bizcocho|galleta|rosca|budin|"
    r"jamon|presunto|mortadela|salame|salami|queso|queijo|muzzarella|mussarela|fiambre|paleta\s+cocida|"
    r"empanada|sopa\s+paraguaya|chipa\s+guazu|tarta|ensalada|rotiseria"
    r")\b",
    re.IGNORECASE,
)


def is_prohibited_for_meta_catalog(nombre: str) -> bool:
    txt = nombre or ""
    if _PROHIBITED_RE.search(txt):
        return True
    if _ALCOHOL_WORD_RE.search(txt) and "vinagre" not in txt.lower():
        return True
    return False


def get_weighable_fraction(prod: Any) -> Optional[Dict[str, Any]]:
    """Retorna configuración de fracción para productos pesables (250g panadería/fiambrería, 500g carnicería/verdulería)."""
    tipo_venta = str(getattr(prod, "tipo_venta", "") or "").lower().strip()
    unidad = str(getattr(prod, "unidad_medida", "") or "").upper().strip()
    has_plu = getattr(prod, "plu_balanza", None) is not None
    is_weighable = tipo_venta in ("peso", "kg", "pesable", "granel") or unidad in ("KG", "KGS", "KILO") or has_plu
    if not is_weighable:
        return None
    nombre = str(getattr(prod, "nombre", "") or "")
    if _SMALL_FRACTION_RE.search(nombre):
        return {"fraction_kg": Decimal("0.25"), "label_es": "x 250g aprox.", "label_pt": "x 250g aprox."}
    return {"fraction_kg": Decimal("0.50"), "label_es": "x 500g aprox.", "label_pt": "x 500g aprox."}


def _fmt_pyg(amount: float | int) -> str:
    val = int(round(float(amount or 0)))
    return "₲\u00A0" + f"{val:,}".replace(",", ".")


def _abs_image_url(raw_url: Optional[str], base_url: str) -> Optional[str]:
    if not raw_url:
        return None
    u = str(raw_url).strip()
    if not u:
        return None
    if u.startswith("http://") or u.startswith("https://"):
        return u
    if u.startswith("/"):
        return f"{base_url.rstrip('/')}{u}"
    return f"{base_url.rstrip('/')}/{u}"


async def build_meta_catalog_csv(
    db: AsyncSession,
    base_url: str = "https://intelimarket.superextra.com.py",
    limit: int = 1500,
) -> str:
    """Genera CSV en formato oficial Meta Commerce Manager priorizando promociones vigentes + productos con foto."""
    from api.src.products.models import Product

    is_promo_expr = case(
        (
            (Product.precio_regular.isnot(None)) & (Product.precio_regular > Product.precio_venta),
            1,
        ),
        else_=0,
    )

    rows = (
        await db.execute(
            select(Product)
            .where(
                Product.activo.is_(True),
                Product.precio_venta > 0,
                Product.imagen_url.isnot(None),
                Product.imagen_url != "",
            )
            .order_by(desc(is_promo_expr), desc(Product.updated_at))
            .limit(limit)
        )
    ).scalars().all()

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([
        "id",
        "title",
        "description",
        "availability",
        "condition",
        "price",
        "sale_price",
        "link",
        "image_link",
        "brand",
        "google_product_category",
    ])

    for p in rows:
        img = _abs_image_url(p.imagen_url, base_url)
        if not img:
            continue
        raw_title = re.sub(r"\s+", " ", (p.nombre or "Producto Extra")).strip()
        if is_prohibited_for_meta_catalog(raw_title):
            continue
        p_venta_base = float(p.precio_venta or 0)
        if p_venta_base <= 0:
            continue
        p_reg_base = float(p.precio_regular or 0) if p.precio_regular else 0.0
        has_promo = p_reg_base > p_venta_base

        # Pesables: publicar en fracción amigable (250g panadería/fiambrería, 500g carnicería/verdulería)
        wf = get_weighable_fraction(p)
        clean_title = _format_meta_title(raw_title)
        if wf:
            mult = float(wf["fraction_kg"])
            p_venta = max(50, int(round(p_venta_base * mult)))
            p_reg = max(50, int(round(p_reg_base * mult))) if has_promo else 0
            title = f"{clean_title} ({wf['label_es']})"[:150]
        else:
            p_venta = int(round(p_venta_base))
            p_reg = int(round(p_reg_base)) if has_promo else 0
            title = clean_title[:150]

        retailer_id = (p.sku or str(p.id)).strip()[:100]
        is_meat = bool(_MEAT_RE.search(raw_title))
        if is_meat:
            google_cat = "Food, Beverages & Tobacco > Food Items > Meat, Seafood & Eggs"
            desc_extra = "Corte alimenticio refrigerado/envasado para consumo familiar — Carnicería Extra Supermercado Mayorista"
        elif _PET_RE.search(raw_title):
            google_cat = "Animals & Pet Supplies > Pet Supplies"
            desc_extra = "Producto para mascotas disponible en Extra Supermercado Mayorista — Pedro Juan Caballero"
        elif _AUTO_RE.search(raw_title):
            google_cat = "Vehicles & Parts > Vehicle Parts & Accessories"
            desc_extra = "Cuidado automotriz disponible en Extra Supermercado Mayorista — Pedro Juan Caballero"
        elif _CLEANING_RE.search(raw_title):
            google_cat = "Home & Garden > Household Supplies"
            desc_extra = "Limpieza y hogar disponible en Extra Supermercado Mayorista — Pedro Juan Caballero"
        elif wf:
            google_cat = "Food, Beverages & Tobacco > Food Items"
            desc_extra = f"Producto fresco pesable ({wf['label_es']}; peso final verificado en balanza) — Extra Supermercado Mayorista"
        elif has_promo:
            google_cat = "Food, Beverages & Tobacco > Food Items"
            desc_extra = "Oferta vigente en Extra Supermercado Mayorista — Pedro Juan Caballero"
        else:
            google_cat = "Food, Beverages & Tobacco > Food Items"
            desc_extra = "Disponible en Extra Supermercado Mayorista — Pedro Juan Caballero"

        description = f"{title} · {desc_extra}"[:500]
        brand = (getattr(p, "marca", None) or "Extra Supermercado").strip()[:70]

        writer.writerow([
            retailer_id,
            title,
            description,
            "in stock",
            "new",
            f"{p_reg if has_promo else p_venta} PYG",
            f"{p_venta} PYG" if has_promo else "",
            "https://superextra.com.py/",
            img,
            brand,
            google_cat,
        ])

    return out.getvalue()


async def resolve_best_customer_by_phone(
    db: AsyncSession,
    company_id: Optional[UUID],
    clean_phone: str,
):
    """
    Resuelve el titular correcto cuando varias fichas de clientes (ej. familiares) comparten el mismo teléfono:
    1º Prioriza quien tenga una oferta 1-a-1 ("Te Extrañamos") activa sin usar.
    2º Prioriza quien sea socio activo de Extra Club (extra_club_numero).
    3º Más reciente en updated_at.
    """
    from api.src.customers.models import Customer
    from api.src.marketing.models import CustomerOffer

    digits = re.sub(r"\D", "", str(clean_phone or ""))
    tail = digits[-8:] if len(digits) >= 8 else digits
    if not tail:
        return None

    q = select(Customer).where(Customer.activo.is_(True), Customer.telefono.ilike(f"%{tail}%"))
    if company_id:
        q = q.where(Customer.company_id == company_id)
    candidates = list((await db.execute(q.limit(12))).scalars().all())
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]

    now_utc = datetime.now(timezone.utc)
    c_ids = [c.id for c in candidates]
    off_rows = (
        await db.execute(
            select(CustomerOffer.customer_id, func.max(CustomerOffer.created_at))
            .where(
                CustomerOffer.customer_id.in_(c_ids),
                CustomerOffer.usado.is_(False),
                or_(CustomerOffer.valido_hasta.is_(None), CustomerOffer.valido_hasta >= now_utc),
            )
            .group_by(CustomerOffer.customer_id)
        )
    ).all()
    offer_ts_map = {r[0]: r[1] for r in off_rows}

    def _rank(c):
        has_offer = 1 if c.id in offer_ts_map else 0
        off_ts = offer_ts_map[c.id].timestamp() if c.id in offer_ts_map and offer_ts_map[c.id] else 0.0
        has_club = 1 if (c.extra_club_numero and str(c.extra_club_numero).strip()) else 0
        upd_ts = c.updated_at.timestamp() if getattr(c, "updated_at", None) else 0.0
        return (has_offer, off_ts, has_club, upd_ts)

    candidates.sort(key=_rank, reverse=True)
    return candidates[0]


def compute_whatsapp_delivery_fee(
    meta_cfg: Optional[Dict[str, Any]],
    products_subtotal_pyg: int,
) -> Dict[str, Any]:
    """
    Calcula la tarifa de Delivery aplicable según el toggle comercial de WhatsApp:
    - delivery_charge_enabled == False -> Promo Delivery Gratis (₲ 0)
    - delivery_charge_enabled == True  -> Cobra delivery_fee_pyg, salvo que delivery_free_min_pyg > 0
      y products_subtotal_pyg >= delivery_free_min_pyg.
    """
    cfg = meta_cfg or {}
    raw_enabled = cfg.get("delivery_charge_enabled", False)
    enabled = (
        raw_enabled
        if isinstance(raw_enabled, bool)
        else str(raw_enabled).strip().lower() in ("1", "true", "yes", "on")
    )
    try:
        fee = max(0, int(round(float(cfg.get("delivery_fee_pyg") or 0))))
    except (ValueError, TypeError):
        fee = 0
    try:
        free_min = max(0, int(round(float(cfg.get("delivery_free_min_pyg") or 0))))
    except (ValueError, TypeError):
        free_min = 0

    sub = max(0, int(products_subtotal_pyg or 0))
    if not enabled or fee <= 0:
        return {
            "enabled": False,
            "applied_fee": 0,
            "is_free": True,
            "reason": "promo_gratis",
            "configured_fee": fee,
            "free_min": free_min,
        }
    if free_min > 0 and sub >= free_min:
        return {
            "enabled": True,
            "applied_fee": 0,
            "is_free": True,
            "reason": "min_alcanzado",
            "configured_fee": fee,
            "free_min": free_min,
        }
    return {
        "enabled": True,
        "applied_fee": fee,
        "is_free": False,
        "reason": "tarifa_fija",
        "configured_fee": fee,
        "free_min": free_min,
    }


async def resolve_catalog_order_items_to_quick_cart(
    db: AsyncSession,
    company_id: UUID,
    clean_phone: str,
    order_items: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Convierte ítems entrantes del Catálogo Nativo de WhatsApp al formato wa_quick_cart con precios reales y ofertas 1x1."""
    from api.src.customers.models import Customer
    from api.src.marketing.models import CustomerOffer
    from api.src.products.models import Product

    cust = await resolve_best_customer_by_phone(db, company_id, clean_phone)

    cart_out: List[Dict[str, Any]] = []
    now_utc = datetime.now(timezone.utc)
    for raw_it in order_items:
        ret_id = str(raw_it.get("product_retailer_id") or "").strip()
        try:
            qty_i = max(1, int(round(float(raw_it.get("quantity") or 1))))
        except (ValueError, TypeError):
            qty_i = 1
        prod = None
        if raw_it.get("product_id"):
            try:
                prod = await db.get(Product, UUID(str(raw_it["product_id"])))
            except Exception:
                prod = None
        if not prod and ret_id:
            prod = (
                await db.execute(
                    select(Product)
                    .where(Product.company_id == company_id, Product.sku == ret_id)
                    .limit(1)
                )
            ).scalar_one_or_none()
            if not prod:
                try:
                    prod = await db.get(Product, UUID(ret_id))
                except Exception:
                    prod = None

        base_price = float(
            prod.precio_venta if prod and prod.precio_venta else raw_it.get("item_price") or 0
        )
        eff_price = base_price
        if cust and prod:
            active_off = (
                await db.execute(
                    select(CustomerOffer)
                    .where(
                        CustomerOffer.customer_id == cust.id,
                        CustomerOffer.product_id == prod.id,
                        CustomerOffer.usado.is_(False),
                        or_(CustomerOffer.valido_hasta.is_(None), CustomerOffer.valido_hasta >= now_utc),
                    )
                    .order_by(CustomerOffer.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if active_off:
                v = float(active_off.valor or 0)
                if active_off.tipo == "descuento_porcentaje" and base_price > 0:
                    eff_price = base_price * (1.0 - v / 100.0)
                elif v > 0:
                    eff_price = v

        cart_out.append({
            "product_id": str(prod.id) if prod else "",
            "product_retailer_id": str(prod.sku if prod and prod.sku else ret_id),
            "nombre": prod.nombre if prod else f"Producto {ret_id}",
            "item_price": int(round(eff_price)),
            "quantity": qty_i,
        })
    return cart_out


async def create_sales_order_from_whatsapp_cart(
    db: AsyncSession,
    tenant_id: UUID,
    company_id: UUID,
    clean_phone: str,
    push_name: str,
    order_items: List[Dict[str, Any]],
    fulfillment_mode: str = "catalogo",
    delivery_info: Optional[str] = None,
    delivery_fee_pyg: Optional[int] = None,
    meta_cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Convierte un carrito recibido desde WhatsApp (Catálogo u Ofertas Te Extrañamos) en un SalesOrder real."""
    from api.src.customers.models import Customer
    from api.src.marketing.models import CustomerOffer
    from api.src.products.models import Product
    from api.src.sales_orders.models import SalesOrder, SalesOrderItem

    cust = await resolve_best_customer_by_phone(db, company_id, clean_phone)

    now_py = datetime.now(timezone.utc).astimezone(ASU_TZ)
    order_num = f"WA-{now_py.strftime('%y%m%d')}-{random.randint(1000, 9999)}"

    resolved_lines: List[Dict[str, Any]] = []
    has_weighables = False
    subtotal_total = Decimal("0")
    iva_10_total = Decimal("0")
    iva_5_total = Decimal("0")
    base_10_total = Decimal("0")
    base_5_total = Decimal("0")
    base_exenta_total = Decimal("0")

    for raw_it in order_items:
        ret_id = str(raw_it.get("product_retailer_id") or "").strip()
        raw_qty = Decimal(str(raw_it.get("quantity") or 1))
        if raw_qty <= 0:
            raw_qty = Decimal("1")

        prod = None
        if raw_it.get("product_id"):
            try:
                prod = await db.get(Product, UUID(str(raw_it["product_id"])))
            except Exception:
                prod = None
        if not prod and ret_id:
            prod = (
                await db.execute(
                    select(Product)
                    .where(Product.company_id == company_id, Product.sku == ret_id)
                    .limit(1)
                )
            ).scalar_one_or_none()
            if not prod:
                try:
                    prod = await db.get(Product, UUID(ret_id))
                except Exception:
                    prod = None

        wf = get_weighable_fraction(prod) if prod else None
        if wf:
            has_weighables = True
            qty = (raw_qty * wf["fraction_kg"]).quantize(Decimal("0.001"))
            qty_label = f"{int(raw_qty)}× ({wf['label_es']} = {qty.normalize()} kg)"
        else:
            qty = raw_qty
            qty_label = f"{int(raw_qty) if raw_qty == int(raw_qty) else raw_qty}×"

        base_price = float(
            prod.precio_venta
            if prod and prod.precio_venta
            else raw_it.get("item_price") or 0
        )
        effective_price = base_price

        # Si el cliente tiene una CustomerOffer 1x1 vigente ("Te Extrañamos") sobre este producto, respetarla siempre
        if cust and prod:
            now_utc = datetime.now(timezone.utc)
            active_off = (
                await db.execute(
                    select(CustomerOffer)
                    .where(
                        CustomerOffer.customer_id == cust.id,
                        CustomerOffer.product_id == prod.id,
                        CustomerOffer.usado.is_(False),
                        or_(CustomerOffer.valido_hasta.is_(None), CustomerOffer.valido_hasta >= now_utc),
                    )
                    .order_by(CustomerOffer.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if active_off:
                v = float(active_off.valor or 0)
                if active_off.tipo == "descuento_porcentaje" and base_price > 0:
                    effective_price = base_price * (1.0 - v / 100.0)
                elif v > 0:
                    effective_price = v

        unit_price = Decimal(str(int(round(effective_price))))
        line_total = (unit_price * qty).quantize(Decimal("1"))
        tasa = Decimal(str(getattr(prod, "iva_tasa", None) if prod else 10))
        if tasa == Decimal("10"):
            iva_m = (line_total / Decimal("11")).quantize(Decimal("1"))
            iva_10_total += iva_m
            base_10_total += line_total - iva_m
        elif tasa == Decimal("5"):
            iva_m = (line_total / Decimal("21")).quantize(Decimal("1"))
            iva_5_total += iva_m
            base_5_total += line_total - iva_m
        else:
            iva_m = Decimal("0")
            base_exenta_total += line_total

        subtotal_total += line_total
        resolved_lines.append({
            "product_id": prod.id if prod else None,
            "nombre": prod.nombre if prod else f"Producto {ret_id}",
            "cantidad": qty,
            "qty_label": qty_label,
            "is_weighable": bool(wf),
            "precio_unitario": unit_price,
            "iva_tasa": tasa,
            "iva_monto": iva_m,
            "total": line_total,
        })

    # Fallback para product_id NOT NULL en SalesOrderItem si algún ítem no matcheó SKU
    fallback_prod_id = None
    if any(l["product_id"] is None for l in resolved_lines):
        fallback_prod_id = (
            await db.execute(select(Product.id).where(Product.company_id == company_id).limit(1))
        ).scalar_one_or_none()

    applied_delivery_fee = 0
    if fulfillment_mode == "delivery":
        if delivery_fee_pyg is not None:
            applied_delivery_fee = max(0, int(delivery_fee_pyg))
        else:
            d_calc = compute_whatsapp_delivery_fee(meta_cfg, int(subtotal_total))
            applied_delivery_fee = int(d_calc["applied_fee"])

    deliv_dec = Decimal(str(applied_delivery_fee))
    if deliv_dec > Decimal("0"):
        iva_d = (deliv_dec / Decimal("11")).quantize(Decimal("1"))
        iva_10_total += iva_d
        base_10_total += deliv_dec - iva_d

    grand_total = subtotal_total + deliv_dec

    if fulfillment_mode == "delivery":
        fee_lbl = _fmt_pyg(applied_delivery_fee) if applied_delivery_fee > 0 else "GRATIS"
        modality_note = f"🛵 DELIVERY ({fee_lbl}) · Dirección/GPS: {delivery_info or 'Pendiente'}"
    elif fulfillment_mode == "retiro_tienda":
        modality_note = "🏬 RETIRO EN TIENDA (Pick-up preparado)"
    else:
        modality_note = "🛍️ Catálogo WhatsApp · Pendiente confirmar retiro/delivery"

    order = SalesOrder(
        company_id=company_id,
        customer_id=cust.id if cust else None,
        numero=order_num[:20],
        estado="pendiente_aprobacion",
        prioridad="alta",
        moneda="PYG",
        tipo_cambio=Decimal("1"),
        condicion="contado",
        subtotal=grand_total,
        descuento_total=Decimal("0"),
        base_gravada_10=base_10_total,
        base_gravada_5=base_5_total,
        base_exenta=base_exenta_total,
        iva_10=iva_10_total,
        iva_5=iva_5_total,
        total=grand_total,
        costo_delivery=deliv_dec,
        direccion_entrega=delivery_info if fulfillment_mode == "delivery" else None,
        canal_origen="whatsapp",
        modalidad_entrega="delivery" if fulfillment_mode == "delivery" else "retiro_tienda",
        payment_status="pendiente",
        observaciones=(
            f"[WhatsApp Oficial] Cliente: {cust.razon_social if cust else (push_name or clean_phone)} · "
            f"Tel: +{clean_phone} · {modality_note}"
            + (" · ⚖️ INCLUYE PESABLES (pesar en balanza antes de enviar QR)" if has_weighables else "")
        ),
    )
    db.add(order)
    await db.flush()

    for l in resolved_lines:
        pid = l["product_id"] or fallback_prod_id
        if not pid:
            continue
        db.add(
            SalesOrderItem(
                order_id=order.id,
                product_id=pid,
                descripcion=str(l["nombre"])[:300],
                cantidad=l["cantidad"],
                cantidad_pendiente=l["cantidad"],
                precio_unitario=l["precio_unitario"],
                descuento_pct=Decimal("0"),
                iva_tasa=l["iva_tasa"],
                iva_monto=l["iva_monto"],
                total=l["total"],
            )
        )

    await db.flush()

    summary_lines = [
        f"• {l['qty_label']} *{l['nombre']}* — {_fmt_pyg(l['total'])}"
        for l in resolved_lines[:15]
    ]
    if fulfillment_mode == "delivery":
        if applied_delivery_fee > 0:
            summary_lines.append(f"• 1× *Servicio de Delivery* — {_fmt_pyg(applied_delivery_fee)}")
        else:
            summary_lines.append("• 🛵 *Servicio de Delivery* — *¡GRATIS!*")
    return {
        "order_id": str(order.id),
        "numero": order.numero,
        "products_subtotal": int(subtotal_total),
        "delivery_fee": int(applied_delivery_fee),
        "total": int(grand_total),
        "items_count": len(resolved_lines),
        "items_summary": "\n".join(summary_lines),
        "has_weighables": has_weighables,
        "customer_id": str(cust.id) if cust else None,
        "customer_name": cust.razon_social if cust else (push_name or "Cliente"),
        "customer_doc": (cust.ci or cust.ruc or "") if cust else "",
    }


async def generate_payment_qr_for_order(
    db: AsyncSession,
    company_id: UUID,
    order_id: str,
    order_numero: str,
    total_pyg: int,
    method: str,
    customer_doc: Optional[str] = None,
    is_pt: bool = False,
) -> Dict[str, Any]:
    """Genera cobro dinámico Bancard QR o PlugPay PIX usando sesión aislada (evita conflicto con savepoint del webhook)."""
    from api.src.db import async_session_factory
    from api.src.sales_orders.models import SalesOrder
    from api.src.whatsapp.virtual_card import render_payment_qr_png

    order = await db.get(SalesOrder, UUID(str(order_id)))

    if method == "bancard_qr":
        try:
            from api.src.bancard_qr import service as bancard_qr_service

            async with async_session_factory() as pay_db:
                tx = await bancard_qr_service.generate_qr(
                    db=pay_db,
                    company_id=str(company_id),
                    amount=int(total_pyg),
                    description=f"Pedido {order_numero} Extra Supermercado",
                    punto_emision="WA",
                    cajero_id=None,
                )
            qr_str = (tx.qr_data or "").strip()
            png_bytes = None
            if qr_str:
                png_bytes = render_payment_qr_png(
                    gateway_title="PAGO CON BANCARD QR",
                    order_numero=order_numero,
                    amount_display=_fmt_pyg(total_pyg),
                    qr_payload=qr_str,
                    is_pt=is_pt,
                )
            elif tx.qr_url:
                import httpx
                async with httpx.AsyncClient(timeout=10.0) as h_client:
                    r_img = await h_client.get(tx.qr_url)
                    if r_img.status_code == 200:
                        png_bytes = r_img.content
            if not png_bytes:
                return {"success": False, "detail": "Bancard no devolvió imagen ni cadena QR"}
            if order:
                order.estado = "aprobado"
                order.payment_method = "bancard_qr"
                order.payment_ref = tx.hook_alias
                order.observaciones = f"{order.observaciones or ''}\n[Bancard QR] alias={tx.hook_alias} · {_fmt_pyg(total_pyg)}".strip()
                await db.flush()
            caption = (
                f"💳 *Bancard QR — Pedido {order_numero}*\n"
                f"💰 Monto exacto: *{_fmt_pyg(total_pyg)}*\n\n"
                f"Escaneá este QR desde cualquier app bancaria o billetera de Paraguay para pagar al instante.\n"
                f"_Cuando completes el pago, tocá *✅ Ya pagué* abajo para confirmarlo en segundos._"
                if not is_pt
                else f"💳 *Bancard QR — Pedido {order_numero}*\n"
                f"💰 Valor exato: *{_fmt_pyg(total_pyg)}*\n\n"
                f"Escaneie este QR no seu app bancário do Paraguai e toque em *✅ Já paguei* abaixo."
            )
            return {
                "success": True,
                "png_bytes": png_bytes,
                "caption": caption,
                "hook_alias": tx.hook_alias,
                "gateway": "bancard_qr",
                "reference": tx.hook_alias,
            }
        except Exception as exc:
            logger.warning(f"Error generando Bancard QR para pedido {order_numero}: {exc}")
            return {"success": False, "detail": str(exc)}

    if method == "plugpay_pix":
        cpf_digits = re.sub(r"\D", "", str(customer_doc or ""))
        if len(cpf_digits) < 11:
            return {"success": False, "needs_cpf": True}
        try:
            from api.src.plugpay import service as plugpay_service, transactions_service as plugpay_tx_service

            async with async_session_factory() as pay_db:
                pix_res = await plugpay_service.create_pix(
                    db=pay_db,
                    company_id=str(company_id),
                    monto=float(total_pyg),
                    moneda="PYG",
                    customer_cpf=cpf_digits[:11],
                )
                val_brl_raw = pix_res.get("valueBRL") or pix_res.get("value_brl")
                try:
                    val_brl = float(val_brl_raw) if val_brl_raw is not None else None
                except (ValueError, TypeError):
                    val_brl = None
                try:
                    await plugpay_tx_service.log_transaction(
                        pay_db,
                        str(company_id),
                        sale_id=None,
                        customer_id=str(order.customer_id) if order and order.customer_id else None,
                        tipo_operacion="pix",
                        id_transacao=str(pix_res.get("IdTransacao") or pix_res.get("idTransacao") or ""),
                        referencia_interna=pix_res.get("referenciaInterna"),
                        qr_code_id=pix_res.get("qrCodeId"),
                        qr_code_string_image=pix_res.get("qrCodeStringImage"),
                        moneda_origen="PYG",
                        monto_origen=float(total_pyg),
                        value_brl=val_brl,
                        exitosa=True,
                        raw_response=pix_res,
                    )
                except Exception as log_exc:
                    logger.warning(f"No se pudo registrar log PlugPay PIX WhatsApp: {log_exc}")

            emv = (
                pix_res.get("qrCodeCopiaCola")
                or pix_res.get("qrCode")
                or pix_res.get("qr_code")
                or pix_res.get("emv")
                or pix_res.get("payload")
                or (pix_res.get("data") or {}).get("qrCodeCopiaCola")
                or (pix_res.get("data") or {}).get("qrCode")
                or ""
            )
            b64_img = pix_res.get("qrCodeStringImage") or (pix_res.get("data") or {}).get("qrCodeStringImage")
            ref_id = str(pix_res.get("referenciaInterna") or pix_res.get("reference") or pix_res.get("IdTransacao") or "")
            if not emv and not b64_img:
                return {"success": False, "detail": "PlugPay no devolvió código PIX (qrCodeCopiaCola)"}

            brl_fmt = (
                f"R$ {val_brl:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
                if val_brl is not None
                else None
            )
            png_bytes = render_payment_qr_png(
                gateway_title="PAGAMENTO PIX BRASIL" if is_pt else "PAGO CON PIX BRASIL",
                order_numero=order_numero,
                amount_display=brl_fmt or _fmt_pyg(total_pyg),
                sub_amount_display=f"Equivalente a {_fmt_pyg(total_pyg)}" if brl_fmt else None,
                qr_payload=str(emv or ""),
                fallback_qr_base64=b64_img,
                is_pt=is_pt,
            )
            if order:
                order.estado = "aprobado"
                order.payment_method = "plugpay_pix"
                order.payment_ref = ref_id
                brl_note = f" ({brl_fmt})" if brl_fmt else ""
                order.observaciones = f"{order.observaciones or ''}\n[PlugPay PIX] ref={ref_id} · {_fmt_pyg(total_pyg)}{brl_note}".strip()
                await db.flush()
            amt_line = f"*{brl_fmt}* ({_fmt_pyg(total_pyg)})" if brl_fmt else f"*{_fmt_pyg(total_pyg)}*"
            caption = (
                f"🇧🇷 *PIX PlugPay — Pedido {order_numero}*\n"
                f"💰 Valor: {amt_line}\n\n"
                f"Escaneie o QR acima ou copie o código *PIX Copia e Cola* logo abaixo 👇\n"
                f"_Após pagar, toque em *✅ Já paguei* para confirmar na hora._"
                if is_pt
                else f"🇧🇷 *PIX PlugPay — Pedido {order_numero}*\n"
                f"💰 Monto: {amt_line}\n\n"
                f"Escaneá el QR de arriba o copiá el código *PIX Copia y Pega* que te enviamos abajo 👇\n"
                f"_Cuando completes el pago, tocá *✅ Ya pagué* para confirmarlo al instante._"
            )
            return {
                "success": True,
                "png_bytes": png_bytes,
                "caption": caption,
                "pix_emv": str(emv) if emv else None,
                "gateway": "plugpay_pix",
                "reference": ref_id,
            }
        except Exception as exc:
            logger.warning(f"Error generando PlugPay PIX para pedido {order_numero}: {exc}")
            return {"success": False, "detail": str(exc)}

    # Pago al retirar / contra entrega
    if order:
        order.estado = "aprobado"
        order.payment_method = "efectivo_retiro"
        order.payment_status = "al_retirar"
        order.observaciones = f"{order.observaciones or ''}\n[Pago al retirar / contra entrega confirmado vía WhatsApp]".strip()
        await db.flush()
    caption = (
        f"✅ *Pedido {order_numero} confirmado!*\n"
        f"💰 Total estimado: *{_fmt_pyg(total_pyg)}* _(pago al retirar / contra entrega)_.\n\n"
        f"Ya pasamos tu lista al equipo de preparación de *Extra Supermercado Mayorista*. Te avisamos apenas esté listo 🛒"
        if not is_pt
        else f"✅ *Pedido {order_numero} confirmado!*\n"
        f"💰 Total estimado: *{_fmt_pyg(total_pyg)}* _(pagamento na retirada / entrega)_.\n\n"
        f"Já enviamos sua lista para a equipe do *Extra Supermercado Mayorista*. Avisaremos assim que estiver pronto 🛒"
    )
    return {"success": True, "png_bytes": None, "caption": caption}


async def notify_supervision_new_order(
    order_numero: str,
    customer_name: str,
    customer_phone: str,
    total_pyg: int,
    items_summary: str,
    alert_phones_raw: Optional[str],
    payment_label: str = "Pendiente de elegir medio de pago",
    fulfillment_label: Optional[str] = None,
) -> int:
    """Notifica vía Evolution API (costo $0) a los números de Supervisión configurados cuando ingresa un pedido WhatsApp."""
    if not alert_phones_raw or not str(alert_phones_raw).strip():
        return 0
    from api.src.whatsapp.evolution_client import evolution_client

    raw_list = re.split(r"[,;\n]+", str(alert_phones_raw))
    phones: List[str] = []
    for raw in raw_list:
        d = re.sub(r"\D", "", raw)
        if not d or len(d) < 8:
            continue
        if d.startswith("09") and len(d) == 10:
            d = "595" + d[1:]
        elif len(d) == 9 and d.startswith("9"):
            d = "595" + d
        if d not in phones:
            phones.append(d)

    if not phones:
        return 0

    now_py = datetime.now(timezone.utc).astimezone(ASU_TZ).strftime("%d/%m %H:%M")
    fulfill_line = f"🚚 Entrega: *{fulfillment_label}*\n" if fulfillment_label else ""
    msg = (
        f"🚨 *NUEVO PEDIDO WHATSAPP — {order_numero}*\n"
        f"🕒 {now_py} hs\n"
        f"👤 Cliente: *{customer_name}*\n"
        f"📱 Teléfono: +{re.sub(r'[^0-9]', '', customer_phone)}\n"
        f"{fulfill_line}"
        f"💳 Estado pago: *{payment_label}*\n\n"
        f"📦 *Detalle:*\n{items_summary}\n\n"
        f"💰 *Total:* {_fmt_pyg(total_pyg)}\n"
        f"🔗 Revisar en InteliMarket: https://intelimarket.superextra.com.py/sales-orders"
    )
    sent = 0
    for p in phones:
        try:
            await evolution_client.send_text_message(p, msg)
            sent += 1
        except Exception as exc:
            logger.warning(f"No se pudo notificar pedido {order_numero} a supervisión {p}: {exc}")
    return sent
