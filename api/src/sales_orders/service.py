import math
from decimal import Decimal
from datetime import datetime, timezone
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import select, text, func, or_, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.sales_orders.models import OrderBacklog, SalesOrder, SalesOrderItem
from api.src.sales_orders.schemas import OrderItemInput, SalesOrderCreate, SalesOrderUpdate
from api.src.customers.models import Customer
from api.src.products.models import Product
from api.src.inventory.models import Stock
from api.src.distribuidora.pricing_policy import resolve_customer_product_prices
from api.src.sales_orders import permisos

RESERVED_STATES = ("borrador", "pendiente_aprobacion", "aprobado", "en_preparacion", "listo")


async def _attach_customers(db: AsyncSession, orders: list[SalesOrder]) -> list[SalesOrder]:
    customer_ids = {o.customer_id for o in orders if o.customer_id}
    if not customer_ids:
        return orders
    result = await db.execute(select(Customer).where(Customer.id.in_(customer_ids)))
    customers_by_id = {c.id: c for c in result.scalars().all()}
    for o in orders:
        c = customers_by_id.get(o.customer_id)
        o.customer = (
            {"id": c.id, "razon_social": c.razon_social, "ruc": c.ruc, "ci": c.ci} if c else None
        )
    return orders


def _calculate_taxes(item: dict) -> dict:
    # Mismo cálculo que ventas: guaraníes enteros hacia arriba en cada paso, precio con IVA incluido.
    from api.src.sales.service import calculate_taxes
    return calculate_taxes(item)


async def generate_order_number(db: AsyncSession, company_id: str) -> str:
    """Regla 01-18: secuencia propia PV-YYYYMMDD-NNNNNN, ignorando 'F3018688' y 'P<hex>' migrados."""
    date_part = datetime.now().strftime("%Y%m%d")
    try:
        await db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext('so_seq:' || :cid))"),
            {"cid": str(company_id)},
        )
    except Exception:
        pass
    res = await db.execute(
        text(
            "SELECT COALESCE(MAX(CAST(split_part(numero, '-', 3) AS BIGINT)), 0) "
            "FROM sales_orders "
            "WHERE company_id = :cid AND numero ~ '^PV-[0-9]{8}-[0-9]+$'"
        ),
        {"cid": str(company_id)},
    )
    max_seq = int(res.scalar() or 0)
    return f"PV-{date_part}-{max_seq + 1:06d}"


async def reserve_stock_for_order(db: AsyncSession, warehouse_id: uuid.UUID, items_qty: dict[uuid.UUID, Decimal]) -> None:
    """Regla 01-02: reserva stock en `stock.cantidad_reservada` sin descontar `stock.cantidad`."""
    if not items_qty:
        return
    product_ids = list(items_qty.keys())
    res = await db.execute(
        select(Stock)
        .where(Stock.warehouse_id == warehouse_id, Stock.product_id.in_(product_ids))
        .order_by(Stock.product_id)  # mismo orden siempre: dos a la vez no se traban
        .with_for_update()
    )
    stock_by_prod = {s.product_id: s for s in res.scalars().all()}
    cortos = []
    for pid, qty in items_qty.items():
        qty_int = int(math.ceil(float(qty)))
        st = stock_by_prod.get(pid)
        disponible = max(0, int(st.cantidad or 0) - int(st.cantidad_reservada or 0)) if st else 0
        if qty_int > 0 and (not st or disponible < qty_int):
            cortos.append((pid, disponible, qty_int))
    if cortos:
        nombres = {p: n for p, n in (await db.execute(
            select(Product.id, Product.nombre).where(Product.id.in_([c[0] for c in cortos])))).all()}
        raise ValueError("Stock disponible insuficiente: " + "; ".join(
            f"{nombres.get(p) or p}: disponible={d}, solicitado={q}" for p, d, q in cortos))
    for pid, qty in items_qty.items():
        qty_int = int(math.ceil(float(qty)))
        if qty_int <= 0:
            continue
        st = stock_by_prod[pid]
        st.cantidad_reservada = int(st.cantidad_reservada or 0) + qty_int


async def separar_faltantes(db: AsyncSession, warehouse_id: uuid.UUID, items: list[OrderItemInput]) -> tuple[list, list]:
    """Regla 01-09: (líneas que alcanzan, líneas que esperan). Como en el legacy, la línea entra entera o espera entera."""
    res = await db.execute(
        select(Stock)
        .where(Stock.warehouse_id == warehouse_id, Stock.product_id.in_({i.product_id for i in items}))
        .order_by(Stock.product_id)
        .with_for_update()
    )
    libre = {s.product_id: int(s.cantidad or 0) - int(s.cantidad_reservada or 0) for s in res.scalars().all()}
    entran, esperan = [], []
    for i in items:
        pide = math.ceil(i.cantidad)
        if pide <= libre.get(i.product_id, 0):
            libre[i.product_id] -= pide
            entran.append(i)
        else:
            esperan.append(i)
    return entran, esperan


async def release_stock_for_order(db: AsyncSession, order: SalesOrder) -> None:
    """Regla 01-02: libera `stock.cantidad_reservada` (piso 0) al cancelar, rechazar o facturar."""
    if not order.warehouse_id:
        return
    items_res = await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))
    qty_by_prod: dict[uuid.UUID, int] = {}
    for it in items_res.scalars().all():
        qty_by_prod[it.product_id] = qty_by_prod.get(it.product_id, 0) + int(math.ceil(float(it.cantidad or 0)))
    if not qty_by_prod:
        return
    res = await db.execute(
        select(Stock)
        .where(Stock.warehouse_id == order.warehouse_id, Stock.product_id.in_(list(qty_by_prod.keys())))
        .order_by(Stock.product_id)  # mismo orden siempre: dos a la vez no se traban
        .with_for_update()
    )
    for st in res.scalars().all():
        liberar = qty_by_prod.get(st.product_id, 0)
        st.cantidad_reservada = max(0, int(st.cantidad_reservada or 0) - liberar)


PLAZOS_DIAS = (8, 15, 30)
PLAZO_MAX_OFICINA = 90
PLAZO_DEFAULT = 15
# Como en la preventa anterior: la primera de cada condición es la que vale si no se elige otra (01-16).
FORMAS_PAGO = {"contado": ("efectivo", "cheque_dia"), "credito": ("factura_firmada", "cheque_plazo")}


