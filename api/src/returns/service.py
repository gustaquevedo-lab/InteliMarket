from decimal import Decimal
from datetime import datetime, timezone
import uuid

from sqlalchemy import select, func, text, or_
from sqlalchemy.ext.asyncio import AsyncSession

import re

from api.src.returns.models import Return, ReturnItem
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
    "producto_defectuoso", "producto_equivocado", "vencimiento",
    "dano_transporte", "cliente_insatisfecho", "error_venta",
    "devolucion_voluntaria", "garantia", "otro",
]

RETURN_CONDITIONS = ["buen_estado", "defectuoso", "danado", "vencido", "incompleto"]


async def generate_return_number(db: AsyncSession, company_id: str) -> str:
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    result = await db.execute(
        select(Return).where(Return.company_id == company_id).order_by(Return.created_at.desc()).limit(1)
    )
    last = result.scalar_one_or_none()
    seq = int(last.numero.split("-")[-1]) + 1 if last else 1
    return f"DEV-{date_part}-{seq:06d}"


async def get_returned_quantities(db: AsyncSession, sale_id) -> dict[str, Decimal]:
    """Cuanto ya se devolvio de cada sale_item de una venta, sumando solo
    devoluciones pendientes o aprobadas (una rechazada no bloquea nada --
    libera la cantidad de nuevo). Es la fuente unica de verdad para no
    permitir devolver dos veces el mismo item, tanto al crear una devolucion
    nueva como al mostrar cuanto queda disponible en la pantalla de caja."""
    result = await db.execute(
        select(ReturnItem.sale_item_id, func.coalesce(func.sum(ReturnItem.cantidad), 0))
        .join(Return, Return.id == ReturnItem.return_id)
        .where(Return.sale_id == sale_id, Return.estado.in_(["pendiente", "aprobado"]))
        .group_by(ReturnItem.sale_item_id)
    )
    return {str(sid): Decimal(str(qty)) for sid, qty in result.all() if sid is not None}


