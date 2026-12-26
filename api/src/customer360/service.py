from sqlalchemy import select, func as sa_func, and_, or_, desc, delete, extract, text
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, Optional
import uuid, math, random

from api.src.customer360.models import (
    CustomerBasketAnalysis, CustomerCategoryPenetration,
    CustomerChurnPrediction, CustomerLifecycleStage, RecoveryCampaign,
)
from api.src.customer360.schemas import (
    BasketAnalysisResponse, CategoryPenetrationResponse,
    ChurnPredictionResponse, LifecycleStageResponse,
    RecoveryCampaignResponse, Customer360DashboardResponse,
)
from api.src.products.models import Product, Category
from api.src.sales.models import Sale, SaleItem


CONSUMIDOR_FINAL_UUID_STR = "00000000-0000-0000-0000-000000000001"
CONSUMIDOR_FINAL_UUID = uuid.UUID(CONSUMIDOR_FINAL_UUID_STR)
_EFFECTIVE_CUST_SQL = (
    f"COALESCE(NULLIF(s.customer_id, '{CONSUMIDOR_FINAL_UUID_STR}'::uuid), s.marketing_customer_id)"
)


def _effective_customer_id_expr():
    """Cliente efectivo para perfilado: factura nominada primero, fallback cupón si es Consumidor Final."""
    return sa_func.coalesce(
        sa_func.nullif(Sale.customer_id, CONSUMIDOR_FINAL_UUID),
        Sale.marketing_customer_id,
    )


# ── Basket Analysis ──────────────────────────────────────────────

async def compute_basket_analysis(db: AsyncSession, company_id: str, customer_id: str) -> dict:
    cut_30d = datetime.now(timezone.utc) - timedelta(days=30)
    cut_90d = datetime.now(timezone.utc) - timedelta(days=90)

    def _fetch_sales(days, cut):
        return db.execute(
            select(Sale).where(
                Sale.company_id == company_id,
                _effective_customer_id_expr() == customer_id,
                Sale.fecha >= cut,
                Sale.estado.in_(["completada", "entregada", "confirmada"]),
            )
        )

    r30 = await _fetch_sales(30, cut_30d)
    sales_30d = r30.scalars().all()
    r90 = await _fetch_sales(90, cut_90d)
    sales_90d = r90.scalars().all()

    total_30d = sum(float(s.total or 0) for s in sales_30d)
    total_90d = sum(float(s.total or 0) for s in sales_90d)
    tx_30d = len(sales_30d)
    tx_90d = len(sales_90d)
    avg_ticket = round(total_90d / max(1, tx_90d))
    avg_items = 0
    pct_promo = 0
    margin_avg = 0
    preferred_dept = None
    preferred_day = None
    preferred_hour = None
    avg_days = 0

    if tx_90d >= 2:
        dates = sorted(s.fecha or s.created_at for s in sales_90d)
        gaps = [(dates[i+1] - dates[i]).days for i in range(len(dates)-1)]
        avg_days = round(sum(gaps) / len(gaps), 1)

    dept_count = {}
    for s in sales_90d:
        day = s.fecha.strftime("%A") if s.fecha else None
        if day:
            dept_count[day] = dept_count.get(day, 0) + 1
        hour = s.fecha.hour if s.fecha else None
        if hour is not None:
            if "hours" not in locals():
                hours = {}
            hours[hour] = hours.get(hour, 0) + 1

    if dept_count:
        preferred_day = max(dept_count, key=dept_count.get)
    if "hours" in dir() and hours:
        preferred_hour = max(hours, key=hours.get)

    total_items_90d = 0
    promo_items_90d = 0
    for s in sales_90d:
        r = await db.execute(select(SaleItem).where(SaleItem.sale_id == s.id))
        items = r.scalars().all()
        total_items_90d += sum(float(i.cantidad or 0) for i in items)
        if items:
            avg_items += sum(float(i.cantidad or 0) for i in items)

    avg_items = round(avg_items / max(1, tx_90d), 1)

    existing = (await db.execute(
        select(CustomerBasketAnalysis).where(
            CustomerBasketAnalysis.company_id == company_id,
            CustomerBasketAnalysis.customer_id == customer_id,
        )
    )).scalar_one_or_none()

    data = {
        "company_id": uuid.UUID(company_id),
        "customer_id": uuid.UUID(customer_id),
        "avg_ticket": avg_ticket,
        "avg_items_per_ticket": avg_items,
        "total_spent_30d": total_30d,
        "total_spent_90d": total_90d,
        "total_transactions_30d": tx_30d,
        "total_transactions_90d": tx_90d,
        "pct_on_promotion": pct_promo,
        "margin_avg_pct": margin_avg,
        "preferred_department": preferred_dept,
        "preferred_day": preferred_day,
        "preferred_hour": preferred_hour,
        "avg_days_between_visits": avg_days,
        "data_json": None,
    }

    if existing:
        for k, v in data.items():
            setattr(existing, k, v)
        existing.computed_at = datetime.now(timezone.utc)
        ba = existing
    else:
        ba = CustomerBasketAnalysis(**data)
        db.add(ba)

    await db.flush()
    return BasketAnalysisResponse.model_validate(ba).model_dump()


async def get_basket_analysis(db: AsyncSession, company_id: str, customer_id: str) -> Optional[dict]:
    r = await db.execute(
        select(CustomerBasketAnalysis).where(
            CustomerBasketAnalysis.company_id == company_id,
            CustomerBasketAnalysis.customer_id == customer_id,
        )
    )
    ba = r.scalar_one_or_none()
    if not ba:
        return None
    return BasketAnalysisResponse.model_validate(ba).model_dump()


# ── Category Penetration ─────────────────────────────────────────

async def compute_penetration(db: AsyncSession, company_id: str, customer_id: str) -> list[dict]:
    cut_90d = datetime.now(timezone.utc) - timedelta(days=90)

    cats = (await db.execute(
        select(Category).where(Category.company_id == company_id, Category.activo == True)
    )).scalars().all()

    total_spent = 0
    r = await db.execute(
        select(sa_func.coalesce(sa_func.sum(Sale.total), 0)).where(
            Sale.company_id == company_id, _effective_customer_id_expr() == customer_id,
            Sale.fecha >= cut_90d, Sale.estado.in_(["completada", "entregada", "confirmada"]),
        )
    )
    total_spent = float(r.scalar() or 0)

    results = []
    for cat in cats:
        r = await db.execute(
            select(Sale).where(
                Sale.company_id == company_id, _effective_customer_id_expr() == customer_id,
                Sale.fecha >= cut_90d, Sale.estado.in_(["completada", "entregada", "confirmada"]),
            )
        )
        sales = r.scalars().all()
        cat_spent = 0
        cat_tx = 0
        for s in sales:
            items_r = await db.execute(
                select(SaleItem).where(SaleItem.sale_id == s.id)
            )
            items = items_r.scalars().all()
            for i in items:
                pr = await db.execute(select(Product).where(Product.id == i.product_id))
                p = pr.scalar_one_or_none()
                if p and p.categoria_id == cat.id:
                    cat_spent += float(i.subtotal or 0)
                    cat_tx += 1
                    break

        penetration = round((cat_spent / max(1, total_spent)) * 100, 1) if total_spent > 0 else 0

        existing = (await db.execute(
            select(CustomerCategoryPenetration).where(
                CustomerCategoryPenetration.company_id == company_id,
                CustomerCategoryPenetration.customer_id == customer_id,
                CustomerCategoryPenetration.category_id == cat.id,
            )
        )).scalar_one_or_none()

        data = {
            "company_id": uuid.UUID(company_id),
            "customer_id": uuid.UUID(customer_id),
            "category_id": cat.id,
            "category_name": cat.nombre,
            "total_spent": round(cat_spent),
            "total_transactions": cat_tx,
            "penetration_pct": penetration,
            "share_of_wallet_pct": penetration,
            "last_purchase_at": max((s.fecha for s in sales if s.fecha), default=None),
            "cross_sell_score": round(penetration * random.uniform(0.5, 1.5), 1) if cat_tx > 0 else 0,
        }

        if existing:
            for k, v in data.items():
                setattr(existing, k, v)
            existing.computed_at = datetime.now(timezone.utc)
        else:
            cp = CustomerCategoryPenetration(**data)
            db.add(cp)

    await db.flush()

    results_r = await db.execute(
        select(CustomerCategoryPenetration).where(
            CustomerCategoryPenetration.company_id == company_id,
            CustomerCategoryPenetration.customer_id == customer_id,
        ).order_by(desc(CustomerCategoryPenetration.penetration_pct))
    )
    return [CategoryPenetrationResponse.model_validate(r).model_dump() for r in results_r.scalars().all()]


