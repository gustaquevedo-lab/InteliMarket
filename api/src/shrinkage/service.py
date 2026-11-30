"""Shrinkage service — Real-time Loss Prevention, FEFO & Write-off Book connected to DB."""

from datetime import datetime, date, timedelta, timezone
from typing import Optional
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select, func as sa_func, desc, or_, and_
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.auth.models import User
from api.src.inventory.models import (
    InventoryAdjustment,
    InventoryAdjustmentItem,
    InventoryMovement,
    Stock,
    StockAdjustmentAuditLog,
    StockLot,
    Warehouse,
)
from api.src.inventory.service import record_quick_merma
from api.src.products.models import Product, ProductCategory
from api.src.sales.models import Sale
from api.src.shrinkage.models import ShrinkageAlert, ShrinkageRecommendation
from api.src.shrinkage.schemas import RegisterShrinkageRequest

ASUNCION_TZ = ZoneInfo("America/Asuncion")

MOTIVO_LABELS = {
    "caducidad_vencimiento": "Caducidad / Vencimiento de Lote",
    "rotura_manipulacion": "Rotura / Daño de Manipulación",
    "deshidratacion_frio": "Deshidratación / Pérdida en Frío",
    "perdida_desconocida": "Diferencia Física / Pérdida Desconocida",
}


def _to_uuid(val: str | UUID) -> UUID:
    return UUID(val) if isinstance(val, str) else val


def _parse_date_range_asuncion(fecha_desde: str, fecha_hasta: str) -> tuple[datetime, datetime]:
    d_start = date.fromisoformat(fecha_desde[:10])
    d_end = date.fromisoformat(fecha_hasta[:10])
    start_dt = datetime(d_start.year, d_start.month, d_start.day, 0, 0, 0, tzinfo=ASUNCION_TZ)
    end_dt = datetime(d_end.year, d_end.month, d_end.day, 23, 59, 59, 999999, tzinfo=ASUNCION_TZ)
    return start_dt, end_dt


def _classify_motivo(raw_motivo: Optional[str]) -> str:
    m = (raw_motivo or "").lower()
    if "caducidad" in m or "vencimiento" in m or "vencid" in m:
        return "caducidad_vencimiento"
    if "rotura" in m or "manipulacion" in m or "daño" in m or "roto" in m:
        return "rotura_manipulacion"
    if "deshidratacion" in m or "frio" in m or "frío" in m or "temperatura" in m:
        return "deshidratacion_frio"
    return "perdida_desconocida"


# ── Registro Real de Merma ───────────────────────────────────────────────────────

async def register_shrinkage(
    db: AsyncSession,
    company_id: str,
    payload: RegisterShrinkageRequest,
    user_id: Optional[UUID] = None,
    user_nombre: Optional[str] = None,
) -> dict:
    c_uuid = _to_uuid(payload.company_id or company_id)
    obs_parts = []
    if payload.sector and payload.sector.strip():
        obs_parts.append(f"Sector: {payload.sector.strip()}")
    if payload.observaciones and payload.observaciones.strip():
        obs_parts.append(payload.observaciones.strip())
    full_obs = " | ".join(obs_parts)

    result = await record_quick_merma(
        db=db,
        company_id=str(c_uuid),
        warehouse_id=payload.warehouse_id,
        product_id=payload.product_id,
        cantidad=float(payload.cantidad),
        motivo=payload.motivo,
        observaciones=full_obs,
        user_id=user_id,
        lot_id=payload.lot_id,
    )

    adj_id = UUID(result["id"])
    db.add(
        StockAdjustmentAuditLog(
            adjustment_id=adj_id,
            accion="ejecutado",
            user_id=user_id or c_uuid,
            user_nombre=user_nombre or "Sistema",
            rol_firmante="sistema",
            comentario=f"Merma registrada ({payload.motivo}): {full_obs or 'Sin observaciones'}",
            metadata_extra={
                "motivo": payload.motivo,
                "sector": payload.sector,
                "cantidad": float(payload.cantidad),
                "lot_id": payload.lot_id,
            },
        )
    )
    await db.flush()

    now_local = datetime.now(ASUNCION_TZ)
    return {
        **result,
        "stock_restante": float(result["stock_restante"]),
        "motivo": payload.motivo,
        "sector": payload.sector or "",
        "fecha": now_local.strftime("%d/%m/%Y %H:%M"),
    }


