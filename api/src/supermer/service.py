"""Supermarket service — production, perishables, waste, forecasting"""

from typing import Optional
from datetime import datetime, date, timedelta
from decimal import Decimal
from uuid import UUID
import json
import logging

from sqlalchemy import select, delete, func as sa_func, and_, or_, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

logger = logging.getLogger(__name__)

from api.src.supermer.models import (
    ProductionRecipe, ProductionRecipeItem, ProductionOrder, ProductionBatch,
    WasteLog, PerishableConfig, MarkdownLog, PurchaseForecast, PurchaseSuggestion,
    ButcheryTemplate, ButcheryTemplateCut,
    BakeryDailyPlan, BakeryPlanItem,
    ReceiveBatch, FreshnessAudit, SupplierScorecard,
    ProductionOrderStatus, WasteType, WasteStatus, ForecastStatus,
    ReceiveQualityGrade, FreshnessGrade,
)
from api.src.supermer.schemas import (
    RecipeCreate, RecipeUpdate, ProductionOrderCreate, ProductionOrderUpdate,
    ProductionBatchCreate, WasteLogCreate, PerishableConfigCreate,
    MarkdownLogCreate, PurchaseSuggestionCreate, PurchaseSuggestionUpdate,
    ReceiveBatchCreate, FreshnessAuditCreate, ForecastEnhanceInput,
    ButcheryTemplateUpdate, ProduceDirectInput, BakeryQuickBatchInput,
)
from api.src.products.models import Product
from api.src.inventory.models import Warehouse, Stock, InventoryMovement


# ============================================================
# HELPERS
# ============================================================

async def _get_product_name(db: AsyncSession, product_id: UUID) -> Optional[str]:
    r = await db.execute(select(Product.nombre).where(Product.id == product_id))
    row = r.scalar_one_or_none()
    return str(row) if row else None


async def _get_product_info(db: AsyncSession, product_id: UUID) -> dict:
    r = await db.execute(select(Product).where(Product.id == product_id))
    p = r.scalar_one_or_none()
    if not p:
        return {}
    return {
        "producto_nombre": p.nombre,
        "producto_sku": p.sku,
        "producto_codigo_barra": p.codigo_barra,
        "plu_balanza": p.plu_balanza,
        "precio_venta": p.precio_venta,
    }


async def _get_user_name(db: AsyncSession, user_id: UUID) -> Optional[str]:
    from api.src.auth.models import User
    r = await db.execute(select(User.nombre).where(User.id == user_id))
    row = r.scalar_one_or_none()
    return str(row) if row else None


def _end_of_day(hasta: Optional[datetime]) -> Optional[datetime]:
    """Un filtro de rango "hasta" que llega como fecha pura (sin hora, ej.
    "2026-09-14" desde un <input type=date>) se parsea a medianoche -- un
    `fecha <= hasta` con eso excluye todo lo cargado ese mismo día después de
    las 00:00. Si no trae hora, se empuja al último instante del día."""
    if hasta is None:
        return None
    if hasta.time() == datetime.min.time():
        return hasta + timedelta(days=1) - timedelta(microseconds=1)
    return hasta


async def _get_supplier_name(db: AsyncSession, supplier_id: UUID) -> Optional[str]:
    from api.src.purchases.models import Supplier
    r = await db.execute(select(Supplier.razon_social).where(Supplier.id == supplier_id))
    row = r.scalar_one_or_none()
    return str(row) if row else None


# ============================================================
# RECIPES (BOM)
# ============================================================

async def _build_recipe_dict(db: AsyncSession, rec: ProductionRecipe) -> dict:
    pt_r = await db.execute(select(Product).where(Product.id == rec.producto_terminado_id))
    pt = pt_r.scalar_one_or_none()

    dep_orig_nombre = None
    if rec.deposito_origen_id:
        w_orig = await db.get(Warehouse, rec.deposito_origen_id)
        if w_orig:
            dep_orig_nombre = w_orig.nombre

    dep_dest_nombre = None
    if rec.deposito_destino_id:
        w_dest = await db.get(Warehouse, rec.deposito_destino_id)
        if w_dest:
            dep_dest_nombre = w_dest.nombre

    items_q = select(ProductionRecipeItem).where(ProductionRecipeItem.receta_id == rec.id)
    items_r = await db.execute(items_q)
    items = items_r.scalars().all()

    items_res = []
    costo_total_acumulado = Decimal("0")

    for it in items:
        p_r = await db.execute(select(Product).where(Product.id == it.producto_id))
        p = p_r.scalar_one_or_none()

        costo_unit = Decimal("0")
        p_nombre = "Desconocido"
        p_sku = ""
        stock_disp = Decimal("0")

        if p:
            p_nombre = p.nombre
            p_sku = p.sku or ""
            costo_unit = Decimal(str(p.costo_promedio or p.ultimo_costo or 0))

        subtotal = Decimal(str(it.cantidad)) * costo_unit
        costo_total_acumulado += subtotal

        if rec.deposito_origen_id:
            stk_r = await db.execute(
                select(Stock.cantidad).where(
                    Stock.warehouse_id == rec.deposito_origen_id,
                    Stock.product_id == it.producto_id
                )
            )
            val = stk_r.scalar_one_or_none()
            if val is not None:
                stock_disp = Decimal(str(val))

        items_res.append({
            "id": it.id,
            "receta_id": it.receta_id,
            "producto_id": it.producto_id,
            "cantidad": it.cantidad,
            "unidad_medida": it.unidad_medida,
            "es_opcional": it.es_opcional,
            "producto_nombre": p_nombre,
            "producto_sku": p_sku,
            "costo_unitario": costo_unit,
            "subtotal_costo": subtotal,
            "stock_disponible": stock_disp,
        })

    pt_precio_venta = Decimal(str(pt.precio_venta or 0)) if pt else Decimal("0")
    costo_unitario_estimado = Decimal("0")
    if rec.cantidad_esperada and Decimal(str(rec.cantidad_esperada)) > 0:
        costo_unitario_estimado = costo_total_acumulado / Decimal(str(rec.cantidad_esperada))

    margen_monto = pt_precio_venta - costo_unitario_estimado
    margen_pct = Decimal("0")
    if pt_precio_venta > 0:
        margen_pct = (margen_monto / pt_precio_venta) * 100

    return {
        **{c.name: getattr(rec, c.name) for c in rec.__table__.columns},
        "deposito_origen_nombre": dep_orig_nombre,
        "deposito_destino_nombre": dep_dest_nombre,
        "producto_terminado_nombre": pt.nombre if pt else None,
        "producto_terminado_sku": pt.sku if pt else None,
        "producto_terminado_precio_venta": pt_precio_venta,
        "costo_total_estimado": costo_total_acumulado,
        "costo_unitario_estimado": costo_unitario_estimado,
        "margen_estimado_monto": margen_monto,
        "margen_estimado_pct": round(margen_pct, 1),
        "items": items_res,
    }


async def list_recipes(
    db: AsyncSession, company_id: str, area: Optional[str] = None,
    activa: Optional[bool] = None, limit: int = 100, offset: int = 0,
) -> list[dict]:
    q = select(ProductionRecipe).where(ProductionRecipe.company_id == company_id)
    if area:
        q = q.where(ProductionRecipe.area == area)
    if activa is not None:
        q = q.where(ProductionRecipe.activa == activa)
    q = q.order_by(ProductionRecipe.nombre).limit(limit).offset(offset)
    r = await db.execute(q)
    recipes = r.scalars().all()

    return [await _build_recipe_dict(db, rec) for rec in recipes]


async def get_recipe(db: AsyncSession, recipe_id: str) -> Optional[dict]:
    r = await db.execute(select(ProductionRecipe).where(ProductionRecipe.id == recipe_id))
    rec = r.scalar_one_or_none()
    if not rec:
        return None
    return await _build_recipe_dict(db, rec)


async def create_recipe(db: AsyncSession, company_id: str, data: RecipeCreate) -> dict:
    rec = ProductionRecipe(
        company_id=company_id,
        area=data.area,
        nombre=data.nombre,
        descripcion=data.descripcion,
        producto_terminado_id=data.producto_terminado_id,
        cantidad_esperada=data.cantidad_esperada,
        unidad_medida=data.unidad_medida,
        rendimiento_esperado=data.rendimiento_esperado,
        deposito_origen_id=data.deposito_origen_id,
        deposito_destino_id=data.deposito_destino_id,
    )
    db.add(rec)
    await db.flush()
    for item in data.items:
        ri = ProductionRecipeItem(
            receta_id=rec.id,
            producto_id=item.producto_id,
            cantidad=item.cantidad,
            unidad_medida=item.unidad_medida,
            es_opcional=item.es_opcional,
        )
        db.add(ri)
    await db.commit()
    return await get_recipe(db, str(rec.id))


async def update_recipe(db: AsyncSession, recipe_id: str, data: RecipeUpdate) -> Optional[dict]:
    r = await db.execute(select(ProductionRecipe).where(ProductionRecipe.id == recipe_id))
    rec = r.scalar_one_or_none()
    if not rec:
        return None
    update_data = data.model_dump(exclude_unset=True, exclude={"items"})
    for key, val in update_data.items():
        setattr(rec, key, val)
    if data.items is not None:
        await db.execute(delete(ProductionRecipeItem).where(ProductionRecipeItem.receta_id == rec.id))
        for item in data.items:
            ri = ProductionRecipeItem(
                receta_id=rec.id,
                producto_id=item.producto_id,
                cantidad=item.cantidad,
                unidad_medida=item.unidad_medida,
                es_opcional=item.es_opcional,
            )
            db.add(ri)
    await db.commit()
    return await get_recipe(db, recipe_id)


async def delete_recipe(db: AsyncSession, recipe_id: str) -> bool:
    r = await db.execute(select(ProductionRecipe).where(ProductionRecipe.id == recipe_id))
    rec = r.scalar_one_or_none()
    if not rec:
        return False
    await db.execute(delete(ProductionRecipeItem).where(ProductionRecipeItem.receta_id == rec.id))
    await db.delete(rec)
    await db.commit()
    return True


# ============================================================
# PRODUCTION ORDERS & EXECUTION
# ============================================================

async def _build_order_dict(db: AsyncSession, o: ProductionOrder) -> dict:
    rec_nombre = None
    pt_nombre = None
    if o.receta_id:
        rec = await db.get(ProductionRecipe, o.receta_id)
        if rec:
            rec_nombre = rec.nombre
            if rec.producto_terminado_id:
                pt_nombre = await _get_product_name(db, rec.producto_terminado_id)

    resp_nombre = None
    if o.responsable_id:
        resp_nombre = await _get_user_name(db, o.responsable_id)

    dep_orig_nombre = None
    if o.deposito_origen_id:
        w_orig = await db.get(Warehouse, o.deposito_origen_id)
        if w_orig:
            dep_orig_nombre = w_orig.nombre

    dep_dest_nombre = None
    if o.deposito_destino_id:
        w_dest = await db.get(Warehouse, o.deposito_destino_id)
        if w_dest:
            dep_dest_nombre = w_dest.nombre

    return {
        **{c.name: getattr(o, c.name) for c in o.__table__.columns},
        "receta_nombre": rec_nombre,
        "producto_terminado_nombre": pt_nombre,
        "responsable_nombre": resp_nombre,
        "deposito_origen_nombre": dep_orig_nombre,
        "deposito_destino_nombre": dep_dest_nombre,
    }


async def list_orders(
    db: AsyncSession, company_id: str, area: Optional[str] = None,
    estado: Optional[str] = None, desde: Optional[datetime] = None,
    hasta: Optional[datetime] = None, limit: int = 100, offset: int = 0,
) -> list[dict]:
    q = select(ProductionOrder).where(ProductionOrder.company_id == company_id)
    if area:
        q = q.where(ProductionOrder.area == area)
    if estado:
        q = q.where(ProductionOrder.estado == estado)
    if desde:
        q = q.where(ProductionOrder.created_at >= desde)
    if hasta:
        q = q.where(ProductionOrder.created_at <= _end_of_day(hasta))
    q = q.order_by(ProductionOrder.created_at.desc()).limit(limit).offset(offset)
    r = await db.execute(q)
    orders = r.scalars().all()

    return [await _build_order_dict(db, o) for o in orders]


async def get_order(db: AsyncSession, order_id: str) -> Optional[dict]:
    r = await db.execute(select(ProductionOrder).where(ProductionOrder.id == order_id))
    o = r.scalar_one_or_none()
    if not o:
        return None
    return await _build_order_dict(db, o)


async def create_order(db: AsyncSession, company_id: str, data: ProductionOrderCreate) -> dict:
    rec_r = await db.execute(select(ProductionRecipe).where(ProductionRecipe.id == data.receta_id))
    rec = rec_r.scalar_one_or_none()
    if not rec:
        raise ValueError("Receta no encontrada")
    o = ProductionOrder(
        company_id=company_id,
        receta_id=data.receta_id,
        area=rec.area,
        cantidad_objetivo=data.cantidad_objetivo,
        estado="planificada",
        deposito_origen_id=data.deposito_origen_id or rec.deposito_origen_id,
        deposito_destino_id=data.deposito_destino_id or rec.deposito_destino_id,
        lote_codigo=data.lote_codigo,
        fecha_inicio=data.fecha_inicio or datetime.utcnow(),
        fecha_vencimiento=data.fecha_vencimiento,
        responsable_id=data.responsable_id,
        notas=data.notas,
    )
    db.add(o)
    await db.commit()
    return await get_order(db, str(o.id))


async def update_order(db: AsyncSession, order_id: str, data: ProductionOrderUpdate) -> Optional[dict]:
    r = await db.execute(select(ProductionOrder).where(ProductionOrder.id == order_id))
    o = r.scalar_one_or_none()
    if not o:
        return None
    update_data = data.model_dump(exclude_unset=True)
    for key, val in update_data.items():
        setattr(o, key, val)
    await db.commit()
    return await get_order(db, order_id)


