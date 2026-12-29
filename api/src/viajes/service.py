from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import List, Optional
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import case, select, delete, func, text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.common.cantidad import a_cantidad
from api.src.viajes.models import Trip, TripStop, TripStopItem, TripVehicle
from api.src.viajes.schemas import (
    BatchInvoiceRequest,
    StopConfirmInput,
    TripCreate,
    TripStopAssign,
    TripVehicleCreate,
)
from api.src.sales_orders.models import SalesOrder, SalesOrderItem
from api.src.products.models import Product
from api.src.customers.models import Customer
from api.src.inventory.models import Stock
from api.src.delivery_notes.service import DeliveryNoteService
from api.src.delivery_notes.schemas import DeliveryNoteCreate

logger = logging.getLogger(__name__)
ASUNCION = ZoneInfo("America/Asuncion")


async def list_vehicles(db: AsyncSession, company_id: str) -> List[TripVehicle]:
    result = await db.execute(
        select(TripVehicle)
        .where(TripVehicle.company_id == company_id, TripVehicle.activo == True)
        .order_by(TripVehicle.patente)
    )
    return result.scalars().all()


async def create_vehicle(db: AsyncSession, data: TripVehicleCreate) -> TripVehicle:
    vehicle = TripVehicle(**data.model_dump())
    db.add(vehicle)
    await db.flush()
    await db.commit()
    await db.refresh(vehicle)
    return vehicle


async def _tarjetas(db: AsyncSession, *filtros, paradas: bool = False) -> list[dict]:
    """Pedidos como los muestra el armado de cargas. Con `paradas` trae también en qué viaje está cada uno, en orden de visita."""
    peso = (select(func.coalesce(func.sum(SalesOrderItem.cantidad * func.coalesce(Product.peso_kg, 0)), 0))
            .join(Product, Product.id == SalesOrderItem.product_id)
            .where(SalesOrderItem.order_id == SalesOrder.id).correlate(SalesOrder).scalar_subquery())
    q = select(SalesOrder.id, SalesOrder.customer_id, Customer.razon_social, SalesOrder.numero, SalesOrder.total, SalesOrder.condicion,
               SalesOrder.vendedor_codigo, SalesOrder.warehouse_id, peso.label("peso_kg"),
               *([TripStop.trip_id] if paradas else [])).select_from(SalesOrder).outerjoin(Customer, Customer.id == SalesOrder.customer_id)
    if paradas:
        q = q.join(TripStop, TripStop.sales_order_id == SalesOrder.id).join(Trip, Trip.id == TripStop.trip_id)
    q = q.where(*filtros).order_by(*([TripStop.orden_visita] if paradas else []), SalesOrder.numero)
    return [{
        "id": str(r.id),
        "customer_id": str(r.customer_id) if r.customer_id else "",
        "customer_name": r.razon_social or str(r.customer_id or ""),
        "numero": r.numero,
        "total": r.total or Decimal(0),
        "peso_kg": r.peso_kg or Decimal(0),
        "zona": None,
        "condicion": r.condicion,
        "vendedor_codigo": r.vendedor_codigo,
        "warehouse_id": str(r.warehouse_id) if r.warehouse_id else None,
        **({"trip_id": str(r.trip_id)} if paradas else {}),
    } for r in (await db.execute(q)).all()]


async def list_pending_orders(
    db: AsyncSession, company_id: str, fecha: date
) -> List[dict]:
    """Reglas 03-01 / 04-01: solo pedidos aprobados y sin facturar, no asignados a viaje activo."""
    subq = (
        select(TripStop.sales_order_id)
        .join(Trip, Trip.id == TripStop.trip_id)
        .where(Trip.company_id == company_id, Trip.estado != "cancelado")
    )
    return await _tarjetas(db, SalesOrder.company_id == company_id, SalesOrder.estado.in_(("aprobado", "en_preparacion", "listo")),
                           SalesOrder.sale_id.is_(None), SalesOrder.id.not_in(subq))


async def list_assigned_orders(db: AsyncSession, company_id: str, fecha: date) -> List[dict]:
    """Lo que ya está en cada camión del día: sin esto la pantalla lo muestra vacío y al agregar un pedido pisa los demás (04-01)."""
    return await _tarjetas(db, Trip.company_id == company_id, Trip.fecha == fecha, Trip.estado != "cancelado", paradas=True)


async def list_trips(db: AsyncSession, company_id: str, fecha: date) -> List[Trip]:
    result = await db.execute(
        select(Trip)
        .where(Trip.company_id == company_id, Trip.fecha == fecha)
        .order_by(Trip.created_at)
    )
    return result.scalars().all()