# ── Libro de Bajas Fiscal (Registros reales) ─────────────────────────────────────

async def list_records(
    db: AsyncSession,
    company_id: str,
    fecha_desde: str,
    fecha_hasta: str,
    category: Optional[str] = None,
) -> list[dict]:
    c_uuid = _to_uuid(company_id)
    start_dt, end_dt = _parse_date_range_asuncion(fecha_desde, fecha_hasta)

    stmt = (
        select(
            InventoryAdjustment.id,
            InventoryAdjustment.codigo,
            InventoryAdjustment.motivo,
            InventoryAdjustment.observaciones,
            InventoryAdjustment.estado,
            InventoryAdjustment.created_at,
            Warehouse.nombre.label("deposito"),
            User.nombre.label("responsable"),
            Product.id.label("product_id"),
            Product.nombre.label("product_nombre"),
            Product.sku.label("sku"),
            ProductCategory.nombre.label("categoria"),
            InventoryAdjustmentItem.diferencia,
            InventoryAdjustmentItem.costo_unitario,
        )
        .join(InventoryAdjustmentItem, InventoryAdjustmentItem.adjustment_id == InventoryAdjustment.id)
        .join(Product, Product.id == InventoryAdjustmentItem.product_id)
        .outerjoin(ProductCategory, ProductCategory.id == Product.categoria_id)
        .outerjoin(Warehouse, Warehouse.id == InventoryAdjustment.warehouse_id)
        .outerjoin(User, User.id == InventoryAdjustment.user_id)
        .where(
            InventoryAdjustment.company_id == c_uuid,
            or_(
                InventoryAdjustment.codigo.like("MRM-%"),
                InventoryAdjustment.motivo.ilike("Merma%"),
            ),
            InventoryAdjustment.created_at >= start_dt,
            InventoryAdjustment.created_at <= end_dt,
        )
        .order_by(desc(InventoryAdjustment.created_at))
        .limit(200)
    )

    if category:
        stmt = stmt.where(ProductCategory.nombre == category)

    rows = (await db.execute(stmt)).all()
    records = []
    for r in rows:
        cant = abs(float(r.diferencia or 0))
        costo = float(r.costo_unitario or 0)
        created_local = r.created_at.astimezone(ASUNCION_TZ) if r.created_at else datetime.now(ASUNCION_TZ)
        motivo_key = _classify_motivo(r.motivo)
        records.append({
            "id": str(r.id),
            "numero_acta": r.codigo,
            "fecha": created_local.strftime("%d/%m/%Y %H:%M"),
            "fecha_iso": created_local.date().isoformat(),
            "deposito": r.deposito or "Depósito Central",
            "responsable": r.responsable or "Sistema",
            "product_id": str(r.product_id),
            "product_nombre": r.product_nombre,
            "sku": r.sku or "",
            "categoria": r.categoria or "General",
            "motivo": motivo_key,
            "motivo_label": MOTIVO_LABELS.get(motivo_key, motivo_key),
            "observaciones": r.observaciones or "",
            "cantidad": cant,
            "costo_unitario": costo,
            "costo_total": round(cant * costo, 0),
            "estado": (r.estado or "aprobado").capitalize(),
        })
    return records


# ── Dashboard & KPIs Reales ──────────────────────────────────────────────────────

