"""Distribuidora — Business logic for import, supplier/customer agreements, routes, credit, approvals, margins."""

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import case, select, func, and_, or_, cast, update, text, Date
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException

from api.src.distribuidora import models as m
from api.src.config import settings

# Constants for map layers — Depósito Casa Gonzalito S.R.L. (Pedro Juan Caballero, Amambay)
_DEPOT_LAT = -22.570189
_DEPOT_LNG = -55.735402
_ROUTE_COLORS = [
    "#ef4444", "#f97316", "#eab308", "#22c55e", "#14b8a6",
    "#3b82f6", "#8b5cf6", "#ec4899", "#64748b", "#0ea5e9",
]


# ═══════════════════════════════════════════════════════════════
# 0. ACUERDOS CON PROVEEDORES
# ═══════════════════════════════════════════════════════════════

async def list_supplier_agreements(db: AsyncSession, company_id: str, supplier_id: str | None = None):
    q = select(m.SupplierAgreement).where(m.SupplierAgreement.company_id == UUID(company_id))
    if supplier_id:
        q = q.where(m.SupplierAgreement.supplier_id == UUID(supplier_id))
    q = q.order_by(m.SupplierAgreement.created_at.desc()).limit(100)
    r = await db.execute(q)
    return r.scalars().all()


async def create_supplier_agreement(db: AsyncSession, company_id: str, data: dict):
    obj = m.SupplierAgreement(company_id=UUID(company_id), **data)
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj


async def get_supplier_agreement(db: AsyncSession, agreement_id: str):
    r = await db.execute(select(m.SupplierAgreement).where(m.SupplierAgreement.id == UUID(agreement_id)))
    return r.scalar_one_or_none()


async def update_supplier_agreement(db: AsyncSession, agreement_id: str, data: dict):
    obj = await get_supplier_agreement(db, agreement_id)
    if not obj:
        raise HTTPException(404, "Acuerdo con proveedor no encontrado")
    for k, v in data.items():
        if v is not None:
            setattr(obj, k, v)
    obj.updated_at = func.now()
    await db.commit()
    await db.refresh(obj)
    return obj


async def add_supplier_agreement_item(db: AsyncSession, agreement_id: str, data: dict):
    obj = m.SupplierAgreementItem(agreement_id=UUID(agreement_id), **data)
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj


async def list_agreement_items(db: AsyncSession, agreement_id: str):
    r = await db.execute(
        select(m.SupplierAgreementItem).where(m.SupplierAgreementItem.agreement_id == UUID(agreement_id))
    )
    return r.scalars().all()


# ═══════════════════════════════════════════════════════════════
# 0b. APROBACIÓN DE ÓRDENES DE COMPRA
# ═══════════════════════════════════════════════════════════════

async def get_po_approval_config(db: AsyncSession, company_id: str):
    r = await db.execute(select(m.POApprovalConfig).where(m.POApprovalConfig.company_id == UUID(company_id)))
    return r.scalar_one_or_none()


async def upsert_po_approval_config(db: AsyncSession, company_id: str, data: dict):
    existing = await get_po_approval_config(db, company_id)
    if existing:
        for k, v in data.items():
            if v is not None:
                setattr(existing, k, v)
        existing.updated_at = func.now()
        obj = existing
    else:
        obj = m.POApprovalConfig(company_id=UUID(company_id), **data)
        db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj


async def get_po_approvals(db: AsyncSession, purchase_order_id: str):
    r = await db.execute(
        select(m.POApproval).where(m.POApproval.purchase_order_id == UUID(purchase_order_id))
        .order_by(m.POApproval.nivel)
    )
    return r.scalars().all()


async def approve_purchase_order(db: AsyncSession, purchase_order_id: str, data: dict):
    """Approve or reject a purchase order. Auto-creates approval record."""
    from api.src.purchases.models import PurchaseOrder, PurchaseOrderHistory

    po_id = UUID(purchase_order_id)
    r = await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == po_id))
    po = r.scalar_one_or_none()
    if not po:
        raise HTTPException(404, "Orden de compra no encontrada")

    cfg = await get_po_approval_config(db, str(po.company_id))

    # Auto-create approval record
    aprobador_id = UUID(data["aprobador_id"])
    action = data.get("action", "approve")

    nivel = 1
    if cfg and po.total and cfg.monto_maximo_nivel1 and po.total > cfg.monto_maximo_nivel1:
        nivel = 2

    # Check if already approved at this level
    r = await db.execute(
        select(m.POApproval).where(
            m.POApproval.purchase_order_id == po_id,
            m.POApproval.nivel == nivel,
        )
    )
    existing = r.scalar_one_or_none()
    if existing and existing.estado != "pendiente":
        raise HTTPException(400, f"Este nivel ya fue {existing.estado}")

    if action == "approve":
        aprobacion = existing or m.POApproval(
            purchase_order_id=po_id,
            company_id=po.company_id,
            nivel=nivel,
            aprobador_id=aprobador_id,
        )
        aprobacion.estado = "aprobado"
        aprobacion.fecha_decision = func.now()
        aprobacion.comentarios = data.get("comentarios")
        db.add(aprobacion)

        # Check if all levels are approved
        if cfg and cfg.niveles_aprobacion > nivel:
            po.estado = "en_aprobacion"
        else:
            po.estado = "aprobado"
            po.aprobado_por = aprobador_id
            po.fecha_aprobacion = func.now()
    else:
        aprobacion = existing or m.POApproval(
            purchase_order_id=po_id,
            company_id=po.company_id,
            nivel=nivel,
            aprobador_id=aprobador_id,
        )
        aprobacion.estado = "rechazado"
        aprobacion.fecha_decision = func.now()
        aprobacion.motivo_rechazo = data.get("motivo_rechazo")
        db.add(aprobacion)
        po.estado = "rechazado"
        po.rechazado_motivo = data.get("motivo_rechazo")

    # Record history
    old_estado = f"nivel_{nivel}_{action}"
    history = PurchaseOrderHistory(
        purchase_order_id=po_id,
        estado_anterior=old_estado,
        estado_nuevo=po.estado,
        cambiado_por=aprobador_id,
        observaciones=data.get("comentarios", ""),
    )
    db.add(history)

    await db.commit()
    await db.refresh(aprobacion)
    return aprobacion


# ═══════════════════════════════════════════════════════════════
# 1. IMPORTACIÓN
# ═══════════════════════════════════════════════════════════════

async def list_containers(db: AsyncSession, company_id: str, estado: str | None = None):
    q = select(m.ImportContainer).where(m.ImportContainer.company_id == UUID(company_id))
    if estado:
        q = q.where(m.ImportContainer.estado == estado)
    q = q.order_by(m.ImportContainer.created_at.desc()).limit(100)
    result = await db.execute(q)
    return result.scalars().all()


