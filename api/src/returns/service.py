from api.src.common.money import gs, iva_incluido
from decimal import Decimal
from datetime import date, datetime, timezone
import math
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import select, func, or_, text
from sqlalchemy.ext.asyncio import AsyncSession

import re

from api.src.returns.models import Return, ReturnItem
from api.src.integrated_finance import libro
from api.src.sales_orders.permisos import CONTROL_ESTRICTO, regla_empresa
from api.src.returns.schemas import ReturnCreate, ReturnApprove
from api.src.inventory.models import Stock, InventoryMovement
from api.src.products.models import Product
from api.src.customers.models import Customer
from api.src.sales.models import Sale, SaleItem, SalePayment
from api.src.accounts_receivable.models import Account
from api.src.credit_accounts.models import CreditAccount, CreditMovement
from api.src.fiscal.models import NotaCreditoDebito, PuntoEmisionSecuencia
from api.src.sifen.models import SifenTimbrado
from api.src.fiscal.service import reserve_fiscal_invoice_number, TimbradoAgotadoError, TimbradoVencidoError

NUMERO_FISCAL_RE = re.compile(r"^(\d{3})-(\d{3})-(\d+)$")


RETURN_MOTIVOS = [
    "no_es_su_pedido", "faltante", "corto_vencimiento", "sin_dinero",
    "pvd_cerrado", "acuerdo_comercial", "promocion_2x1", "diferencia_precio",
    "averia_transporte", "vencido", "devolucion_parcial", "devolucion_total",
    "producto_defectuoso", "producto_equivocado", "vencimiento",
    "dano_transporte", "cliente_insatisfecho", "error_venta",
    "devolucion_voluntaria", "garantia", "otro",
]


async def catalogo_motivos(db: AsyncSession, company_id) -> list[dict]:
    """Los motivos de la empresa con su marca (03-18). Sin catalogo propio, la lista general, que sirve para ambos."""
    filas = (await db.execute(text("""SELECT codigo, nombre, es_descuento FROM return_reasons
        WHERE company_id = :c AND activo ORDER BY es_descuento, nombre"""), {"c": str(company_id)})).mappings().all()
    return [dict(f) for f in filas] or [{"codigo": m, "nombre": None, "es_descuento": None} for m in RETURN_MOTIVOS]


async def validar_motivo(db: AsyncSession, data: ReturnCreate) -> None:
    descuento = bool(data.es_descuento or (data.tipo or "").lower() in ("descuento", "ajuste_financiero"))
    motivos = {m["codigo"]: m for m in await catalogo_motivos(db, data.company_id)}
    if not any(m["nombre"] for m in motivos.values()):
        return
    m = motivos.get(data.motivo)
    if not m:
        raise ValueError("Elegí un motivo de la lista")
    if m["es_descuento"] != descuento:
        raise ValueError(f"«{m['nombre']}» es un motivo de {'descuento' if m['es_descuento'] else 'devolución de mercadería'}")


async def notas_por_motivo(db: AsyncSession, company_id, desde: date, hasta: date) -> list[dict]:
    """Notas de credito aprobadas entre dos dias, por motivo (03-18)."""
    r = await db.execute(text("""
        SELECT r.motivo AS codigo, COALESCE(max(m.nombre), CASE WHEN r.motivo <> 'otro' THEN r.motivo END) AS nombre,
               r.es_descuento, count(*) AS cantidad, COALESCE(sum(r.total), 0)::bigint AS total
        FROM returns r LEFT JOIN return_reasons m ON m.company_id = r.company_id AND m.codigo = r.motivo
        WHERE r.company_id = :c AND r.estado = 'aprobado'
          AND r.fecha >= (CAST(:d AS date)::timestamp AT TIME ZONE 'America/Asuncion')
          AND r.fecha < ((CAST(:h AS date) + 1)::timestamp AT TIME ZONE 'America/Asuncion')
        GROUP BY r.motivo, r.es_descuento ORDER BY total DESC
    """), {"c": str(company_id), "d": desde, "h": hasta})
    return [dict(f) for f in r.mappings().all()]


RETURN_CONDITIONS = ["buen_estado", "defectuoso", "danado", "vencido", "incompleto"]


async def _get_returns_max_hours(db: AsyncSession, company_id) -> float:
    """Regla 03-17: 48h por defecto (Supermercado); Distribuidora configura 0 (sin tope)."""
    res = await db.execute(
        text("SELECT config->>'returns_max_hours' FROM companies WHERE id = :cid"),
        {"cid": str(company_id)},
    )
    raw = res.scalar_one_or_none()
    if raw is None or str(raw).strip() == "":
        return 48.0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 48.0


def _extract_punto_emision_from_sale(sale) -> str | None:
    """Regla 03-16: extrae punto de emisión de factura EEE-PPP-NNNNNNN o legacy 15 dígitos."""
    for candidate in (getattr(sale, "numero", None), getattr(sale, "factura_numero", None)):
        if not candidate:
            continue
        s = str(candidate).strip()
        m = NUMERO_FISCAL_RE.match(s)
        if m:
            return m.group(2)
        if len(s) == 15 and s.isdigit():
            return s[5:8]
    return None


async def generate_return_number(db: AsyncSession, company_id: str) -> str:
    date_part = datetime.now(ZoneInfo("America/Asuncion")).strftime("%Y%m%d")
    # Dos a la vez no pueden tomar el mismo número: la segunda espera a que termine la primera
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"devolucion:{company_id}"})
    # Solo las propias: las del sistema anterior son "NC288268" y no tienen correlativo.
    result = await db.execute(
        select(Return).where(Return.company_id == company_id, Return.numero.like("DEV-%"))
        .order_by(Return.numero.desc()).limit(1)
    )
    last = result.scalar_one_or_none()
    seq = int(last.numero.split("-")[-1]) + 1 if last else 1
    return f"DEV-{date_part}-{seq:06d}"