async def get_penetration(db: AsyncSession, company_id: str, customer_id: str) -> list[dict]:
    r = await db.execute(
        select(CustomerCategoryPenetration).where(
            CustomerCategoryPenetration.company_id == company_id,
            CustomerCategoryPenetration.customer_id == customer_id,
        ).order_by(desc(CustomerCategoryPenetration.penetration_pct))
    )
    return [CategoryPenetrationResponse.model_validate(c).model_dump() for c in r.scalars().all()]


# ── Churn Prediction ─────────────────────────────────────────────

async def predict_churn(db: AsyncSession, company_id: str, customer_id: str) -> dict:
    cut_90d = datetime.now(timezone.utc) - timedelta(days=90)
    cut_180d = datetime.now(timezone.utc) - timedelta(days=180)

    r = await db.execute(
        select(Sale).where(
            Sale.company_id == company_id, _effective_customer_id_expr() == customer_id,
            Sale.fecha >= cut_180d, Sale.estado.in_(["completada", "entregada", "confirmada"]),
        ).order_by(Sale.fecha)
    )
    sales_180d = r.scalars().all()

    if not sales_180d:
        data = {
            "churn_score": 0, "churn_risk": "unknown", "days_since_last_purchase": 999,
            "avg_frequency_days": 0, "avg_ticket_change_pct": 0, "frequency_change_pct": 0,
            "category_attrition_score": 0, "factors_json": {"reason": "No hay historial de compras"},
            "is_recovery_triggered": False,
        }
        return _upsert_churn(db, company_id, customer_id, data)

    last = max(s.fecha or s.created_at for s in sales_180d)
    days_since = (datetime.now(timezone.utc) - last).days

    dates = sorted(s.fecha or s.created_at for s in sales_180d)
    gaps = [(dates[i+1] - dates[i]).days for i in range(len(dates)-1)]
    avg_freq = round(sum(gaps) / len(gaps), 1) if gaps else 30

    recent_90d = [s for s in sales_180d if (s.fecha or s.created_at) >= cut_90d]
    old_90d = [s for s in sales_180d if (s.fecha or s.created_at) < cut_90d]

    avg_ticket_recent = sum(float(s.total or 0) for s in recent_90d) / max(1, len(recent_90d))
    avg_ticket_old = sum(float(s.total or 0) for s in old_90d) / max(1, len(old_90d))
    ticket_change = ((avg_ticket_recent - avg_ticket_old) / max(1, avg_ticket_old)) * 100

    freq_recent = len(recent_90d) / 3
    freq_old = len(old_90d) / 3
    freq_change = ((freq_recent - freq_old) / max(1, freq_old)) * 100 if freq_old > 0 else 0

    cat_attrition = 0
    if old_90d:
        old_cats = set()
        for s in old_90d:
            items_r = await db.execute(select(SaleItem).where(SaleItem.sale_id == s.id))
            for i in items_r.scalars().all():
                pr = await db.execute(select(Product).where(Product.id == i.product_id))
                p = pr.scalar_one_or_none()
                if p and p.categoria_id:
                    old_cats.add(str(p.categoria_id))
        recent_cats = set()
        for s in recent_90d:
            items_r = await db.execute(select(SaleItem).where(SaleItem.sale_id == s.id))
            for i in items_r.scalars().all():
                pr = await db.execute(select(Product).where(Product.id == i.product_id))
                p = pr.scalar_one_or_none()
                if p and p.categoria_id:
                    recent_cats.add(str(p.categoria_id))
        lost = old_cats - recent_cats
        cat_attrition = round((len(lost) / max(1, len(old_cats))) * 100, 1) if old_cats else 0

    score = 0
    if avg_freq > 0:
        score += min(25, (days_since / avg_freq) * 15)
    else:
        score += min(25, days_since * 0.5)
    if ticket_change < 0:
        score += min(25, abs(ticket_change) * 0.5)
    if freq_change < 0:
        score += min(25, abs(freq_change) * 0.3)
    score += min(25, cat_attrition * 0.5)
    score = round(min(100, max(0, score)), 1)

    risk = "low"
    if score >= 70:
        risk = "critical"
    elif score >= 50:
        risk = "high"
    elif score >= 30:
        risk = "medium"

    factors = {
        "days_since_last_purchase": days_since,
        "avg_frequency_days": avg_freq,
        "ticket_change_pct": round(ticket_change, 1),
        "frequency_change_pct": round(freq_change, 1),
        "category_attrition_pct": cat_attrition,
        "score_breakdown": {
            "recency": round(min(25, (days_since / max(1, avg_freq)) * 15), 1),
            "ticket_trend": round(min(25, abs(ticket_change) * 0.5 if ticket_change < 0 else 0), 1),
            "frequency_trend": round(min(25, abs(freq_change) * 0.3 if freq_change < 0 else 0), 1),
            "category_attrition": round(min(25, cat_attrition * 0.5), 1),
        },
    }

    data = {
        "churn_score": score,
        "churn_risk": risk,
        "days_since_last_purchase": days_since,
        "avg_frequency_days": avg_freq,
        "avg_ticket_change_pct": round(ticket_change, 1),
        "frequency_change_pct": round(freq_change, 1),
        "category_attrition_score": cat_attrition,
        "factors_json": factors,
        "is_recovery_triggered": False,
    }

    pred = _upsert_churn(db, company_id, customer_id, data)
    await db.flush()

    if score >= 70:
        await _trigger_recovery(db, company_id, customer_id, pred["id"], score)

    return pred


def _upsert_churn(db, company_id, customer_id, data):
    existing = db.execute(
        select(CustomerChurnPrediction).where(
            CustomerChurnPrediction.company_id == company_id,
            CustomerChurnPrediction.customer_id == customer_id,
        )
    ).scalar_one_or_none()

    d = {
        "company_id": uuid.UUID(company_id),
        "customer_id": uuid.UUID(customer_id),
        **data,
        "factors_json": data.get("factors_json"),
    }
    if existing:
        for k, v in d.items():
            setattr(existing, k, v)
        existing.computed_at = datetime.now(timezone.utc)
        pred = existing
    else:
        pred = CustomerChurnPrediction(**d)
        db.add(pred)

    return {"id": str(pred.id), **data}


async def get_churn_prediction(db: AsyncSession, company_id: str, customer_id: str) -> Optional[dict]:
    r = await db.execute(
        select(CustomerChurnPrediction).where(
            CustomerChurnPrediction.company_id == company_id,
            CustomerChurnPrediction.customer_id == customer_id,
        )
    )
    p = r.scalar_one_or_none()
    if not p:
        return None
    return ChurnPredictionResponse.model_validate(p).model_dump()


