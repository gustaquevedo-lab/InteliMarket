"""
Generador en Backend de Tarjeta Virtual Extra Club (Opción C: Pase Vertical Modo Caja + Botones Interactivos)
y alta/normalización automática de socios con Padrón TSJE (padron.db) + QR UUID v4 escaneable en POS.
"""
from __future__ import annotations

import io
import logging
import math
import os
import re
import sqlite3
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("whatsapp.virtual_card")

_REPO_ROOT = Path(__file__).resolve().parents[3]
_LOGO_CANDIDATES = [
    _REPO_ROOT / "ui-web" / "public" / "logo_extra.png",
    Path("/var/www/intelimarket-ui/current/logo_extra.png"),
]
_ANVERSO_CANDIDATES = [
    _REPO_ROOT / "ui-web" / "public" / "tarjeta_anverso.jpg",
    Path("/var/www/intelimarket-ui/current/tarjeta_anverso.jpg"),
]

_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)

NAVY_BG = (0, 22, 84)
ORANGE = (255, 128, 0)
ORANGE_SOFT = (245, 154, 62)
WHITE = (255, 255, 255)
MUTED = (165, 184, 226)
EMERALD = (16, 185, 129)


def _find_font_file(kind: str) -> Optional[str]:
    """Localiza fuentes TrueType tanto en Linux (VM reportlab/dejavu) como en macOS."""
    rl_fonts: Optional[Path] = None
    try:
        import reportlab  # type: ignore

        rl_fonts = Path(reportlab.__file__).resolve().parent / "fonts"
    except Exception:
        rl_fonts = None

    candidates = {
        "bold": [
            "/System/Library/Fonts/Supplemental/Arial Black.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            *([str(rl_fonts / "VeraBd.ttf")] if rl_fonts else []),
        ],
        "regular": [
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            *([str(rl_fonts / "Vera.ttf")] if rl_fonts else []),
        ],
        "mono": [
            "/System/Library/Fonts/Menlo.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            *([str(rl_fonts / "Vera.ttf")] if rl_fonts else []),
        ],
    }
    for p in candidates.get(kind, []):
        if os.path.exists(p):
            return p
    return None


@lru_cache(maxsize=64)
def _fnt(kind: str, size: int):
    try:
        fp = _find_font_file(kind)
        if fp:
            return ImageFont.truetype(fp, size)
    except Exception:
        pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


@lru_cache(maxsize=1)
def _get_mascot_rgba() -> Optional[Image.Image]:
    """Extrae y cachea en RAM la mascota oficial del elefantito de Extra Club desde tarjeta_anverso.jpg."""
    anv_path = next((p for p in _ANVERSO_CANDIDATES if p.exists()), None)
    if not anv_path:
        return None
    src = Image.open(anv_path).convert("RGBA")
    crop = src.crop((920, 232, 1575, 995))
    px = crop.load()
    w, h = crop.size
    bg_r, bg_g, bg_b = 0, 22, 84
    for y in range(h):
        for x in range(w):
            if (x < 120 and y > 640) or (y < 22 and px[x, y][0] > 180 and px[x, y][2] < 40):
                px[x, y] = (bg_r, bg_g, bg_b, 0)
                continue
            r, g, b, _ = px[x, y]
            dist = math.sqrt((r - bg_r) ** 2 + (g - bg_g) ** 2 + (b - bg_b) ** 2)
            if dist < 14:
                px[x, y] = (r, g, b, 0)
            elif dist < 34:
                alpha = int(((dist - 14) / 20.0) * 255)
                px[x, y] = (r, g, b, alpha)
    return crop