async def _acreditado(db: AsyncSession, sale_id) -> dict[str, tuple[Decimal, Decimal]]:
    """Por linea de la factura: (cantidad devuelta, monto acreditado) de las notas pendientes o aprobadas.
    Con control estricto las notas por descuento no gastan cantidad, y las que no apuntan a una linea de la
    factura (las notas del sistema anterior: vacias, o con la linea de la propia nota) se reparten por producto."""
    filas = (await db.execute(
        select(Return.company_id, Return.es_descuento, ReturnItem.sale_item_id, ReturnItem.product_id,
               func.coalesce(func.sum(ReturnItem.cantidad), 0), func.coalesce(func.sum(ReturnItem.total), 0))
        .join(Return, Return.id == ReturnItem.return_id)
        .where(Return.sale_id == sale_id, Return.estado.in_(["pendiente", "aprobado"]))
        .group_by(Return.company_id, Return.es_descuento, ReturnItem.sale_item_id, ReturnItem.product_id)
    )).all()
    estricto = bool(filas) and await regla_empresa(db, filas[0][0], CONTROL_ESTRICTO)
    lineas = (await db.execute(
        select(SaleItem.id, SaleItem.product_id, SaleItem.cantidad)
        .where(SaleItem.sale_id == sale_id).order_by(SaleItem.created_at, SaleItem.id)
    )).all() if estricto else []
    propias = {l[0] for l in lineas}
    r: dict[str, tuple[Decimal, Decimal]] = {}

    def sumar(sid, cant, monto):
        a = r.get(sid, (Decimal(0), Decimal(0)))
        r[sid] = (a[0] + cant, a[1] + monto)

    sueltas: dict = {}
    for _, descuento, sid, pid, cant, monto in filas:
        cant, monto = Decimal(str(cant)), Decimal(str(monto))
        if estricto and descuento:
            continue
        if sid is not None and (not estricto or sid in propias):
            sumar(str(sid), cant, monto)
        elif estricto:
            a = sueltas.get(pid, (Decimal(0), Decimal(0)))
            sueltas[pid] = (a[0] + cant, a[1] + monto)
    if sueltas:
        for lid, pid, vendida in lineas:
            resta, monto = sueltas.get(pid, (Decimal(0), Decimal(0)))
            toma = min(resta, Decimal(str(vendida)) - r.get(str(lid), (Decimal(0),))[0])
            if toma <= 0:
                continue
            parte = monto if toma == resta else gs(monto * toma / resta)
            sumar(str(lid), toma, parte)
            sueltas[pid] = (resta - toma, monto - parte)
    return r


async def get_returned_quantities(db: AsyncSession, sale_id) -> dict[str, Decimal]:
    """Cuanto ya se devolvio de cada sale_item de una venta, sumando solo
    devoluciones pendientes o aprobadas (una rechazada no bloquea nada --
    libera la cantidad de nuevo). Es la fuente unica de verdad para no
    permitir devolver dos veces el mismo item, tanto al crear una devolucion
    nueva como al mostrar cuanto queda disponible en la pantalla de caja."""
    return {sid: cant for sid, (cant, _) in (await _acreditado(db, sale_id)).items()}


async def _deuda_a_aplicar(db: AsyncSession, company_id, customer_id, route_session_id, sale, destino_id) -> tuple[Sale, Decimal]:
    """Factura de esta caja cuya deuda baja con una nota de otra factura del mismo cliente (05-03), y lo que se debe de ella."""
    destino = (await db.execute(select(Sale).where(Sale.id == destino_id, Sale.company_id == company_id))).scalar_one_or_none()
    if not destino or not route_session_id or str(destino.route_session_id) != str(route_session_id):
        raise ValueError("La factura en la que se descuenta la nota tiene que ser de esta caja")
    if str(destino.customer_id) != str(customer_id):
        raise ValueError("La nota solo se descuenta en una factura del mismo cliente")
    if not sale or str(sale.route_session_id) == str(route_session_id):
        raise ValueError("Una nota de una factura de esta caja ya baja su propia deuda")
    cuentas = (await db.execute(select(Account).where(Account.sale_id == destino.id).with_for_update())).scalars().all()
    return destino, sum((Decimal(str(a.saldo_pendiente or 0)) for a in cuentas if a.estado != "anulado"), Decimal("0"))