async def plazo_del_cliente(db: AsyncSession, company_id, customer_id) -> int:
    """Días de crédito registrados en la cuenta del cliente; 15 si no tiene ninguno cargado (regla 02-17)."""
    if not customer_id:
        return PLAZO_DEFAULT
    from api.src.credit_accounts.service import get_credit_account_by_customer
    cuenta = await get_credit_account_by_customer(db, str(company_id), str(customer_id))
    return int(cuenta.dias_plazo) if cuenta and cuenta.dias_plazo and cuenta.dias_plazo > 0 else PLAZO_DEFAULT


def forma_de_pago(condicion: str | None, forma: str | None) -> str | None:
    """Con qué va a pagar el pedido; tiene que corresponder a la condición."""
    permitidas = FORMAS_PAGO.get((condicion or "contado").lower())
    if not permitidas:
        return forma
    if forma and forma not in permitidas:
        raise ValueError("La forma de pago no corresponde: al contado es efectivo o cheque al día; a crédito, factura firmada o cheque a plazo")
    return forma or permitidas[0]


async def controlar_habilitacion(db: AsyncSession, customer_id, condicion: str | None) -> dict | None:
    """El vendedor solo vende a crédito a los clientes habilitados (clientes.LIMAUT en el legacy, 01-15). El celular ya
    esconde la opción; si llega igual (paquete viejo, cliente recién deshabilitado) el pedido espera aprobación."""
    if (condicion or "").lower() != "credito" or not customer_id:
        return None
    cliente = await db.get(Customer, customer_id)
    if cliente and cliente.credito_preventa_habilitado:
        return None
    return {"codigo": "habilitacion", "mensaje": "El vendedor no puede venderle a crédito a este cliente"}


def mensaje_retencion(order: SalesOrder) -> str | None:
    """Por qué espera aprobación, para contárselo al vendedor."""
    if order.estado != "pendiente_aprobacion":
        return None
    det, textos = order.retencion_detalle, []
    for d in (det if isinstance(det, list) else [det]):
        if isinstance(d, dict):
            textos += [x["mensaje"] for x in (d, *d.values()) if isinstance(x, dict) and x.get("mensaje")]
    if "actividades" in (order.retencion_motivo or ""):
        textos.insert(0, "La actividad se pasa de lo permitido")
    textos = list(dict.fromkeys(textos))
    return ". ".join(t for t in textos if not any(t != otro and t in otro for otro in textos)) or None


async def controlar_plazo(db: AsyncSession, company_id, customer_id, condicion: str | None,
                          pedido: int | None) -> tuple[int | None, dict | None]:
    """Plazo del pedido en empresas con control estricto: el registrado del cliente, o uno mayor si lo autorizan.

    Devuelve (plazo, retención). La retención es None cuando el plazo no pasa del registrado."""
    if (condicion or "").lower() != "credito":
        if pedido is not None:
            raise ValueError("El plazo de pago solo aplica a pedidos a crédito")
        return None, None
    registrado = await plazo_del_cliente(db, company_id, customer_id)
    plazo = registrado if pedido is None else pedido
    if plazo != registrado and not 1 <= plazo <= PLAZO_MAX_OFICINA:
        raise ValueError(f"El plazo debe estar entre 1 y {PLAZO_MAX_OFICINA} días")
    if plazo <= registrado:
        return plazo, None
    return plazo, {
        "codigo": "plazo",
        "mensaje": f"Pide {plazo} días de plazo; el cliente tiene {registrado}",
        "plazo_pedido": plazo,
        "plazo_cliente": registrado,
    }


async def _retener(db: AsyncSession, order: SalesOrder, codigo: str, det: dict, check: dict) -> None:
    """Deja el pedido pendiente y lo pone en la bandeja de aprobación con el nivel que corresponde."""
    from api.src.credit_accounts.service import (
        compute_required_approval_level,
        create_approval_request,
        get_approval_tiers_config,
    )
    order.estado = "pendiente_aprobacion"
    motivos = [m.strip() for m in (order.retencion_motivo or "").split(",") if m.strip()]
    if codigo not in motivos:
        order.retencion_motivo = ", ".join([*motivos, codigo])
    clave = codigo if codigo in ("plazo", "habilitacion") else "credito"
    if isinstance(order.retencion_detalle, dict):
        order.retencion_detalle = {**order.retencion_detalle, clave: det}
    elif isinstance(order.retencion_detalle, list):
        order.retencion_detalle = order.retencion_detalle + [{clave: det}]
    else:
        order.retencion_detalle = det

    tiers = await get_approval_tiers_config(db, str(order.company_id))
    exposicion = Decimal(str(check.get("saldo_utilizado") or 0)) + order.total
    await create_approval_request(
        db,
        order.company_id,
        sale_id=None,
        order_id=order.id,
        customer_id=order.customer_id,
        credit_account_id=check.get("credit_account_id"),
        monto=order.total,
        limite_credito=check.get("limite_credito") or Decimal("0"),
        saldo_disponible=check.get("saldo_disponible") or Decimal("0"),
        motivo=codigo,
        detalle=det,
        nivel_requerido=compute_required_approval_level(exposicion, check.get("tipo_credito"), tiers),
    )


async def _actividades_a_la_bandeja(db: AsyncSession, order: SalesOrder) -> None:
    """El pedido retenido por actividades va a la misma bandeja que los de crédito, con todos sus motivos (02-06)."""
    if order.estado != "pendiente_aprobacion" or "actividades" not in (order.retencion_motivo or "") or not order.customer_id:
        return
    from api.src.credit_accounts.service import create_approval_request
    await create_approval_request(db, order.company_id, order_id=order.id, customer_id=order.customer_id, monto=order.total,
                                  motivo="actividades", detalle={"mensaje": mensaje_retencion(order)})


async def validar_plazo(db: AsyncSession, company_id, customer_id, condicion: str | None, plazo_dias: int,
                        libre: bool = False) -> None:
    """Regla 01-16: crédito a 8/15/30 días o al plazo propio del cliente; la oficina (`libre`) escribe cualquier plazo
    hasta 90 días, como en Pedidos.exe (32 y 45 días son de uso diario)."""
    if (condicion or "").lower() != "credito":
        raise ValueError("El plazo de pago solo aplica a pedidos a crédito")
    if plazo_dias in PLAZOS_DIAS or (libre and 1 <= plazo_dias <= PLAZO_MAX_OFICINA):
        return
    cuenta = None
    if customer_id:
        from api.src.credit_accounts.service import get_credit_account_by_customer
        cuenta = await get_credit_account_by_customer(db, str(company_id), str(customer_id))
    if not cuenta or plazo_dias <= 0 or plazo_dias != cuenta.dias_plazo:
        raise ValueError("Plazo no permitido: usar 8, 15, 30 o los días del cliente")