def _build_qr_pil(
    uuid_text: str,
    target_px: int = 555,
    preserve_case: bool = False,
    error_level: str = "H",
) -> Image.Image:
    """Dibuja el QR módulo por módulo en píxeles enteros (#000000 sobre #FFFFFF).
    IMPORTANTE: preserve_case=True es obligatorio para cadenas EMVCo de Bancard QR y PIX (CRC16 sensible a mayúsculas)."""
    import qrcode

    err_const = (
        qrcode.constants.ERROR_CORRECT_M
        if str(error_level).upper() == "M"
        else qrcode.constants.ERROR_CORRECT_H
    )
    qr = qrcode.QRCode(
        version=None,
        error_correction=err_const,
        box_size=1,
        border=0,
    )
    clean_payload = uuid_text.strip() if preserve_case else uuid_text.strip().lower()
    qr.add_data(clean_payload)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    n = len(matrix)
    mod = max(1, target_px // n)
    side = mod * n
    img = Image.new("RGB", (side, side), WHITE)
    draw = ImageDraw.Draw(img)
    for r in range(n):
        row = matrix[r]
        for c in range(n):
            if row[c]:
                x0, y0 = c * mod, r * mod
                draw.rectangle([x0, y0, x0 + mod - 1, y0 + mod - 1], fill=(0, 0, 0))
    return img


def _fit_text(draw: ImageDraw.ImageDraw, text: str, kind: str, max_size: int, min_size: int, max_width: int):
    sz = max_size
    while sz > min_size:
        font = _fnt(kind, sz)
        w = draw.textbbox((0, 0), text, font=font)[2]
        if w <= max_width:
            return font, text
        sz -= 2
    font = _fnt(kind, min_size)
    trimmed = text
    while len(trimmed) > 4 and draw.textbbox((0, 0), trimmed + "…", font=font)[2] > max_width:
        trimmed = trimmed[:-1]
    return font, (trimmed + "…" if trimmed != text else trimmed)


def render_virtual_card_png(
    nombre: str,
    documento: str,
    uuid_socio: str,
    ciudad: str = "PEDRO JUAN CABALLERO",
    is_pt: bool = False,
) -> bytes:
    """Renderiza el Pase Vertical 'Modo Caja Express' (1080x1680 px) de la Opción C y retorna PNG bytes."""
    W, H = 1080, 1680
    img = Image.new("RGBA", (W, H), NAVY_BG + (255,))

    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse([140, 320, 940, 1120], fill=(32, 108, 245, 65))
    gdraw.ellipse([-100, -80, 520, 420], fill=(255, 128, 0, 40))
    glow = glow.filter(ImageFilter.GaussianBlur(65))
    img = Image.alpha_composite(img, glow)
    draw = ImageDraw.Draw(img)

    # Franjas naranjas superior e inferior
    draw.rectangle([0, 0, W, 22], fill=ORANGE)
    draw.rectangle([0, H - 22, W, H], fill=ORANGE)

    # Logo oficial en pastilla blanca
    logo_path = next((p for p in _LOGO_CANDIDATES if p.exists()), None)
    if logo_path:
        logo = Image.open(logo_path).convert("RGBA")
        target_w = 260
        target_h = int(logo.height * (target_w / logo.width))
        logo_r = logo.resize((target_w, target_h), Image.Resampling.LANCZOS)
        pad_x, pad_y = 22, 14
        draw.rounded_rectangle([64, 66, 64 + target_w + pad_x * 2, 66 + target_h + pad_y * 2], radius=18, fill=WHITE)
        img.paste(logo_r, (64 + pad_x, 66 + pad_y), logo_r)

    # Mascota oficial Extra Club
    mascot = _get_mascot_rgba()
    if mascot:
        mw = 270
        mh = int(mascot.height * (mw / mascot.width))
        mascot_r = mascot.resize((mw, mh), Image.Resampling.LANCZOS)
        img.paste(mascot_r, (W - mw - 42, 44), mascot_r)

    # Título y subtítulo bilingüe
    draw.text((64, 198), "EXTRA CLUB", font=_fnt("bold", 78), fill=ORANGE)
    sub_hdr = "PREMIAMOS SUA FIDELIDADE" if is_pt else "TE PREMIAMOS POR TU FIDELIDAD"
    draw.text((68, 294), sub_hdr, font=_fnt("bold", 26), fill=WHITE)

    pill_txt = "PASSE DIGITAL ATIVO" if is_pt else "PASE DIGITAL ACTIVO"
    draw.rounded_rectangle([64, 344, 392, 394], radius=25, fill=(10, 72, 68), outline=EMERALD, width=2)
    draw.ellipse([84, 361, 100, 377], fill=(52, 211, 153))
    draw.text((114, 357), pill_txt, font=_fnt("bold", 20), fill=WHITE)

    # Bloque central blanco con QR UUID gigante para escáner de caja
    qr_img = _build_qr_pil(uuid_socio, 555)
    card_w, card_h = 780, 740
    cx0, cy0 = (W - card_w) // 2, 436
    draw.rounded_rectangle([cx0 + 6, cy0 + 10, cx0 + card_w + 6, cy0 + card_h + 10], radius=40, fill=(0, 8, 36, 140))
    draw.rounded_rectangle([cx0, cy0, cx0 + card_w, cy0 + card_h], radius=40, fill=WHITE)

    qx = cx0 + (card_w - qr_img.width) // 2
    qy = cy0 + 48
    img.paste(qr_img, (qx, qy))

    pill_y = qy + qr_img.height + 28
    draw.rounded_rectangle([cx0 + 110, pill_y, cx0 + card_w - 110, pill_y + 58], radius=29, fill=NAVY_BG)
    txt_scan = "APRESENTAR ESTE QR NO CAIXA" if is_pt else "PRESENTAR ESTE QR EN CAJA"
    f_scan = _fnt("bold", 22)
    tw = draw.textbbox((0, 0), txt_scan, font=f_scan)[2]
    draw.text((cx0 + (card_w - tw) // 2, pill_y + 16), txt_scan, font=f_scan, fill=WHITE)

    # Ficha inferior con datos del socio
    panel_y0, panel_y1 = 1222, 1536
    draw.rounded_rectangle([64, panel_y0, W - 64, panel_y1], radius=30, fill=(8, 28, 96), outline=ORANGE, width=2)

    lbl_tit = "SÓCIO TITULAR" if is_pt else "SOCIO TITULAR"
    draw.text((104, panel_y0 + 28), lbl_tit, font=_fnt("bold", 20), fill=ORANGE_SOFT)
    clean_name = (nombre or "SOCIO EXTRA CLUB").strip().upper()
    f_name, fitted_name = _fit_text(draw, clean_name, "bold", 38, 24, W - 208)
    draw.text((104, panel_y0 + 60), fitted_name, font=f_name, fill=WHITE)

    draw.line([(104, panel_y0 + 126), (W - 104, panel_y0 + 126)], fill=(70, 95, 165), width=2)

    lbl_doc = "DOCUMENTO / CPF / CI" if is_pt else "CÉDULA / RUC"
    draw.text((104, panel_y0 + 148), lbl_doc, font=_fnt("bold", 19), fill=ORANGE_SOFT)
    draw.text((104, panel_y0 + 178), (documento or "—").strip().upper()[:20], font=_fnt("bold", 32), fill=WHITE)

    lbl_city = "CIDADE" if is_pt else "CIUDAD"
    draw.text((480, panel_y0 + 148), lbl_city, font=_fnt("bold", 19), fill=ORANGE_SOFT)
    city_clean = (ciudad or ("PONTA PORÃ / PJC" if is_pt else "PEDRO JUAN CABALLERO")).strip().upper()
    f_city, fitted_city = _fit_text(draw, city_clean, "bold", 28, 19, W - 560)
    draw.text((480, panel_y0 + 180), fitted_city, font=f_city, fill=WHITE)

    draw.text((104, panel_y0 + 252), f"UUID: {uuid_socio.upper()}", font=_fnt("mono", 20), fill=MUTED)

    lema = "SEMPRE COM VOCÊ, SEMPRE EXTRA  ·  SUPEREXTRA.COM.PY" if is_pt else "SIEMPRE CON VOS, SIEMPRE EXTRA  ·  SUPEREXTRA.COM.PY"
    f_lema = _fnt("bold", 22)
    lw = draw.textbbox((0, 0), lema, font=f_lema)[2]
    draw.text(((W - lw) // 2, 1584), lema, font=f_lema, fill=WHITE)

    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def lookup_tsje_name(ci_digits: str) -> Optional[str]:
    """Consulta el nombre oficial en padron.db del TSJE (5.056.228 electores) como primera fuente de verdad."""
    if not ci_digits or not ci_digits.isdigit():
        return None
    padron_paths = [
        "/home/intellihouse/intelimarket/padron.db",
        os.path.expanduser("~/Library/CloudStorage/OneDrive-Personal/Dev/Bingo30k/padron.db"),
        "padron.db",
    ]
    for pp in padron_paths:
        if os.path.exists(pp):
            try:
                with sqlite3.connect(pp, timeout=1.5) as con_p:
                    row = con_p.cursor().execute(
                        "SELECT nombre, apellido FROM electors WHERE ci = ?", (ci_digits,)
                    ).fetchone()
                    if row:
                        full = f"{row[0] or ''} {row[1] or ''}".strip().upper()
                        if full:
                            return full
            except Exception as exc:
                logger.warning(f"Consulta padron.db falló para CI {ci_digits}: {exc}")
            break
    return None


def _format_ci_display(raw_doc: str, is_pt: bool) -> str:
    clean = re.sub(r"[^0-9A-Za-z-]", "", (raw_doc or "").strip())
    if not is_pt and clean.isdigit() and 5 <= len(clean) <= 8:
        return f"{int(clean):,}".replace(",", ".")
    return clean[:20] or "—"


async def get_customer_loyalty_summary(db: AsyncSession, company_id: uuid.UUID, customer_id: uuid.UUID) -> Dict[str, int]:
    """Calcula puntos netos acumulados y su equivalencia en Guaraníes para canje en caja."""
    from api.src.loyalty.models import LoyaltyConfig, LoyaltyPoints

    pts_sum = (
        await db.execute(
            select(func.coalesce(func.sum(LoyaltyPoints.puntos), 0)).where(
                LoyaltyPoints.company_id == company_id,
                LoyaltyPoints.customer_id == customer_id,
            )
        )
    ).scalar() or 0
    cfg = (
        await db.execute(select(LoyaltyConfig).where(LoyaltyConfig.company_id == company_id).limit(1))
    ).scalar_one_or_none()
    gs_per_pt = int(cfg.guarani_por_punto) if cfg and cfg.guarani_por_punto else 100
    welcome_pts = int(cfg.bienvenida_puntos) if cfg and cfg.bienvenida_puntos else 50
    net_pts = max(0, int(pts_sum))
    return {
        "points": net_pts,
        "guarani_value": net_pts * gs_per_pt,
        "welcome_points_cfg": welcome_pts,
    }


async def register_or_get_extraclub_member(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    phone_digits: str,
    documento_raw: Optional[str] = None,
    nombre_input: Optional[str] = None,
    ciudad_input: Optional[str] = None,
    is_pt: bool = False,
) -> Dict[str, Any]:
    """
    Busca o registra al socio Extra Club normalizando nombre oficial en TSJE (padron.db),
    garantizando un UUID v4 escaneable en POS y renderizando su Tarjeta Virtual Opción C.
    """
    from api.src.companies.models import Company
    from api.src.customers.models import Customer
    from api.src.customers.service import compute_dv_set
    from api.src.loyalty.models import LoyaltyPoints

    comp = (
        await db.execute(select(Company).where(Company.tenant_id == tenant_id).limit(1))
    ).scalar_one_or_none()
    company_id = comp.id if comp else tenant_id

    doc_clean = re.sub(r"[^0-9A-Za-z-]", "", (documento_raw or "").strip())
    doc_digits = re.sub(r"\D", "", doc_clean)
    tail_phone = phone_digits[-8:] if len(phone_digits) >= 8 else phone_digits

    # 1. Buscar socio existente por CI/RUC primero, o por teléfono si no envió documento aún
    cust: Optional[Customer] = None
    if doc_digits and len(doc_digits) >= 5:
        cust = (
            await db.execute(
                select(Customer)
                .where(
                    Customer.company_id == company_id,
                    Customer.activo.is_(True),
                    or_(
                        Customer.ci == doc_digits,
                        Customer.ci == doc_clean,
                        Customer.ruc.ilike(f"{doc_digits}%"),
                    ),
                )
                .limit(1)
            )
        ).scalar_one_or_none()

    if not cust and tail_phone:
        cust = (
            await db.execute(
                select(Customer)
                .where(
                    Customer.company_id == company_id,
                    Customer.activo.is_(True),
                    Customer.telefono.ilike(f"%{tail_phone}%"),
                )
                .limit(1)
            )
        ).scalar_one_or_none()

    # 2. Consultar TSJE (primera fuente de verdad para Cédulas paraguayas)
    tsje_name = None
    if not is_pt and doc_digits and 5 <= len(doc_digits) <= 8:
        tsje_name = lookup_tsje_name(doc_digits)

    resolved_name = (
        tsje_name
        or (cust.razon_social if cust and cust.razon_social else None)
        or (nombre_input or "").strip().upper()
        or "SOCIO EXTRA CLUB"
    )
    resolved_city = (
        (ciudad_input or "").strip().upper()
        or (cust.ciudad if cust and cust.ciudad else None)
        or ("PONTA PORÃ" if is_pt else "PEDRO JUAN CABALLERO")
    )[:100]

    is_new_member = False
    if not cust:
        if not doc_digits:
            return {"needs_document": True}
        is_new_member = True
        ruc_val = doc_clean[:20]
        if not is_pt and "-" not in doc_clean and doc_digits.isdigit():
            ruc_val = f"{doc_digits}-{compute_dv_set(doc_digits)}"[:20]
        new_uuid = str(uuid.uuid4())
        cust = Customer(
            company_id=company_id,
            tipo_persona="fisica",
            tipo="consumidor_final",
            ci=(doc_digits or doc_clean)[:20],
            ruc=ruc_val,
            razon_social=resolved_name[:255],
            nombre_fantasia=resolved_name[:255],
            ciudad=resolved_city,
            telefono=phone_digits[:20],
            idioma="pt" if is_pt else "es",
            whatsapp_valido=True,
            extra_club_numero=new_uuid,
            activo=True,
        )
        db.add(cust)
        await db.flush()
    else:
        # Actualizar teléfono, idioma, nombre TSJE (si el actual era genérico) y garantizar UUID v4 escaneable
        if tsje_name and (not cust.razon_social or len(cust.razon_social.strip()) < 5):
            cust.razon_social = tsje_name[:255]
        if phone_digits:
            cust.telefono = phone_digits[:20]
        cust.whatsapp_valido = True
        cust.idioma = "pt" if is_pt else (cust.idioma or "es")
        if doc_digits and not cust.ci:
            cust.ci = doc_digits[:20]
        if ciudad_input and not cust.ciudad:
            cust.ciudad = resolved_city
        curr_ec = (cust.extra_club_numero or "").strip()
        if not _UUID_RE.match(curr_ec):
            cust.extra_club_numero = str(uuid.uuid4())
            is_new_member = True
        await db.flush()

    loyalty = await get_customer_loyalty_summary(db, company_id, cust.id)

    # Acreditar puntos de bienvenida si es alta nueva y no tenía movimientos
    if is_new_member and loyalty["points"] == 0 and loyalty["welcome_points_cfg"] > 0:
        try:
            async with db.begin_nested():
                db.add(
                    LoyaltyPoints(
                        company_id=company_id,
                        customer_id=cust.id,
                        tipo="bienvenida",
                        puntos=loyalty["welcome_points_cfg"],
                        referencia_tipo="whatsapp_alta_extraclub",
                        referencia_id=str(cust.extra_club_numero),
                        descripcion="Bono de bienvenida por alta digital Extra Club en WhatsApp",
                    )
                )
            loyalty = await get_customer_loyalty_summary(db, company_id, cust.id)
        except Exception as pts_exc:
            logger.warning(f"No se pudieron acreditar puntos bienvenida a {cust.id}: {pts_exc}")

    doc_display = _format_ci_display(cust.ci or cust.ruc or doc_clean, is_pt=is_pt)
    png_bytes = render_virtual_card_png(
        nombre=cust.razon_social,
        documento=doc_display,
        uuid_socio=str(cust.extra_club_numero),
        ciudad=cust.ciudad or resolved_city,
        is_pt=is_pt,
    )

    return {
        "needs_document": False,
        "customer": cust,
        "is_new": is_new_member,
        "tsje_verified": bool(tsje_name),
        "points": loyalty["points"],
        "guarani_value": loyalty["guarani_value"],
        "png_bytes": png_bytes,
    }


def render_checkout_qr_png(
    nombre: str,
    documento: str,
    qr_payload: str,
    is_pt: bool = False,
) -> bytes:
    """Genera un pase QR limpio y de alto contraste para clientes aún no socios Extra Club (escaneable en caja)."""
    W, H = 720, 880
    img = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    draw = ImageDraw.Draw(img)

    # Header azul marino Extra Supermercado
    draw.rectangle((0, 0, W, 150), fill=NAVY_BG)
    draw.rectangle((0, 150, W, 160), fill=ORANGE)

    logo_path = next((p for p in _LOGO_CANDIDATES if p.exists()), None)
    if logo_path:
        try:
            logo = Image.open(logo_path).convert("RGBA")
            logo.thumbnail((220, 74), Image.Resampling.LANCZOS)
            pill_w = logo.width + 36
            pill_h = logo.height + 20
            px0 = (W - pill_w) // 2
            draw.rounded_rectangle((px0, 26, px0 + pill_w, 26 + pill_h), radius=16, fill=WHITE)
            img.paste(logo, (px0 + 18, 26 + 10), logo)
        except Exception:
            pass

    title = "QR DE DESCONTOS NO CAIXA" if is_pt else "QR DE DESCUENTOS EN CAJA"
    f_title, title = _fit_text(draw, title, "bold", 26, 18, W - 80)
    tw = draw.textlength(title, font=f_title)
    draw.text(((W - tw) / 2, 184), title, font=f_title, fill=NAVY_BG)

    # QR de alto contraste centrado (preservando mayúsculas/minúsculas exactas)
    qr_img = _build_qr_pil(qr_payload, target_px=470, preserve_case=True)
    qx = (W - qr_img.width) // 2
    qy = 232
    draw.rounded_rectangle((qx - 18, qy - 18, qx + qr_img.width + 18, qy + qr_img.height + 18), radius=24, fill=(248, 250, 252, 255), outline=(226, 232, 240, 255), width=3)
    img.paste(qr_img, (qx, qy))

    # Nombre y documento del cliente
    clean_name = (nombre or "Cliente Extra").strip().upper()
    f_name, clean_name = _fit_text(draw, clean_name, "bold", 28, 18, W - 80)
    nw = draw.textlength(clean_name, font=f_name)
    draw.text(((W - nw) / 2, 742), clean_name, font=f_name, fill=NAVY_BG)

    doc_txt = f"{'Doc.' if is_pt else 'CI / RUC'}: {documento or '—'}"
    f_doc = _fnt("regular", 22)
    dw = draw.textlength(doc_txt, font=f_doc)
    draw.text(((W - dw) / 2, 784), doc_txt, font=f_doc, fill=(71, 85, 105, 255))

    foot = "Apresente este QR no caixa • Extra Supermercado" if is_pt else "Presentá este QR en caja • Extra Supermercado"
    f_foot = _fnt("regular", 18)
    fw = draw.textlength(foot, font=f_foot)
    draw.text(((W - fw) / 2, 832), foot, font=f_foot, fill=(100, 116, 139, 255))

    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_payment_qr_png(
    gateway_title: str,
    order_numero: str,
    amount_display: str,
    qr_payload: str,
    sub_amount_display: Optional[str] = None,
    fallback_qr_base64: Optional[str] = None,
    is_pt: bool = False,
) -> bytes:
    """Renderiza tarjeta oficial de pago QR (Bancard QR / PlugPay PIX) preservando el EMVCo exacto."""
    import base64

    W, H = 760, 940
    img = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    draw = ImageDraw.Draw(img)

    draw.rectangle((0, 0, W, 150), fill=NAVY_BG)
    draw.rectangle((0, 150, W, 162), fill=ORANGE)

    logo_path = next((p for p in _LOGO_CANDIDATES if p.exists()), None)
    if logo_path:
        try:
            logo = Image.open(logo_path).convert("RGBA")
            logo.thumbnail((220, 74), Image.Resampling.LANCZOS)
            pill_w = logo.width + 36
            pill_h = logo.height + 20
            px0 = (W - pill_w) // 2
            draw.rounded_rectangle((px0, 26, px0 + pill_w, 26 + pill_h), radius=16, fill=WHITE)
            img.paste(logo, (px0 + 18, 26 + 10), logo)
        except Exception:
            pass

    f_title, fitted_title = _fit_text(draw, gateway_title.upper(), "bold", 28, 18, W - 80)
    tw = draw.textlength(fitted_title, font=f_title)
    draw.text(((W - tw) / 2, 184), fitted_title, font=f_title, fill=NAVY_BG)

    if qr_payload and qr_payload.strip():
        qr_img = _build_qr_pil(qr_payload.strip(), target_px=490, preserve_case=True, error_level="M")
    elif fallback_qr_base64:
        b64_clean = fallback_qr_base64.split(",")[-1].strip()
        qr_img = Image.open(io.BytesIO(base64.b64decode(b64_clean))).convert("RGB")
        qr_img = qr_img.resize((490, 490), Image.Resampling.NEAREST)
    else:
        raise ValueError("Sin datos QR para renderizar")

    qx = (W - qr_img.width) // 2
    qy = 236
    draw.rounded_rectangle(
        (qx - 20, qy - 20, qx + qr_img.width + 20, qy + qr_img.height + 20),
        radius=24,
        fill=(248, 250, 252, 255),
        outline=(203, 213, 225, 255),
        width=3,
    )
    img.paste(qr_img, (qx, qy))

    f_amt, fitted_amt = _fit_text(draw, amount_display, "bold", 40, 24, W - 80)
    aw = draw.textlength(fitted_amt, font=f_amt)
    draw.text(((W - aw) / 2, 760), fitted_amt, font=f_amt, fill=NAVY_BG)

    y_ord = 814
    if sub_amount_display:
        f_sub = _fnt("bold", 22)
        sw = draw.textlength(sub_amount_display, font=f_sub)
        draw.text(((W - sw) / 2, 810), sub_amount_display, font=f_sub, fill=(71, 85, 105, 255))
        y_ord = 844

    ord_txt = f"PEDIDO: {order_numero}"
    f_ord = _fnt("bold", 22)
    ow = draw.textlength(ord_txt, font=f_ord)
    draw.text(((W - ow) / 2, y_ord), ord_txt, font=f_ord, fill=ORANGE)

    foot = (
        "Escaneie no seu aplicativo bancário • Extra Supermercado"
        if is_pt
        else "Escaneá desde tu app bancaria • Extra Supermercado"
    )
    f_foot = _fnt("regular", 18)
    fw = draw.textlength(foot, font=f_foot)
    draw.text(((W - fw) / 2, 892), foot, font=f_foot, fill=(100, 116, 139, 255))

    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_pickup_pass_png(
    order_numero: str,
    factura_numero: str,
    customer_name: str,
    pickup_pin: str,
    pickup_token: str,
    total_fmt: str,
    is_pt: bool = False,
) -> bytes:
    """Renderiza el Pase Oficial de Retiro Rápido (QR de un solo uso + PIN de 4 dígitos) para Atención al Cliente."""
    W, H = 760, 980
    img = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    draw = ImageDraw.Draw(img)

    draw.rectangle((0, 0, W, 154), fill=NAVY_BG)
    draw.rectangle((0, 154, W, 166), fill=EMERALD)

    logo_path = next((p for p in _LOGO_CANDIDATES if p.exists()), None)
    if logo_path:
        try:
            logo = Image.open(logo_path).convert("RGBA")
            logo.thumbnail((220, 74), Image.Resampling.LANCZOS)
            pill_w = logo.width + 36
            pill_h = logo.height + 20
            px0 = (W - pill_w) // 2
            draw.rounded_rectangle((px0, 28, px0 + pill_w, 28 + pill_h), radius=16, fill=WHITE)
            img.paste(logo, (px0 + 18, 28 + 10), logo)
        except Exception:
            pass

    hdr_lbl = "PASSE DE RETIRADA RÁPIDA (PAGO)" if is_pt else "PASE DE RETIRO RÁPIDO · YA PAGADO"
    f_hdr, hdr_lbl = _fit_text(draw, hdr_lbl, "bold", 26, 18, W - 80)
    hw = draw.textlength(hdr_lbl, font=f_hdr)
    draw.text(((W - hw) / 2, 186), hdr_lbl, font=f_hdr, fill=EMERALD)

    qr_img = _build_qr_pil(pickup_token, target_px=430, preserve_case=True, error_level="H")
    qx = (W - qr_img.width) // 2
    qy = 236
    draw.rounded_rectangle(
        (qx - 18, qy - 18, qx + qr_img.width + 18, qy + qr_img.height + 18),
        radius=24,
        fill=(240, 253, 244, 255),
        outline=(16, 185, 129, 255),
        width=4,
    )
    img.paste(qr_img, (qx, qy))

    # Pastilla gigante de PIN de 4 dígitos
    pin_box_y = 696
    draw.rounded_rectangle((130, pin_box_y, W - 130, pin_box_y + 88), radius=20, fill=NAVY_BG)
    pin_lbl = f"PIN: {pickup_pin}"
    f_pin = _fnt("bold", 44)
    pw = draw.textlength(pin_lbl, font=f_pin)
    draw.text(((W - pw) / 2, pin_box_y + 18), pin_lbl, font=f_pin, fill=ORANGE)

    clean_name = (customer_name or "CLIENTE").strip().upper()
    f_name, clean_name = _fit_text(draw, clean_name, "bold", 24, 16, W - 80)
    nw = draw.textlength(clean_name, font=f_name)
    draw.text(((W - nw) / 2, 804), clean_name, font=f_name, fill=NAVY_BG)

    meta_line = f"{order_numero}  ·  FACTURA {factura_numero}  ·  {total_fmt}"
    f_meta, meta_line = _fit_text(draw, meta_line, "bold", 20, 14, W - 60)
    mw = draw.textlength(meta_line, font=f_meta)
    draw.text(((W - mw) / 2, 844), meta_line, font=f_meta, fill=(51, 65, 85, 255))

    foot = (
        "Retire direto no Balcão de Atendimento / Supervisão (sem fila)"
        if is_pt
        else "Retirá directo en Atención al Cliente / Supervisión (sin fila en cajas)"
    )
    f_foot, foot = _fit_text(draw, foot, "bold", 18, 14, W - 50)
    fw = draw.textlength(foot, font=f_foot)
    draw.text(((W - fw) / 2, 904), foot, font=f_foot, fill=EMERALD)

    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()