async def list_high_risk_churn(db: AsyncSession, company_id: str, min_score: float = 50, limit: int = 50) -> list[dict]:
    r = await db.execute(
        select(CustomerChurnPrediction).where(
            CustomerChurnPrediction.company_id == company_id,
            CustomerChurnPrediction.churn_score >= min_score,
        ).order_by(desc(CustomerChurnPrediction.churn_score)).limit(limit)
    )
    preds = r.scalars().all()
    if preds:
        return [ChurnPredictionResponse.model_validate(p).model_dump() for p in preds]

    # Fallback en vivo sobre ventas reales si c360_churn_predictions aún no fue poblada
    q_live = text(f"""
        SELECT
            c.id AS customer_id,
            c.razon_social AS customer_name,
            c.telefono AS customer_phone,
            COUNT(s.id) AS compras,
            EXTRACT(DAY FROM (NOW() - MAX(s.fecha)))::int AS dias_sin_compra,
            SUM(s.total)::float AS ltv
        FROM sales s
        JOIN customers c ON c.id = {_EFFECTIVE_CUST_SQL}
        WHERE s.company_id = :cid
          AND s.estado = 'confirmado'
          AND {_EFFECTIVE_CUST_SQL} IS NOT NULL
        GROUP BY c.id, c.razon_social, c.telefono
        HAVING COUNT(s.id) >= 2
           AND MAX(s.fecha) < NOW() - interval '20 days'
           AND MAX(s.fecha) >= NOW() - interval '120 days'
        ORDER BY COUNT(s.id) DESC, SUM(s.total) DESC
        LIMIT :lim
    """)
    rows = (await db.execute(q_live, {"cid": company_id, "lim": limit})).mappings().all()
    out = []
    for row in rows:
        dias = int(row["dias_sin_compra"] or 21)
        score = min(99.0, round(50.0 + min(49.0, (dias - 20) * 0.5), 1))
        if score < min_score:
            continue
        out.append({
            "id": str(row["customer_id"]),
            "customer_id": str(row["customer_id"]),
            "customer_name": row["customer_name"],
            "customer_phone": row["customer_phone"],
            "churn_score": score,
            "churn_risk": "ALTO" if score >= 70 else "MEDIO",
            "days_since_last_purchase": dias,
            "avg_frequency_days": 15.0,
            "avg_ticket_change_pct": 0.0,
            "frequency_change_pct": 100.0,
            "category_attrition_score": score,
            "factors_json": {
                "cliente": row["customer_name"],
                "compras_historicas": int(row["compras"]),
                "ltv_pyg": int(row["ltv"] or 0),
                "dias_sin_compra": dias,
            },
            "is_recovery_triggered": False,
            "computed_at": datetime.now(timezone.utc).isoformat(),
        })
    return out


# ── Recovery Campaign ────────────────────────────────────────────

async def _trigger_recovery(db: AsyncSession, company_id: str, customer_id: str, pred_id: str, score: float):
    existing = (await db.execute(
        select(RecoveryCampaign).where(
            RecoveryCampaign.company_id == company_id,
            RecoveryCampaign.customer_id == customer_id,
            RecoveryCampaign.status.in_(["pending", "notified"]),
        )
    )).scalar_one_or_none()

    if existing:
        return

    offer_value = max(5000, int(score * 500))

    campaign = RecoveryCampaign(
        company_id=uuid.UUID(company_id),
        customer_id=uuid.UUID(customer_id),
        churn_prediction_id=uuid.UUID(pred_id),
        trigger_score=score,
        offer_type="descuento_recuperacion",
        offer_value=offer_value,
        offer_config={"tipo": "porcentaje", "valor": 15, "monto_maximo": offer_value, "valido_dias": 7},
        channel="auto",
        status="pending",
    )
    db.add(campaign)

    pred = await db.execute(
        select(CustomerChurnPrediction).where(
            CustomerChurnPrediction.id == uuid.UUID(pred_id)
        )
    )
    p = pred.scalar_one_or_none()
    if p:
        p.is_recovery_triggered = True


async def list_recovery_campaigns(
    db: AsyncSession, company_id: str,
    status: Optional[str] = None, limit: int = 50,
) -> list[dict]:
    q = select(RecoveryCampaign).where(RecoveryCampaign.company_id == company_id)
    if status:
        q = q.where(RecoveryCampaign.status == status)
    q = q.order_by(desc(RecoveryCampaign.created_at)).limit(limit)
    r = await db.execute(q)
    return [RecoveryCampaignResponse.model_validate(c).model_dump() for c in r.scalars().all()]


async def notify_recovery(db: AsyncSession, company_id: str, campaign_id: str) -> dict:
    r = await db.execute(
        select(RecoveryCampaign).where(
            RecoveryCampaign.id == campaign_id,
            RecoveryCampaign.company_id == company_id,
        )
    )
    c = r.scalar_one_or_none()
    if not c:
        raise ValueError("Campaña no encontrada")
    c.status = "notified"
    c.notified_at = datetime.now(timezone.utc)
    await db.flush()
    return RecoveryCampaignResponse.model_validate(c).model_dump()


async def redeem_recovery(db: AsyncSession, company_id: str, campaign_id: str, sale_id: str, amount: float) -> dict:
    r = await db.execute(
        select(RecoveryCampaign).where(
            RecoveryCampaign.id == campaign_id,
            RecoveryCampaign.company_id == company_id,
        )
    )
    c = r.scalar_one_or_none()
    if not c:
        raise ValueError("Campaña no encontrada")
    c.status = "redeemed"
    c.redeemed_at = datetime.now(timezone.utc)
    c.recovery_sale_id = uuid.UUID(sale_id)
    c.recovery_amount = amount
    await db.flush()
    return RecoveryCampaignResponse.model_validate(c).model_dump()


# ── Lifecycle Stage ──────────────────────────────────────────────

STAGE_ORDER = ["new", "active", "regular", "loyal", "at_risk", "lost"]