async def get_container(db: AsyncSession, container_id: str):
    result = await db.execute(select(m.ImportContainer).where(m.ImportContainer.id == UUID(container_id)))
    return result.scalar_one_or_none()


async def create_container(db: AsyncSession, company_id: str, data: dict):
    po_id = data.pop("purchase_order_id", None)
    obj = m.ImportContainer(
        company_id=UUID(company_id),
        purchase_order_id=UUID(po_id) if po_id else None,
        **data,
    )
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj


async def update_container(db: AsyncSession, container_id: str, data: dict):
    obj = await get_container(db, container_id)
    if not obj:
        raise HTTPException(404, "Contenedor no encontrado")
    for key, val in data.items():
        if val is not None:
            setattr(obj, key, val)
    obj.updated_at = func.now()
    await db.commit()
    await db.refresh(obj)
    return obj


async def calculate_landed_costs(db: AsyncSession, container_id: str):
    """Distribute container-level costs to items proportionally by FOB value, then update product costs."""
    from api.src.products.models import Product

    container = await get_container(db, container_id)
    if not container:
        raise HTTPException(404, "Contenedor no encontrado")

    result = await db.execute(
        select(m.ImportItem).where(m.ImportItem.container_id == UUID(container_id))
    )
    items = result.scalars().all()
    if not items:
        raise HTTPException(400, "El contenedor no tiene items")

    total_fob = sum(i.precio_unitario_fob * i.cantidad for i in items)
    if total_fob == 0:
        raise HTTPException(400, "Valor FOB total es 0, no se pueden distribuir costos")

    flete = container.flete_total or Decimal("0")
    seguro = container.seguro_total or Decimal("0")
    arancel = container.arancel_total or Decimal("0")
    desaduanamiento = container.desaduanamiento_total or Decimal("0")
    almacenaje = container.almacenaje_total or Decimal("0")
    transporte_local = container.transporte_local_total or Decimal("0")
    otros = container.otros_costos_total or Decimal("0")

    updated_products = []
    for item in items:
        item_fob = item.precio_unitario_fob * item.cantidad
        ratio = item_fob / total_fob

        item.costo_unitario_flete = (flete * ratio) / item.cantidad
        item.costo_unitario_seguro = (seguro * ratio) / item.cantidad
        item.costo_unitario_arancel = (arancel * ratio) / item.cantidad
        item.costo_unitario_desaduanamiento = (desaduanamiento * ratio) / item.cantidad
        item.costo_unitario_almacenaje = (almacenaje * ratio) / item.cantidad
        item.costo_unitario_transporte_local = (transporte_local * ratio) / item.cantidad
        item.costo_unitario_otros = (otros * ratio) / item.cantidad

        total_por_unidad = (
            item.precio_unitario_fob * container.tipo_cambio +
            item.costo_unitario_flete * container.tipo_cambio +
            item.costo_unitario_seguro * container.tipo_cambio +
            item.costo_unitario_arancel +
            item.costo_unitario_desaduanamiento +
            item.costo_unitario_almacenaje +
            item.costo_unitario_transporte_local +
            item.costo_unitario_otros
        )
        item.costo_unitario_landed = total_por_unidad

        # Update product cost
        r = await db.execute(select(Product).where(Product.id == item.product_id))
        product = r.scalar_one_or_none()
        if product:
            product.ultimo_costo = total_por_unidad
            product.costo_landed = total_por_unidad
            # Recalculate weighted average
            if product.costo_promedio and product.costo_promedio > 0:
                product.costo_promedio = (product.costo_promedio + total_por_unidad) / Decimal("2")
            else:
                product.costo_promedio = total_por_unidad
            updated_products.append(str(product.id))

    container.costo_landed_total = sum(
        i.costo_unitario_landed * i.cantidad for i in items
    )
    container.valor_fob_total = total_fob

    await db.commit()
    return {"items": len(items), "productos_actualizados": updated_products}


async def add_item_to_container(db: AsyncSession, container_id: str, data: dict):
    po_item_id = data.pop("purchase_order_item_id", None)
    obj = m.ImportItem(
        container_id=UUID(container_id),
        purchase_order_item_id=UUID(po_item_id) if po_item_id else None,
        **data,
    )
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj


async def delete_container_item(db: AsyncSession, item_id: str):
    result = await db.execute(select(m.ImportItem).where(m.ImportItem.id == UUID(item_id)))
    obj = result.scalar_one_or_none()
    if not obj:
        raise HTTPException(404, "Item no encontrado")
    await db.delete(obj)
    await db.commit()
    return True


async def reconcile_container_po(db: AsyncSession, container_id: str, purchase_order_id: str):
    """Reconcile container items with purchase order items. Report differences."""
    from api.src.purchases.models import PurchaseOrderItem

    container = await get_container(db, container_id)
    if not container:
        raise HTTPException(404, "Contenedor no encontrado")

    r = await db.execute(
        select(m.ImportItem).where(m.ImportItem.container_id == UUID(container_id))
    )
    container_items = r.scalars().all()
    if not container_items:
        raise HTTPException(400, "El contenedor no tiene items")

    r = await db.execute(
        select(PurchaseOrderItem).where(PurchaseOrderItem.purchase_order_id == UUID(purchase_order_id))
    )
    po_items = r.scalars().all()
    if not po_items:
        raise HTTPException(400, "La orden de compra no tiene items")

    diferencias = []
    reconciliados = 0

    for ci in container_items:
        # Auto-match by product_id
        matching_po = [pi for pi in po_items if pi.product_id == ci.product_id]
        if matching_po:
            po_item = matching_po[0]
            ci.purchase_order_item_id = po_item.id
            reconciliados += 1

            diff_qty = float(ci.cantidad) - float(po_item.cantidad)
            diff_price = float(ci.precio_unitario_fob) - float(po_item.precio_unitario or 0)
            if abs(diff_qty) > 0.001 or abs(diff_price) > 0.01:
                diferencias.append({
                    "product_id": str(ci.product_id),
                    "po_cantidad": float(po_item.cantidad),
                    "container_cantidad": float(ci.cantidad),
                    "po_precio": float(po_item.precio_unitario or 0),
                    "container_precio": float(ci.precio_unitario_fob),
                    "diferencia_cantidad": diff_qty,
                    "diferencia_precio": diff_price,
                })

    container.purchase_order_id = UUID(purchase_order_id)
    await db.commit()

    return {
        "container_id": container_id,
        "purchase_order_id": purchase_order_id,
        "items_reconciled": reconciliados,
        "diferencias": diferencias,
    }


# ═══════════════════════════════════════════════════════════════
# 2. ACUERDOS CON CLIENTES
# ═══════════════════════════════════════════════════════════════

