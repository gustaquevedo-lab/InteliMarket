"""Inventory service — workflow doble aprobación (Gerencia + Administración),
audit trail inmutable, toma física con doble conteo ciego."""

from sqlalchemy import select, update, func, delete, or_, text
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, timezone
import uuid
from decimal import Decimal

from api.src.inventory.models import (
    Warehouse, Stock, InventoryMovement, StockLot,
    StockTransfer, StockTransferItem,
    InventoryAdjustment, InventoryAdjustmentItem,
    StockAdjustmentAuditLog,
    PhysicalInventorySession, PhysicalInventorySessionItem,
    MOTIVOS_AJUSTE, RIESGOS_CON_EVIDENCIA,
)
from api.src.inventory.schemas import (
    WarehouseCreate, MovementCreate, TransferCreate, AdjustmentCreate,
    ApproveAdjustmentBody, RejectAdjustmentBody,
    PhysicalSessionCreate, PhysicalSessionItemCountBody, PhysicalSessionItemReconcileBody,
)
from api.src.products.models import Product, ProductCategory


async def create_warehouse(db: AsyncSession, data: WarehouseCreate, default_company_id: uuid.UUID | None = None) -> dict:
    dump = data.model_dump(exclude_unset=True)
    if not dump.get("company_id") and default_company_id:
        dump["company_id"] = default_company_id
    if not dump.get("company_id"):
        raise ValueError("company_id es requerido")

    # Validar unicidad de código
    existing = await db.execute(
        select(Warehouse).where(
            Warehouse.company_id == dump["company_id"],
            Warehouse.codigo == dump["codigo"],
            Warehouse.activo == True,
        )
    )
    if existing.scalar_one_or_none():
        raise ValueError(f"Ya existe un depósito activo con el código '{dump['codigo']}'")

    # Validar parent_id si fue provisto
    parent_nombre = None
    if dump.get("parent_id"):
        parent_wh = await db.execute(
            select(Warehouse).where(Warehouse.id == dump["parent_id"], Warehouse.company_id == dump["company_id"])
        )
        p_obj = parent_wh.scalar_one_or_none()
        if not p_obj:
            raise ValueError("El depósito principal indicado no existe")
        parent_nombre = p_obj.nombre
        if not dump.get("tipo") or dump.get("tipo") == "principal":
            dump["tipo"] = "subdeposito"

    warehouse = Warehouse(**dump)
    db.add(warehouse)
    await db.flush()
    await db.commit()
    await db.refresh(warehouse)

    return {
        "id": warehouse.id,
        "company_id": warehouse.company_id,
        "branch_id": warehouse.branch_id,
        "parent_id": warehouse.parent_id,
        "codigo": warehouse.codigo,
        "nombre": warehouse.nombre,
        "direccion": warehouse.direccion,
        "tipo": warehouse.tipo,
        "responsable": warehouse.responsable,
        "descripcion": warehouse.descripcion,
        "activo": warehouse.activo,
        "created_at": warehouse.created_at,
        "parent_nombre": parent_nombre,
        "subdepositos_count": 0,
    }


async def list_warehouses(db: AsyncSession, company_id: str) -> list[dict]:
    cid = uuid.UUID(company_id) if isinstance(company_id, str) else company_id
    result = await db.execute(
        select(Warehouse)
        .where(Warehouse.company_id == cid)
        .order_by(Warehouse.codigo, Warehouse.nombre)
    )
    warehouses = list(result.scalars().all())
    wh_map = {str(w.id): w.nombre for w in warehouses}
    wh_counts: dict[str, int] = {}
    for w in warehouses:
        if w.parent_id:
            pid = str(w.parent_id)
            wh_counts[pid] = wh_counts.get(pid, 0) + 1

    return [
        {
            "id": w.id,
            "company_id": w.company_id,
            "branch_id": w.branch_id,
            "parent_id": w.parent_id,
            "codigo": w.codigo,
            "nombre": w.nombre,
            "direccion": w.direccion,
            "tipo": w.tipo or "principal",
            "responsable": w.responsable,
            "descripcion": w.descripcion,
            "activo": w.activo,
            "created_at": w.created_at,
            "parent_nombre": wh_map.get(str(w.parent_id)) if w.parent_id else None,
            "subdepositos_count": wh_counts.get(str(w.id), 0),
        }
        for w in warehouses
    ]


async def update_warehouse(db: AsyncSession, warehouse_id: str, data: dict, company_id: uuid.UUID) -> dict:
    wid = uuid.UUID(warehouse_id) if isinstance(warehouse_id, str) else warehouse_id
    result = await db.execute(
        select(Warehouse).where(Warehouse.id == wid, Warehouse.company_id == company_id)
    )
    wh = result.scalar_one_or_none()
    if not wh:
        raise ValueError("Depósito no encontrado")

    for k, v in data.items():
        if hasattr(wh, k) and v is not None:
            setattr(wh, k, v)

    await db.flush()
    await db.commit()
    await db.refresh(wh)

    parent_nombre = None
    if wh.parent_id:
        p_res = await db.execute(select(Warehouse.nombre).where(Warehouse.id == wh.parent_id))
        parent_nombre = p_res.scalar_one_or_none()

    sub_count_res = await db.execute(
        select(func.count()).select_from(Warehouse).where(Warehouse.parent_id == wh.id, Warehouse.activo == True)
    )
    sub_count = sub_count_res.scalar() or 0

    return {
        "id": wh.id,
        "company_id": wh.company_id,
        "branch_id": wh.branch_id,
        "parent_id": wh.parent_id,
        "codigo": wh.codigo,
        "nombre": wh.nombre,
        "direccion": wh.direccion,
        "tipo": wh.tipo,
        "responsable": wh.responsable,
        "descripcion": wh.descripcion,
        "activo": wh.activo,
        "created_at": wh.created_at,
        "parent_nombre": parent_nombre,
        "subdepositos_count": sub_count,
    }


async def delete_warehouse(db: AsyncSession, warehouse_id: str, company_id: uuid.UUID) -> bool:
    wid = uuid.UUID(warehouse_id) if isinstance(warehouse_id, str) else warehouse_id
    result = await db.execute(
        select(Warehouse).where(Warehouse.id == wid, Warehouse.company_id == company_id)
    )
    wh = result.scalar_one_or_none()
    if not wh:
        raise ValueError("Depósito no encontrado")

    stock_res = await db.execute(
        select(func.sum(Stock.cantidad)).where(Stock.warehouse_id == wid)
    )
    total_stock = stock_res.scalar() or 0
    if total_stock > 0:
        raise ValueError(f"No se puede dar de baja el depósito porque posee {total_stock} unidades de stock almacenadas. Transfiéralas antes de darlo de baja.")

    wh.activo = False
    await db.flush()
    await db.commit()
    return True


async def get_stock(db: AsyncSession, warehouse_id: str, product_id: str) -> Stock | None:
    # FOR UPDATE: todos los llamadores reales de get_stock() son escrituras
    # (record_movement, complete_transfer, approve_adjustment,
    # record_quick_merma) -- sin esto, dos transferencias/ajustes/mermas
    # concurrentes sobre el mismo producto/deposito pueden leer el mismo
    # stock.cantidad antes de que ninguna confirme, y la que confirma
    # despues pisa silenciosamente el descuento/ajuste de la otra (misma
    # clase de bug ya corregida en caja y credit_accounts).
    result = await db.execute(
        select(Stock).where(Stock.warehouse_id == warehouse_id, Stock.product_id == product_id).with_for_update()
    )
    return result.scalar_one_or_none()


async def get_stock_by_warehouse(db: AsyncSession, warehouse_id: str) -> list[dict]:
    result = await db.execute(
        select(Stock, Product, Warehouse, ProductCategory.nombre.label("categoria_nombre"))
        .join(Product, Stock.product_id == Product.id)
        .join(Warehouse, Stock.warehouse_id == Warehouse.id)
        .outerjoin(ProductCategory, Product.categoria_id == ProductCategory.id)
        .where(Stock.warehouse_id == warehouse_id)
    )
    rows = result.all()
    return [
        {
            "id": s.id,
            "warehouse_id": s.warehouse_id,
            "product_id": s.product_id,
            "variant_id": s.variant_id,
            "cantidad": s.cantidad,
            "cantidad_reservada": s.cantidad_reservada,
            "costo_unitario": s.costo_unitario,
            "updated_at": s.updated_at,
            "nombre": p.nombre,
            "sku": p.sku,
            "costo_promedio": p.costo_promedio,
            "product_categoria_nombre": cat_nombre or "General",
            "product": {
                "id": p.id,
                "sku": p.sku,
                "nombre": p.nombre,
                "categoria_id": p.categoria_id,
                "categoria_nombre": cat_nombre or "General",
                "codigo_barra": p.codigo_barra,
                "unidad_medida": p.unidad_medida,
                "precio_venta": p.precio_venta,
                "costo_promedio": p.costo_promedio,
                "activo": p.activo,
                "created_at": p.created_at,
                "updated_at": p.updated_at,
            },
            "warehouse": {"id": w.id, "nombre": w.nombre, "codigo": w.codigo, "company_id": w.company_id, "activo": w.activo},
        }
        for s, p, w, cat_nombre in rows
    ]


async def get_stock_by_product(db: AsyncSession, company_id: str, product_id: str) -> dict:
    """Stock real (no stock_minimo) de un producto, sumado en todos los
    depositos de la empresa -- usado por Consulta de Precios en el POS,
    que antes no mostraba stock en absoluto."""
    result = await db.execute(
        select(Stock.cantidad, Stock.cantidad_reservada, Warehouse.nombre)
        .join(Warehouse, Stock.warehouse_id == Warehouse.id)
        .where(Stock.product_id == product_id, Warehouse.company_id == company_id)
    )
    rows = result.all()
    total = sum(r[0] for r in rows)
    reservado = sum(r[1] for r in rows)
    return {
        "product_id": product_id,
        "cantidad_total": total,
        "cantidad_reservada": reservado,
        "cantidad_disponible": total - reservado,
        "por_deposito": [{"nombre": r[2], "cantidad": r[0]} for r in rows],
    }


async def get_stock_map(db: AsyncSession, company_id: str) -> dict:
    """Mapa liviano product_id -> cantidad disponible, sumado en todos los
    depositos de la empresa. Usado por la grilla del POS -- antes esa
    pantalla mostraba stock_minimo (el umbral de reposicion) etiquetado
    como si fuera el stock real, con un fallback fijo de 36 si faltaba."""
    result = await db.execute(
        select(Stock.product_id, Stock.cantidad, Stock.cantidad_reservada)
        .join(Warehouse, Stock.warehouse_id == Warehouse.id)
        .where(Warehouse.company_id == company_id)
    )
    totals: dict[str, int] = {}
    for product_id, cantidad, reservada in result.all():
        totals[str(product_id)] = totals.get(str(product_id), 0) + (cantidad - reservada)
    return totals


async def get_low_stock(db: AsyncSession, company_id: str) -> list[dict]:
    result = await db.execute(
        select(Stock, Product.nombre, Product.stock_minimo, Product.sku)
        .join(Product, Stock.product_id == Product.id)
        .where(
            Stock.cantidad <= Product.stock_minimo,
            Product.company_id == company_id,
        )
    )
    rows = result.fetchall()
    return [
        {
            "product_id": str(row[0].product_id),
            "warehouse_id": str(row[0].warehouse_id),
            "nombre": row[1],
            "sku": row[3],
            "cantidad_actual": row[0].cantidad,
            "stock_minimo": row[2],
        }
        for row in rows
    ]


async def record_movement(db: AsyncSession, data: MovementCreate) -> InventoryMovement:
    movement = InventoryMovement(**data.model_dump())
    db.add(movement)

    stock = await get_stock(db, str(data.warehouse_id), str(data.product_id))
    if not stock:
        stock = Stock(
            warehouse_id=data.warehouse_id,
            product_id=data.product_id,
            variant_id=data.variant_id,
            cantidad=0,
            costo_unitario=data.costo_unitario,
        )
        db.add(stock)
        await db.flush()

    new_qty = stock.cantidad + data.cantidad
    stock.cantidad = new_qty

    if data.cantidad > 0 and data.costo_unitario:
        old_cost = stock.costo_unitario or 0
        old_qty = stock.cantidad - data.cantidad
        if old_qty <= 0:
            stock.costo_unitario = data.costo_unitario
        elif old_qty + data.cantidad > 0:
            stock.costo_unitario = (old_cost * old_qty + data.costo_unitario * data.cantidad) / (old_qty + data.cantidad)
        # Sincronizar el costo promedio de la ficha de producto con el nuevo PMP del stock
        prod = await db.get(Product, data.product_id)
        if prod and stock.costo_unitario:
            prod.costo_promedio = round(Decimal(str(stock.costo_unitario)))

    stock.updated_at = datetime.now(timezone.utc)
    await db.flush()
    await db.refresh(movement)
    return movement


async def create_transfer(db: AsyncSession, data: TransferCreate, user_id: uuid.UUID | None = None) -> StockTransfer:
    transfer_code = f"TRF-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    transfer = StockTransfer(
        company_id=data.company_id,
        codigo=transfer_code,
        warehouse_origen_id=data.warehouse_origen_id,
        warehouse_destino_id=data.warehouse_destino_id,
        observaciones=data.observaciones,
        user_id_envio=user_id,
    )
    db.add(transfer)
    await db.flush()

    for item_data in data.items:
        item = StockTransferItem(
            transfer_id=transfer.id,
            product_id=uuid.UUID(item_data["product_id"]) if isinstance(item_data["product_id"], str) else item_data["product_id"],
            variant_id=uuid.UUID(item_data["variant_id"]) if item_data.get("variant_id") and isinstance(item_data["variant_id"], str) else item_data.get("variant_id"),
            cantidad_enviada=item_data["cantidad"],
        )
        db.add(item)

    await db.flush()
    await db.refresh(transfer)
    return transfer