async def aplicar_actividades(db: AsyncSession, company_id, items: list[OrderItemInput],
                              precios: dict[uuid.UUID, Decimal]) -> tuple[list[OrderItemInput], list[dict], list[dict]]:
    """Descuento de la actividad que se eligió en cada línea (nunca se aplica una que nadie eligió: son acuerdos con
    clientes o canales puntuales). Devuelve las líneas con su descuento más las bonificadas, las actividades vigentes, y
    las que se pasan de su presupuesto (el pedido queda retenido, no se rechaza: el legacy las seguía vendiendo)."""
    from datetime import date

    from api.src.actividades.engine import evaluar
    from api.src.actividades.service import vigentes

    acts = await vigentes(db, company_id, hoy=date.today())
    por_id = {a["id"]: a for a in acts}
    for i in items:
        if i.actividad_id and str(i.actividad_id) not in por_id:
            raise ValueError("La actividad elegida ya no está vigente; volvé a elegirla")
    res = evaluar([{
        "product_id": str(i.product_id), "cantidad": i.cantidad,
        "precio": precios.get(i.product_id, i.precio_unitario), "costo": i.costo_unitario,
        "actividad_elegida": str(i.actividad_id) if i.actividad_id else None,
    } for i in items], acts)
    consumo: dict[str, Decimal] = {}
    for r in res:
        if r["actividad_id"]:
            consumo[r["actividad_id"]] = consumo.get(r["actividad_id"], Decimal("0")) + r["valor"]
    excedidas = [
        {"motivo": "presupuesto_insuficiente", "actividad_id": aid, "actividad": por_id[aid]["nombre"],
         "descuento": int(valor), "saldo": int(por_id[aid]["saldo"])}
        for aid, valor in consumo.items() if valor > por_id[aid]["saldo"]
    ]
    salida = [
        i.model_copy(update={"descuento_unitario": r["descuento_unitario"], "descuento_pct": Decimal("0")}) if i.actividad_id else i
        for i, r in zip(items, res)
    ]
    for b in res[len(items):]:
        pid = uuid.UUID(b["product_id"])
        base = next((i for i in items if i.product_id == pid), None)
        if base is None:
            raise ValueError(f"Agregá al pedido el producto que regala la actividad {por_id[b['actividad_id']]['nombre']}")
        precio = precios.get(pid, base.precio_unitario)
        salida.append(base.model_copy(update={
            "cantidad": b["cantidad"], "descuento_unitario": precio, "descuento_pct": Decimal("0"),
            "actividad_id": uuid.UUID(b["actividad_id"]),
        }))
    return salida, acts, excedidas


def _cantidades(items: list[OrderItemInput]) -> dict[uuid.UUID, Decimal]:
    q: dict[uuid.UUID, Decimal] = {}
    for i in items:
        q[i.product_id] = q.get(i.product_id, Decimal("0")) + Decimal(str(i.cantidad))
    return q


async def cotizar(db: AsyncSession, company_id, customer_id, warehouse_id, items: list[OrderItemInput]) -> dict:
    """Lo mismo que grabaría `create_order`, sin grabar ni reservar: precio del cliente, descuento, IVA incluido y disponible."""
    cant = _cantidades(items)
    prods = {p.id: p for p in (await db.execute(
        select(Product).where(Product.company_id == company_id, Product.id.in_(list(cant))))).scalars()}
    faltan = [str(p) for p in cant if p not in prods]
    if faltan:
        raise ValueError("Producto inexistente en el pedido")
    precios = await resolve_customer_product_prices(db, company_id, customer_id, cant)
    items = [i.model_copy(update={
        "iva_tasa": Decimal(str(prods[i.product_id].iva_tasa if prods[i.product_id].iva_tasa is not None else 10)),
        "costo_unitario": prods[i.product_id].costo_promedio,
        "precio_unitario": precios.get(i.product_id) or Decimal("0"),
    }) for i in items]
    aviso = None
    try:
        lineas, acts, excedidas = await aplicar_actividades(db, company_id, items, precios)
    except ValueError as e:
        aviso = str(e)
        lineas, acts, excedidas = await aplicar_actividades(
            db, company_id, [i.model_copy(update={"actividad_id": None}) for i in items], precios)
    disponible: dict[uuid.UUID, int] = {}
    if warehouse_id:
        for st in (await db.execute(select(Stock).where(
                Stock.warehouse_id == warehouse_id, Stock.product_id.in_(list(cant))))).scalars():
            disponible[st.product_id] = max(0, int(st.cantidad or 0) - int(st.cantidad_reservada or 0))
    out, iva_10, iva_5, total, bruto = [], Decimal(0), Decimal(0), Decimal(0), Decimal(0)
    for n, i in enumerate(lineas):
        t, p = _calculate_taxes(i.model_dump()), prods[i.product_id]
        iva_10 += t["iva_monto"] if i.iva_tasa == 10 else 0
        iva_5 += t["iva_monto"] if i.iva_tasa == 5 else 0
        total += t["total"]
        bruto += t["subtotal_bruto"]
        out.append({
            "product_id": str(i.product_id), "nombre": p.nombre, "sku": p.sku, "unidades_por_caja": p.unidades_por_caja,
            "cantidad": float(i.cantidad), "precio_unitario": int(t["precio_unitario"]),
            "descuento_unitario": int(i.descuento_unitario or 0), "iva_tasa": float(i.iva_tasa), "total": int(t["total"]),
            "actividad_id": str(i.actividad_id) if i.actividad_id else None, "bonificada": n >= len(items),
            "disponible": disponible.get(i.product_id, 0) if warehouse_id else None,
        })
    from datetime import date

    from api.src.actividades.service import usadas_por_clientes

    usadas = (await usadas_por_clientes(db, company_id, [customer_id], acts, date.today())).get(str(customer_id), [])
    opciones = []
    for a in acts:
        alcance = [p for p in cant if str(p) in set(a["producto_ids"])]
        metas = [t["desde"] for t in a["tramos"] if t.get("desde") is not None]
        if alcance and metas:
            lleva = sum(cant[p] for p in alcance)
            opciones.append({
                "id": a["id"], "nombre": a["nombre"], "tipo": a["tipo"], "product_ids": [str(p) for p in alcance],
                "meta": float(min(metas)), "lleva": float(lleva), "alcanza": lleva >= min(metas), "saldo": int(a["saldo"]), "usada": a["id"] in usadas,
            })
    return {
        "items": out, "subtotal": int(bruto), "descuento": int(bruto - total), "iva_10": int(iva_10), "iva_5": int(iva_5),
        "total": int(total), "plazo_cliente": await plazo_del_cliente(db, company_id, customer_id),
        "actividades": sorted(opciones, key=lambda o: (not o["usada"], not o["alcanza"], o["nombre"])), "aviso": aviso,
        "a_aprobacion": [f"La actividad {e['actividad']} supera su presupuesto" for e in excedidas],
    }