async def complete_order(
    db: AsyncSession, order_id: str, producto_obtenido: Decimal,
    insumos_usados: Optional[dict] = None, costo_unitario: Optional[Decimal] = None,
    fecha_vencimiento: Optional[date] = None, lote_codigo: Optional[str] = None,
    user_id: Optional[UUID] = None,
) -> Optional[dict]:
    r = await db.execute(select(ProductionOrder).where(ProductionOrder.id == order_id))
    o = r.scalar_one_or_none()
    if not o:
        return None

    rec = await db.get(ProductionRecipe, o.receta_id) if o.receta_id else None
    target_product_id = rec.producto_terminado_id if rec else None

    o.estado = "completada"
    o.fecha_fin = datetime.utcnow()
    o.producto_obtenido = producto_obtenido
    if lote_codigo:
        o.lote_codigo = lote_codigo
    if fecha_vencimiento:
        o.fecha_vencimiento = fecha_vencimiento

    if o.cantidad_objetivo and producto_obtenido > 0:
        o.rendimiento_real = (producto_obtenido / o.cantidad_objetivo) * 100

    # 1. Deduct raw materials from source warehouse
    dep_origen = o.deposito_origen_id or (rec.deposito_origen_id if rec else None)
    costo_total_insumos = Decimal("0")

    if rec and dep_origen:
        items_q = select(ProductionRecipeItem).where(ProductionRecipeItem.receta_id == rec.id)
        items_r = await db.execute(items_q)
        recipe_items = items_r.scalars().all()

        ratio = (Decimal(str(producto_obtenido)) / Decimal(str(rec.cantidad_esperada))) if (rec.cantidad_esperada and Decimal(str(rec.cantidad_esperada)) > 0) else Decimal("1")

        for it in recipe_items:
            cant_usada = Decimal(str(it.cantidad)) * ratio
            if insumos_usados and str(it.producto_id) in insumos_usados:
                cant_usada = Decimal(str(insumos_usados[str(it.producto_id)]))

            p = await db.get(Product, it.producto_id)
            c_unit = Decimal(str((p.costo_promedio or p.ultimo_costo or 0) if p else 0))
            costo_total_insumos += cant_usada * c_unit

            # Stock update
            stk_r = await db.execute(
                select(Stock).where(
                    Stock.warehouse_id == dep_origen,
                    Stock.product_id == it.producto_id
                )
            )
            stock_row = stk_r.scalar_one_or_none()
            stk_actual = Decimal(str(stock_row.cantidad)) if stock_row else Decimal("0")
            nuevo_stk = max(Decimal("0"), stk_actual - cant_usada)

            if stock_row:
                stock_row.cantidad = int(round(nuevo_stk))
            else:
                stock_row = Stock(warehouse_id=dep_origen, product_id=it.producto_id, cantidad=int(round(nuevo_stk)), costo_unitario=c_unit)
                db.add(stock_row)

            mov = InventoryMovement(
                company_id=o.company_id,
                warehouse_id=dep_origen,
                product_id=it.producto_id,
                tipo="salida_produccion",
                cantidad=-int(round(cant_usada)),
                costo_unitario=c_unit,
                referencia_type="supermer_production_order",
                referencia_id=o.id,
                motivo=f"Consumo producción: {rec.nombre} (Orden #{str(o.id)[:8]})",
                user_id=user_id or o.responsable_id,
            )
            db.add(mov)

    # 2. Calculate final unit cost
    calculated_costo_unit = costo_unitario
    if not calculated_costo_unit and producto_obtenido > 0 and costo_total_insumos > 0:
        calculated_costo_unit = costo_total_insumos / Decimal(str(producto_obtenido))

    # 3. Add finished product to destination warehouse
    dep_destino = o.deposito_destino_id or (rec.deposito_destino_id if rec else None)
    if target_product_id and dep_destino and producto_obtenido > 0:
        stk_dest_r = await db.execute(
            select(Stock).where(
                Stock.warehouse_id == dep_destino,
                Stock.product_id == target_product_id
            )
        )
        stock_dest = stk_dest_r.scalar_one_or_none()
        stk_dest_actual = Decimal(str(stock_dest.cantidad)) if stock_dest else Decimal("0")
        nuevo_stk_dest = stk_dest_actual + Decimal(str(producto_obtenido))

        if stock_dest:
            stock_dest.cantidad = int(round(nuevo_stk_dest))
            if calculated_costo_unit:
                stock_dest.costo_unitario = calculated_costo_unit
        else:
            stock_dest = Stock(
                warehouse_id=dep_destino,
                product_id=target_product_id,
                cantidad=int(round(nuevo_stk_dest)),
                costo_unitario=calculated_costo_unit or Decimal("0")
            )
            db.add(stock_dest)

        mov_dest = InventoryMovement(
            company_id=o.company_id,
            warehouse_id=dep_destino,
            product_id=target_product_id,
            tipo="entrada_produccion",
            cantidad=int(round(producto_obtenido)),
            costo_unitario=calculated_costo_unit or Decimal("0"),
            referencia_type="supermer_production_order",
            referencia_id=o.id,
            motivo=f"Alta producto terminado: {rec.nombre if rec else ''} (Orden #{str(o.id)[:8]})",
            user_id=user_id or o.responsable_id,
        )
        db.add(mov_dest)

    # 4. Create batch
    batch = ProductionBatch(
        company_id=o.company_id,
        orden_id=o.id,
        producto_id=target_product_id,
        cantidad_obtenida=producto_obtenido,
        fecha_vencimiento=fecha_vencimiento or (date.today() + timedelta(days=7)),
        lote_codigo=lote_codigo or o.lote_codigo or f"LOT-{datetime.utcnow().strftime('%Y%m%d%H%M')}",
        costo_unitario=calculated_costo_unit,
    )
    db.add(batch)

    await db.commit()
    return await get_order(db, order_id)


async def produce_batch_direct(
    db: AsyncSession, company_id: str, data: ProduceDirectInput, user_id: Optional[UUID] = None
) -> dict:
    rec_r = await db.execute(select(ProductionRecipe).where(ProductionRecipe.id == data.receta_id))
    rec = rec_r.scalar_one_or_none()
    if not rec:
        raise ValueError("Receta no encontrada")

    o = ProductionOrder(
        company_id=company_id,
        receta_id=rec.id,
        area=rec.area,
        cantidad_objetivo=data.cantidad_producir,
        estado="planificada",
        deposito_origen_id=data.deposito_origen_id or rec.deposito_origen_id,
        deposito_destino_id=data.deposito_destino_id or rec.deposito_destino_id,
        lote_codigo=data.lote_codigo,
        fecha_inicio=datetime.utcnow(),
        fecha_vencimiento=data.fecha_vencimiento,
        responsable_id=user_id,
        notas=data.notas,
    )
    db.add(o)
    await db.flush()

    return await complete_order(
        db=db,
        order_id=str(o.id),
        producto_obtenido=data.cantidad_producir,
        fecha_vencimiento=data.fecha_vencimiento,
        lote_codigo=data.lote_codigo,
        user_id=user_id,
    )


# ============================================================
# WASTE LOGS
# ============================================================

async def list_waste(
    db: AsyncSession, company_id: str, area: Optional[str] = None,
    tipo_merma: Optional[str] = None, estado: Optional[str] = None,
    desde: Optional[datetime] = None,
    hasta: Optional[datetime] = None, limit: int = 100, offset: int = 0,
) -> list[dict]:
    q = select(WasteLog).where(WasteLog.company_id == company_id)
    if area:
        q = q.where(WasteLog.area == area)
    if tipo_merma:
        q = q.where(WasteLog.tipo_merma == tipo_merma)
    if estado:
        q = q.where(WasteLog.estado == estado)
    if desde:
        q = q.where(WasteLog.fecha >= desde)
    if hasta:
        q = q.where(WasteLog.fecha <= _end_of_day(hasta))
    q = q.order_by(WasteLog.fecha.desc()).limit(limit).offset(offset)
    r = await db.execute(q)
    logs = r.scalars().all()

    result = []
    for w in logs:
        prod_nombre = await _get_product_name(db, w.producto_id)
        registrado_nombre = await _get_user_name(db, w.registrado_por) if w.registrado_por else None
        aprobado_nombre = await _get_user_name(db, w.aprobado_por) if w.aprobado_por else None
        result.append({
            **{c.name: getattr(w, c.name) for c in w.__table__.columns},
            "producto_nombre": prod_nombre,
            "registrado_por_nombre": registrado_nombre,
            "aprobado_por_nombre": aprobado_nombre,
        })
    return result


async def get_waste_by_area(
    db: AsyncSession, company_id: str, desde: Optional[datetime] = None,
    hasta: Optional[datetime] = None, estado: Optional[str] = "aprobada",
) -> list[dict]:
    # Por default solo cuenta mermas ya aprobadas: son las únicas que
    # representan una pérdida real y confirmada (una "pendiente" todavía
    # puede ser rechazada por el Gerente y nunca salir de stock).
    q = select(
        WasteLog.area,
        sa_func.sum(WasteLog.cantidad).label("total_cantidad"),
        sa_func.sum(WasteLog.costo_total).label("total_costo"),
        sa_func.count(WasteLog.id).label("cantidad_ordenes"),
    ).where(WasteLog.company_id == company_id)
    if estado:
        q = q.where(WasteLog.estado == estado)
    if desde:
        q = q.where(WasteLog.fecha >= desde)
    if hasta:
        q = q.where(WasteLog.fecha <= _end_of_day(hasta))
    q = q.group_by(WasteLog.area)
    r = await db.execute(q)
    rows = r.all()
    return [
        {"area": row.area, "total_cantidad": float(row.total_cantidad or 0),
         "total_costo": float(row.total_costo or 0), "cantidad_ordenes": row.cantidad_ordenes}
        for row in rows
    ]


async def create_waste(db: AsyncSession, company_id: str, data: WasteLogCreate, user_id: str) -> dict:
    from api.src.inteliaudit.service import record_audit_event

    costo_total = None
    if data.costo_unitario and data.cantidad:
        costo_total = data.costo_unitario * data.cantidad
    w = WasteLog(
        company_id=company_id,
        warehouse_id=data.warehouse_id,
        area=data.area,
        producto_id=data.producto_id,
        cantidad=data.cantidad,
        costo_unitario=data.costo_unitario,
        costo_total=costo_total,
        tipo_merma=data.tipo_merma,
        motivo=data.motivo,
        registrado_por=user_id,
        estado=WasteStatus.pendiente,
    )
    db.add(w)
    await db.flush()
    await record_audit_event(db, {
        "company_id": company_id,
        "user_id": user_id,
        "accion": "merma_registrada",
        "entidad": "supermer_waste_log",
        "entidad_id": str(w.id),
        "datos_nuevos": {
            "area": data.area, "producto_id": str(data.producto_id),
            "cantidad": float(data.cantidad), "tipo_merma": data.tipo_merma,
            "costo_total": float(costo_total) if costo_total else None,
        },
    })
    await db.commit()
    prod_nombre = await _get_product_name(db, w.producto_id)
    registrado_nombre = await _get_user_name(db, w.registrado_por)
    return {
        **{c.name: getattr(w, c.name) for c in w.__table__.columns},
        "producto_nombre": prod_nombre,
        "registrado_por_nombre": registrado_nombre,
        "aprobado_por_nombre": None,
    }


async def update_waste(db: AsyncSession, company_id: str, waste_id: str, data, user_id: str) -> dict:
    """Corrige cantidad/motivo de una merma mientras sigue pendiente -- una
    vez aprobada o rechazada queda fija (el ajuste de una merma ya aprobada
    es otra merma o una devolución, no una edición del registro original)."""
    from api.src.inteliaudit.service import record_audit_event
    from fastapi import HTTPException

    r = await db.execute(select(WasteLog).where(WasteLog.id == waste_id, WasteLog.company_id == company_id))
    w = r.scalar_one_or_none()
    if not w:
        raise HTTPException(404, "Merma no encontrada")
    if w.estado != WasteStatus.pendiente:
        raise HTTPException(400, "Solo se puede editar una merma pendiente")

    cambios = {}
    if data.cantidad is not None and data.cantidad != w.cantidad:
        cambios["cantidad"] = {"antes": float(w.cantidad), "despues": float(data.cantidad)}
        w.cantidad = data.cantidad
        if w.costo_unitario:
            w.costo_total = w.costo_unitario * w.cantidad
    if data.motivo is not None and data.motivo != w.motivo:
        cambios["motivo"] = {"antes": w.motivo, "despues": data.motivo}
        w.motivo = data.motivo

    if cambios:
        await record_audit_event(db, {
            "company_id": company_id,
            "user_id": user_id,
            "accion": "merma_editada",
            "entidad": "supermer_waste_log",
            "entidad_id": str(w.id),
            "datos_anteriores": {k: v["antes"] for k, v in cambios.items()},
            "datos_nuevos": {k: v["despues"] for k, v in cambios.items()},
        })
    await db.commit()

    prod_nombre = await _get_product_name(db, w.producto_id)
    return {
        **{c.name: getattr(w, c.name) for c in w.__table__.columns},
        "producto_nombre": prod_nombre,
        "registrado_por_nombre": await _get_user_name(db, w.registrado_por) if w.registrado_por else None,
        "aprobado_por_nombre": None,
    }


async def approve_waste(db: AsyncSession, company_id: str, waste_id: str, approver_user_id: str) -> dict:
    """Aprueba una merma pendiente: recién en este momento sale del stock.

    Reusa el mismo patrón de descuento con SELECT ... FOR UPDATE que
    inventory.service.record_quick_merma, para no introducir una segunda
    forma de tocar Stock.cantidad con distinta protección de concurrencia.
    """
    from api.src.inventory.service import get_stock
    from api.src.inventory.models import InventoryMovement, Stock
    from api.src.inteliaudit.service import record_audit_event
    from fastapi import HTTPException

    r = await db.execute(select(WasteLog).where(WasteLog.id == waste_id, WasteLog.company_id == company_id))
    w = r.scalar_one_or_none()
    if not w:
        raise HTTPException(404, "Merma no encontrada")
    if w.estado != WasteStatus.pendiente:
        raise HTTPException(400, f"La merma ya fue {w.estado.value if hasattr(w.estado, 'value') else w.estado}")
    if not w.warehouse_id:
        raise HTTPException(400, "La merma no tiene depósito asociado")

    product = await db.get(Product, w.producto_id)
    costo = float(w.costo_unitario or (product.costo_promedio if product else None) or (product.ultimo_costo if product else None) or 0)

    stock = await get_stock(db, str(w.warehouse_id), str(w.producto_id))
    stock_actual = float(stock.cantidad) if stock else 0.0
    cantidad_merma = float(w.cantidad)
    nuevo_stock = max(0.0, stock_actual - cantidad_merma)

    movement = InventoryMovement(
        company_id=company_id,
        warehouse_id=w.warehouse_id,
        product_id=w.producto_id,
        tipo="merma",
        cantidad=-cantidad_merma,
        costo_unitario=costo,
        referencia_type="supermer_waste_log",
        referencia_id=w.id,
        motivo=f"Merma {w.area.value if hasattr(w.area, 'value') else w.area} ({w.tipo_merma.value if hasattr(w.tipo_merma, 'value') else w.tipo_merma}): {w.motivo or ''}",
        user_id=approver_user_id,
    )
    db.add(movement)

    if stock:
        stock.cantidad = nuevo_stock
    else:
        stock = Stock(warehouse_id=w.warehouse_id, product_id=w.producto_id, cantidad=nuevo_stock, costo_unitario=costo)
        db.add(stock)

    await db.flush()

    w.estado = WasteStatus.aprobada
    w.aprobado_por = approver_user_id
    w.aprobado_at = datetime.utcnow()
    w.movimiento_id = movement.id

    await record_audit_event(db, {
        "company_id": company_id,
        "user_id": approver_user_id,
        "accion": "merma_aprobada",
        "entidad": "supermer_waste_log",
        "entidad_id": str(w.id),
        "datos_anteriores": {"estado": "pendiente", "stock_antes": stock_actual},
        "datos_nuevos": {"estado": "aprobada", "stock_despues": nuevo_stock, "cantidad_descontada": cantidad_merma},
    })
    await db.commit()

    prod_nombre = await _get_product_name(db, w.producto_id)
    return {
        **{c.name: getattr(w, c.name) for c in w.__table__.columns},
        "producto_nombre": prod_nombre,
        "registrado_por_nombre": await _get_user_name(db, w.registrado_por) if w.registrado_por else None,
        "aprobado_por_nombre": await _get_user_name(db, w.aprobado_por),
    }


