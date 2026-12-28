from sqlalchemy import or_, case, select, delete, func as sa_func, and_, desc, extract
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, timezone, date, timedelta
from typing import Optional
import uuid, math, statistics
from collections import defaultdict

from api.src.common.ventas import VENTA_HECHA
from api.src.demand_forecast.models import (
    ForecastConfig, ForecastPrediction, ForecastOverride, AnomalyDetection,
    PurchaseSuggestion, ForecastAccuracy,
)
from api.src.demand_forecast.schemas import (
    ForecastConfigCreate, ForecastConfigUpdate, ForecastGenerateRequest,
    ForecastOverrideCreate, PurchaseSuggestionUpdate, AnomalyReviewRequest,
)
from api.src.sales.models import Sale, SaleItem


# ===== FORECAST CONFIG =====

async def get_or_create_config(db: AsyncSession, company_id: str) -> dict:
    cid = uuid.UUID(company_id)
    result = await db.execute(
        select(ForecastConfig).where(
            ForecastConfig.company_id == cid, ForecastConfig.activo == True
        ).order_by(ForecastConfig.created_at.desc()).limit(1)
    )
    config = result.scalar_one_or_none()
    if not config:
        config = ForecastConfig(company_id=cid)
        db.add(config)
        await db.flush()
        await db.refresh(config)
    return _config_to_dict(config)


async def update_config(db: AsyncSession, company_id: str, config_id: str, data: ForecastConfigUpdate) -> Optional[dict]:
    result = await db.execute(
        select(ForecastConfig).where(
            ForecastConfig.id == uuid.UUID(config_id),
            ForecastConfig.company_id == uuid.UUID(company_id),
        )
    )
    config = result.scalar_one_or_none()
    if not config:
        return None
    update_data = data.model_dump(exclude_unset=True)
    for k, v in update_data.items():
        setattr(config, k, v)
    await db.flush()
    await db.refresh(config)
    return _config_to_dict(config)


# ===== FORECAST ENGINE =====

FORECAST_PRODUCT_BATCH_SIZE = 300  # productos por lote cuando no se acota product_ids
FORECAST_SAMPLE_SIZE = 50  # cuantas predicciones devolver como muestra en la respuesta


async def _get_distinct_products_with_sales(
    db: AsyncSession, company_id: uuid.UUID,
    customer_ids: Optional[list[str]] = None,
) -> list[str]:
    """Productos con ventas confirmadas en el ultimo ano, para poder procesar el forecast por lotes."""
    one_year_ago = date.today() - timedelta(days=365)
    q = select(SaleItem.product_id).join(Sale, Sale.id == SaleItem.sale_id).where(
        Sale.company_id == company_id,
        Sale.fecha >= one_year_ago,
        Sale.estado.in_(VENTA_HECHA),
    )
    if customer_ids:
        q = q.where(Sale.customer_id.in_([uuid.UUID(c) for c in customer_ids if c]))
    q = q.distinct()
    result = await db.execute(q)
    return [str(row[0]) for row in result.all()]


async def _generate_forecast_batch(
    db: AsyncSession, cid: uuid.UUID, config: dict, horizon: int,
    product_ids: Optional[list[str]], customer_ids: Optional[list[str]], zones: Optional[list[str]],
) -> list["ForecastPrediction"]:
    sales = await _get_sales_history(db, cid, product_ids, customer_ids, zones)
    if not sales:
        return []

    grouped = _group_sales(sales)
    predictions: list[ForecastPrediction] = []
    now = date.today()

    for key, history in grouped.items():
        product_id, customer_id, zone = key
        if not history:
            continue

        history.sort(key=lambda x: x[0])

        if config["model_type"] == "moving_average":
            forecast_values = _moving_average_forecast(history, horizon, config)
        elif config["model_type"] == "seasonal_decompose":
            forecast_values = _seasonal_forecast(history, horizon, config)
        else:
            forecast_values = _exponential_smoothing_forecast(history, horizon, config)

        for i, fv in enumerate(forecast_values):
            fd = now + timedelta(days=i + 1)
            pred = ForecastPrediction(
                company_id=cid,
                product_id=uuid.UUID(product_id) if product_id else None,
                customer_id=uuid.UUID(customer_id) if customer_id else None,
                zone=zone,
                forecast_date=fd,
                predicted_qty=fv["value"],
                confidence_lower=fv["lower"],
                confidence_upper=fv["upper"],
                confidence_score=fv["confidence"],
                model_used=config["model_type"],
                factors=fv.get("factors"),
            )
            db.add(pred)
            predictions.append(pred)

    return predictions


async def generate_forecast(db: AsyncSession, company_id: str, req: ForecastGenerateRequest) -> dict:
    """Generate demand forecasts using statistical time-series methods.

    Cuando se pide un product_ids explicito (acotado por el que llama), se procesa en un
    solo lote como antes. Cuando NO se acota (product_ids vacio = "todos los productos"),
    se procesa producto por producto en lotes chicos con su propio flush/commit -- generar
    todo de una sola vez para ~11k productos x sus clientes acumulaba cientos de miles de
    filas en memoria antes de persistir y casi agota la RAM del servidor (confirmado: 3
    productos x 30 dias ya generan ~109k filas).
    """
    cid = uuid.UUID(company_id)
    config = await get_or_create_config(db, company_id)
    horizon = req.horizon_days or config["horizon_days"]

    if req.product_ids:
        predictions = await _generate_forecast_batch(db, cid, config, horizon, req.product_ids, req.customer_ids, req.zones)
        if not predictions:
            return {"message": "No sales history found", "predictions_generated": 0, "predictions": []}
        await db.flush()
        for p in predictions:
            await db.refresh(p)
        return {
            "message": "Forecast generated successfully",
            "predictions_generated": len(predictions),
            "predictions": [_prediction_to_dict(p) for p in predictions],
        }

    all_product_ids = await _get_distinct_products_with_sales(db, cid, req.customer_ids)
    if not all_product_ids:
        return {"message": "No sales history found", "predictions_generated": 0, "predictions": []}

    total_generated = 0
    sample: list[ForecastPrediction] = []
    for i in range(0, len(all_product_ids), FORECAST_PRODUCT_BATCH_SIZE):
        batch_ids = all_product_ids[i:i + FORECAST_PRODUCT_BATCH_SIZE]
        batch_predictions = await _generate_forecast_batch(db, cid, config, horizon, batch_ids, req.customer_ids, req.zones)
        if not batch_predictions:
            continue
        await db.flush()
        total_generated += len(batch_predictions)
        remaining = FORECAST_SAMPLE_SIZE - len(sample)
        if remaining > 0:
            for p in batch_predictions[:remaining]:
                await db.refresh(p)
                sample.append(p)
        await db.commit()

    return {
        "message": "Forecast generated successfully",
        "predictions_generated": total_generated,
        "predictions": [_prediction_to_dict(p) for p in sample],
    }