async def create_order(db: AsyncSession, data: SalesOrderCreate, plazo_libre: bool = False) -> SalesOrder:
    # Idempotencia por id determinístico (client_op_id) — regla 01-26
    if data.id is not None:
        existing = (await db.execute(select(SalesOrder).where(SalesOrder.id == data.id))).scalar_one_or_none()
        if existing:
            return existing

    plazo_dias, retencion_plazo, retencion_habilitacion = data.plazo_dias, None, None
    forma_pago = forma_de_pago(data.condicion, data.forma_pago)
    estricto = await permisos.regla_empresa(db, data.company_id, permisos.CONTROL_ESTRICTO)
    if estricto:
        plazo_dias, retencion_plazo = await controlar_plazo(
            db, data.company_id, data.customer_id, data.condicion, data.plazo_dias)
        if data.origen == "inteliforce":
            retencion_habilitacion = await controlar_habilitacion(db, data.customer_id, data.condicion)
    elif data.plazo_dias is not None:
        await validar_plazo(db, data.company_id, data.customer_id, data.condicion, data.plazo_dias, plazo_libre)

    # Agregar cantidades por producto para reserva y escalas por cantidad (01-02, 01-04)
    qty_by_product = _cantidades(data.items)

    # Precio de servidor por política y escala (01-03, 01-04)
    server_prices: dict[uuid.UUID, Decimal] = {}
    if data.usar_precios_servidor and data.customer_id and qty_by_product:
        server_prices = await resolve_customer_product_prices(db, data.company_id, data.customer_id, qty_by_product)
    if data.usar_precios_servidor and any(i.actividad_id for i in data.items):
        data.items, _, excedidas = await aplicar_actividades(db, data.company_id, data.items, server_prices)
        if excedidas:
            data.estado, data.retencion_motivo, data.retencion_detalle = "pendiente_aprobacion", "actividades", excedidas
        qty_by_product = _cantidades(data.items)

    # Lo que no alcanza queda esperando con el precio y el descuento de lo pedido (01-09)
    esperan: list[OrderItemInput] = []
    if data.faltantes_a_pendientes and data.warehouse_id and data.customer_id and qty_by_product:
        data.items, esperan = await separar_faltantes(db, data.warehouse_id, data.items)
        qty_by_product = _cantidades(data.items)

    # Reservar stock antes de grabar (no toca `stock.cantidad`)
    if data.warehouse_id and qty_by_product:
        await reserve_stock_for_order(db, data.warehouse_id, qty_by_product)

    numero = await generate_order_number(db, str(data.company_id))

    subtotal = Decimal("0")
    descuento_total = Decimal("0")
    base_gravada_10 = Decimal("0")
    base_gravada_5 = Decimal("0")
    base_exenta = Decimal("0")
    iva_10 = Decimal("0")
    iva_5 = Decimal("0")

    order = SalesOrder(
        id=data.id or uuid.uuid4(),
        company_id=data.company_id,
        branch_id=data.branch_id,
        warehouse_id=data.warehouse_id,
        customer_id=data.customer_id,
        numero=numero,
        estado=data.estado or "borrador",
        prioridad=data.prioridad,
        moneda=data.moneda,
        tipo_cambio=data.tipo_cambio,
        condicion=data.condicion,
        plazo_dias=plazo_dias,
        forma_pago=forma_pago,
        fecha_entrega_solicitada=data.fecha_entrega_solicitada,
        observaciones=data.observaciones,
        direccion_entrega=data.direccion_entrega,
        vendedor_id=data.vendedor_id,
        vendedor_codigo=data.vendedor_codigo,
        origen=data.origen or "oficina",
        client_op_id=data.client_op_id,
        latitud=data.latitud,
        longitud=data.longitud,
        precision_gps=data.precision_gps,
        distancia_m=data.distancia_m,
        retencion_motivo=data.retencion_motivo,
        retencion_detalle=data.retencion_detalle,
        user_id=data.user_id,
    )
    if esperan and not data.items:   # queda como constancia: nada para cargar ni para aprobar
        order.estado, order.retencion_motivo, order.retencion_detalle = "rechazado", None, None
        order.rechazado_motivo = "Sin mercadería: todo el pedido quedó pendiente"
    db.add(order)
    await db.flush()
    for i in esperan:
        db.add(OrderBacklog(
            company_id=order.company_id, order_id=order.id, customer_id=order.customer_id, warehouse_id=order.warehouse_id,
            vendedor_id=order.vendedor_id, vendedor_codigo=order.vendedor_codigo, condicion=order.condicion,
            plazo_dias=order.plazo_dias, forma_pago=order.forma_pago, product_id=i.product_id, cantidad=i.cantidad,
            precio_unitario=server_prices.get(i.product_id, i.precio_unitario), descuento_unitario=i.descuento_unitario or 0,
            actividad_id=i.actividad_id, costo_unitario=i.costo_unitario, iva_tasa=i.iva_tasa,
        ))

    for item_data in data.items:
        item_dict = item_data.model_dump()
        if item_data.product_id in server_prices:
            item_dict["precio_unitario"] = server_prices[item_data.product_id]
        taxes = _calculate_taxes(item_dict)

        item = SalesOrderItem(
            order_id=order.id,
            product_id=item_data.product_id,
            variant_id=item_data.variant_id,
            descripcion=item_data.descripcion,
            cantidad=item_data.cantidad,
            cantidad_pendiente=item_data.cantidad,
            precio_unitario=taxes["precio_unitario"],
            descuento_unitario=item_data.descuento_unitario or Decimal("0"),
            descuento_pct=item_data.descuento_pct,
            actividad_id=item_data.actividad_id,
            costo_unitario=item_data.costo_unitario,
            iva_tasa=item_data.iva_tasa,
            iva_monto=taxes["iva_monto"],
            total=taxes["total"],
        )
        db.add(item)

        subtotal += taxes["subtotal_bruto"]
        descuento_total += taxes["descuento_monto"]
        tasa = Decimal(str(item_data.iva_tasa))
        if tasa == Decimal("10"):
            base_gravada_10 += taxes["base"]
            iva_10 += taxes["iva_monto"]
        elif tasa == Decimal("5"):
            base_gravada_5 += taxes["base"]
            iva_5 += taxes["iva_monto"]
        else:
            base_exenta += taxes["base"]

    order.subtotal = subtotal
    order.descuento_total = descuento_total
    order.base_gravada_10 = base_gravada_10
    order.base_gravada_5 = base_gravada_5
    order.base_exenta = base_exenta
    order.iva_10 = iva_10
    order.iva_5 = iva_5
    order.total = subtotal - descuento_total

    # Control único de crédito y contado (reglas 02-01, 02-04, 02-06, 02-08, 05-15)
    # Si el pedido no pasa, queda retenido con reserva de stock intacta y entra a la cola de aprobación.
    if order.customer_id and data.items and (data.evaluar_credito or retencion_plazo or retencion_habilitacion):
        from api.src.credit_accounts.service import evaluate_credit_control
        check = await evaluate_credit_control(
            db, str(data.company_id), str(order.customer_id), order.condicion or "contado", order.total, excluir_pedido=order.id
        )
        if data.evaluar_credito and not check.get("ok"):
            codigo = check.get("codigo") or "credito"
            await _retener(db, order, codigo, {
                "codigo": codigo,
                "mensaje": check.get("mensaje") or "Retenido por control de crédito",
                "tipo_credito": check.get("tipo_credito"),
                "condicion": order.condicion,
            }, check)
        # La bandeja muestra un solo mensaje: que se vean todos los motivos.
        mensajes = [] if check.get("ok") or not data.evaluar_credito else [check.get("mensaje") or "Retenido por control de crédito"]
        for extra in filter(None, (retencion_habilitacion, retencion_plazo)):
            mensajes.append(extra["mensaje"])
            await _retener(db, order, extra["codigo"], {**extra, "mensaje": ". ".join(mensajes)}, check)

    if estricto:
        await _actividades_a_la_bandeja(db, order)

    # Como en el legacy, el pedido que pasa los controles queda listo para cargar (01-18, 03-01).
    # Con precio o descuento puesto a mano lo tiene que aprobar alguien.
    if estricto and data.estado is None and order.estado == "borrador":
        a_mano = any((i.descuento_unitario or i.descuento_pct) and not i.actividad_id for i in data.items)
        if order.customer_id and order.warehouse_id and not a_mano and all(i.product_id in server_prices for i in data.items):
            order.estado, order.fecha_aprobacion = "aprobado", datetime.now(timezone.utc)
        else:
            order.estado = "pendiente_aprobacion"

    await db.commit()
    await db.refresh(order)
    return order