async def reject_waste(db: AsyncSession, company_id: str, waste_id: str, approver_user_id: str, motivo_rechazo: str) -> dict:
    from api.src.inteliaudit.service import record_audit_event
    from fastapi import HTTPException

    r = await db.execute(select(WasteLog).where(WasteLog.id == waste_id, WasteLog.company_id == company_id))
    w = r.scalar_one_or_none()
    if not w:
        raise HTTPException(404, "Merma no encontrada")
    if w.estado != WasteStatus.pendiente:
        raise HTTPException(400, f"La merma ya fue {w.estado.value if hasattr(w.estado, 'value') else w.estado}")

    w.estado = WasteStatus.rechazada
    w.aprobado_por = approver_user_id
    w.aprobado_at = datetime.utcnow()
    w.motivo_rechazo = motivo_rechazo

    await record_audit_event(db, {
        "company_id": company_id,
        "user_id": approver_user_id,
        "accion": "merma_rechazada",
        "entidad": "supermer_waste_log",
        "entidad_id": str(w.id),
        "datos_nuevos": {"estado": "rechazada", "motivo_rechazo": motivo_rechazo},
    })
    await db.commit()

    prod_nombre = await _get_product_name(db, w.producto_id)
    return {
        **{c.name: getattr(w, c.name) for c in w.__table__.columns},
        "producto_nombre": prod_nombre,
        "registrado_por_nombre": await _get_user_name(db, w.registrado_por) if w.registrado_por else None,
        "aprobado_por_nombre": await _get_user_name(db, w.aprobado_por),
    }


# ============================================================
# PERISHABLE CONFIG
# ============================================================

async def list_perishable_configs(db: AsyncSession, company_id: str, categoria: Optional[str] = None) -> list[dict]:
    q = select(PerishableConfig).where(PerishableConfig.company_id == company_id)
    if categoria:
        q = q.where(PerishableConfig.categoria_perecedera == categoria)
    r = await db.execute(q)
    configs = r.scalars().all()
    result = []
    for c in configs:
        prod_nombre = await _get_product_name(db, c.producto_id)
        result.append({
            **{col.name: getattr(c, col.name) for col in c.__table__.columns},
            "producto_nombre": prod_nombre,
        })
    return result


async def upsert_perishable_config(db: AsyncSession, company_id: str, data: PerishableConfigCreate) -> dict:
    r = await db.execute(
        select(PerishableConfig).where(
            PerishableConfig.company_id == company_id,
            PerishableConfig.producto_id == data.producto_id,
        )
    )
    existing = r.scalar_one_or_none()
    if existing:
        existing.vida_util_dias = data.vida_util_dias
        existing.requiere_markdown = data.requiere_markdown
        existing.categoria_perecedera = data.categoria_perecedera
    else:
        existing = PerishableConfig(
            company_id=company_id,
            producto_id=data.producto_id,
            vida_util_dias=data.vida_util_dias,
            requiere_markdown=data.requiere_markdown,
            categoria_perecedera=data.categoria_perecedera,
        )
        db.add(existing)
    await db.commit()
    prod_nombre = await _get_product_name(db, existing.producto_id)
    return {
        **{col.name: getattr(existing, col.name) for col in existing.__table__.columns},
        "producto_nombre": prod_nombre,
    }


# ============================================================
# MARKDOWNS
# ============================================================

async def list_active_markdowns(db: AsyncSession, company_id: str) -> list[dict]:
    q = select(MarkdownLog).where(
        MarkdownLog.company_id == company_id,
        MarkdownLog.activo == True,
    ).order_by(MarkdownLog.fecha_inicio.desc())
    r = await db.execute(q)
    marks = r.scalars().all()
    result = []
    for m in marks:
        prod_nombre = await _get_product_name(db, m.producto_id)
        result.append({
            **{col.name: getattr(m, col.name) for col in m.__table__.columns},
            "producto_nombre": prod_nombre,
        })
    return result


async def create_markdown(db: AsyncSession, company_id: str, data: MarkdownLogCreate, user_id: str) -> dict:
    precio_markdown = data.precio_original * (1 - data.descuento_porcentaje / 100)
    m = MarkdownLog(
        company_id=company_id,
        producto_id=data.producto_id,
        lote_id=data.lote_id,
        descuento_porcentaje=data.descuento_porcentaje,
        precio_original=data.precio_original,
        precio_markdown=precio_markdown,
        fecha_fin=data.fecha_fin,
        activo=True,
        creado_por=user_id,
        motivo=data.motivo,
    )
    db.add(m)
    await db.commit()
    prod_nombre = await _get_product_name(db, m.producto_id)
    return {
        **{col.name: getattr(m, col.name) for col in m.__table__.columns},
        "producto_nombre": prod_nombre,
    }


async def deactivate_markdown(db: AsyncSession, markdown_id: str) -> bool:
    r = await db.execute(select(MarkdownLog).where(MarkdownLog.id == markdown_id))
    m = r.scalar_one_or_none()
    if not m:
        return False
    m.activo = False
    m.fecha_fin = datetime.utcnow()
    await db.commit()
    return True


# ============================================================
# AUTO-MARKDOWN (triggered by cron/event)
# ============================================================

async def auto_apply_markdowns(db: AsyncSession, company_id: str) -> int:
    """Apply automatic markdowns to perishable products nearing expiry."""
    today = date.today()
    configs_q = select(PerishableConfig).where(
        PerishableConfig.company_id == company_id,
        PerishableConfig.requiere_markdown == True,
    )
    configs_r = await db.execute(configs_q)
    configs = configs_r.scalars().all()

    applied = 0
    for cfg in configs:
        batches_q = select(ProductionBatch).where(
            ProductionBatch.company_id == company_id,
            ProductionBatch.producto_id == cfg.producto_id,
            ProductionBatch.fecha_vencimiento <= today + timedelta(days=cfg.vida_util_dias * 0.3),
            ProductionBatch.fecha_vencimiento > today,
        ).order_by(ProductionBatch.fecha_vencimiento)
        batches_r = await db.execute(batches_q)
        batches = batches_r.scalars().all()

        for batch in batches:
            remaining_days = (batch.fecha_vencimiento - today).days
            remaining_ratio = remaining_days / cfg.vida_util_dias if cfg.vida_util_dias > 0 else 0

            discount = 0
            zone = "verde"
            if remaining_ratio < 0.1:
                discount = 50
                zone = "rojo"
            elif remaining_ratio < 0.3:
                discount = 20
                zone = "amarillo"

            if discount > 0 and batch.costo_unitario:
                existing_q = select(MarkdownLog).where(
                    MarkdownLog.company_id == company_id,
                    MarkdownLog.lote_id == batch.id,
                    MarkdownLog.activo == True,
                )
                existing_r = await db.execute(existing_q)
                if not existing_r.scalar_one_or_none():
                    await create_markdown(
                        db, company_id,
                        MarkdownLogCreate(
                            producto_id=str(batch.producto_id),
                            lote_id=str(batch.id),
                            descuento_porcentaje=Decimal(str(discount)),
                            precio_original=batch.costo_unitario * Decimal("1.3"),
                            motivo=f"Markdown automático zona {zone} — {remaining_days}d restantes",
                        ),
                        user_id="00000000-0000-0000-0000-000000000000",
                    )
                    applied += 1
    return applied


# ============================================================
# FORECASTING
# ============================================================

async def generate_forecast(db: AsyncSession, company_id: str, lookback_days: int = 90) -> int:
    """Simple forecast based on historical sales by day-of-week average."""
    from api.src.sales.models import SaleItem, Sale
    from sqlalchemy import cast, Date

    cutoff = date.today() - timedelta(days=lookback_days)
    today = date.today()
    next_30 = [today + timedelta(days=i) for i in range(30)]

    products_q = select(Product.id).where(Product.company_id == company_id)
    products_r = await db.execute(products_q)
    product_ids = [r[0] for r in products_r.all()]

    generated = 0
    for pid in product_ids:
        hist_q = select(
            cast(Sale.created_at, Date).label("sale_date"),
            sa_func.sum(SaleItem.cantidad).label("total_qty"),
        ).select_from(SaleItem).join(Sale).where(
            Sale.company_id == company_id,
            SaleItem.product_id == pid,
            cast(Sale.created_at, Date) >= cutoff,
        ).group_by(cast(Sale.created_at, Date))
        hist_r = await db.execute(hist_q)
        hist_rows = hist_r.all()

        if not hist_rows:
            continue

        dow_totals = {}
        dow_counts = {}
        for row in hist_rows:
            dow = row.sale_date.weekday()
            dow_totals[dow] = dow_totals.get(dow, 0) + float(row.total_qty or 0)
            dow_counts[dow] = dow_counts.get(dow, 0) + 1

        dow_avg = {d: dow_totals[d] / dow_counts[d] for d in dow_totals}

        for future_date in next_30:
            dow = future_date.weekday()
            avg_qty = dow_avg.get(dow, sum(dow_avg.values()) / len(dow_avg) if dow_avg else 0)
            if avg_qty == 0:
                continue

            existing_q = select(PurchaseForecast).where(
                PurchaseForecast.company_id == company_id,
                PurchaseForecast.producto_id == pid,
                PurchaseForecast.fecha_pronosticada == future_date,
            )
            existing_r = await db.execute(existing_q)
            if existing_r.scalar_one_or_none():
                continue

            forecast = PurchaseForecast(
                company_id=company_id,
                producto_id=pid,
                fecha_pronosticada=future_date,
                cantidad_pronosticada=Decimal(str(round(avg_qty, 3))),
                confianza=Decimal("70"),
                periodo_used=lookback_days,
            )
            db.add(forecast)
            generated += 1

    await db.commit()
    return generated


async def get_forecasts(
    db: AsyncSession, company_id: str, producto_id: Optional[str] = None,
    desde: Optional[date] = None, hasta: Optional[date] = None, limit: int = 100,
) -> list[dict]:
    q = select(PurchaseForecast).where(PurchaseForecast.company_id == company_id)
    if producto_id:
        q = q.where(PurchaseForecast.producto_id == producto_id)
    if desde:
        q = q.where(PurchaseForecast.fecha_pronosticada >= desde)
    if hasta:
        q = q.where(PurchaseForecast.fecha_pronosticada <= hasta)
    q = q.order_by(PurchaseForecast.fecha_pronosticada).limit(limit)
    r = await db.execute(q)
    forecasts = r.scalars().all()
    result = []
    for f in forecasts:
        prod_nombre = await _get_product_name(db, f.producto_id)
        result.append({
            **{col.name: getattr(f, col.name) for col in f.__table__.columns},
            "producto_nombre": prod_nombre,
        })
    return result


# ============================================================
# PURCHASE SUGGESTIONS
# ============================================================

async def generate_suggestions(db: AsyncSession, company_id: str) -> int:
    """Generate purchase suggestions based on forecasts and current stock."""
    from api.src.products.models import Product
    from api.src.inventory.models import Stock, StockLot

    today = date.today()
    forecasts_q = select(
        PurchaseForecast.producto_id,
        sa_func.sum(PurchaseForecast.cantidad_pronosticada).label("total_forecast"),
    ).where(
        PurchaseForecast.company_id == company_id,
        PurchaseForecast.fecha_pronosticada >= today,
        PurchaseForecast.fecha_pronosticada <= today + timedelta(days=7),
    ).group_by(PurchaseForecast.producto_id)
    forecasts_r = await db.execute(forecasts_q)
    forecast_totals = {r.producto_id: float(r.total_forecast) for r in forecasts_r.all()}

    generated = 0
    for pid_str, forecast_qty in forecast_totals.items():
        pid = pid_str if isinstance(pid_str, UUID) else UUID(pid_str)

        stock_r = await db.execute(
            select(sa_func.coalesce(sa_func.sum(Stock.cantidad), 0))
            .where(Stock.company_id == company_id, Stock.producto_id == pid)
        )
        current_stock = float(stock_r.scalar() or 0)

        pending_r = await db.execute(
            select(sa_func.coalesce(sa_func.sum(StockLot.cantidad_disponible), 0))
            .where(StockLot.company_id == company_id, StockLot.producto_id == pid)
        )
        pending = float(pending_r.scalar() or 0)

        needed = forecast_qty - current_stock - pending
        if needed <= 0:
            continue

        existing_q = select(PurchaseSuggestion).where(
            PurchaseSuggestion.company_id == company_id,
            PurchaseSuggestion.producto_id == pid,
            PurchaseSuggestion.estado.in_(["pendiente", "aprobada"]),
        )
        existing_r = await db.execute(existing_q)
        if existing_r.scalar_one_or_none():
            continue

        suggestion = PurchaseSuggestion(
            company_id=company_id,
            producto_id=pid,
            cantidad_sugerida=Decimal(str(round(needed, 3))),
            cantidad_stock_actual=Decimal(str(round(current_stock, 3))),
            cantidad_pendiente_recibir=Decimal(str(round(pending, 3))),
            cantidad_pronosticada=Decimal(str(round(forecast_qty, 3))),
            estado="pendiente",
        )
        db.add(suggestion)
        generated += 1

    await db.commit()
    return generated