def _moving_average_forecast(
    history: list, horizon: int, config: dict
) -> list[dict]:
    """Simple moving average with seasonal adjustment."""
    values = [h[1] for h in history]
    window = min(config.get("seasonality_period", 7), len(values) or 1)
    if len(values) < window:
        window = len(values)

    ma = statistics.mean(values[-window:]) if values else 0
    std = statistics.stdev(values[-window:]) if len(values) >= 2 else ma * 0.2
    z = 1.96  # 95% CI

    results = []
    for i in range(horizon):
        # Adjust for day-of-week seasonality if enough data
        seasonal_factor = 1.0
        if config.get("seasonality_period", 7) == 7 and len(values) >= 14:
            day_of_week = (date.today() + timedelta(days=i + 1)).weekday()
            day_values = [
                values[j] for j in range(len(values))
                if (history[j][0].weekday() if hasattr(history[j][0], "weekday") else 0) == day_of_week
            ]
            if day_values:
                day_avg = statistics.mean(day_values)
                overall_avg = statistics.mean(values)
                if overall_avg > 0:
                    seasonal_factor = day_avg / overall_avg

        val = ma * seasonal_factor
        ci = z * std * seasonal_factor
        confidence = max(30, min(99, 100 - (std / (ma or 1)) * 20))
        results.append({
            "value": round(val, 2),
            "lower": round(val - ci, 2),
            "upper": round(val + ci, 2),
            "confidence": round(confidence, 1),
            "factors": {"ma_window": window, "seasonal_factor": round(seasonal_factor, 2)},
        })
    return results


def _exponential_smoothing_forecast(
    history: list, horizon: int, config: dict
) -> list[dict]:
    """Simple exponential smoothing with trend."""
    values = [h[1] for h in history]
    if not values:
        return [{"value": 0, "lower": 0, "upper": 0, "confidence": 0, "factors": {}} for _ in range(horizon)]

    alpha = 0.3  # smoothing factor
    beta = 0.1   # trend factor

    level = values[0]
    trend_val = 0
    if len(values) > 1:
        trend_val = (values[-1] - values[0]) / max(len(values), 1)

    for v in values:
        prev_level = level
        level = alpha * v + (1 - alpha) * (level + trend_val)
        trend_val = beta * (level - prev_level) + (1 - beta) * trend_val

    std = statistics.stdev(values) if len(values) >= 2 else level * 0.15
    z = 1.96

    results = []
    for i in range(horizon):
        val = level + (i + 1) * trend_val
        if val < 0:
            val = 0
        ci = z * std * (1 + i * 0.1)  # wider intervals further out
        confidence = max(20, min(95, 100 - (i * 5) - (std / (level or 1)) * 15))
        results.append({
            "value": round(max(val, 0), 2),
            "lower": round(max(val - ci, 0), 2),
            "upper": round(val + ci, 2),
            "confidence": round(confidence, 1),
            "factors": {"level": round(level, 2), "trend": round(trend_val, 2), "alpha": alpha},
        })
    return results


def _seasonal_forecast(
    history: list, horizon: int, config: dict
) -> list[dict]:
    """Seasonal decomposition forecast using day-of-week averages + trend."""
    values = [h[1] for h in history]
    if not values:
        return _exponential_smoothing_forecast(history, horizon, config)

    period = config.get("seasonality_period", 7)
    if len(values) < period * 2:
        return _exponential_smoothing_forecast(history, horizon, config)

    # Compute seasonal indices (day-of-week)
    seasonal_indices = {}
    for j in range(period):
        day_values = [values[i] for i in range(j, len(values), period)]
        if day_values:
            seasonal_indices[j] = statistics.mean(day_values)

    overall_avg = statistics.mean(values)
    for k in seasonal_indices:
        if overall_avg > 0:
            seasonal_indices[k] = seasonal_indices[k] / overall_avg
        else:
            seasonal_indices[k] = 1.0

    # Deseasonalize and compute trend
    deseasonalized = []
    for i, v in enumerate(values):
        idx = i % period
        factor = seasonal_indices.get(idx, 1.0)
        deseasonalized.append(v / factor if factor > 0 else v)

    trend_val = 0
    if len(deseasonalized) > 1:
        trend_val = (deseasonalized[-1] - deseasonalized[0]) / max(len(deseasonalized), 1)
    level = deseasonalized[-1] if deseasonalized else 0

    residuals = [deseasonalized[i] - (deseasonalized[0] + i * trend_val) for i in range(len(deseasonalized))]
    std = statistics.stdev(residuals) if len(residuals) >= 2 else level * 0.1
    z = 1.96

    results = []
    for i in range(horizon):
        idx = (len(values) + i) % period
        seasonal_factor = seasonal_indices.get(idx, 1.0)
        base = level + (i + 1) * trend_val
        val = base * seasonal_factor
        if val < 0:
            val = 0
        ci = z * std * seasonal_factor * (1 + i * 0.08)
        confidence = max(25, min(98, 100 - (i * 3) - (std / (level or 1)) * 10))
        results.append({
            "value": round(max(val, 0), 2),
            "lower": round(max(val - ci, 0), 2),
            "upper": round(val + ci, 2),
            "confidence": round(confidence, 1),
            "factors": {
                "seasonal_factor": round(seasonal_factor, 2),
                "trend": round(trend_val, 2),
                "level": round(level, 2),
            },
        })
    return results


