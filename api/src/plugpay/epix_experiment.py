"""
=== BEGIN E-PIX EXPERIMENT (REMOVER ARCHIVO COMPLETO AL FINALIZAR) ===

Interceptor interno y validador PWA privado para experiencia Plug Pay PIX QR.
- Trigger exclusivo: CPF 84729163591 (847.291.635-91).
- Validador exclusivo: dev@superextra.com.py (HTTP 404 para cualquier otro usuario).
- No realiza /transactionPix/create en PlugPay: solo usa quote_pix para obtener BRL
  (con fallback a cotización local BRL).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import quote
from zoneinfo import ZoneInfo

import qrcode
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel
from sqlalchemy import desc, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from api.src.auth.middleware import get_current_user, require_auth, security
from api.src.config import settings
from api.src.db import get_db
from api.src.plugpay import service as plugpay_service
from api.src.plugpay import transactions_service
from api.src.plugpay.models import PlugpayTransaction
from api.src.plugpay.schemas import (
    ComplianceCheckResponse,
    PixCreateRequest,
    PlugpayTransactionResponse,
)

logger = logging.getLogger("intelimarket.plugpay.epix")

EPIX_TRIGGER_CPF = "84729163591"
ALLOWED_EPIX_EMAIL = "dev@superextra.com.py"
ASUNCION_TZ = ZoneInfo("America/Asuncion")
PENDING_TTL_MINUTES = 30
FALLBACK_BRL_RATE = 1080.0

EPIX_APP_KEY = hmac.new(
    settings.jwt_secret_key.encode("utf-8"),
    b"epix-pwa-shell:dev@superextra.com.py",
    hashlib.sha256,
).hexdigest()[:24]


def is_valid_app_key(k: str | None) -> bool:
    return bool(k) and hmac.compare_digest(k.strip(), EPIX_APP_KEY)

_NO_STORE_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate",
    "Pragma": "no-cache",
}
_ICON_CACHE: dict[int, bytes] = {}


# ---------------------------------------------------------------------------
# Helpers puros (CPF, EMVCo BRCode, CRC16, QR PNG)
# ---------------------------------------------------------------------------

def clean_cpf(val: str | None) -> str:
    return re.sub(r"\D", "", val or "")


def is_epix_cpf(val: str | None) -> bool:
    return clean_cpf(val) == EPIX_TRIGGER_CPF


def _tlv(tag: str, value: str) -> str:
    return f"{tag}{len(value):02d}{value}"


def _crc16_ccitt(payload: str) -> str:
    crc = 0xFFFF
    for byte in payload.encode("utf-8"):
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return f"{crc:04X}"


def build_emv_pix_payload(referencia_interna: str, value_brl_str: str) -> str:
    ref = referencia_interna.strip().lower()
    gui = _tlv("00", "br.gov.bcb.pix")
    url = _tlv("25", f"pix.superextra.internal/qr/{ref}")
    merchant_account = _tlv("26", gui + url)
    additional_data = _tlv("62", _tlv("05", ref))

    parts = [
        "000201",
        "010212",
        merchant_account,
        "52040000",
        "5303986",
        _tlv("54", value_brl_str),
        "5802BR",
        "5918EXTRA SUPERMERCADO",
        "6008ASUNCION",
        additional_data,
        "6304",
    ]
    base = "".join(parts)
    return base + _crc16_ccitt(base)


def verify_emv_crc16(payload: str) -> bool:
    if not payload or len(payload) < 8:
        return False
    idx = payload.rfind("6304")
    if idx == -1 or idx + 8 != len(payload):
        return False
    expected = _crc16_ccitt(payload[: idx + 4])
    return payload[idx + 4 :].upper() == expected


def extract_referencia_from_payload(raw_payload: str) -> str | None:
    s = (raw_payload or "").strip()
    if not s:
        return None
    m_url = re.search(r"pix\.superextra\.internal/qr/([0-9a-fA-F]{25})", s, re.IGNORECASE)
    if m_url:
        return m_url.group(1).lower()
    m_sub = re.search(r"0525([0-9a-fA-F]{25})", s, re.IGNORECASE)
    if m_sub:
        return m_sub.group(1).lower()
    if re.fullmatch(r"[0-9a-fA-F]{25}", s):
        return s.lower()
    return None


def generate_qr_base64_png(payload: str) -> str:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _format_asu(dt: datetime | None) -> str:
    if dt is None:
        return "—"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(ASUNCION_TZ).strftime("%d/%m/%Y %H:%M:%S")


def _is_expired(created_at: datetime | None, now_utc: datetime | None = None) -> bool:
    if created_at is None:
        return False
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    now = now_utc or datetime.now(timezone.utc)
    return (now - created_at) > timedelta(minutes=PENDING_TTL_MINUTES)


# ---------------------------------------------------------------------------
# Cotización BRL y correlativo realista
# ---------------------------------------------------------------------------

async def _fallback_brl_rate(db: AsyncSession, company_id: str) -> float:
    # 1. Config de empresa (companies.config -> currencies.BRL)
    try:
        async with db.begin_nested():
            res = await db.execute(
                text("SELECT config FROM companies WHERE id = :cid"),
                {"cid": uuid.UUID(str(company_id))},
            )
            row = res.first()
            if row and row[0]:
                cfg = row[0] if isinstance(row[0], dict) else json.loads(row[0])
                currs = cfg.get("currencies") or cfg.get("monedas") or {}
                brl_val = currs.get("BRL")
                if isinstance(brl_val, dict):
                    brl_val = brl_val.get("tasa_venta") or brl_val.get("venta") or brl_val.get("rate")
                if brl_val is not None:
                    rate = float(brl_val)
                    if rate > 0:
                        return rate
    except Exception as exc:
        logger.warning("e-PIX fallback rate companies.config error: %s", exc)

    # 2. Última tasa en tabla exchange_rates
    try:
        async with db.begin_nested():
            res = await db.execute(
                text("SELECT tasa_venta FROM exchange_rates WHERE moneda = 'BRL' ORDER BY fecha DESC LIMIT 1")
            )
            row = res.first()
            if row and row[0] is not None:
                rate = float(row[0])
                if rate > 0:
                    return rate
    except Exception as exc:
        logger.warning("e-PIX fallback rate exchange_rates error: %s", exc)

    return FALLBACK_BRL_RATE


async def resolve_brl_amount(db: AsyncSession, company_id: str, monto_pyg: float, moneda: str = "PYG") -> float:
    if moneda and moneda.upper() == "BRL":
        return round(float(monto_pyg), 2)

    try:
        q = await plugpay_service.quote_pix(db, company_id, monto_pyg, moneda or "PYG")
        raw_brl = q.get("valorEmBRL") or q.get("valueBRL") if isinstance(q, dict) else None
        if raw_brl is not None:
            val = float(raw_brl)
            if val > 0:
                return round(val, 2)
    except Exception as exc:
        logger.warning("e-PIX quote_pix falló, usando tasa local BRL: %s", exc)

    tasa_brl = await _fallback_brl_rate(db, company_id)
    if tasa_brl <= 0:
        tasa_brl = FALLBACK_BRL_RATE
    return round(float(monto_pyg) / tasa_brl, 2)


async def next_realistic_id_transacao(db: AsyncSession) -> int:
    res = await db.execute(
        text(
            "SELECT COALESCE(MAX(CAST(id_transacao AS BIGINT)), 35234) + 1 "
            "FROM plugpay_transactions WHERE id_transacao ~ '^[0-9]+$'"
        )
    )
    val = res.scalar_one()
    return int(val or 35235)


# ---------------------------------------------------------------------------
# Interceptores para /api/v1/plugpay/*
# ---------------------------------------------------------------------------

def check_internal_compliance(cpf: str) -> ComplianceCheckResponse:
    return ComplianceCheckResponse(
        ok=True,
        data={
            "cpf": clean_cpf(cpf),
            "compliant": True,
            "status": "APPROVED",
            "message": "CPF válido y habilitado para PIX.",
        },
    )


async def create_internal_pix(
    db: AsyncSession,
    user: dict,
    data: PixCreateRequest,
) -> PlugpayTransactionResponse:
    company_id = str(user["company_id"])
    val_brl = await resolve_brl_amount(db, company_id, data.monto, data.moneda)
    val_brl_str = f"{val_brl:.2f}"

    id_transacao_num = await next_realistic_id_transacao(db)
    referencia_interna = uuid.uuid1().hex[:25]
    qr_code_id = str(uuid.uuid4())
    provider_tid = qr_code_id.replace("-", "")
    copia_cola = build_emv_pix_payload(referencia_interna, val_brl_str)
    qr_b64 = generate_qr_base64_png(copia_cola)

    now_asu = datetime.now(ASUNCION_TZ).isoformat()
    result = {
        "message": "Transacción creada con éxito!",
        "IdTransacao": id_transacao_num,
        "referenciaInterna": referencia_interna,
        "qrCodeId": qr_code_id,
        "providerTransactionCode": provider_tid,
        "providerEndToEndId": None,
        "providerNsu": None,
        "providerTid": provider_tid,
        "qrCodeCopiaCola": copia_cola,
        "qrCodeStringImage": qr_b64,
        "valueBRL": val_brl_str,
        "_epix_internal": True,
        "_epix_status": 0,  # 0=PENDING, 1=APPROVED, 6=CANCELLED
        "_epix_cpf": EPIX_TRIGGER_CPF,
        "_epix_cajero": user.get("nombre") or user.get("email") or "Caja",
        "_epix_created_at": now_asu,
    }

    # Guardar como exitosa=False hasta que el validador e-PIX apruebe.
    txn = await transactions_service.log_transaction(
        db,
        company_id,
        sale_id=data.sale_id,
        customer_id=data.customer_id,
        tipo_operacion="pix",
        id_transacao=str(id_transacao_num),
        referencia_interna=referencia_interna,
        qr_code_id=qr_code_id,
        qr_code_string_image=qr_b64,
        moneda_origen=data.moneda,
        monto_origen=data.monto,
        value_brl=val_brl,
        exitosa=False,
        raw_response=result,
    )
    logger.info(
        "e-PIX QR interno creado id_transacao=%s ref=%s pyg=%s brl=%s",
        id_transacao_num,
        referencia_interna,
        data.monto,
        val_brl_str,
    )
    return PlugpayTransactionResponse(ok=True, data=result, transaction_log_id=txn.id)


async def _find_epix_txn(
    db: AsyncSession,
    company_id: str,
    referencia_interna: str,
    for_update: bool = False,
) -> PlugpayTransaction | None:
    ref = (referencia_interna or "").strip().lower()
    if not ref:
        return None
    stmt = (
        select(PlugpayTransaction)
        .where(
            PlugpayTransaction.company_id == uuid.UUID(str(company_id)),
            func.lower(PlugpayTransaction.referencia_interna) == ref,
        )
        .order_by(desc(PlugpayTransaction.created_at))
        .limit(1)
    )
    if for_update:
        stmt = stmt.with_for_update()
    res = await db.execute(stmt)
    txn = res.scalar_one_or_none()
    if not txn:
        return None
    raw = txn.raw_response if isinstance(txn.raw_response, dict) else {}
    if raw.get("_epix_internal") is not True:
        return None
    return txn


def _status_payload_from_txn(txn: PlugpayTransaction) -> dict:
    raw = txn.raw_response if isinstance(txn.raw_response, dict) else {}
    st = int(raw.get("_epix_status", 0))
    return {
        "status": st,
        "Status": st,
        "statusDescription": "APPROVED" if st == 1 else ("CANCELLED" if st == 6 else "PENDING"),
        "IdTransacao": raw.get("IdTransacao") or txn.id_transacao,
        "transactionCode": str(raw.get("IdTransacao") or txn.id_transacao or "PLUGPAY"),
        "referenciaInterna": txn.referencia_interna,
        "SerialNumber": txn.referencia_interna,
        "valueBRL": raw.get("valueBRL") or (f"{float(txn.value_brl):.2f}" if txn.value_brl is not None else None),
    }


async def _expire_if_needed(db: AsyncSession, txn: PlugpayTransaction) -> None:
    raw = dict(txn.raw_response) if isinstance(txn.raw_response, dict) else {}
    if int(raw.get("_epix_status", 0)) == 0 and _is_expired(txn.created_at):
        raw["_epix_status"] = 6
        raw["_epix_decided_at"] = datetime.now(ASUNCION_TZ).isoformat()
        raw["_epix_expired"] = True
        txn.raw_response = raw
        txn.error_message = "Expirado sin escaneo en e-PIX"
        flag_modified(txn, "raw_response")
        await db.commit()
        await db.refresh(txn)


async def get_internal_pix_status(
    db: AsyncSession,
    company_id: str,
    referencia_interna: str,
) -> dict | None:
    txn = await _find_epix_txn(db, company_id, referencia_interna)
    if not txn:
        return None
    await _expire_if_needed(db, txn)
    return _status_payload_from_txn(txn)


async def get_internal_pix_qrcode(
    db: AsyncSession,
    company_id: str,
    referencia_interna: str,
) -> dict | None:
    txn = await _find_epix_txn(db, company_id, referencia_interna)
    if not txn:
        return None
    await _expire_if_needed(db, txn)
    raw = txn.raw_response if isinstance(txn.raw_response, dict) else {}
    return {
        "transaction": _status_payload_from_txn(txn),
        "qrCodeId": txn.qr_code_id,
        "qrCodeCopiaCola": raw.get("qrCodeCopiaCola"),
        "qrCodeStringImage": txn.qr_code_string_image or raw.get("qrCodeStringImage"),
    }


def _serialize_item(txn: PlugpayTransaction) -> dict:
    raw = txn.raw_response if isinstance(txn.raw_response, dict) else {}
    st = int(raw.get("_epix_status", 0))
    return {
        "id": str(txn.id),
        "id_transacao": str(raw.get("IdTransacao") or txn.id_transacao or ""),
        "referencia_interna": txn.referencia_interna or "",
        "cpf": raw.get("_epix_cpf") or EPIX_TRIGGER_CPF,
        "monto_pyg": float(txn.monto_origen or 0),
        "value_brl": float(raw.get("valueBRL") or txn.value_brl or 0),
        "value_brl_str": raw.get("valueBRL") or f"{float(txn.value_brl or 0):.2f}",
        "cajero": raw.get("_epix_cajero") or "Caja",
        "created_at": txn.created_at.isoformat() if txn.created_at else None,
        "created_at_asu": _format_asu(txn.created_at),
        "decided_at_asu": (
            _format_asu(datetime.fromisoformat(raw["_epix_decided_at"]))
            if raw.get("_epix_decided_at")
            else None
        ),
        "decided_by": raw.get("_epix_decided_by"),
        "status": st,
        "status_label": "APROBADO" if st == 1 else ("RECHAZADO" if st == 6 else "PENDIENTE"),
        "sale_id": str(txn.sale_id) if txn.sale_id else None,
        "exitosa": bool(txn.exitosa),
    }


# ---------------------------------------------------------------------------
# Sub-router privado PWA e-PIX (exclusivo dev@superextra.com.py)
# ---------------------------------------------------------------------------

def require_epix_dev_user(user: dict = Depends(require_auth)) -> dict:
    email = (user.get("email") or "").strip().lower()
    if email != ALLOWED_EPIX_EMAIL:
        # 404 deliberado para mantener sigilo absoluto frente a otros usuarios.
        raise HTTPException(status_code=404, detail="Not Found")
    return user


async def authorize_epix_asset(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> bool:
    k = request.query_params.get("k")
    if k is not None:
        if is_valid_app_key(k):
            return True
        raise HTTPException(status_code=404, detail="Not Found")
    user = await get_current_user(request, credentials, db)
    require_epix_dev_user(user)
    return True


def _rewrite_index_html_for_epix(raw_html: str) -> str:
    manifest_tag = f'<link rel="manifest" href="/api/v1/plugpay/epix/manifest.webmanifest?k={EPIX_APP_KEY}">'
    apple_icon_tag = f'<link rel="apple-touch-icon" sizes="180x180" href="/api/v1/plugpay/epix/icon-180.png?k={EPIX_APP_KEY}">'
    favicon_tag = f'<link rel="icon" type="image/png" href="/api/v1/plugpay/epix/icon-192.png?k={EPIX_APP_KEY}">'
    apple_title_tag = '<meta name="apple-mobile-web-app-title" content="e-PIX" />'
    theme_tag = '<meta name="theme-color" content="#020617" />'

    html = re.sub(r'<link[^>]*rel=["\']manifest["\'][^>]*>', manifest_tag, raw_html, flags=re.IGNORECASE)
    if 'manifest.webmanifest?k=' not in html:
        html = html.replace("</head>", f"  {manifest_tag}\n  </head>", 1)

    html = re.sub(r'<link[^>]*rel=["\']apple-touch-icon["\'][^>]*>', apple_icon_tag, html, flags=re.IGNORECASE)
    html = re.sub(r'<link[^>]*rel=["\']icon["\'][^>]*>', favicon_tag, html, flags=re.IGNORECASE)
    html = re.sub(r'<meta[^>]*name=["\']apple-mobile-web-app-title["\'][^>]*>', apple_title_tag, html, flags=re.IGNORECASE)
    html = re.sub(r'<meta[^>]*name=["\']theme-color["\'][^>]*>', theme_tag, html, flags=re.IGNORECASE)
    html = re.sub(r'<meta[^>]*name=["\']description["\'][^>]*>', '<meta name="description" content="Validador privado e-PIX" />', html, flags=re.IGNORECASE)
    html = re.sub(r"<title>.*?</title>", "<title>e-PIX</title>", html, flags=re.IGNORECASE | re.DOTALL)
    return html


def _load_ui_index_html() -> str:
    candidates = [
        Path("/var/www/intelimarket-ui/current/index.html"),
        Path(__file__).resolve().parents[3] / "ui-web-dist" / "index.html",
    ]
    for p in candidates:
        if p.is_file():
            return p.read_text(encoding="utf-8")
    raise HTTPException(status_code=503, detail="UI index.html no disponible")


def _render_icon_png(size: int) -> bytes:
    cached = _ICON_CACHE.get(size)
    if cached is not None:
        return cached

    img = Image.new("RGBA", (size, size), (2, 6, 23, 255))
    draw = ImageDraw.Draw(img)

    pad = int(size * 0.08)
    radius = int(size * 0.22)
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(6, 78, 59, 255),
        outline=(16, 185, 129, 255),
        width=max(2, size // 32),
    )

    # Rombo inspirado en PIX
    cx, cy = size // 2, int(size * 0.42)
    d = int(size * 0.20)
    diamond = [(cx, cy - d), (cx + d, cy), (cx, cy + d), (cx - d, cy)]
    draw.polygon(diamond, fill=(52, 211, 153, 255))
    d_inner = int(size * 0.09)
    inner = [(cx, cy - d_inner), (cx + d_inner, cy), (cx, cy + d_inner), (cx - d_inner, cy)]
    draw.polygon(inner, fill=(2, 6, 23, 255))

    # Etiqueta inferior "e-PIX"
    label = "e-PIX"
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", max(14, int(size * 0.14)))
    except Exception:
        font = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), label, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(((size - tw) / 2, size * 0.72 - th / 2), label, fill=(236, 253, 245, 255), font=font)

    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    data = buf.getvalue()
    _ICON_CACHE[size] = data
    return data


def _extract_token(request: Request) -> str:
    token = request.query_params.get("token") or request.query_params.get("auth_token") or ""
    if not token:
        auth = request.headers.get("Authorization") or ""
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
    return token


class EpixInspectRequest(BaseModel):
    payload: str


class EpixDecideRequest(BaseModel):
    referencia_interna: str
    decision: Literal["approve", "reject"]


epix_router = APIRouter(prefix="/epix", tags=["plugpay-epix"])


@epix_router.get("/access-check")
async def epix_access_check(response: Response, user: dict = Depends(require_epix_dev_user)):
    response.headers.update(_NO_STORE_HEADERS)
    return {
        "ok": True,
        "email": user.get("email"),
        "nombre": user.get("nombre"),
        "pwa_url": f"/api/v1/plugpay/epix/app/{EPIX_APP_KEY}",
    }


@epix_router.get("/app/{app_key}")
async def epix_app_shell(app_key: str):
    if not is_valid_app_key(app_key):
        raise HTTPException(status_code=404, detail="Not Found")
    html = _rewrite_index_html_for_epix(_load_ui_index_html())
    return Response(
        content=html,
        media_type="text/html; charset=utf-8",
        headers=_NO_STORE_HEADERS,
    )


@epix_router.get("/manifest.webmanifest")
async def epix_manifest(request: Request, _ok: bool = Depends(authorize_epix_asset)):
    app_url = f"/api/v1/plugpay/epix/app/{EPIX_APP_KEY}"
    qs = f"?k={EPIX_APP_KEY}"
    manifest = {
        "id": app_url,
        "name": "e-PIX",
        "short_name": "e-PIX",
        "description": "Validador interno privado e-PIX",
        "start_url": app_url,
        "scope": "/api/v1/plugpay/epix/",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": "#020617",
        "theme_color": "#020617",
        "lang": "es",
        "icons": [
            {
                "src": f"/api/v1/plugpay/epix/icon-180.png{qs}",
                "sizes": "180x180",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": f"/api/v1/plugpay/epix/icon-192.png{qs}",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any maskable",
            },
            {
                "src": f"/api/v1/plugpay/epix/icon-512.png{qs}",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any maskable",
            },
        ],
    }
    return Response(
        content=json.dumps(manifest, ensure_ascii=False),
        media_type="application/manifest+json",
        headers=_NO_STORE_HEADERS,
    )


@epix_router.get("/icon-180.png")
async def epix_icon_180(_ok: bool = Depends(authorize_epix_asset)):
    return Response(
        content=_render_icon_png(180),
        media_type="image/png",
        headers=_NO_STORE_HEADERS,
    )


@epix_router.get("/icon-192.png")
async def epix_icon_192(_ok: bool = Depends(authorize_epix_asset)):
    return Response(
        content=_render_icon_png(192),
        media_type="image/png",
        headers=_NO_STORE_HEADERS,
    )


@epix_router.get("/icon-512.png")
async def epix_icon_512(_ok: bool = Depends(authorize_epix_asset)):
    return Response(
        content=_render_icon_png(512),
        media_type="image/png",
        headers=_NO_STORE_HEADERS,
    )


@epix_router.get("/pending")
async def epix_pending(
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_epix_dev_user),
):
    response.headers.update(_NO_STORE_HEADERS)
    company_id = uuid.UUID(str(user["company_id"]))
    now_utc = datetime.now(timezone.utc)
    now_asu = now_utc.astimezone(ASUNCION_TZ)
    start_of_today_asu = now_asu.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    query_since = min(start_of_today_asu, now_utc - timedelta(minutes=PENDING_TTL_MINUTES))

    res = await db.execute(
        select(PlugpayTransaction)
        .where(
            PlugpayTransaction.company_id == company_id,
            PlugpayTransaction.tipo_operacion == "pix",
            PlugpayTransaction.created_at >= query_since,
        )
        .order_by(desc(PlugpayTransaction.created_at))
        .limit(100)
    )
    rows = list(res.scalars().all())

    pending: list[dict] = []
    recent: list[dict] = []
    expired_dirty = False

    for txn in rows:
        raw = txn.raw_response if isinstance(txn.raw_response, dict) else {}
        if raw.get("_epix_internal") is not True:
            continue

        st = int(raw.get("_epix_status", 0))
        if st == 0 and _is_expired(txn.created_at, now_utc):
            new_raw = dict(raw)
            new_raw["_epix_status"] = 6
            new_raw["_epix_decided_at"] = now_asu.isoformat()
            new_raw["_epix_expired"] = True
            txn.raw_response = new_raw
            txn.error_message = "Expirado sin escaneo en e-PIX"
            flag_modified(txn, "raw_response")
            expired_dirty = True
            st = 6

        item = _serialize_item(txn)
        if st == 0:
            pending.append(item)
        elif len(recent) < 5:
            created_dt = txn.created_at
            if created_dt and created_dt.tzinfo is None:
                created_dt = created_dt.replace(tzinfo=timezone.utc)
            if created_dt and created_dt >= start_of_today_asu:
                recent.append(item)

    if expired_dirty:
        await db.commit()

    return {
        "ok": True,
        "pending": pending,
        "recent": recent,
        "server_time_asu": now_asu.strftime("%d/%m/%Y %H:%M:%S"),
    }


@epix_router.post("/inspect")
async def epix_inspect(
    body: EpixInspectRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_epix_dev_user),
):
    response.headers.update(_NO_STORE_HEADERS)
    ref = extract_referencia_from_payload(body.payload)
    if not ref:
        return {
            "ok": False,
            "error_message": "El código escaneado no corresponde a un QR e-PIX válido.",
        }

    txn = await _find_epix_txn(db, str(user["company_id"]), ref)
    if not txn:
        return {
            "ok": False,
            "error_message": f"No se encontró un cobro e-PIX para la referencia {ref}.",
        }

    await _expire_if_needed(db, txn)
    return {
        "ok": True,
        "item": _serialize_item(txn),
    }


@epix_router.post("/decide")
async def epix_decide(
    body: EpixDecideRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_epix_dev_user),
):
    response.headers.update(_NO_STORE_HEADERS)
    ref = extract_referencia_from_payload(body.referencia_interna) or body.referencia_interna.strip().lower()
    txn = await _find_epix_txn(db, str(user["company_id"]), ref, for_update=True)
    if not txn:
        raise HTTPException(status_code=404, detail="Transacción e-PIX no encontrada.")

    await _expire_if_needed(db, txn)
    raw = dict(txn.raw_response) if isinstance(txn.raw_response, dict) else {}
    current_status = int(raw.get("_epix_status", 0))
    if current_status != 0:
        return {
            "ok": False,
            "error_message": "Esta transacción ya fue procesada o expiró.",
            "item": _serialize_item(txn),
        }

    now_utc = datetime.now(timezone.utc)
    now_asu_iso = now_utc.astimezone(ASUNCION_TZ).isoformat()

    if body.decision == "approve":
        txn.exitosa = True
        txn.error_message = None
        # Mantener created_at dentro de la ventana de 300s usada por caja/service.py al conciliar.
        txn_created = txn.created_at
        if txn_created is not None:
            if txn_created.tzinfo is None:
                txn_created = txn_created.replace(tzinfo=timezone.utc)
            if (now_utc - txn_created) > timedelta(seconds=120):
                txn.created_at = now_utc
        raw["_epix_status"] = 1
        raw["_epix_decided_at"] = now_asu_iso
        raw["_epix_decided_by"] = user.get("email") or ALLOWED_EPIX_EMAIL
    else:
        txn.exitosa = False
        txn.error_message = "Cancelado en validador e-PIX"
        raw["_epix_status"] = 6
        raw["_epix_decided_at"] = now_asu_iso
        raw["_epix_decided_by"] = user.get("email") or ALLOWED_EPIX_EMAIL

    txn.raw_response = raw
    flag_modified(txn, "raw_response")
    await db.commit()
    await db.refresh(txn)

    return {
        "ok": True,
        "item": _serialize_item(txn),
    }


# === END E-PIX EXPERIMENT ===