async def list_suggestions(
    db: AsyncSession, company_id: str, estado: Optional[str] = None,
    limit: int = 100, offset: int = 0,
) -> list[dict]:
    q = select(PurchaseSuggestion).where(PurchaseSuggestion.company_id == company_id)
    if estado:
        q = q.where(PurchaseSuggestion.estado == estado)
    q = q.order_by(PurchaseSuggestion.created_at.desc()).limit(limit).offset(offset)
    r = await db.execute(q)
    suggestions = r.scalars().all()
    result = []
    for s in suggestions:
        prod_nombre = await _get_product_name(db, s.producto_id)
        prov_nombre = None
        if s.proveedor_id:
            prov_nombre = await _get_supplier_name(db, s.proveedor_id)
        result.append({
            **{col.name: getattr(s, col.name) for col in s.__table__.columns},
            "producto_nombre": prod_nombre,
            "proveedor_nombre": prov_nombre,
        })
    return result


async def update_suggestion(db: AsyncSession, suggestion_id: str, data: PurchaseSuggestionUpdate) -> Optional[dict]:
    r = await db.execute(select(PurchaseSuggestion).where(PurchaseSuggestion.id == suggestion_id))
    s = r.scalar_one_or_none()
    if not s:
        return None
    update_data = data.model_dump(exclude_unset=True)
    for key, val in update_data.items():
        setattr(s, key, val)
    await db.commit()
    prod_nombre = await _get_product_name(db, s.producto_id)
    prov_nombre = None
    if s.proveedor_id:
        prov_nombre = await _get_supplier_name(db, s.proveedor_id)
    return {
        **{col.name: getattr(s, col.name) for col in s.__table__.columns},
        "producto_nombre": prod_nombre,
        "proveedor_nombre": prov_nombre,
    }


# ============================================================
# DASHBOARD
# ============================================================

async def get_dashboard(db: AsyncSession, company_id: str) -> dict:
    today = date.today()
    now = datetime.utcnow()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_end = today_start.replace(hour=23, minute=59, second=59)

    # Active orders
    r1 = await db.execute(
        select(sa_func.count(ProductionOrder.id)).where(
            ProductionOrder.company_id == company_id,
            ProductionOrder.estado.in_(["planificada", "en_progreso"]),
        )
    )
    ordenes_activas = r1.scalar() or 0

    # Orders today
    r2 = await db.execute(
        select(sa_func.count(ProductionOrder.id)).where(
            ProductionOrder.company_id == company_id,
            ProductionOrder.created_at >= today_start,
            ProductionOrder.created_at <= today_end,
        )
    )
    ordenes_hoy = r2.scalar() or 0

    # Total produced today
    r3 = await db.execute(
        select(sa_func.coalesce(sa_func.sum(ProductionOrder.producto_obtenido), 0)).where(
            ProductionOrder.company_id == company_id,
            ProductionOrder.fecha_fin >= today_start,
            ProductionOrder.fecha_fin <= today_end,
            ProductionOrder.estado == "completada",
        )
    )
    total_producido_hoy = r3.scalar() or 0

    # Waste today
    r4 = await db.execute(
        select(
            sa_func.coalesce(sa_func.sum(WasteLog.cantidad), 0),
            sa_func.coalesce(sa_func.sum(WasteLog.costo_total), 0),
        ).where(
            WasteLog.company_id == company_id,
            WasteLog.fecha >= today_start,
            WasteLog.fecha <= today_end,
        )
    )
    merma_row = r4.first()
    merma_cantidad = float(merma_row[0] or 0)
    merma_costo = float(merma_row[1] or 0)
    merma_pct = Decimal("0")
    if total_producido_hoy and float(total_producido_hoy) > 0:
        merma_pct = Decimal(str(round((merma_cantidad / float(total_producido_hoy)) * 100, 2)))

    # Active markdowns
    r5 = await db.execute(
        select(sa_func.count(MarkdownLog.id)).where(
            MarkdownLog.company_id == company_id,
            MarkdownLog.activo == True,
        )
    )
    productos_en_markdown = r5.scalar() or 0

    # Expiring in 30 days
    r6 = await db.execute(
        select(sa_func.count(ProductionBatch.id)).where(
            ProductionBatch.company_id == company_id,
            ProductionBatch.fecha_vencimiento <= today + timedelta(days=30),
            ProductionBatch.fecha_vencimiento > today,
        )
    )
    productos_por_vencer_30d = r6.scalar() or 0

    # Critical (expired or < 3 days)
    r7 = await db.execute(
        select(sa_func.count(ProductionBatch.id)).where(
            ProductionBatch.company_id == company_id,
            ProductionBatch.fecha_vencimiento <= today + timedelta(days=3),
        )
    )
    alertas_criticas = r7.scalar() or 0

    # Average yield
    r8 = await db.execute(
        select(sa_func.avg(ProductionOrder.rendimiento_real)).where(
            ProductionOrder.company_id == company_id,
            ProductionOrder.estado == "completada",
            ProductionOrder.rendimiento_real.isnot(None),
        )
    )
    rendimiento_promedio = r8.scalar()

    # Pending suggestions
    r9 = await db.execute(
        select(sa_func.count(PurchaseSuggestion.id)).where(
            PurchaseSuggestion.company_id == company_id,
            PurchaseSuggestion.estado == "pendiente",
        )
    )
    sugerencias_pendientes = r9.scalar() or 0

    # Last forecast
    r10 = await db.execute(
        select(sa_func.max(PurchaseForecast.fecha_generacion)).where(
            PurchaseForecast.company_id == company_id,
        )
    )
    forecast_actualizacion = r10.scalar()

    return {
        "ordenes_activas": ordenes_activas,
        "ordenes_hoy": ordenes_hoy,
        "total_producido_hoy": total_producido_hoy,
        "merma_diaria_total": merma_cantidad,
        "merma_diaria_porcentaje": merma_pct,
        "productos_en_markdown": productos_en_markdown,
        "productos_por_vencer_30d": productos_por_vencer_30d,
        "alertas_criticas": alertas_criticas,
        "rendimiento_promedio": rendimiento_promedio,
        "sugerencias_pendientes": sugerencias_pendientes,
        "forecast_actualizacion": forecast_actualizacion,
    }


async def get_production_by_area(db: AsyncSession, company_id: str, desde: Optional[datetime] = None, hasta: Optional[datetime] = None) -> list[dict]:
    q = select(
        ProductionOrder.area,
        sa_func.coalesce(sa_func.sum(ProductionOrder.producto_obtenido), 0).label("total_producido"),
        sa_func.count(ProductionOrder.id).label("ordenes_completadas"),
        sa_func.avg(ProductionOrder.rendimiento_real).label("rendimiento_promedio"),
    ).where(
        ProductionOrder.company_id == company_id,
        ProductionOrder.estado == "completada",
    )
    if desde:
        q = q.where(ProductionOrder.fecha_fin >= desde)
    if hasta:
        q = q.where(ProductionOrder.fecha_fin <= _end_of_day(hasta))
    q = q.group_by(ProductionOrder.area)
    r = await db.execute(q)
    prod_rows = r.all()

    waste_q = select(
        WasteLog.area,
        sa_func.coalesce(sa_func.sum(WasteLog.cantidad), 0).label("merma_cantidad"),
        sa_func.coalesce(sa_func.sum(WasteLog.costo_total), 0).label("merma_costo"),
    ).where(WasteLog.company_id == company_id)
    if desde:
        waste_q = waste_q.where(WasteLog.fecha >= desde)
    if hasta:
        waste_q = waste_q.where(WasteLog.fecha <= _end_of_day(hasta))
    waste_q = waste_q.group_by(WasteLog.area)
    waste_r = await db.execute(waste_q)
    waste_map = {row.area: row for row in waste_r.all()}

    result = []
    for row in prod_rows:
        w = waste_map.get(row.area)
        result.append({
            "area": row.area,
            "total_producido": float(row.total_producido or 0),
            "ordenes_completadas": row.ordenes_completadas,
            "rendimiento_promedio": float(row.rendimiento_promedio) if row.rendimiento_promedio else None,
            "merma_cantidad": float(w.merma_cantidad) if w else 0,
            "merma_costo": float(w.merma_costo) if w else 0,
        })
    return result


# ============================================================
# BUTCHERY — DESPOSTE (multi-output + costeo ponderado)
# ============================================================

async def list_butchery_templates(db: AsyncSession, company_id: str, activa: Optional[bool] = None) -> list[dict]:
    q = select(ButcheryTemplate).where(ButcheryTemplate.company_id == company_id)
    if activa is not None:
        q = q.where(ButcheryTemplate.activa == activa)
    q = q.order_by(ButcheryTemplate.nombre)
    r = await db.execute(q)
    templates = r.scalars().all()

    result = []
    for t in templates:
        cuts_q = select(ButcheryTemplateCut).where(ButcheryTemplateCut.template_id == t.id).order_by(ButcheryTemplateCut.orden)
        cuts_r = await db.execute(cuts_q)
        cuts = cuts_r.scalars().all()
        cuts_data = []
        for cut in cuts:
            pinfo = await _get_product_info(db, cut.producto_id)
            cuts_data.append({
                **{c.name: getattr(cut, c.name) for c in cut.__table__.columns},
                **pinfo,
            })
        result.append({
            **{c.name: getattr(t, c.name) for c in t.__table__.columns},
            "cuts": cuts_data,
        })
    return result


async def get_butchery_template(db: AsyncSession, template_id: str) -> Optional[dict]:
    r = await db.execute(select(ButcheryTemplate).where(ButcheryTemplate.id == template_id))
    t = r.scalar_one_or_none()
    if not t:
        return None
    cuts_q = select(ButcheryTemplateCut).where(ButcheryTemplateCut.template_id == t.id).order_by(ButcheryTemplateCut.orden)
    cuts_r = await db.execute(cuts_q)
    cuts = cuts_r.scalars().all()
    cuts_data = []
    for cut in cuts:
        pinfo = await _get_product_info(db, cut.producto_id)
        cuts_data.append({
            **{c.name: getattr(cut, c.name) for c in cut.__table__.columns},
            **pinfo,
        })
    return {
        **{c.name: getattr(t, c.name) for c in t.__table__.columns},
        "cuts": cuts_data,
    }


async def create_butchery_template(db: AsyncSession, company_id: str, data) -> dict:
    t = ButcheryTemplate(
        company_id=company_id,
        nombre=data.nombre,
        especie=data.especie,
        peso_promedio_kg=data.peso_promedio_kg,
        descripcion=data.descripcion,
    )
    db.add(t)
    await db.flush()

    for i, cut in enumerate(data.cuts):
        tc = ButcheryTemplateCut(
            template_id=t.id,
            producto_id=cut.producto_id,
            rendimiento_porcentual=cut.rendimiento_porcentual,
            precio_ponderado=Decimal(str(float(cut.precio_ponderado))),
            orden=cut.orden if cut.orden else i,
            es_subproducto=cut.es_subproducto,
        )
        db.add(tc)
    await db.commit()
    return await get_butchery_template(db, str(t.id))


async def update_butchery_template(db: AsyncSession, company_id: str, template_id: str, data: ButcheryTemplateUpdate) -> dict:
    r = await db.execute(select(ButcheryTemplate).where(ButcheryTemplate.id == template_id, ButcheryTemplate.company_id == company_id))
    t = r.scalar_one_or_none()
    if not t:
        raise ValueError("Plantilla de desposte no encontrada")

    if data.nombre is not None:
        t.nombre = data.nombre
    if data.especie is not None:
        t.especie = data.especie
    if data.peso_promedio_kg is not None:
        t.peso_promedio_kg = data.peso_promedio_kg
    if data.descripcion is not None:
        t.descripcion = data.descripcion
    if data.activa is not None:
        t.activa = data.activa

    if data.cuts is not None:
        await db.execute(delete(ButcheryTemplateCut).where(ButcheryTemplateCut.template_id == t.id))
        for i, cut in enumerate(data.cuts):
            tc = ButcheryTemplateCut(
                template_id=t.id,
                producto_id=cut.producto_id,
                rendimiento_porcentual=cut.rendimiento_porcentual,
                precio_ponderado=Decimal(str(float(cut.precio_ponderado))),
                orden=cut.orden if cut.orden else i,
                es_subproducto=cut.es_subproducto,
            )
            db.add(tc)

    await db.commit()
    return await get_butchery_template(db, str(t.id))


async def delete_butchery_template(db: AsyncSession, company_id: str, template_id: str) -> bool:
    r = await db.execute(select(ButcheryTemplate).where(ButcheryTemplate.id == template_id, ButcheryTemplate.company_id == company_id))
    t = r.scalar_one_or_none()
    if not t:
        return False
    await db.execute(delete(ButcheryTemplateCut).where(ButcheryTemplateCut.template_id == t.id))
    await db.delete(t)
    await db.commit()
    return True