async def list_customer_agreements(db: AsyncSession, company_id: str, customer_id: str | None = None, estado: str | None = None):
    q = select(m.CustomerAgreement).where(m.CustomerAgreement.company_id == UUID(company_id))
    if customer_id:
        q = q.where(m.CustomerAgreement.customer_id == UUID(customer_id))
    if estado:
        q = q.where(m.CustomerAgreement.estado == estado)
    q = q.order_by(m.CustomerAgreement.created_at.desc()).limit(100)
    result = await db.execute(q)
    return result.scalars().all()


async def create_customer_agreement(db: AsyncSession, company_id: str, data: dict):
    obj = m.CustomerAgreement(company_id=UUID(company_id), **data)
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj


async def update_customer_agreement(db: AsyncSession, agreement_id: str, data: dict):
    result = await db.execute(select(m.CustomerAgreement).where(m.CustomerAgreement.id == UUID(agreement_id)))
    obj = result.scalar_one_or_none()
    if not obj:
        raise HTTPException(404, "Acuerdo no encontrado")
    for key, val in data.items():
        if val is not None:
            setattr(obj, key, val)
    obj.updated_at = func.now()
    await db.commit()
    await db.refresh(obj)
    return obj


async def get_customer_agreement(db: AsyncSession, agreement_id: str):
    result = await db.execute(select(m.CustomerAgreement).where(m.CustomerAgreement.id == UUID(agreement_id)))
    return result.scalar_one_or_none()


# ═══════════════════════════════════════════════════════════════
# 3. RUTEO DE VENTA
# ═══════════════════════════════════════════════════════════════

async def list_routes(db: AsyncSession, company_id: str, user_id: str | None = None):
    q = select(m.SalesRoute).where(m.SalesRoute.company_id == UUID(company_id))
    if user_id:
        q = q.where(m.SalesRoute.user_id == UUID(user_id))
    rutas = (await db.execute(q.order_by(m.SalesRoute.nombre).limit(1000))).scalars().all()
    vend = {k: v.nombre for k, v in (await _vendedores(db, company_id)).items()}
    divs = {d.codigo: d.nombre for d in await _divisiones(db, company_id)}
    clientes = dict((await db.execute(select(m.RouteCustomer.route_id, func.count()).group_by(m.RouteCustomer.route_id))).all())
    return [{**{c.name: getattr(r, c.name) for c in m.SalesRoute.__table__.columns}, "vendedor": vend.get(r.funcionario_codigo),
             "division": divs.get(r.division_id), "clientes": clientes.get(r.id, 0)} for r in rutas]


async def _vendedores(db: AsyncSession, company_id) -> dict:
    """{código: vendedor}. Mostrador y otros dueños de rutas no son vendedores del sistema: salen del padrón del personal."""
    return {v.codigo: v for v in (await db.execute(text("""
        SELECT r.funcionario_codigo AS codigo, r.nombre, r.user_id, r.activo FROM sales_reps r
         WHERE r.company_id = :c AND r.funcionario_codigo IS NOT NULL
        UNION ALL
        SELECT e.codigo, e.nombre, NULL, true FROM employees e
         WHERE e.company_id = :c AND e.codigo IN (SELECT funcionario_codigo FROM sales_routes WHERE company_id = :c)
           AND NOT EXISTS (SELECT 1 FROM sales_reps r WHERE r.company_id = e.company_id AND r.funcionario_codigo = e.codigo)
        ORDER BY 2"""), {"c": str(company_id)})).all()}


async def _divisiones(db: AsyncSession, company_id):
    return (await db.execute(select(m.SalesDivision).where(m.SalesDivision.company_id == UUID(str(company_id)))
                             .order_by(m.SalesDivision.nombre))).scalars().all()


async def route_options(db: AsyncSession, company_id: str):
    return {"vendedores": [{"codigo": v.codigo, "nombre": v.nombre} for v in (await _vendedores(db, company_id)).values() if v.activo],
            "divisiones": [{"codigo": d.codigo, "nombre": d.nombre} for d in await _divisiones(db, company_id)]}


async def _datos_ruta(db: AsyncSession, company_id, data: dict, route_id: UUID | None = None) -> dict:
    """Las reglas del alta de rutas del legacy: con división y sin repetir el número."""
    rep = (await _vendedores(db, company_id)).get(data["funcionario_codigo"])
    if not rep:
        raise HTTPException(400, "Elegí el vendedor de la ruta")
    if data["division_id"] not in {d.codigo for d in await _divisiones(db, company_id)}:
        raise HTTPException(400, "Falta asignar la división")
    if any(d not in range(7) for d in data["dias_semana"]):
        raise HTTPException(400, "Día de la semana no válido")
    q = select(m.SalesRoute.id).where(m.SalesRoute.company_id == UUID(str(company_id)),
                                      or_(m.SalesRoute.codigo == data["codigo"], m.SalesRoute.codigo_legacy == data["codigo"]))
    if route_id:
        q = q.where(m.SalesRoute.id != route_id)
    if (await db.execute(q.limit(1))).scalar_one_or_none():
        raise HTTPException(409, f"Ya figura la ruta {data['codigo']}: elegí otro número")
    return {**data, "user_id": rep.user_id}


async def create_route(db: AsyncSession, company_id: str, data: dict):
    obj = m.SalesRoute(company_id=UUID(company_id), **await _datos_ruta(db, company_id, data))
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj


async def _ruta(db: AsyncSession, route_id) -> m.SalesRoute:
    obj = await db.get(m.SalesRoute, UUID(str(route_id)))
    if not obj:
        raise HTTPException(404, "Ruta no encontrada")
    return obj


async def update_route(db: AsyncSession, route_id, data: dict):
    obj = await _ruta(db, route_id)
    for k, v in (await _datos_ruta(db, obj.company_id, data, obj.id)).items():
        setattr(obj, k, v)
    await db.commit()
    await db.refresh(obj)
    return obj


async def delete_route(db: AsyncSession, route_id):
    obj = await _ruta(db, route_id)
    for modelo, motivo in ((m.RouteCustomer, "contiene clientes"), (m.RouteVisit, "tiene visitas registradas")):
        if (await db.execute(select(modelo.id).where(modelo.route_id == obj.id).limit(1))).scalar_one_or_none():
            raise HTTPException(409, f"No se puede eliminar una ruta que {motivo}")
    await db.delete(obj)
    await db.commit()


async def get_route(db: AsyncSession, route_id: str):
    result = await db.execute(select(m.SalesRoute).where(m.SalesRoute.id == UUID(route_id)))
    return result.scalar_one_or_none()


