from fastapi import APIRouter, Depends, HTTPException, Query, status, Response
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional

from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.promotions import service
from api.src.promotions.schemas import (
    PromotionCreate, PromotionUpdate, PromotionResponse,
    ValidateCartInput, CalculatePromoResponse,
    ProductDualPriceResponse, ReactivatePromoInput, RecordVendorCreditNoteInput,
    VendorClaimResponse, ApproveLossPromoInput,
    AuthorizeFlashGraceInput, AuthorizeFlashGraceResponse,
    ExpiringPromotionAlert, PromotionAnalytics360Response,
    HoraLocaAnalyticsResponse
)

router = APIRouter(
    prefix="/api/v1/promotions",
    tags=["promotions"],
)


@router.get("", response_model=list[PromotionResponse])
async def list_promotions(
    activo: Optional[bool] = Query(None),
    tipo: Optional[str] = Query(None),
    estado: Optional[str] = Query(None),
    origen_fuente: Optional[str] = Query(None),
    limit: Optional[int] = Query(None),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.list_promotions(
        db, user["company_id"], activo, tipo, estado, origen_fuente, limit, offset
    )


@router.get("/expiring-alerts")
async def get_expiring_alerts(
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Alertas preventivas de vencimiento de lotes en promoción (15, 10, 5 días y vencidos)."""
    return await service.get_expiring_promotions_alerts(db, user["company_id"])


@router.post("/authorize-flash-grace", response_model=AuthorizeFlashGraceResponse)
async def authorize_flash_grace(
    data: AuthorizeFlashGraceInput,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Autorización supervisada para excepciones de tolerancia de 60 min en promociones relámpago con registro de auditoría."""
    try:
        return await service.authorize_flash_grace_override(
            db, user["company_id"], data, user.get("sub") or user.get("id")
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/resolve-product/{product_id}", response_model=ProductDualPriceResponse)
async def resolve_product_price(
    product_id: str,
    precio: float = Query(..., description="Precio regular de lista"),
    cantidad: float = Query(1.0, description="Cantidad a consultar"),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Consulta de precio dual en tiempo real para cualquier producto."""
    return await service.resolve_product_promotions(
        db, user["company_id"], product_id, precio, cantidad
    )


@router.post("/sync-nemuha", response_model=dict)
async def trigger_nemuha_sync(
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Sincroniza todas las promociones activas e históricas de ven_promocao de Nemuha."""
    return await service.sync_nemuha_promotions(db, user["company_id"])


@router.get("/{promo_id}", response_model=PromotionResponse)
async def get_promotion(
    promo_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    result = await service.get_promotion(db, promo_id)
    if not result:
        raise HTTPException(status_code=404, detail="Promoción no encontrada")
    return result


@router.post("", response_model=PromotionResponse, status_code=status.HTTP_201_CREATED)
async def create_promotion(
    data: PromotionCreate,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    nombre_usuario = user.get("nombre") or user.get("username") or user.get("email") or "Usuario"
    return await service.create_promotion(db, user["company_id"], data, usuario_registro=nombre_usuario)


@router.put("/{promo_id}", response_model=PromotionResponse)
async def update_promotion(
    promo_id: str,
    data: PromotionUpdate,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    result = await service.update_promotion(db, promo_id, data, user["company_id"])
    if not result:
        raise HTTPException(status_code=404, detail="Promoción no encontrada")
    return result


@router.post("/{promo_id}/toggle", response_model=PromotionResponse)
async def toggle_promotion(
    promo_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    result = await service.toggle_promotion_status(db, user["company_id"], promo_id)
    if not result:
        raise HTTPException(status_code=404, detail="Promoción no encontrada")
    return result


@router.post("/{promo_id}/reactivate", response_model=PromotionResponse)
async def reactivate_promotion(
    promo_id: str,
    data: ReactivatePromoInput,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    result = await service.reactivate_promotion(db, user["company_id"], promo_id, data)
    if not result:
        raise HTTPException(status_code=404, detail="Promoción no encontrada")
    return result


@router.post("/{promo_id}/approve-loss", response_model=PromotionResponse)
async def approve_loss_promotion(
    promo_id: str,
    data: ApproveLossPromoInput,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    result = await service.approve_promotion_loss(db, user["company_id"], promo_id, user.get("sub") or user.get("id"))
    if not result:
        raise HTTPException(status_code=404, detail="Promoción no encontrada")
    return result


@router.get("/{promo_id}/sell-out-claim", response_model=VendorClaimResponse)
async def get_sell_out_claim(
    promo_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    try:
        return await service.generate_sell_out_claim(db, user["company_id"], promo_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/{promo_id}/vendor-credit-note", response_model=PromotionResponse)
async def record_vendor_credit_note(
    promo_id: str,
    data: RecordVendorCreditNoteInput,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    result = await service.record_vendor_credit_note(db, user["company_id"], promo_id, data)
    if not result:
        raise HTTPException(status_code=404, detail="Promoción no encontrada")
    return result


@router.delete("/{promo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_promotion(
    promo_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    ok = await service.delete_promotion(db, promo_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Promoción no encontrada")


@router.post("/calculate", response_model=CalculatePromoResponse)
async def calculate_promotions(
    data: ValidateCartInput,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.calculate_applicable(db, user["company_id"], data)


@router.get("/{promo_id}/usage", response_model=list[dict])
async def list_promotion_usage(
    promo_id: str,
    limit: int = Query(50, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    import uuid
    try:
        pid = uuid.UUID(promo_id)
        cid = uuid.UUID(str(user["company_id"]))
    except ValueError:
        raise HTTPException(status_code=400, detail="ID de promoción inválido")
    return await service.list_usage(db, cid, pid, limit, offset)


@router.get("/{promo_id}/analytics-360", response_model=PromotionAnalytics360Response)
async def get_promotion_analytics_360(
    promo_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Retorna visión 360° de la promoción: KPIs financieros, series de desempeño, ranking de productos y Trade Intelligence."""
    import uuid
    try:
        pid = uuid.UUID(promo_id)
        cid = uuid.UUID(str(user["company_id"]))
    except ValueError:
        raise HTTPException(status_code=400, detail="ID de promoción inválido")
    return await service.get_promotion_analytics_360(db, cid, pid)


@router.get("/{promo_id}/hora-loca-analytics", response_model=HoraLocaAnalyticsResponse)
async def get_hora_loca_analytics(
    promo_id: str,
    baseline_days: int = Query(28, ge=7, le=90),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """KPIs comparativos de Hora Loca vs misma franja horaria y días sin Hora Loca."""
    import uuid
    try:
        pid = uuid.UUID(promo_id)
        cid = uuid.UUID(str(user["company_id"]))
    except ValueError:
        raise HTTPException(status_code=400, detail="ID de promoción inválido")
    return await service.get_hora_loca_analytics(db, cid, pid, baseline_days=baseline_days)


@router.get("/{promo_id}/report-pdf")
async def get_promotion_report_pdf(
    promo_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Genera y descarga el Informe Oficial de la Promoción para Encargados de Salón y Cajas en formato PDF."""
    import uuid
    try:
        pid = uuid.UUID(promo_id)
        cid = uuid.UUID(str(user["company_id"]))
    except ValueError:
        raise HTTPException(status_code=400, detail="ID de promoción inválido")

    user_name = user.get("nombre") or user.get("email") or "Encargado de Salón"
    pdf_bytes = await service.generate_promotion_report_pdf(db, cid, pid, user_name)

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="informe_oficial_promocion_{promo_id[:8]}.pdf"'
        }
    )


@router.get("/{promo_id}/products-report-pdf")
async def get_promotion_products_report_pdf(
    promo_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Genera el PDF horizontal A4 (landscape) con el listado premium de productos participantes en la promoción."""
    import uuid
    try:
        pid = uuid.UUID(promo_id)
        cid = uuid.UUID(str(user["company_id"]))
    except ValueError:
        raise HTTPException(status_code=400, detail="ID de promoción inválido")

    user_name = user.get("nombre") or user.get("email") or "Comercial"
    pdf_bytes = await service.generate_promotion_products_report_pdf(db, cid, pid, user_name)

    nombre_safe = promo_id[:8]
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="productos_promo_{nombre_safe}.pdf"'
        }
    )


async def _resolve_promo_whatsapp_segments(db: AsyncSession, company_id, promo) -> dict:
    """Calcula audiencias quirúrgicas (+595 ES y +55 PT) y costo exacto Meta USD para una promoción."""
    import re
    from datetime import datetime, time as dt_time, timedelta
    from zoneinfo import ZoneInfo
    from sqlalchemy import select, text
    from api.src.products.models import Product

    asu = ZoneInfo("America/Asuncion")
    end_time = promo.horario_hasta or dt_time(21, 0, 0)
    end_dt_local = datetime.combine(promo.valido_hasta, end_time).replace(tzinfo=asu)
    now_local = datetime.now(asu)
    if end_dt_local <= now_local:
        end_dt_local = now_local + timedelta(hours=12)
    expiration_ms = int(end_dt_local.timestamp() * 1000)

    prod_ids = list(promo.producto_ids or [])
    prods = []
    if prod_ids:
        prods = list((await db.execute(select(Product).where(Product.id.in_(prod_ids)).limit(20))).scalars().all())

    cat_ids = list(promo.categoria_ids or [])
    if not cat_ids and prods:
        cat_ids = list({p.categoria_id for p in prods if getattr(p, "categoria_id", None)})

    # Resumen compacto de precios sin saltos de línea para variable {{2}} de Meta
    price_map = promo.precios_por_producto if isinstance(promo.precios_por_producto, dict) else {}
    snippets = []
    for p in prods[:3]:
        p_price = price_map.get(str(p.id)) or float(p.precio_venta or 0)
        p_fmt = f"₲\u00A0{round(float(p_price)):,}".replace(",", ".")
        snippets.append(f"{p.nombre} a {p_fmt}")
    extra_cnt = max(0, len(prod_ids) - 3)
    summary_es = f"{promo.nombre}: " + (" · ".join(snippets) if snippets else "precios especiales en salón")
    if extra_cnt > 0:
        summary_es += f" (+{extra_cnt} más)"
    summary_pt = summary_es.replace("precios especiales en salón", "preços especiais na loja").replace("más)", "itens)")

    def _norm_phone(raw: str | None) -> str | None:
        d = re.sub(r"\D", "", str(raw or ""))
        if d.startswith("09") and len(d) == 10:
            d = "595" + d[1:]
        elif len(d) == 9 and d.startswith("9"):
            d = "595" + d
        if len(d) < 10:
            return None
        return d

    def _pack_rows(rows) -> list[dict]:
        seen = set()
        out = []
        for r in rows:
            ph = _norm_phone(r.telefono)
            if not ph or ph in seen:
                continue
            seen.add(ph)
            out.append({
                "customer_id": str(r.id),
                "name": r.razon_social or "Cliente",
                "phone": ph,
                "lang": "pt_BR" if ph.startswith("55") else "es",
            })
        return out

    def _summarize(items: list[dict], key: str, label: str, desc: str) -> dict:
        py_cnt = sum(1 for x in items if not x["phone"].startswith("55"))
        br_cnt = sum(1 for x in items if x["phone"].startswith("55"))
        cost = round(py_cnt * 0.0740 + br_cnt * 0.0625, 2)
        return {
            "key": key,
            "label": label,
            "description": desc,
            "total": len(items),
            "py_count": py_cnt,
            "br_count": br_cnt,
            "estimated_cost_usd": cost,
            "recipients": items,
        }

    # 1. Compradores exactos de los productos de la promo
    exact_rows = []
    if prod_ids:
        q_exact = await db.execute(
            text("""
                SELECT c.id, c.razon_social, c.telefono, MAX(COALESCE(s.fecha, s.created_at)) AS last_buy
                FROM sale_items si
                JOIN sales s ON s.id = si.sale_id
                JOIN customers c ON c.id = s.customer_id
                WHERE s.company_id = :cid
                  AND si.product_id = ANY(:pids)
                  AND c.activo IS TRUE
                  AND COALESCE(c.whatsapp_valido, TRUE) IS TRUE
                  AND c.telefono IS NOT NULL AND length(trim(c.telefono)) >= 8
                GROUP BY c.id, c.razon_social, c.telefono
                ORDER BY last_buy DESC
                LIMIT 300
            """),
            {"cid": str(company_id), "pids": [str(x) for x in prod_ids]},
        )
        exact_rows = q_exact.fetchall()

    # 2. Compradores de la misma categoría (últimos 90 días)
    cat_rows = []
    if cat_ids:
        q_cat = await db.execute(
            text("""
                SELECT c.id, c.razon_social, c.telefono, COUNT(DISTINCT s.id) AS cnt
                FROM sale_items si
                JOIN products p ON p.id = si.product_id
                JOIN sales s ON s.id = si.sale_id
                JOIN customers c ON c.id = s.customer_id
                WHERE s.company_id = :cid
                  AND p.categoria_id = ANY(:cids)
                  AND COALESCE(s.fecha, s.created_at) >= (NOW() - INTERVAL '90 days')
                  AND c.activo IS TRUE
                  AND COALESCE(c.whatsapp_valido, TRUE) IS TRUE
                  AND c.telefono IS NOT NULL AND length(trim(c.telefono)) >= 8
                GROUP BY c.id, c.razon_social, c.telefono
                ORDER BY cnt DESC
                LIMIT 300
            """),
            {"cid": str(company_id), "cids": [str(x) for x in cat_ids]},
        )
        cat_rows = q_cat.fetchall()

    # 3. Socios Extra Club activos (Top 200)
    q_vip = await db.execute(
        text("""
            SELECT c.id, c.razon_social, c.telefono
            FROM customers c
            WHERE c.company_id = :cid
              AND c.activo IS TRUE
              AND COALESCE(c.whatsapp_valido, TRUE) IS TRUE
              AND c.extra_club_numero IS NOT NULL AND length(trim(c.extra_club_numero)) >= 8
              AND c.telefono IS NOT NULL AND length(trim(c.telefono)) >= 8
            ORDER BY c.updated_at DESC NULLS LAST
            LIMIT 200
        """),
        {"cid": str(company_id)},
    )
    vip_rows = q_vip.fetchall()

    is_short_exp = (promo.origen == "corto_vencimiento") or ("CORTO VENCIMIENTO" in (promo.nombre or "").upper())

    segments = [
        _summarize(
            _pack_rows(exact_rows),
            "exact_buyers",
            "Compradores exactos de estos productos",
            "Clientes que ya compraron estos mismos SKUs antes (máxima conversión y mínimo gasto).",
        ),
        _summarize(
            _pack_rows(cat_rows),
            "category_buyers",
            "Compradores habituales del sector (90 días)",
            "Clientes frecuentes de la categoría de estos productos en los últimos 90 días.",
        ),
        _summarize(
            _pack_rows(vip_rows),
            "extraclub_vip",
            "Socios Extra Club Activos (Top 200)",
            "Socios fidelizados con tarjeta Extra Club activa y WhatsApp válido.",
        ),
    ]

    return {
        "promo_id": str(promo.id),
        "promo_nombre": promo.nombre,
        "is_corto_vencimiento": is_short_exp,
        "expires_at_asuncion": end_dt_local.strftime("%d/%m/%Y %H:%M"),
        "expiration_time_ms": expiration_ms,
        "summary_es": summary_es,
        "summary_pt": summary_pt,
        "segments": segments,
    }


@router.get("/{promo_id}/whatsapp-audience")
async def get_promotion_whatsapp_audience(
    promo_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Calcula audiencia quirúrgica y costo estimado en USD para difundir una promo con Reloj Regresivo LTO."""
    import uuid
    from sqlalchemy import select
    from api.src.promotions.models import Promotion

    pid = uuid.UUID(promo_id)
    cid = uuid.UUID(str(user["company_id"]))
    promo = (await db.execute(select(Promotion).where(Promotion.id == pid, Promotion.company_id == cid))).scalar_one_or_none()
    if not promo:
        raise HTTPException(status_code=404, detail="Promoción no encontrada")

    data = await _resolve_promo_whatsapp_segments(db, cid, promo)
    for seg in data["segments"]:
        seg.pop("recipients", None)
    return data


@router.post("/{promo_id}/whatsapp-broadcast")
async def broadcast_promotion_whatsapp_lto(
    promo_id: str,
    body: dict,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Dispara la plantilla oficial 'promo_relampago_extra' con Reloj Regresivo LTO en vivo al segmento elegido."""
    import uuid
    from sqlalchemy import select
    from api.src.promotions.models import Promotion
    from api.src.tenants.models import Tenant
    from api.src.whatsapp.meta_cloud_client import meta_cloud_client
    from api.src.whatsapp import service as whatsapp_service
    from api.src.whatsapp.models import WhatsAppMessage, MessageDirection, MessageStatus

    pid = uuid.UUID(promo_id)
    cid = uuid.UUID(str(user["company_id"]))
    tenant_id = uuid.UUID(str(user["tenant_id"]))
    promo = (await db.execute(select(Promotion).where(Promotion.id == pid, Promotion.company_id == cid))).scalar_one_or_none()
    if not promo:
        raise HTTPException(status_code=404, detail="Promoción no encontrada")

    tenant = await db.get(Tenant, tenant_id)
    meta_cfg = dict((tenant.config or {}).get("meta_whatsapp") or {}) if tenant and isinstance(tenant.config, dict) else {}

    data = await _resolve_promo_whatsapp_segments(db, cid, promo)
    seg_key = str(body.get("segment") or "exact_buyers")
    max_rec = max(1, min(500, int(body.get("max_recipients") or 100)))

    chosen = next((s for s in data["segments"] if s["key"] == seg_key), None)
    if not chosen or not chosen["recipients"]:
        raise HTTPException(status_code=400, detail="El segmento seleccionado no tiene destinatarios con WhatsApp válido")

    targets = chosen["recipients"][:max_rec]
    sent = 0
    failed = 0
    first_error = None

    for rec in targets:
        first_name = (rec["name"] or "Cliente").split(",")[0].split(" ")[0].strip().title() or "Cliente"
        lang = rec["lang"]
        offer_text = data["summary_pt"] if lang == "pt_BR" else data["summary_es"]
        res = await meta_cloud_client.send_lto_template_message(
            phone=rec["phone"],
            template_name="promo_relampago_extra",
            language_code=lang,
            body_params=[first_name, offer_text[:220]],
            expiration_time_ms=data["expiration_time_ms"],
            cfg_override=meta_cfg,
        )
        if res.get("success"):
            sent += 1
            conv = await whatsapp_service.get_or_create_conversation(db, tenant_id, rec["phone"], name=rec["name"])
            db.add(
                WhatsAppMessage(
                    tenant_id=tenant_id,
                    conversation_id=conv.id,
                    direction=MessageDirection.outbound,
                    content=f"[Oferta Relámpago LTO ({lang})] {offer_text} · Vence {data['expires_at_asuncion']}",
                    message_id=res.get("message_id"),
                    status=MessageStatus.sent,
                    sender_type="bot",
                    sender_name="Difusión Promo LTO",
                )
            )
        else:
            failed += 1
            if not first_error:
                first_error = res.get("detail")

    await db.commit()
    if sent == 0 and first_error:
        raise HTTPException(
            status_code=400,
            detail=f"Meta aún no habilitó el envío de promo_relampago_extra (revisá que haya pasado de PENDING a APPROVED): {first_error}",
        )
    return {
        "sent": sent,
        "failed": failed,
        "expires_at_asuncion": data["expires_at_asuncion"],
        "first_error": first_error,
    }