async def create_return(db: AsyncSession, data: ReturnCreate) -> Return:
    numero = await generate_return_number(db, str(data.company_id))

    es_descuento = bool(data.es_descuento or (data.tipo or "").lower() in ("descuento", "ajuste_financiero"))
    subtotal = Decimal("0")
    iva_10 = Decimal("0")
    iva_5 = Decimal("0")
    total = Decimal("0")

    sale_obj = None
    if data.sale_id:
        # con la fila tomada: dos notas a la vez no se reparten el mismo saldo
        sale_res = await db.execute(select(Sale).where(Sale.id == data.sale_id).with_for_update())
        sale_obj = sale_res.scalar_one_or_none()
        if sale_obj and sale_obj.tipo_comprobante == "notacredito":
            raise ValueError("Eso es una nota de crédito: elegí la factura")
        if sale_obj and sale_obj.fecha:
            max_hours = await _get_returns_max_hours(db, data.company_id)
            if max_hours > 0:
                sale_date = sale_obj.fecha
                if sale_date.tzinfo is None:
                    sale_date = sale_date.replace(tzinfo=timezone.utc)
                horas_pasadas = (datetime.now(timezone.utc) - sale_date).total_seconds() / 3600.0
                if horas_pasadas > max_hours:
                    raise ValueError(
                        f"La factura original {sale_obj.numero or ''} fue emitida el {sale_date.strftime('%d/%m/%Y %H:%M')}. "
                        f"La política comercial permite devoluciones únicamente hasta {int(max_hours)} horas posteriores a la compra (han transcurrido {int(horas_pasadas)} horas)."
                    )

    if data.aplicar_a_sale_id:
        _, deuda = await _deuda_a_aplicar(db, data.company_id, data.customer_id or (sale_obj.customer_id if sale_obj else None),
                                          data.route_session_id, sale_obj, data.aplicar_a_sale_id)
        if deuda <= 0:
            raise ValueError("Esa factura no tiene deuda firmada de la que descontar la nota")

    return_obj = Return(
        company_id=data.company_id,
        branch_id=data.branch_id or (sale_obj.branch_id if sale_obj else None),
        sale_id=data.sale_id,
        customer_id=data.customer_id or (sale_obj.customer_id if sale_obj else None),
        numero=numero,
        tipo="descuento" if es_descuento else data.tipo,
        motivo=data.motivo,
        motivo_detalle=data.motivo_detalle,
        estado="pendiente",
        moneda=data.moneda,
        tipo_cambio=data.tipo_cambio,
        observaciones=data.observaciones,
        warehouse_id=data.warehouse_id or (sale_obj.warehouse_id if sale_obj else None),
        vendedor_codigo=data.vendedor_codigo or (getattr(sale_obj, "vendedor_codigo", None) if sale_obj else None),
        vendedor_nombre=getattr(sale_obj, "vendedor_nombre", None) if sale_obj else None,
        es_descuento=es_descuento,
        route_session_id=data.route_session_id or (getattr(sale_obj, "route_session_id", None) if sale_obj else None),
        aplicar_a_sale_id=data.aplicar_a_sale_id,
        user_id=data.user_id,
    )
    db.add(return_obj)
    await db.flush()

    control = False
    tope_linea: dict[int, Decimal] = {}
    # ── Anti doble-devolucion (cuando hay ítems físicos) ──────────────────
    if data.sale_id and data.items:
        control = await regla_empresa(db, data.company_id, CONTROL_ESTRICTO)
        if control and not es_descuento and not return_obj.warehouse_id:
            raise ValueError("La factura no tiene depósito: indicá a cuál vuelve la mercadería")
    if data.sale_id and data.items and not (control and es_descuento):
        acreditado = await _acreditado(db, data.sale_id)
        ya_devuelto = {k: v[0] for k, v in acreditado.items()}
        sale_items_result = await db.execute(select(SaleItem).where(SaleItem.sale_id == data.sale_id))
        lineas = {str(si.id): si for si in sale_items_result.scalars().all()}
        original_qty = {k: Decimal(str(si.cantidad)) for k, si in lineas.items()}

        for item_data in data.items:
            solicitado = Decimal(str(item_data.cantidad))
            if control and str(item_data.sale_item_id) not in lineas:
                mismas = [si for si in lineas.values() if si.product_id == item_data.product_id]
                if not mismas:
                    raise ValueError(f"{item_data.descripcion or 'El producto'} no está en la factura original")
                libre = lambda si: original_qty[str(si.id)] - ya_devuelto.get(str(si.id), Decimal(0))
                item_data.sale_item_id = next((si for si in mismas if libre(si) >= solicitado), max(mismas, key=libre)).id
            if not item_data.sale_item_id:
                continue
            sid = str(item_data.sale_item_id)
            if sid not in original_qty:
                continue
            disponible = original_qty[sid] - ya_devuelto.get(sid, Decimal("0"))
            if solicitado > disponible:
                desc = item_data.descripcion or "este ítem"
                raise ValueError(
                    f"{desc}: ya se devolvió {ya_devuelto.get(sid, Decimal(0))} de {original_qty[sid]}. "
                    f"Disponible para devolver: {disponible}."
                )
            ya_devuelto[sid] = ya_devuelto.get(sid, Decimal(0)) + solicitado  # el mismo renglon dos veces en el pedido
            # Vendido con descuento: se acredita lo que el cliente pago, no el precio de lista. La ultima devolucion
            # del renglon se lleva lo que queda: redondear hacia arriba en cada nota no puede pasar el total.
            si = lineas[sid]
            cobrado = si.total or 0  # 0 sin descuento: el sistema anterior dejo renglones sin subtotal
            if control and original_qty[sid] > 0 and ((si.descuento_monto or 0) > 0 or 0 < cobrado < si.precio_unitario * original_qty[sid]):
                neto = Decimal(str(si.total)) / original_qty[sid]
                item_data.precio_unitario = gs(neto)
                queda = Decimal(str(si.total)) - acreditado.get(sid, (0, Decimal(0)))[1]
                tope_linea[id(item_data)] = max(Decimal(0), min(gs(neto * solicitado), queda))

    if es_descuento and not data.items:
        monto_desc = gs(Decimal(str(data.monto_descuento or 0)))
        if monto_desc <= 0:
            raise ValueError("El monto de la nota de crédito por descuento debe ser mayor a 0")
        tasa = Decimal(str(data.iva_tasa_descuento if data.iva_tasa_descuento is not None else 10))
        if tasa == Decimal("0"):
            base_desc, iva_desc = monto_desc, Decimal("0")
        else:
            iva_desc = iva_incluido(monto_desc, tasa)
            base_desc = monto_desc - iva_desc
        subtotal = base_desc
        if tasa == Decimal("10"):
            iva_10 = iva_desc
        elif tasa == Decimal("5"):
            iva_5 = iva_desc
        total = monto_desc
    else:
        for item_data in data.items:
            iva_tasa = Decimal(str(item_data.iva_tasa if item_data.iva_tasa is not None else 10))
            item_total = gs(gs(Decimal(str(item_data.precio_unitario))) * Decimal(str(item_data.cantidad)))
            item_total = min(item_total, tope_linea.get(id(item_data), item_total))
            if iva_tasa == Decimal("0"):
                item_base = item_total
                iva_monto = Decimal("0")
            else:
                item_base = item_total - iva_incluido(item_total, iva_tasa)
                iva_monto = item_total - item_base

            desc = item_data.descripcion
            if not desc:
                p_res = await db.execute(select(Product.nombre).where(Product.id == item_data.product_id))
                desc = p_res.scalar_one_or_none()

            item = ReturnItem(
                return_id=return_obj.id,
                sale_item_id=item_data.sale_item_id,
                product_id=item_data.product_id,
                variant_id=item_data.variant_id,
                descripcion=desc,
                cantidad=item_data.cantidad,
                precio_unitario=item_data.precio_unitario,
                iva_tasa=iva_tasa,
                iva_monto=iva_monto,
                total=item_total,
                motivo_detalle=item_data.motivo_detalle,
                condicion=item_data.condicion,
            )
            db.add(item)

            subtotal += item_base
            if iva_tasa == Decimal("10"):
                iva_10 += iva_monto
            elif iva_tasa == Decimal("5"):
                iva_5 += iva_monto
            total += item_total

    # ── Tope contra factura original (evita rechazo SIFEN 2417) ───────────
    if sale_obj and sale_obj.total is not None and Decimal(str(sale_obj.total)) > 0:
        prev_res = await db.execute(
            select(func.coalesce(func.sum(Return.total), 0)).where(
                Return.sale_id == sale_obj.id,
                Return.id != return_obj.id,
                Return.estado.in_(["pendiente", "aprobado"]),
            )
        )
        ya_acreditado = Decimal(str(prev_res.scalar() or 0))
        if ya_acreditado + total > Decimal(str(sale_obj.total)):
            raise ValueError(
                f"El monto total de notas de crédito ({ya_acreditado + total}) supera el total de la factura original ({sale_obj.total})."
            )

    return_obj.subtotal = subtotal
    return_obj.iva_10 = iva_10
    return_obj.iva_5 = iva_5
    return_obj.total = total

    await db.flush()
    await db.refresh(return_obj)
    return return_obj