async def list_route_customers(db: AsyncSession, route_id: str):
    from api.src.customers.models import Customer
    q = (
        select(m.RouteCustomer, Customer)
        .outerjoin(Customer, Customer.id == m.RouteCustomer.customer_id)
        .where(m.RouteCustomer.route_id == UUID(route_id))
        .order_by(m.RouteCustomer.orden_visita)
    )
    result = await db.execute(q)
    items = []
    for rc, c in result.all():
        has_gps = bool(c and c.latitud and c.longitud and (float(c.latitud) != 0 or float(c.longitud) != 0))
        items.append({
            "id": str(rc.id),
            "route_id": str(rc.route_id),
            "customer_id": str(rc.customer_id),
            "orden_visita": rc.orden_visita,
            "dia_semana": rc.dia_semana,
            "created_at": rc.created_at.isoformat() if rc.created_at else None,
            "customer_codigo": c.codigo_legacy if c else None,
            "customer_nombre": (c.razon_social or c.nombre) if c else "Cliente desconocido",
            "customer_direccion": (c.direccion or "") if c else "",
            "latitud": float(c.latitud) if c and c.latitud is not None else None,
            "longitud": float(c.longitud) if c and c.longitud is not None else None,
            "tiene_gps": has_gps,
        })
    return items


async def add_route_customer(db: AsyncSession, route_id: str, data: dict):
    """Las reglas de RUTA.exe, en su orden: no repetir el cliente, que tenga ubicación (salvo rutas de mostrador) y que no
    esté en otra ruta de la misma división: si es del mismo vendedor se confirma, si es de otro no se puede."""
    from api.src.customers.models import Customer
    confirmar = data.pop("confirmar", False)
    ruta = await _ruta(db, route_id)
    cliente = await db.get(Customer, data["customer_id"])
    if not cliente or cliente.company_id != ruta.company_id:
        raise HTTPException(404, "Cliente no encontrado")
    otras = (await db.execute(
        select(m.SalesRoute).join(m.RouteCustomer, m.RouteCustomer.route_id == m.SalesRoute.id)
        .where(m.SalesRoute.company_id == ruta.company_id, m.RouteCustomer.customer_id == cliente.id))).scalars().all()
    if any(o.id == ruta.id for o in otras):
        raise HTTPException(409, "El cliente ya figura en esta ruta")
    vend = {k: v.nombre for k, v in (await _vendedores(db, ruta.company_id)).items()}
    if not (cliente.latitud and cliente.longitud) and "MOSTRAD" not in (vend.get(ruta.funcionario_codigo) or "").upper():
        raise HTTPException(400, "El cliente no tiene ubicación: cargala en su ficha antes de agregarlo a la ruta")
    if ruta.division_id is not None:
        misma = [o for o in otras if o.division_id == ruta.division_id]
        ajena = next((o for o in misma if o.funcionario_codigo != ruta.funcionario_codigo), None)
        if ajena:
            raise HTTPException(409, f"El cliente ya figura en la ruta {ajena.nombre}, de la misma división, "
                                     f"del vendedor {vend.get(ajena.funcionario_codigo) or ajena.funcionario_codigo}")
        if misma and not confirmar:
            return {"confirmar": f"El cliente ya figura en la ruta {misma[0].nombre}, de la misma división y vendedor. ¿Agregarlo también a esta?"}
    obj = m.RouteCustomer(route_id=ruta.id, **data)
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj


async def remove_route_customer(db: AsyncSession, rc_id: str):
    result = await db.execute(select(m.RouteCustomer).where(m.RouteCustomer.id == UUID(rc_id)))
    obj = result.scalar_one_or_none()
    if not obj:
        raise HTTPException(404, "Cliente de ruta no encontrado")
    await db.execute(update(m.RouteVisit).where(m.RouteVisit.route_customer_id == obj.id).values(route_customer_id=None))
    await db.delete(obj)
    await db.commit()
    return True


async def optimize_route(db: AsyncSession, route_id: str, depot_lat: float = _DEPOT_LAT, depot_lng: float = _DEPOT_LNG):
    """Optimiza el orden de visita de una ruta de venta usando Google Routes API (TSP).
    Reordena los clientes en la base de datos y envía notificación push FCM al preventista.
    """
    import os
    import httpx
    from api.src.customers.models import Customer
    from api.src.sales_targets.models import SalesRep
    from api.src.inteliforce import notifications

    route = await db.scalar(select(m.SalesRoute).where(m.SalesRoute.id == UUID(route_id)))
    if not route:
        raise HTTPException(404, "Ruta no encontrada")

    q = (
        select(m.RouteCustomer, Customer)
        .outerjoin(Customer, Customer.id == m.RouteCustomer.customer_id)
        .where(m.RouteCustomer.route_id == UUID(route_id))
        .order_by(m.RouteCustomer.orden_visita)
    )
    rows = (await db.execute(q)).all()
    if not rows:
        raise HTTPException(400, "La ruta no tiene clientes asignados")

    gps_items = []
    no_gps_items = []
    for rc, c in rows:
        lat = float(c.latitud) if c and c.latitud is not None else None
        lng = float(c.longitud) if c and c.longitud is not None else None
        has_gps = bool(lat and lng and (lat != 0 or lng != 0))
        if has_gps:
            gps_items.append((rc, c, lat, lng))
        else:
            no_gps_items.append((rc, c))

    if len(gps_items) < 2:
        raise HTTPException(
            400,
            f"Se requieren al menos 2 clientes con ubicación GPS para calcular el recorrido óptimo. Actualmente solo hay {len(gps_items)} con GPS."
        )

    api_key = settings.google_maps_api_key
    url = "https://routes.googleapis.com/directions/v2:computeRoutes"
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": "routes.duration,routes.distanceMeters,routes.optimizedIntermediateWaypointIndex",
    }

    body = {
        "origin": {"location": {"latLng": {"latitude": depot_lat, "longitude": depot_lng}}},
        "destination": {"location": {"latLng": {"latitude": depot_lat, "longitude": depot_lng}}},
        "intermediates": [{"location": {"latLng": {"latitude": item[2], "longitude": item[3]}}} for item in gps_items],
        "travelMode": "DRIVE",
        "optimizeWaypointOrder": True,
    }

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(url, headers=headers, json=body)
        if resp.status_code != 200:
            raise HTTPException(502, f"Error de Google Routes API: {resp.status_code} - {resp.text[:200]}")
        data = resp.json()

    routes_data = data.get("routes", [])
    if not routes_data:
        raise HTTPException(502, "Google Routes no retornó ninguna ruta calculada")

    route_calc = routes_data[0]
    distance_meters = route_calc.get("distanceMeters", 0)
    duration_str = str(route_calc.get("duration", "0s")).replace("s", "")
    duration_seconds = int(duration_str) if duration_str.isdigit() else 0
    distance_km = round(distance_meters / 1000.0, 1)
    duration_min = round(duration_seconds / 60)

    order_indices = route_calc.get("optimizedIntermediateWaypointIndex", list(range(len(gps_items))))
    reordered_gps = [gps_items[idx] for idx in order_indices]

    current_order = 1
    for rc, c, lat, lng in reordered_gps:
        rc.orden_visita = current_order
        current_order += 1

    for rc, c in no_gps_items:
        rc.orden_visita = current_order
        current_order += 1

    await db.commit()

    # Notificar al preventista/vendedor asignado
    rep = await db.scalar(
        select(SalesRep).where(or_(SalesRep.user_id == route.user_id, SalesRep.id == route.user_id))
    )
    if rep:
        try:
            await notifications.notify_route_optimized(
                db,
                rep.id,
                route.nombre,
                len(reordered_gps),
                distance_km=distance_km,
                duration_min=duration_min,
            )
        except Exception as e:
            pass

    return {
        "success": True,
        "route_id": str(route.id),
        "route_nombre": route.nombre,
        "stops_optimized": len(reordered_gps),
        "stops_without_gps": len(no_gps_items),
        "total_stops": len(rows),
        "distance_km": distance_km,
        "duration_min": duration_min,
        "message": f"Ruta optimizada con éxito: {len(reordered_gps)} paradas secuenciadas ({distance_km} km, ~{duration_min} min). Notificación push enviada al vendedor."
    }