async def get_dashboard(db: AsyncSession, company_id: str, fecha_desde: str, fecha_hasta: str) -> dict:
    c_uuid = _to_uuid(company_id)
    start_dt, end_dt = _parse_date_range_asuncion(fecha_desde, fecha_hasta)

    # 1. Ventas reales del período (excluyendo anuladas)
    ventas_res = await db.execute(
        select(sa_func.coalesce(sa_func.sum(Sale.total), 0)).where(
            Sale.company_id == c_uuid,
            Sale.estado != "anulada",
            Sale.fecha >= start_dt,
            Sale.fecha <= end_dt,
        )
    )
    total_ventas = float(ventas_res.scalar() or 0)

    # 2. Valor real del inventario actual a costo
    inv_res = await db.execute(
        select(
            sa_func.coalesce(
                sa_func.sum(
                    Stock.cantidad
                    * sa_func.coalesce(Product.costo_promedio, Product.ultimo_costo, Stock.costo_unitario, 0)
                ),
                0,
            )
        )
        .select_from(Stock)
        .join(Warehouse, Warehouse.id == Stock.warehouse_id)
        .join(Product, Product.id == Stock.product_id)
        .where(Warehouse.company_id == c_uuid, Stock.cantidad > 0)
    )
    total_inv = float(inv_res.scalar() or 0)

    # 3. Mermas reales registradas en Kardex (InventoryMovement tipo='merma') en el período
    mov_rows = (
        await db.execute(
            select(
                InventoryMovement.cantidad,
                InventoryMovement.costo_unitario,
                InventoryMovement.motivo,
                ProductCategory.nombre.label("categoria"),
            )
            .join(Product, Product.id == InventoryMovement.product_id)
            .outerjoin(ProductCategory, ProductCategory.id == Product.categoria_id)
            .where(
                InventoryMovement.company_id == c_uuid,
                InventoryMovement.tipo == "merma",
                InventoryMovement.created_at >= start_dt,
                InventoryMovement.created_at <= end_dt,
            )
        )
    ).all()

    by_motivo = {
        "caducidad_vencimiento": 0.0,
        "rotura_manipulacion": 0.0,
        "deshidratacion_frio": 0.0,
        "perdida_desconocida": 0.0,
    }
    by_cat: dict[str, dict] = {}
    merma_total = 0.0

    for m in mov_rows:
        monto = round(abs(float(m.cantidad or 0)) * float(m.costo_unitario or 0), 0)
        merma_total += monto
        key = _classify_motivo(m.motivo)
        by_motivo[key] += monto

        cat_name = m.categoria or "General"
        if cat_name not in by_cat:
            by_cat[cat_name] = {"monto": 0.0, "bajas": 0}
        by_cat[cat_name]["monto"] += monto
        by_cat[cat_name]["bajas"] += 1

    merma_pct = round((merma_total / total_ventas) * 100, 2) if total_ventas > 0 else 0.0

    descomposicion = {}
    top_cause_key = "caducidad_vencimiento"
    top_cause_monto = -1.0
    for key, monto in by_motivo.items():
        pct = round((monto / merma_total) * 100, 1) if merma_total > 0 else 0.0
        descomposicion[key] = {"monto": round(monto, 0), "pct": pct}
        if monto > top_cause_monto:
            top_cause_monto = monto
            top_cause_key = key

    causa_principal = MOTIVO_LABELS[top_cause_key] if merma_total > 0 else "Sin registros"
    causa_principal_pct = descomposicion[top_cause_key]["pct"] if merma_total > 0 else 0.0

    # 4. Ahorro real por recomendaciones aplicadas
    savings_res = await db.execute(
        select(sa_func.coalesce(sa_func.sum(ShrinkageRecommendation.potential_savings), 0)).where(
            ShrinkageRecommendation.company_id == c_uuid,
            ShrinkageRecommendation.is_applied == True,
        )
    )
    ahorro_prevencion = round(float(savings_res.scalar() or 0), 0)

    # 5. Categorías con mayor merma real
    categories_data = []
    denom = total_ventas if total_ventas > 0 else (total_inv if total_inv > 0 else 0)
    for cat_name, stats in sorted(by_cat.items(), key=lambda x: x[1]["monto"], reverse=True)[:8]:
        tasa = round((stats["monto"] / denom) * 100, 2) if denom > 0 else 0.0
        categories_data.append({
            "category": cat_name,
            "tasa_merma_pct": tasa,
            "monto_merma_gs": round(stats["monto"], 0),
            "cantidad_bajas": stats["bajas"],
            "nivel": "critico" if tasa > 3.0 else ("alto" if tasa > 2.0 else "normal"),
        })

    return {
        "periodo": {"desde": fecha_desde, "hasta": fecha_hasta},
        "kpis": {
            "merma_total_gs": round(merma_total, 0),
            "merma_tasa_pct": merma_pct,
            "tasa_meta_pct": 2.0,
            "total_ventas_gs": round(total_ventas, 0),
            "total_inventario_costo_gs": round(total_inv, 0),
            "ahorro_prevencion_gs": ahorro_prevencion,
            "causa_principal": causa_principal,
            "causa_principal_pct": causa_principal_pct,
            "total_bajas": len(mov_rows),
        },
        "descomposicion": descomposicion,
        "categorias_criticas": categories_data,
    }