async def list_predictions(
    db: AsyncSession, company_id: str, product_id: Optional[str] = None,
    customer_id: Optional[str] = None, zone: Optional[str] = None,
    from_date: Optional[str] = None, to_date: Optional[str] = None,
    limit: int = 100,
) -> list[dict]:
    q = select(ForecastPrediction).where(
        ForecastPrediction.company_id == uuid.UUID(company_id)
    )
    if product_id:
        q = q.where(ForecastPrediction.product_id == uuid.UUID(product_id))
    if customer_id:
        q = q.where(ForecastPrediction.customer_id == uuid.UUID(customer_id))
    if zone:
        q = q.where(ForecastPrediction.zone == zone)
    if from_date:
        q = q.where(ForecastPrediction.forecast_date >= date.fromisoformat(from_date))
    if to_date:
        q = q.where(ForecastPrediction.forecast_date <= date.fromisoformat(to_date))
    q = q.order_by(ForecastPrediction.forecast_date.asc()).limit(limit)
    result = await db.execute(q)
    return [_prediction_to_dict(r) for r in result.scalars().all()]


async def get_predictions_summary(db: AsyncSession, company_id: str) -> dict:
    """Aggregate predictions for dashboard: total demand by period."""
    cid = uuid.UUID(company_id)
    today = date.today()
    week_from_now = today + timedelta(days=7)
    month_from_now = today + timedelta(days=30)

    # Total forecasted demand this week
    week_result = await db.execute(
        select(sa_func.sum(ForecastPrediction.predicted_qty)).where(
            ForecastPrediction.company_id == cid,
            ForecastPrediction.forecast_date >= today,
            ForecastPrediction.forecast_date <= week_from_now,
        )
    )
    week_demand = float(week_result.scalar() or 0)

    # Total forecasted demand this month
    month_result = await db.execute(
        select(sa_func.sum(ForecastPrediction.predicted_qty)).where(
            ForecastPrediction.company_id == cid,
            ForecastPrediction.forecast_date >= today,
            ForecastPrediction.forecast_date <= month_from_now,
        )
    )
    month_demand = float(month_result.scalar() or 0)

    # Unique products forecasted
    products_result = await db.execute(
        select(sa_func.count(sa_func.distinct(ForecastPrediction.product_id))).where(
            ForecastPrediction.company_id == cid,
            ForecastPrediction.forecast_date >= today,
        )
    )
    total_products = products_result.scalar() or 0

    # Total predictions count
    count_result = await db.execute(
        select(sa_func.count(ForecastPrediction.id)).where(
            ForecastPrediction.company_id == cid,
        )
    )
    total_predictions = count_result.scalar() or 0

    return {
        "week_demand": round(week_demand, 2),
        "month_demand": round(month_demand, 2),
        "total_products_forecasted": total_products,
        "total_predictions": total_predictions,
    }


# ===== OVERRIDES =====

async def create_override(db: AsyncSession, company_id: str, data: ForecastOverrideCreate, user_id: str) -> dict:
    cid = uuid.UUID(company_id)
    uid = uuid.UUID(user_id)
    pid = data.product_id

    # Get original prediction if exists
    orig_result = await db.execute(
        select(ForecastPrediction).where(
            ForecastPrediction.company_id == cid,
            ForecastPrediction.product_id == pid,
            ForecastPrediction.forecast_date == data.forecast_date,
            ForecastPrediction.is_override == False,
        ).order_by(ForecastPrediction.created_at.desc()).limit(1)
    )
    original = orig_result.scalar_one_or_none()
    original_qty = float(original.predicted_qty) if original else 0

    ov = ForecastOverride(
        company_id=cid, product_id=pid,
        customer_id=data.customer_id, zone=data.zone,
        forecast_date=data.forecast_date,
        original_qty=original_qty, adjusted_qty=data.adjusted_qty,
        reason=data.reason, created_by=uid,
    )
    db.add(ov)

    # Update or create prediction override
    if original:
        original.is_override = True
        original.original_prediction = original.predicted_qty
        original.predicted_qty = data.adjusted_qty
        original.override_reason = data.reason
        original.overridden_by = uid
    else:
        pred = ForecastPrediction(
            company_id=cid, product_id=pid,
            customer_id=data.customer_id, zone=data.zone,
            forecast_date=data.forecast_date,
            predicted_qty=data.adjusted_qty, is_override=True,
            original_prediction=data.adjusted_qty,
            override_reason=data.reason, overridden_by=uid,
            confidence_score=100.0,
            model_used="manual_override",
        )
        db.add(pred)

    await db.flush()
    await db.refresh(ov)
    return _override_to_dict(ov)


async def list_overrides(
    db: AsyncSession, company_id: str, product_id: Optional[str] = None,
    limit: int = 50,
) -> list[dict]:
    q = select(ForecastOverride).where(
        ForecastOverride.company_id == uuid.UUID(company_id)
    )
    if product_id:
        q = q.where(ForecastOverride.product_id == uuid.UUID(product_id))
    q = q.order_by(ForecastOverride.created_at.desc()).limit(limit)
    result = await db.execute(q)
    return [_override_to_dict(r) for r in result.scalars().all()]


# ===== ANOMALY DETECTION =====