async def create_return(db: AsyncSession, data: ReturnCreate) -> Return:
    numero = await generate_return_number(db, str(data.company_id))

    subtotal = Decimal("0")
    iva_10 = Decimal("0")
    iva_5 = Decimal("0")
    total = Decimal("0")

    return_obj = Return(
        company_id=data.company_id,
        branch_id=data.branch_id,
        sale_id=data.sale_id,
        customer_id=data.customer_id,
        numero=numero,
        tipo=data.tipo,
        motivo=data.motivo,
        motivo_detalle=data.motivo_detalle,
        estado="pendiente",
        moneda=data.moneda,
        tipo_cambio=data.tipo_cambio,
        observaciones=data.observaciones,
        warehouse_id=data.warehouse_id,
        user_id=data.user_id,
    )
    db.add(return_obj)
    await db.flush()

    # ── Política de devolución: máximo 10 días (240 horas) para supervisoras ──
    if data.sale_id:
        sale_res = await db.execute(select(Sale).where(Sale.id == data.sale_id))
        sale_obj = sale_res.scalar_one_or_none()
        if sale_obj and sale_obj.fecha:
            sale_date = sale_obj.fecha
            if sale_date.tzinfo is None:
                sale_date = sale_date.replace(tzinfo=timezone.utc)
            horas_pasadas = (datetime.now(timezone.utc) - sale_date).total_seconds() / 3600.0
            if horas_pasadas > 240.0:
                dias_pasados = int(horas_pasadas / 24.0)
                raise ValueError(
                    f"La factura original {sale_obj.numero or ''} fue emitida el {sale_date.strftime('%d/%m/%Y %H:%M')}. "
                    f"La política comercial permite devoluciones únicamente hasta 10 días posteriores a la compra (han transcurrido {dias_pasados} días)."
                )

    # ── Anti doble-devolucion ────────────────────────────────────────────
    # Sin esto, nada impedia devolver dos veces el mismo item de la misma
    # venta -- cada devolucion se creaba en el vacio, sin mirar si ya se
    # habia devuelto ese item antes.
    if data.sale_id:
        ya_devuelto = await get_returned_quantities(db, data.sale_id)
        sale_items_result = await db.execute(select(SaleItem).where(SaleItem.sale_id == data.sale_id))
        original_qty = {str(si.id): Decimal(str(si.cantidad)) for si in sale_items_result.scalars().all()}

        for item_data in data.items:
            if not item_data.sale_item_id:
                continue
            sid = str(item_data.sale_item_id)
            if sid not in original_qty:
                continue
            disponible = original_qty[sid] - ya_devuelto.get(sid, Decimal("0"))
            solicitado = Decimal(str(item_data.cantidad))
            if solicitado > disponible:
                desc = item_data.descripcion or "este ítem"
                raise ValueError(
                    f"{desc}: ya se devolvió {ya_devuelto.get(sid, Decimal(0))} de {original_qty[sid]}. "
                    f"Disponible para devolver: {disponible}."
                )

    for item_data in data.items:
        iva_tasa = Decimal(str(item_data.iva_tasa if item_data.iva_tasa is not None else 10))
        item_total = (Decimal(str(item_data.precio_unitario)) * Decimal(str(item_data.cantidad))).quantize(Decimal("1"), rounding="ROUND_HALF_UP")
        if iva_tasa == Decimal("0"):
            item_base = item_total
            iva_monto = Decimal("0")
        else:
            item_base = (item_total / (Decimal("1") + iva_tasa / Decimal("100"))).quantize(Decimal("1"), rounding="ROUND_HALF_UP")
            iva_monto = item_total - item_base

        # Si no viene descripción, buscamos el producto (si no es ítem de servicio sin product_id)
        desc = item_data.descripcion
        if not desc and item_data.product_id:
            p_res = await db.execute(select(Product.nombre).where(Product.id == item_data.product_id))
            desc = p_res.scalar_one_or_none()
        if not desc:
            desc = "Servicio / Ítem"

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
    db: AsyncSession,
    company_id: str,
    estado: str | None = None,
    q: str | None = None,
    limit: int | None = None,
    offset: int = 0,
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

    if q and q.strip():
        term = f"%{q.strip()}%"
        query = query.where(
            or_(
                Return.numero.ilike(term),
                Return.motivo.ilike(term),
                Return.motivo_detalle.ilike(term),
                Customer.razon_social.ilike(term),
                Customer.ruc.ilike(term),
                Sale.numero.ilike(term),
                NotaCreditoDebito.numero.ilike(term),
            )
        )

    query = query.order_by(Return.fecha.desc()).offset(offset)
    if limit is not None:
        query = query.limit(limit)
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