async def complete_transfer(db: AsyncSession, transfer_id: str, user_id: uuid.UUID | None = None) -> StockTransfer | None:
    transfer = await db.execute(select(StockTransfer).where(StockTransfer.id == uuid.UUID(transfer_id)))
    transfer_obj = transfer.scalar_one_or_none()
    if not transfer_obj or transfer_obj.estado != "pendiente":
        return None

    items_result = await db.execute(select(StockTransferItem).where(StockTransferItem.transfer_id == transfer_obj.id))
    items = items_result.scalars().all()

    for item in items:
        src_stock = await get_stock(db, str(transfer_obj.warehouse_origen_id), str(item.product_id))
        costo = src_stock.costo_unitario if src_stock else None
        if src_stock:
            src_stock.cantidad -= item.cantidad_enviada

        dest_stock = await get_stock(db, str(transfer_obj.warehouse_destino_id), str(item.product_id))
        if not dest_stock:
            dest_stock = Stock(
                warehouse_id=transfer_obj.warehouse_destino_id,
                product_id=item.product_id,
                variant_id=item.variant_id,
                cantidad=0,
                costo_unitario=costo,
            )
            db.add(dest_stock)
            await db.flush()
        dest_stock.cantidad += item.cantidad_enviada
        item.cantidad_recibida = item.cantidad_enviada

        # Kardex salida y entrada
        db.add(InventoryMovement(
            company_id=transfer_obj.company_id,
            warehouse_id=transfer_obj.warehouse_origen_id,
            product_id=item.product_id,
            variant_id=item.variant_id,
            tipo="transferencia_salida",
            cantidad=-item.cantidad_enviada,
            costo_unitario=costo,
            referencia_type="stock_transfers",
            referencia_id=transfer_obj.id,
            motivo=f"Transferencia a {transfer_obj.warehouse_destino_id}",
        ))
        db.add(InventoryMovement(
            company_id=transfer_obj.company_id,
            warehouse_id=transfer_obj.warehouse_destino_id,
            product_id=item.product_id,
            variant_id=item.variant_id,
            tipo="transferencia_entrada",
            cantidad=item.cantidad_enviada,
            costo_unitario=costo,
            referencia_type="stock_transfers",
            referencia_id=transfer_obj.id,
            motivo=f"Transferencia desde {transfer_obj.warehouse_origen_id}",
        ))

    transfer_obj.estado = "completada"
    transfer_obj.fecha_recepcion = datetime.now(timezone.utc)
    transfer_obj.user_id_recepcion = user_id

    await db.flush()
    await db.refresh(transfer_obj)
    return transfer_obj