async def detect_anomalies(db: AsyncSession, company_id: str) -> dict:
    """Detect sales anomalies using Z-score and trend deviation."""
    cid = uuid.UUID(company_id)
    config = await get_or_create_config(db, company_id)
    threshold = config.get("anomaly_threshold", 2.5)

    sales = await _get_sales_history(db, cid)
    if not sales:
        return {"message": "No sales data", "anomalies_detected": 0, "anomalies": []}

    grouped = _group_sales(sales)
    anomalies = []
    today = date.today()

    for key, history in grouped.items():
        product_id, customer_id, zone = key
        if len(history) < 4:
            continue

        history.sort(key=lambda x: x[0])
        values = [h[1] for h in history]

        # Check for no rotation (zero sales in last 30 days)
        recent = [v for h, v in history if h >= today - timedelta(days=30)]
        if recent and sum(recent) == 0:
            anom = AnomalyDetection(
                company_id=cid, product_id=uuid.UUID(product_id) if product_id else None,
                customer_id=uuid.UUID(customer_id) if customer_id else None, zone=zone,
                tipo="no_rotation", severity="warning",
                detected_date=today, expected_value=max(values),
                actual_value=0, deviation_pct=-100,
                details={"last_sale_date": str(history[-1][0])},
            )
            db.add(anom)
            anomalies.append(anom)
            continue

        if len(values) < 7:
            continue

        # Z-score anomaly detection on last 7 days
        recent_values = values[-7:]
        historical = values[:-7]
        if len(historical) < 7:
            historical = values

        hist_mean = statistics.mean(historical)
        hist_std = statistics.stdev(historical) if len(historical) >= 2 else hist_mean * 0.2

        for i, v in enumerate(recent_values):
            if hist_std > 0:
                z_score = (v - hist_mean) / hist_std
            else:
                z_score = 0

            if abs(z_score) > threshold:
                anom_type = "demand_spike" if z_score > 0 else "unexpected_drop"
                severity = "critical" if abs(z_score) > threshold * 1.5 else ("warning" if abs(z_score) > threshold else "info")
                deviation_pct = ((v - hist_mean) / hist_mean * 100) if hist_mean > 0 else 0

                existing = await db.execute(
                    select(AnomalyDetection).where(
                        AnomalyDetection.company_id == cid,
                        AnomalyDetection.product_id == uuid.UUID(product_id) if product_id else None,
                        AnomalyDetection.tipo == anom_type,
                        AnomalyDetection.detected_date == today - timedelta(days=(6 - i)),
                        AnomalyDetection.reviewed == False,
                    ).limit(1)
                )
                if existing.scalar_one_or_none():
                    continue

                anom = AnomalyDetection(
                    company_id=cid, product_id=uuid.UUID(product_id) if product_id else None,
                    customer_id=uuid.UUID(customer_id) if customer_id else None, zone=zone,
                    tipo=anom_type, severity=severity,
                    detected_date=today - timedelta(days=(6 - i)),
                    expected_value=round(hist_mean, 2),
                    actual_value=v,
                    deviation_pct=round(deviation_pct, 2),
                    z_score=round(z_score, 2),
                    details={
                        "hist_mean": round(hist_mean, 2),
                        "hist_std": round(hist_std, 2),
                        "recent_days": 7,
                    },
                )
                db.add(anom)
                anomalies.append(anom)

    await db.flush()
    for a in anomalies:
        await db.refresh(a)

    return {
        "message": "Anomaly detection complete",
        "anomalies_detected": len(anomalies),
        "anomalies": [_anomaly_to_dict(a) for a in anomalies],
    }


async def list_anomalies(
    db: AsyncSession, company_id: str, severity: Optional[str] = None,
    tipo: Optional[str] = None, reviewed: Optional[bool] = None,
    limit: int = 50,
) -> list[dict]:
    q = select(AnomalyDetection).where(
        AnomalyDetection.company_id == uuid.UUID(company_id)
    )
    if severity:
        q = q.where(AnomalyDetection.severity == severity)
    if tipo:
        q = q.where(AnomalyDetection.tipo == tipo)
    if reviewed is not None:
        q = q.where(AnomalyDetection.reviewed == reviewed)
    q = q.order_by(AnomalyDetection.created_at.desc()).limit(limit)
    result = await db.execute(q)
    return [_anomaly_to_dict(r) for r in result.scalars().all()]


async def review_anomaly(db: AsyncSession, anomaly_id: str, data: AnomalyReviewRequest, user_id: str) -> Optional[dict]:
    result = await db.execute(
        select(AnomalyDetection).where(AnomalyDetection.id == uuid.UUID(anomaly_id))
    )
    a = result.scalar_one_or_none()
    if not a:
        return None
    a.reviewed = data.reviewed
    a.reviewed_by = uuid.UUID(user_id)
    a.reviewed_at = datetime.now(timezone.utc)
    await db.flush()
    await db.refresh(a)
    return _anomaly_to_dict(a)


# ===== PURCHASE SUGGESTIONS =====