async def get_return(db: AsyncSession, return_id: str) -> Return | None:
    result = await db.execute(select(Return).where(Return.id == uuid.UUID(return_id)))
    return result.scalar_one_or_none()


async def get_return_with_items(db: AsyncSession, return_id: str) -> dict | None:
    return_obj = await get_return(db, return_id)
    if not return_obj:
        return None

    # Obtenemos items con join a Producto
    stmt = (
        select(ReturnItem, Product.nombre, Product.sku, Product.codigo_barra)
        .outerjoin(Product, ReturnItem.product_id == Product.id)
        .where(ReturnItem.return_id == return_obj.id)
    )
    items_result = await db.execute(stmt)

    items_list = []
    for ri, p_name, p_sku, p_barcode in items_result.all():
        ri_dict = {c.name: getattr(ri, c.name) for c in ri.__table__.columns}
        ri_dict["product_name"] = p_name or ri.descripcion or "Producto General"
        ri_dict["product_sku"] = p_sku or p_barcode or ""
        ri_dict["descripcion"] = ri.descripcion or p_name or "Producto General"
        items_list.append(ri_dict)

    # Obtenemos cliente y venta si existen
    cust_name = None
    cust_ruc = None
    if return_obj.customer_id:
        c_res = await db.execute(select(Customer.razon_social, Customer.ruc).where(Customer.id == return_obj.customer_id))
        row = c_res.first()
        if row:
            cust_name, cust_ruc = row[0], row[1]

    sale_num = None
    if return_obj.sale_id:
        s_res = await db.execute(select(Sale.numero).where(Sale.id == return_obj.sale_id))
        sale_num = s_res.scalar_one_or_none()

    nc_numero = None
    if return_obj.nota_credito_id:
        nc_res = await db.execute(select(NotaCreditoDebito.numero).where(NotaCreditoDebito.id == return_obj.nota_credito_id))
        nc_numero = nc_res.scalar_one_or_none()

    ret_dict = {c.name: getattr(return_obj, c.name) for c in return_obj.__table__.columns}
    ret_dict["customer_name"] = cust_name
    ret_dict["customer_ruc"] = cust_ruc
    ret_dict["sale_numero"] = sale_num
    ret_dict["nota_credito_numero"] = nc_numero
    ret_dict["items"] = items_list

    return ret_dict


async def list_returns(
    db: AsyncSession, company_id: str, estado: str | None = None, limit: int = 200, offset: int = 0,
    search: str | None = None,
) -> list[dict]:
    query = (
        select(Return, Customer.razon_social, Customer.ruc, Sale.numero, NotaCreditoDebito.numero)
        .outerjoin(Customer, Return.customer_id == Customer.id)
        .outerjoin(Sale, Return.sale_id == Sale.id)
        .outerjoin(NotaCreditoDebito, Return.nota_credito_id == NotaCreditoDebito.id)
        .where(Return.company_id == company_id)
    )
    if estado:
        # manejar estados con flexibilidad (aprobado / aprobada, rechazado / rechazada)
        if estado == "aprobado":
            query = query.where(Return.estado.in_(["aprobado", "aprobada", "Aprobado", "APROBADO"]))
        elif estado == "rechazado":
            query = query.where(Return.estado.in_(["rechazado", "rechazada", "Rechazado", "RECHAZADO"]))
        elif estado == "pendiente":
            query = query.where(Return.estado.in_(["pendiente", "Pendiente", "PENDIENTE"]))
        else:
            query = query.where(Return.estado == estado)

    if search and len(search.strip()) >= 3:
        like = f"%{search.strip()}%"
        query = query.where(or_(Return.numero.ilike(like), Sale.numero.ilike(like), Return.observaciones.ilike(like),
                                Customer.razon_social.ilike(like), Customer.ruc.ilike(like)))

    query = query.order_by(Return.fecha.desc()).limit(limit).offset(offset)
    result = await db.execute(query)

    records = []
    for ret, c_name, c_ruc, s_num, nc_num in result.all():
        d = {c.name: getattr(ret, c.name) for c in ret.__table__.columns}
        d["customer_name"] = c_name
        d["customer_ruc"] = c_ruc
        d["sale_numero"] = s_num
        d["nota_credito_numero"] = nc_num
        records.append(d)

    return records