async def list_visits(db: AsyncSession, company_id: str, route_id: str | None = None, fecha: str | None = None):
    q = (
        select(m.RouteVisit)
        .join(m.SalesRoute, m.RouteVisit.route_id == m.SalesRoute.id)
        .where(m.SalesRoute.company_id == UUID(company_id))
    )
    if route_id:
        q = q.where(m.RouteVisit.route_id == UUID(route_id))
    if fecha:
        q = q.where(m.RouteVisit.fecha_planificada == date.fromisoformat(fecha))
    q = q.order_by(m.RouteVisit.fecha_planificada).limit(200)
    result = await db.execute(q)
    return result.scalars().all()


async def create_visit(db: AsyncSession, route_id: str, data: dict):
    obj = m.RouteVisit(route_id=UUID(route_id), **data)
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj


async def complete_visit(db: AsyncSession, visit_id: str, data: dict):
    result = await db.execute(select(m.RouteVisit).where(m.RouteVisit.id == UUID(visit_id)))
    obj = result.scalar_one_or_none()
    if not obj:
        raise HTTPException(404, "Visita no encontrada")
    for key, val in data.items():
        if val is not None:
            setattr(obj, key, val)
    obj.fecha_visita = func.now()
    await db.commit()
    await db.refresh(obj)
    return obj


# ═══════════════════════════════════════════════════════════════
# 4. CRÉDITO
# ═══════════════════════════════════════════════════════════════

async def get_credit_limit(db: AsyncSession, company_id: str, customer_id: str):
    result = await db.execute(
        select(m.CustomerCreditLimit).where(
            m.CustomerCreditLimit.company_id == UUID(company_id),
            m.CustomerCreditLimit.customer_id == UUID(customer_id),
        )
    )
    return result.scalar_one_or_none()


async def upsert_credit_limit(db: AsyncSession, company_id: str, customer_id: str, data: dict):
    existing = await get_credit_limit(db, company_id, customer_id)
    if existing:
        for key, val in data.items():
            if val is not None:
                setattr(existing, key, val)
        existing.updated_at = func.now()
        obj = existing
    else:
        obj = m.CustomerCreditLimit(
            company_id=UUID(company_id),
            customer_id=UUID(customer_id),
            **data
        )
        db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj


async def list_credit_authorizations(db: AsyncSession, company_id: str, customer_id: str | None = None):
    q = select(m.CreditAuthorization).where(m.CreditAuthorization.company_id == UUID(company_id))
    if customer_id:
        q = q.where(m.CreditAuthorization.customer_id == UUID(customer_id))
    q = q.order_by(m.CreditAuthorization.created_at.desc()).limit(100)
    result = await db.execute(q)
    return result.scalars().all()


async def create_credit_authorization(db: AsyncSession, company_id: str, data: dict):
    obj = m.CreditAuthorization(company_id=UUID(company_id), **data)
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj


async def approve_credit_authorization(db: AsyncSession, auth_id: str, monto_autorizado: Decimal, user_id: str):
    result = await db.execute(select(m.CreditAuthorization).where(m.CreditAuthorization.id == UUID(auth_id)))
    obj = result.scalar_one_or_none()
    if not obj:
        raise HTTPException(404, "Autorización no encontrada")
    obj.estado = "aprobado"
    obj.monto_autorizado = monto_autorizado
    obj.autorizado_por = UUID(user_id)
    obj.updated_at = func.now()
    await db.commit()
    await db.refresh(obj)
    return obj


async def reject_credit_authorization(db: AsyncSession, auth_id: str):
    result = await db.execute(select(m.CreditAuthorization).where(m.CreditAuthorization.id == UUID(auth_id)))
    obj = result.scalar_one_or_none()
    if not obj:
        raise HTTPException(404, "Autorización no encontrada")
    obj.estado = "rechazado"
    obj.updated_at = func.now()
    await db.commit()
    await db.refresh(obj)
    return obj


# ═══════════════════════════════════════════════════════════════
# 5. MÁRGENES Y RENTABILIDAD
# ═══════════════════════════════════════════════════════════════

async def get_product_margins(db: AsyncSession, company_id: str, category_id: str | None = None):
    """Calculate gross margin per product: (precio_venta - costo) / precio_venta * 100."""
    from api.src.products.models import Product
    from api.src.sales.models import Sale, SaleItem

    cid = UUID(company_id)
    q = select(Product).where(Product.company_id == cid, Product.activo == True)
    if category_id:
        q = q.where(Product.categoria_id == UUID(category_id))
    q = q.order_by(Product.nombre).limit(200)
    r = await db.execute(q)
    products = r.scalars().all()

    # Sales this month per product
    start = date.today().replace(day=1)
    r = await db.execute(
        select(SaleItem.product_id, func.sum(case((or_(SaleItem.total < 0, Sale.tipo_comprobante == "notacredito"), -SaleItem.cantidad), else_=SaleItem.cantidad)), func.sum(SaleItem.total))
        .join(Sale, SaleItem.sale_id == Sale.id)
        .where(Sale.company_id == cid, Sale.fecha >= start, Sale.estado.notin_(["anulado", "cancelado"]))
        .group_by(SaleItem.product_id)
    )
    ventas_mes = {row[0]: (row[1] or 0, row[2] or 0) for row in r}

    results = []
    for p in products:
        costo = p.costo_promedio or p.costo_landed or p.ultimo_costo or Decimal("0")
        precio = p.precio_venta or Decimal("0")
        margen = precio - costo if costo > 0 and precio > 0 else Decimal("0")
        margen_pct = (margen / precio * 100) if precio > 0 else Decimal("0")
        vendido = ventas_mes.get(p.id, (0, 0))

        results.append({
            "product_id": p.id,
            "product_name": p.nombre,
            "sku": p.sku,
            "costo_unitario": costo,
            "precio_venta": precio,
            "margen_bruto": margen,
            "margen_pct": round(margen_pct, 2),
            "vendido_mes": vendido[0],
            "ganancia_mes": round(margen * vendido[0], 2),
        })

    results.sort(key=lambda x: x["margen_pct"])
    return results