async def generate_purchase_suggestions(db: AsyncSession, company_id: str) -> dict:
    """Auto-generate purchase orders based on forecast + stock + lead time."""
    cid = uuid.UUID(company_id)
    config = await get_or_create_config(db, company_id)
    reorder_weeks = config.get("reorder_weeks", 2)
    safety_days = config.get("safety_stock_days", 7)
    markup_pct = config.get("default_markup_pct", 15.0)

    today = date.today()
    horizon_end = today + timedelta(days=reorder_weeks * 7 + safety_days)

    # Get all predictions in the horizon
    pred_result = await db.execute(
        select(ForecastPrediction).where(
            ForecastPrediction.company_id == cid,
            ForecastPrediction.forecast_date >= today,
            ForecastPrediction.forecast_date <= horizon_end,
            ForecastPrediction.is_override == False,
        )
    )
    predictions = pred_result.scalars().all()

    if not predictions:
        return {"message": "No forecasts available", "suggestions_generated": 0, "suggestions": []}

    # Aggregate by product
    product_demand = defaultdict(float)
    product_preds = defaultdict(list)
    for p in predictions:
        pid = str(p.product_id)
        product_demand[pid] += float(p.predicted_qty)
        product_preds[pid].append(p)

    # Get current stock for each product
    stock_map = await _get_current_stock(db, cid, list(product_demand.keys()))

    # Cantidad ya pedida y en camino (OCs abiertas) -- no sobre-pedir lo que ya viene
    pending_map = await _get_pending_po_qty(db, cid, list(product_demand.keys()))

    # Candidatos de proveedor por producto, con precio real y lead time real
    supplier_map = await _get_supplier_for_products(db, cid, list(product_demand.keys()))

    # Get cost for each product
    cost_map = await _get_product_costs(db, cid, list(product_demand.keys()))

    suggestions = []
    for pid_str, total_demand in product_demand.items():
        pid = uuid.UUID(pid_str)
        current_stock = stock_map.get(pid_str, 0)
        pending_qty = pending_map.get(pid_str, 0)
        effective_stock = current_stock + pending_qty
        cost = cost_map.get(pid_str, 0)
        candidates = supplier_map.get(pid_str, [])
        best = candidates[0] if candidates else None
        supplier_id = best["supplier_id"] if best else None
        lead_time = best["lead_time_dias"] if best else 7

        # Calculate quantity to order
        projected_during_lead = total_demand * (lead_time / (reorder_weeks * 7 + safety_days))
        safety_stock_qty = total_demand * (safety_days / (reorder_weeks * 7 + safety_days))
        suggested_qty = max(0, projected_during_lead + safety_stock_qty - effective_stock)
        stock_after_lead = effective_stock + suggested_qty - projected_during_lead

        if suggested_qty <= 0:
            continue

        expected_price = best["precio"] if best else (cost * (1 + markup_pct / 100) if cost > 0 else 0)
        confidence = 80.0 if best else 70.0  # mas confianza cuando hay proveedor real con precio

        sug = PurchaseSuggestion(
            company_id=cid,
            product_id=pid,
            supplier_id=uuid.UUID(supplier_id) if supplier_id else None,
            suggested_qty=round(suggested_qty, 2),
            suggested_date=today + timedelta(days=lead_time),
            expected_price=round(expected_price, 2) if expected_price > 0 else None,
            expected_total=round(expected_price * suggested_qty, 2) if expected_price > 0 else None,
            confidence_score=round(confidence, 1),
            forecast_demand=round(total_demand, 2),
            current_stock=current_stock,
            stock_after_lead=round(stock_after_lead, 2),
            lead_time_days=lead_time,
            supplier_candidates=candidates or None,
        )
        db.add(sug)
        suggestions.append(sug)

    await db.flush()
    for s in suggestions:
        await db.refresh(s)

    return {
        "message": "Purchase suggestions generated",
        "suggestions_generated": len(suggestions),
        "suggestions": [_suggestion_to_dict(s) for s in suggestions],
    }


async def list_purchase_suggestions(
    db: AsyncSession, company_id: str, status: Optional[str] = None,
    limit: int = 50,
) -> list[dict]:
    q = select(PurchaseSuggestion).where(
        PurchaseSuggestion.company_id == uuid.UUID(company_id)
    )
    if status:
        q = q.where(PurchaseSuggestion.status == status)
    q = q.order_by(PurchaseSuggestion.created_at.desc()).limit(limit)
    result = await db.execute(q)
    return [_suggestion_to_dict(r) for r in result.scalars().all()]


async def update_purchase_suggestion(db: AsyncSession, suggestion_id: str, data: PurchaseSuggestionUpdate) -> Optional[dict]:
    result = await db.execute(
        select(PurchaseSuggestion).where(PurchaseSuggestion.id == uuid.UUID(suggestion_id))
    )
    s = result.scalar_one_or_none()
    if not s:
        return None
    s.status = data.status
    if data.converted_order_id:
        s.converted_order_id = uuid.UUID(data.converted_order_id)
    if data.notes:
        s.notes = data.notes
    await db.flush()
    await db.refresh(s)
    return _suggestion_to_dict(s)


# ===== ACCURACY TRACKING =====

async def record_accuracy(db: AsyncSession, company_id: str) -> dict:
    """Compare forecast predictions with actual sales and compute accuracy metrics."""
    cid = uuid.UUID(company_id)
    today = date.today()

    # Get predictions that have past dates (completed)
    result = await db.execute(
        select(ForecastPrediction).where(
            ForecastPrediction.company_id == cid,
            ForecastPrediction.forecast_date < today,
            ForecastPrediction.is_override == False,
        ).limit(500)
    )
    predictions = result.scalars().all()

    if not predictions:
        return {"message": "No past predictions to evaluate", "records_created": 0}

    # Get actual sales for those periods
    sales_map = await _get_sales_by_date_product(db, cid)

    records = 0
    for pred in predictions:
        key = (str(pred.product_id), pred.forecast_date.isoformat())
        actual = sales_map.get(key, 0)
        if actual is None:
            continue

        predicted = float(pred.predicted_qty)
        actual_float = float(actual)
        error_abs = abs(predicted - actual_float)
        error_pct = (error_abs / actual_float * 100) if actual_float > 0 else (100 if predicted > 0 else 0)
        error_sq = error_abs ** 2

        # Check if record already exists
        existing = await db.execute(
            select(ForecastAccuracy).where(
                ForecastAccuracy.company_id == cid,
                ForecastAccuracy.product_id == pred.product_id,
                ForecastAccuracy.forecast_date == pred.forecast_date,
                ForecastAccuracy.modelo == pred.model_used,
            ).limit(1)
        )
        acc = existing.scalar_one_or_none()
        if acc:
            acc.actual_qty = actual_float
            acc.error_absolute = round(error_abs, 2)
            acc.error_pct = round(error_pct, 2)
            acc.error_squared = round(error_sq, 2)
        else:
            acc = ForecastAccuracy(
                company_id=cid, product_id=pred.product_id,
                customer_id=pred.customer_id, zone=pred.zone,
                forecast_date=pred.forecast_date,
                predicted_qty=predicted, actual_qty=actual_float,
                error_absolute=round(error_abs, 2),
                error_pct=round(error_pct, 2),
                error_squared=round(error_sq, 2),
                modelo=pred.model_used,
            )
            db.add(acc)
        records += 1

    await db.flush()
    return {"message": "Accuracy recorded", "records_created": records}