async def get_order(db: AsyncSession, order_id: str) -> SalesOrder | None:
    result = await db.execute(select(SalesOrder).where(SalesOrder.id == uuid.UUID(order_id)))
    return result.scalar_one_or_none()


async def get_order_with_items(db: AsyncSession, order_id: str) -> dict | None:
    order = await get_order(db, order_id)
    if not order:
        return None
    items_result = await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))
    items = list(items_result.scalars().all())
    await _attach_customers(db, [order])

    product_ids = {item.product_id for item in items if item.product_id}
    products_by_id = {}
    if product_ids:
        prod_result = await db.execute(select(Product).where(Product.id.in_(product_ids)))
        products_by_id = {p.id: p for p in prod_result.scalars().all()}
    items_out = []
    for item in items:
        p = products_by_id.get(item.product_id)
        items_out.append({
            **{c.name: getattr(item, c.name) for c in item.__table__.columns},
            "product": {"id": p.id, "nombre": p.nombre, "sku": p.sku} if p else None,
        })

    return {
        **{c.name: getattr(order, c.name) for c in order.__table__.columns},
        "customer": order.customer,
        "items": items_out,
    }


async def list_orders(
    db: AsyncSession,
    company_id: str,
    customer_id: str | None = None,
    estado: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[SalesOrder]:
    query = select(SalesOrder).where(SalesOrder.company_id == company_id)
    if customer_id:
        query = query.where(SalesOrder.customer_id == customer_id)
    if estado:
        query = query.where(SalesOrder.estado == estado)
    query = query.order_by(SalesOrder.fecha.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    orders = list(result.scalars().all())
    await _attach_customers(db, orders)
    return orders


async def update_order(db: AsyncSession, order_id: str, data: SalesOrderUpdate, plazo_libre: bool = False) -> SalesOrder | None:
    order = await get_order(db, order_id)
    if not order or order.estado not in ("borrador", "pendiente_aprobacion"):
        return None

    if data.customer_id is not None:
        order.customer_id = data.customer_id
    if data.forma_pago is not None:
        order.forma_pago = forma_de_pago(order.condicion, data.forma_pago)
    retencion_plazo = None
    if data.plazo_dias is not None or data.customer_id is not None:
        if await permisos.regla_empresa(db, order.company_id, permisos.CONTROL_ESTRICTO):
            # Al cambiar de cliente sin escribir plazo, vale el registrado del cliente nuevo.
            order.plazo_dias, retencion_plazo = await controlar_plazo(
                db, order.company_id, order.customer_id, order.condicion, data.plazo_dias)
        elif data.plazo_dias is not None:
            await validar_plazo(db, order.company_id, order.customer_id, order.condicion, data.plazo_dias, plazo_libre)
            order.plazo_dias = data.plazo_dias
    if data.fecha_entrega_solicitada is not None:
        order.fecha_entrega_solicitada = data.fecha_entrega_solicitada
    if data.prioridad is not None:
        order.prioridad = data.prioridad
    if data.observaciones is not None:
        order.observaciones = data.observaciones
    if data.direccion_entrega is not None:
        order.direccion_entrega = data.direccion_entrega

    if data.items is not None:
        if any(i.actividad_id for i in data.items):
            data.items, _, excedidas = await aplicar_actividades(db, order.company_id, data.items, {})
            if excedidas:
                order.estado = "pendiente_aprobacion"
                motivos = [m.strip() for m in (order.retencion_motivo or "").split(",") if m.strip()]
                if "actividades" not in motivos:
                    order.retencion_motivo = ", ".join([*motivos, "actividades"])
                previo = order.retencion_detalle
                order.retencion_detalle = {**previo, "actividades": excedidas} if isinstance(previo, dict) else excedidas
        await release_stock_for_order(db, order)
        if order.warehouse_id:
            await reserve_stock_for_order(db, order.warehouse_id, _cantidades(data.items))
        existing = await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))
        for item in existing.scalars().all():
            await db.delete(item)

        subtotal = descuento_total = base_gravada_10 = base_gravada_5 = base_exenta = iva_10 = iva_5 = Decimal("0")
        for item_data in data.items:
            taxes = _calculate_taxes(item_data.model_dump())
            item = SalesOrderItem(
                order_id=order.id, product_id=item_data.product_id, variant_id=item_data.variant_id,
                descripcion=item_data.descripcion, cantidad=item_data.cantidad, cantidad_pendiente=item_data.cantidad,
                precio_unitario=taxes["precio_unitario"], descuento_pct=item_data.descuento_pct,
                descuento_unitario=item_data.descuento_unitario or Decimal("0"), actividad_id=item_data.actividad_id,
                costo_unitario=item_data.costo_unitario,
                iva_tasa=item_data.iva_tasa, iva_monto=taxes["iva_monto"], total=taxes["total"],
            )
            db.add(item)
            subtotal += taxes["subtotal_bruto"]
            descuento_total += taxes["descuento_monto"]
            tasa = Decimal(str(item_data.iva_tasa))
            if tasa == Decimal("10"):
                base_gravada_10 += taxes["base"]; iva_10 += taxes["iva_monto"]
            elif tasa == Decimal("5"):
                base_gravada_5 += taxes["base"]; iva_5 += taxes["iva_monto"]
            else:
                base_exenta += taxes["base"]

        order.subtotal = subtotal
        order.descuento_total = descuento_total
        order.base_gravada_10 = base_gravada_10
        order.base_gravada_5 = base_gravada_5
        order.base_exenta = base_exenta
        order.iva_10 = iva_10
        order.iva_5 = iva_5
        order.total = subtotal - descuento_total

    estricto = await permisos.regla_empresa(db, order.company_id, permisos.CONTROL_ESTRICTO)
    recontrolar = estricto and order.customer_id and (data.items is not None or data.customer_id is not None)
    if retencion_plazo or recontrolar:
        from api.src.credit_accounts.service import evaluate_credit_control
        # El propio pedido ya cuenta entre los abiertos: se descuenta para no sumarlo dos veces.
        check = await evaluate_credit_control(
            db, str(order.company_id), str(order.customer_id), order.condicion or "contado", order.total, excluir_pedido=order.id)
        mensajes = []
        if recontrolar and not check.get("ok"):
            codigo = check.get("codigo") or "credito"
            mensajes.append(check.get("mensaje") or "Retenido por control de crédito")
            await _retener(db, order, codigo, {"codigo": codigo, "mensaje": mensajes[0], "tipo_credito": check.get("tipo_credito"),
                                               "condicion": order.condicion}, check)
        if retencion_plazo:
            mensajes.append(retencion_plazo["mensaje"])
            await _retener(db, order, "plazo", {**retencion_plazo, "mensaje": ". ".join(mensajes)}, check)
    if estricto:
        await _actividades_a_la_bandeja(db, order)
        solicitud = await permisos.solicitud_de_credito(db, order.id)
        if solicitud is not None:
            solicitud.monto, solicitud.customer_id = order.total, order.customer_id

    order.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(order)
    return order