async def get_route_profitability(db: AsyncSession, company_id: str):
    """Profitability per sales route for the current month."""
    from api.src.sales.models import Sale
    from api.src.products.models import Product

    cid = UUID(company_id)
    r = await db.execute(
        select(m.SalesRoute).where(m.SalesRoute.company_id == cid, m.SalesRoute.estado == "activo")
    )
    routes = r.scalars().all()

    start = date.today().replace(day=1)
    results = []

    for route in routes:
        r = await db.execute(
            select(func.count(m.RouteVisit.id))
            .where(m.RouteVisit.route_id == route.id)
        )
        total_visitas = r.scalar() or 0

        r = await db.execute(
            select(func.count(m.RouteVisit.id))
            .where(m.RouteVisit.route_id == route.id, m.RouteVisit.estado == "visitado")
        )
        completadas = r.scalar() or 0

        r = await db.execute(
            select(func.coalesce(func.sum(Sale.total), 0))
            .where(Sale.company_id == cid, Sale.user_id == route.user_id, Sale.fecha >= start, Sale.estado.notin_(["anulado", "cancelado"]))
        )
        monto = r.scalar() or Decimal("0")

        results.append({
            "route_id": route.id,
            "route_name": route.nombre,
            "vendedor_id": route.user_id,
            "vendedor_nombre": "",
            "total_visitas": total_visitas,
            "visitas_completadas": completadas,
            "monto_vendido": monto,
            "margen_promedio": Decimal("0"),
            "ganancia_total": Decimal("0"),
        })

    return results


async def get_customer_profitability(db: AsyncSession, company_id: str):
    """Profitability per customer for the current month."""
    from api.src.sales.models import Sale, SaleItem
    from api.src.customers.models import Customer
    from api.src.products.models import Product

    cid = UUID(company_id)
    start = date.today().replace(day=1)

    r = await db.execute(
        select(
            Sale.customer_id,
            func.count(Sale.id),
            func.sum(Sale.total),
            func.max(Sale.fecha),
        )
        .where(Sale.company_id == cid, Sale.fecha >= start, Sale.estado.notin_(["anulado", "cancelado"]))
        .group_by(Sale.customer_id)
        .limit(100)
    )
    rows = r.all()

    results = []
    for customer_id, count, total, ultima_fecha in rows:
        r = await db.execute(select(Customer).where(Customer.id == customer_id))
        customer = r.scalar_one_or_none()
        if not customer:
            continue

        results.append({
            "customer_id": customer_id,
            "customer_name": getattr(customer, "nombre", getattr(customer, "razon_social", "N/A")),
            "total_ventas": total or Decimal("0"),
            "margen_promedio": Decimal("0"),
            "ganancia_total": Decimal("0"),
            "frecuencia_compra_dias": 30 // count if count else 30,
            "ultima_compra": ultima_fecha.date() if ultima_fecha else None,
        })

    return results


# ═══════════════════════════════════════════════════════════════
# 6. DASHBOARD
# ═══════════════════════════════════════════════════════════════

async def get_dashboard(db: AsyncSession, company_id: str) -> dict:
    from api.src.sales.models import Sale
    from api.src.products.models import Product
    from api.src.customers.models import Customer
    from api.src.financial.models import SupplierInvoice
    from api.src.accounts_receivable.models import Account

    cid = UUID(company_id)

    r = await db.execute(select(func.count(Customer.id)).where(Customer.company_id == cid))
    total_clientes = r.scalar() or 0

    r = await db.execute(
        select(func.count(m.CustomerCreditLimit.id)).where(m.CustomerCreditLimit.company_id == cid)
    )
    clientes_con_credito = r.scalar() or 0

    r = await db.execute(
        select(func.count(m.CustomerCreditLimit.id)).where(
            and_(m.CustomerCreditLimit.company_id == cid, m.CustomerCreditLimit.bloqueado_por_mora == True)
        )
    )
    clientes_bloqueados = r.scalar() or 0

    start_of_month = date.today().replace(day=1)
    r = await db.execute(
        select(func.coalesce(func.sum(Sale.total), 0))
        .where(and_(Sale.company_id == cid, Sale.fecha >= start_of_month))
    )
    ventas_mes = r.scalar() or Decimal("0")

    r = await db.execute(
        select(func.count(m.ImportContainer.id))
        .where(and_(m.ImportContainer.company_id == cid, m.ImportContainer.estado == "en_transito"))
    )
    en_transito = r.scalar() or 0

    r = await db.execute(
        select(func.count(m.ImportContainer.id))
        .where(and_(m.ImportContainer.company_id == cid, m.ImportContainer.estado == "en_aduanas"))
    )
    en_aduanas = r.scalar() or 0

    r = await db.execute(
        select(func.count(SupplierInvoice.id))
        .where(and_(
            SupplierInvoice.company_id == cid,
            SupplierInvoice.estado == "pendiente",
            SupplierInvoice.fecha_vencimiento < date.today(),
        ))
    )
    facturas_vencidas = r.scalar() or 0

    r = await db.execute(
        select(func.coalesce(func.sum(SupplierInvoice.saldo_pendiente), 0))
        .where(and_(
            SupplierInvoice.company_id == cid,
            SupplierInvoice.estado == "pendiente",
            SupplierInvoice.fecha_vencimiento < date.today(),
        ))
    )
    monto_vencido = r.scalar() or Decimal("0")

    r = await db.execute(
        select(func.count(Product.id))
        .where(and_(Product.company_id == cid, Product.stock_minimo > 0))
    )
    bajo_stock = r.scalar() or 0

    today = date.today()
    r = await db.execute(
        select(func.count(m.RouteVisit.id))
        .where(and_(
            m.RouteVisit.fecha_planificada == today,
            m.SalesRoute.company_id == cid,
        ))
        .select_from(m.RouteVisit.__table__.join(m.SalesRoute.__table__, m.RouteVisit.route_id == m.SalesRoute.id))
    )
    visitas_hoy = r.scalar() or 0

    r = await db.execute(
        select(func.count(m.RouteVisit.id))
        .where(and_(
            m.RouteVisit.fecha_planificada == today,
            m.RouteVisit.estado == "visitado",
            m.SalesRoute.company_id == cid,
        ))
        .select_from(m.RouteVisit.__table__.join(m.SalesRoute.__table__, m.RouteVisit.route_id == m.SalesRoute.id))
    )
    visitas_completadas = r.scalar() or 0

    # Containers pending landed cost calculation
    r = await db.execute(
        select(func.count(m.ImportContainer.id))
        .where(and_(
            m.ImportContainer.company_id == cid,
            m.ImportContainer.estado.in_(["nacionalizado", "en_almacen"]),
            m.ImportContainer.costo_landed_total == 0,
        ))
    )
    costo_pendiente = r.scalar() or 0

    # PO pending approval
    from api.src.purchases.models import PurchaseOrder
    r = await db.execute(
        select(func.count(PurchaseOrder.id))
        .where(and_(
            PurchaseOrder.company_id == cid,
            PurchaseOrder.estado.in_(["pendiente", "en_aprobacion"]),
        ))
    )
    po_pendientes = r.scalar() or 0

    return {
        "total_clientes": total_clientes,
        "clientes_con_credito": clientes_con_credito,
        "clientes_bloqueados": clientes_bloqueados,
        "ventas_mes": ventas_mes,
        "margen_promedio": Decimal("0"),
        "facturas_vencidas": facturas_vencidas,
        "monto_vencido": monto_vencido,
        "contenedores_en_transito": en_transito,
        "contenedores_en_aduanas": en_aduanas,
        "productos_bajo_stock": bajo_stock,
        "visitas_hoy": visitas_hoy,
        "visitas_completadas_hoy": visitas_completadas,
        "costo_landed_pendiente": costo_pendiente,
        "po_pendientes_aprobacion": po_pendientes,
    }