# ── Alertas FEFO Reales & Resolución ─────────────────────────────────────────────

async def list_alerts(
    db: AsyncSession,
    company_id: str,
    status: Optional[str] = None,
    is_resolved: Optional[bool] = None,
) -> list[dict]:
    c_uuid = _to_uuid(company_id)
    want_resolved = is_resolved if is_resolved is not None else (status == "resolved")

    # Alertas persistidas en sm_shrinkage_alerts (incluyendo resoluciones de lotes)
    db_alerts = (
        await db.execute(
            select(ShrinkageAlert)
            .where(ShrinkageAlert.company_id == c_uuid)
            .order_by(desc(ShrinkageAlert.created_at))
        )
    ).scalars().all()

    resolved_lot_ids = {
        a.detected_pattern
        for a in db_alerts
        if a.metric_name == "stock_lot_expiry" and a.is_resolved and a.detected_pattern
    }

    alerts: list[dict] = []

    # 1. Lotes reales próximos a vencer (<= 7 días) o ya vencidos con stock disponible
    now_local = datetime.now(ASUNCION_TZ)
    cutoff = now_local + timedelta(days=7)

    lot_rows = (
        await db.execute(
            select(
                StockLot.id,
                StockLot.warehouse_id,
                StockLot.product_id,
                StockLot.referencia,
                StockLot.cantidad_disponible,
                StockLot.costo_unitario,
                StockLot.fecha_vencimiento,
                Product.nombre.label("product_nombre"),
                Product.sku.label("sku"),
            )
            .join(Product, Product.id == StockLot.product_id)
            .where(
                StockLot.company_id == c_uuid,
                StockLot.cantidad_disponible > 0,
                StockLot.fecha_vencimiento.is_not(None),
                StockLot.fecha_vencimiento <= cutoff,
            )
            .order_by(StockLot.fecha_vencimiento.asc())
            .limit(50)
        )
    ).all()

    for lot in lot_rows:
        lot_id_str = str(lot.id)
        lot_is_resolved = lot_id_str in resolved_lot_ids
        if lot_is_resolved != want_resolved:
            continue

        vto_local = lot.fecha_vencimiento.astimezone(ASUNCION_TZ)
        days = (vto_local.date() - now_local.date()).days
        stock_disp = float(lot.cantidad_disponible or 0)
        costo = float(lot.costo_unitario or 0)
        urgencia = "critica" if days <= 0 else ("alta" if days <= 3 else "media")
        accion = (
            "Dar de Baja (Vencido)"
            if days <= 0
            else ("Liquidar -30%" if days <= 3 else "Oferta / Rotación FEFO")
        )
        alerts.append({
            "id": lot_id_str,
            "source": "stock_lot",
            "lot_id": lot_id_str,
            "warehouse_id": str(lot.warehouse_id),
            "product_id": str(lot.product_id),
            "product_nombre": lot.product_nombre,
            "sku": lot.sku or "",
            "lote": lot.referencia or f"L-{vto_local.strftime('%y%m%d')}",
            "fecha_vencimiento": vto_local.strftime("%d/%m/%Y"),
            "dias_restantes": days,
            "stock_gondola": stock_disp,
            "costo_unitario": costo,
            "valor_riesgo_gs": round(stock_disp * costo, 0),
            "accion_sugerida": accion,
            "urgencia": urgencia,
            "is_resolved": lot_is_resolved,
        })

    # 2. Alertas operativas guardadas en sm_shrinkage_alerts (no duplicar stock_lot_expiry)
    for a in db_alerts:
        if a.metric_name == "stock_lot_expiry":
            continue
        if bool(a.is_resolved) != want_resolved:
            continue
        created_local = a.created_at.astimezone(ASUNCION_TZ) if a.created_at else now_local
        alerts.append({
            "id": str(a.id),
            "source": "shrinkage_alert",
            "product_id": None,
            "product_nombre": a.category,
            "sku": a.metric_name or "ALERTA",
            "lote": a.detected_pattern or "—",
            "fecha_vencimiento": created_local.strftime("%d/%m/%Y"),
            "dias_restantes": 0,
            "stock_gondola": float(a.metric_value or 0),
            "costo_unitario": 0,
            "valor_riesgo_gs": float(a.metric_value or 0),
            "accion_sugerida": a.recommendation or a.description,
            "urgencia": a.severity,
            "is_resolved": bool(a.is_resolved),
        })

    return alerts