async def get_accuracy_summary(db: AsyncSession, company_id: str) -> dict:
    """Get overall forecast accuracy metrics."""
    cid = uuid.UUID(company_id)

    result = await db.execute(
        select(ForecastAccuracy).where(
            ForecastAccuracy.company_id == cid,
            ForecastAccuracy.actual_qty.isnot(None),
        )
    )
    records = result.scalars().all()

    if not records:
        return {
            "total_records": 0, "mape": None, "mae": None, "rmse": None,
            "accuracy_pct": None, "by_model": [], "trend": [],
        }

    errors_pct = [float(r.error_pct) for r in records if r.error_pct is not None]
    errors_abs = [float(r.error_absolute) for r in records if r.error_absolute is not None]
    errors_sq = [float(r.error_squared) for r in records if r.error_squared is not None]

    mape = statistics.mean(errors_pct) if errors_pct else None
    mae = statistics.mean(errors_abs) if errors_abs else None
    rmse = math.sqrt(statistics.mean(errors_sq)) if errors_sq else None
    accuracy = max(0, 100 - mape) if mape is not None else None

    # By model
    by_model = defaultdict(list)
    for r in records:
        model = r.modelo or "unknown"
        if r.error_pct is not None:
            by_model[model].append(float(r.error_pct))
    model_summary = [
        {"model": m, "mape": round(statistics.mean(v), 2), "count": len(v)}
        for m, v in by_model.items()
    ]

    # Monthly trend
    monthly = defaultdict(list)
    for r in records:
        month_key = r.forecast_date.strftime("%Y-%m") if hasattr(r.forecast_date, "strftime") else str(r.forecast_date)[:7]
        if r.error_pct is not None:
            monthly[month_key].append(float(r.error_pct))
    trend = [
        {"period": m, "mape": round(statistics.mean(v), 2), "mae": round(sum(errors_abs[i] for i in range(len(errors_abs)) if i < len(records) and records[i].forecast_date.strftime("%Y-%m") == m) / len(v), 2) if v else 0}
        for m, v in sorted(monthly.items())
    ]

    return {
        "total_records": len(records),
        "mape": round(mape, 2) if mape else None,
        "mae": round(mae, 2) if mae else None,
        "rmse": round(rmse, 2) if rmse else None,
        "accuracy_pct": round(accuracy, 2) if accuracy else None,
        "by_model": model_summary,
        "trend": trend,
    }


# ===== DASHBOARD =====

async def get_dashboard(db: AsyncSession, company_id: str) -> dict:
    cid = uuid.UUID(company_id)
    today = date.today()

    # Total products forecasted
    total_products = await db.execute(
        select(sa_func.count(sa_func.distinct(ForecastPrediction.product_id))).where(
            ForecastPrediction.company_id == cid,
        )
    )
    total_products_val = total_products.scalar() or 0

    # Total predictions
    total_preds = await db.execute(
        select(sa_func.count(ForecastPrediction.id)).where(
            ForecastPrediction.company_id == cid,
        )
    )
    total_preds_val = total_preds.scalar() or 0

    # Pending purchase suggestions
    pending_sugs = await db.execute(
        select(sa_func.count(PurchaseSuggestion.id)).where(
            PurchaseSuggestion.company_id == cid,
            PurchaseSuggestion.status.in_(["pending", "suggested"]),
        )
    )
    pending_sugs_val = pending_sugs.scalar() or 0

    # Active (unreviewed) anomalies
    active_anoms = await db.execute(
        select(sa_func.count(AnomalyDetection.id)).where(
            AnomalyDetection.company_id == cid,
            AnomalyDetection.reviewed == False,
        )
    )
    active_anoms_val = active_anoms.scalar() or 0

    # Overrides count
    total_overrides = await db.execute(
        select(sa_func.count(ForecastOverride.id)).where(
            ForecastOverride.company_id == cid,
        )
    )
    total_overrides_val = total_overrides.scalar() or 0

    # Accuracy
    accuracy = await get_accuracy_summary(db, company_id)

    # Upcoming purchase suggestions
    upcoming = await list_purchase_suggestions(db, company_id, status="suggested", limit=5)

    # Recent anomalies
    recent_anoms = await list_anomalies(db, company_id, limit=5)

    return {
        "total_products_forecasted": total_products_val,
        "total_predictions": total_preds_val,
        "pending_suggestions": pending_sugs_val,
        "active_anomalies": active_anoms_val,
        "overall_accuracy_pct": accuracy.get("accuracy_pct"),
        "total_overrides": total_overrides_val,
        "upcoming_purchase_suggestions": upcoming,
        "recent_anomalies": recent_anoms,
        "accuracy_trend": accuracy.get("trend", []),
    }


# ===== HELPERS =====

async def _get_sales_history(
    db: AsyncSession, company_id: uuid.UUID,
    product_ids: Optional[list[str]] = None,
    customer_ids: Optional[list[str]] = None,
    zones: Optional[list[str]] = None,
) -> list:
    """Get real sales history from the sales table for the last 365 days."""
    one_year_ago = date.today() - timedelta(days=365)

    q = select(
        SaleItem.product_id,
        Sale.customer_id,
        sa_func.date(Sale.fecha),
        sa_func.sum(case((or_(SaleItem.total < 0, Sale.tipo_comprobante == "notacredito"), -SaleItem.cantidad), else_=SaleItem.cantidad)).label("total_qty"),
    ).join(Sale, Sale.id == SaleItem.sale_id).where(
        Sale.company_id == company_id,
        Sale.fecha >= one_year_ago,
        Sale.estado.in_(VENTA_HECHA),
    )

    if product_ids:
        uuids = [uuid.UUID(p) for p in product_ids if p]
        q = q.where(SaleItem.product_id.in_(uuids))

    q = q.group_by(SaleItem.product_id, Sale.customer_id, sa_func.date(Sale.fecha))
    q = q.order_by(sa_func.date(Sale.fecha).asc())
    result = await db.execute(q)
    rows = result.all()
    return [
        (r[2], float(r[3]), str(r[0]), str(r[1]) if r[1] else None)
        for r in rows
    ]