def calculate_truck_load_weight(items: list[dict], max_weight_kg: Decimal | float | int) -> dict:
    """Calcula el peso consolidado de carga para un camión y evalúa el semáforo de sobrecarga."""
    total_peso_kg = Decimal("0")
    for item in items:
        qty = Decimal(str(item.get("cantidad", 0)))
        peso = Decimal(str(item.get("peso_kg", 0) or 0))
        total_peso_kg += qty * peso

    capacidad_maxima_kg = Decimal(str(max_weight_kg))
    if capacidad_maxima_kg > 0:
        utilizacion_pct = round(float((total_peso_kg / capacidad_maxima_kg) * 100), 2)
    else:
        utilizacion_pct = 0.0

    if utilizacion_pct > 100.0:
        semaforo = "rojo"
        aprobado = False
    elif utilizacion_pct > 85.0:
        semaforo = "ambar"
        aprobado = True
    else:
        semaforo = "verde"
        aprobado = True

    sobrecarga_kg = max(Decimal("0"), total_peso_kg - capacidad_maxima_kg)

    return {
        "total_peso_kg": total_peso_kg,
        "capacidad_maxima_kg": capacidad_maxima_kg,
        "utilizacion_pct": utilizacion_pct,
        "semaforo": semaforo,
        "sobrecarga_kg": sobrecarga_kg,
        "aprobado_despacho": aprobado,
    }


# ═══════════════════════════════════════════════════════════════
# MAP LAYERS
# ═══════════════════════════════════════════════════════════════

async def get_map_routes(db: AsyncSession, company_id: str) -> list[dict]:
    """All active routes for the map layer with today's instance status.

    Returns one dict per route with waypoints (customers with geocoords),
    assigned color_index (0–9 cycling), and today's RouteStopVisit status
    per waypoint when a RouteInstance exists for today.
    """
    from api.src.customers.models import Customer
    from api.src.auth.models import User
    from api.src.distribuidora.tracking_models import RouteInstance, RouteStopVisit

    today = datetime.now().date()

    q_routes = (
        select(m.SalesRoute, User.nombre)
        .outerjoin(User, User.id == m.SalesRoute.user_id)
        .where(
            m.SalesRoute.company_id == UUID(company_id),
            m.SalesRoute.estado == "activo",
        )
        .order_by(m.SalesRoute.nombre)
    )
    routes_result = await db.execute(q_routes)
    routes = routes_result.all()

    if not routes:
        return []

    q_instances = select(RouteInstance).where(
        RouteInstance.company_id == UUID(company_id),
        func.date(RouteInstance.fecha) == today,
    )
    inst_result = await db.execute(q_instances)
    instances_by_route: dict[str, object] = {
        str(inst.route_id): inst for inst in inst_result.scalars().all()
    }

    output = []
    for idx, (route, seller_name) in enumerate(routes):
        instance = instances_by_route.get(str(route.id))

        stops_by_customer: dict[str, str] = {}
        if instance:
            q_stops = select(RouteStopVisit).where(RouteStopVisit.instance_id == instance.id)
            stops_result = await db.execute(q_stops)
            stops_by_customer = {
                str(s.customer_id): s.status for s in stops_result.scalars().all()
            }

        q_customers = (
            select(m.RouteCustomer, Customer)
            .outerjoin(Customer, Customer.id == m.RouteCustomer.customer_id)
            .where(m.RouteCustomer.route_id == route.id)
            .order_by(m.RouteCustomer.orden_visita)
        )
        cust_result = await db.execute(q_customers)

        waypoints = []
        for rc, c in cust_result.all():
            if c is None:
                continue
            waypoints.append({
                "customer_id": str(c.id),
                "razon_social": c.razon_social,
                "orden_visita": rc.orden_visita,
                "lat": float(c.latitud) if c.latitud is not None else None,
                "lng": float(c.longitud) if c.longitud is not None else None,
                "visit_status": stops_by_customer.get(str(c.id), "pending"),
            })

        output.append({
            "route_id": str(route.id),
            "route_name": route.nombre,
            "seller_id": str(route.user_id),
            "seller_name": seller_name or "",
            "color_index": idx % 10,
            "color": _ROUTE_COLORS[idx % 10],
            "waypoints": waypoints,
            "depot_lat": _DEPOT_LAT,
            "depot_lng": _DEPOT_LNG,
            "instance_status": instance.status if instance else None,
        })

    return output


async def get_map_customers(db: AsyncSession, company_id: str) -> list[dict]:
    """All geocoded customers for the unassigned-customers map layer.

    Returns every customer with lat/lng, enriched with their route assignment
    (color_index) and today's visit status when applicable.
    """
    from api.src.customers.models import Customer
    from api.src.distribuidora.tracking_models import RouteInstance, RouteStopVisit

    today = datetime.now().date()

    q = (
        select(Customer, m.RouteCustomer)
        .outerjoin(
            m.RouteCustomer,
            and_(
                m.RouteCustomer.customer_id == Customer.id,
            ),
        )
        .where(
            Customer.company_id == UUID(company_id),
            Customer.latitud.isnot(None),
            Customer.longitud.isnot(None),
        )
        .order_by(Customer.razon_social)
    )
    result = await db.execute(q)
    rows = result.all()

    if not rows:
        return []

    route_ids = {str(rc.route_id) for _, rc in rows if rc is not None}
    route_color_index: dict[str, int] = {}
    if route_ids:
        q_routes = (
            select(m.SalesRoute)
            .where(
                m.SalesRoute.company_id == UUID(company_id),
                m.SalesRoute.estado == "activo",
            )
            .order_by(m.SalesRoute.nombre)
        )
        r2 = await db.execute(q_routes)
        for i, route in enumerate(r2.scalars().all()):
            route_color_index[str(route.id)] = i % 10

    q_instances = select(RouteInstance).where(
        RouteInstance.company_id == UUID(company_id),
        func.date(RouteInstance.fecha) == today,
    )
    inst_result = await db.execute(q_instances)
    instance_ids = [inst.id for inst in inst_result.scalars().all()]

    stops_by_customer: dict[str, str] = {}
    if instance_ids:
        q_stops = select(RouteStopVisit).where(
            RouteStopVisit.instance_id.in_(instance_ids)
        )
        stops_result = await db.execute(q_stops)
        stops_by_customer = {
            str(s.customer_id): s.status for s in stops_result.scalars().all()
        }

    output = []
    seen_ids: set[str] = set()
    for customer, rc in rows:
        cid = str(customer.id)
        if cid in seen_ids:
            continue
        seen_ids.add(cid)

        route_id = str(rc.route_id) if rc else None
        color_idx = route_color_index.get(route_id, None) if route_id else None

        output.append({
            "customer_id": cid,
            "razon_social": customer.razon_social,
            "lat": float(customer.latitud),
            "lng": float(customer.longitud),
            "route_id": route_id,
            "color_index": color_idx,
            "visit_status": stops_by_customer.get(cid, "pending"),
            "direccion": customer.direccion,
            "ciudad": customer.ciudad,
            "telefono": customer.telefono,
        })

    return output