async def approve_return(db: AsyncSession, return_id: str, data: ReturnApprove) -> Return | None:
    return_obj = await get_return(db, return_id)
    if not return_obj or (return_obj.estado or "").strip().lower() != "pendiente":
        return None

    approver_id = uuid.UUID(str(data.aprobado_por)) if data.aprobado_por else None
    wh_uuid = data.warehouse_id or return_obj.warehouse_id
    if not wh_uuid:
        from api.src.inventory.models import Warehouse
        wh_res = await db.execute(
            select(Warehouse.id)
            .where(Warehouse.company_id == return_obj.company_id, Warehouse.activo == True)
            .order_by(Warehouse.es_principal.desc())
            .limit(1)
        )
        wh_uuid = wh_res.scalar_one_or_none()
    if not wh_uuid:
        raise ValueError("No hay depósito activo configurado para reponer el stock de la devolución.")

    return_obj.estado = "aprobado"
    if approver_id:
        return_obj.aprobado_por = approver_id
    return_obj.fecha_aprobacion = datetime.now(timezone.utc)
    return_obj.warehouse_id = wh_uuid

    items_result = await db.execute(select(ReturnItem).where(ReturnItem.return_id == return_obj.id))
    return_items = list(items_result.scalars().all())
    for item in return_items:
        if not item.product_id:
            # Ítem de servicio (ej. SERVICIO DE DELIVERY A DOMICILIO): entra en la Nota de Crédito pero no mueve stock físico
            continue
        qty = Decimal(str(item.cantidad or 0))
        if qty <= Decimal("0"):
            continue
        stock_result = await db.execute(
            select(Stock).where(
                Stock.product_id == item.product_id,
                Stock.warehouse_id == wh_uuid,
            ).limit(1)
        )
        stock = stock_result.scalar_one_or_none()
        if stock:
            stock.cantidad = Decimal(str(stock.cantidad or 0)) + qty
            stock.updated_at = datetime.now(timezone.utc)
        else:
            stock = Stock(
                warehouse_id=wh_uuid,
                product_id=item.product_id,
                cantidad=qty,
            )
            db.add(stock)

        movement = InventoryMovement(
            company_id=return_obj.company_id,
            warehouse_id=wh_uuid,
            product_id=item.product_id,
            variant_id=item.variant_id,
            tipo="entrada_devolucion",
            cantidad=qty,
            referencia_type="return",
            referencia_id=return_obj.id,
            user_id=approver_id,
        )
        db.add(movement)

    # ── Nota de Crédito real, numerada por punto de emisión (autoimpresor) ──
    # Antes la devolución solo revertía stock -- no se generaba ningún
    # documento fiscal, así que no había nada para imprimir. Se reserva un
    # número real de la secuencia "nota_credito" del punto de emisión de la
    # venta original (misma tabla que ya usa la numeración de factura) y se
    # crea el NotaCreditoDebito. Sin CDC/SIFEN a propósito -- el cliente es
    # autoimpresor, no factura electrónica.
    nota_credito_numero = None
    nota_credito_error = None
    sale = None
    if return_obj.sale_id:
        sale_result = await db.execute(select(Sale).where(Sale.id == return_obj.sale_id))
        sale = sale_result.scalar_one_or_none()

    punto_emision = None
    if sale and sale.numero:
        m = NUMERO_FISCAL_RE.match(sale.numero)
        if m:
            punto_emision = m.group(2)

    if return_obj.nota_credito_id:
        nc_existing = await db.execute(
            select(NotaCreditoDebito.numero).where(NotaCreditoDebito.id == return_obj.nota_credito_id)
        )
        nota_credito_numero = nc_existing.scalar_one_or_none()
    elif not punto_emision:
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

            # Desglose exacto de bases gravadas según tasa de IVA de cada ítem
            base_10 = Decimal("0")
            base_5 = Decimal("0")
            base_exenta = Decimal("0")
            for it in return_items:
                tasa = Decimal(str(it.iva_tasa or 0))
                tot = Decimal(str(it.total or 0))
                iva_m = Decimal(str(it.iva_monto or 0))
                if tasa == Decimal("10"):
                    base_10 += (tot - iva_m)
                elif tasa == Decimal("5"):
                    base_5 += (tot - iva_m)
                else:
                    base_exenta += tot

            nota = NotaCreditoDebito(
                company_id=return_obj.company_id,
                sale_id=return_obj.sale_id,
                tipo="credito",
                numero=numero_reservado,
                timbrado_numero=timbrado_numero,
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
                user_id=approver_id,
            )
            db.add(nota)
            await db.flush()
            await db.refresh(nota)
            return_obj.nota_credito_id = nota.id
            nota_credito_numero = nota.numero

    # ── Impacto en Cuentas por Cobrar y Línea de Crédito ──
    # Si la venta original tenía cuentas por cobrar o se pagó con Extra Club / Crédito,
    # la devolución debe reducir la deuda pendiente y liberar la línea de crédito del cliente.
    if sale:
        monto_dev = Decimal(str(return_obj.total or 0))
        ar_result = await db.execute(select(Account).where(Account.sale_id == sale.id))
        ar_list = ar_result.scalars().all()
        monto_ar_deducido = Decimal(0)

        if ar_list:
            rem_dev = monto_dev
            for ar in ar_list:
                if (ar.saldo_pendiente or Decimal(0)) > Decimal(0) and rem_dev > Decimal(0):
                    rebaja = min(Decimal(str(ar.saldo_pendiente)), rem_dev)
                    ar.saldo_pendiente -= rebaja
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
        sp_result = await db.execute(select(SalePayment).where(SalePayment.sale_id == sale.id))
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
                    observaciones=f"Devolución {return_obj.numero} — Factura {sale.numero or ''}",
                    created_at=return_obj.fecha or datetime.now(timezone.utc),
                )
                db.add(mov)

    # ── Marcar la venta como devuelta si ya no queda nada por devolver ──
    # "devuelto" ya existia como estado reconocido (bloquea ediciones/
    # cancelacion en sales/service.py) pero nada lo asignaba nunca -- la
    # factura original quedaba visualmente intacta aunque se le hubiera
    # devuelto todo.
    if sale:
        ya_devuelto = await get_returned_quantities(db, sale.id)
        sale_items_result = await db.execute(select(SaleItem).where(SaleItem.sale_id == sale.id))
        sale_items = sale_items_result.scalars().all()
        if sale_items and all(
            ya_devuelto.get(str(si.id), Decimal("0")) >= Decimal(str(si.cantidad)) for si in sale_items
        ):
            sale.estado = "devuelto"

    return_obj.updated_at = datetime.now(timezone.utc)
    await db.flush()
    await db.refresh(return_obj)
    setattr(return_obj, "nota_credito_numero", nota_credito_numero)
    setattr(return_obj, "nota_credito_error", nota_credito_error)
    return return_obj