def _group_sales(sales: list) -> dict:
    """Group sales by (product_id, customer_id, zone)."""
    grouped = defaultdict(list)
    for row in sales:
        d, qty, pid, cid = row
        key = (pid, cid, None)  # zone not available from sales
        grouped[key].append((d, qty))
    return dict(grouped)


async def _get_current_stock(
    db: AsyncSession, company_id: uuid.UUID, product_ids: list[str]
) -> dict[str, float]:
    """Get current stock from inventory for given products."""
    from api.src.inventory.models import Stock, Warehouse
    filas = await db.execute(
        select(Stock.product_id, sa_func.sum(Stock.cantidad)).where(
            Stock.product_id.in_([uuid.UUID(p) for p in product_ids]),
            Stock.warehouse_id.in_(select(Warehouse.id).where(Warehouse.company_id == company_id)),
        ).group_by(Stock.product_id)
    )
    return {p: 0.0 for p in product_ids} | {str(p): float(n or 0) for p, n in filas.all()}


async def _get_pending_po_qty(
    db: AsyncSession, company_id: uuid.UUID, product_ids: list[str]
) -> dict[str, float]:
    """Cantidad ya pedida y todavia no recibida (OCs abiertas), para no sobre-sugerir."""
    if not product_ids:
        return {}
    from api.src.purchases.models import PurchaseOrder, PurchaseOrderItem
    pids = [uuid.UUID(p) for p in product_ids]
    result = await db.execute(
        select(
            PurchaseOrderItem.product_id,
            sa_func.sum(PurchaseOrderItem.cantidad - PurchaseOrderItem.cantidad_recibida),
        )
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
        .where(
            PurchaseOrder.company_id == company_id,
            PurchaseOrder.estado.in_(["borrador", "enviada", "confirmada", "parcial"]),
            PurchaseOrderItem.product_id.in_(pids),
        )
        .group_by(PurchaseOrderItem.product_id)
    )
    return {str(pid): max(0.0, float(qty or 0)) for pid, qty in result.all()}


async def _get_supplier_for_products(
    db: AsyncSession, company_id: uuid.UUID, product_ids: list[str]
) -> dict[str, list[dict]]:
    """Candidatos de proveedor por producto, ordenados por mejor precio, con lead time real.

    Fuente de precio: ultimo precio en supplier_price_history por proveedor; si un producto no
    tiene historial de precios, se usa el ultimo precio pagado en una orden de compra real.
    Fuente de lead time: Supplier.plazo_entrega_promedio si esta configurado; si no, el promedio
    empirico real (fecha_entrega_real - fecha de la orden) sobre el historial de ese proveedor;
    si tampoco hay historial, 7 dias por defecto.
    """
    if not product_ids:
        return {}
    from api.src.purchases.models import Supplier, SupplierPriceHistory, PurchaseOrder, PurchaseOrderItem

    pids = [uuid.UUID(p) for p in product_ids]

    ph_result = await db.execute(
        select(
            SupplierPriceHistory.product_id, SupplierPriceHistory.supplier_id,
            SupplierPriceHistory.precio, SupplierPriceHistory.moneda, SupplierPriceHistory.fecha,
        ).where(
            SupplierPriceHistory.company_id == company_id,
            SupplierPriceHistory.product_id.in_(pids),
        )
    )
    latest_price: dict[tuple[str, str], tuple[float, str, object]] = {}
    products_with_history: set[str] = set()
    for pid, sid, precio, moneda, fecha in ph_result.all():
        key = (str(pid), str(sid))
        products_with_history.add(str(pid))
        if key not in latest_price or fecha > latest_price[key][2]:
            latest_price[key] = (float(precio), moneda or "PYG", fecha)

    missing_pids = [uuid.UUID(p) for p in product_ids if p not in products_with_history]
    if missing_pids:
        po_result = await db.execute(
            select(
                PurchaseOrderItem.product_id, PurchaseOrder.supplier_id,
                PurchaseOrderItem.precio_unitario, PurchaseOrder.moneda, PurchaseOrder.fecha,
            )
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
            .where(PurchaseOrder.company_id == company_id, PurchaseOrderItem.product_id.in_(missing_pids))
        )
        for pid, sid, precio, moneda, fecha in po_result.all():
            key = (str(pid), str(sid))
            if key not in latest_price or fecha > latest_price[key][2]:
                latest_price[key] = (float(precio), moneda or "PYG", fecha)

    if not latest_price:
        return {}

    supplier_ids = {uuid.UUID(sid) for _pid, sid in latest_price.keys()}
    sup_result = await db.execute(select(Supplier).where(Supplier.id.in_(supplier_ids)))
    suppliers = {str(s.id): s for s in sup_result.scalars().all()}

    suppliers_needing_empirical = [uuid.UUID(sid) for sid, s in suppliers.items() if not s.plazo_entrega_promedio]
    empirical_lead: dict[str, int] = {}
    if suppliers_needing_empirical:
        lt_result = await db.execute(
            select(PurchaseOrder.supplier_id, PurchaseOrder.fecha, PurchaseOrderItem.fecha_entrega_real)
            .join(PurchaseOrderItem, PurchaseOrderItem.purchase_order_id == PurchaseOrder.id)
            .where(
                PurchaseOrder.company_id == company_id,
                PurchaseOrder.supplier_id.in_(suppliers_needing_empirical),
                PurchaseOrderItem.fecha_entrega_real.isnot(None),
            )
        )
        lead_days_by_supplier: dict[str, list[int]] = defaultdict(list)
        for sid, order_fecha, entrega_real in lt_result.all():
            if order_fecha and entrega_real:
                days = (entrega_real - order_fecha.date()).days
                if days >= 0:
                    lead_days_by_supplier[str(sid)].append(days)
        empirical_lead = {sid: round(statistics.mean(days)) for sid, days in lead_days_by_supplier.items() if days}

    candidates_by_product: dict[str, list[dict]] = defaultdict(list)
    for (pid, sid), (precio, moneda, _fecha) in latest_price.items():
        sup = suppliers.get(sid)
        if not sup:
            continue
        lead = int(sup.plazo_entrega_promedio or empirical_lead.get(sid) or 7)
        candidates_by_product[pid].append({
            "supplier_id": sid, "nombre": sup.razon_social,
            "precio": precio, "moneda": moneda, "lead_time_dias": lead,
        })

    result_map: dict[str, list[dict]] = {}
    for pid, candidates in candidates_by_product.items():
        candidates.sort(key=lambda c: c["precio"])
        result_map[pid] = candidates[:3]
    return result_map