async def get_seller_performance(
    db: AsyncSession,
    company_id: str,
    fecha_desde: str,
    fecha_hasta: str,
    route_id: str | None = None,
) -> list[dict]:
    """Performance metrics per seller for the given date range.

    Aggregates RouteInstance + RouteStopVisit data. Returns an empty list
    when no instances exist. Division by zero always yields 0.0.
    """
    from datetime import datetime, timedelta, timezone
    from api.src.distribuidora.tracking_models import RouteInstance, RouteStopVisit
    from api.src.auth.models import User
    from api.src.distribuidora.tracking_models import SellerProfile

    from_dt = datetime.fromisoformat(fecha_desde)
    to_dt = datetime.fromisoformat(fecha_hasta) + timedelta(days=1)

    q_instances = select(RouteInstance).where(
        RouteInstance.company_id == UUID(company_id),
        RouteInstance.fecha >= from_dt,
        RouteInstance.fecha < to_dt,
    )
    if route_id:
        q_instances = q_instances.where(RouteInstance.route_id == UUID(route_id))

    instances_result = await db.execute(q_instances)
    instances = instances_result.scalars().all()
    if not instances:
        return []

    instance_ids = [inst.id for inst in instances]
    seller_ids = list({str(inst.seller_id) for inst in instances})

    q_stops = select(RouteStopVisit).where(RouteStopVisit.instance_id.in_(instance_ids))
    stops_result = await db.execute(q_stops)
    stops = stops_result.scalars().all()

    seller_uuids = [UUID(s) for s in seller_ids]
    q_users = select(User).where(User.id.in_(seller_uuids))
    users_result = await db.execute(q_users)
    users_by_id = {str(u.id): u for u in users_result.scalars().all()}

    q_profiles = select(SellerProfile).where(SellerProfile.user_id.in_(seller_uuids))
    profiles_result = await db.execute(q_profiles)
    profiles_by_user = {str(p.user_id): p for p in profiles_result.scalars().all()}

    instance_to_seller = {str(inst.id): str(inst.seller_id) for inst in instances}
    stops_by_seller: dict[str, list] = {s: [] for s in seller_ids}
    for stop in stops:
        seller = instance_to_seller.get(str(stop.instance_id))
        if seller:
            stops_by_seller.setdefault(seller, []).append(stop)

    today = datetime.now().date()
    week_ranges = [
        (today - timedelta(days=(3 - i) * 7 + 7), today - timedelta(days=(3 - i) * 7))
        for i in range(4)
    ]

    output = []
    for seller_id_str in seller_ids:
        seller_stops = stops_by_seller.get(seller_id_str, [])
        user = users_by_id.get(seller_id_str)
        profile = profiles_by_user.get(seller_id_str)

        stops_total = len(seller_stops)
        completed = [s for s in seller_stops if s.status == "completed"]
        stops_completed = len(completed)

        coverage_pct = (stops_completed / stops_total * 100.0) if stops_total > 0 else 0.0
        with_order = [s for s in completed if float(s.order_amount or 0) > 0]
        conversion_rate = (len(with_order) / stops_completed * 100.0) if stops_completed > 0 else 0.0
        total_amount = sum(float(s.order_amount or 0) for s in completed)
        total_collected = sum(float(s.payment_collected or 0) for s in completed)
        avg_ticket = (total_amount / len(with_order)) if with_order else 0.0

        durations = []
        for s in completed:
            if s.actual_arrival and s.actual_departure:
                try:
                    delta = (s.actual_departure - s.actual_arrival).total_seconds() / 60.0
                    if delta > 0:
                        durations.append(delta)
                except Exception:
                    pass
        avg_visit_minutes = (sum(durations) / len(durations)) if durations else None

        weekly_coverage = _compute_weekly_coverage(seller_id_str, instances, stops_by_seller, week_ranges)

        output.append({
            "seller_id": seller_id_str,
            "seller_name": user.nombre if user else seller_id_str,
            "photo_url": profile.photo_url if profile else None,
            "coverage_pct": coverage_pct,
            "conversion_rate": conversion_rate,
            "avg_ticket": avg_ticket,
            "total_amount": total_amount,
            "total_collected": total_collected,
            "avg_visit_minutes": avg_visit_minutes,
            "stops_completed": stops_completed,
            "stops_total": stops_total,
            "weekly_coverage": weekly_coverage,
        })

    return output


def _compute_weekly_coverage(
    seller_id_str: str,
    instances: list,
    stops_by_seller: dict,
    week_ranges: list,
) -> list[float]:
    """Compute 4-week coverage percentages for one seller."""
    from datetime import datetime, timezone

    result = []
    seller_stops = stops_by_seller.get(seller_id_str, [])

    from datetime import date as date_type

    instance_ids_in_week: dict = {}
    for inst in instances:
        if str(inst.seller_id) != seller_id_str:
            continue
        try:
            raw = inst.fecha
            inst_date = raw.date() if callable(getattr(raw, 'date', None)) else raw
            if not isinstance(inst_date, date_type):
                continue
        except Exception:
            continue
        instance_ids_in_week[str(inst.id)] = inst_date

    for wk_from, wk_to in week_ranges:
        wk_instance_ids = {
            iid for iid, idate in instance_ids_in_week.items()
            if wk_from <= idate <= wk_to
        }
        wk_stops = [s for s in seller_stops if str(s.instance_id) in wk_instance_ids]
        wk_total = len(wk_stops)
        wk_completed = sum(1 for s in wk_stops if s.status == "completed")
        result.append(round((wk_completed / wk_total * 100.0) if wk_total > 0 else 0.0, 2))

    return result