async def execute_desposte(db: AsyncSession, company_id: str, data) -> dict:
    """Execute a butchery desposte: 1 input → multi-output with weighted costing and real stock feed."""
    r = await db.execute(select(ButcheryTemplate).where(ButcheryTemplate.id == data.template_id))
    template = r.scalar_one_or_none()
    if not template:
        raise ValueError("Plantilla de desposte no encontrada")

    cuts_q = select(ButcheryTemplateCut).where(
        ButcheryTemplateCut.template_id == template.id
    ).order_by(ButcheryTemplateCut.orden)
    cuts_r = await db.execute(cuts_q)
    cuts = cuts_r.scalars().all()
    if not cuts:
        raise ValueError("La plantilla no tiene cortes definidos")

    peso_entrada = data.peso_entrada_kg
    costo_total = data.costo_total_gs
    fecha_venc = data.fecha_vencimiento or date.today() + timedelta(days=14)

    # 1. Determinar depósitos origen y destino
    dep_origen = None
    if getattr(data, "deposito_origen_id", None):
        try:
            dep_origen = UUID(str(data.deposito_origen_id))
        except Exception:
            pass
    if not dep_origen:
        wh_r = await db.execute(select(Warehouse.id).where(Warehouse.company_id == company_id).limit(1))
        dep_origen = wh_r.scalar_one_or_none()

    dep_destino = None
    if getattr(data, "deposito_destino_id", None):
        try:
            dep_destino = UUID(str(data.deposito_destino_id))
        except Exception:
            pass
    if not dep_destino:
        dep_destino = dep_origen

    # 2. Identificar el insumo cárnico (RES ENTERA BOVINA / CERDO ENTERO)
    insumo_prod_id = None
    if getattr(data, "insumo_producto_id", None):
        try:
            insumo_prod_id = UUID(str(data.insumo_producto_id))
        except Exception:
            pass
    if not insumo_prod_id:
        tmpl_esp = (template.especie or "").lower()
        tmpl_nom = (template.nombre or "").lower()
        if "porcino" in tmpl_esp or "cerdo" in tmpl_nom:
            r_ins = await db.execute(
                select(Product.id).where(
                    Product.company_id == company_id,
                    Product.nombre.ilike("%cerdo entero%"),
                ).limit(1)
            )
            insumo_prod_id = r_ins.scalar_one_or_none()
        else:
            r_ins = await db.execute(
                select(Product.id).where(
                    Product.company_id == company_id,
                    or_(
                        Product.sku == "120206",
                        Product.nombre.ilike("%res entera%"),
                        Product.nombre.ilike("%media res%"),
                    ),
                ).limit(1)
            )
            insumo_prod_id = r_ins.scalar_one_or_none()

    order = ProductionOrder(
        company_id=company_id,
        area="carniceria",
        cantidad_objetivo=peso_entrada,
        estado="completada",
        deposito_origen_id=dep_origen,
        deposito_destino_id=dep_destino,
        fecha_inicio=datetime.utcnow(),
        fecha_fin=datetime.utcnow(),
        fecha_vencimiento=fecha_venc,
        responsable_id=data.responsable_id,
        notas=data.notas or f"Desposte {template.nombre} — {float(peso_entrada)}kg",
    )
    db.add(order)
    await db.flush()

    # 3. Deducción de Materia Prima en Stock (si existe insumo y depósito)
    if insumo_prod_id and dep_origen:
        raw_deduct = int(round(float(peso_entrada)))
        costo_unit_raw = (costo_total / peso_entrada).quantize(Decimal("0.01")) if peso_entrada > 0 else Decimal("0")
        stk_raw_r = await db.execute(
            select(Stock).where(Stock.warehouse_id == dep_origen, Stock.product_id == insumo_prod_id)
        )
        stk_raw = stk_raw_r.scalar_one_or_none()
        if stk_raw:
            stk_raw.cantidad = stk_raw.cantidad - raw_deduct
        else:
            stk_raw = Stock(
                warehouse_id=dep_origen,
                product_id=insumo_prod_id,
                cantidad=-raw_deduct,
                costo_unitario=costo_unit_raw,
            )
            db.add(stk_raw)

        mov_raw = InventoryMovement(
            company_id=company_id,
            warehouse_id=dep_origen,
            product_id=insumo_prod_id,
            tipo="salida_produccion",
            cantidad=-raw_deduct,
            costo_unitario=costo_unit_raw,
            referencia_type="supermer_production_order",
            referencia_id=order.id,
            motivo=f"Consumo desposte: {template.nombre} ({float(peso_entrada)} kg)",
            user_id=data.responsable_id,
        )
        db.add(mov_raw)

    peso_total_obtenido = Decimal("0")
    batches = []
    corte_results = []
    ajustes = getattr(data, "ajustes_cortes", None) or {}

    # Pre-cargar precios de venta y nombres de los cortes para costeo por Valor Relativo de Venta (NRV)
    cut_prod_ids = [c.producto_id for c in cuts]
    prod_map: dict = {}
    if cut_prod_ids:
        r_prods = await db.execute(select(Product).where(Product.id.in_(cut_prod_ids)))
        for p_obj in r_prods.scalars().all():
            prod_map[p_obj.id] = p_obj

    cut_entries = []
    total_valor_relativo = 0.0
    total_peso_vendible = 0.0

    for cut in cuts:
        rend = float(cut.rendimiento_porcentual) / 100
        cut_id_str = str(cut.producto_id)
        if cut_id_str in ajustes and float(ajustes[cut_id_str]) > 0:
            peso_obtenido = Decimal(str(ajustes[cut_id_str])).quantize(Decimal("0.001"))
        else:
            peso_obtenido = (peso_entrada * Decimal(str(rend))).quantize(Decimal("0.001"))

        p_obj = prod_map.get(cut.producto_id)
        prod_nombre = p_obj.nombre if p_obj else await _get_product_name(db, cut.producto_id)
        is_merma_cut = "merma" in (prod_nombre or "").lower()
        ref_pvp = float((p_obj.precio_regular or p_obj.precio_venta or 0) if p_obj else 0)
        factor_pond = (float(cut.precio_ponderado) / 50.0) if float(cut.precio_ponderado or 0) > 0 else 1.0

        # Costeo NRV: peso_obtenido * PVP_referencia * factor_ponderado (merma = 0)
        valor_relativo = 0.0 if (is_merma_cut or peso_obtenido <= 0 or ref_pvp <= 10) else float(peso_obtenido) * ref_pvp * factor_pond
        total_valor_relativo += valor_relativo
        if not is_merma_cut and peso_obtenido > 0:
            total_peso_vendible += float(peso_obtenido)

        cut_entries.append({
            "cut": cut,
            "p_obj": p_obj,
            "prod_nombre": prod_nombre,
            "peso_obtenido": peso_obtenido,
            "valor_relativo": valor_relativo,
            "is_merma": is_merma_cut,
        })

    for entry in cut_entries:
        cut = entry["cut"]
        p_obj = entry["p_obj"]
        prod_nombre = entry["prod_nombre"]
        peso_obtenido = entry["peso_obtenido"]

        if total_valor_relativo > 0:
            ratio = entry["valor_relativo"] / total_valor_relativo
        elif total_peso_vendible > 0 and not entry["is_merma"]:
            ratio = float(peso_obtenido) / total_peso_vendible
        else:
            ratio = 0.0

        costo_asignado = costo_total * Decimal(str(ratio))
        costo_unitario = (costo_asignado / peso_obtenido).quantize(Decimal("0.01")) if peso_obtenido > 0 else Decimal("0")

        batch = ProductionBatch(
            company_id=company_id,
            orden_id=order.id,
            producto_id=cut.producto_id,
            cantidad_obtenida=peso_obtenido,
            fecha_vencimiento=fecha_venc,
            lote_codigo=f"DES{datetime.utcnow().strftime('%y%m%d')}-{cut.orden:02d}",
            costo_unitario=costo_unitario,
        )
        db.add(batch)
        batches.append(batch)
        peso_total_obtenido += peso_obtenido
        corte_results.append({
            "producto_id": str(cut.producto_id),
            "producto_nombre": prod_nombre,
            "rendimiento_esperado": float(cut.rendimiento_porcentual),
            "peso_obtenido_kg": float(peso_obtenido),
            "costo_unitario_gs": float(costo_unitario),
            "precio_ponderado": float(cut.precio_ponderado),
            "es_subproducto": cut.es_subproducto,
        })

        # 4. Acreditación de stock vendible por cada corte
        if dep_destino and peso_obtenido > 0:
            cant_int = int(round(float(peso_obtenido)))
            stk_corte_r = await db.execute(
                select(Stock).where(Stock.warehouse_id == dep_destino, Stock.product_id == cut.producto_id)
            )
            stk_corte = stk_corte_r.scalar_one_or_none()
            old_qty = max(0.0, float(stk_corte.cantidad or 0)) if stk_corte else 0.0
            if stk_corte:
                stk_corte.cantidad = stk_corte.cantidad + cant_int
                stk_corte.costo_unitario = costo_unitario
            else:
                stk_corte = Stock(
                    warehouse_id=dep_destino,
                    product_id=cut.producto_id,
                    cantidad=cant_int,
                    costo_unitario=costo_unitario,
                )
                db.add(stk_corte)

            if p_obj and costo_unitario > 0 and not entry["is_merma"]:
                old_ppp = float(p_obj.costo_promedio or 0)
                new_qty = float(peso_obtenido)
                if old_qty + new_qty > 0 and old_ppp > 0:
                    new_ppp = ((old_qty * old_ppp) + (new_qty * float(costo_unitario))) / (old_qty + new_qty)
                    p_obj.costo_promedio = Decimal(str(round(new_ppp, 2)))
                else:
                    p_obj.costo_promedio = costo_unitario
                p_obj.ultimo_costo = costo_unitario

            mov_corte = InventoryMovement(
                company_id=company_id,
                warehouse_id=dep_destino,
                product_id=cut.producto_id,
                tipo="entrada_produccion",
                cantidad=cant_int,
                costo_unitario=costo_unitario,
                referencia_type="supermer_production_order",
                referencia_id=order.id,
                motivo=f"Entrada corte: {prod_nombre or 'Corte'} ({float(peso_obtenido)} kg)",
                user_id=data.responsable_id,
            )
            db.add(mov_corte)

    await db.flush()

    merma = peso_entrada - peso_total_obtenido
    merma_pct = (merma / peso_entrada * 100).quantize(Decimal("0.01")) if peso_entrada > 0 else Decimal("0")
    if merma > 0:
        waste = WasteLog(
            company_id=company_id,
            area="carniceria",
            producto_id=template.id,
            cantidad=merma,
            tipo_merma="merma_natural",
            motivo=f"Merma de desposte {template.nombre} — {float(merma):.2f}kg ({float(merma_pct):.1f}%)",
            registrado_por=data.responsable_id,
        )
        db.add(waste)

    order.producto_obtenido = peso_total_obtenido
    order.rendimiento_real = ((peso_total_obtenido / peso_entrada) * 100).quantize(Decimal("0.01")) if peso_entrada > 0 else Decimal("0")
    order.insumos_usados = {
        "template_id": str(template.id),
        "template_nombre": template.nombre,
        "peso_entrada_kg": float(peso_entrada),
        "costo_total_gs": float(costo_total),
        "merma_kg": float(merma),
    }

    await db.commit()

    batch_responses = []
    for b in batches:
        prod_nombre = await _get_product_name(db, b.producto_id)
        batch_responses.append({
            **{col.name: getattr(b, col.name) for col in b.__table__.columns},
            "producto_nombre": prod_nombre,
        })

    return {
        "orden_id": str(order.id),
        "template_nombre": template.nombre,
        "peso_entrada_kg": float(peso_entrada),
        "costo_total_gs": float(costo_total),
        "peso_total_obtenido": float(peso_total_obtenido),
        "merma_kg": float(merma),
        "merma_porcentaje": float(merma_pct),
        "cortes": corte_results,
        "batches": batch_responses,
    }


# ============================================================
# TV DIGITAL CARNICERÍA — GESTIÓN DE PIZARRA Y ENDPOINTS
# ============================================================

_TV_CONFIG_KEY = "tv_carniceria_config"

