"""Shrinkage service — Loss Prevention and FEFO analysis backed strictly by real DB records."""

from datetime import date, datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.common.money import gs
from api.src.inventory.models import StockLot
from api.src.products.models import Product


# ── Dashboard & KPIs Reales ──────────────────────────────────────────────

CAUSAS = (("caducidad_vencimiento", ("venc", "caduc")), ("rotura_manipulacion", ("rotura", "daño", "averia", "avería")),
          ("deshidratacion_frio", ("deshidrat", "frío", "frio")))


def causa_de(texto: str) -> str:
    """Causa segun el motivo declarado o el deposito de bajas del que salio."""
    t = (texto or "").lower()
    return next((c for c, claves in CAUSAS if any(k in t for k in claves)), "perdida_desconocida")


async def get_dashboard(db: AsyncSession, company_id: str, fecha_desde: str, fecha_hasta: str) -> dict:
    """Perdidas del periodo, solo de movimientos reales (06-15): las mermas y las bajas de los depositos de vencidos y averiados."""
    p = {"c": UUID(str(company_id)), "d": date.fromisoformat(fecha_desde), "h": date.fromisoformat(fecha_hasta) + timedelta(days=1)}
    dia = "AT TIME ZONE 'America/Asuncion'"
    total_ventas = int((await db.execute(text(f"""
        SELECT COALESCE(SUM(total), 0) FROM sales WHERE company_id = :c AND estado NOT IN ('anulado', 'anulada', 'cancelado')
          AND fecha >= CAST(:d AS date)::timestamp {dia} AND fecha < CAST(:h AS date)::timestamp {dia}"""), p)).scalar() or 0)
    total_inv = int((await db.execute(text("""
        SELECT COALESCE(SUM(CEIL(s.cantidad * COALESCE(NULLIF(p.costo_promedio, 0), NULLIF(p.ultimo_costo, 0), s.costo_unitario, 0))), 0)
        FROM stock s JOIN products p ON p.id = s.product_id
        WHERE p.company_id = :c AND p.activo AND p.tipo <> 'servicio' AND s.cantidad > 0"""), {"c": p["c"]})).scalar() or 0)
    filas = (await db.execute(text(f"""
        SELECT (m.created_at {dia})::date AS dia, w.nombre AS deposito, m.referencia_id, a.codigo, u.nombre AS responsable, m.motivo,
               COALESCE(cat.nombre, 'Sin categoría') AS categoria, m.product_id, CEIL(-m.cantidad * COALESCE(m.costo_unitario, 0)) AS monto
        FROM inventory_movements m JOIN warehouses w ON w.id = m.warehouse_id
             LEFT JOIN products p ON p.id = m.product_id LEFT JOIN product_categories cat ON cat.id = COALESCE(p.categoria_id, p.category_id)
             LEFT JOIN inventory_adjustments a ON a.id = m.referencia_id LEFT JOIN users u ON u.id = m.user_id
        WHERE m.company_id = :c AND m.cantidad < 0
          AND m.created_at >= CAST(:d AS date)::timestamp {dia} AND m.created_at < CAST(:h AS date)::timestamp {dia}
          AND (m.tipo IN ('merma', 'baja', 'descarte') OR m.motivo ILIKE '%merma%'
               OR (m.tipo = 'ajuste' AND (w.nombre ILIKE '%vencid%' OR w.nombre ILIKE '%averiad%')))
        ORDER BY 1 DESC"""), p)).all()

    causas = {c: 0 for c in (*(c for c, _ in CAUSAS), "perdida_desconocida")}
    categorias: dict = {}
    bajas: dict = {}
    for f in filas:
        monto = gs(f.monto or 0)
        causas[causa_de(f"{f.motivo} {f.deposito}")] += monto
        categorias[f.categoria] = categorias.get(f.categoria, 0) + monto
        b = bajas.setdefault((f.dia, f.deposito, f.referencia_id), {
            "numero": f.codigo or "—", "fecha": f.dia.strftime("%d/%m/%Y"), "deposito": f.deposito,
            "responsable": f.responsable or "—", "productos": set(), "total_gs": 0})
        b["productos"].add(f.product_id)
        b["total_gs"] += monto
    merma = sum(causas.values())
    pct = lambda n, sobre: round(n * 100 / sobre, 2) if sobre > 0 else 0
    return {
        "periodo": {"desde": fecha_desde, "hasta": fecha_hasta},
        "kpis": {"merma_total_gs": merma, "merma_tasa_pct": pct(merma, total_ventas), "tasa_meta_pct": 2.0,
                 "total_ventas_gs": total_ventas, "total_inventario_costo_gs": total_inv},
        "descomposicion": {c: {"monto": n, "pct": pct(n, merma)} for c, n in causas.items()},
        "categorias_criticas": [{"category": c, "monto_merma_gs": n, "pct": pct(n, merma)}
                                for c, n in sorted(categorias.items(), key=lambda x: -x[1])],
        "bajas": [{**b, "productos": len(b["productos"])} for b in bajas.values()],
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