ORDER_FLOWS = {
    "borrador": ["pendiente_aprobacion", "cancelado"],
    "pendiente_aprobacion": ["aprobado", "rechazado", "borrador"],
    "aprobado": ["en_preparacion", "cancelado"],
    "rechazado": ["borrador", "cancelado"],
    "en_preparacion": ["listo", "cancelado"],
    "listo": ["facturado", "cancelado"],
    "facturado": ["completado", "cancelado"],
    "completado": [],
    "cancelado": [],
}


async def change_order_status(
    db: AsyncSession, order_id: str, estado: str, motivo: str | None = None, aprobado_por: str | None = None
) -> SalesOrder | None:
    order = await get_order(db, order_id)
    if not order:
        return None

    allowed = ORDER_FLOWS.get(order.estado, [])
    if estado not in allowed:
        return None

    prev_estado = order.estado
    if estado in ("cancelado", "rechazado", "facturado") and prev_estado in RESERVED_STATES:
        await release_stock_for_order(db, order)
    if prev_estado == "rechazado" and estado in RESERVED_STATES and order.warehouse_id:
        # Al rechazarlo se soltó la mercadería: para volver a trabajarlo hay que apartarla otra vez.
        lineas = (await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))).scalars().all()
        await reserve_stock_for_order(db, order.warehouse_id, _cantidades(lineas))

    order.estado = estado
    if estado == "aprobado":
        order.aprobado_por = uuid.UUID(aprobado_por) if aprobado_por else None
        order.fecha_aprobacion = datetime.now(timezone.utc)
    if estado == "rechazado" and motivo:
        order.rechazado_motivo = motivo
    if estado == "pendiente_aprobacion":
        # Rechazado, corregido y enviado otra vez: vuelve a la bandeja.
        solicitud = await permisos.solicitud_de_credito(db, order.id)
        if solicitud is not None and solicitud.estado == "rechazado":
            solicitud.estado, solicitud.rechazado_por, solicitud.rechazado_at, solicitud.rechazado_motivo = "pendiente", None, None, None
    if estado == "facturado":
        for item in order.items:
            item.cantidad_facturada = item.cantidad
            item.cantidad_pendiente = Decimal("0")
    if estado == "completado":
        for item in order.items:
            item.cantidad_entregada = item.cantidad

    order.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(order)
    return order