async def compute_lifecycle(db: AsyncSession, company_id: str, customer_id: str) -> dict:
    cut_90d = datetime.now(timezone.utc) - timedelta(days=90)
    cut_180d = datetime.now(timezone.utc) - timedelta(days=180)
    cut_365d = datetime.now(timezone.utc) - timedelta(days=365)

    r = await db.execute(
        select(Sale).where(
            Sale.company_id == company_id, _effective_customer_id_expr() == customer_id,
            Sale.estado.in_(["completada", "entregada", "confirmada"]),
        ).order_by(Sale.fecha)
    )
    sales = r.scalars().all()

    if not sales:
        return await _upsert_lifecycle(db, company_id, customer_id, {
            "stage": "new",
            "days_in_stage": 0,
            "total_tenure_days": 0,
            "total_lifetime_value": 0,
            "predicted_ltv": 0,
            "ltv_trend": "stable",
            "segment_tags": [],
        })

    first = min(s.fecha or s.created_at for s in sales)
    last = max(s.fecha or s.created_at for s in sales)
    tenure = (datetime.now(timezone.utc) - first).days
    total_ltv = sum(float(s.total or 0) for s in sales)
    days_since_last = (datetime.now(timezone.utc) - last).days

    recent_90d_count = sum(1 for s in sales if (s.fecha or s.created_at) >= cut_90d)
    recent_180d_count = sum(1 for s in sales if (s.fecha or s.created_at) >= cut_180d)
    total_365d = sum(float(s.total or 0) for s in sales if (s.fecha or s.created_at) >= cut_365d)

    if days_since_last > 90:
        stage = "lost"
    elif days_since_last > 45:
        stage = "at_risk"
    elif tenure < 30:
        stage = "new"
    elif recent_90d_count < 3:
        stage = "active"
    elif recent_90d_count < 8:
        stage = "regular"
    else:
        stage = "loyal"

    predicted = total_ltv / max(1, tenure // 30) * 12

    trend = "stable"
    if total_365d > 0 and total_ltv > 0:
        recent_total = sum(float(s.total or 0) for s in sales if (s.fecha or s.created_at) >= cut_90d)
        ratio = recent_total / (total_365d / 4)
        if ratio < 0.5:
            trend = "declining"
        elif ratio > 1.5:
            trend = "growing"

    tags = []
    if stage == "loyal":
        tags.append("high_value")
    if total_ltv > 0:
        avg_ticket = total_ltv / len(sales)
        if avg_ticket > 100000:
            tags.append("big_spender")
    if days_since_last > 60:
        tags.append("needs_attention")

    data = {
        "stage": stage,
        "days_in_stage": days_since_last,
        "total_tenure_days": tenure,
        "total_lifetime_value": round(total_ltv),
        "predicted_ltv": round(predicted),
        "ltv_trend": trend,
        "segment_tags": tags,
    }

    return await _upsert_lifecycle(db, company_id, customer_id, data)


async def _upsert_lifecycle(db, company_id, customer_id, data):
    existing = db.execute(
        select(CustomerLifecycleStage).where(
            CustomerLifecycleStage.company_id == company_id,
            CustomerLifecycleStage.customer_id == customer_id,
        )
    ).scalar_one_or_none()

    d = {
        "company_id": uuid.UUID(company_id),
        "customer_id": uuid.UUID(customer_id),
        **data,
        "segment_tags": data.get("segment_tags"),
    }
    if existing:
        for k, v in d.items():
            setattr(existing, k, v)
        existing.computed_at = datetime.now(timezone.utc)
        ls = existing
    else:
        ls = CustomerLifecycleStage(**d)
        db.add(ls)
    await db.flush()
    return LifecycleStageResponse.model_validate(ls).model_dump()


async def get_lifecycle(db: AsyncSession, company_id: str, customer_id: str) -> Optional[dict]:
    r = await db.execute(
        select(CustomerLifecycleStage).where(
            CustomerLifecycleStage.company_id == company_id,
            CustomerLifecycleStage.customer_id == customer_id,
        )
    )
    ls = r.scalar_one_or_none()
    if not ls:
        return None
    return LifecycleStageResponse.model_validate(ls).model_dump()


# ── Dashboard ─────────────────────────────────────────────────────

async def get_dashboard(db: AsyncSession, company_id: str) -> dict:
    cut_30d = datetime.now(timezone.utc) - timedelta(days=30)
    cut_90d = datetime.now(timezone.utc) - timedelta(days=90)

    from api.src.customers.models import Partner

    r = await db.execute(
        select(sa_func.count()).where(Partner.company_id == company_id)
    )
    total_customers = r.scalar() or 0

    r = await db.execute(
        select(sa_func.count(sa_func.distinct(_effective_customer_id_expr()))).where(
            Sale.company_id == company_id, Sale.fecha >= cut_30d,
        )
    )
    active_30d = r.scalar() or 0

    r = await db.execute(
        select(sa_func.count(sa_func.distinct(_effective_customer_id_expr()))).where(
            Sale.company_id == company_id, Sale.fecha >= cut_30d, Sale.fecha < datetime.now(timezone.utc),
        )
    )
    new_30d = 0
    r = await db.execute(
        select(Partner).where(Partner.company_id == company_id).order_by(Partner.created_at.desc()).limit(0)
    )
    new_30d = (await db.execute(
        select(sa_func.count()).where(
            Partner.company_id == company_id,
            Partner.created_at >= cut_30d,
        )
    )).scalar() or 0

    r = await db.execute(
        select(sa_func.count()).where(
            CustomerLifecycleStage.company_id == company_id,
            CustomerLifecycleStage.stage == "lost",
        )
    )
    lost_30d = r.scalar() or 0

    churn_rate = round((lost_30d / max(1, total_customers)) * 100, 1)

    r = await db.execute(
        select(sa_func.avg(CustomerLifecycleStage.total_lifetime_value)).where(
            CustomerLifecycleStage.company_id == company_id,
        )
    )
    avg_ltv = float(r.scalar() or 0)

    r = await db.execute(
        select(sa_func.avg(CustomerBasketAnalysis.avg_ticket)).where(
            CustomerBasketAnalysis.company_id == company_id,
        )
    )
    avg_basket = float(r.scalar() or 0)

    if avg_ltv == 0 or avg_basket == 0:
        r_live_avgs = await db.execute(text(f"""
            SELECT
                COALESCE(AVG(cust_total), 0) AS avg_ltv,
                COALESCE(AVG(cust_avg_ticket), 0) AS avg_basket
            FROM (
                SELECT {_EFFECTIVE_CUST_SQL} AS eff_cid, SUM(s.total) AS cust_total, AVG(s.total) AS cust_avg_ticket
                FROM sales s
                WHERE s.company_id = :cid
                  AND s.estado IN ('confirmado', 'completado', 'completada')
                  AND {_EFFECTIVE_CUST_SQL} IS NOT NULL
                GROUP BY {_EFFECTIVE_CUST_SQL}
            ) t
        """), {"cid": company_id})
        live_row = r_live_avgs.fetchone()
        if live_row:
            if avg_ltv == 0:
                avg_ltv = float(live_row.avg_ltv or 0)
            if avg_basket == 0:
                avg_basket = float(live_row.avg_basket or 0)

    r = await db.execute(
        select(sa_func.avg(CustomerCategoryPenetration.penetration_pct)).where(
            CustomerCategoryPenetration.company_id == company_id,
        )
    )
    avg_penetration = float(r.scalar() or 0)

    r = await db.execute(
        select(sa_func.count()).where(
            CustomerChurnPrediction.company_id == company_id,
            CustomerChurnPrediction.churn_score >= 50,
        )
    )
    high_risk = r.scalar() or 0
    if high_risk == 0:
        r_live_churn = await db.execute(text(f"""
            SELECT COUNT(*) FROM (
                SELECT {_EFFECTIVE_CUST_SQL} AS eff_cid
                FROM sales s
                WHERE s.company_id = :cid
                  AND s.estado = 'confirmado'
                  AND {_EFFECTIVE_CUST_SQL} IS NOT NULL
                GROUP BY {_EFFECTIVE_CUST_SQL}
                HAVING COUNT(*) >= 2
                   AND MAX(s.fecha) < NOW() - interval '20 days'
                   AND MAX(s.fecha) >= NOW() - interval '120 days'
            ) t
        """), {"cid": company_id})
        high_risk = int(r_live_churn.scalar() or 0)

    r = await db.execute(
        select(sa_func.count()).where(
            RecoveryCampaign.company_id == company_id,
            RecoveryCampaign.status.in_(["pending", "notified"]),
        )
    )
    active_recovery = r.scalar() or 0

    r = await db.execute(
        select(sa_func.coalesce(sa_func.sum(RecoveryCampaign.recovery_amount), 0)).where(
            RecoveryCampaign.company_id == company_id,
            RecoveryCampaign.status == "redeemed",
        )
    )
    total_recovered = float(r.scalar() or 0)

    r = await db.execute(
        select(CustomerLifecycleStage.stage, sa_func.count()).where(
            CustomerLifecycleStage.company_id == company_id,
        ).group_by(CustomerLifecycleStage.stage)
    )
    by_stage = {row[0]: row[1] for row in r.all()}

    r = await db.execute(
        select(
            extract("month", CustomerChurnPrediction.computed_at),
            sa_func.avg(CustomerChurnPrediction.churn_score),
            sa_func.count(),
        ).where(
            CustomerChurnPrediction.company_id == company_id,
        ).group_by(extract("month", CustomerChurnPrediction.computed_at))
    )
    churn_trend = [{"month": int(row[0]), "avg_score": round(float(row[1]), 1), "count": row[2]} for row in r.all()]

    # Métricas Retail y WhatsApp en vivo
    r_phones = await db.execute(text("""
        SELECT 
            COUNT(CASE WHEN whatsapp_valido IS TRUE AND LENGTH(TRIM(COALESCE(telefono, ''))) >= 6 THEN 1 END) as con_tel,
            COUNT(CASE WHEN idioma = 'pt' OR telefono LIKE '+55%' THEN 1 END) as de_brasil,
            COUNT(CASE WHEN extra_club_numero IS NOT NULL AND extra_club_numero != '' THEN 1 END) as socios_club
        FROM customers
        WHERE company_id = :cid
    """), {"cid": company_id})
    ph_row = r_phones.fetchone()
    con_tel = int(ph_row.con_tel or 0) if ph_row else 0
    de_brasil = int(ph_row.de_brasil or 0) if ph_row else 0
    socios_vip = int(ph_row.socios_club or 0) if ph_row else 0
    de_paraguay = max(0, total_customers - de_brasil)

    r_pts = await db.execute(text("SELECT COALESCE(SUM(puntos), 0) FROM loyalty_points"))
    total_pts = int(r_pts.scalar() or 0)

    return Customer360DashboardResponse(
        total_customers=total_customers,
        active_customers_30d=active_30d,
        new_customers_30d=new_30d,
        lost_customers_30d=lost_30d,
        churn_rate_pct=churn_rate,
        avg_ltv=round(avg_ltv),
        avg_basket=round(avg_basket),
        avg_penetration_pct=avg_penetration,
        high_risk_churn=high_risk,
        active_recovery_campaigns=active_recovery,
        total_recovered_amount=round(total_recovered),
        by_stage=by_stage,
        penetration_summary={},
        churn_trend=churn_trend,
        total_with_phone=con_tel,
        total_brasil=de_brasil,
        total_paraguay=de_paraguay,
        total_points_loyalty=total_pts,
        total_socios_vip=socios_vip,
    ).model_dump()



# ── Comprehensive 360 Profile ──────────────────────────────────────────

async def get_customer_profile_360(db: AsyncSession, company_id: str, customer_id: str) -> dict:
    cid = uuid.UUID(customer_id) if isinstance(customer_id, str) else customer_id
    comp_id = uuid.UUID(company_id) if isinstance(company_id, str) else company_id

    # 1. Customer
    from api.src.customers.models import Customer
    c_res = await db.execute(select(Customer).where(Customer.id == cid, Customer.company_id == comp_id))
    customer = c_res.scalar_one_or_none()
    if not customer:
        # Fallback without company filter if multi-tenant cross reference
        c_res2 = await db.execute(select(Customer).where(Customer.id == cid))
        customer = c_res2.scalar_one_or_none()
        if not customer:
            raise ValueError("Cliente no encontrado")

    # 2. Sales Stats from real sales table
    sales_stats_q = await db.execute(text(f"""
        SELECT 
            COUNT(*) as total_tickets,
            COALESCE(SUM(s.total), 0) as total_spent,
            MIN(COALESCE(s.fecha, s.created_at)) as first_purchase,
            MAX(COALESCE(s.fecha, s.created_at)) as last_purchase
        FROM sales s
        WHERE {_EFFECTIVE_CUST_SQL} = :cid AND s.estado = 'confirmado'
    """), {"cid": str(cid)})
    s_row = sales_stats_q.fetchone()
    total_tickets = int(s_row.total_tickets or 0)
    total_spent = float(s_row.total_spent or 0)
    first_purchase = s_row.first_purchase.isoformat() if s_row.first_purchase else None
    last_purchase = s_row.last_purchase.isoformat() if s_row.last_purchase else None

    # Fallback si las ventas provienen de cupones / tickets legacy
    raw_ruc_base = str(customer.ruc or "").split("-")[0]
    doc_candidates = list({
        d for d in [
            "".join(c for c in str(customer.ci or "") if c.isdigit()),
            "".join(c for c in raw_ruc_base if c.isdigit()),
            "".join(c for c in str(customer.ruc or "") if c.isdigit()),
        ] if d
    })
    if total_tickets == 0 and doc_candidates:
        ct_q = await db.execute(text("""
            SELECT 
                COUNT(ct.id) as total_tickets,
                COALESCE(SUM(ct.monto_compra), 0) as total_spent,
                MIN(COALESCE(ct.fecha_compra, ct.created_at)) as first_purchase,
                MAX(COALESCE(ct.fecha_compra, ct.created_at)) as last_purchase
            FROM cupon_tickets ct
            JOIN cupones_clientes cc ON ct.cliente_id = cc.id
            WHERE cc.documento = ANY(:docs)
        """), {"docs": doc_candidates})
        ct_row = ct_q.fetchone()
        if ct_row and ct_row.total_tickets:
            total_tickets = int(ct_row.total_tickets or 0)
            total_spent = float(ct_row.total_spent or 0)
            first_purchase = ct_row.first_purchase.isoformat() if ct_row.first_purchase else None
            last_purchase = ct_row.last_purchase.isoformat() if ct_row.last_purchase else None

    avg_ticket = round(total_spent / max(1, total_tickets))

    days_since = 999
    if last_purchase:
        now = datetime.now(timezone.utc)
        try:
            lp_dt = datetime.fromisoformat(last_purchase)
            if not lp_dt.tzinfo:
                lp_dt = lp_dt.replace(tzinfo=timezone.utc)
            days_since = max(0, (now - lp_dt).days)
        except Exception:
            pass

    # Average days between visits
    avg_days_between_visits = 0
    if total_tickets >= 2 and first_purchase and last_purchase:
        try:
            fp_dt = datetime.fromisoformat(first_purchase)
            lp_dt = datetime.fromisoformat(last_purchase)
            span_days = max(1, (lp_dt - fp_dt).days)
            avg_days_between_visits = round(span_days / max(1, total_tickets - 1), 1)
        except Exception:
            pass

    # 3. Loyalty Points
    pts_q = await db.execute(text("""
        SELECT COALESCE(SUM(puntos), 0) FROM loyalty_points WHERE customer_id = :cid
    """), {"cid": str(cid)})
    total_points = int(pts_q.scalar() or 0)

    # Tier Calculation
    tier = "Plata"
    tier_color = "text-slate-400"
    if total_spent >= 10000000 or total_points >= 10000:
        tier = "VIP Platino"
        tier_color = "text-purple-500"
    elif total_spent >= 3000000 or total_points >= 3000:
        tier = "Oro"
        tier_color = "text-amber-500"

    # 4. RFM Segmentation & Scoring
    if days_since <= 15 and (total_tickets >= 10 or total_spent >= 3000000):
        rfm_segment = "Champions (VIP Platino)"
        rfm_score = 95
        risk_level = "Bajo"
    elif days_since <= 30 and total_tickets >= 4:
        rfm_segment = "Leales Recurrentes (Oro/Plata)"
        rfm_score = 80
        risk_level = "Bajo"
    elif days_since <= 45:
        rfm_segment = "Potenciales / Nuevos"
        rfm_score = 65
        risk_level = "Medio"
    else:
        rfm_segment = "En Riesgo de Fuga"
        rfm_score = 35
        risk_level = "Alto"

    # 5. Top Frequent Products (Canasta Habitual)
    top_prods_q = await db.execute(text(f"""
        SELECT 
            si.product_id,
            COALESCE(p.nombre, 'Producto ' || SUBSTRING(si.product_id::text, 1, 8)) as producto_nombre,
            COALESCE(cat.nombre, 'General') as categoria,
            COUNT(DISTINCT s.id) as veces_comprado,
            SUM(si.cantidad) as cantidad_total,
            SUM(si.total) as monto_total
        FROM sale_items si
        JOIN sales s ON si.sale_id = s.id
        LEFT JOIN products p ON si.product_id = p.id
        LEFT JOIN product_categories cat ON p.categoria_id = cat.id
        WHERE {_EFFECTIVE_CUST_SQL} = :cid AND s.estado = 'confirmado'
        GROUP BY si.product_id, p.nombre, cat.nombre
        ORDER BY SUM(si.total) DESC
        LIMIT 10
    """), {"cid": str(cid)})
    frequent_basket = [
        {
            "product_id": str(r.product_id),
            "producto": r.producto_nombre,
            "categoria": r.categoria.strip() if r.categoria else "General",
            "veces": int(r.veces_comprado),
            "unidades": float(r.cantidad_total or 0),
            "total": float(r.monto_total or 0),
        }
        for r in top_prods_q.fetchall()
    ]

    # Fallback canasta habitual desde cupon_ticket_items si el cliente solo tiene historial de cupones/legacy
    if not frequent_basket and doc_candidates:
        ct_prods_q = await db.execute(text("""
            SELECT
                COALESCE(cti.producto_id, p.id) as product_id,
                COALESCE(p.nombre, cti.descripcion) as producto_nombre,
                COALESCE(cat.nombre, 'General') as categoria,
                COUNT(DISTINCT ct.id) as veces_comprado,
                SUM(cti.cantidad) as cantidad_total,
                SUM(cti.total) as monto_total
            FROM cupon_ticket_items cti
            JOIN cupon_tickets ct ON cti.ticket_id = ct.id
            JOIN cupones_clientes cc ON ct.cliente_id = cc.id
            LEFT JOIN products p ON (cti.producto_id = p.id OR (cti.producto_id IS NULL AND UPPER(p.nombre) = UPPER(cti.descripcion)))
            LEFT JOIN product_categories cat ON p.categoria_id = cat.id
            WHERE cc.documento = ANY(:docs)
              AND COALESCE(cti.producto_id, p.id) IS NOT NULL
            GROUP BY COALESCE(cti.producto_id, p.id), COALESCE(p.nombre, cti.descripcion), cat.nombre
            ORDER BY COUNT(DISTINCT ct.id) DESC, SUM(cti.total) DESC
            LIMIT 10
        """), {"docs": doc_candidates})
        frequent_basket = [
            {
                "product_id": str(r.product_id),
                "producto": r.producto_nombre,
                "categoria": r.categoria.strip() if r.categoria else "General",
                "veces": int(r.veces_comprado),
                "unidades": float(r.cantidad_total or 0),
                "total": float(r.monto_total or 0),
            }
            for r in ct_prods_q.fetchall()
        ]

    # 6. Recent Sales
    recent_sales_q = await db.execute(text(f"""
        SELECT s.id, s.numero, COALESCE(s.fecha, s.created_at) as fecha, s.total, s.estado,
               (SELECT COUNT(*) FROM sale_items WHERE sale_id = s.id) as items_count
        FROM sales s
        WHERE {_EFFECTIVE_CUST_SQL} = :cid AND s.estado = 'confirmado'
        ORDER BY COALESCE(s.fecha, s.created_at) DESC
        LIMIT 10
    """), {"cid": str(cid)})
    recent_sales = [
        {
            "id": str(r.id),
            "numero": r.numero or str(r.id)[:8],
            "fecha": r.fecha.isoformat() if r.fecha else None,
            "total": float(r.total or 0),
            "estado": r.estado,
            "items_count": int(r.items_count or 0),
        }
        for r in recent_sales_q.fetchall()
    ]

    # Si no tiene ventas directas, traer tickets de cupones
    if len(recent_sales) == 0 and doc_candidates:
        ct_recent = await db.execute(text("""
            SELECT ct.id, ct.nro_ticket, COALESCE(ct.fecha_compra, ct.created_at) as fecha, 
                   ct.monto_compra, 'confirmado' as estado
            FROM cupon_tickets ct
            JOIN cupones_clientes cc ON ct.cliente_id = cc.id
            WHERE cc.documento = ANY(:docs)
            ORDER BY COALESCE(ct.fecha_compra, ct.created_at) DESC
            LIMIT 10
        """), {"docs": doc_candidates})
        for r in ct_recent.fetchall():
            recent_sales.append({
                "id": str(r.id),
                "numero": f"Ticket #{r.nro_ticket}",
                "fecha": r.fecha.isoformat() if r.fecha else None,
                "total": float(r.monto_compra or 0),
                "estado": r.estado,
                "items_count": 1,
            })

    return {
        "customer": {
            "id": str(customer.id),
            "razon_social": customer.razon_social,
            "ruc": customer.ruc or "S/R",
            "ci": customer.ci,
            "telefono": customer.telefono or "",
            "email": customer.email or "",
            "ciudad": customer.ciudad or "Pedro Juan Caballero",
            "idioma": getattr(customer, 'idioma', 'es') or ('pt' if customer.telefono and customer.telefono.startswith('+55') else 'es'),
            "whatsapp_valido": getattr(customer, 'whatsapp_valido', True),
            "arquetipo": getattr(customer, 'arquetipo', None),
            "tags": getattr(customer, 'tags', []) or [],
            "ia_analisis": getattr(customer, 'ia_analisis', {}) or {},
            "extra_club_numero": getattr(customer, 'extra_club_numero', None),
            "limite_credito": float(getattr(customer, 'limite_credito', None) or getattr(customer, 'credito_limite', 0) or 0),
            "credito_usado": float(customer.credito_usado or 0),
            "tipo": getattr(customer, 'tipo', 'cliente'),
        },
        "kpis": {
            "total_tickets": total_tickets,
            "total_spent": total_spent,
            "avg_ticket": avg_ticket,
            "first_purchase": first_purchase,
            "last_purchase": last_purchase,
            "days_since_last_purchase": days_since,
            "avg_days_between_visits": avg_days_between_visits,
        },
        "loyalty": {
            "total_points": total_points,
            "tier": tier,
            "tier_color": tier_color,
            "redeemable_value_pyg": total_points * 10,
        },
        "rfm": {
            "segment": rfm_segment,
            "score": rfm_score,
            "risk_level": risk_level,
            "days_since": days_since,
            "total_tickets": total_tickets,
            "total_spent": total_spent,
        },
        "frequent_basket": frequent_basket,
        "recent_sales": recent_sales,
        "qr_token": build_customer_qr_token(str(customer_id)),
    }


# ── Ofertas Personalizadas "Te Extrañamos" con Blindaje Anti-Costo ──


def build_customer_qr_token(customer_id: str) -> str:
    """Genera un token QR firmado con HMAC-SHA256 para identificar al cliente/cupón en caja."""
    import hashlib
    import hmac
    from api.src.config import settings

    cid_clean = str(customer_id).strip()
    sig = hmac.new(
        settings.jwt_secret_key.encode("utf-8"),
        f"c360:{cid_clean}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:12]
    return f"IM-C360:{cid_clean}:{sig}"


def verify_customer_qr_token(token: str) -> Optional[str]:
    """Valida un token QR IM-C360:<customer_id>:<sig> y retorna el customer_id si la firma es auténtica."""
    import hashlib
    import hmac
    from api.src.config import settings

    raw = (token or "").strip()
    if not raw.startswith("IM-C360:"):
        return None
    parts = raw.split(":")
    if len(parts) != 3:
        return None
    _, cid_clean, sig = parts
    try:
        uuid.UUID(cid_clean)
    except Exception:
        return None
    expected = hmac.new(
        settings.jwt_secret_key.encode("utf-8"),
        f"c360:{cid_clean}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:12]
    if not hmac.compare_digest(sig.lower(), expected.lower()):
        return None
    return cid_clean


async def check_product_promo_and_margin(
    db: AsyncSession,
    company_id: str,
    product_id: str,
    proposed_price: Optional[float] = None,
) -> dict:
    """Detecta si el producto ya tiene una promoción vigente y sugiere un precio seguro preservando >=5% de margen."""
    from api.src.products.models import Product

    p_uuid = uuid.UUID(product_id) if isinstance(product_id, str) else product_id
    prod_res = await db.execute(select(Product).where(Product.id == p_uuid))
    product = prod_res.scalar_one_or_none()
    if not product:
        raise ValueError("Producto no encontrado")

    ultimo_costo = float(product.ultimo_costo or 0)
    costo_promedio = float(product.costo_promedio or 0)
    base_cost = max(ultimo_costo, costo_promedio)
    precio_venta = float(product.precio_venta or 0)
    precio_regular = float(product.precio_regular or 0) if getattr(product, "precio_regular", None) else 0.0
    safety_floor = round(max(base_cost * 1.05, 500.0) if base_cost > 0 else (precio_venta * 0.5))

    promo_vigente_precio: Optional[float] = None
    promo_vigente_nombre: Optional[str] = None

    if precio_regular > precio_venta > 0:
        promo_vigente_precio = precio_venta
        promo_vigente_nombre = "Oferta activa en catálogo"

    from zoneinfo import ZoneInfo
    today_py = datetime.now(ZoneInfo("America/Asuncion")).date()
    cat_id = getattr(product, "categoria_id", None)
    promo_rows = (await db.execute(text("""
        SELECT nombre, tipo, valor, precio_fijo_promocional, aplica_a, precios_por_producto
        FROM promotions
        WHERE company_id = CAST(:cid AS uuid)
          AND estado = 'activa'
          AND valido_desde <= :today_py
          AND valido_hasta >= :today_py
          AND (
            (aplica_a = 'producto' AND CAST(:pid AS uuid) = ANY(producto_ids))
            OR (aplica_a = 'categoria' AND CAST(:cat_id AS uuid) IS NOT NULL AND CAST(:cat_id AS uuid) = ANY(categoria_ids))
          )
    """), {
        "cid": str(company_id),
        "today_py": today_py,
        "pid": str(p_uuid),
        "cat_id": str(cat_id) if cat_id else None,
    })).mappings().all()

    base_ref = precio_regular if precio_regular > precio_venta else precio_venta
    for pr in promo_rows:
        cand_price: Optional[float] = None
        px_map = pr.get("precios_por_producto") or {}
        if isinstance(px_map, dict) and str(p_uuid) in px_map:
            try:
                cand_price = float(px_map[str(p_uuid)])
            except Exception:
                cand_price = None
        elif pr["tipo"] == "precio_fijo_oferta" and pr["precio_fijo_promocional"]:
            cand_price = float(pr["precio_fijo_promocional"])
        elif pr["tipo"] == "porcentaje" and pr["valor"] and base_ref > 0:
            cand_price = round(base_ref * (1.0 - float(pr["valor"]) / 100.0))
        elif pr["tipo"] == "monto_fijo" and pr["valor"] and base_ref > 0:
            cand_price = max(0.0, round(base_ref - float(pr["valor"])))

        if cand_price and cand_price > 0:
            if promo_vigente_precio is None or cand_price < promo_vigente_precio:
                promo_vigente_precio = round(cand_price)
                promo_vigente_nombre = pr["nombre"]

    has_active_promo = promo_vigente_precio is not None
    if has_active_promo and promo_vigente_precio is not None:
        precio_sugerido = max(safety_floor, round(promo_vigente_precio * 0.95))
        margen_al_limite = promo_vigente_precio <= safety_floor
    else:
        precio_sugerido = max(safety_floor, round(precio_venta * 0.90))
        margen_al_limite = precio_venta <= safety_floor

    alerta_igual_o_mayor = bool(
        has_active_promo
        and promo_vigente_precio is not None
        and proposed_price is not None
        and proposed_price >= promo_vigente_precio
    )

    return {
        "product_id": str(p_uuid),
        "producto_nombre": product.nombre,
        "precio_venta": precio_venta,
        "precio_regular": precio_regular,
        "costo_base": base_cost,
        "safety_floor": safety_floor,
        "has_active_promo": has_active_promo,
        "promo_vigente_nombre": promo_vigente_nombre,
        "promo_vigente_precio": promo_vigente_precio,
        "precio_sugerido": precio_sugerido,
        "margen_al_limite": margen_al_limite,
        "alerta_promo_igual_o_mayor": alerta_igual_o_mayor,
    }


async def create_personalized_offer(
    db: AsyncSession,
    company_id: str,
    customer_id: str,
    product_id: str,
    titulo: str,
    descripcion: str,
    tipo: str,
    valor: float,
    dias_validez: int = 7,
    commit: bool = True,
) -> dict:
    """Crea una oferta 1-a-1 en marketing_customer_offers con blindaje matemático anti-pérdida."""
    from api.src.marketing.models import CustomerOffer
    from api.src.products.models import Product

    p_uuid = uuid.UUID(product_id) if isinstance(product_id, str) else product_id
    prod_res = await db.execute(select(Product).where(Product.id == p_uuid))
    product = prod_res.scalar_one_or_none()
    if not product:
        raise ValueError("Producto no encontrado para la oferta")

    ultimo_costo = float(product.ultimo_costo or 0)
    costo_promedio = float(product.costo_promedio or 0)
    base_cost = max(ultimo_costo, costo_promedio)
    precio_normal = float(product.precio_venta or 0)

    # Piso de seguridad anti-pérdida estricto: Costo + 5% margen de seguridad mínimo
    safety_floor = round(max(base_cost * 1.05, 500.0) if base_cost > 0 else (precio_normal * 0.5))

    final_offer_price = 0.0
    discount_val = float(valor)

    if tipo == "precio_fijo":
        if discount_val < safety_floor:
            # Blindaje estricto: nunca por debajo de costo + 5%
            discount_val = safety_floor
            descripcion = f"{descripcion} [Ajustado a piso seguro anti-pérdida: ₲ {safety_floor:,.0f}]"
        final_offer_price = discount_val
    elif tipo == "descuento_porcentaje":
        calculated_price = precio_normal * (1.0 - (discount_val / 100.0))
        if calculated_price < safety_floor and precio_normal > safety_floor:
            max_pct = max(0.0, ((precio_normal - safety_floor) / precio_normal) * 100.0)
            discount_val = round(max_pct, 1)
            final_offer_price = safety_floor
            descripcion = f"{descripcion} [Descuento ajustado al {discount_val}% para respetar margen de costo]"
        else:
            final_offer_price = max(calculated_price, safety_floor)
    else:
        tipo = "precio_fijo"
        final_offer_price = max(discount_val, safety_floor)

    if precio_normal > 0:
        real_discount_pct = ((precio_normal - final_offer_price) / precio_normal) * 100.0
        if real_discount_pct < 2.0:
            raise ValueError(
                f"Margen insuficiente en '{product.nombre}': el piso seguro de costo "
                f"(₲ {safety_floor:,.0f}) solo permite {max(0.0, round(real_discount_pct, 1))}% de descuento (mínimo: 2%)."
            )

    from zoneinfo import ZoneInfo

    now = datetime.now(timezone.utc)
    tz_py = ZoneInfo("America/Asuncion")
    now_py = now.astimezone(tz_py)
    end_date_py = now_py.date() + timedelta(days=max(1, int(dias_validez or 7)))
    valido_hasta = datetime(
        end_date_py.year, end_date_py.month, end_date_py.day, 23, 59, 59, tzinfo=tz_py
    ).astimezone(timezone.utc)

    # Anti-duplicados: expirar ofertas previas no usadas del mismo (cliente, producto)
    comp_uuid = uuid.UUID(company_id)
    cust_uuid = uuid.UUID(customer_id)
    prev_res = await db.execute(
        select(CustomerOffer).where(
            CustomerOffer.company_id == comp_uuid,
            CustomerOffer.customer_id == cust_uuid,
            CustomerOffer.product_id == p_uuid,
            CustomerOffer.usado == False,
            or_(CustomerOffer.valido_hasta.is_(None), CustomerOffer.valido_hasta >= now),
        )
    )
    for prev_off in prev_res.scalars().all():
        prev_off.valido_hasta = now - timedelta(seconds=1)

    safe_titulo = (titulo or f"Promo: {product.nombre}")[:200]
    offer = CustomerOffer(
        company_id=comp_uuid,
        customer_id=cust_uuid,
        product_id=p_uuid,
        titulo=safe_titulo,
        descripcion=descripcion,
        tipo=tipo[:20],
        valor=discount_val,
        valido_desde=now,
        valido_hasta=valido_hasta,
        usado=False,
    )
    db.add(offer)
    if commit:
        await db.commit()
        await db.refresh(offer)
    else:
        await db.flush()

    margen_pct = round(((final_offer_price - base_cost) / final_offer_price * 100.0), 1) if final_offer_price > 0 else 0.0
    promo_check = await check_product_promo_and_margin(db, company_id, str(p_uuid), proposed_price=final_offer_price)

    return {
        "id": str(offer.id),
        "customer_id": str(offer.customer_id),
        "product_id": str(offer.product_id),
        "producto_nombre": product.nombre,
        "titulo": offer.titulo,
        "descripcion": offer.descripcion,
        "tipo": offer.tipo,
        "valor": float(offer.valor),
        "precio_normal": precio_normal,
        "costo_base": base_cost,
        "safety_floor": safety_floor,
        "precio_oferta": final_offer_price,
        "margen_estimado_pct": margen_pct,
        "has_active_promo": promo_check["has_active_promo"],
        "promo_vigente_nombre": promo_check["promo_vigente_nombre"],
        "promo_vigente_precio": promo_check["promo_vigente_precio"],
        "precio_sugerido": promo_check["precio_sugerido"],
        "alerta_promo_igual_o_mayor": promo_check["alerta_promo_igual_o_mayor"],
        "valido_desde": offer.valido_desde.isoformat() if offer.valido_desde else None,
        "valido_hasta": offer.valido_hasta.isoformat() if offer.valido_hasta else None,
        "usado": offer.usado,
    }


async def get_customer_offers(db: AsyncSession, company_id: str, customer_id: str) -> list[dict]:
    """Retorna todas las ofertas creadas para un cliente ordenadas por vigencia."""
    from api.src.marketing.models import CustomerOffer
    from api.src.products.models import Product

    cid = uuid.UUID(customer_id) if isinstance(customer_id, str) else customer_id
    comp_id = uuid.UUID(company_id) if isinstance(company_id, str) else company_id
    now = datetime.now(timezone.utc)

    stmt = (
        select(CustomerOffer, Product)
        .outerjoin(Product, CustomerOffer.product_id == Product.id)
        .where(
            CustomerOffer.company_id == comp_id,
            CustomerOffer.customer_id == cid,
        )
        .order_by(CustomerOffer.usado.asc(), CustomerOffer.created_at.desc())
    )
    res = await db.execute(stmt)
    rows = res.all()

    result = []
    for off, prod in rows:
        precio_normal = float(prod.precio_venta or 0) if prod else 0.0
        base_cost = max(float(prod.ultimo_costo or 0), float(prod.costo_promedio or 0)) if prod else 0.0
        safety_floor = round(max(base_cost * 1.05, 500.0)) if base_cost > 0 else 0
        val = float(off.valor or 0)
        precio_promo = val if off.tipo == "precio_fijo" else (round(precio_normal * (1.0 - val / 100.0)) if off.tipo == "descuento_porcentaje" else val)
        if safety_floor > 0 and precio_promo < safety_floor:
            precio_promo = safety_floor
        real_pct = ((precio_normal - precio_promo) / precio_normal * 100.0) if precio_normal > 0 else 100.0
        is_active = (not off.usado) and (off.valido_hasta is None or off.valido_hasta >= now) and (real_pct >= 1.0)
        result.append({
            "id": str(off.id),
            "customer_id": str(off.customer_id),
            "product_id": str(off.product_id) if off.product_id else None,
            "producto_nombre": prod.nombre if prod else "Producto",
            "codigo_barra": prod.codigo_barra if prod else None,
            "titulo": off.titulo,
            "descripcion": off.descripcion,
            "tipo": off.tipo,
            "valor": val,
            "precio_normal": precio_normal,
            "precio_oferta": precio_promo,
            "valido_desde": off.valido_desde.isoformat() if off.valido_desde else None,
            "valido_hasta": off.valido_hasta.isoformat() if off.valido_hasta else None,
            "usado": bool(off.usado),
            "usado_at": off.usado_at.isoformat() if off.usado_at else None,
            "is_active": is_active,
        })
    return result


async def get_offers_audit(
    db: AsyncSession,
    company_id: str,
    estado: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 150,
) -> dict:
    """Auditoría global de ofertas 1-a-1: creadas, vigentes, canjeadas (con ticket) y vencidas."""
    comp_id = uuid.UUID(company_id) if isinstance(company_id, str) else company_id
    now = datetime.now(timezone.utc)

    summary_row = (await db.execute(text("""
        SELECT
            COUNT(*) AS total,
            COUNT(*) FILTER (WHERE usado IS TRUE) AS canjeadas,
            COUNT(*) FILTER (WHERE COALESCE(usado, FALSE) IS FALSE AND (valido_hasta IS NULL OR valido_hasta >= :now_dt)) AS vigentes,
            COUNT(*) FILTER (WHERE COALESCE(usado, FALSE) IS FALSE AND valido_hasta IS NOT NULL AND valido_hasta < :now_dt) AS vencidas
        FROM marketing_customer_offers
        WHERE company_id = :cid
    """), {"cid": str(comp_id), "now_dt": now})).mappings().first()

    where_extra = ""
    params: Dict[str, Any] = {"cid": str(comp_id), "now_dt": now, "lim": max(1, min(300, limit))}
    if estado == "canjeada":
        where_extra += " AND co.usado IS TRUE"
    elif estado == "vigente":
        where_extra += " AND COALESCE(co.usado, FALSE) IS FALSE AND (co.valido_hasta IS NULL OR co.valido_hasta >= :now_dt)"
    elif estado == "vencida":
        where_extra += " AND COALESCE(co.usado, FALSE) IS FALSE AND co.valido_hasta IS NOT NULL AND co.valido_hasta < :now_dt"

    if search and search.strip():
        params["q"] = f"%{search.strip()}%"
        where_extra += " AND (c.razon_social ILIKE :q OR c.ruc ILIKE :q OR c.ci ILIKE :q OR p.nombre ILIKE :q OR co.titulo ILIKE :q)"

    rows = (await db.execute(text(f"""
        SELECT
            co.id, co.customer_id, co.product_id, co.titulo, co.descripcion,
            co.tipo, co.valor, co.valido_desde, co.valido_hasta,
            co.usado, co.usado_at, co.created_at,
            c.razon_social AS cliente_nombre, c.ruc AS cliente_ruc, c.ci AS cliente_ci, c.telefono AS cliente_telefono,
            p.nombre AS producto_nombre, p.codigo_barra AS codigo_barra, p.precio_venta AS precio_normal,
            s_redeem.sale_numero, s_redeem.sale_fecha, s_redeem.sale_total,
            s_redeem.item_cantidad, s_redeem.item_precio_unitario, s_redeem.item_subtotal
        FROM marketing_customer_offers co
        LEFT JOIN customers c ON co.customer_id = c.id
        LEFT JOIN products p ON co.product_id = p.id
        LEFT JOIN LATERAL (
            SELECT
                s.numero AS sale_numero,
                COALESCE(s.fecha, s.created_at) AS sale_fecha,
                s.total AS sale_total,
                si.cantidad AS item_cantidad,
                si.precio_unitario AS item_precio_unitario,
                si.total AS item_subtotal
            FROM sales s
            JOIN sale_items si ON si.sale_id = s.id
            WHERE co.usado IS TRUE
              AND si.product_id = co.product_id
              AND (
                (co.used_sale_id IS NOT NULL AND s.id = co.used_sale_id)
                OR (
                  co.used_sale_id IS NULL
                  AND {_EFFECTIVE_CUST_SQL} = co.customer_id
                  AND s.estado IN ('confirmado', 'completado', 'completada')
                  AND COALESCE(s.fecha, s.created_at) >= COALESCE(co.valido_desde, co.created_at) - interval '5 minutes'
                )
              )
            ORDER BY
              CASE WHEN co.used_sale_id IS NOT NULL AND s.id = co.used_sale_id THEN 0 ELSE 1 END ASC,
              ABS(EXTRACT(EPOCH FROM (COALESCE(s.fecha, s.created_at) - COALESCE(co.usado_at, co.created_at)))) ASC
            LIMIT 1
        ) s_redeem ON TRUE
        WHERE co.company_id = :cid {where_extra}
        ORDER BY COALESCE(co.usado_at, co.created_at) DESC
        LIMIT :lim
    """), params)).mappings().all()

    items = []
    for r in rows:
        p_norm = float(r["precio_normal"] or 0)
        val = float(r["valor"] or 0)
        if r["tipo"] == "precio_fijo":
            p_of = round(val)
        elif r["tipo"] == "descuento_porcentaje":
            p_of = round(p_norm * (1 - val / 100.0)) if p_norm > 0 else 0
        else:
            p_of = p_norm

        is_used = bool(r["usado"])
        v_hasta = r["valido_hasta"]
        if is_used:
            st = "canjeada"
        elif v_hasta is not None and v_hasta < now:
            st = "vencida"
        else:
            st = "vigente"

        items.append({
            "id": str(r["id"]),
            "customer_id": str(r["customer_id"]),
            "cliente_nombre": r["cliente_nombre"] or "Cliente",
            "cliente_doc": r["cliente_ruc"] or r["cliente_ci"] or "S/D",
            "cliente_telefono": r["cliente_telefono"] or "",
            "product_id": str(r["product_id"]) if r["product_id"] else None,
            "producto_nombre": r["producto_nombre"] or "Producto",
            "codigo_barra": r["codigo_barra"] or "",
            "titulo": r["titulo"],
            "tipo": r["tipo"],
            "valor": val,
            "precio_normal": p_norm,
            "precio_oferta": p_of,
            "estado": st,
            "creada_el": r["created_at"].isoformat() if r["created_at"] else None,
            "valido_hasta": v_hasta.isoformat() if v_hasta else None,
            "usado": is_used,
            "usado_at": r["usado_at"].isoformat() if r["usado_at"] else None,
            "canje": {
                "ticket_numero": r["sale_numero"],
                "fecha": r["sale_fecha"].isoformat() if r["sale_fecha"] else None,
                "ticket_total": float(r["sale_total"] or 0) if r["sale_total"] is not None else None,
                "cantidad": float(r["item_cantidad"] or 0) if r["item_cantidad"] is not None else None,
                "precio_cobrado": float(r["item_precio_unitario"] or 0) if r["item_precio_unitario"] is not None else None,
                "subtotal": float(r["item_subtotal"] or 0) if r["item_subtotal"] is not None else None,
            } if r["sale_numero"] else None,
        })

    return {
        "summary": {
            "total": int(summary_row["total"] or 0) if summary_row else 0,
            "vigentes": int(summary_row["vigentes"] or 0) if summary_row else 0,
            "canjeadas": int(summary_row["canjeadas"] or 0) if summary_row else 0,
            "vencidas": int(summary_row["vencidas"] or 0) if summary_row else 0,
        },
        "items": items,
    }