async def get_returns_kpi(db: AsyncSession, company_id: str) -> dict:
    """Totales del mes en curso; las pendientes se cuentan sin limite de fecha. Solo cuenta como mercaderia reingresada
    la que vuelve al deposito disponible (no lo faltante, lo averiado ni los descuentos)."""
    desde = datetime.now(ZoneInfo("America/Asuncion")).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    r = (await db.execute(text("""
        SELECT count(*) FILTER (WHERE fecha >= :d) AS total,
               count(*) FILTER (WHERE estado = 'pendiente') AS pendientes,
               count(*) FILTER (WHERE fecha >= :d AND estado = 'aprobado') AS aprobadas,
               count(*) FILTER (WHERE fecha >= :d AND estado = 'rechazado') AS rechazadas,
               COALESCE(sum(total) FILTER (WHERE fecha >= :d AND estado NOT IN ('rechazado', 'anulado')), 0) AS monto_total,
               count(*) FILTER (WHERE fecha >= :d AND estado = 'aprobado' AND impacto_stock = 'reingreso_disponible') AS reingresadas,
               COALESCE(sum(total) FILTER (WHERE fecha >= :d AND estado = 'aprobado'
                                           AND impacto_stock = 'reingreso_disponible'), 0) AS monto_reingresado
        FROM returns WHERE company_id = :c AND (fecha >= :d OR estado = 'pendiente')
    """), {"c": company_id, "d": desde})).mappings().one()
    return {k: int(v or 0) for k, v in r.items()}


def _bases(return_obj: Return, items: list[ReturnItem]) -> tuple[Decimal, Decimal, Decimal]:
    """Gravada al 10, gravada al 5 y exenta de la nota."""
    base = {10: Decimal("0"), 5: Decimal("0"), 0: Decimal("0")}
    for it in items:
        tasa = int(it.iva_tasa or 0)
        base[tasa if tasa in base else 0] += Decimal(str(it.total or 0)) - (Decimal(str(it.iva_monto or 0)) if tasa else 0)
    if not items:
        tasa = 10 if (return_obj.iva_10 or 0) > 0 else 5 if (return_obj.iva_5 or 0) > 0 else 0
        base[tasa] = Decimal(str(return_obj.subtotal or return_obj.total or 0))
    return base[10], base[5], base[0]


async def _reflejar_en_ventas(db: AsyncSession, nota: Return, items: list[ReturnItem], venta: Sale | None, doc: NotaCreditoDebito | None,
                              es_descuento: bool) -> None:
    """La nota aprobada también queda en `sales`, en negativo y con la misma forma que las migradas: de ahí leen comisiones, metas,
    informes de venta, libro de IVA y PARESA. Lleva el id de la devolución. Sin route_session_id: las rendiciones ya leen `returns`."""
    if not await regla_empresa(db, nota.company_id, CONTROL_ESTRICTO):
        return
    menos = lambda v: -abs(Decimal(str(v or 0)))
    b10, b5, exenta = _bases(nota, items)
    db.add(Sale(
        id=nota.id, company_id=nota.company_id, branch_id=nota.branch_id, warehouse_id=nota.warehouse_id, customer_id=nota.customer_id,
        numero=f"NC{doc.numero if doc else nota.numero}", factura_numero=doc.numero if doc else None, tipo_comprobante="notacredito",
        condicion="contado", moneda=nota.moneda, tipo_cambio=nota.tipo_cambio, estado="completado", fecha=nota.fecha_aprobacion,
        subtotal=menos(nota.total), base_gravada_10=menos(b10), base_gravada_5=menos(b5), base_exenta=menos(exenta),
        iva_10=menos(nota.iva_10), iva_5=menos(nota.iva_5), total=menos(nota.total), total_pagado=0, saldo=0,
        vendedor_codigo=nota.vendedor_codigo or (venta.vendedor_codigo if venta else None), user_id=nota.aprobado_por,
        observaciones=f"{nota.numero} — {nota.motivo or ''}" + (f" · Factura {venta.factura_numero or venta.numero}" if venta else "")))
    await db.flush()
    await db.execute(text("UPDATE sales SET es_descuento = :d, timbrado = :t, vendedor_nombre = :v WHERE id = :i"),
                     {"d": es_descuento, "t": doc.timbrado_numero if doc else None, "v": nota.vendedor_nombre, "i": nota.id})
    ids = [i.sale_item_id for i in items if i.sale_item_id]
    costos = dict((await db.execute(select(SaleItem.id, SaleItem.costo_unitario).where(SaleItem.id.in_(ids)))).all()) if ids else {}
    for it in items:
        if it.product_id:
            db.add(SaleItem(sale_id=nota.id, product_id=it.product_id, variant_id=it.variant_id, descripcion=it.descripcion, cantidad=it.cantidad,
                            precio_unitario=it.precio_unitario, iva_tasa=it.iva_tasa, iva_monto=menos(it.iva_monto), total=menos(it.total),
                            costo_unitario=0 if es_descuento else costos.get(it.sale_item_id)))
    await db.flush()