async def create_trip(db: AsyncSession, data: TripCreate) -> Trip:
    """Regla 04-04: permite múltiples viajes por cobrador y fecha, con chofer y ayudante."""
    trip = Trip(**data.model_dump())
    db.add(trip)
    await db.flush()
    await db.commit()
    await db.refresh(trip)
    return trip


def _is_bonificada(item: SalesOrderItem) -> bool:
    pr = Decimal(str(item.precio_unitario or 0))
    desc = Decimal(str(getattr(item, "descuento_unitario", None) or 0))
    return pr > 0 and desc >= pr


async def update_trip_stops(
    db: AsyncSession,
    trip_id: str,
    stops: List[TripStopAssign],
    company_id: str,
) -> Trip:
    trip = await _get_trip_or_404(db, trip_id, company_id)
    if getattr(trip, "orden_carga_impresa", False):
        raise HTTPException(status_code=400, detail="No se puede modificar una carga con orden de carga impresa")
    if getattr(trip, "facturado_at", None) is not None:
        raise HTTPException(status_code=400, detail="No se puede modificar una carga ya facturada")
    if trip.estado not in ("armando", "listo"):
        raise HTTPException(status_code=400, detail="Solo se pueden modificar paradas de viajes en estado 'armando' o 'listo'")

    seen_orders: set[str] = set()
    orders_cache: dict[str, tuple[SalesOrder, list[SalesOrderItem]]] = {}
    for stop_data in stops:
        oid = str(stop_data.sales_order_id)
        if oid in seen_orders:
            raise HTTPException(status_code=400, detail=f"Pedido duplicado en la carga: {oid}")
        seen_orders.add(oid)

        order = (await db.execute(
            select(SalesOrder).where(SalesOrder.id == stop_data.sales_order_id, SalesOrder.company_id == company_id)
        )).scalar_one_or_none()
        if not order:
            raise HTTPException(status_code=400, detail=f"Pedido no encontrado: {oid}")
        if order.estado not in ("aprobado", "en_preparacion", "listo") or order.sale_id is not None:
            raise HTTPException(status_code=400, detail=f"Pedido {order.numero} no está aprobado o ya fue facturado")

        items = list((await db.execute(
            select(SalesOrderItem).where(SalesOrderItem.order_id == order.id)
        )).scalars().all())
        if not items:
            raise HTTPException(status_code=400, detail=f"Pedido {order.numero} no tiene ítems")
        sum_items = Decimal("0")
        for it in items:
            if not _is_bonificada(it) and Decimal(str(it.precio_unitario or 0)) <= 0:
                raise HTTPException(status_code=400, detail=f"Pedido {order.numero} tiene línea con precio 0 no bonificada")
            sum_items += Decimal(str(it.total or 0))
        if abs(Decimal(str(order.total or 0)) - sum_items) > Decimal("1"):
            raise HTTPException(status_code=400, detail=f"Pedido {order.numero}: total cabecera ({order.total}) no coincide con detalle ({sum_items})")
        orders_cache[oid] = (order, items)

    await db.execute(delete(TripStop).where(TripStop.trip_id == trip.id))

    total_monto = Decimal("0")
    total_peso = Decimal("0")
    for stop_data in stops:
        oid = str(stop_data.sales_order_id)
        order, items = orders_cache[oid]
        stop = TripStop(
            trip_id=trip.id,
            sales_order_id=stop_data.sales_order_id,
            customer_id=stop_data.customer_id or order.customer_id,
            orden_visita=stop_data.orden_visita,
        )
        db.add(stop)
        await db.flush()
        total_monto += Decimal(str(order.total or 0))

        for item in items:
            db.add(TripStopItem(
                stop_id=stop.id,
                sales_order_item_id=item.id,
                product_id=item.product_id,
                cantidad_asignada=item.cantidad,
            ))
            peso_u = (await db.execute(select(func.coalesce(Product.peso_kg, 0)).where(Product.id == item.product_id))).scalar() or Decimal("0")
            total_peso += Decimal(str(item.cantidad or 0)) * Decimal(str(peso_u))

    trip.total_monto = total_monto
    trip.peso_total_kg = total_peso
    await db.commit()
    await db.refresh(trip)
    return trip