async def reject_return(db: AsyncSession, return_id: str, motivo: str) -> Return | None:
    return_obj = await get_return(db, return_id)
    if not return_obj or (return_obj.estado or "").strip().lower() != "pendiente":
        return None
    return_obj.estado = "rechazado"
    return_obj.observaciones = (return_obj.observaciones or "") + f"\nRechazo: {motivo}"
    return_obj.updated_at = datetime.now(timezone.utc)
    await db.flush()
    await db.refresh(return_obj)
    return return_obj


async def get_return_pdf_data(db: AsyncSession, return_id: str, company_id: str | None = None) -> dict | None:
    data = await get_return_with_items(db, return_id)
    if not data:
        return None
    if company_id and str(data.get("company_id")) != str(company_id):
        return None

    # Enriquecer con Depósito
    wh_id = data.get("warehouse_id")
    if wh_id:
        from api.src.inventory.models import Warehouse
        res_w = await db.execute(select(Warehouse.nombre).where(Warehouse.id == wh_id))
        wh_nom = res_w.scalar_one_or_none()
        if wh_nom:
            data["warehouse_name"] = wh_nom

    # Enriquecer con Emisor (User)
    u_id = data.get("user_id")
    if u_id:
        from api.src.auth.models import User
        res_u = await db.execute(select(User.nombre).where(User.id == u_id))
        u_nom = res_u.scalar_one_or_none()
        if u_nom:
            data["usuario_nombre"] = u_nom

    # Enriquecer con Aprobador (User)
    ap_id = data.get("aprobado_por")
    if ap_id:
        from api.src.auth.models import User
        res_ap = await db.execute(select(User.nombre).where(User.id == ap_id))
        ap_nom = res_ap.scalar_one_or_none()
        if ap_nom:
            data["aprobador_nombre"] = ap_nom

    # Enriquecer con datos de Venta Origen
    s_id = data.get("sale_id")
    if s_id:
        res_s = await db.execute(select(Sale.fecha, Sale.total, Sale.tipo_comprobante).where(Sale.id == s_id))
        s_row = res_s.first()
        if s_row:
            data["sale_fecha"] = s_row[0]
            data["sale_total"] = s_row[1]
            data["sale_tipo_comprobante"] = s_row[2]

    # Enriquecer con datos de Nota de Crédito
    nc_id = data.get("nota_credito_id")
    if nc_id:
        res_nc = await db.execute(select(NotaCreditoDebito.numero, NotaCreditoDebito.timbrado_numero).where(NotaCreditoDebito.id == nc_id))
        nc_row = res_nc.first()
        if nc_row:
            data["nota_credito_numero"] = nc_row[0]
            data["nota_credito_timbrado"] = nc_row[1]

    return data