async def approve_return(db: AsyncSession, return_id: str, data: ReturnApprove) -> Return | None:
    return_obj = await get_return(db, return_id)
    if not return_obj or return_obj.estado not in ("pendiente", "Pendiente"):
        return None

    es_descuento = bool(getattr(return_obj, "es_descuento", False) or (return_obj.tipo or "").lower() in ("descuento", "ajuste_financiero"))
    if not es_descuento and not (data.warehouse_id or return_obj.warehouse_id):
        raise ValueError("La factura no tiene depósito: indicá a cuál vuelve la mercadería")

    destino = None
    if return_obj.aplicar_a_sale_id:
        origen = (await db.execute(select(Sale).where(Sale.id == return_obj.sale_id))).scalar_one_or_none()
        destino, deuda = await _deuda_a_aplicar(db, return_obj.company_id, return_obj.customer_id, return_obj.route_session_id,
                                                origen, return_obj.aplicar_a_sale_id)
        if Decimal(str(return_obj.total or 0)) > deuda:
            raise ValueError(f"La nota ({return_obj.total:,.0f}) es mayor que lo que se debe de esa factura ({deuda:,.0f})")

    return_obj.estado = "aprobado"
    return_obj.aprobado_por = data.aprobado_por
    return_obj.fecha_aprobacion = datetime.now(timezone.utc)
    if data.warehouse_id:
        return_obj.warehouse_id = data.warehouse_id

    warehouse_id = str(data.warehouse_id or return_obj.warehouse_id or "")

    items_result = await db.execute(select(ReturnItem).where(ReturnItem.return_id == return_obj.id))
    return_items = list(items_result.scalars().all())
    if not es_descuento:
        # en orden fijo, como las ventas: dos notas a la vez no se traban entre sí
        for item in sorted(return_items, key=lambda i: str(i.product_id)):
            # Regla 03-21: no truncar decimales (2,5 kg -> 3 en stock entero)
            qty = int(math.ceil(float(item.cantidad)))
            stock_result = await db.execute(
                select(Stock).where(
                    Stock.product_id == item.product_id,
                    Stock.warehouse_id == warehouse_id,
                ).limit(1).with_for_update().execution_options(populate_existing=True)
            )
            stock = stock_result.scalar_one_or_none()
            if stock:
                stock.cantidad += qty
                stock.updated_at = datetime.now(timezone.utc)
            else:
                stock = Stock(
                    warehouse_id=warehouse_id,
                    product_id=item.product_id,
                    cantidad=qty,
                )
                db.add(stock)

            movement = InventoryMovement(
                company_id=return_obj.company_id,
                warehouse_id=warehouse_id,
                product_id=item.product_id,
                variant_id=item.variant_id,
                tipo="entrada_devolucion",
                cantidad=qty,
                costo_unitario=select(Product.costo_promedio).where(Product.id == item.product_id).scalar_subquery(),  # con el que asienta
                referencia_type="return",
                referencia_id=return_obj.id,
                user_id=data.aprobado_por,
            )
            db.add(movement)

    nota_credito_numero = None
    nota_credito_error = None
    sale = None
    if return_obj.sale_id:
        sale_result = await db.execute(select(Sale).where(Sale.id == return_obj.sale_id))
        sale = sale_result.scalar_one_or_none()

    punto_emision = _extract_punto_emision_from_sale(sale) if sale else None
    if not punto_emision:
        from api.src.fiscal.service import get_fiscal_config
        fcfg = await get_fiscal_config(db, str(return_obj.company_id))
        if fcfg and fcfg.punto_emision:
            punto_emision = str(fcfg.punto_emision).strip().zfill(3)

    if not punto_emision:
        nota_credito_error = "La venta original no tiene un número fiscal con punto de emisión reconocible."
    else:
        try:
            numero_reservado = await reserve_fiscal_invoice_number(db, str(return_obj.company_id), punto_emision, "nota_credito")
        except (TimbradoAgotadoError, TimbradoVencidoError, ValueError) as e:
            nota_credito_error = str(e)
        else:
            timbrado_result = await db.execute(
                select(SifenTimbrado.numero)
                .join(PuntoEmisionSecuencia, PuntoEmisionSecuencia.timbrado_id == SifenTimbrado.id)
                .where(
                    PuntoEmisionSecuencia.company_id == return_obj.company_id,
                    PuntoEmisionSecuencia.punto_emision == punto_emision,
                    PuntoEmisionSecuencia.tipo_documento == "nota_credito",
                )
                .limit(1)
            )
            timbrado_numero = timbrado_result.scalar_one_or_none()

            base_10, base_5, base_exenta = _bases(return_obj, return_items)
            nota = NotaCreditoDebito(
                company_id=return_obj.company_id,
                sale_id=return_obj.sale_id,
                tipo="credito",
                numero=numero_reservado,
                timbrado_numero=timbrado_numero,
                vendedor_codigo=getattr(return_obj, "vendedor_codigo", None),
                es_descuento=es_descuento,
                motivo=f"Devolución {return_obj.numero} — {return_obj.motivo}",
                subtotal=return_obj.subtotal or 0,
                descuento_total=0,
                base_gravada_10=base_10,
                base_gravada_5=base_5,
                base_exenta=base_exenta,
                iva_10=return_obj.iva_10 or 0,
                iva_5=return_obj.iva_5 or 0,
                total=return_obj.total or 0,
                estado="emitido",
                user_id=data.aprobado_por,
            )
            db.add(nota)
            await db.flush()
            await db.refresh(nota)
            return_obj.nota_credito_id = nota.id
            nota_credito_numero = nota.numero

    await _reflejar_en_ventas(db, return_obj, return_items, sale, nota if nota_credito_numero else None, es_descuento)

    # ── Impacto en Cuentas por Cobrar y Línea de Crédito ──
    # Si la venta original tenía cuentas por cobrar o se pagó con Extra Club / Crédito,
    # la devolución debe reducir la deuda pendiente y liberar la línea de crédito del cliente.
    # Nota que rinde otra caja que la de la factura: ahi se le devuelve al cliente (efectivo o N/C a aplicar); si ademas
    # bajara la deuda se le acreditaria dos veces. Salvo que se descuente de otra factura que firma en esa caja: baja esa deuda.
    rinde_otra_caja = bool(sale and return_obj.route_session_id and return_obj.route_session_id != sale.route_session_id)
    deudora = destino or (None if rinde_otra_caja else sale)
    deudas: dict[str, int] = {}
    if deudora:
        monto_dev = Decimal(str(return_obj.total or 0))
        ar_result = await db.execute(select(Account).where(Account.sale_id == deudora.id))
        ar_list = ar_result.scalars().all()
        monto_ar_deducido = Decimal(0)

        if ar_list:
            rem_dev = monto_dev
            for ar in ar_list:
                if (ar.saldo_pendiente or Decimal(0)) > Decimal(0) and rem_dev > Decimal(0):
                    rebaja = min(Decimal(str(ar.saldo_pendiente)), rem_dev)
                    ar.saldo_pendiente -= rebaja
                    deudas[str(ar.id)] = int(rebaja)
                    if ar.saldo_pendiente == Decimal(0):
                        ar.estado = "pagado"
                    ar.updated_at = datetime.now(timezone.utc)
                    ar.notas_cobranza = (
                        (ar.notas_cobranza or "")
                        + f"\n[Devolución {return_obj.numero} - NC {nota_credito_numero or 'S/N'}] -₲ {rebaja:,.0f}"
                    ).strip()
                    rem_dev -= rebaja
                    monto_ar_deducido += rebaja

        # Verificar pagos a crédito / Extra Club de la venta
        sp_result = await db.execute(select(SalePayment).where(SalePayment.sale_id == deudora.id))
        payments = sp_result.scalars().all()
        credito_pagado = sum(
            Decimal(str(p.monto))
            for p in payments
            if (p.forma_pago or "").upper() in ("EXTRA_CLUB", "CREDITO_LOCAL", "CREDITO")
        )

        monto_liberar_credito = monto_ar_deducido
        if monto_liberar_credito == Decimal(0) and credito_pagado > Decimal(0):
            monto_liberar_credito = min(monto_dev, credito_pagado)

        if return_obj.customer_id and monto_liberar_credito > Decimal(0):
            ca_result = await db.execute(
                select(CreditAccount).where(CreditAccount.customer_id == return_obj.customer_id).limit(1)
            )
            credit_acc = ca_result.scalar_one_or_none()
            if credit_acc:
                saldo_ant = credit_acc.saldo_utilizado or Decimal(0)
                nuevo_utilizado = max(Decimal(0), saldo_ant - monto_liberar_credito)
                credit_acc.saldo_utilizado = nuevo_utilizado
                credit_acc.saldo_disponible = (credit_acc.limite_credito or Decimal(0)) - nuevo_utilizado
                credit_acc.updated_at = datetime.now(timezone.utc)

                mov = CreditMovement(
                    company_id=return_obj.company_id,
                    credit_account_id=credit_acc.id,
                    customer_id=return_obj.customer_id,
                    tipo="devolucion",
                    monto=monto_liberar_credito,
                    saldo_anterior=saldo_ant,
                    saldo_nuevo=nuevo_utilizado,
                    referencia_type="return",
                    referencia_id=return_obj.id,
                    observaciones=f"Devolución {return_obj.numero} — Factura {deudora.numero or ''}",
                    created_at=return_obj.fecha or datetime.now(timezone.utc),
                )
                db.add(mov)

    # ── Marcar la venta como devuelta si ya no queda nada por devolver ──
    # "devuelto" ya existia como estado reconocido (bloquea ediciones/
    # cancelacion en sales/service.py) pero nada lo asignaba nunca -- la
    # factura original quedaba visualmente intacta aunque se le hubiera
    # devuelto todo.
    return_obj.deshacer = {"deudas": deudas, "estado_venta": sale.estado if sale else None}
    if sale and not es_descuento:
        ya_devuelto = await get_returned_quantities(db, sale.id)
        sale_items_result = await db.execute(select(SaleItem).where(SaleItem.sale_id == sale.id))
        sale_items = sale_items_result.scalars().all()
        if sale_items and all(
            ya_devuelto.get(str(si.id), Decimal("0")) >= Decimal(str(si.cantidad)) for si in sale_items
        ):
            sale.estado = "devuelto"

    return_obj.updated_at = datetime.now(timezone.utc)
    await db.flush()
    if await libro.libro_activo(db, return_obj.company_id):
        await libro.asentar_devolucion(db, return_obj.id)
    await db.refresh(return_obj)
    setattr(return_obj, "nota_credito_numero", nota_credito_numero)
    setattr(return_obj, "nota_credito_error", nota_credito_error)
    return return_obj