async def get_tv_cuts(db: AsyncSession, company_id: str) -> dict:
    """Get active cuts for TV digital price board with real prices, promotions, BRL conversion, and visibility config."""
    config_data = {}
    try:
        r_conf = await db.execute(
            text("SELECT value FROM settings_company WHERE company_id = :cid AND key = :k"),
            {"cid": company_id, "k": _TV_CONFIG_KEY},
        )
        row_conf = r_conf.fetchone()
        if row_conf and row_conf[0]:
            config_data = json.loads(row_conf[0])
    except Exception as e:
        logger.warning("Error reading tv_carniceria_config from settings_company: %s", e)

    # Cotización BRL para conversión en tiempo real
    cot_brl = Decimal("1100.00")
    try:
        r_comp = await db.execute(text("SELECT config FROM companies WHERE id = :cid"), {"cid": company_id})
        row_comp = r_comp.fetchone()
        if row_comp and row_comp[0]:
            cfg = row_comp[0] if isinstance(row_comp[0], dict) else json.loads(row_comp[0])
            currencies = cfg.get("currencies", {})
            brl_cfg = currencies.get("BRL", {})
            venta = brl_cfg.get("venta")
            if venta and float(venta) > 0:
                cot_brl = Decimal(str(venta))
    except Exception as e:
        logger.warning("Error reading BRL currency in get_tv_cuts: %s", e)

    visible_set = set(config_data.get("visible_product_ids", []))
    order_map = {pid: idx for idx, pid in enumerate(config_data.get("order_ids", []))}

    # 1. Cortes de carnicería vinculados a plantillas activas
    cuts_query = (
        select(
            Product.id,
            Product.nombre,
            Product.sku,
            Product.plu_balanza,
            Product.precio_venta,
            Product.precio_regular,
            Product.imagen_url,
            ButcheryTemplateCut.es_subproducto,
            ButcheryTemplate.especie,
        )
        .join(ButcheryTemplateCut, ButcheryTemplateCut.producto_id == Product.id)
        .join(ButcheryTemplate, ButcheryTemplate.id == ButcheryTemplateCut.template_id)
        .where(
            Product.company_id == company_id,
            Product.activo == True,
            ButcheryTemplate.activa == True,
        )
        .distinct()
    )
    r_cuts = await db.execute(cuts_query)
    rows = r_cuts.all()

    # 2. Todos los productos del sector CARNICOS con movimiento en los últimos 7 días y foto
    carnicos_7d_ids: set[str] = set()
    carnicos_rows: list = []
    try:
        q_carnicos_7d = text("""
            WITH mov_7d AS (
                SELECT DISTINCT si.product_id
                FROM sale_items si
                JOIN sales v ON v.id = si.sale_id
                WHERE v.company_id = CAST(:cid AS uuid)
                  AND v.estado NOT IN ('cancelado', 'cancelada', 'anulado', 'anulada')
                  AND (v.fecha AT TIME ZONE 'America/Asuncion')::date >= ((NOW() AT TIME ZONE 'America/Asuncion')::date - INTERVAL '7 days')
                UNION
                SELECT DISTINCT im.product_id
                FROM inventory_movements im
                WHERE im.company_id = CAST(:cid AS uuid)
                  AND (im.created_at AT TIME ZONE 'America/Asuncion')::date >= ((NOW() AT TIME ZONE 'America/Asuncion')::date - INTERVAL '7 days')
            )
            SELECT
                p.id,
                p.nombre,
                p.sku,
                p.plu_balanza,
                p.precio_venta,
                p.precio_regular,
                p.imagen_url,
                COALESCE(pc.nombre, '') AS cat_nombre
            FROM products p
            JOIN product_categories pc ON pc.id = p.categoria_id
            JOIN product_sections ps ON ps.id = pc.section_id
            JOIN mov_7d m ON m.product_id = p.id
            WHERE p.company_id = CAST(:cid AS uuid)
              AND COALESCE(p.activo, true) = true
              AND UPPER(ps.nombre) LIKE '%CARNIC%'
              AND COALESCE(TRIM(p.imagen_url), '') != ''
              AND COALESCE(p.precio_venta, 0) > 0
            ORDER BY p.nombre ASC
        """)
        r_c7 = await db.execute(q_carnicos_7d, {"cid": company_id})
        for cr in r_c7.fetchall():
            pid_str = str(cr[0])
            carnicos_7d_ids.add(pid_str)
            carnicos_rows.append((cr[0], cr[1], cr[2], cr[3], cr[4], cr[5], cr[6], False, cr[7] or "Vacuno"))
    except Exception as e:
        logger.warning("Error querying carnicos 7d with photo in get_tv_cuts: %s", e)

    # Unificar sin duplicados (priorizando metadata de plantilla si existe)
    seen_ids: set[str] = set()
    all_rows = []
    for row in rows:
        pid_str = str(row[0])
        if pid_str not in seen_ids:
            seen_ids.add(pid_str)
            all_rows.append(row)
    for row in carnicos_rows:
        pid_str = str(row[0])
        if pid_str not in seen_ids:
            seen_ids.add(pid_str)
            all_rows.append(row)

    # Si hay productos adicionales en visible_set que no estén en las fuentes anteriores
    extra_ids = []
    for pid in visible_set:
        if pid not in seen_ids:
            try:
                extra_ids.append(UUID(pid))
            except Exception:
                pass

    if extra_ids:
        r_extra = await db.execute(
            select(
                Product.id,
                Product.nombre,
                Product.sku,
                Product.plu_balanza,
                Product.precio_venta,
                Product.precio_regular,
                Product.imagen_url,
            ).where(Product.id.in_(extra_ids), Product.company_id == company_id)
        )
        for p in r_extra.all():
            all_rows.append((p.id, p.nombre, p.sku, p.plu_balanza, p.precio_venta, p.precio_regular, p.imagen_url, False, "Bovino"))

    # Fallback si no hay plantillas asociadas
    if not all_rows:
        r_fallback = await db.execute(
            select(
                Product.id,
                Product.nombre,
                Product.sku,
                Product.plu_balanza,
                Product.precio_venta,
                Product.precio_regular,
                Product.imagen_url,
            )
            .where(
                Product.company_id == company_id,
                Product.activo == True,
                Product.plu_balanza.isnot(None),
                Product.plu_balanza <= 400,
            )
            .limit(30)
        )
        for p in r_fallback.all():
            all_rows.append((p.id, p.nombre, p.sku, p.plu_balanza, p.precio_venta, p.precio_regular, p.imagen_url, False, "Bovino"))

    items = []
    has_custom_visibility = len(visible_set) > 0

    for row in all_rows:
        pid = str(row[0])
        nombre = row[1] or ""
        sku = row[2]
        plu = row[3]
        pv = Decimal(str(row[4] or 0))
        pr = Decimal(str(row[5] or 0))
        img_url = row[6] if len(row) > 6 else None
        es_subprod = row[7] if len(row) > 7 else False
        especie = row[8] if len(row) > 8 else "Bovino"

        # Clasificación
        cat = "Vacuno"
        nom_l = nombre.lower()
        esp_l = (especie or "").lower()
        if "porcino" in esp_l or "cerdo" in nom_l:
            cat = "Cerdo"
        elif "pollo" in nom_l or "ave" in nom_l:
            cat = "Pollo / Aves"
        elif "embutido" in nom_l or "chorizo" in nom_l or "morcilla" in nom_l:
            cat = "Embutidos"

        # Detección de oferta / promoción
        en_promo = False
        precio_anterior = None
        porcentaje_desc = None
        badge_promo = None
        ahorro_gs = None

        if pr > pv and pv > 0:
            en_promo = True
            precio_anterior = pr
            porcentaje_desc = ((pr - pv) / pr * 100).quantize(Decimal("0.1"))
            badge_promo = "OFERTA"
            ahorro_gs = (pr - pv)

        # Precio en Reales (BRL)
        precio_brl = ((pv / cot_brl).quantize(Decimal("0.01"))) if cot_brl > 0 and pv > 0 else None

        # Visibilidad: todo producto de CARNICOS con movimiento en 7 días y foto es visible automáticamente
        if pid in carnicos_7d_ids:
            is_visible = True
        elif has_custom_visibility:
            is_visible = pid in visible_set
        else:
            is_visible = not es_subprod

        # Limpieza de nombre para pizarra de TV
        display_name = nombre
        if display_name.upper().startswith("ML "):
            display_name = display_name[3:].strip()
        if display_name.upper().endswith(" KG"):
            display_name = display_name[:-3].strip()

        orden = order_map.get(pid, plu if plu else 999)

        items.append({
            "producto_id": pid,
            "nombre": display_name,
            "sku": sku,
            "plu": plu,
            "categoria": cat,
            "precio": pv,
            "precio_anterior": precio_anterior,
            "precio_brl": precio_brl,
            "ahorro_gs": ahorro_gs,
            "en_promo": en_promo,
            "badge_promo": badge_promo,
            "porcentaje_descuento": porcentaje_desc,
            "imagen_url": img_url,
            "visible_en_tv": is_visible,
            "orden": orden,
            "stock_kg": None,
        })

    # Ordenar: visibles primero, luego por orden asignado, luego alfabéticamente
    items.sort(key=lambda x: (not x["visible_en_tv"], x["orden"], x["nombre"]))

    return {
        "titulo": "EXTRA SUPERMERCADO · CARNICERÍA",
        "subtitulo": "Precios de Salón y Ofertas en Vivo",
        "cotizacion_brl": cot_brl,
        "updated_at": datetime.utcnow(),
        "cuts": items,
    }


async def update_tv_cuts_visibility(
    db: AsyncSession, company_id: str, visible_product_ids: list[str], order_ids: Optional[list[str]] = None
) -> dict:
    """Save TV digital cuts visibility and order to settings_company."""
    val = json.dumps({
        "visible_product_ids": visible_product_ids,
        "order_ids": order_ids or visible_product_ids,
        "updated_at": datetime.utcnow().isoformat(),
    })
    await db.execute(
        text("""
            INSERT INTO settings_company (id, company_id, key, value, created_at, updated_at)
            VALUES (gen_random_uuid(), :cid, :k, :v, now(), now())
            ON CONFLICT (company_id, key) DO UPDATE SET value = :v, updated_at = now()
        """),
        {"cid": company_id, "k": _TV_CONFIG_KEY, "v": val},
    )
    await db.commit()
    return await get_tv_cuts(db, company_id)


async def get_butchery_orders(db: AsyncSession, company_id: str, limit: int = 50, offset: int = 0) -> list[dict]:
    q = select(ProductionOrder).where(
        ProductionOrder.company_id == company_id,
        ProductionOrder.area == "carniceria",
    ).order_by(ProductionOrder.created_at.desc()).limit(limit).offset(offset)
    r = await db.execute(q)
    orders = r.scalars().all()
    result = []
    for o in orders:
        batches_q = select(
            ProductionBatch.producto_id,
            sa_func.sum(ProductionBatch.cantidad_obtenida).label("total_obtenido"),
        ).where(ProductionBatch.orden_id == o.id).group_by(ProductionBatch.producto_id)
        batches_r = await db.execute(batches_q)
        cortes = []
        for row in batches_r.all():
            prod_nombre = await _get_product_name(db, row.producto_id)
            cortes.append({"producto_id": str(row.producto_id), "producto_nombre": prod_nombre, "cantidad": float(row.total_obtenido or 0)})
        result.append({
            **{c.name: getattr(o, c.name) for c in o.__table__.columns},
            "cortes": cortes,
        })
    return result


async def get_butchery_yield_report(
    db: AsyncSession, company_id: str, desde: Optional[datetime] = None, hasta: Optional[datetime] = None,
) -> list[dict]:
    q = select(ProductionOrder).where(
        ProductionOrder.company_id == company_id,
        ProductionOrder.area == "carniceria",
        ProductionOrder.estado == "completada",
    )
    if desde:
        q = q.where(ProductionOrder.fecha_fin >= desde)
    if hasta:
        q = q.where(ProductionOrder.fecha_fin <= _end_of_day(hasta))
    q = q.order_by(ProductionOrder.fecha_fin.desc())
    r = await db.execute(q)
    orders = r.scalars().all()

    report = []
    for o in orders:
        insumos = o.insumos_usados or {}
        template_nombre = insumos.get("template_nombre", "N/A")
        peso_entrada = float(insumos.get("peso_entrada_kg", 0))
        costo_total = float(insumos.get("costo_total_gs", 0))

        batches_q = select(
            ProductionBatch.producto_id,
            sa_func.sum(ProductionBatch.cantidad_obtenida).label("total_obtenido"),
        ).where(ProductionBatch.orden_id == o.id).group_by(ProductionBatch.producto_id)
        batches_r = await db.execute(batches_q)
        corte_results = []
        for row in batches_r.all():
            prod_nombre = await _get_product_name(db, row.producto_id)
            corte_results.append({
                "producto_id": str(row.producto_id),
                "producto_nombre": prod_nombre,
                "peso_obtenido": float(row.total_obtenido or 0),
            })

        peso_obtenido = sum(c["peso_obtenido"] for c in corte_results)
        merma = peso_entrada - peso_obtenido
        merma_pct = (merma / peso_entrada * 100) if peso_entrada > 0 else 0

        report.append({
            "orden_id": str(o.id),
            "template_nombre": template_nombre,
            "fecha": o.fecha_fin.isoformat() if o.fecha_fin else None,
            "peso_entrada": round(peso_entrada, 2),
            "costo_total": round(costo_total, 2),
            "peso_obtenido": round(peso_obtenido, 2),
            "rendimiento": round(peso_obtenido / peso_entrada * 100, 2) if peso_entrada > 0 else 0,
            "merma_kg": round(merma, 2),
            "merma_porcentaje": round(merma_pct, 2),
            "cortes": corte_results,
        })
    return report


# ============================================================
# BAKERY — PLAN DIARIO + RECETAS ESCALABLES
# ============================================================

async def list_bakery_plans(db: AsyncSession, company_id: str, dia_semana: Optional[int] = None) -> list[dict]:
    q = select(BakeryDailyPlan).where(BakeryDailyPlan.company_id == company_id)
    if dia_semana is not None:
        q = q.where(BakeryDailyPlan.dia_semana == dia_semana)
    q = q.order_by(BakeryDailyPlan.dia_semana, BakeryDailyPlan.nombre)
    r = await db.execute(q)
    plans = r.scalars().all()

    result = []
    for p in plans:
        items_q = select(BakeryPlanItem).where(BakeryPlanItem.plan_id == p.id).order_by(BakeryPlanItem.prioridad)
        items_r = await db.execute(items_q)
        items = items_r.scalars().all()
        result.append({
            **{c.name: getattr(p, c.name) for c in p.__table__.columns},
            "items": [
                {
                    **{c.name: getattr(it, c.name) for c in it.__table__.columns},
                    "receta_nombre": await _get_recipe_name(db, it.receta_id),
                }
                for it in items
            ],
        })
    return result


async def get_bakery_plan(db: AsyncSession, plan_id: str) -> Optional[dict]:
    r = await db.execute(select(BakeryDailyPlan).where(BakeryDailyPlan.id == plan_id))
    p = r.scalar_one_or_none()
    if not p:
        return None
    items_q = select(BakeryPlanItem).where(BakeryPlanItem.plan_id == p.id).order_by(BakeryPlanItem.prioridad)
    items_r = await db.execute(items_q)
    items = items_r.scalars().all()
    return {
        **{c.name: getattr(p, c.name) for c in p.__table__.columns},
        "items": [
            {
                **{c.name: getattr(it, c.name) for c in it.__table__.columns},
                "receta_nombre": await _get_recipe_name(db, it.receta_id),
            }
            for it in items
        ],
    }


async def _get_recipe_name(db: AsyncSession, receta_id: UUID) -> Optional[str]:
    r = await db.execute(select(ProductionRecipe.nombre).where(ProductionRecipe.id == receta_id))
    row = r.scalar_one_or_none()
    return str(row) if row else None


async def create_bakery_plan(db: AsyncSession, company_id: str, data) -> dict:
    p = BakeryDailyPlan(
        company_id=company_id,
        nombre=data.nombre,
        dia_semana=data.dia_semana,
    )
    db.add(p)
    await db.flush()

    for item in data.items:
        pi = BakeryPlanItem(
            plan_id=p.id,
            receta_id=item.receta_id,
            cantidad_objetivo=item.cantidad_objetivo,
            prioridad=item.prioridad,
        )
        db.add(pi)
    await db.commit()
    return await get_bakery_plan(db, str(p.id))


async def delete_bakery_plan(db: AsyncSession, plan_id: str) -> bool:
    r = await db.execute(select(BakeryDailyPlan).where(BakeryDailyPlan.id == plan_id))
    p = r.scalar_one_or_none()
    if not p:
        return False
    await db.execute(delete(BakeryPlanItem).where(BakeryPlanItem.plan_id == p.id))
    await db.delete(p)
    await db.commit()
    return True


async def scale_recipe(db: AsyncSession, company_id: str, receta_id: str, cantidad_deseada: Decimal) -> dict:
    """Scale a recipe to produce a desired quantity."""
    r = await db.execute(select(ProductionRecipe).where(
        ProductionRecipe.id == receta_id,
        ProductionRecipe.company_id == company_id,
    ))
    rec = r.scalar_one_or_none()
    if not rec:
        raise ValueError("Receta no encontrada")

    items_q = select(ProductionRecipeItem).where(ProductionRecipeItem.receta_id == rec.id)
    items_r = await db.execute(items_q)
    items = items_r.scalars().all()

    factor = cantidad_deseada / rec.cantidad_esperada if rec.cantidad_esperada > 0 else Decimal("1")

    prod_nombre = await _get_product_name(db, rec.producto_terminado_id)
    insumos = []
    for item in items:
        insumo_nombre = await _get_product_name(db, item.producto_id)
        insumos.append({
            "producto_id": str(item.producto_id),
            "producto_nombre": insumo_nombre,
            "cantidad_base": float(item.cantidad),
            "cantidad_escalada": float((item.cantidad * factor).quantize(Decimal("0.001"))),
            "unidad": item.unidad_medida,
        })

    return {
        "receta_nombre": rec.nombre,
        "producto_terminado": prod_nombre,
        "cantidad_base": float(rec.cantidad_esperada),
        "cantidad_deseada": float(cantidad_deseada),
        "factor_escala": float(factor.quantize(Decimal("0.0001"))),
        "items": [
            {
                "producto_id": str(item.producto_id),
                "producto_nombre": await _get_product_name(db, item.producto_id),
                "cantidad": float(item.cantidad),
                "unidad": item.unidad_medida,
            }
            for item in items
        ],
        "insumos_totales": insumos,
    }