async def reabrir_pedido(db: AsyncSession, sale) -> None:
    """Regla 03-22: anulada la factura, su pedido vuelve a «aprobado» con la mercadería apartada y sale del viaje, para
    corregirlo y facturarlo en otra carga. Si ya no alcanza la mercadería queda rechazado, con el motivo."""
    order = (await db.execute(
        select(SalesOrder).where(SalesOrder.sale_id == sale.id, SalesOrder.company_id == sale.company_id).with_for_update()
    )).scalar_one_or_none()
    if order is None:
        return
    lineas = (await db.execute(select(SalesOrderItem).where(SalesOrderItem.order_id == order.id))).scalars().all()
    order.sale_id, order.estado = None, "aprobado"
    for li in lineas:
        li.cantidad_facturada, li.cantidad_pendiente = Decimal("0"), li.cantidad
    if order.warehouse_id:
        try:
            await reserve_stock_for_order(db, order.warehouse_id, _cantidades(lineas))
        except ValueError as e:
            order.estado, order.rechazado_motivo = "rechazado", f"Se anuló su factura {sale.factura_numero or sale.numero}. {e}"
    order.updated_at = datetime.now(timezone.utc)
    if sale.trip_id:
        await db.execute(text("DELETE FROM trip_stops WHERE trip_id = :t AND sales_order_id = :o AND estado = 'pendiente'"),
                         {"t": sale.trip_id, "o": order.id})
        await db.execute(text("""
            UPDATE trips SET total_monto = GREATEST(total_monto - :m, 0), peso_total_kg = GREATEST(peso_total_kg - (
                SELECT COALESCE(SUM(i.cantidad * COALESCE(p.peso_kg, 0)), 0) FROM sales_order_items i JOIN products p ON p.id = i.product_id
                WHERE i.order_id = :o), 0) WHERE id = :t"""), {"m": sale.total or 0, "o": order.id, "t": sale.trip_id})
        await db.execute(text("UPDATE route_sessions SET monto_a_rendir = GREATEST(monto_a_rendir - :m, 0) WHERE id = :s"),
                         {"m": sale.total or 0, "s": sale.route_session_id})
    await db.flush()


async def carga_del_pedido(db: AsyncSession, order_id) -> str | None:
    """Patente del viaje activo que lleva el pedido, si hay."""
    from api.src.viajes.models import Trip, TripStop
    return (await db.execute(select(Trip.patente).join(TripStop, TripStop.trip_id == Trip.id)
            .where(TripStop.sales_order_id == order_id, Trip.estado != "cancelado").limit(1))).scalar_one_or_none()


async def approve_order(db: AsyncSession, order_id: str, aprobado_por: str) -> SalesOrder | None:
    order = await get_order(db, order_id)
    if not order or order.estado != "pendiente_aprobacion":
        return None
    order.estado = "aprobado"
    order.aprobado_por = uuid.UUID(aprobado_por) if isinstance(aprobado_por, str) else aprobado_por
    order.fecha_aprobacion = datetime.now(timezone.utc)
    order.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(order)
    return order


async def list_faltantes(db: AsyncSession, company_id: str, warehouse_id: str | None = None, todo: bool = False) -> list[dict]:
    """Regla 02-18: lo pedido y sin facturar contra la existencia de cada depósito. Con `todo`, también lo que alcanza."""
    filas = (await db.execute(text("""
        WITH pedido AS (
            SELECT o.warehouse_id, i.product_id, SUM(CEIL(i.cantidad))::bigint AS pedido, COUNT(DISTINCT o.id)::int AS pedidos
            FROM sales_orders o JOIN sales_order_items i ON i.order_id = o.id
            WHERE o.company_id = :c AND o.estado = ANY(:e) AND o.warehouse_id IS NOT NULL AND (CAST(:w AS uuid) IS NULL OR o.warehouse_id = CAST(:w AS uuid))
            GROUP BY 1, 2)
        SELECT p.warehouse_id::text, w.nombre AS deposito, p.product_id::text, pr.sku, pr.nombre, p.pedido, p.pedidos,
               COALESCE(s.cantidad, 0)::bigint AS existencia, COALESCE(s.cantidad_reservada, 0)::bigint AS reservado,
               GREATEST(p.pedido - GREATEST(COALESCE(s.cantidad, 0), 0), 0)::bigint AS faltante
        FROM pedido p JOIN products pr ON pr.id = p.product_id JOIN warehouses w ON w.id = p.warehouse_id
        LEFT JOIN stock s ON s.product_id = p.product_id AND s.warehouse_id = p.warehouse_id
        ORDER BY faltante DESC, p.pedido DESC, pr.sku"""),
        {"c": str(company_id), "e": list(RESERVED_STATES), "w": warehouse_id or None})).mappings().all()
    filas = [dict(f) for f in filas if todo or f["faltante"] > 0]
    cortos = [f["product_id"] for f in filas if f["faltante"] > 0]
    quien: dict[tuple, list] = {}
    if cortos:
        for r in (await db.execute(text("""
            SELECT o.warehouse_id::text AS w, i.product_id::text AS p, o.numero, o.estado, k.razon_social AS cliente, SUM(CEIL(i.cantidad))::bigint AS cantidad
            FROM sales_orders o JOIN sales_order_items i ON i.order_id = o.id LEFT JOIN customers k ON k.id = o.customer_id
            WHERE o.company_id = :c AND o.estado = ANY(:e) AND i.product_id = ANY(CAST(:p AS uuid[]))
            GROUP BY 1, 2, 3, 4, 5, o.created_at ORDER BY o.created_at"""), {"c": str(company_id), "e": list(RESERVED_STATES), "p": cortos})).mappings():
            quien.setdefault((r["w"], r["p"]), []).append({k: r[k] for k in ("numero", "estado", "cliente", "cantidad")})
    for f in filas:
        f["detalle"] = quien.get((f["warehouse_id"], f["product_id"]), []) if f["faltante"] > 0 else []
    return filas


DIAS_PENDIENTE = 30


async def pendientes_del_pedido(db: AsyncSession, order_id) -> list[str]:
    """Lo que quedó esperando de un pedido, para contárselo al vendedor."""
    filas = await db.execute(
        select(OrderBacklog.cantidad, Product.nombre).join(Product, Product.id == OrderBacklog.product_id)
        .where(OrderBacklog.order_id == order_id).order_by(Product.nombre))
    return [f"{float(c):g} {n}" for c, n in filas.all()]