async def resolve_alert(
    db: AsyncSession,
    company_id: str,
    alert_id: str,
    resolved_by: Optional[str] = None,
) -> dict:
    c_uuid = _to_uuid(company_id)
    a_uuid = _to_uuid(alert_id)
    resolver_uuid = _to_uuid(resolved_by) if resolved_by else c_uuid
    now_utc = datetime.now(timezone.utc)

    # Intentar resolver alerta existente en sm_shrinkage_alerts
    existing = (
        await db.execute(
            select(ShrinkageAlert).where(
                ShrinkageAlert.company_id == c_uuid,
                or_(
                    ShrinkageAlert.id == a_uuid,
                    and_(
                        ShrinkageAlert.metric_name == "stock_lot_expiry",
                        ShrinkageAlert.detected_pattern == str(a_uuid),
                    ),
                ),
            )
        )
    ).scalar_one_or_none()

    if existing:
        existing.is_resolved = True
        existing.resolved_by = resolver_uuid
        existing.resolved_at = now_utc
        await db.flush()
        return {"id": str(existing.id), "is_resolved": True}

    # Si corresponde a un StockLot real, registrar resolución persistente en sm_shrinkage_alerts
    lot = await db.get(StockLot, a_uuid)
    if not lot or lot.company_id != c_uuid:
        raise ValueError("Alerta o lote no encontrado")

    prod = await db.get(Product, lot.product_id)
    new_alert = ShrinkageAlert(
        company_id=c_uuid,
        category=prod.nombre[:50] if prod else "Lote FEFO",
        severity="alta",
        description=f"Alerta de vencimiento lote {lot.referencia or str(lot.id)[:8]} resuelta",
        recommendation="Resuelta desde Control de Mermas",
        metric_name="stock_lot_expiry",
        metric_value=float(lot.cantidad_disponible or 0) * float(lot.costo_unitario or 0),
        detected_pattern=str(lot.id),
        is_resolved=True,
        resolved_by=resolver_uuid,
        resolved_at=now_utc,
    )
    db.add(new_alert)
    await db.flush()
    return {"id": str(lot.id), "is_resolved": True}


# ── Recomendaciones Reales ───────────────────────────────────────────────────────

async def list_recommendations(
    db: AsyncSession,
    company_id: str,
    is_applied: Optional[bool] = None,
) -> list[dict]:
    c_uuid = _to_uuid(company_id)
    stmt = (
        select(ShrinkageRecommendation)
        .where(ShrinkageRecommendation.company_id == c_uuid)
        .order_by(ShrinkageRecommendation.is_applied.asc(), desc(ShrinkageRecommendation.potential_savings))
    )
    if is_applied is not None:
        stmt = stmt.where(ShrinkageRecommendation.is_applied == is_applied)

    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": str(r.id),
            "titulo": r.title,
            "departamento": r.category,
            "descripcion": r.description or "",
            "impacto_estimado_gs": float(r.potential_savings or 0),
            "estado": "aplicado" if r.is_applied else "pendiente",
            "is_applied": bool(r.is_applied),
        }
        for r in rows
    ]


async def apply_recommendation(db: AsyncSession, company_id: str, rec_id: str) -> dict:
    c_uuid = _to_uuid(company_id)
    r_uuid = _to_uuid(rec_id)
    rec = (
        await db.execute(
            select(ShrinkageRecommendation).where(
                ShrinkageRecommendation.id == r_uuid,
                ShrinkageRecommendation.company_id == c_uuid,
            )
        )
    ).scalar_one_or_none()
    if not rec:
        raise ValueError("Recomendación no encontrada")
    rec.is_applied = True
    rec.applied_at = datetime.now(timezone.utc)
    await db.flush()
    return {"id": str(rec.id), "is_applied": True, "estado": "aplicado"}
