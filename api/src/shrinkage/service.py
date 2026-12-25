"""Shrinkage service — Loss Prevention and FEFO analysis backed strictly by real DB records."""

from datetime import date, datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy import func as sa_func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.inventory.models import InventoryMovement, Stock, StockLot, Warehouse
from api.src.products.models import Product
from api.src.sales.models import Sale


# ── Dashboard & KPIs Reales ──────────────────────────────────────────────

async def get_dashboard(db: AsyncSession, company_id: str, fecha_desde: str, fecha_hasta: str) -> dict:
    c_uuid = UUID(company_id) if isinstance(company_id, str) else company_id

    # 1. Total ventas registradas
    ventas_res = await db.execute(
        select(sa_func.coalesce(sa_func.sum(Sale.total), 0)).where(Sale.company_id == c_uuid)
    )
    total_ventas = float(ventas_res.scalar() or 0)

    # 2. Total valor de inventario real (stock * costo_unitario)
    inv_res = await db.execute(
        select(
            sa_func.coalesce(
                sa_func.sum(Stock.cantidad * sa_func.coalesce(Stock.costo_unitario, 0)),
                0,
            )
        )
        .join(Warehouse, Warehouse.id == Stock.warehouse_id)
        .where(Warehouse.company_id == c_uuid)
    )
    total_inv = float(inv_res.scalar() or 0)

    # 3. Mermas reales registradas en inventory_movements
    merma_res = await db.execute(
        select(
            sa_func.coalesce(
                sa_func.sum(
                    sa_func.abs(InventoryMovement.cantidad)
                    * sa_func.coalesce(InventoryMovement.costo_unitario, 0)
                ),
                0,
            )
        ).where(
            InventoryMovement.company_id == c_uuid,
            or_(
                InventoryMovement.tipo.in_(["merma", "baja", "descarte"]),
                InventoryMovement.motivo.ilike("%merma%"),
            ),
        )
    )
    merma_total = float(merma_res.scalar() or 0)
    merma_pct = round((merma_total / total_ventas) * 100, 2) if (merma_total > 0 and total_ventas > 0) else 0.0

    # Sin mermas registradas: todos los desgloses en 0 (sin porcentajes inventados).
    return {
        "periodo": {"desde": fecha_desde, "hasta": fecha_hasta},
        "kpis": {
            "merma_total_gs": merma_total,
            "merma_tasa_pct": merma_pct,
            "tasa_meta_pct": 2.0,
            "total_ventas_gs": total_ventas,
            "total_inventario_costo_gs": total_inv,
            "ahorro_prevencion_gs": 0.0,
        },
        "descomposicion": {
            "caducidad_vencimiento": {"monto": 0.0, "pct": 0},
            "rotura_manipulacion": {"monto": 0.0, "pct": 0},
            "deshidratacion_frio": {"monto": 0.0, "pct": 0},
            "perdida_desconocida": {"monto": 0.0, "pct": 0},
        },
        "categorias_criticas": [],
    }


# ── Alertas FEFO Reales (solo lotes con vencimiento real) ────────────────

async def list_alerts(db: AsyncSession, company_id: str, status: Optional[str] = None) -> list[dict]:
    c_uuid = UUID(company_id) if isinstance(company_id, str) else company_id
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=30)

    res = await db.execute(
        select(StockLot, Product)
        .join(Product, Product.id == StockLot.product_id)
        .where(
            StockLot.company_id == c_uuid,
            StockLot.cantidad_disponible > 0,
            StockLot.fecha_vencimiento.is_not(None),
            StockLot.fecha_vencimiento <= horizon,
        )
        .order_by(StockLot.fecha_vencimiento.asc())
        .limit(50)
    )
    today = date.today()
    alerts = []
    for lot, prod in res.all():
        vto_date = lot.fecha_vencimiento.date() if isinstance(lot.fecha_vencimiento, datetime) else lot.fecha_vencimiento
        days = (vto_date - today).days
        costo = float(lot.costo_unitario or 0)
        qty = int(lot.cantidad_disponible or 0)
        alerts.append({
            "id": str(lot.id),
            "product_id": str(prod.id),
            "product_nombre": prod.nombre,
            "sku": prod.sku,
            "lote": lot.referencia or str(lot.id)[:8],
            "fecha_vencimiento": vto_date.strftime("%d/%m/%Y"),
            "dias_restantes": days,
            "stock_gondola": qty,
            "costo_unitario": costo,
            "valor_riesgo_gs": qty * costo,
            "accion_sugerida": "Revisar lote próximo a vencer",
            "urgencia": "alta" if days <= 7 else "media",
        })
    return alerts


# ── Recomendaciones Inteligentes (sin datos ficticios) ───────────────────

async def list_recommendations(db: AsyncSession, company_id: str) -> list[dict]:
    return []