async def list_pendientes(db: AsyncSession, company_id: str) -> list[dict]:
    """Regla 01-09: lo que espera mercadería, hasta 30 días; después deja de mostrarse, como en el legacy."""
    filas = (await db.execute(text("""
        SELECT b.id::text, b.fecha, b.customer_id::text, k.codigo_legacy AS cliente_codigo, k.razon_social AS cliente, b.vendedor_codigo,
               b.condicion, b.plazo_dias, b.forma_pago, b.warehouse_id::text, w.nombre AS deposito, b.product_id::text, p.sku, p.nombre,
               b.cantidad::float, b.precio_unitario::float, b.descuento_unitario::float, o.numero AS pedido,
               GREATEST(COALESCE(s.cantidad, 0) - COALESCE(s.cantidad_reservada, 0), 0)::int AS disponible
        FROM order_backlog b JOIN customers k ON k.id = b.customer_id JOIN products p ON p.id = b.product_id JOIN warehouses w ON w.id = b.warehouse_id
        LEFT JOIN stock s ON s.product_id = b.product_id AND s.warehouse_id = b.warehouse_id
        LEFT JOIN sales_orders o ON o.id = b.order_id
        WHERE b.company_id = :c AND b.estado = 'pendiente'
          AND (b.fecha AT TIME ZONE 'America/Asuncion')::date >= (now() AT TIME ZONE 'America/Asuncion')::date - CAST(:d AS int)
        ORDER BY k.razon_social, b.fecha, p.nombre"""), {"c": str(company_id), "d": DIAS_PENDIENTE})).mappings().all()
    return [dict(f) for f in filas]


async def _tomar_pendientes(db: AsyncSession, company_id, ids: list[uuid.UUID]) -> list[OrderBacklog]:
    filas = list((await db.execute(
        select(OrderBacklog).where(OrderBacklog.company_id == company_id, OrderBacklog.id.in_(ids), OrderBacklog.estado == "pendiente")
        .order_by(OrderBacklog.id).with_for_update())).scalars().all())
    if len(filas) != len(set(ids)):
        raise ValueError("Alguna de esas líneas ya no está pendiente; actualizá la lista")
    return filas


async def quitar_pendientes(db: AsyncSession, company_id, ids: list[uuid.UUID], user_id) -> int:
    filas = await _tomar_pendientes(db, company_id, ids)
    for f in filas:
        f.estado, f.resuelto_por, f.resuelto_en = "quitado", user_id, datetime.now(timezone.utc)
    await db.commit()
    return len(filas)


async def reincorporar_pendientes(db: AsyncSession, company_id, ids: list[uuid.UUID], user_id) -> SalesOrder:
    """Las líneas elegidas de un cliente vuelven a ser un pedido, con el precio y el descuento que ya tenían."""
    from api.src.inventory.models import Warehouse

    filas = await _tomar_pendientes(db, company_id, ids)
    if len({(f.customer_id, f.warehouse_id, f.condicion, f.plazo_dias) for f in filas}) > 1:
        raise ValueError("Elegí líneas de un solo cliente, con el mismo depósito y el mismo plazo")
    f0 = filas[0]
    deposito = await db.get(Warehouse, f0.warehouse_id)
    # Antes de create_order, que cierra la transacción: el pedido y las líneas resueltas se guardan juntos.
    for f in filas:
        f.estado, f.resuelto_por, f.resuelto_en = "reincorporado", user_id, datetime.now(timezone.utc)
    pedido = await create_order(db, SalesOrderCreate(
        company_id=company_id, branch_id=deposito.branch_id if deposito else None, warehouse_id=f0.warehouse_id,
        customer_id=f0.customer_id, condicion=f0.condicion, plazo_dias=f0.plazo_dias, forma_pago=f0.forma_pago,
        vendedor_id=f0.vendedor_id, vendedor_codigo=f0.vendedor_codigo, user_id=user_id, origen="pendientes",
        observaciones="Mercadería que había quedado pendiente", estado="aprobado", usar_precios_servidor=False,
        items=[OrderItemInput(product_id=f.product_id, cantidad=f.cantidad, precio_unitario=f.precio_unitario,
                              descuento_unitario=f.descuento_unitario, actividad_id=f.actividad_id,
                              costo_unitario=f.costo_unitario, iva_tasa=f.iva_tasa) for f in filas],
    ))
    await db.execute(update(OrderBacklog).where(OrderBacklog.id.in_(ids)).values(nuevo_order_id=pedido.id))
    await db.commit()
    await db.refresh(pedido)
    return pedido


async def get_orders_kpi(db: AsyncSession, company_id: str) -> dict:
    """Totales del mes en curso; lo pendiente y lo que esta en curso se cuenta sin limite de fecha.
    Las facturas del legacy que se copian como pedido para armar los viajes (legacy_viaje) no son otro pedido."""
    ahora = datetime.now(ZoneInfo("America/Asuncion"))
    del_mes = SalesOrder.fecha >= ahora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    abiertos = ("borrador", "pendiente_aprobacion", "aprobado", "en_preparacion", "listo")
    result = await db.execute(
        select(
            func.count(SalesOrder.id).filter(del_mes),
            func.count(SalesOrder.id).filter(SalesOrder.estado.in_(abiertos[:2])),
            func.count(SalesOrder.id).filter(SalesOrder.estado.in_(abiertos[2:])),
            func.count(SalesOrder.id).filter(del_mes, SalesOrder.estado.in_(("completado", "facturado"))),
            func.count(SalesOrder.id).filter(del_mes, SalesOrder.estado.in_(("cancelado", "rechazado"))),
            func.coalesce(func.sum(SalesOrder.total).filter(del_mes, SalesOrder.estado.notin_(("cancelado", "rechazado"))), 0),
        ).where(SalesOrder.company_id == company_id, SalesOrder.origen.is_distinct_from("legacy_viaje"), or_(del_mes, SalesOrder.estado.in_(abiertos)))
    )
    total, pendientes, en_curso, completados, cancelados, total_monto = result.one()
    return {
        "total": total,
        "pendientes": pendientes,
        "en_curso": en_curso,
        "completados": completados,
        "cancelados": cancelados,
        "total_monto": int(total_monto),
    }