async def validate_trip_batch(db: AsyncSession, trip_id: str, company_id: str) -> dict:
    """Reglas 03-02 / 03-03 / 04-01: validaciones previas de lote antes de facturar."""
    trip = await _get_trip_or_404(db, trip_id, company_id)
    stops = list((await db.execute(
        select(TripStop).where(TripStop.trip_id == trip.id).order_by(TripStop.orden_visita)
    )).scalars().all())

    errores: list[str] = []
    faltantes: list[dict] = []
    total_monto = Decimal("0")
    total_peso = Decimal("0")

    if not stops:
        return {"ok": False, "errores": ["El viaje no tiene pedidos asignados"], "faltantes": [], "total_pedidos": 0, "total_monto": 0, "total_peso_kg": 0.0}

    seen_orders: set[str] = set()
    demanda: dict[tuple[str, str], int] = {}
    prod_ids: set[UUID] = set()

    for stop in stops:
        oid = str(stop.sales_order_id)
        if oid in seen_orders:
            errores.append(f"Pedido repetido en la carga: {oid}")
            continue
        seen_orders.add(oid)

        order = (await db.execute(select(SalesOrder).where(SalesOrder.id == stop.sales_order_id))).scalar_one_or_none()
        if not order:
            errores.append(f"Pedido inexistente: {oid}")
            continue
        if order.sale_id is not None:
            errores.append(f"Pedido {order.numero} ya fue facturado")
        if order.estado not in ("aprobado", "en_preparacion", "listo"):
            errores.append(f"Pedido {order.numero} en estado inválido para facturar: {order.estado}")

        items = list((await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))).scalars().all())
        if not items:
            errores.append(f"Pedido {order.numero} no tiene ítems")
            continue

        sum_items = Decimal("0")
        wh_id = str(order.warehouse_id or trip.warehouse_id or "")
        for it in items:
            if not _is_bonificada(it) and Decimal(str(it.precio_unitario or 0)) <= 0:
                errores.append(f"Pedido {order.numero}: producto {it.product_id} con precio 0 no bonificado")
            sum_items += Decimal(str(it.total or 0))
            prod_ids.add(it.product_id)
            key = (wh_id, str(it.product_id))
            demanda[key] = demanda.get(key, 0) + a_cantidad(it.cantidad)

        if abs(Decimal(str(order.total or 0)) - sum_items) > Decimal("1"):
            errores.append(f"Pedido {order.numero}: total ({order.total}) distinto al detalle ({sum_items})")
        total_monto += Decimal(str(order.total or 0))

    if prod_ids:
        prods = {
            p.id: p for p in (await db.execute(select(Product).where(Product.id.in_(list(prod_ids))))).scalars().all()
        }
        for (wh_id, pid_str), cant_req in demanda.items():
            pid = UUID(pid_str)
            prod = prods.get(pid)
            if not prod:
                errores.append(f"Producto inexistente: {pid_str}")
                continue
            total_peso += Decimal(str(cant_req)) * Decimal(str(prod.peso_kg or 0))
            if prod.tipo == "servicio":
                continue
            q = select(Stock).where(Stock.product_id == pid)
            if wh_id:
                q = q.where(Stock.warehouse_id == UUID(wh_id))
            st = (await db.execute(q.order_by(Stock.cantidad.desc()).limit(1))).scalar_one_or_none()
            hay = st.cantidad if st else 0
            if hay < cant_req:
                faltantes.append({
                    "product_id": pid_str,
                    "sku": prod.sku,
                    "nombre": prod.nombre,
                    "warehouse_id": wh_id or None,
                    "requerido": cant_req,
                    "disponible": hay,
                    "faltante": cant_req - hay,
                })

    if faltantes:
        errores.append(f"Stock insuficiente en {len(faltantes)} producto(s)")

    return {
        "ok": len(errores) == 0,
        "errores": errores,
        "faltantes": faltantes,
        "total_pedidos": len(stops),
        "total_monto": int(total_monto),
        "total_peso_kg": float(total_peso),
    }