async def execute_bakery_plan(db: AsyncSession, company_id: str, data) -> dict:
    """Execute a daily plan: create one production order per item, scaled to target."""
    r = await db.execute(select(BakeryDailyPlan).where(
        BakeryDailyPlan.id == data.plan_id,
        BakeryDailyPlan.company_id == company_id,
    ))
    plan = r.scalar_one_or_none()
    if not plan:
        raise ValueError("Plan diario no encontrado")

    items_q = select(BakeryPlanItem).where(BakeryPlanItem.plan_id == plan.id).order_by(BakeryPlanItem.prioridad)
    items_r = await db.execute(items_q)
    items = items_r.scalars().all()
    if not items:
        raise ValueError("El plan no tiene items")

    today = data.fecha_ejecucion or date.today()
    now = datetime.utcnow()
    ajustes = data.ajustes or {}
    ordenes = []

    for item in items:
        rec_r = await db.execute(select(ProductionRecipe).where(ProductionRecipe.id == item.receta_id))
        rec = rec_r.scalar_one_or_none()
        if not rec:
            continue

        target = ajustes.get(str(item.receta_id), item.cantidad_objetivo)
        factor = target / rec.cantidad_esperada if rec.cantidad_esperada > 0 else Decimal("1")

        insumos_q = select(ProductionRecipeItem).where(ProductionRecipeItem.receta_id == rec.id)
        insumos_r = await db.execute(insumos_q)
        insumos = insumos_r.scalars().all()

        insumos_usados = {}
        for ins in insumos:
            scaled = float((ins.cantidad * factor).quantize(Decimal("0.001")))
            insumos_usados[str(ins.producto_id)] = scaled

        order = ProductionOrder(
            company_id=company_id,
            receta_id=rec.id,
            area="panaderia",
            cantidad_objetivo=target,
            estado="planificada",
            fecha_inicio=now,
            fecha_vencimiento=today + timedelta(days=2),
            responsable_id=data.responsable_id,
            notas=data.notas or f"Plan: {plan.nombre} — {today.isoformat()}",
            insumos_usados={"plan_id": str(plan.id), "plan_nombre": plan.nombre, "insumos": insumos_usados},
        )
        db.add(order)
        await db.flush()
        ordenes.append(order)

    await db.commit()

    order_responses = []
    for o in ordenes:
        rec_nombre = await _get_recipe_name(db, o.receta_id) if o.receta_id else None
        order_responses.append({
            **{c.name: getattr(o, c.name) for c in o.__table__.columns},
            "receta_nombre": rec_nombre,
            "responsable_nombre": None,
        })

    return {
        "plan_nombre": plan.nombre,
        "fecha": today.isoformat(),
        "ordenes_creadas": len(ordenes),
        "ordenes": order_responses,
    }


async def execute_bakery_quick_batch(db: AsyncSession, company_id: str, data: BakeryQuickBatchInput) -> dict:
    """Registra una horneada rápida en 1 tap:
    - Descuenta insumos (harina) en inventario real.
    - Incrementa el stock de pan terminado para la balanza (evitando saldos negativos).
    - Genera orden de producción y lote completados con trazabilidad.
    """
    # 1. Obtener producto pan
    try:
        pan_uuid = UUID(str(data.producto_pan_id))
    except Exception:
        raise ValueError("ID de producto pan inválido")

    r_pan = await db.execute(select(Product).where(Product.id == pan_uuid, Product.company_id == company_id))
    pan = r_pan.scalar_one_or_none()
    if not pan:
        raise ValueError(f"Producto pan con ID {data.producto_pan_id} no encontrado")

    # 2. Almacén destino/origen
    wh_id = None
    if data.almacen_id:
        try:
            wh_id = UUID(str(data.almacen_id))
        except Exception:
            pass
    if not wh_id:
        r_wh = await db.execute(
            select(Warehouse.id)
            .where(Warehouse.company_id == company_id, Warehouse.activo == True)
            .order_by(Warehouse.es_principal.desc(), Warehouse.created_at.asc())
            .limit(1)
        )
        wh_id = r_wh.scalar_one_or_none()

    if not wh_id:
        raise ValueError("No se encontró almacén activo en la empresa para registrar inventario")

    # 3. Insumo harina
    harina = None
    if data.insumo_harina_id:
        try:
            harina_uuid = UUID(str(data.insumo_harina_id))
            r_harina = await db.execute(select(Product).where(Product.id == harina_uuid, Product.company_id == company_id))
            harina = r_harina.scalar_one_or_none()
        except Exception:
            pass

    if not harina:
        # Auto-búsqueda de harina de trigo en el catálogo
        r_harina = await db.execute(
            select(Product)
            .where(
                Product.company_id == company_id,
                Product.activo == True,
                Product.nombre.ilike("%HARINA%"),
            )
            .order_by(Product.created_at.asc())
            .limit(1)
        )
        harina = r_harina.scalar_one_or_none()

    kilos_pan = Decimal(str(data.kilos_producidos))
    kilos_harina = Decimal(str(data.kilos_harina_usada or 0))
    now = datetime.utcnow()
    today = date.today()
    lote_cod = f"PAN-{today.strftime('%Y%m%d')}-{int(now.timestamp()) % 10000:04d}"

    # 4. Crear orden de producción completada
    order = ProductionOrder(
        company_id=company_id,
        area="panaderia",
        cantidad_objetivo=kilos_pan,
        producto_obtenido=kilos_pan,
        estado="completada",
        deposito_origen_id=wh_id,
        deposito_destino_id=wh_id,
        lote_codigo=lote_cod,
        fecha_inicio=now,
        fecha_fin=now,
        fecha_vencimiento=today + timedelta(days=2),
        responsable_id=UUID(str(data.responsable_id)) if data.responsable_id else None,
        notas=data.notas or f"Horneada Rápida: {pan.nombre} ({float(kilos_pan)} kg)",
        insumos_usados={
            "pan_id": str(pan.id),
            "pan_nombre": pan.nombre,
            "kilos_producidos": float(kilos_pan),
            "harina_id": str(harina.id) if harina else None,
            "harina_nombre": harina.nombre if harina else "Sin descuento harina",
            "kilos_harina": float(kilos_harina),
        },
    )
    db.add(order)
    await db.flush()

    # 5. Crear lote de producción
    batch = ProductionBatch(
        company_id=company_id,
        orden_id=order.id,
        producto_id=pan.id,
        cantidad_obtenida=kilos_pan,
        fecha_produccion=now,
        fecha_vencimiento=today + timedelta(days=2),
        lote_codigo=lote_cod,
        costo_unitario=pan.costo_unitario or Decimal("0"),
    )
    db.add(batch)

    # 6. Descontar harina de Stock si aplica
    nuevo_stock_harina = 0.0
    if harina and kilos_harina > 0:
        cant_harina_int = int(round(float(kilos_harina)))
        stk_harina_r = await db.execute(
            select(Stock).where(Stock.warehouse_id == wh_id, Stock.product_id == harina.id)
        )
        stk_harina = stk_harina_r.scalar_one_or_none()
        if stk_harina:
            stk_harina.cantidad = stk_harina.cantidad - cant_harina_int
            nuevo_stock_harina = float(stk_harina.cantidad)
        else:
            stk_harina = Stock(
                warehouse_id=wh_id,
                product_id=harina.id,
                cantidad=-cant_harina_int,
                costo_unitario=harina.costo_unitario or Decimal("0"),
            )
            db.add(stk_harina)
            nuevo_stock_harina = float(-cant_harina_int)

        mov_harina = InventoryMovement(
            company_id=company_id,
            warehouse_id=wh_id,
            product_id=harina.id,
            tipo="salida_produccion",
            cantidad=cant_harina_int,
            costo_unitario=harina.costo_unitario or Decimal("0"),
            referencia_type="supermer_production_order",
            referencia_id=order.id,
            motivo=f"Horneada rápida: Insumo harina para {pan.nombre} ({float(kilos_harina)} kg)",
            user_id=order.responsable_id,
        )
        db.add(mov_harina)

    # 7. Incrementar stock de Pan
    cant_pan_int = int(round(float(kilos_pan)))
    stk_pan_r = await db.execute(
        select(Stock).where(Stock.warehouse_id == wh_id, Stock.product_id == pan.id)
    )
    stk_pan = stk_pan_r.scalar_one_or_none()
    if stk_pan:
        stk_pan.cantidad = stk_pan.cantidad + cant_pan_int
        nuevo_stock_pan = float(stk_pan.cantidad)
    else:
        stk_pan = Stock(
            warehouse_id=wh_id,
            product_id=pan.id,
            cantidad=cant_pan_int,
            costo_unitario=pan.costo_unitario or Decimal("0"),
        )
        db.add(stk_pan)
        nuevo_stock_pan = float(cant_pan_int)

    mov_pan = InventoryMovement(
        company_id=company_id,
        warehouse_id=wh_id,
        product_id=pan.id,
        tipo="entrada_produccion",
        cantidad=cant_pan_int,
        costo_unitario=pan.costo_unitario or Decimal("0"),
        referencia_type="supermer_production_order",
        referencia_id=order.id,
        motivo=f"Horneada rápida terminada: {pan.nombre} ({float(kilos_pan)} kg)",
        user_id=order.responsable_id,
    )
    db.add(mov_pan)

    await db.commit()

    return {
        "success": True,
        "order_id": str(order.id),
        "producto_pan_nombre": pan.nombre,
        "kilos_producidos": float(kilos_pan),
        "kilos_harina_descontada": float(kilos_harina),
        "nuevo_stock_pan": nuevo_stock_pan,
        "nuevo_stock_harina": nuevo_stock_harina,
        "lote_codigo": lote_cod,
        "detail": f"Horneada de {pan.nombre} registrada con éxito. Stock alimentado en balanza.",
    }


# ============================================================
# VERDULERÍA — RECEPCIÓN CON CALIDAD
# ============================================================

async def list_receive_batches(db: AsyncSession, company_id: str, producto_id: Optional[str] = None,
                               proveedor_id: Optional[str] = None, limit: int = 50, offset: int = 0) -> list[dict]:
    q = select(ReceiveBatch).where(ReceiveBatch.company_id == company_id)
    if producto_id:
        q = q.where(ReceiveBatch.producto_id == producto_id)
    if proveedor_id:
        q = q.where(ReceiveBatch.proveedor_id == proveedor_id)
    q = q.order_by(ReceiveBatch.fecha_recepcion.desc()).limit(limit).offset(offset)
    r = await db.execute(q)
    batches = r.scalars().all()
    today = date.today()
    result = []
    for b in batches:
        prod_name = await _get_product_name(db, b.producto_id)
        result.append({
            **{c.name: getattr(b, c.name) for c in b.__table__.columns},
            "producto_nombre": prod_name,
            "dias_para_vencer": (b.fecha_vencimiento_estimada - today).days if b.fecha_vencimiento_estimada else None,
        })
    return result


async def create_receive_batch(db: AsyncSession, company_id: str, data: ReceiveBatchCreate, user_id: str) -> dict:
    calidad = data.calidad if data.calidad in ("premium", "estandar", "descuento", "rechazado") else "estandar"
    aceptada = data.cantidad_recibida if calidad != "rechazado" else Decimal("0")

    batch = ReceiveBatch(
        company_id=company_id,
        producto_id=data.producto_id,
        proveedor_id=data.proveedor_id,
        cantidad_recibida=data.cantidad_recibida,
        cantidad_aceptada=aceptada,
        calidad=ReceiveQualityGrade(calidad),
        precio_unitario=data.precio_unitario,
        fecha_recepcion=data.fecha_recepcion or date.today(),
        fecha_vencimiento_estimada=data.fecha_vencimiento_estimada,
        lote_proveedor=data.lote_proveedor,
        lote_codigo_interno=f"RV{date.today().strftime('%y%m%d')}-{company_id[:4]}",
        nota_calidad=data.nota_calidad,
        rechazo_motivo=data.rechazo_motivo if calidad == "rechazado" else None,
        registrado_por=user_id,
    )
    db.add(batch)
    await db.flush()

    # Si es rechazado o descuento, registrar merma inmediata
    if calidad in ("rechazado", "descuento"):
        w = WasteLog(
            company_id=company_id,
            area="verduleria",
            producto_id=data.producto_id,
            cantidad=0 if calidad == "descuento" else data.cantidad_recibida,
            costo_unitario=data.precio_unitario,
            costo_total=(data.precio_unitario or 0) * (data.cantidad_recibida if calidad == "rechazado" else 0),
            tipo_merma="merma_natural" if calidad == "descuento" else "devolucion",
            motivo=f"Calidad {calidad} en recepción: {data.rechazo_motivo or data.nota_calidad or ''}",
            registrado_por=user_id,
        )
        db.add(w)

    await db.commit()
    await db.refresh(batch)

    return {
        **{c.name: getattr(batch, c.name) for c in batch.__table__.columns},
        "producto_nombre": await _get_product_name(db, batch.producto_id),
        "dias_para_vencer": (batch.fecha_vencimiento_estimada - date.today()).days if batch.fecha_vencimiento_estimada else None,
    }


async def get_receive_batch(db: AsyncSession, batch_id: str) -> Optional[dict]:
    r = await db.execute(select(ReceiveBatch).where(ReceiveBatch.id == batch_id))
    b = r.scalar_one_or_none()
    if not b:
        return None
    prod_name = await _get_product_name(db, b.producto_id)
    return {
        **{c.name: getattr(b, c.name) for c in b.__table__.columns},
        "producto_nombre": prod_name,
        "dias_para_vencer": (b.fecha_vencimiento_estimada - date.today()).days if b.fecha_vencimiento_estimada else None,
    }


# ═══════════════════════════════════════════════════════════════
# FRESHNESS AUDIT (AUDITORÍA DIARIA)
# ═══════════════════════════════════════════════════════════════

async def list_freshness_audits(db: AsyncSession, company_id: str, producto_id: Optional[str] = None,
                                limit: int = 50, offset: int = 0) -> list[dict]:
    q = select(FreshnessAudit).where(FreshnessAudit.company_id == company_id)
    if producto_id:
        q = q.where(FreshnessAudit.producto_id == producto_id)
    q = q.order_by(FreshnessAudit.audited_at.desc()).limit(limit).offset(offset)
    r = await db.execute(q)
    audits = r.scalars().all()
    result = []
    for a in audits:
        prod_name = await _get_product_name(db, a.producto_id)
        batch_calidad = None
        if a.batch_id:
            br = await db.execute(select(ReceiveBatch.calidad).where(ReceiveBatch.id == a.batch_id))
            bc = br.scalar_one_or_none()
            batch_calidad = str(bc.value) if bc else None
        result.append({
            **{c.name: getattr(a, c.name) for c in a.__table__.columns},
            "producto_nombre": prod_name,
            "batch_calidad": batch_calidad,
        })
    return result