async def reject_return(db: AsyncSession, return_id: str, motivo: str) -> Return | None:
    return_obj = await get_return(db, return_id)
    if not return_obj or return_obj.estado not in ("pendiente", "Pendiente"):
        return None
    return_obj.estado = "rechazado"
    return_obj.observaciones = (return_obj.observaciones or "") + f"\nRechazo: {motivo}"
    return_obj.updated_at = datetime.now(timezone.utc)
    await db.flush()
    await db.refresh(return_obj)
    return return_obj


async def anular_nota(db: AsyncSession, company_id, return_id, motivo: str, user_id) -> Return:
    """Deshace una nota de crédito aprobada (03-22). Como en el legacy, solo mientras su caja sigue abierta; a diferencia
    del legacy no se borra: queda anulada, con quién y por qué, y su número no se vuelve a usar."""
    nota = (await db.execute(
        select(Return).where(Return.id == return_id, Return.company_id == company_id).with_for_update())).scalar_one_or_none()
    if not nota:
        raise ValueError("No se encontró la nota")
    if nota.estado != "aprobado":
        raise ValueError("Solo se anula una nota aprobada")
    if libro.es_migrado(nota.id) or not nota.deshacer:
        raise ValueError("La nota es del sistema anterior: no se puede anular acá")
    if not (motivo or "").strip():
        raise ValueError("Indicá el motivo de la anulación")
    sale = (await db.execute(select(Sale).where(Sale.id == nota.sale_id))).scalar_one_or_none() if nota.sale_id else None
    if sale and sale.estado in ("cancelado", "anulado"):
        raise ValueError("La factura de esta nota está anulada")
    cerrada = (await db.execute(text(
        "SELECT 1 FROM route_sessions WHERE estado <> 'abierta' AND (id = :propia OR (id = :venta AND closed_at >= :aprobada))"),
        {"propia": nota.route_session_id, "aprobada": nota.fecha_aprobacion,
         "venta": sale.route_session_id if sale and not nota.route_session_id else None})).scalar()
    if cerrada:
        raise ValueError("La caja donde se rindió la nota ya se cerró")
    doc = (await db.execute(select(NotaCreditoDebito).where(NotaCreditoDebito.id == nota.nota_credito_id))).scalar_one_or_none() \
        if nota.nota_credito_id else None
    if doc and doc.cdc and doc.sifen_estado != "rechazado":
        raise ValueError("La nota ya se envió a SIFEN: primero hay que cancelarla ahí")

    for m in (await db.execute(select(InventoryMovement).where(
            InventoryMovement.referencia_id == nota.id, InventoryMovement.tipo == "entrada_devolucion").order_by(InventoryMovement.product_id))).scalars().all():
        stock = (await db.execute(select(Stock).where(
            Stock.product_id == m.product_id, Stock.warehouse_id == m.warehouse_id).limit(1).with_for_update().execution_options(populate_existing=True))).scalar_one()
        stock.cantidad -= m.cantidad
        stock.updated_at = datetime.now(timezone.utc)
        db.add(InventoryMovement(company_id=nota.company_id, warehouse_id=m.warehouse_id, product_id=m.product_id, variant_id=m.variant_id,
                                 tipo="salida_anulacion_nota", cantidad=-m.cantidad, referencia_type="return", referencia_id=nota.id,
                                 user_id=user_id, motivo=f"Nota {nota.numero} anulada"))

    for ar_id, monto in (nota.deshacer.get("deudas") or {}).items():
        ar = (await db.execute(select(Account).where(Account.id == uuid.UUID(ar_id)).with_for_update())).scalar_one()
        ar.saldo_pendiente = Decimal(str(ar.saldo_pendiente or 0)) + monto
        ar.estado = "pendiente" if ar.saldo_pendiente >= Decimal(str(ar.monto_original or 0)) else "parcial"
        ar.notas_cobranza = f"{ar.notas_cobranza or ''}\n[Nota {nota.numero} anulada] +₲ {monto:,.0f}".strip()
        ar.updated_at = datetime.now(timezone.utc)

    for m in (await db.execute(select(CreditMovement).where(
            CreditMovement.referencia_id == nota.id, CreditMovement.tipo == "devolucion"))).scalars().all():
        cuenta = (await db.execute(select(CreditAccount).where(CreditAccount.id == m.credit_account_id).with_for_update())).scalar_one()
        # lo que de verdad liberó: la baja pudo quedar topeada en cero
        antes, monto = Decimal(str(cuenta.saldo_utilizado or 0)), Decimal(str(m.saldo_anterior)) - Decimal(str(m.saldo_nuevo))
        cuenta.saldo_utilizado = antes + monto
        cuenta.saldo_disponible = Decimal(str(cuenta.limite_credito or 0)) - cuenta.saldo_utilizado
        db.add(CreditMovement(company_id=nota.company_id, credit_account_id=cuenta.id, customer_id=m.customer_id, tipo="ajuste", monto=monto,
                              saldo_anterior=antes, saldo_nuevo=cuenta.saldo_utilizado, referencia_type="return", referencia_id=nota.id,
                              observaciones=f"Nota {nota.numero} anulada"))

    if sale and sale.estado == "devuelto":
        sale.estado = nota.deshacer.get("estado_venta") or "confirmado"
    if doc:
        doc.estado = "anulado"
        if doc.sifen_estado:
            doc.sifen_estado = "anulado"  # que el reintento automático no la mande
    nombre = (await db.execute(text("SELECT nombre FROM users WHERE id = :u"), {"u": user_id})).scalar() or str(user_id)
    cuando = datetime.now(ZoneInfo("America/Asuncion")).strftime("%d/%m/%Y %H:%M")
    nota.estado = "anulado"
    await db.execute(text("UPDATE sales SET estado = 'anulado', updated_at = now() WHERE id = :i AND tipo_comprobante = 'notacredito'"), {"i": nota.id})
    nota.observaciones = f"{nota.observaciones or ''}\n[ANULADA {cuando} por {nombre}] {motivo.strip()}".strip()
    nota.updated_at = datetime.now(timezone.utc)
    await db.flush()
    if await libro.libro_activo(db, nota.company_id):
        await libro.revertir(db, nota.company_id, "devolucion", nota.id)
    await db.refresh(nota)
    return nota