async def get_trip_romaneo(
    db: AsyncSession, trip_id: str, company_id: str, mark_printed: bool = False
) -> dict:
    """Reglas 03-04 / 04-02: orden de carga por sector (cajas + unidades + kg) y detalle por cliente."""
    trip = await _get_trip_or_404(db, trip_id, company_id)
    stops = list((await db.execute(
        select(TripStop).where(TripStop.trip_id == trip.id).order_by(TripStop.orden_visita)
    )).scalars().all())

    sectores: dict[str, dict[str, dict]] = {}
    detalle_clientes: list[dict] = []
    total_monto = Decimal("0")
    total_peso = Decimal("0")

    for stop in stops:
        order = (await db.execute(select(SalesOrder).where(SalesOrder.id == stop.sales_order_id))).scalar_one_or_none()
        if not order:
            continue
        cust = (await db.execute(select(Customer).where(Customer.id == stop.customer_id))).scalar_one_or_none()
        items = list((await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))).scalars().all())

        factura_num = None
        if order.sale_id:
            from api.src.sales.models import Sale
            sale_obj = (await db.execute(select(Sale.numero).where(Sale.id == order.sale_id))).scalar_one_or_none()
            factura_num = sale_obj

        stop_peso = Decimal("0")
        for it in items:
            prod = (await db.execute(select(Product).where(Product.id == it.product_id))).scalar_one_or_none()
            sector = "General"
            if prod:
                # Sector del depósito según la línea del producto (LINEAS.SECTOR del legacy); si no tiene, la categoría.
                cat_nom = (await db.execute(text(
                    "SELECT COALESCE((SELECT NULLIF(TRIM(pl.sector), '') FROM products p JOIN product_lines pl ON pl.id = p.linea_id "
                    "WHERE p.id = :p), (SELECT nombre FROM product_categories WHERE id = :c))"
                ), {"p": prod.id, "c": prod.categoria_id})).scalar_one_or_none()
                if cat_nom:
                    sector = cat_nom
            cant = Decimal(str(it.cantidad or 0))
            upc = int(prod.unidades_por_caja or 1) if (prod and prod.unidades_por_caja) else 1
            if upc < 1:
                upc = 1
            peso_it = cant * Decimal(str(prod.peso_kg or 0)) if prod else Decimal("0")
            stop_peso += peso_it

            bucket = sectores.setdefault(sector, {})
            pid_k = str(it.product_id)
            if pid_k not in bucket:
                bucket[pid_k] = {
                    "product_id": pid_k,
                    "sku": prod.sku if prod else None,
                    "nombre": prod.nombre if prod else (it.descripcion or "Producto"),
                    "unidades_por_caja": upc,
                    "cantidad_total": Decimal("0"),
                    "peso_kg": Decimal("0"),
                    "monto_total": Decimal("0"),
                }
            bucket[pid_k]["cantidad_total"] += cant
            bucket[pid_k]["peso_kg"] += peso_it
            bucket[pid_k]["monto_total"] += Decimal(str(it.total or 0))

        total_monto += Decimal(str(order.total or 0))
        total_peso += stop_peso
        detalle_clientes.append({
            "orden_visita": stop.orden_visita,
            "customer_id": str(stop.customer_id),
            "customer_nombre": cust.razon_social if cust else str(stop.customer_id),
            "ruc": cust.ruc if cust else None,
            "direccion": (cust.direccion if cust else None) or order.direccion_entrega,
            "order_numero": order.numero,
            "factura_numero": factura_num,
            "condicion": order.condicion,
            "total": int(order.total or 0),
            "peso_kg": float(stop_peso),
            "items_count": len(items),
        })

    sectores_out = []
    for sec_name, prod_map in sorted(sectores.items()):
        prods_out = []
        for p in sorted(prod_map.values(), key=lambda x: x["nombre"] or ""):
            cant = p["cantidad_total"]
            upc = p["unidades_por_caja"]
            cajas = int(cant // upc) if upc > 1 else 0
            sueltas = cant - (cajas * upc) if upc > 1 else cant
            prods_out.append({
                "product_id": p["product_id"],
                "sku": p["sku"],
                "nombre": p["nombre"],
                "unidades_por_caja": upc,
                "cantidad_total": float(cant),
                "cajas": cajas,
                "unidades_sueltas": float(sueltas),
                "peso_kg": float(p["peso_kg"]),
                "monto_total": int(p["monto_total"]),
            })
        sectores_out.append({"sector": sec_name, "productos": prods_out})

    if mark_printed:
        trip.orden_carga_impresa = True
        await db.commit()
        await db.refresh(trip)

    return {
        "trip_id": str(trip.id),
        "fecha": str(trip.fecha),
        "patente": trip.patente,
        "chofer_nombre": trip.chofer_nombre,
        "ayudante_nombre": trip.ayudante_nombre,
        "orden_carga_impresa": bool(trip.orden_carga_impresa),
        "total_pedidos": len(detalle_clientes),
        "total_monto": int(total_monto),
        "total_peso_kg": float(total_peso),
        "sectores": sectores_out,
        "detalle_clientes": detalle_clientes,
    }


async def invoice_trip_batch(
    db: AsyncSession,
    trip_id: str,
    company_id: str,
    user_id: str,
    data: BatchInvoiceRequest,
) -> dict:
    """Reglas 03-05 / 03-06 / 03-12 / 04-02 / 04-03 / 04-05: facturación transaccional del lote + apertura de caja."""
    from api.src.sales.models import Sale
    from api.src.sales.schemas import SaleCreate, SaleItemInput
    from api.src.sales.service import create_sale
    from api.src.sales_orders.service import plazo_del_cliente, release_stock_for_order
    from api.src.ruta_caja.service import open_route_session
    from api.src.ruta_caja.models import RouteSession

    trip = (await db.execute(
        select(Trip).where(Trip.id == trip_id, Trip.company_id == company_id).with_for_update()
    )).scalar_one_or_none()
    if not trip:
        raise HTTPException(status_code=404, detail="Viaje no encontrado")

    # Idempotencia: si ya fue facturado, devolver las facturas ya enlazadas sin duplicar
    if trip.facturado_at is not None:
        sales_rows = (await db.execute(select(Sale).where(Sale.trip_id == trip.id))).scalars().all()
        return {
            "idempotent": True,
            "trip_id": str(trip.id),
            "route_session_id": str(trip.route_session_id) if trip.route_session_id else None,
            "total_facturado": int(sum(Decimal(str(s.total or 0)) for s in sales_rows)),
            "facturas": [{"sale_id": str(s.id), "numero": s.numero, "total": int(s.total or 0)} for s in sales_rows],
        }

    val = await validate_trip_batch(db, str(trip.id), company_id)
    if not val["ok"]:
        falta = [f"{f['nombre']} ({f['sku']}): faltan {f['faltante']}" for f in val["faltantes"]]
        raise HTTPException(status_code=400, detail={**val, "mensaje": "No se facturó nada. " + ". ".join(val["errores"] + falta)})

    # Abrir caja de reparto ligada al viaje (permite varias por cobrador — 04-03)
    session_obj = None
    if trip.route_session_id is None and data.abrir_caja:
        session_obj = await open_route_session(
            db,
            company_id=str(trip.company_id),
            cobrador_id=str(trip.cobrador_id),
            route_id=None,
            fecha=trip.fecha,
            fondo_inicial=Decimal("0"),
            created_by=str(user_id),
            allow_multiple=True,
            trip_id=str(trip.id),
            monto_a_rendir=Decimal(str(val["total_monto"])),
            observaciones=f"Caja de carga viaje {trip.patente}",
            auto_commit=False,
        )
        trip.route_session_id = session_obj.id
    elif trip.route_session_id is not None:
        session_obj = await db.get(RouteSession, trip.route_session_id)

    stops = list((await db.execute(
        select(TripStop).where(TripStop.trip_id == trip.id).order_by(TripStop.orden_visita)
    )).scalars().all())

    punto = data.punto_emision or trip.punto_emision or "001"
    facturas_creadas: list[Sale] = []
    total_facturado = Decimal("0")

    for stop in stops:
        order = (await db.execute(
            select(SalesOrder).where(SalesOrder.id == stop.sales_order_id).with_for_update()
        )).scalar_one_or_none()
        if not order:
            raise HTTPException(status_code=400, detail=f"Pedido {stop.sales_order_id} no encontrado")

        if order.sale_id is not None:
            existing_sale = await db.get(Sale, order.sale_id)
            if existing_sale:
                stop.route_session_id = trip.route_session_id
                facturas_creadas.append(existing_sale)
                total_facturado += Decimal(str(existing_sale.total or 0))
                continue

        # Liberar reserva del pedido antes de descontar stock definitivo (03-03)
        await release_stock_for_order(db, order)

        order_items = list((await db.execute(
            select(SalesOrderItem).where(SalesOrderItem.order_id == order.id)
        )).scalars().all())
        sale_items = [
            SaleItemInput(
                product_id=it.product_id,
                variant_id=it.variant_id,
                descripcion=it.descripcion,
                cantidad=it.cantidad,
                precio_unitario=it.precio_unitario,
                descuento_pct=it.descuento_pct or Decimal("0"),
                descuento_unitario=getattr(it, "descuento_unitario", None) or Decimal("0"),
                actividad_id=it.actividad_id,
                iva_tasa=it.iva_tasa if it.iva_tasa is not None else Decimal("10"),
                costo_unitario=it.costo_unitario,
            )
            for it in order_items
        ]
        fvto = None
        if (order.condicion or "").lower() == "credito":
            # El plazo corre desde la fecha de la factura (hoy), no desde la fecha del viaje.
            plazo = order.plazo_dias or await plazo_del_cliente(db, order.company_id, order.customer_id)
            fvto = datetime.now(ASUNCION).date() + timedelta(days=plazo)
        sale = await create_sale(
            db,
            SaleCreate(
                company_id=order.company_id,
                branch_id=order.branch_id,
                warehouse_id=order.warehouse_id or trip.warehouse_id,
                customer_id=order.customer_id,
                punto_emision=punto,
                tipo_comprobante="factura",
                condicion=order.condicion or "contado",
                moneda=order.moneda or "PYG",
                tipo_cambio=order.tipo_cambio or Decimal("1"),
                items=sale_items,
                observaciones=f"Carga viaje {trip.patente} / Pedido {order.numero}",
                user_id=UUID(str(user_id)),
                trip_id=trip.id,
                route_session_id=trip.route_session_id,
                fecha_vencimiento=fvto,
                vendedor_codigo=order.vendedor_codigo,
                skip_credit_check=True,
            ),
        )
        order.sale_id = sale.id
        order.estado = "facturado"
        for it in order_items:
            it.cantidad_facturada = it.cantidad
            it.cantidad_pendiente = Decimal("0")
        stop.route_session_id = trip.route_session_id

        facturas_creadas.append(sale)
        total_facturado += Decimal(str(sale.total or 0))

    if abs(total_facturado - Decimal(str(val["total_monto"]))) > Decimal("1"):
        raise HTTPException(
            status_code=400,
            detail=f"Diferencia entre facturas ({total_facturado}) y total de la carga ({val['total_monto']})",
        )

    trip.total_monto = total_facturado
    trip.facturado_at = datetime.now(timezone.utc)
    trip.estado = "listo"
    if session_obj is not None:
        session_obj.monto_a_rendir = total_facturado

    await db.commit()

    # Post-commit: emisión electrónica solo vía Intelifact (03-12) y asiento contable con log
    sifen_resultados = []
    if data.emitir_sifen:
        from api.src.intelifact import emision
        if await emision.config_activa(db, str(trip.company_id)):
            for s in facturas_creadas:
                try:
                    await emision.emitir_venta(db, str(s.id))
                    sifen_resultados.append({"sale_id": str(s.id), "estado": "enviado"})
                except Exception as exc:
                    logger.warning("Fallo emision Intelifact venta %s: %s", s.id, exc)
                    sifen_resultados.append({"sale_id": str(s.id), "estado": "error", "error": str(exc)})
        else:
            logger.info("Intelifact no activo para empresa %s: %d facturas quedan pendientes de emisión", trip.company_id, len(facturas_creadas))

    from api.src.intelicont.service import generate_sale_entry
    for s in facturas_creadas:
        try:
            await generate_sale_entry(db, str(s.id))
        except Exception as exc:
            logger.warning("No se pudo generar asiento contable para venta %s: %s", s.id, exc)

    return {
        "idempotent": False,
        "trip_id": str(trip.id),
        "route_session_id": str(trip.route_session_id) if trip.route_session_id else None,
        "total_facturado": int(total_facturado),
        "facturas": [{"sale_id": str(s.id), "numero": s.numero, "total": int(s.total or 0)} for s in facturas_creadas],
        "sifen": sifen_resultados,
    }


async def confirm_trip(db: AsyncSession, trip_id: str, company_id: str, aceptar_exceso: bool = False) -> Trip:
    trip = await _get_trip_or_404(db, trip_id, company_id)

    # Calcular peso total
    stops_result = await db.execute(
        select(TripStop).where(TripStop.trip_id == trip.id)
    )
    stops = stops_result.scalars().all()

    total_weight = Decimal(0)
    for stop in stops:
        items_result = await db.execute(
            select(
                func.coalesce(func.sum(TripStopItem.cantidad_asignada * Product.peso_kg), 0)
            )
            .join(Product, Product.id == TripStopItem.product_id)
            .where(TripStopItem.stop_id == stop.id)
        )
        total_weight += items_result.scalar() or Decimal(0)

    # Validar capacidad del vehículo
    vehicle_result = await db.execute(
        select(TripVehicle).where(
            TripVehicle.company_id == company_id,
            TripVehicle.patente == trip.patente,
        )
    )
    vehicle = vehicle_result.scalar_one_or_none()
    # capacidad 0 = sin dato en el legacy (7 de 28 camiones): no se puede controlar
    # El legacy no controla el peso y esas cargas salen: se avisa y quien despacha puede aceptarlo.
    if vehicle and vehicle.max_weight_kg and total_weight > vehicle.max_weight_kg and not aceptar_exceso:
        raise HTTPException(
            status_code=409,
            detail=f"Peso total {total_weight}kg excede capacidad {vehicle.max_weight_kg}kg del vehículo",
        )

    trip.peso_total_kg = total_weight
    trip.estado = "listo"
    await db.commit()
    await db.refresh(trip)
    return trip


async def get_mi_viaje_hoy(db: AsyncSession, company_id: str, cobrador_id: str, fecha: date) -> Optional[Trip]:
    """El viaje del día del repartidor, con sus paradas. Puede tener más de uno: primero el que está en la calle, después el
    listo para salir, y los terminados al final."""
    trip = (await db.execute(
        select(Trip)
        .where(Trip.company_id == company_id, Trip.cobrador_id == cobrador_id, Trip.fecha == fecha, Trip.estado != "cancelado")
        .order_by(case({"en_ruta": 0, "listo": 1, "armando": 2}, value=Trip.estado, else_=3), Trip.created_at)
        .limit(1)
    )).scalar_one_or_none()
    if trip:
        trip.stops = await _paradas(db, trip.id)
    return trip


async def _paradas(db: AsyncSession, trip_id) -> list[dict]:
    """Las paradas con lo que el repartidor necesita leer: cliente, dirección, factura y nombre de cada producto."""
    paradas = [dict(r) for r in (await db.execute(text("""
        SELECT ts.id, ts.trip_id, ts.sales_order_id, ts.customer_id, ts.orden_visita, ts.estado, ts.firmado, ts.observaciones, ts.visited_at,
               c.razon_social AS cliente, c.direccion, c.telefono, o.numero AS pedido, s.numero AS factura, o.condicion,
               COALESCE(s.total, o.total)::bigint AS total
        FROM trip_stops ts LEFT JOIN customers c ON c.id = ts.customer_id LEFT JOIN sales_orders o ON o.id = ts.sales_order_id
        LEFT JOIN sales s ON s.id = o.sale_id
        WHERE ts.trip_id = :t ORDER BY ts.orden_visita"""), {"t": str(trip_id)})).mappings()]
    renglones: dict = {}
    for r in (await db.execute(text("""
            SELECT i.*, p.nombre AS producto, p.sku FROM trip_stop_items i JOIN trip_stops ts ON ts.id = i.stop_id
            LEFT JOIN products p ON p.id = i.product_id WHERE ts.trip_id = :t ORDER BY p.nombre, i.id"""), {"t": str(trip_id)})).mappings():
        renglones.setdefault(r["stop_id"], []).append(dict(r))
    for x in paradas:
        x["items"] = renglones.get(x["id"], [])
    return paradas


async def register_salida(
    db: AsyncSession, trip_id: str, km_salida: int, company_id: str
) -> Trip:
    trip = await _get_trip_or_404(db, trip_id, company_id)
    if trip.estado != "listo":
        raise HTTPException(status_code=400, detail="El viaje debe estar en estado 'listo' para registrar salida")
    trip.km_salida = km_salida
    trip.estado = "en_ruta"
    await db.commit()
    await db.refresh(trip)
    return trip


def _linea_facturada(lineas: list, item, pedido):
    """La linea de la factura que corresponde a este renglon del reparto. Un producto puede ir en dos lineas (la cobrada
    y la bonificada): se elige la que coincide con el pedido en cantidad y precio, y cada linea se usa una sola vez."""
    mismas = [x for x in lineas if x.product_id == item.product_id]
    if not mismas:
        return None
    n = lambda v: Decimal(str(v or 0))
    si = min(mismas, key=lambda x: (n(x.cantidad) != n(item.cantidad_asignada), pedido is not None and n(x.total) != n(pedido.total),
                                    pedido is not None and n(x.precio_unitario) != n(pedido.precio_unitario)))
    if len(mismas) > 1:
        lineas.remove(si)
    return si


async def confirm_stop(
    db: AsyncSession,
    stop_id: str,
    input_data: StopConfirmInput,
    company_id: str,
    cobrador_id: str,
) -> TripStop:
    stop_result = await db.execute(
        select(TripStop)
        .join(Trip, Trip.id == TripStop.trip_id)
        .where(TripStop.id == stop_id, Trip.company_id == company_id)
    )
    stop = stop_result.scalar_one_or_none()
    if not stop:
        raise HTTPException(status_code=404, detail="Parada no encontrada")
    if stop.estado != "pendiente":
        raise HTTPException(status_code=409, detail="La parada ya fue confirmada")

    # Obtener trip para validaciones
    trip_result = await db.execute(select(Trip).where(Trip.id == stop.trip_id))
    trip = trip_result.scalar_one_or_none()

    order = await db.get(SalesOrder, stop.sales_order_id)
    has_rech_or_falt = any(
        (ii.cantidad_rechazada or Decimal("0")) > 0 or (ii.cantidad_faltante or Decimal("0")) > 0
        for ii in input_data.items
    )
    if has_rech_or_falt and (not order or not order.sale_id):
        raise HTTPException(
            status_code=400,
            detail="La parada no tiene una factura emitida sobre la cual generar la nota de crédito",
        )

    lineas_venta = []
    if has_rech_or_falt and order and order.sale_id:
        from api.src.sales.models import SaleItem
        lineas_venta = list((await db.execute(select(SaleItem).where(SaleItem.sale_id == order.sale_id))).scalars().all())

    rech_items_payload = []
    falt_items_payload = []
    rech_stop_items = []
    falt_stop_items = []
    total_rechazada = Decimal(0)
    total_asignada = Decimal(0)

    for item_input in input_data.items:
        item_result = await db.execute(
            select(TripStopItem).where(TripStopItem.id == item_input.stop_item_id)
        )
        item = item_result.scalar_one_or_none()
        if not item:
            continue

        # Validar que suma no excede lo asignado
        suma = item_input.cantidad_entregada + item_input.cantidad_rechazada + item_input.cantidad_faltante
        if suma > item.cantidad_asignada:
            raise HTTPException(
                status_code=422,
                detail=f"La suma de cantidades ({suma}) excede lo asignado ({item.cantidad_asignada})",
            )

        item.cantidad_entregada = item_input.cantidad_entregada
        item.cantidad_rechazada = item_input.cantidad_rechazada
        item.cantidad_faltante = item_input.cantidad_faltante
        total_asignada += item.cantidad_asignada
        total_rechazada += item_input.cantidad_rechazada

        if item_input.cantidad_rechazada > 0 or item_input.cantidad_faltante > 0:
            soi = (await db.execute(
                select(SalesOrderItem).where(SalesOrderItem.id == item.sales_order_item_id)
            )).scalar_one_or_none()
            si = _linea_facturada(lineas_venta, item, soi)
            precio = Decimal(str(si.precio_unitario if si else (soi.precio_unitario if soi else 0)))
            iva_tasa = Decimal(str(si.iva_tasa if si else (soi.iva_tasa if soi else 10)))
            if item_input.cantidad_rechazada > 0:
                rech_items_payload.append({
                    "sale_item_id": si.id if si else None,
                    "product_id": item.product_id,
                    "cantidad": item_input.cantidad_rechazada,
                    "precio_unitario": precio,
                    "iva_tasa": iva_tasa,
                    "condicion": "buen_estado",
                })
                rech_stop_items.append(item)
            if item_input.cantidad_faltante > 0:
                falt_items_payload.append({
                    "sale_item_id": si.id if si else None,
                    "product_id": item.product_id,
                    "cantidad": item_input.cantidad_faltante,
                    "precio_unitario": precio,
                    "iva_tasa": iva_tasa,
                    "condicion": "incompleto",
                })
                falt_stop_items.append(item)

    # Regla 03-23: crear Return + NotaCreditoDebito real sobre order.sale_id; nunca silenciar error.
    if rech_items_payload or falt_items_payload:
        from api.src.returns.schemas import ReturnCreate, ReturnApprove, ReturnItemInput
        from api.src.returns.service import create_return, approve_return

        wh_id = order.warehouse_id or (trip.warehouse_id if trip else None)
        for motivo, payload, s_items in (
            ("no_es_su_pedido", rech_items_payload, rech_stop_items),
            ("faltante", falt_items_payload, falt_stop_items),
        ):
            if not payload:
                continue
            try:
                ret = await create_return(
                    db,
                    ReturnCreate(
                        company_id=UUID(str(company_id)),
                        sale_id=order.sale_id,
                        customer_id=stop.customer_id,
                        warehouse_id=wh_id,
                        route_session_id=stop.route_session_id,
                        tipo="devolucion",
                        motivo=motivo,
                        observaciones=f"Generado en entrega parada {stop.id}",
                        items=[ReturnItemInput(**p) for p in payload],
                        user_id=UUID(str(cobrador_id)),
                    ),
                )
                ret = await approve_return(
                    db,
                    str(ret.id),
                    ReturnApprove(aprobado_por=UUID(str(cobrador_id)), warehouse_id=wh_id),
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"No se pudo generar NC ({motivo}): {exc}")
            ref_id = ret.nota_credito_id or ret.id
            for si_obj in s_items:
                if not si_obj.nc_id:
                    si_obj.nc_id = ref_id

    # Calcular estado de la parada
    items_result = await db.execute(
        select(TripStopItem).where(TripStopItem.stop_id == stop.id)
    )
    all_items = items_result.scalars().all()
    total_asig = sum(i.cantidad_asignada for i in all_items)
    total_rech = sum(i.cantidad_rechazada for i in all_items)
    total_falt = sum(i.cantidad_faltante for i in all_items)

    if total_rech >= total_asig:
        new_estado = "rechazado_total"
    elif total_rech > 0:
        new_estado = "rechazado_parcial"
    elif total_falt > 0:
        new_estado = "faltante"
    else:
        new_estado = "entregado"

    stop.estado = new_estado
    stop.firmado = input_data.firmado
    stop.observaciones = input_data.observaciones
    stop.visited_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(stop)
    return stop


async def register_llegada(
    db: AsyncSession, trip_id: str, km_llegada: int, company_id: str
) -> Trip:
    trip = await _get_trip_or_404(db, trip_id, company_id)

    # Validar que no queden paradas pendientes
    pending_result = await db.execute(
        select(func.count(TripStop.id)).where(
            TripStop.trip_id == trip.id,
            TripStop.estado == "pendiente",
        )
    )
    pending_count = pending_result.scalar() or 0
    if pending_count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"Hay {pending_count} parada(s) sin confirmar",
        )

    trip.km_llegada = km_llegada
    trip.estado = "completado"
    await db.commit()
    await db.refresh(trip)
    return trip


async def _get_trip_or_404(db: AsyncSession, trip_id: str, company_id: str) -> Trip:
    result = await db.execute(
        select(Trip).where(Trip.id == trip_id, Trip.company_id == company_id)
    )
    trip = result.scalar_one_or_none()
    if not trip:
        raise HTTPException(status_code=404, detail="Viaje no encontrado")
    return trip