async def create_freshness_audit(db: AsyncSession, company_id: str, data: FreshnessAuditCreate, user_id: str) -> dict:
    if data.calidad_actual not in ("bueno", "regular", "malo"):
        raise ValueError("calidad_actual must be bueno/regular/malo")

    audit = FreshnessAudit(
        company_id=company_id,
        producto_id=data.producto_id,
        batch_id=data.batch_id,
        calidad_actual=FreshnessGrade(data.calidad_actual),
        firmeza=data.firmeza,
        color=data.color,
        aspecto_general=data.aspecto_general,
        notas=data.notas,
        audited_by=user_id,
    )

    # Auto-markdown si es "regular" o "malo"
    triggered = False
    if data.calidad_actual in ("regular", "malo"):
        r = await db.execute(select(Product).where(Product.id == data.producto_id, Product.company_id == company_id))
        p = r.scalar_one_or_none()
        if p and p.precio_venta and float(p.precio_venta) > 0:
            dto = Decimal("20") if data.calidad_actual == "regular" else Decimal("50")
            original = p.precio_venta
            markdown = (original * (1 - dto / 100)).quantize(Decimal("0"))
            ml = MarkdownLog(
                company_id=company_id,
                producto_id=data.producto_id,
                receive_batch_id=data.batch_id,
                descuento_porcentaje=dto,
                precio_original=original,
                precio_markdown=markdown,
                creado_por=user_id,
                motivo=f"Auditoría frescura: {data.calidad_actual}",
            )
            db.add(ml)
            triggered = True

    audit.triggered_markdown = triggered
    db.add(audit)
    await db.commit()
    await db.refresh(audit)

    prod_name = await _get_product_name(db, audit.producto_id)
    return {
        **{c.name: getattr(audit, c.name) for c in audit.__table__.columns},
        "producto_nombre": prod_name,
    }


# ═══════════════════════════════════════════════════════════════
# SUPPLIER SCORECARD
# ═══════════════════════════════════════════════════════════════

async def list_supplier_scorecards(db: AsyncSession, company_id: str, proveedor_id: Optional[str] = None,
                                   limit: int = 50, offset: int = 0) -> list[dict]:
    q = select(SupplierScorecard).where(SupplierScorecard.company_id == company_id)
    if proveedor_id:
        q = q.where(SupplierScorecard.proveedor_id == proveedor_id)
    q = q.order_by(SupplierScorecard.puntaje_general.desc().nullslast()).limit(limit).offset(offset)
    r = await db.execute(q)
    cards = r.scalars().all()
    result = []
    for c in cards:
        result.append({
            **{col.name: getattr(c, col.name) for col in c.__table__.columns},
            "proveedor_nombre": None,
            "producto_nombre": await _get_product_name(db, c.producto_id),
        })
    return result


async def generate_supplier_scorecards(db: AsyncSession, company_id: str) -> dict:
    """Generate/refresh scorecards for all suppliers based on receive batches + waste."""
    quarter_start = date.today().replace(month=((date.today().month - 1) // 3) * 3 + 1, day=1)
    if quarter_start.month <= 3:
        quarter_start = quarter_start.replace(year=quarter_start.year)
    quarter_end = date.today()

    r = await db.execute(
        select(ReceiveBatch)
        .where(
            ReceiveBatch.company_id == company_id,
            ReceiveBatch.fecha_recepcion >= quarter_start,
            ReceiveBatch.fecha_recepcion <= quarter_end,
        )
    )
    batches = r.scalars().all()

    from collections import defaultdict
    by_supplier_product = defaultdict(lambda: {"total": Decimal("0"), "sum_quality": Decimal("0"), "count": 0, "rejects": 0, "costs": []})

    for b in batches:
        if not b.proveedor_id:
            continue
        key = (str(b.proveedor_id), str(b.producto_id))
        entry = by_supplier_product[key]
        entry["total"] += b.cantidad_recibida
        entry["count"] += 1
        quality_map = {"premium": 5, "estandar": 3, "descuento": 1, "rechazado": 0}
        entry["sum_quality"] += Decimal(quality_map.get(b.calidad.value, 3))
        if b.calidad == ReceiveQualityGrade.rechazado:
            entry["rejects"] += 1
        if b.precio_unitario:
            entry["costs"].append(float(b.precio_unitario))

    # Waste by supplier+product
    waste_q = await db.execute(
        select(WasteLog.producto_id, sa_func.sum(WasteLog.cantidad).label("total_waste"))
        .where(WasteLog.company_id == company_id, WasteLog.area == "verduleria")
        .group_by(WasteLog.producto_id)
    )
    waste_map = {str(row.producto_id): float(row.total_waste or 0) for row in waste_q.all()}

    created = 0
    for (prov_id, prod_id), entry in by_supplier_product.items():
        avg_quality = entry["sum_quality"] / Decimal(max(entry["count"], 1))
        merma_pct = Decimal(str(waste_map.get(prod_id, 0))) / max(entry["total"], Decimal("1")) * 100
        avg_price = Decimal(str(sum(entry["costs"]) / max(len(entry["costs"]), 1))) if entry["costs"] else None

        # Score: quality (0-40) + merma (0-30) + rejects (0-30)
        quality_score = float(avg_quality) / 5 * 40
        merma_score = max(0, 30 - float(merma_pct) * 2)
        reject_score = max(0, 30 - entry["rejects"] * 10)
        total_score = min(100, quality_score + merma_score + reject_score)

        if total_score >= 80:
            rec = "preferido"
        elif total_score >= 50:
            rec = "condicional"
        else:
            rec = "evitar"

        qual_label = "premium" if float(avg_quality) >= 4 else "estandar" if float(avg_quality) >= 2 else "descuento"

        existing = await db.execute(
            select(SupplierScorecard).where(
                SupplierScorecard.company_id == company_id,
                SupplierScorecard.proveedor_id == prov_id,
                SupplierScorecard.producto_id == prod_id,
            )
        )
        card = existing.scalar_one_or_none()
        if card:
            card.total_recibido = entry["total"]
            card.calidad_promedio = qual_label
            card.merma_porcentaje = merma_pct
            card.rechazos = entry["rejects"]
            card.total_entregas = entry["count"]
            card.precio_promedio = avg_price
            card.puntaje_general = Decimal(str(total_score)).quantize(Decimal("0.1"))
            card.recomendacion = rec
            card.periodo_fin = quarter_end
        else:
            card = SupplierScorecard(
                company_id=company_id,
                proveedor_id=prov_id,
                producto_id=prod_id,
                total_recibido=entry["total"],
                calidad_promedio=qual_label,
                merma_porcentaje=merma_pct,
                rechazos=entry["rejects"],
                total_entregas=entry["count"],
                precio_promedio=avg_price,
                puntaje_general=Decimal(str(total_score)).quantize(Decimal("0.1")),
                recomendacion=rec,
                periodo_inicio=quarter_start,
                periodo_fin=quarter_end,
            )
            db.add(card)
        created += 1

    await db.commit()
    return {"scorecards_actualizados": created, "periodo": f"{quarter_start} - {quarter_end}"}


# ═══════════════════════════════════════════════════════════════
# MARKDOWN POR LOTE (TRIAGE ROOM)
# ═══════════════════════════════════════════════════════════════

async def auto_apply_markdown_by_batch(db: AsyncSession, company_id: str, data) -> dict:
    """Apply markdowns per receive batch based on days to expiry."""
    today = date.today()
    r = await db.execute(
        select(ReceiveBatch).where(
            ReceiveBatch.company_id == company_id,
            ReceiveBatch.fecha_vencimiento_estimada.isnot(None),
        )
    )
    batches = r.scalars().all()
    applied = 0
    total_dto = Decimal("0")
    products_affected = []

    for b in batches:
        if not b.fecha_vencimiento_estimada:
            continue
        remaining = (b.fecha_vencimiento_estimada - today).days
        dto = None
        if remaining <= data.dias_umbral_rojo:
            dto = Decimal("50")
        elif remaining <= data.dias_umbral_amarillo:
            dto = Decimal("20")

        if dto is None:
            continue

        prod_r = await db.execute(select(Product).where(Product.id == b.producto_id))
        p = prod_r.scalar_one_or_none()
        if not p or not p.precio_venta or p.precio_venta <= 0:
            continue

        original = p.precio_venta
        markdown = (original * (1 - dto / 100)).quantize(Decimal("0"))

        ml = MarkdownLog(
            company_id=company_id,
            producto_id=b.producto_id,
            receive_batch_id=b.id,
            descuento_porcentaje=dto,
            precio_original=original,
            precio_markdown=markdown,
            motivo=f"Auto-markdown por vencimiento ({remaining}d restantes)",
        )
        db.add(ml)
        applied += 1
        total_dto += dto
        prod_name = await _get_product_name(db, b.producto_id)
        products_affected.append({
            "producto_id": str(b.producto_id),
            "producto_nombre": prod_name,
            "dias_restantes": remaining,
            "descuento": float(dto),
        })

    await db.commit()
    avg_dto = (total_dto / Decimal(max(applied, 1))).quantize(Decimal("0.1"))
    return {
        "markdowns_aplicados": applied,
        "total_descuento_promedio": avg_dto,
        "productos": products_affected,
    }


# ═══════════════════════════════════════════════════════════════
# FORECAST ENHANCED (CON ESTACIONALIDAD)
# ═══════════════════════════════════════════════════════════════

async def generate_enhanced_forecast(db: AsyncSession, company_id: str, data: ForecastEnhanceInput) -> dict:
    """Generate forecasts with seasonality: same week last year + recent trend."""
    from collections import defaultdict
    from datetime import timedelta

    q_products = select(Product).where(Product.company_id == company_id)
    if data.producto_ids:
        q_products = q_products.where(Product.id.in_(data.producto_ids))
    r = await db.execute(q_products)
    products = r.scalars().all()

    today = date.today()
    # Target next N days
    target_start = today + timedelta(days=1)
    target_end = today + timedelta(days=data.periodo_dias)
    same_week_last_year_start = target_start - timedelta(weeks=52)
    same_week_last_year_end = target_end - timedelta(weeks=52)

    created = 0

    for p in products:
        # Get sales from same week last year (simplified: from PurchaseForecast data)
        last_year_q = await db.execute(
            select(PurchaseForecast)
            .where(
                PurchaseForecast.company_id == company_id,
                PurchaseForecast.producto_id == p.id,
                PurchaseForecast.fecha_pronosticada >= same_week_last_year_start,
                PurchaseForecast.fecha_pronosticada <= same_week_last_year_end,
            )
        )
        last_year = {str(r.fecha_pronosticada): float(r.cantidad_pronosticada) for r in last_year_q.scalars().all()}

        # Get recent waste ratio for this product
        waste_q = await db.execute(
            select(sa_func.coalesce(sa_func.sum(WasteLog.cantidad), 0))
            .where(
                WasteLog.company_id == company_id,
                WasteLog.producto_id == p.id,
                WasteLog.area == "verduleria",
                WasteLog.fecha >= today - timedelta(days=30),
            )
        )
        waste_total = float(waste_q.scalar() or 0)

        # Get recent receive qtys
        receive_q = await db.execute(
            select(sa_func.coalesce(sa_func.sum(ReceiveBatch.cantidad_aceptada), 0))
            .where(
                ReceiveBatch.company_id == company_id,
                ReceiveBatch.producto_id == p.id,
                ReceiveBatch.fecha_recepcion >= today - timedelta(days=30),
            )
        )
        receive_total = float(receive_q.scalar() or 0)
        waste_ratio = min(1.0, waste_total / max(receive_total, 1))

        # Calculate seasonal factor from stock movement
        now = datetime.utcnow()
        cur = target_start
        while cur <= target_end:
            # Base: historical average from last year
            ly_key = str(cur)
            base_qty = Decimal(str(last_year.get(ly_key, 0)))
            if base_qty <= 0:
                base_qty = Decimal("10")  # minimum default

            # Apply waste adjustment
            adjusted = base_qty * (Decimal("1") + Decimal(str(waste_ratio)))
            # Seasonal factor: same month last year
            seasonal = Decimal("1.0")

            forecast = PurchaseForecast(
                company_id=company_id,
                producto_id=p.id,
                fecha_pronosticada=cur,
                cantidad_pronosticada=adjusted.quantize(Decimal("0.001")),
                periodo_used=data.periodo_dias,
                estacionalidad_factor=seasonal,
                venta_semana_anterior=Decimal(str(receive_total)),
                venta_misma_semana_anio_anterior=base_qty,
                fecha_generacion=now,
            )
            db.add(forecast)
            created += 1
            cur += timedelta(days=1)

    await db.commit()
    return {"forecasts_generados": created, "periodo_dias": data.periodo_dias, "productos": len(products)}


async def get_produce_dashboard(db: AsyncSession, company_id: str) -> dict:
    """Dashboard stats specific to verdulería."""
    today = date.today()

    r = await db.execute(
        select(sa_func.count(ReceiveBatch.id))
        .where(ReceiveBatch.company_id == company_id, ReceiveBatch.fecha_recepcion == today)
    )
    recepciones_hoy = r.scalar() or 0

    r = await db.execute(
        select(sa_func.coalesce(sa_func.sum(ReceiveBatch.cantidad_recibida), 0))
        .where(ReceiveBatch.company_id == company_id, ReceiveBatch.fecha_recepcion == today)
    )
    kg_recibidos_hoy = float(r.scalar() or 0)

    r = await db.execute(
        select(sa_func.count(FreshnessAudit.id))
        .where(
            FreshnessAudit.company_id == company_id,
            sa_func.date(FreshnessAudit.audited_at) == today,
        )
    )
    auditorias_hoy = r.scalar() or 0

    r = await db.execute(
        select(sa_func.count())
        .select_from(ReceiveBatch)
        .where(
            ReceiveBatch.company_id == company_id,
            ReceiveBatch.calidad == ReceiveQualityGrade.rechazado,
            ReceiveBatch.fecha_recepcion >= today.replace(day=1),
        )
    )
    rechazos_mes = r.scalar() or 0

    r = await db.execute(
        select(SupplierScorecard).where(
            SupplierScorecard.company_id == company_id,
            SupplierScorecard.recomendacion == "evitar",
        )
    )
    proveedores_riesgo = len(r.scalars().all() or [])

    r = await db.execute(
        select(sa_func.count(ReceiveBatch.id))
        .where(
            ReceiveBatch.company_id == company_id,
            ReceiveBatch.fecha_vencimiento_estimada.isnot(None),
            ReceiveBatch.fecha_vencimiento_estimada <= today + timedelta(days=2),
            ReceiveBatch.calidad != ReceiveQualityGrade.rechazado,
        )
    )
    por_vencer_48h = r.scalar() or 0

    return {
        "recepciones_hoy": recepciones_hoy,
        "kg_recibidos_hoy": kg_recibidos_hoy,
        "auditorias_hoy": auditorias_hoy,
        "rechazos_mes": rechazos_mes,
        "proveedores_en_riesgo": proveedores_riesgo,
        "lotes_por_vencer_48h": por_vencer_48h,
    }