async def _get_product_costs(
    db: AsyncSession, company_id: uuid.UUID, product_ids: list[str]
) -> dict[str, float]:
    """Get cost for products from inventory/product tables."""
    cost_map = {}
    try:
        from api.src.products.models import Product
        for pid_str in product_ids:
            result = await db.execute(
                select(Product.costo_promedio).where(
                    Product.id == uuid.UUID(pid_str),
                    Product.company_id == company_id,
                ).limit(1)
            )
            cost = result.scalar()
            cost_map[pid_str] = float(cost) if cost else 0
    except Exception:
        pass
    return cost_map


async def _get_sales_by_date_product(
    db: AsyncSession, company_id: uuid.UUID
) -> dict[str, float]:
    """Get actual sales by (product_id, date) for accuracy comparison."""
    sales_map = {}
    try:
        from api.src.sales.models import Sale, SaleItem
        result = await db.execute(
            select(
                SaleItem.product_id,
                sa_func.date(Sale.fecha),
                sa_func.sum(case((or_(SaleItem.total < 0, Sale.tipo_comprobante == "notacredito"), -SaleItem.cantidad), else_=SaleItem.cantidad)),
            ).join(Sale, Sale.id == SaleItem.sale_id).where(
                Sale.company_id == company_id,
                Sale.estado.in_(["completado", "entregado", "facturado"]),
            ).group_by(SaleItem.product_id, sa_func.date(Sale.fecha))
        )
        for row in result.all():
            key = (str(row[0]), row[1].isoformat())
            sales_map[key] = float(row[2])
    except Exception:
        pass
    return sales_map


def _config_to_dict(c: ForecastConfig) -> dict:
    return {
        "id": str(c.id), "company_id": str(c.company_id),
        "model_type": c.model_type, "horizon_days": c.horizon_days,
        "seasonality_period": c.seasonality_period,
        "confidence_level": float(c.confidence_level),
        "min_history_days": c.min_history_days,
        "anomaly_threshold": float(c.anomaly_threshold),
        "reorder_weeks": c.reorder_weeks,
        "safety_stock_days": c.safety_stock_days,
        "default_markup_pct": float(c.default_markup_pct),
        "activo": c.activo,
        "created_at": c.created_at, "updated_at": c.updated_at,
    }


def _prediction_to_dict(p: ForecastPrediction) -> dict:
    return {
        "id": str(p.id), "company_id": str(p.company_id),
        "product_id": str(p.product_id), "customer_id": str(p.customer_id) if p.customer_id else None,
        "zone": p.zone, "forecast_date": p.forecast_date,
        "predicted_qty": float(p.predicted_qty),
        "confidence_lower": float(p.confidence_lower) if p.confidence_lower else None,
        "confidence_upper": float(p.confidence_upper) if p.confidence_upper else None,
        "confidence_score": float(p.confidence_score) if p.confidence_score else None,
        "model_used": p.model_used, "factors": p.factors,
        "is_override": p.is_override,
        "original_prediction": float(p.original_prediction) if p.original_prediction else None,
        "override_reason": p.override_reason, "created_at": p.created_at,
    }


def _override_to_dict(o: ForecastOverride) -> dict:
    return {
        "id": str(o.id), "company_id": str(o.company_id),
        "product_id": str(o.product_id),
        "customer_id": str(o.customer_id) if o.customer_id else None,
        "zone": o.zone, "forecast_date": o.forecast_date,
        "original_qty": float(o.original_qty),
        "adjusted_qty": float(o.adjusted_qty),
        "reason": o.reason, "created_by": str(o.created_by),
        "created_at": o.created_at,
    }


def _anomaly_to_dict(a: AnomalyDetection) -> dict:
    return {
        "id": str(a.id), "company_id": str(a.company_id),
        "product_id": str(a.product_id),
        "customer_id": str(a.customer_id) if a.customer_id else None,
        "zone": a.zone, "tipo": a.tipo, "severity": a.severity,
        "detected_date": a.detected_date,
        "expected_value": float(a.expected_value) if a.expected_value else None,
        "actual_value": float(a.actual_value) if a.actual_value else None,
        "deviation_pct": float(a.deviation_pct) if a.deviation_pct else None,
        "z_score": float(a.z_score) if a.z_score else None,
        "details": a.details, "reviewed": a.reviewed,
        "created_at": a.created_at,
    }


def _suggestion_to_dict(s: PurchaseSuggestion) -> dict:
    return {
        "id": str(s.id), "company_id": str(s.company_id),
        "product_id": str(s.product_id),
        "supplier_id": str(s.supplier_id) if s.supplier_id else None,
        "suggested_qty": float(s.suggested_qty),
        "suggested_date": s.suggested_date,
        "expected_price": float(s.expected_price) if s.expected_price else None,
        "expected_total": float(s.expected_total) if s.expected_total else None,
        "confidence_score": float(s.confidence_score) if s.confidence_score else None,
        "forecast_demand": float(s.forecast_demand) if s.forecast_demand else None,
        "current_stock": float(s.current_stock) if s.current_stock else None,
        "stock_after_lead": float(s.stock_after_lead) if s.stock_after_lead else None,
        "lead_time_days": s.lead_time_days, "status": s.status,
        "converted_order_id": str(s.converted_order_id) if s.converted_order_id else None,
        "notes": s.notes, "supplier_candidates": s.supplier_candidates,
        "created_at": s.created_at,
    }