async def list_transfers(
    db: AsyncSession,
    company_id: str,
    warehouse_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    c_uuid = uuid.UUID(company_id) if isinstance(company_id, str) else company_id
    query = select(StockTransfer).where(StockTransfer.company_id == c_uuid)
    if warehouse_id:
        w_uuid = uuid.UUID(warehouse_id) if isinstance(warehouse_id, str) else warehouse_id
        query = query.where(or_(StockTransfer.warehouse_origen_id == w_uuid, StockTransfer.warehouse_destino_id == w_uuid))
    query = query.order_by(StockTransfer.created_at.desc()).limit(limit).offset(offset)
    res = await db.execute(query)
    transfers = res.scalars().all()
    out = []
    for t in transfers:
        items_res = await db.execute(
            select(StockTransferItem, Product.nombre, Product.sku, Product.codigo_barra)
            .join(Product, Product.id == StockTransferItem.product_id, isouter=True)
            .where(StockTransferItem.transfer_id == t.id)
        )
        items = []
        for row in items_res.all():
            it, p_nombre, p_sku, p_cb = row
            items.append({
                "id": str(it.id),
                "product_id": str(it.product_id),
                "product_nombre": p_nombre or "Producto",
                "product_sku": p_sku or "",
                "product_codigo_barra": p_cb or "",
                "cantidad_enviada": it.cantidad_enviada,
                "cantidad_recibida": it.cantidad_recibida,
            })
        out.append({
            "id": str(t.id),
            "codigo": t.codigo,
            "warehouse_origen_id": str(t.warehouse_origen_id),
            "warehouse_destino_id": str(t.warehouse_destino_id),
            "estado": t.estado,
            "observaciones": t.observaciones,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "items": items,
            "total_unidades": sum(i["cantidad_enviada"] for i in items),
        })
    return out


async def execute_quick_replenish(
    db: AsyncSession,
    company_id: str,
    warehouse_origen_id: str,
    warehouse_destino_id: str,
    items: list[dict],
    observaciones: str = "Reposición de Góndola (Picking)",
    user_id: uuid.UUID | None = None,
) -> dict:
    c_uuid = uuid.UUID(company_id) if isinstance(company_id, str) else company_id
    orig_uuid = uuid.UUID(warehouse_origen_id) if isinstance(warehouse_origen_id, str) else warehouse_origen_id
    dest_uuid = uuid.UUID(warehouse_destino_id) if isinstance(warehouse_destino_id, str) else warehouse_destino_id

    if orig_uuid == dest_uuid:
        raise ValueError("El depósito de origen y destino deben ser distintos")
    if not items:
        raise ValueError("Debe incluir al menos un producto a reponer")

    transfer_code = f"REP-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:4].upper()}"
    transfer = StockTransfer(
        company_id=c_uuid,
        codigo=transfer_code,
        warehouse_origen_id=orig_uuid,
        warehouse_destino_id=dest_uuid,
        estado="completada",
        fecha_envio=datetime.now(timezone.utc),
        fecha_recepcion=datetime.now(timezone.utc),
        observaciones=observaciones,
        user_id_envio=user_id,
        user_id_recepcion=user_id,
    )
    db.add(transfer)
    await db.flush()

    total_unidades = 0
    updated_products = []
    for it in items:
        p_uuid = uuid.UUID(it["product_id"]) if isinstance(it["product_id"], str) else it["product_id"]
        cant = int(it["cantidad"])
        if cant <= 0:
            continue
        total_unidades += cant

        # Stock origen
        src_stock = await get_stock(db, str(orig_uuid), str(p_uuid))
        costo = src_stock.costo_unitario if src_stock else None
        if src_stock:
            src_stock.cantidad -= cant
        else:
            src_stock = Stock(warehouse_id=orig_uuid, product_id=p_uuid, cantidad=-cant)
            db.add(src_stock)

        # Stock destino
        dest_stock = await get_stock(db, str(dest_uuid), str(p_uuid))
        if dest_stock:
            dest_stock.cantidad += cant
        else:
            dest_stock = Stock(warehouse_id=dest_uuid, product_id=p_uuid, cantidad=cant, costo_unitario=costo)
            db.add(dest_stock)

        # Item de transferencia
        transfer_item = StockTransferItem(
            transfer_id=transfer.id,
            product_id=p_uuid,
            cantidad_enviada=cant,
            cantidad_recibida=cant,
        )
        db.add(transfer_item)

        # Kardex salida y entrada
        db.add(InventoryMovement(
            company_id=c_uuid,
            warehouse_id=orig_uuid,
            product_id=p_uuid,
            tipo="transferencia_salida",
            cantidad=-cant,
            costo_unitario=costo,
            referencia_type="stock_transfers",
            referencia_id=transfer.id,
            motivo=f"Reposición de Góndola -> {dest_uuid}",
        ))
        db.add(InventoryMovement(
            company_id=c_uuid,
            warehouse_id=dest_uuid,
            product_id=p_uuid,
            tipo="transferencia_entrada",
            cantidad=cant,
            costo_unitario=costo,
            referencia_type="stock_transfers",
            referencia_id=transfer.id,
            motivo=f"Reposición de Góndola <- {orig_uuid}",
        ))
        updated_products.append({
            "product_id": str(p_uuid),
            "cantidad": cant,
            "stock_origen_nuevo": src_stock.cantidad,
            "stock_destino_nuevo": dest_stock.cantidad,
        })

    await db.flush()
    return {
        "ok": True,
        "transfer_id": str(transfer.id),
        "codigo": transfer.codigo,
        "total_unidades": total_unidades,
        "productos": updated_products,
    }


# ---------------------------------------------------------------------------
# Helpers de audit log
# ---------------------------------------------------------------------------

async def _write_audit_log(
    db: AsyncSession,
    adjustment_id: uuid.UUID,
    accion: str,
    user_id: uuid.UUID,
    user_nombre: str | None = None,
    rol_firmante: str | None = None,
    comentario: str | None = None,
    ip_address: str | None = None,
    metadata_extra: dict | None = None,
) -> None:
    """Escribe un registro inmutable en el audit trail. Solo INSERT, nunca UPDATE."""
    log = StockAdjustmentAuditLog(
        adjustment_id=adjustment_id,
        accion=accion,
        user_id=user_id,
        user_nombre=user_nombre,
        rol_firmante=rol_firmante,
        comentario=comentario,
        ip_address=ip_address,
        metadata_extra=metadata_extra,
    )
    db.add(log)
    await db.flush()


async def _get_user_nombre(db: AsyncSession, user_id: uuid.UUID | None) -> str | None:
    """Recupera el nombre del usuario para desnormalizar en el audit trail."""
    if not user_id:
        return None
    from sqlalchemy import text
    r = await db.execute(
        text("SELECT nombre FROM users WHERE id = :uid LIMIT 1"),
        {"uid": user_id},
    )
    row = r.first()
    return row[0] if row else None


# ---------------------------------------------------------------------------
# Crear ajuste — calcula riesgo e impacto automáticamente
# ---------------------------------------------------------------------------

async def create_adjustment(
    db: AsyncSession,
    data: AdjustmentCreate,
    user_id: uuid.UUID | None = None,
    user_nombre: str | None = None,
    ip_address: str | None = None,
) -> InventoryAdjustment:
    """Crea un ajuste de stock en estado pendiente_gerencia.
    
    NUNCA modifica el stock real — eso ocurre solo cuando el segundo aprobador
    (Administración) firma la aprobación final.
    """
    motivo_info = MOTIVOS_AJUSTE.get(data.motivo_codigo, {})
    riesgo = motivo_info.get("riesgo", "bajo")
    motivo_label = motivo_info.get("label", data.motivo_codigo)

    # Validar evidencia obligatoria para riesgo alto/severo
    if riesgo in RIESGOS_CON_EVIDENCIA:
        if not data.evidencia_urls or len(data.evidencia_urls) == 0:
            raise ValueError(
                f"El motivo '{motivo_label}' tiene riesgo {riesgo.upper()} y requiere "
                "al menos un archivo de evidencia (foto/documento) adjunto."
            )

    # Pre-calcular impacto financiero sumando diferencias valorizadas (con signo)
    impacto_total = 0
    enriched_items = []
    for item_data in data.items:
        diff = float(item_data.cantidad_fisica) - float(item_data.cantidad_sistema)
        costo = float(item_data.costo_unitario or 0)

        # Si no viene costo, intentar recuperar de la DB
        if costo == 0 and item_data.product_id:
            product = await db.get(Product, item_data.product_id)
            if product:
                costo = float(product.costo_promedio or product.ultimo_costo or 0)

        # Impacto financiero con signo: diff > 0 -> ganancia (+), diff < 0 -> pérdida (-)
        impacto_item = diff * costo
        impacto_total += impacto_item
        enriched_items.append((item_data, diff, costo, impacto_item))

    adj_code = f"ADJ-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M')}-{uuid.uuid4().hex[:5].upper()}"
    adjustment = InventoryAdjustment(
        company_id=data.company_id,
        warehouse_id=data.warehouse_id,
        codigo=adj_code,
        motivo_codigo=data.motivo_codigo,
        motivo_label=motivo_label,
        motivo_detalle=data.motivo_detalle,
        motivo=motivo_label,  # legado
        riesgo=riesgo,
        estado="pendiente_gerencia",
        impacto_financiero_gs=int(impacto_total),
        evidencia_urls=data.evidencia_urls,
        observaciones=data.observaciones,
        user_id=user_id,
    )
    db.add(adjustment)
    await db.flush()

    for item_data, diff, costo, impacto_item in enriched_items:
        # Recuperar nombre/sku del producto para desnormalizar
        product = await db.get(Product, item_data.product_id)
        item = InventoryAdjustmentItem(
            adjustment_id=adjustment.id,
            product_id=item_data.product_id,
            variant_id=item_data.variant_id,
            product_nombre=product.nombre if product else None,
            product_sku=product.sku if product else None,
            cantidad_sistema=item_data.cantidad_sistema,
            cantidad_fisica=item_data.cantidad_fisica,
            diferencia=diff,
            costo_unitario=int(costo) if costo else None,
            impacto_gs=int(impacto_item),
        )
        db.add(item)

    await db.flush()

    # Audit log: creación
    await _write_audit_log(
        db,
        adjustment_id=adjustment.id,
        accion="creado",
        user_id=user_id or uuid.UUID(int=0),
        user_nombre=user_nombre,
        rol_firmante="creador",
        comentario=f"Ajuste creado con motivo '{motivo_label}', riesgo {riesgo}, impacto Gs. {int(impacto_total):,}",
        ip_address=ip_address,
        metadata_extra={"riesgo": riesgo, "impacto_gs": int(impacto_total), "items_count": len(enriched_items)},
    )

    await db.refresh(adjustment)
    return adjustment


# ---------------------------------------------------------------------------
# Aprobación paso 1: Gerencia
# ---------------------------------------------------------------------------

async def approve_adjustment_gerencia(
    db: AsyncSession,
    adjustment_id: str,
    user_id: uuid.UUID,
    user_nombre: str | None = None,
    body: "ApproveAdjustmentBody | None" = None,
    ip_address: str | None = None,
) -> InventoryAdjustment:
    """Firma de Gerencia. Pasa el ajuste a estado pendiente_administracion.
    
    El stock NO se modifica todavía.
    """
    adj_uuid = uuid.UUID(adjustment_id) if isinstance(adjustment_id, str) else adjustment_id
    result = await db.execute(select(InventoryAdjustment).where(InventoryAdjustment.id == adj_uuid))
    adjustment = result.scalar_one_or_none()

    if not adjustment:
        raise ValueError("Ajuste no encontrado")
    if adjustment.estado != "pendiente_gerencia":
        raise ValueError(f"El ajuste no está en estado 'pendiente_gerencia' (estado actual: {adjustment.estado})")
    # Seguridad: el creador no puede aprobar como Gerencia
    if adjustment.user_id and adjustment.user_id == user_id:
        raise ValueError("El creador del ajuste no puede aprobarlo como Gerencia")

    comentario = (body.comentario if body else None) or ""
    nombre = user_nombre or await _get_user_nombre(db, user_id)

    adjustment.estado = "pendiente_administracion"
    adjustment.aprobado_por_gerencia = user_id
    adjustment.aprobado_por_gerencia_nombre = nombre
    adjustment.fecha_aprobacion_gerencia = datetime.now(timezone.utc)
    adjustment.comentario_gerencia = comentario

    await db.flush()

    await _write_audit_log(
        db,
        adjustment_id=adjustment.id,
        accion="aprobado_gerencia",
        user_id=user_id,
        user_nombre=nombre,
        rol_firmante="gerencia",
        comentario=comentario or "Aprobado por Gerencia",
        ip_address=ip_address,
    )

    await db.refresh(adjustment)
    return adjustment


# ---------------------------------------------------------------------------
# Aprobación paso 2: Administración — ejecuta el ajuste real de stock
# ---------------------------------------------------------------------------

async def approve_adjustment_administracion(
    db: AsyncSession,
    adjustment_id: str,
    user_id: uuid.UUID,
    user_nombre: str | None = None,
    body: "ApproveAdjustmentBody | None" = None,
    ip_address: str | None = None,
) -> InventoryAdjustment:
    """Firma de Administración. Pasa el ajuste a estado aprobado y EJECUTA
    los cambios de stock y el registro Kardex.
    """
    adj_uuid = uuid.UUID(adjustment_id) if isinstance(adjustment_id, str) else adjustment_id
    result = await db.execute(select(InventoryAdjustment).where(InventoryAdjustment.id == adj_uuid))
    adjustment = result.scalar_one_or_none()

    if not adjustment:
        raise ValueError("Ajuste no encontrado")
    if adjustment.estado != "pendiente_administracion":
        raise ValueError(f"El ajuste no está en estado 'pendiente_administracion' (estado actual: {adjustment.estado})")
    # Mismo usuario no puede aprobar ambas etapas
    if adjustment.aprobado_por_gerencia and adjustment.aprobado_por_gerencia == user_id:
        raise ValueError("El mismo usuario no puede aprobar las dos etapas. Gerencia y Administración deben ser personas distintas.")

    items_result = await db.execute(
        select(InventoryAdjustmentItem).where(InventoryAdjustmentItem.adjustment_id == adjustment.id)
    )
    items = items_result.scalars().all()

    # Ejecutar cambios de stock y registrar en Kardex
    for item in items:
        if item.diferencia != 0:
            movement = InventoryMovement(
                company_id=adjustment.company_id,
                warehouse_id=adjustment.warehouse_id,
                product_id=item.product_id,
                variant_id=item.variant_id,
                tipo="ajuste",
                cantidad=int(item.diferencia),
                costo_unitario=item.costo_unitario,
                referencia_type="adjustment",
                referencia_id=adjustment.id,
                motivo=(
                    f"[{adjustment.riesgo.upper()}] {adjustment.codigo}: "
                    f"{adjustment.motivo_label} — {adjustment.motivo_detalle[:80]}"
                ),
                user_id=user_id,
            )
            db.add(movement)

            stock = await get_stock(db, str(adjustment.warehouse_id), str(item.product_id))
            if stock:
                stock.cantidad = stock.cantidad + int(item.diferencia)
                stock.updated_at = datetime.now(timezone.utc)
            else:
                stock = Stock(
                    warehouse_id=adjustment.warehouse_id,
                    product_id=item.product_id,
                    variant_id=item.variant_id,
                    cantidad=max(0, int(item.diferencia)),
                    costo_unitario=item.costo_unitario,
                )
                db.add(stock)

    comentario = (body.comentario if body else None) or ""
    nombre = user_nombre or await _get_user_nombre(db, user_id)

    adjustment.estado = "aprobado"
    adjustment.aprobado_por_administracion = user_id
    adjustment.aprobado_por_administracion_nombre = nombre
    adjustment.fecha_aprobacion_administracion = datetime.now(timezone.utc)
    adjustment.comentario_administracion = comentario
    # Mantener legado
    adjustment.aprobado_por = user_id
    adjustment.fecha_aprobacion = datetime.now(timezone.utc)

    await db.flush()

    await _write_audit_log(
        db,
        adjustment_id=adjustment.id,
        accion="aprobado_administracion",
        user_id=user_id,
        user_nombre=nombre,
        rol_firmante="administracion",
        comentario=comentario or "Aprobado por Administración. Stock actualizado.",
        ip_address=ip_address,
        metadata_extra={"items_ejecutados": len(items)},
    )

    await _write_audit_log(
        db,
        adjustment_id=adjustment.id,
        accion="ejecutado",
        user_id=user_id,
        user_nombre="Sistema",
        rol_firmante="sistema",
        comentario=f"Stock actualizado. {len(items)} productos afectados. Impacto: Gs. {int(adjustment.impacto_financiero_gs or 0):,}",
        ip_address=None,
    )

    await db.refresh(adjustment)
    return adjustment


# ---------------------------------------------------------------------------
# Rechazo (cualquier aprobador, cualquier etapa)
# ---------------------------------------------------------------------------

async def reject_adjustment(
    db: AsyncSession,
    adjustment_id: str,
    user_id: uuid.UUID,
    user_nombre: str | None = None,
    body: "RejectAdjustmentBody | None" = None,
    ip_address: str | None = None,
) -> InventoryAdjustment:
    """Rechaza el ajuste. Irreversible — si se necesita ajustar, crear uno nuevo."""
    adj_uuid = uuid.UUID(adjustment_id) if isinstance(adjustment_id, str) else adjustment_id
    result = await db.execute(select(InventoryAdjustment).where(InventoryAdjustment.id == adj_uuid))
    adjustment = result.scalar_one_or_none()

    if not adjustment:
        raise ValueError("Ajuste no encontrado")
    if adjustment.estado in ("aprobado", "rechazado"):
        raise ValueError(f"No se puede rechazar un ajuste en estado '{adjustment.estado}'")

    motivo_rechazo = (body.motivo_rechazo if body else None) or "Sin motivo especificado"
    nombre = user_nombre or await _get_user_nombre(db, user_id)

    # Determinar en qué etapa se rechazó para el audit
    rol_firmante = "gerencia" if adjustment.estado == "pendiente_gerencia" else "administracion"

    adjustment.estado = "rechazado"
    adjustment.rechazado_por = user_id
    adjustment.rechazado_por_nombre = nombre
    adjustment.motivo_rechazo = motivo_rechazo
    adjustment.fecha_rechazo = datetime.now(timezone.utc)

    await db.flush()

    await _write_audit_log(
        db,
        adjustment_id=adjustment.id,
        accion="rechazado",
        user_id=user_id,
        user_nombre=nombre,
        rol_firmante=rol_firmante,
        comentario=f"RECHAZADO: {motivo_rechazo}",
        ip_address=ip_address,
        metadata_extra={"etapa_rechazo": adjustment.estado, "riesgo": adjustment.riesgo},
    )

    await db.refresh(adjustment)
    return adjustment


# ---------------------------------------------------------------------------
# Compatibilidad legado — approve_adjustment (un solo aprobador, path antiguo)
# ---------------------------------------------------------------------------

async def approve_adjustment(db: AsyncSession, adjustment_id: str, user_id: uuid.UUID | None = None) -> InventoryAdjustment | None:
    """Legado: redirige al nuevo flujo de doble aprobación.
    
    Solo funciona para ajustes creados antes de la migración (estado=pendiente).
    Para nuevos ajustes use approve_adjustment_gerencia / approve_adjustment_administracion.
    """
    adj_uuid = uuid.UUID(adjustment_id) if isinstance(adjustment_id, str) else adjustment_id
    result = await db.execute(select(InventoryAdjustment).where(InventoryAdjustment.id == adj_uuid))
    adjustment = result.scalar_one_or_none()
    if not adjustment:
        return None

    # Si ya está en el nuevo workflow, redirigir
    if adjustment.estado == "pendiente_gerencia" and user_id:
        return await approve_adjustment_gerencia(db, adjustment_id, user_id)
    if adjustment.estado == "pendiente_administracion" and user_id:
        return await approve_adjustment_administracion(db, adjustment_id, user_id)

    # Flujo legado para estado=pendiente (ajustes históricos)
    if adjustment.estado != "pendiente":
        return None

    items_result = await db.execute(select(InventoryAdjustmentItem).where(InventoryAdjustmentItem.adjustment_id == adjustment.id))
    items = items_result.scalars().all()

    for item in items:
        if item.diferencia != 0:
            movement = InventoryMovement(
                company_id=adjustment.company_id,
                warehouse_id=adjustment.warehouse_id,
                product_id=item.product_id,
                variant_id=item.variant_id,
                tipo="ajuste",
                cantidad=int(item.diferencia),
                costo_unitario=item.costo_unitario,
                referencia_type="adjustment",
                referencia_id=adjustment.id,
                motivo=f"Ajuste {adjustment.codigo}: {adjustment.motivo}",
                user_id=user_id,
            )
            db.add(movement)

            stock = await get_stock(db, str(adjustment.warehouse_id), str(item.product_id))
            if stock:
                stock.cantidad = stock.cantidad + int(item.diferencia)
                stock.updated_at = datetime.now(timezone.utc)
            else:
                stock = Stock(
                    warehouse_id=adjustment.warehouse_id,
                    product_id=item.product_id,
                    variant_id=item.variant_id,
                    cantidad=max(0, int(item.diferencia)),
                    costo_unitario=item.costo_unitario,
                )
                db.add(stock)

    adjustment.estado = "aprobado"
    adjustment.aprobado_por = user_id
    adjustment.fecha_aprobacion = datetime.now(timezone.utc)

    await db.flush()
    await db.refresh(adjustment)
    return adjustment


def _parse_kardex_product_ids(product_id: str | None = None, product_ids: str | None = None) -> list:
    import uuid
    seen = set()
    parsed = []
    raw_items: list[str] = []
    if product_ids:
        raw_items.extend([x.strip() for x in product_ids.split(",") if x.strip()])
    if product_id and product_id.strip():
        raw_items.append(product_id.strip())
    for item in raw_items:
        u = uuid.UUID(item) if isinstance(item, str) else item
        if u not in seen:
            seen.add(u)
            parsed.append(u)
    return parsed


def _parse_kardex_asuncion_bounds(fecha_desde: str | None, fecha_hasta: str | None):
    """Convierte YYYY-MM-DD a límites timestamptz exactos en America/Asuncion (Regla 5)."""
    from datetime import date as date_type, datetime, time, timedelta
    from zoneinfo import ZoneInfo

    py_tz = ZoneInfo("America/Asuncion")
    start_dt = (
        datetime.combine(date_type.fromisoformat(fecha_desde), time.min, tzinfo=py_tz)
        if fecha_desde
        else None
    )
    end_dt = (
        datetime.combine(date_type.fromisoformat(fecha_hasta) + timedelta(days=1), time.min, tzinfo=py_tz)
        if fecha_hasta
        else None
    )
    return start_dt, end_dt


KARDEX_TIPO_GROUPS: dict[str, tuple[str, ...]] = {
    "COMPRAS": (
        "entrada_compra",
        "entrada_compra_legacy",
        "recepcion_compra",
        "cancelacion_recepcion",
        "devolucion_proveedor",
    ),
    "VENTAS": (
        "salida_venta",
        "salida_venta_legacy",
        "salida_venta_kit",
        "entrada_cancelacion_venta",
        "entrada_devolucion",
        "salida_picking",
    ),
    "AJUSTE": (
        "ajuste",
        "ajuste_positivo",
        "ajuste_negativo",
        "salida_ajuste",
        "ajuste_conteo",
        "inventario_fisico",
        "correccion_sistema",
        "saldo_inicial",
    ),
    "MERMA": ("merma",),
    "TRANSFERENCIA": (
        "transferencia_entrada",
        "transferencia_salida",
        "fraccionamiento_entrada",
        "fraccionamiento_salida",
        "entrada_produccion",
        "salida_produccion",
    ),
}


def _build_kardex_tipo_clause(tipo: str | None, prefix: str, params: dict) -> str | None:
    if not tipo or not tipo.strip():
        return None
    key = tipo.strip().upper()
    if key == "ENTRADA":
        return f"{prefix}.cantidad > 0"
    if key == "SALIDA":
        return f"{prefix}.cantidad < 0"
    if key in KARDEX_TIPO_GROUPS:
        group = KARDEX_TIPO_GROUPS[key]
        placeholders = []
        for idx, val in enumerate(group):
            pname = f"ktipo_{idx}"
            params[pname] = val
            placeholders.append(f":{pname}")
        return f"{prefix}.tipo IN ({', '.join(placeholders)})"
    params["tipo_exact"] = tipo.strip()
    return f"{prefix}.tipo = :tipo_exact"


async def list_movements(
    db: AsyncSession,
    company_id: str,
    product_id: str | None = None,
    warehouse_id: str | None = None,
    tipo: str | None = None,
    fecha_desde: str | None = None,
    fecha_hasta: str | None = None,
    limit: int = 100,
    offset: int = 0,
    search: str | None = None,
    product_ids: str | None = None,
) -> list[dict]:
    from sqlalchemy import text
    import uuid

    comp_uuid = uuid.UUID(company_id) if isinstance(company_id, str) else company_id
    params: dict = {"comp_id": comp_uuid, "limit": limit, "offset": offset}
    selected_pids = _parse_kardex_product_ids(product_id, product_ids)
    start_dt, end_dt = _parse_kardex_asuncion_bounds(fecha_desde, fecha_hasta)

    if selected_pids:
        # Modo Kardex por Producto(s): cálculo de saldo acumulado real tras cada operación.
        # Si se filtra un depósito puntual, el saldo es de ese depósito; si se ven todos
        # los depósitos, el saldo es el consolidado del producto en toda la empresa.
        pid_placeholders = []
        for idx, pid in enumerate(selected_pids):
            pname = f"pid_{idx}"
            params[pname] = pid
            pid_placeholders.append(f":{pname}")

        inner_where = (
            f"im.company_id = :comp_id "
            f"AND im.product_id IN ({', '.join(pid_placeholders)}) "
            f"AND im.tipo != 'salida_venta_lote'"
        )
        partition_cols = "im.product_id"
        if warehouse_id:
            inner_where += " AND im.warehouse_id = :wh_id"
            params["wh_id"] = uuid.UUID(warehouse_id) if isinstance(warehouse_id, str) else warehouse_id
            partition_cols = "im.product_id, im.warehouse_id"

        outer_clauses = ["1=1"]
        tipo_clause = _build_kardex_tipo_clause(tipo, "sub", params)
        if tipo_clause:
            outer_clauses.append(tipo_clause)
        if search and search.strip():
            outer_clauses.append(
                "(sub.product_nombre ILIKE :search OR sub.product_sku ILIKE :search "
                "OR sub.motivo ILIKE :search OR sub.user_nombre ILIKE :search)"
            )
            params["search"] = f"%{search.strip()}%"
        if start_dt is not None:
            outer_clauses.append("sub.created_at >= :start_dt")
            params["start_dt"] = start_dt
        if end_dt is not None:
            outer_clauses.append("sub.created_at < :end_dt")
            params["end_dt"] = end_dt

        outer_where = " AND ".join(outer_clauses)
        query = f"""
            SELECT * FROM (
                SELECT
                    im.id, im.company_id, im.warehouse_id, im.product_id, im.variant_id,
                    im.tipo, im.cantidad, im.costo_unitario, im.referencia_type, im.referencia_id,
                    im.motivo, im.user_id, im.created_at,
                    p.nombre as product_nombre, p.sku as product_sku, p.unidad_medida as product_unidad,
                    w.nombre as warehouse_nombre, w.codigo as warehouse_codigo,
                    u.nombre as user_nombre,
                    SUM(im.cantidad) OVER (
                        PARTITION BY {partition_cols}
                        ORDER BY im.created_at, im.id
                    ) AS saldo_acumulado
                FROM inventory_movements im
                LEFT JOIN products p ON p.id = im.product_id
                LEFT JOIN warehouses w ON w.id = im.warehouse_id
                LEFT JOIN users u ON u.id = im.user_id
                WHERE {inner_where}
            ) sub
            WHERE {outer_where}
            ORDER BY sub.created_at DESC, sub.id DESC
            LIMIT :limit OFFSET :offset
        """
    else:
        # Modo Historial General: directo sobre índices sin costo de window function global sobre ~1M de filas
        direct_where = ["im.company_id = :comp_id", "im.tipo != 'salida_venta_lote'"]
        if warehouse_id:
            direct_where.append("im.warehouse_id = :wh_id")
            params["wh_id"] = uuid.UUID(warehouse_id) if isinstance(warehouse_id, str) else warehouse_id
        tipo_clause = _build_kardex_tipo_clause(tipo, "im", params)
        if tipo_clause:
            direct_where.append(tipo_clause)
        if start_dt is not None:
            direct_where.append("im.created_at >= :start_dt")
            params["start_dt"] = start_dt
        if end_dt is not None:
            direct_where.append("im.created_at < :end_dt")
            params["end_dt"] = end_dt
        if search and search.strip():
            direct_where.append(
                "(p.nombre ILIKE :search OR p.sku ILIKE :search "
                "OR im.motivo ILIKE :search OR u.nombre ILIKE :search)"
            )
            params["search"] = f"%{search.strip()}%"

        where_clause = " AND ".join(direct_where)
        query = f"""
            SELECT
                im.id, im.company_id, im.warehouse_id, im.product_id, im.variant_id,
                im.tipo, im.cantidad, im.costo_unitario, im.referencia_type, im.referencia_id,
                im.motivo, im.user_id, im.created_at,
                p.nombre as product_nombre, p.sku as product_sku, p.unidad_medida as product_unidad,
                w.nombre as warehouse_nombre, w.codigo as warehouse_codigo,
                u.nombre as user_nombre,
                NULL::numeric AS saldo_acumulado
            FROM inventory_movements im
            LEFT JOIN products p ON p.id = im.product_id
            LEFT JOIN warehouses w ON w.id = im.warehouse_id
            LEFT JOIN users u ON u.id = im.user_id
            WHERE {where_clause}
            ORDER BY im.created_at DESC, im.id DESC
            LIMIT :limit OFFSET :offset
        """
    result = await db.execute(text(query), params)
    return [dict(r._mapping) for r in result]


async def list_adjustments(
    db: AsyncSession,
    company_id: str,
    warehouse_id: str | None = None,
    estado: str | None = None,
    riesgo: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[dict]:
    from sqlalchemy import text

    comp_uuid = uuid.UUID(company_id) if isinstance(company_id, str) else company_id
    where = "a.company_id = :comp_id"
    params: dict = {"comp_id": comp_uuid, "offset": offset}
    limit_clause = ""
    if limit is not None:
        params["limit"] = limit
        limit_clause = "LIMIT :limit"

    if warehouse_id:
        where += " AND a.warehouse_id = :wh_id"
        params["wh_id"] = uuid.UUID(warehouse_id) if isinstance(warehouse_id, str) else warehouse_id
    if estado:
        where += " AND a.estado = :estado"
        params["estado"] = estado
    if riesgo:
        where += " AND a.riesgo = :riesgo"
        params["riesgo"] = riesgo

    query = f"""
        SELECT
            a.id, a.codigo,
            a.motivo_codigo, a.motivo_label, a.motivo_detalle, a.motivo,
            a.riesgo, a.estado,
            COALESCE(ROUND(SUM(ai.diferencia * ai.costo_unitario)), a.impacto_financiero_gs, 0) as impacto_financiero_gs,
            COALESCE(SUM(CASE WHEN ai.diferencia > 0 THEN ROUND(ai.diferencia * ai.costo_unitario) ELSE 0 END), 0) as total_sobrantes_gs,
            COALESCE(SUM(CASE WHEN ai.diferencia < 0 THEN ROUND(ABS(ai.diferencia * ai.costo_unitario)) ELSE 0 END), 0) as total_faltantes_gs,
            COUNT(CASE WHEN ai.diferencia > 0 THEN 1 END) as items_sobrantes,
            COUNT(CASE WHEN ai.diferencia < 0 THEN 1 END) as items_faltantes,
            a.evidencia_urls,
            a.aprobado_por_gerencia, a.aprobado_por_gerencia_nombre, a.fecha_aprobacion_gerencia,
            a.aprobado_por_administracion, a.aprobado_por_administracion_nombre, a.fecha_aprobacion_administracion,
            a.rechazado_por_nombre, a.motivo_rechazo, a.fecha_rechazo,
            a.user_id, a.observaciones, a.physical_session_id,
            a.created_at, a.updated_at,
            w.nombre as warehouse_nombre, w.codigo as warehouse_codigo,
            COUNT(ai.id) as total_items,
            COALESCE(SUM(ai.diferencia), 0) as diferencia_unidades
        FROM inventory_adjustments a
        LEFT JOIN warehouses w ON w.id = a.warehouse_id
        LEFT JOIN inventory_adjustment_items ai ON ai.adjustment_id = a.id
        WHERE {where}
        GROUP BY a.id, w.nombre, w.codigo
        ORDER BY a.created_at DESC
        {limit_clause} OFFSET :offset
    """
    result = await db.execute(text(query), params)
    return [dict(r._mapping) for r in result]


async def get_adjustment_detail(db: AsyncSession, adjustment_id: str) -> dict | None:
    """Detalle completo de un ajuste: items + audit log."""
    adj_uuid = uuid.UUID(adjustment_id) if isinstance(adjustment_id, str) else adjustment_id
    result = await db.execute(
        select(InventoryAdjustment).where(InventoryAdjustment.id == adj_uuid)
    )
    adjustment = result.scalar_one_or_none()
    if not adjustment:
        return None

    items_result = await db.execute(
        select(InventoryAdjustmentItem).where(InventoryAdjustmentItem.adjustment_id == adj_uuid)
    )
    items = items_result.scalars().all()

    logs_result = await db.execute(
        select(StockAdjustmentAuditLog)
        .where(StockAdjustmentAuditLog.adjustment_id == adj_uuid)
        .order_by(StockAdjustmentAuditLog.created_at)
    )
    logs = logs_result.scalars().all()

    return {
        "adjustment": adjustment,
        "items": items,
        "audit_logs": logs,
    }


async def update_adjustment_item(
    db: AsyncSession,
    adjustment_id: str,
    item_id: str,
    cantidad_fisica: float,
    motivo_modificacion: str | None = None,
    user_id: uuid.UUID | None = None,
    user_nombre: str | None = None,
    ip_address: str | None = None,
) -> dict:
    """Permite modificar el conteo físico de un ítem en un ajuste pendiente de aprobación con audit log."""
    adj_uuid = uuid.UUID(adjustment_id) if isinstance(adjustment_id, str) else adjustment_id
    item_uuid = uuid.UUID(item_id) if isinstance(item_id, str) else item_id

    adj = await db.get(InventoryAdjustment, adj_uuid)
    if not adj:
        raise ValueError("Ajuste no encontrado")
    if adj.estado in ("aprobado", "rechazado"):
        raise ValueError(f"No se puede modificar un ajuste en estado '{adj.estado}'")

    item = await db.get(InventoryAdjustmentItem, item_uuid)
    if not item or item.adjustment_id != adj_uuid:
        raise ValueError("Ítem no encontrado en este ajuste")

    old_fisica = float(item.cantidad_fisica)
    new_fisica = float(cantidad_fisica)
    diff = new_fisica - float(item.cantidad_sistema)
    costo = float(item.costo_unitario or 0)
    impacto_item = diff * costo

    item.cantidad_fisica = new_fisica
    item.diferencia = diff
    item.impacto_gs = int(impacto_item)

    await db.flush()

    # Recalcular impacto total del ajuste
    all_items_res = await db.execute(
        select(InventoryAdjustmentItem).where(InventoryAdjustmentItem.adjustment_id == adj_uuid)
    )
    all_items = all_items_res.scalars().all()
    impacto_total = sum(float(i.impacto_gs or 0) for i in all_items)
    adj.impacto_financiero_gs = int(impacto_total)

    nombre = user_nombre or (await _get_user_nombre(db, user_id)) or "Auditor"

    comentario = (
        f"Conteo físico de {item.product_nombre} (SKU: {item.product_sku}) modificado de {old_fisica} a {new_fisica}."
    )
    if motivo_modificacion and motivo_modificacion.strip():
        comentario += f" Justificación: {motivo_modificacion.strip()}"

    await _write_audit_log(
        db,
        adjustment_id=adj.id,
        accion="edicion_conteo",
        user_id=user_id or uuid.UUID(int=0),
        user_nombre=nombre,
        rol_firmante="auditor",
        comentario=comentario,
        ip_address=ip_address,
        metadata_extra={
            "item_id": str(item.id),
            "product_id": str(item.product_id),
            "cantidad_anterior": old_fisica,
            "cantidad_nueva": new_fisica,
            "justificacion": motivo_modificacion,
        },
    )

    await db.commit()
    return await get_adjustment_detail(db, str(adj.id))


async def get_adjustment_motivos() -> list[dict]:
    """Retorna el catálogo de motivos con su nivel de riesgo."""
    return [
        {
            "codigo": code,
            "label": info["label"],
            "riesgo": info["riesgo"],
            "requiere_evidencia": info["riesgo"] in RIESGOS_CON_EVIDENCIA,
        }
        for code, info in MOTIVOS_AJUSTE.items()
    ]


async def record_quick_merma(
    db: AsyncSession,
    company_id: str,
    warehouse_id: str,
    product_id: str,
    cantidad: float,
    motivo: str,
    observaciones: str = "",
    user_id: uuid.UUID | None = None,
    lot_id: str | None = None,
) -> dict:
    import uuid
    from datetime import datetime, timezone
    
    comp_uuid = uuid.UUID(company_id) if isinstance(company_id, str) else company_id
    wh_uuid = uuid.UUID(warehouse_id) if isinstance(warehouse_id, str) else warehouse_id
    prod_uuid = uuid.UUID(product_id) if isinstance(product_id, str) else product_id
    
    product = await db.get(Product, prod_uuid)
    if not product:
        raise ValueError("Producto no encontrado")
        
    costo = float(product.costo_promedio or product.ultimo_costo or 0)

    # Si se especificó un lote puntual (ej. desde control de vencimientos), descontar del lote
    dec_cant = Decimal(str(cantidad or 0)).quantize(Decimal("0.001"))
    lot_uuid = uuid.UUID(lot_id) if lot_id else None
    if lot_uuid:
        lot = await db.get(StockLot, lot_uuid)
        if lot:
            lot.cantidad_disponible = max(Decimal("0"), Decimal(str(lot.cantidad_disponible or 0)) - dec_cant).quantize(Decimal("0.001"))
            if lot.costo_unitario:
                costo = float(lot.costo_unitario)
    
    # 1. Crear ajuste tipo merma
    adj_code = f"MRM-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:4].upper()}"
    adjustment = InventoryAdjustment(
        company_id=comp_uuid,
        warehouse_id=wh_uuid,
        codigo=adj_code,
        motivo=f"Merma: {motivo}",
        estado="aprobado",
        observaciones=observaciones,
        user_id=user_id,
        aprobado_por=user_id,
        fecha_aprobacion=datetime.now(timezone.utc),
    )
    db.add(adjustment)
    await db.flush()
    
    # 2. Obtener stock actual
    stock = await get_stock(db, warehouse_id, product_id)
    stock_actual = Decimal(str(stock.cantidad or 0)) if stock else Decimal("0")
    nuevo_stock = max(Decimal("0"), stock_actual - dec_cant).quantize(Decimal("0.001"))
    
    # 3. Item de ajuste
    adj_item = InventoryAdjustmentItem(
        adjustment_id=adjustment.id,
        product_id=prod_uuid,
        cantidad_sistema=stock_actual,
        cantidad_fisica=nuevo_stock,
        diferencia=-dec_cant,
        costo_unitario=costo,
    )
    db.add(adj_item)
    
    # 4. Movimiento Kardex
    movement = InventoryMovement(
        company_id=comp_uuid,
        warehouse_id=wh_uuid,
        product_id=prod_uuid,
        tipo="merma",
        cantidad=-dec_cant,
        costo_unitario=costo,
        referencia_type="adjustment",
        referencia_id=adjustment.id,
        motivo=f"Merma ({motivo}): {observaciones}",
        user_id=user_id,
    )
    db.add(movement)
    
    # 5. Actualizar stock
    if stock:
        stock.cantidad = nuevo_stock
        stock.updated_at = datetime.now(timezone.utc)
    else:
        stock = Stock(
            warehouse_id=wh_uuid,
            product_id=prod_uuid,
            cantidad=nuevo_stock,
            costo_unitario=costo,
        )
        db.add(stock)
        
    await db.flush()
    return {
        "id": str(adjustment.id),
        "codigo": adjustment.codigo,
        "product_nombre": product.nombre,
        "cantidad_merma": cantidad,
        "costo_unitario": costo,
        "impacto_financiero_gs": cantidad * costo,
        "stock_restante": nuevo_stock,
    }


async def get_inventory_stats(db: AsyncSession, company_id: str) -> dict:
    from sqlalchemy import text
    import uuid
    
    comp_uuid = uuid.UUID(company_id) if isinstance(company_id, str) else company_id
    
    row = await db.execute(
        text("""
            WITH inv_agg AS (
                SELECT 
                    COUNT(DISTINCT s.product_id) FILTER (WHERE s.cantidad > 0) as total_skus_almacenados,
                    COALESCE(SUM(GREATEST(s.cantidad, 0)), 0) as total_unidades_fisicas,
                    COALESCE(SUM(s.cantidad_reservada), 0) as total_unidades_reservadas,
                    COALESCE(SUM(GREATEST(s.cantidad, 0) * COALESCE(s.costo_unitario, p.costo_promedio, p.ultimo_costo, 0)), 0) as valor_total_costo,
                    COALESCE(SUM(GREATEST(s.cantidad, 0) * COALESCE(p.precio_venta, 0)), 0) as valor_total_venta_proyectada,
                    COALESCE(SUM(CASE WHEN s.cantidad < 0 THEN ABS(s.cantidad) * COALESCE(s.costo_unitario, p.costo_promedio, p.ultimo_costo, 0) ELSE 0 END), 0) as valor_deficit_costo,
                    COUNT(DISTINCT p.id) FILTER (WHERE s.cantidad < 0) as total_skus_deficit,
                    COUNT(DISTINCT p.id) FILTER (WHERE COALESCE(s.cantidad, 0) <= 0) as total_quiebres,
                    COUNT(DISTINCT p.id) FILTER (WHERE s.cantidad > 0 AND s.cantidad <= COALESCE(p.stock_minimo, 5)) as total_bajos
                FROM products p
                LEFT JOIN stock s ON s.product_id = p.id
                WHERE p.company_id = :comp_id AND p.activo = true
            ),
            mermas_agg AS (
                SELECT 
                    COALESCE(COUNT(im.id), 0) as cant_mermas_mes,
                    COALESCE(SUM(ABS(im.cantidad) * COALESCE(im.costo_unitario, 0)), 0) as monto_mermas_mes_gs
                FROM inventory_movements im
                WHERE im.company_id = :comp_id 
                  AND im.tipo = 'merma'
                  AND im.created_at >= NOW() - INTERVAL '30 days'
            )
            SELECT * FROM inv_agg, mermas_agg;
        """),
        {"comp_id": comp_uuid}
    )
    res = row.first()
    return {
        "total_skus_almacenados": int(res.total_skus_almacenados or 0) if res else 0,
        "total_unidades_fisicas": float(res.total_unidades_fisicas or 0) if res else 0,
        "total_unidades_reservadas": float(res.total_unidades_reservadas or 0) if res else 0,
        "valor_total_costo": float(res.valor_total_costo or 0) if res else 0.0,
        "valor_total_venta_proyectada": float(res.valor_total_venta_proyectada or 0) if res else 0.0,
        "valor_deficit_costo": float(res.valor_deficit_costo or 0) if res else 0.0,
        "total_skus_deficit": int(res.total_skus_deficit or 0) if res else 0,
        "total_quiebres": int(res.total_quiebres or 0) if res else 0,
        "total_bajos": int(res.total_bajos or 0) if res else 0,
        "cant_mermas_mes": int(res.cant_mermas_mes or 0) if res else 0,
        "monto_mermas_mes_gs": float(res.monto_mermas_mes_gs or 0) if res else 0.0,
    }


async def get_lots_expiries(
    db: AsyncSession,
    company_id: str,
    warehouse_id: str | None = None,
    estado: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict:
    from sqlalchemy import text
    from datetime import datetime, timezone, timedelta
    import uuid

    comp_id = uuid.UUID(company_id) if isinstance(company_id, str) else company_id

    # 1. Query KPIs for lots
    kpis_q = await db.execute(text("""
        SELECT 
            COUNT(*) as total_lotes,
            COALESCE(SUM(CASE WHEN fecha_vencimiento IS NOT NULL AND fecha_vencimiento < NOW() AND cantidad_disponible > 0 THEN 1 ELSE 0 END), 0) as vencidos,
            COALESCE(SUM(CASE WHEN fecha_vencimiento IS NOT NULL AND fecha_vencimiento >= NOW() AND fecha_vencimiento <= NOW() + INTERVAL '7 days' AND cantidad_disponible > 0 THEN 1 ELSE 0 END), 0) as critico_7d,
            COALESCE(SUM(CASE WHEN fecha_vencimiento IS NOT NULL AND fecha_vencimiento > NOW() + INTERVAL '7 days' AND fecha_vencimiento <= NOW() + INTERVAL '30 days' AND cantidad_disponible > 0 THEN 1 ELSE 0 END), 0) as alerta_30d,
            COALESCE(SUM(CASE WHEN fecha_vencimiento IS NOT NULL AND fecha_vencimiento <= NOW() + INTERVAL '30 days' AND cantidad_disponible > 0 THEN costo_unitario * cantidad_disponible ELSE 0 END), 0) as valor_en_riesgo,
            COALESCE(SUM(CASE WHEN cantidad_disponible > 0 THEN costo_unitario * cantidad_disponible ELSE 0 END), 0) as valor_total_stock
        FROM stock_lots
        WHERE company_id = :comp_id AND cantidad_disponible > 0
    """), {"comp_id": comp_id})
    k_row = kpis_q.fetchone()

    # 2. Query individual lots
    query_str = """
        SELECT 
            sl.id,
            sl.referencia,
            sl.warehouse_id,
            sl.product_id,
            COALESCE(p.nombre, 'Producto ' || SUBSTRING(sl.product_id::text, 1, 8)) as product_nombre,
            COALESCE(p.codigo_barra, p.sku, '') as product_codigo,
            COALESCE(cat.nombre, 'General') as categoria,
            sl.cantidad as cantidad_inicial,
            sl.cantidad_disponible,
            sl.costo_unitario,
            (sl.costo_unitario * sl.cantidad_disponible) as costo_total_disponible,
            sl.fecha_ingreso,
            sl.fecha_vencimiento,
            CASE 
                WHEN sl.fecha_vencimiento IS NULL THEN 9999
                ELSE EXTRACT(DAY FROM sl.fecha_vencimiento - NOW())::int
            END as dias_restantes,
            CASE 
                WHEN sl.fecha_vencimiento IS NULL THEN 'sin_vencimiento'
                WHEN sl.fecha_vencimiento < NOW() THEN 'vencido'
                WHEN sl.fecha_vencimiento <= NOW() + INTERVAL '7 days' THEN 'critico_7d'
                WHEN sl.fecha_vencimiento <= NOW() + INTERVAL '30 days' THEN 'alerta_30d'
                ELSE 'vigente'
            END as estado_vencimiento
        FROM stock_lots sl
        LEFT JOIN products p ON sl.product_id = p.id
        LEFT JOIN product_categories cat ON p.categoria_id = cat.id
        WHERE sl.company_id = :comp_id AND sl.cantidad_disponible > 0
    """
    params: dict = {"comp_id": comp_id, "limit": limit, "offset": offset}
    if warehouse_id:
        query_str += " AND sl.warehouse_id = :wh_id"
        params["wh_id"] = uuid.UUID(warehouse_id) if isinstance(warehouse_id, str) else warehouse_id

    if estado == "vencido":
        query_str += " AND sl.fecha_vencimiento IS NOT NULL AND sl.fecha_vencimiento < NOW()"
    elif estado == "critico_7d":
        query_str += " AND sl.fecha_vencimiento IS NOT NULL AND sl.fecha_vencimiento >= NOW() AND sl.fecha_vencimiento <= NOW() + INTERVAL '7 days'"
    elif estado == "alerta_30d":
        query_str += " AND sl.fecha_vencimiento IS NOT NULL AND sl.fecha_vencimiento > NOW() + INTERVAL '7 days' AND sl.fecha_vencimiento <= NOW() + INTERVAL '30 days'"
    elif estado == "vigente":
        query_str += " AND (sl.fecha_vencimiento IS NULL OR sl.fecha_vencimiento > NOW() + INTERVAL '30 days')"

    query_str += """
        ORDER BY 
            CASE 
                WHEN sl.fecha_vencimiento IS NULL THEN 2 
                ELSE 1 
            END,
            sl.fecha_vencimiento ASC
        LIMIT :limit OFFSET :offset
    """

    res = await db.execute(text(query_str), params)
    lots = []
    for r in res.fetchall():
        lots.append({
            "id": str(r.id),
            "referencia": r.referencia or "LOTE-STD",
            "warehouse_id": str(r.warehouse_id),
            "product_id": str(r.product_id),
            "product_nombre": r.product_nombre,
            "product_codigo": r.product_codigo,
            "categoria": r.categoria.strip() if r.categoria else "General",
            "cantidad_inicial": int(r.cantidad_inicial or 0),
            "cantidad_disponible": int(r.cantidad_disponible or 0),
            "costo_unitario": float(r.costo_unitario or 0),
            "costo_total_disponible": float(r.costo_total_disponible or 0),
            "fecha_ingreso": r.fecha_ingreso.isoformat() if r.fecha_ingreso else None,
            "fecha_vencimiento": r.fecha_vencimiento.isoformat() if r.fecha_vencimiento else None,
            "dias_restantes": int(r.dias_restantes),
            "estado_vencimiento": r.estado_vencimiento,
        })

    return {
        "kpis": {
            "total_lotes": int(k_row.total_lotes or 0) if k_row else 0,
            "vencidos": int(k_row.vencidos or 0) if k_row else 0,
            "critico_7d": int(k_row.critico_7d or 0) if k_row else 0,
            "alerta_30d": int(k_row.alerta_30d or 0) if k_row else 0,
            "valor_en_riesgo": float(k_row.valor_en_riesgo or 0) if k_row else 0.0,
            "valor_total_stock": float(k_row.valor_total_stock or 0) if k_row else 0.0,
        },
        "lots": lots,
    }

async def get_kardex_summary(
    db: AsyncSession,
    company_id: str,
    fecha_desde: str | None = None,
    fecha_hasta: str | None = None,
    product_id: str | None = None,
    product_ids: str | None = None,
    warehouse_id: str | None = None,
    tipo: str | None = None,
    search: str | None = None,
    all_history: bool = False,
) -> dict:
    """Resumen simétrico del Kardex para Vista General o Kardex por Producto(s).
    Totaliza exactamente el período y los filtros activos en zona America/Asuncion,
    y cuando hay producto(s) seleccionado(s) calcula Saldo Inicial, Entradas,
    Salidas, Neto, Saldo Final y Stock Actual."""
    from sqlalchemy import text
    import uuid
    from datetime import datetime, time, timedelta
    from zoneinfo import ZoneInfo

    py_tz = ZoneInfo("America/Asuncion")
    comp_uuid = uuid.UUID(company_id) if isinstance(company_id, str) else company_id
    selected_pids = _parse_kardex_product_ids(product_id, product_ids)
    start_dt, end_dt = _parse_kardex_asuncion_bounds(fecha_desde, fecha_hasta)

    # Si no se especifican fechas ni all_history y estamos en modo general,
    # acotamos por defecto a los últimos 30 días locales (evitando escanear ~1M filas sin intención).
    if start_dt is None and end_dt is None and not selected_pids and not all_history:
        today_py = datetime.now(py_tz).date()
        start_dt = datetime.combine(today_py - timedelta(days=30), time.min, tzinfo=py_tz)

    params: dict = {"comp_id": comp_uuid}
    clauses = ["im.company_id = :comp_id", "im.tipo != 'salida_venta_lote'"]

    pid_placeholders: list[str] = []
    if selected_pids:
        for idx, pid in enumerate(selected_pids):
            pname = f"pid_{idx}"
            params[pname] = pid
            pid_placeholders.append(f":{pname}")
        clauses.append(f"im.product_id IN ({', '.join(pid_placeholders)})")

    if warehouse_id:
        clauses.append("im.warehouse_id = :wh_id")
        params["wh_id"] = uuid.UUID(warehouse_id) if isinstance(warehouse_id, str) else warehouse_id

    if start_dt is not None:
        clauses.append("im.created_at >= :start_dt")
        params["start_dt"] = start_dt
    if end_dt is not None:
        clauses.append("im.created_at < :end_dt")
        params["end_dt"] = end_dt

    needs_product_or_user_join = False
    tipo_clause = _build_kardex_tipo_clause(tipo, "im", params)
    if tipo_clause:
        clauses.append(tipo_clause)
    if search and search.strip():
        clauses.append(
            "(p.nombre ILIKE :search OR p.sku ILIKE :search "
            "OR im.motivo ILIKE :search OR u.nombre ILIKE :search)"
        )
        params["search"] = f"%{search.strip()}%"
        needs_product_or_user_join = True

    where = " AND ".join(clauses)
    extra_joins = (
        "LEFT JOIN products p ON p.id = im.product_id LEFT JOIN users u ON u.id = im.user_id"
        if needs_product_or_user_join
        else ""
    )

    totales_row = await db.execute(
        text(f"""
            SELECT
                COUNT(*) AS total_movimientos,
                COUNT(DISTINCT im.product_id) AS productos_con_movimiento,
                COALESCE(SUM(im.cantidad) FILTER (WHERE im.cantidad > 0), 0) AS total_entradas,
                COALESCE(SUM(im.cantidad) FILTER (WHERE im.cantidad < 0), 0) AS total_salidas,
                COUNT(*) FILTER (WHERE im.cantidad > 0) AS movimientos_entrada,
                COUNT(*) FILTER (WHERE im.cantidad < 0) AS movimientos_salida,
                COALESCE(SUM(im.cantidad * COALESCE(im.costo_unitario, 0)) FILTER (WHERE im.cantidad > 0), 0) AS valor_entradas_gs,
                COALESCE(SUM(ABS(im.cantidad) * COALESCE(im.costo_unitario, 0)) FILTER (WHERE im.cantidad < 0), 0) AS valor_salidas_gs,
                COUNT(*) FILTER (WHERE im.referencia_type = 'legacy_import') AS total_legacy
            FROM inventory_movements im
            {extra_joins}
            WHERE {where}
        """),
        params,
    )
    totales = totales_row.first()

    # Desglose por tipo de movimiento dentro del filtro activo
    por_tipo_res = await db.execute(
        text(f"""
            SELECT
                im.tipo,
                COUNT(*) AS movimientos,
                COALESCE(SUM(im.cantidad) FILTER (WHERE im.cantidad > 0), 0) AS entradas,
                COALESCE(SUM(im.cantidad) FILTER (WHERE im.cantidad < 0), 0) AS salidas,
                COALESCE(SUM(im.cantidad), 0) AS neto
            FROM inventory_movements im
            {extra_joins}
            WHERE {where}
            GROUP BY im.tipo
            ORDER BY SUM(ABS(im.cantidad)) DESC
        """),
        params,
    )
    por_tipo = [
        {
            "tipo": r[0],
            "movimientos": int(r[1] or 0),
            "entradas": float(r[2] or 0),
            "salidas": float(r[3] or 0),
            "neto": float(r[4] or 0),
        }
        for r in por_tipo_res
    ]

    top_joins = "LEFT JOIN products p ON p.id = im.product_id" + (
        " LEFT JOIN users u ON u.id = im.user_id" if needs_product_or_user_join else ""
    )
    top_result = await db.execute(
        text(f"""
            SELECT
                im.product_id,
                p.nombre,
                p.sku,
                p.unidad_medida,
                SUM(ABS(im.cantidad)) AS volumen,
                COUNT(*) AS movimientos,
                COALESCE(SUM(im.cantidad) FILTER (WHERE im.cantidad > 0), 0) AS entradas,
                COALESCE(SUM(im.cantidad) FILTER (WHERE im.cantidad < 0), 0) AS salidas
            FROM inventory_movements im
            {top_joins}
            WHERE {where}
            GROUP BY im.product_id, p.nombre, p.sku, p.unidad_medida
            ORDER BY volumen DESC
            LIMIT 8
        """),
        params,
    )
    top_productos = [
        {
            "product_id": str(r[0]) if r[0] else None,
            "nombre": r[1] or "Producto",
            "sku": r[2] or "",
            "unidad_medida": r[3] or "UN",
            "volumen": float(r[4] or 0),
            "movimientos": int(r[5] or 0),
            "entradas": float(r[6] or 0),
            "salidas": float(r[7] or 0),
            "neto": float((r[6] or 0) + (r[7] or 0)),
        }
        for r in top_result
    ]

    is_single_day = bool(fecha_desde and fecha_hasta and fecha_desde == fecha_hasta)
    if is_single_day:
        horas_result = await db.execute(
            text(f"""
                SELECT
                    TO_CHAR(im.created_at AT TIME ZONE 'America/Asuncion', 'HH24:00') AS hora,
                    COALESCE(SUM(im.cantidad) FILTER (WHERE im.cantidad > 0), 0) AS entradas,
                    COALESCE(SUM(im.cantidad) FILTER (WHERE im.cantidad < 0), 0) AS salidas,
                    COUNT(*) AS movimientos
                FROM inventory_movements im
                {extra_joins}
                WHERE {where}
                GROUP BY 1
                ORDER BY 1
            """),
            params,
        )
        by_h = {
            r[0]: (float(r[1] or 0), float(r[2] or 0), int(r[3] or 0))
            for r in horas_result
            if r[0]
        }
        seen_h = [int(k[:2]) for k in by_h.keys() if len(k) >= 2 and k[:2].isdigit()]
        min_h = min([6] + seen_h)
        max_h = max([22] + seen_h)
        por_dia = [
            {
                "dia": f"{h:02d}:00",
                "entradas": by_h.get(f"{h:02d}:00", (0.0, 0.0, 0))[0],
                "salidas": by_h.get(f"{h:02d}:00", (0.0, 0.0, 0))[1],
                "movimientos": by_h.get(f"{h:02d}:00", (0.0, 0.0, 0))[2],
            }
            for h in range(min_h, max_h + 1)
        ]
    else:
        dias_result = await db.execute(
            text(f"""
                SELECT
                    (im.created_at AT TIME ZONE 'America/Asuncion')::date AS dia,
                    COALESCE(SUM(im.cantidad) FILTER (WHERE im.cantidad > 0), 0) AS entradas,
                    COALESCE(SUM(im.cantidad) FILTER (WHERE im.cantidad < 0), 0) AS salidas,
                    COUNT(*) AS movimientos
                FROM inventory_movements im
                {extra_joins}
                WHERE {where}
                GROUP BY 1
                ORDER BY 1
            """),
            params,
        )
        por_dia = [
            {
                "dia": r[0].isoformat(),
                "entradas": float(r[1] or 0),
                "salidas": float(r[2] or 0),
                "movimientos": int(r[3] or 0),
            }
            for r in dias_result
        ]

    # Si hay producto(s) seleccionado(s), calculamos Saldo Inicial antes del período,
    # Saldo Final al cierre del período y Stock Actual real para cada producto y en total.
    saldo_inicial: float | None = None
    saldo_final: float | None = None
    stock_actual: float | None = None
    productos_detalle: list[dict] = []

    if selected_pids:
        bal_params: dict = {"comp_id": comp_uuid}
        for idx, pid in enumerate(selected_pids):
            bal_params[f"pid_{idx}"] = pid

        wh_mov_filter = ""
        wh_stock_filter = "w.company_id = :comp_id"
        if warehouse_id:
            wh_uuid = uuid.UUID(warehouse_id) if isinstance(warehouse_id, str) else warehouse_id
            bal_params["wh_id"] = wh_uuid
            wh_mov_filter = " AND im.warehouse_id = :wh_id"
            wh_stock_filter += " AND s.warehouse_id = :wh_id"

        if start_dt is not None:
            bal_params["start_dt"] = start_dt
            init_expr = "COALESCE(SUM(im.cantidad) FILTER (WHERE im.created_at < :start_dt), 0)"
        else:
            init_expr = "0::numeric"

        if end_dt is not None:
            bal_params["end_dt"] = end_dt
            close_expr = "COALESCE(SUM(im.cantidad) FILTER (WHERE im.created_at < :end_dt), 0)"
        else:
            close_expr = "COALESCE(SUM(im.cantidad), 0)"

        period_conds = []
        if start_dt is not None:
            period_conds.append("im.created_at >= :start_dt")
        if end_dt is not None:
            period_conds.append("im.created_at < :end_dt")
        period_filter_sql = ("WHERE " + " AND ".join(period_conds)) if period_conds else ""

        prod_rows = await db.execute(
            text(f"""
                WITH mov_balances AS (
                    SELECT
                        im.product_id,
                        {init_expr} AS saldo_inicial,
                        {close_expr} AS saldo_final,
                        COALESCE(SUM(im.cantidad) FILTER (
                            {("WHERE " + " AND ".join(period_conds + ["im.cantidad > 0"])) if period_conds else "WHERE im.cantidad > 0"}
                        ), 0) AS entradas_periodo_total,
                        COALESCE(SUM(im.cantidad) FILTER (
                            {("WHERE " + " AND ".join(period_conds + ["im.cantidad < 0"])) if period_conds else "WHERE im.cantidad < 0"}
                        ), 0) AS salidas_periodo_total,
                        COUNT(*) {f"FILTER ({period_filter_sql})" if period_filter_sql else ""} AS movs_periodo_total
                    FROM inventory_movements im
                    WHERE im.company_id = :comp_id
                      AND im.product_id IN ({', '.join(pid_placeholders)})
                      AND im.tipo != 'salida_venta_lote'
                      {wh_mov_filter}
                    GROUP BY im.product_id
                ),
                curr_stock AS (
                    SELECT s.product_id, COALESCE(SUM(s.cantidad), 0) AS stock_actual
                    FROM stock s
                    JOIN warehouses w ON w.id = s.warehouse_id
                    WHERE {wh_stock_filter}
                      AND s.product_id IN ({', '.join(pid_placeholders)})
                    GROUP BY s.product_id
                )
                SELECT
                    p.id,
                    p.sku,
                    p.nombre,
                    p.unidad_medida,
                    COALESCE(p.costo_promedio, p.ultimo_costo, 0) AS costo_ref,
                    COALESCE(p.precio_venta, 0) AS precio_venta,
                    COALESCE(mb.saldo_inicial, 0) AS saldo_inicial,
                    COALESCE(mb.saldo_final, 0) AS saldo_final,
                    COALESCE(mb.entradas_periodo_total, 0) AS entradas_periodo,
                    COALESCE(mb.salidas_periodo_total, 0) AS salidas_periodo,
                    COALESCE(mb.movs_periodo_total, 0) AS movs_periodo,
                    COALESCE(cs.stock_actual, 0) AS stock_actual
                FROM products p
                LEFT JOIN mov_balances mb ON mb.product_id = p.id
                LEFT JOIN curr_stock cs ON cs.product_id = p.id
                WHERE p.id IN ({', '.join(pid_placeholders)})
                ORDER BY p.nombre
            """),
            bal_params,
        )
        for pr in prod_rows:
            s_ini = float(pr[6] or 0)
            s_fin = float(pr[7] or 0)
            ent_p = float(pr[8] or 0)
            sal_p = float(pr[9] or 0)
            st_act = float(pr[11] or 0)
            productos_detalle.append({
                "id": str(pr[0]),
                "sku": pr[1] or "",
                "nombre": pr[2] or "Producto",
                "unidad_medida": pr[3] or "UN",
                "costo_unitario": float(pr[4] or 0),
                "precio_venta": float(pr[5] or 0),
                "saldo_inicial": s_ini,
                "saldo_final": s_fin,
                "entradas": ent_p,
                "salidas": sal_p,
                "neto": ent_p + sal_p,
                "movimientos": int(pr[10] or 0),
                "stock_actual": st_act,
            })

        saldo_inicial = sum(x["saldo_inicial"] for x in productos_detalle)
        saldo_final = sum(x["saldo_final"] for x in productos_detalle)
        stock_actual = sum(x["stock_actual"] for x in productos_detalle)

    total_entradas = float(totales.total_entradas) if totales else 0.0
    total_salidas = float(totales.total_salidas) if totales else 0.0
    modo = (
        "producto"
        if len(selected_pids) == 1
        else ("multi_producto" if len(selected_pids) > 1 else "general")
    )

    return {
        "modo": modo,
        "tiene_subfiltro": bool((tipo and tipo.strip()) or (search and search.strip())),
        "total_movimientos": int(totales.total_movimientos) if totales else 0,
        "productos_con_movimiento": int(totales.productos_con_movimiento) if totales else 0,
        "total_entradas": total_entradas,
        "total_salidas": total_salidas,
        "neto_periodo": total_entradas + total_salidas,
        "movimientos_entrada": int(totales.movimientos_entrada) if totales else 0,
        "movimientos_salida": int(totales.movimientos_salida) if totales else 0,
        "valor_entradas_gs": float(totales.valor_entradas_gs) if totales else 0.0,
        "valor_salidas_gs": float(totales.valor_salidas_gs) if totales else 0.0,
        "total_legacy": int(totales.total_legacy) if totales else 0,
        "saldo_inicial": saldo_inicial,
        "saldo_final": saldo_final,
        "stock_actual": stock_actual,
        "productos_detalle": productos_detalle,
        "por_tipo": por_tipo,
        "top_productos": top_productos,
        "por_dia": por_dia,
    }



# ---------------------------------------------------------------------------
# Toma Física de Inventario
# ---------------------------------------------------------------------------

async def get_supplier_categories(
    db: AsyncSession,
    company_id: uuid.UUID,
    supplier_id: uuid.UUID,
) -> list[dict]:
    """Retorna las categorías con productos activos asociados a un proveedor específico para toma física."""
    from sqlalchemy import text as sqtext

    query = """
        SELECT 
            COALESCE(c.id::text, 'sin_categoria') as id,
            COALESCE(c.nombre, 'Sin Categoría') as nombre,
            c.codigo,
            COUNT(p.id) as total_productos
        FROM products p
        LEFT JOIN product_categories c ON c.id = p.categoria_id
        WHERE p.company_id = :comp_id 
          AND p.supplier_id = :sup_id 
          AND p.activo = true
        GROUP BY c.id, c.nombre, c.codigo
        ORDER BY total_productos DESC, c.nombre ASC
    """
    res = await db.execute(sqtext(query), {"comp_id": company_id, "sup_id": supplier_id})
    rows = res.fetchall()
    return [
        {
            "id": row.id,
            "nombre": (row.nombre or "Sin Categoría").strip(),
            "codigo": row.codigo,
            "total_productos": int(row.total_productos or 0),
        }
        for row in rows
    ]


async def create_physical_session(
    db: AsyncSession,
    data: PhysicalSessionCreate,
    user_id: uuid.UUID | None = None,
    user_nombre: str | None = None,
) -> PhysicalInventorySession:
    """Crea una sesión de toma física y pre-carga los ítems con el stock actual.
    
    El stock del sistema queda congelado en cada ítem (cantidad_sistema).
    Los contadores registran sus conteos sin ver los valores del sistema.
    """
    from sqlalchemy import text as sqtext

    # Resolver nombres legibles de proveedor o categoría si no vinieron explícitos
    supplier_nom = data.supplier_nombre
    if data.supplier_id and not supplier_nom:
        sup_r = await db.execute(sqtext("SELECT razon_social FROM suppliers WHERE id = :sid"), {"sid": data.supplier_id})
        sup_row = sup_r.fetchone()
        if sup_row:
            supplier_nom = sup_row[0]

    categoria_nom = data.categoria_nombre
    cat_id_to_store = data.categoria_id
    if data.categoria_id and not categoria_nom:
        cat_r = await db.execute(sqtext("SELECT nombre FROM product_categories WHERE id = :cid"), {"cid": data.categoria_id})
        cat_row = cat_r.fetchone()
        if cat_row:
            categoria_nom = cat_row[0]
    elif data.categoria_ids and not categoria_nom:
        if len(data.categoria_ids) == 1:
            cid0 = data.categoria_ids[0]
            if cid0 == "sin_categoria":
                categoria_nom = "Sin Categoría"
            else:
                try:
                    cat_uuid = uuid.UUID(str(cid0))
                    cat_id_to_store = cat_uuid
                    cat_r = await db.execute(sqtext("SELECT nombre FROM product_categories WHERE id = :cid"), {"cid": cat_uuid})
                    cat_row = cat_r.fetchone()
                    if cat_row:
                        categoria_nom = cat_row[0]
                except (ValueError, TypeError):
                    pass
        elif len(data.categoria_ids) > 1:
            categoria_nom = f"{len(data.categoria_ids)} categorías"

    alcance_desc = data.descripcion_alcance
    if not alcance_desc:
        if data.tipo == "proveedor" or data.supplier_id:
            if categoria_nom:
                alcance_desc = f"Proveedor: {supplier_nom or 'Seleccionado'} ({categoria_nom})"
            else:
                alcance_desc = f"Proveedor: {supplier_nom or 'Seleccionado'}"
        elif data.tipo == "sector" or data.categoria_id:
            alcance_desc = f"Sector: {categoria_nom or 'Seleccionado'}"
        elif data.tipo == "producto" or getattr(data, "product_ids", None):
            cnt = len(getattr(data, "product_ids", None) or [])
            alcance_desc = f"Por Producto ({cnt} seleccionado{'s' if cnt != 1 else ''})"

    session_code = f"TF-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M')}-{uuid.uuid4().hex[:4].upper()}"
    session = PhysicalInventorySession(
        company_id=data.company_id,
        warehouse_id=data.warehouse_id,
        codigo=session_code,
        tipo=data.tipo,
        categoria_id=cat_id_to_store,
        categoria_nombre=categoria_nom[:150] if categoria_nom else None,
        supplier_id=data.supplier_id,
        supplier_nombre=supplier_nom[:150] if supplier_nom else None,
        pasillo=data.pasillo,
        descripcion_alcance=alcance_desc,
        notas=data.notas,
        estado="abierta",
        creado_por=user_id,
        creado_por_nombre=user_nombre,
        contador_1_id=data.contador_1_id,
        contador_1_nombre=data.contador_1_nombre,
        contador_2_id=data.contador_2_id,
        contador_2_nombre=data.contador_2_nombre,
        fecha_inicio=datetime.now(timezone.utc),
    )
    db.add(session)
    await db.flush()

    # Pre-cargar ítems con stock actual del depósito
    query_params: dict = {"wh_id": data.warehouse_id, "comp_id": data.company_id}

    pids_list = getattr(data, "product_ids", None)
    if (data.tipo == "producto" or pids_list) and pids_list:
        uuid_prods = []
        for pid in pids_list:
            try:
                uuid_prods.append(uuid.UUID(str(pid)))
            except (ValueError, TypeError):
                pass
        items_query = """
            SELECT
                p.id as product_id,
                p.nombre as product_nombre,
                p.sku as product_sku,
                COALESCE(p.codigo_barra, '') as product_codigo_barra,
                COALESCE(s.cantidad, 0) as cantidad_sistema,
                COALESCE(s.costo_unitario, p.costo_promedio, p.ultimo_costo, 0) as costo_unitario
            FROM products p
            LEFT JOIN stock s ON s.product_id = p.id AND s.warehouse_id = :wh_id
            WHERE p.company_id = :comp_id AND p.activo = true AND p.id = ANY(:prod_ids)
        """
        query_params["prod_ids"] = uuid_prods
    elif data.tipo == "proveedor" or data.supplier_id:
        items_query = """
            SELECT
                p.id as product_id,
                p.nombre as product_nombre,
                p.sku as product_sku,
                COALESCE(p.codigo_barra, '') as product_codigo_barra,
                COALESCE(s.cantidad, 0) as cantidad_sistema,
                COALESCE(s.costo_unitario, p.costo_promedio, p.ultimo_costo, 0) as costo_unitario
            FROM products p
            LEFT JOIN stock s ON s.product_id = p.id AND s.warehouse_id = :wh_id
            WHERE p.company_id = :comp_id AND p.activo = true AND p.supplier_id = :sup_id
        """
        query_params["sup_id"] = data.supplier_id

        if data.categoria_ids and len(data.categoria_ids) > 0:
            uuid_cats = []
            has_sin_cat = False
            for cid in data.categoria_ids:
                if str(cid).lower() in ("sin_categoria", "__none__", "null", "none"):
                    has_sin_cat = True
                else:
                    try:
                        uuid_cats.append(uuid.UUID(str(cid)))
                    except (ValueError, TypeError):
                        pass

            if uuid_cats and has_sin_cat:
                items_query += " AND (p.categoria_id = ANY(:cat_ids) OR p.categoria_id IS NULL)"
                query_params["cat_ids"] = uuid_cats
            elif uuid_cats:
                items_query += " AND p.categoria_id = ANY(:cat_ids)"
                query_params["cat_ids"] = uuid_cats
            elif has_sin_cat:
                items_query += " AND p.categoria_id IS NULL"
        elif data.categoria_id:
            items_query += " AND p.categoria_id = :cat_id"
            query_params["cat_id"] = data.categoria_id
    elif data.tipo == "sector" or data.categoria_id:
        items_query = """
            SELECT
                p.id as product_id,
                p.nombre as product_nombre,
                p.sku as product_sku,
                COALESCE(p.codigo_barra, '') as product_codigo_barra,
                COALESCE(s.cantidad, 0) as cantidad_sistema,
                COALESCE(s.costo_unitario, p.costo_promedio, p.ultimo_costo, 0) as costo_unitario
            FROM products p
            LEFT JOIN stock s ON s.product_id = p.id AND s.warehouse_id = :wh_id
            WHERE p.company_id = :comp_id AND p.activo = true AND p.categoria_id = :cat_id
        """
        query_params["cat_id"] = data.categoria_id
    else:
        items_query = """
            SELECT
                s.product_id,
                p.nombre as product_nombre,
                p.sku as product_sku,
                COALESCE(p.codigo_barra, '') as product_codigo_barra,
                s.cantidad as cantidad_sistema,
                COALESCE(s.costo_unitario, p.costo_promedio, p.ultimo_costo, 0) as costo_unitario
            FROM stock s
            JOIN products p ON p.id = s.product_id
            WHERE s.warehouse_id = :wh_id AND p.activo = true
        """

    items_query += " ORDER BY p.nombre"

    items_result = await db.execute(sqtext(items_query), query_params)
    items_rows = items_result.fetchall()

    for row in items_rows:
        item = PhysicalInventorySessionItem(
            session_id=session.id,
            product_id=row.product_id,
            product_nombre=row.product_nombre,
            product_sku=row.product_sku,
            product_codigo_barra=row.product_codigo_barra,
            cantidad_sistema=float(row.cantidad_sistema or 0),
            costo_unitario=int(row.costo_unitario or 0) if row.costo_unitario else None,
            estado="pendiente",
        )
        db.add(item)

    session.total_items = len(items_rows)
    session.estado = "en_conteo"
    await db.flush()
    await db.refresh(session)
    return session


async def get_physical_session(db: AsyncSession, session_id: str) -> PhysicalInventorySession | None:
    sid = uuid.UUID(session_id) if isinstance(session_id, str) else session_id
    result = await db.execute(
        select(PhysicalInventorySession).where(PhysicalInventorySession.id == sid)
    )
    return result.scalar_one_or_none()


async def list_physical_sessions(
    db: AsyncSession,
    company_id: str,
    warehouse_id: str | None = None,
    estado: str | None = None,
    supplier_id: str | None = None,
    categoria_id: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[dict]:
    from sqlalchemy import text as sqtext

    comp_uuid = uuid.UUID(company_id) if isinstance(company_id, str) else company_id
    where = "s.company_id = :comp_id"
    params: dict = {"comp_id": comp_uuid, "offset": offset}
    limit_clause = ""
    if limit is not None:
        params["limit"] = limit
        limit_clause = "LIMIT :limit"

    if warehouse_id:
        where += " AND s.warehouse_id = :wh_id"
        params["wh_id"] = uuid.UUID(warehouse_id) if isinstance(warehouse_id, str) else warehouse_id
    if estado:
        where += " AND s.estado = :estado"
        params["estado"] = estado
    if supplier_id:
        where += " AND s.supplier_id = :sup_id"
        params["sup_id"] = uuid.UUID(supplier_id) if isinstance(supplier_id, str) else supplier_id
    if categoria_id:
        where += " AND s.categoria_id = :cat_id"
        params["cat_id"] = uuid.UUID(categoria_id) if isinstance(categoria_id, str) else categoria_id

    query = f"""
        SELECT
            s.id, s.codigo, s.tipo, s.estado,
            s.total_items, s.items_con_diferencia,
            s.diferencia_total_unidades, s.diferencia_total_gs,
            s.creado_por_nombre, s.contador_1_nombre, s.contador_2_nombre, s.cerrado_por_nombre,
            s.fecha_inicio, s.fecha_cierre,
            s.adjustment_id, s.notas, s.descripcion_alcance,
            s.created_at,
            s.supplier_id, s.supplier_nombre, s.categoria_id, s.categoria_nombre,
            w.nombre as warehouse_nombre
        FROM physical_inventory_sessions s
        LEFT JOIN warehouses w ON w.id = s.warehouse_id
        WHERE {where}
        ORDER BY s.created_at DESC
        {limit_clause} OFFSET :offset
    """
    result = await db.execute(sqtext(query), params)
    return [dict(r._mapping) for r in result]


async def register_item_count(
    db: AsyncSession,
    session_id: str,
    item_id: str,
    body: PhysicalSessionItemCountBody,
    user_id: uuid.UUID | None = None,
) -> PhysicalInventorySessionItem:
    """Registra el conteo 1 o 2 de un ítem. El contador 2 no ve el conteo 1 (doble ciego)."""
    sid = uuid.UUID(session_id) if isinstance(session_id, str) else session_id
    iid = uuid.UUID(item_id) if isinstance(item_id, str) else item_id

    session_res = await db.execute(
        select(PhysicalInventorySession).where(PhysicalInventorySession.id == sid)
    )
    session = session_res.scalar_one_or_none()
    if not session or session.estado not in ("en_conteo", "abierta"):
        raise ValueError("La sesión no está activa para recibir conteos")

    item_res = await db.execute(
        select(PhysicalInventorySessionItem).where(
            PhysicalInventorySessionItem.id == iid,
            PhysicalInventorySessionItem.session_id == sid,
        )
    )
    item = item_res.scalar_one_or_none()
    if not item:
        raise ValueError("Ítem no encontrado en la sesión")

    now = datetime.now(timezone.utc)
    qty = float(body.cantidad)
    if body.numero_conteo == 1:
        item.cantidad_conteo_1 = qty
        item.contado_1_at = now
        item.contado_1_by = user_id

        # Si ya existía conteo 2, evaluar si coinciden
        if item.cantidad_conteo_2 is not None:
            if abs(qty - float(item.cantidad_conteo_2)) < 0.001:
                item.cantidad_final = qty
                item.diferencia = qty - float(item.cantidad_sistema)
                item.impacto_gs = int(item.diferencia * float(item.costo_unitario or 0))
                item.estado = "reconciliado"
            else:
                item.cantidad_final = None
                item.diferencia = None
                item.impacto_gs = None
                item.estado = "conteo_2"  # Discrepancia activa entre conteo 1 y 2
        else:
            # Conteo simple / preliminar: la cantidad contada es la base de diferencia
            item.cantidad_final = qty
            item.diferencia = qty - float(item.cantidad_sistema)
            item.impacto_gs = int(item.diferencia * float(item.costo_unitario or 0))
            item.estado = "conteo_1"
    else:
        item.cantidad_conteo_2 = qty
        item.contado_2_at = now
        item.contado_2_by = user_id

        # Si ya existía conteo 1, evaluar coincidencia
        if item.cantidad_conteo_1 is not None:
            if abs(qty - float(item.cantidad_conteo_1)) < 0.001:
                item.cantidad_final = qty
                item.diferencia = qty - float(item.cantidad_sistema)
                item.impacto_gs = int(item.diferencia * float(item.costo_unitario or 0))
                item.estado = "reconciliado"
            else:
                item.cantidad_final = None
                item.diferencia = None
                item.impacto_gs = None
                item.estado = "conteo_2"  # Discrepancia
        else:
            item.cantidad_final = qty
            item.diferencia = qty - float(item.cantidad_sistema)
            item.impacto_gs = int(item.diferencia * float(item.costo_unitario or 0))
            item.estado = "conteo_2"

    await db.flush()
    await db.refresh(item)
    return item


async def reconcile_item(
    db: AsyncSession,
    session_id: str,
    item_id: str,
    body: PhysicalSessionItemReconcileBody,
    user_id: uuid.UUID | None = None,
) -> PhysicalInventorySessionItem:
    """Supervisor reconcilia o define la cantidad física final de un ítem."""
    sid = uuid.UUID(session_id) if isinstance(session_id, str) else session_id
    iid = uuid.UUID(item_id) if isinstance(item_id, str) else item_id

    item_res = await db.execute(
        select(PhysicalInventorySessionItem).where(
            PhysicalInventorySessionItem.id == iid,
            PhysicalInventorySessionItem.session_id == sid,
        )
    )
    item = item_res.scalar_one_or_none()
    if not item:
        raise ValueError("Ítem no encontrado en la sesión")

    final_qty = float(body.cantidad_final)
    item.cantidad_final = final_qty
    item.diferencia = final_qty - float(item.cantidad_sistema)
    item.impacto_gs = int(item.diferencia * float(item.costo_unitario or 0))
    item.reconciliado_by = user_id
    item.nota_reconciliacion = body.nota_reconciliacion
    item.estado = "reconciliado"

    await db.flush()
    await db.refresh(item)
    return item


async def close_physical_session(
    db: AsyncSession,
    session_id: str,
    user_id: uuid.UUID | None = None,
    user_nombre: str | None = None,
    ip_address: str | None = None,
) -> dict:
    """Cierra la sesión y genera automáticamente un InventoryAdjustment con las diferencias.
    
    El ajuste generado entra directamente al workflow de doble aprobación.
    Solo items con diferencia != 0 se incluyen en el ajuste.
    """
    sid = uuid.UUID(session_id) if isinstance(session_id, str) else session_id

    session_res = await db.execute(
        select(PhysicalInventorySession).where(PhysicalInventorySession.id == sid)
    )
    session = session_res.scalar_one_or_none()
    if not session:
        raise ValueError("Sesión no encontrada")
    if session.estado not in ("en_conteo", "abierta"):
        raise ValueError(f"La sesión no puede cerrarse (estado: {session.estado})")

    # Verificar que no haya discrepancias activas no resueltas entre conteo 1 y 2
    items_result = await db.execute(
        select(PhysicalInventorySessionItem).where(
            PhysicalInventorySessionItem.session_id == sid
        )
    )
    items = items_result.scalars().all()

    discrepancias = [i for i in items if i.estado == "conteo_2"]
    if discrepancias:
        raise ValueError(
            f"Hay {len(discrepancias)} ítem(s) con discrepancia entre conteo 1 y 2 sin reconciliar. "
            "Reconcílielos antes de cerrar la sesión."
        )

    # Asegurar que cada ítem que fue contado tenga su cantidad_final y diferencia calculada
    for it in items:
        if it.cantidad_final is None:
            if it.cantidad_conteo_2 is not None:
                it.cantidad_final = float(it.cantidad_conteo_2)
            elif it.cantidad_conteo_1 is not None:
                it.cantidad_final = float(it.cantidad_conteo_1)

        if it.cantidad_final is not None:
            it.diferencia = float(it.cantidad_final) - float(it.cantidad_sistema)
            it.impacto_gs = int(it.diferencia * float(it.costo_unitario or 0))
            if it.estado == "pendiente":
                it.estado = "reconciliado"

    # Calcular totales sobre todos los ítems con diferencia
    items_con_diff = [i for i in items if i.diferencia is not None and abs(float(i.diferencia)) > 0.001]
    diferencia_total_unidades = sum(float(i.diferencia or 0) for i in items_con_diff)
    diferencia_total_gs = sum(float(i.impacto_gs or 0) for i in items_con_diff)

    session.estado = "cerrada"
    session.items_con_diferencia = len(items_con_diff)
    session.diferencia_total_unidades = diferencia_total_unidades
    session.diferencia_total_gs = diferencia_total_gs
    session.cerrado_por = user_id
    session.cerrado_por_nombre = user_nombre
    session.fecha_cierre = datetime.now(timezone.utc)

    adjustment = None
    if items_con_diff:
        # Desglose financiero claro de sobrantes (ganancia) vs faltantes (pérdida)
        sobrantes_gs = sum(float(i.impacto_gs or 0) for i in items_con_diff if float(i.impacto_gs or 0) > 0)
        faltantes_gs = abs(sum(float(i.impacto_gs or 0) for i in items_con_diff if float(i.impacto_gs or 0) < 0))

        # Crear ajuste automáticamente para las diferencias
        adj_code = f"ADJ-TF-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M')}-{uuid.uuid4().hex[:4].upper()}"
        motivo_info = MOTIVOS_AJUSTE["conteo_fisico"]

        adjustment = InventoryAdjustment(
            company_id=session.company_id,
            warehouse_id=session.warehouse_id,
            codigo=adj_code,
            motivo_codigo="conteo_fisico",
            motivo_label=motivo_info["label"],
            motivo_detalle=(
                f"Toma física {session.codigo} ({session.tipo}). "
                f"{len(items_con_diff)} productos con diferencia. "
                f"Sobrantes (+): Gs. {int(sobrantes_gs):,} | "
                f"Faltantes (-): Gs. -{int(faltantes_gs):,} | "
                f"Impacto Neto: Gs. {int(diferencia_total_gs):,}"
            ),
            motivo=motivo_info["label"],
            riesgo=motivo_info["riesgo"],
            estado="pendiente_gerencia",
            impacto_financiero_gs=int(diferencia_total_gs),
            user_id=user_id,
            physical_session_id=session.id,
        )
        db.add(adjustment)
        await db.flush()

        for item in items_con_diff:
            adj_item = InventoryAdjustmentItem(
                adjustment_id=adjustment.id,
                product_id=item.product_id,
                product_nombre=item.product_nombre,
                product_sku=item.product_sku,
                cantidad_sistema=float(item.cantidad_sistema),
                cantidad_fisica=float(item.cantidad_final or item.cantidad_conteo_1 or 0),
                diferencia=float(item.diferencia or 0),
                costo_unitario=item.costo_unitario,
                impacto_gs=int(item.impacto_gs or 0),
            )
            db.add(adj_item)

        await db.flush()

        # Audit log del ajuste generado automáticamente
        await _write_audit_log(
            db,
            adjustment_id=adjustment.id,
            accion="creado",
            user_id=user_id or uuid.UUID(int=0),
            user_nombre=user_nombre,
            rol_firmante="sistema",
            comentario=(
                f"Ajuste generado automáticamente al cerrar toma física {session.codigo}. "
                f"{len(items_con_diff)} productos afectados."
            ),
            ip_address=ip_address,
            metadata_extra={"origen": "toma_fisica", "session_id": str(session.id)},
        )

        session.adjustment_id = adjustment.id
        await db.flush()

    await db.refresh(session)
    return {
        "session": session,
        "adjustment_id": str(adjustment.id) if adjustment else None,
        "items_con_diferencia": len(items_con_diff),
        "diferencia_total_gs": diferencia_total_gs,
    }


async def delete_physical_session(
    db: AsyncSession,
    session_id: str,
    user_id: uuid.UUID | None = None,
) -> bool:
    """Elimina una sesión de toma física y sus ítems siempre que no esté cerrada ni tenga ajuste generado."""
    sid = uuid.UUID(session_id) if isinstance(session_id, str) else session_id

    session_res = await db.execute(
        select(PhysicalInventorySession).where(PhysicalInventorySession.id == sid)
    )
    session = session_res.scalar_one_or_none()
    if not session:
        raise ValueError("Sesión no encontrada")
    if session.estado == "cerrada" or session.adjustment_id:
        raise ValueError("No se puede eliminar una sesión de conteo que ya fue cerrada con ajuste de stock generado.")

    # Eliminar ítems de la sesión
    await db.execute(
        delete(PhysicalInventorySessionItem).where(PhysicalInventorySessionItem.session_id == sid)
    )
    # Eliminar la cabecera de la sesión
    await db.execute(
        delete(PhysicalInventorySession).where(PhysicalInventorySession.id == sid)
    )
    await db.flush()
    return True


# ---------------------------------------------------------------------------
# Lotes y Registro de Vencimientos en Góndola
# ---------------------------------------------------------------------------

async def list_product_lots(db: AsyncSession, company_id: str | uuid.UUID, product_id: str | uuid.UUID) -> list[dict]:
    comp_id = uuid.UUID(str(company_id))
    p_id = uuid.UUID(str(product_id))

    query_str = """
        SELECT 
            sl.id,
            sl.referencia,
            sl.warehouse_id,
            COALESCE(w.nombre, 'Salón Góndola') as warehouse_nombre,
            sl.product_id,
            COALESCE(p.nombre, '') as product_nombre,
            COALESCE(p.codigo_barra, p.sku, '') as product_codigo,
            sl.cantidad,
            sl.cantidad_disponible,
            sl.costo_unitario,
            sl.fecha_ingreso,
            sl.fecha_vencimiento,
            CASE 
                WHEN sl.fecha_vencimiento IS NULL THEN 9999
                ELSE EXTRACT(DAY FROM sl.fecha_vencimiento - NOW())::int
            END as dias_restantes,
            CASE 
                WHEN sl.fecha_vencimiento IS NULL THEN 'sin_vencimiento'
                WHEN sl.fecha_vencimiento < NOW() THEN 'vencido'
                WHEN sl.fecha_vencimiento <= NOW() + INTERVAL '7 days' THEN 'critico_7d'
                WHEN sl.fecha_vencimiento <= NOW() + INTERVAL '30 days' THEN 'alerta_30d'
                ELSE 'vigente'
            END as estado_vencimiento
        FROM stock_lots sl
        LEFT JOIN warehouses w ON sl.warehouse_id = w.id
        LEFT JOIN products p ON sl.product_id = p.id
        WHERE sl.company_id = :comp_id AND sl.product_id = :p_id
        ORDER BY 
            CASE 
                WHEN sl.fecha_vencimiento IS NULL THEN 2 
                ELSE 1 
            END,
            sl.fecha_vencimiento ASC,
            sl.created_at DESC
    """
    res = await db.execute(text(query_str), {"comp_id": comp_id, "p_id": p_id})
    lots = []
    for r in res.fetchall():
        lots.append({
            "id": str(r.id),
            "referencia": r.referencia or "GÓNDOLA",
            "warehouse_id": str(r.warehouse_id),
            "warehouse_nombre": r.warehouse_nombre,
            "product_id": str(r.product_id),
            "product_nombre": r.product_nombre,
            "product_codigo": r.product_codigo,
            "cantidad": int(r.cantidad or 0),
            "cantidad_disponible": int(r.cantidad_disponible or 0),
            "costo_unitario": float(r.costo_unitario or 0),
            "fecha_ingreso": r.fecha_ingreso.isoformat() if r.fecha_ingreso else None,
            "fecha_vencimiento": r.fecha_vencimiento.isoformat() if r.fecha_vencimiento else None,
            "dias_restantes": int(r.dias_restantes),
            "estado_vencimiento": r.estado_vencimiento,
        })
    return lots


async def create_product_lot(
    db: AsyncSession,
    company_id: str | uuid.UUID,
    product_id: str | uuid.UUID,
    data: dict,
    user_id: uuid.UUID | None = None,
) -> dict:
    comp_id = uuid.UUID(str(company_id))
    p_id = uuid.UUID(str(product_id))

    # 1. Validar producto existente
    p_res = await db.execute(select(Product).where(Product.id == p_id, Product.company_id == comp_id))
    product = p_res.scalar_one_or_none()
    if not product:
        raise ValueError("Producto no encontrado")

    # 2. Determinar Warehouse (Góndola por defecto)
    wh_id = data.get("warehouse_id")
    wh_nombre = "Salón Góndola"
    if wh_id:
        wh_uuid = uuid.UUID(str(wh_id))
        w_res = await db.execute(text("SELECT nombre FROM warehouses WHERE id = :wh_id"), {"wh_id": wh_uuid})
        w_row = w_res.fetchone()
        if w_row:
            wh_nombre = w_row.nombre
    else:
        # Buscar salón góndola o depósito principal
        w_res = await db.execute(
            text("""
                SELECT id, nombre FROM warehouses 
                WHERE company_id = :comp_id AND activo = true 
                ORDER BY CASE WHEN tipo = 'salon' OR codigo = 'SALON' THEN 1 ELSE 2 END, created_at ASC
                LIMIT 1
            """),
            {"comp_id": comp_id}
        )
        w_row = w_res.fetchone()
        if w_row:
            wh_uuid = w_row.id
            wh_nombre = w_row.nombre
        else:
            wh_uuid = uuid.UUID("6488ff79-a027-4f83-9f5d-8892812543e8")

    # 3. Parsear fecha de vencimiento
    fecha_venc_raw = data.get("fecha_vencimiento")
    fecha_venc_dt = None
    if fecha_venc_raw:
        if isinstance(fecha_venc_raw, str):
            try:
                if len(fecha_venc_raw) == 10:
                    fecha_venc_dt = datetime.strptime(fecha_venc_raw, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                else:
                    fecha_venc_dt = datetime.fromisoformat(fecha_venc_raw.replace("Z", "+00:00"))
            except Exception:
                fecha_venc_dt = datetime.now(timezone.utc)
        elif isinstance(fecha_venc_raw, datetime):
            fecha_venc_dt = fecha_venc_raw

    # 4. Parámetros de cantidad y costos
    cantidad = int(data.get("cantidad", 1))
    if cantidad < 0:
        cantidad = 0

    costo_unitario = float(product.costo_promedio or product.ultimo_costo or 0)
    costo_total = costo_unitario * cantidad

    referencia = (data.get("referencia") or "").strip()
    if not referencia:
        referencia = f"GÓNDOLA-{datetime.now().strftime('%d%m%y')}"

    # 5. Asegurar banderas en producto
    if not product.tiene_vencimiento or not product.tiene_lotes:
        product.tiene_vencimiento = True
        product.tiene_lotes = True

    # 6. Insertar en stock_lots (ADITIVO: nuevo registro)
    new_lot = StockLot(
        id=uuid.uuid4(),
        company_id=comp_id,
        warehouse_id=wh_uuid,
        product_id=p_id,
        variant_id=None,
        cantidad=cantidad,
        cantidad_disponible=cantidad,
        costo_unitario=costo_unitario,
        costo_total=costo_total,
        referencia=referencia,
        fecha_ingreso=func.now(),
        fecha_vencimiento=fecha_venc_dt,
    )
    db.add(new_lot)
    await db.flush()
    await db.refresh(new_lot)

    # 7. Retornar con formato completo
    dias_restantes = 9999
    estado_venc = "sin_vencimiento"
    if fecha_venc_dt:
        now_utc = datetime.now(timezone.utc)
        dias_restantes = (fecha_venc_dt.date() - now_utc.date()).days
        if dias_restantes < 0:
            estado_venc = "vencido"
        elif dias_restantes <= 7:
            estado_venc = "critico_7d"
        elif dias_restantes <= 30:
            estado_venc = "alerta_30d"
        else:
            estado_venc = "vigente"

    return {
        "id": str(new_lot.id),
        "referencia": new_lot.referencia,
        "warehouse_id": str(new_lot.warehouse_id),
        "warehouse_nombre": wh_nombre,
        "product_id": str(new_lot.product_id),
        "product_nombre": product.nombre,
        "product_codigo": product.codigo_barra or product.sku,
        "cantidad": int(new_lot.cantidad),
        "cantidad_disponible": int(new_lot.cantidad_disponible),
        "costo_unitario": float(new_lot.costo_unitario),
        "fecha_ingreso": new_lot.fecha_ingreso.isoformat() if new_lot.fecha_ingreso else None,
        "fecha_vencimiento": new_lot.fecha_vencimiento.isoformat() if new_lot.fecha_vencimiento else None,
        "dias_restantes": dias_restantes,
        "estado_vencimiento": estado_venc,
    }

