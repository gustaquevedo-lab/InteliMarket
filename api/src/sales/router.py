"""Sales API router"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.sales.schemas import (
    SaleCreate, SaleUpdate, SaleResponse, SaleWithItems,
    SaleAddPayment, SaleLinkQuote, SaleLinkOrder, SaleAttachTicket, SaleReopenCustomer, SaleReopenPayment,
)
from api.src.sales import service
from api.src.sales_orders import permisos
from api.src.events.emitters import emit_sale_completed
from api.src.email import service as email_service
from api.src.whatsapp.service import send_message_to_phone, get_wa_template, format_wa_template
from api.src.intelicont.service import generate_sale_entry
from api.src.integrations.service import send_webhook_async

router = APIRouter(prefix="/api/v1", tags=["sales"], dependencies=[Depends(require_auth)])


async def _get_customer_email_phone(db: AsyncSession, customer_id: str) -> tuple:
    """Get customer email and phone."""
    from api.src.customers.models import Customer
    from sqlalchemy import select
    result = await db.execute(select(Customer).where(Customer.id == customer_id))
    c = result.scalar_one_or_none()
    return (c.email, c.telefono) if c else (None, None)


async def _send_sale_wa(db: AsyncSession, sale, customer_phone: str | None, tipo: str = "venta.creada", extra: dict | None = None):
    # Apagado por decisión del dueño: solo sale en la empresa que lo prenda en su configuración.
    if not customer_phone or not sale.company_id or not await permisos.regla_empresa(db, sale.company_id, "whatsapp_ventas"):
        return
    template = await get_wa_template(db, sale.company_id, tipo)
    if not template:
        return

    from sqlalchemy import select, func, or_
    from zoneinfo import ZoneInfo
    from datetime import datetime, timezone

    # 1. Ticket / Número
    nro_str = sale.numero or ""

    # 2. Total / Monto (formato guaraníes con separador de miles '.')
    total_val = float(sale.total) if sale.total else 0.0
    total_str = f"{int(round(total_val)):,}".replace(",", ".")

    # 3. Datos del cliente
    cliente_nombre = "Cliente"
    documento = ""
    socio_nro = ""
    if sale.customer_id:
        try:
            from api.src.customers.models import Customer
            c_res = await db.execute(select(Customer).where(Customer.id == sale.customer_id))
            cust = c_res.scalar_one_or_none()
            if cust:
                cliente_nombre = (cust.razon_social or cust.nombre or "Cliente").strip()
                documento = (cust.ruc or cust.ci or "").strip()
                socio_nro = str(getattr(cust, "socio_numero", "") or getattr(cust, "codigo", "") or "").strip()
        except Exception:
            pass

    # 4. Puntos fidelidad ExtraClub ganados
    puntos_val = getattr(sale, "puntos_ganados", None)
    if puntos_val is None and sale.customer_id:
        try:
            from api.src.loyalty.models import LoyaltyPoints
            res_pts = await db.execute(
                select(func.coalesce(func.sum(LoyaltyPoints.puntos), 0)).where(
                    LoyaltyPoints.referencia_tipo == "sale",
                    LoyaltyPoints.referencia_id == str(sale.id),
                    LoyaltyPoints.tipo == "ganado"
                )
            )
            puntos_val = res_pts.scalar() or 0
        except Exception:
            puntos_val = 0
    puntos_int = int(puntos_val or 0)
    puntos_str = f"{puntos_int:,}".replace(",", ".")
    g_x_p = 100
    try:
        from api.src.loyalty.models import LoyaltyConfig
        l_cfg_res = await db.execute(select(LoyaltyConfig).where(LoyaltyConfig.company_id == sale.company_id))
        l_cfg = l_cfg_res.scalar_one_or_none()
        if l_cfg and l_cfg.guarani_por_punto:
            g_x_p = int(l_cfg.guarani_por_punto)
    except Exception:
        pass
    valor_monetario_str = f"{puntos_int * g_x_p:,}".replace(",", ".")

    # 5. Cupones de Sorteo generados
    cupones_gen = 0
    cupones_tot = 0
    campana_sorteo = "Gran Sorteo"
    try:
        from api.src.cupones.models import CuponTicket
        ct_res = await db.execute(
            select(CuponTicket).where(
                or_(
                    CuponTicket.sale_id == sale.id,
                    CuponTicket.nro_ticket == sale.numero
                )
            )
        )
        ct = ct_res.scalars().first()
        if ct:
            cupones_gen = ct.cantidad
            campana_sorteo = ct.campana_nombre or campana_sorteo
            tot_res = await db.execute(
                select(func.coalesce(func.sum(CuponTicket.cantidad), 0)).where(
                    CuponTicket.cliente_id == ct.cliente_id
                )
            )
            cupones_tot = tot_res.scalar() or cupones_gen
    except Exception:
        pass

    # 6. Fecha local Paraguay (America/Asuncion)
    py_tz = ZoneInfo("America/Asuncion")
    sale_date = getattr(sale, "created_at", None) or datetime.now(timezone.utc)
    if sale_date.tzinfo is None:
        sale_date = sale_date.replace(tzinfo=timezone.utc).astimezone(py_tz)
    else:
        sale_date = sale_date.astimezone(py_tz)
    fecha_str = sale_date.strftime("%d/%m/%Y %H:%M")

    kwargs = {
        "ticket": nro_str,
        "numero": nro_str,
        "monto": total_str,
        "total": total_str,
        "puntos": puntos_str,
        "cliente": cliente_nombre,
        "nombre": cliente_nombre,
        "documento": documento,
        "socio_numero": socio_nro,
        "valor_monetario": valor_monetario_str,
        "fecha": fecha_str,
        "cupones_generados": str(cupones_gen),
        "cupones_totales": str(cupones_tot),
        "campana_sorteo": campana_sorteo,
        "guarani_por_punto": str(g_x_p),
        **(extra or {}),
    }
    message = format_wa_template(template, **kwargs)
    await send_message_to_phone(db, sale.company_id, customer_phone, message)


async def _asentar_venta(db: AsyncSession, sale) -> None:
    """Regla 03-10: si el asiento falla la venta queda, pero el error se ve (Consola de Plataforma)."""
    try:
        await generate_sale_entry(db, str(sale.id))
        await db.commit()
    except Exception:
        logging.getLogger("intelimarket.sales").exception("No se generó el asiento contable de la venta %s", sale.id)
        await db.rollback()
        await db.refresh(sale)


async def fire_sale_side_effects(db: AsyncSession, sale, tipo_comprobante: str) -> None:
    """Email de recibo, WhatsApp, asiento contable InteliCont, emision SIFEN
    y webhook. Solo debe dispararse para una venta realmente confirmada — si
    queda 'pend_aprob_credito' (excede limite de credito, retenida
    para Supervisor+Gerente) todavia no hay nada que facturar ni emitir."""
    if sale.estado in ("pendiente_aprobacion", "pend_aprob_credito"):
        return
    try:
        await emit_sale_completed(
            company_id=sale.company_id,
            sale_id=str(sale.id),
            total=sale.total,
            customer_name="",
        )
    except Exception:
        pass

    customer_email, customer_phone = None, None
    if sale.customer_id:
        customer_email, customer_phone = await _get_customer_email_phone(db, str(sale.customer_id))

    # Send receipt email
    if customer_email:
        try:
            email_service.send_receipt_email(
                to_email=customer_email,
                customer_name="Cliente",
                sale_number=sale.numero,
                total=float(sale.total),
                company_name="InteliMarket",
            )
        except Exception:
            pass

    # WhatsApp: si falla el aviso, el asiento y la factura electrónica siguen
    try:
        await _send_sale_wa(db, sale, customer_phone)
    except Exception:
        logging.getLogger("intelimarket.sales").exception("No se envió el aviso de la venta %s", sale.id)
        await db.rollback()
        await db.refresh(sale)

    # Auto-generate InteliCont entry
    await _asentar_venta(db, sale)

    # Factura electronica. Con Intelifact habilitado para la empresa se emite por el
    # servicio actual (POST /v1/documents); si falla, la venta queda con su estado
    # (pendiente / error_envio / error_datos) y el reintento periodico o el boton la retoman.
    if tipo_comprobante in ("ticket", "factura"):
        try:
            from api.src.intelifact import emision
            _log = logging.getLogger("intelimarket.sales")
            if await emision.config_activa(db, sale.company_id):
                await emision.emitir_venta(db, str(sale.id))
            else:
                # Regla 03-12: solo emisión vía Intelifact; no caer al cliente SIFEN legacy.
                _log.info("Intelifact inactivo para empresa %s; venta %s queda sin emitir", sale.company_id, sale.id)
        except Exception:
            logging.getLogger("intelimarket.sales").exception("Fallo la emision electronica de la venta %s", sale.id)
            await db.rollback()

    # Fire webhook event
    try:
        await send_webhook_async(db, "venta.creada", {
            "sale_id": str(sale.id),
            "company_id": str(sale.company_id),
            "numero": sale.numero,
            "total": float(sale.total),
            "customer_id": str(sale.customer_id) if sale.customer_id else None,
        })
    except Exception:
        pass


@router.post("/sales", response_model=SaleResponse, status_code=status.HTTP_201_CREATED)
async def create_sale(body: SaleCreate, db: AsyncSession = Depends(get_db)):
    try:
        sale = await service.create_sale(db, body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Commit inmediato: la venta tiene que quedar guardada pase lo que pase
    # despues. fire_sale_side_effects hace varias escrituras propias (evento,
    # asiento contable InteliCont) cada una con su try/except -- pero un
    # rollback() disparado adentro de cualquiera de esas ramas corre sobre
    # esta MISMA sesion y se llevaba puesta la venta todavia no comprometida,
    # aunque el except la atajara y el endpoint respondiera 201 igual. Asi
    # confirmamos: create_sale devolvia 201 con todos los datos, pero la fila
    # nunca aparecia en la base -- el commit de get_db() al final del
    # request terminaba comprometiendo una transaccion ya vaciada.
    await db.commit()
    await db.refresh(sale)

    # Si es una venta ya existente devuelta por idempotencia, retornar directamente
    # sin re-ejecutar asientos contables, envios a SIFEN ni webhooks duplicados.
    if getattr(sale, "_is_existing", False):
        return sale

    if sale.estado == "pend_aprob_credito":
        return sale

    try:
        await fire_sale_side_effects(db, sale, body.tipo_comprobante)
    except Exception:
        # La venta ya esta guardada (commit de arriba); un efecto secundario
        # que falle no debe convertirse en un 500 para el cajero, pero tiene que verse.
        logging.getLogger("intelimarket.sales").exception("Fallaron los pasos posteriores de la venta %s", sale.id)
    return sale


@router.get("/companies/{company_id}/sales", response_model=list[SaleResponse])
async def list_sales(
    company_id: str,
    customer_id: str | None = Query(None),
    estado: str | None = Query(None),
    user_id: str | None = Query(None),
    session_id: str | None = Query(None),
    search: str | None = Query(None, description="Búsqueda por número comprobante, RUC/CI o nombre del cliente"),
    punto_emision: str | None = Query(None),
    condicion: str | None = Query(None),
    tipo_comprobante: str | None = Query(None),
    fecha_desde: str | None = Query(None),
    fecha_hasta: str | None = Query(None),
    desde: str | None = Query(None),
    hasta: str | None = Query(None),
    all_dates: bool = Query(False, description="Ignorar rango de fechas al buscar"),
    limit: int = Query(50, le=1000),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    f_desde = fecha_desde or desde
    f_hasta = fecha_hasta or hasta
    return await service.list_sales(
        db,
        company_id,
        customer_id=customer_id,
        estado=estado,
        fecha_desde=f_desde,
        fecha_hasta=f_hasta,
        user_id=user_id,
        session_id=session_id,
        search=search,
        punto_emision=punto_emision,
        condicion=condicion,
        tipo_comprobante=tipo_comprobante,
        all_dates=all_dates,
        limit=limit,
        offset=offset,
    )


@router.get("/sales/{sale_id}", response_model=SaleResponse)
async def get_sale(sale_id: str, db: AsyncSession = Depends(get_db)):
    sale = await service.get_sale(db, sale_id)
    if not sale:
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    return sale


@router.patch("/sales/{sale_id}/ticket")
async def attach_ticket(sale_id: str, body: SaleAttachTicket, db: AsyncSession = Depends(get_db)):
    """Adjunta el ticket ESC/POS ya armado (base64) a una venta que se
    guardó primero sin él -- permite reimprimir después exactamente lo mismo
    que salió por la impresora térmica, sin recalcular nada."""
    ok = await service.attach_escpos_ticket(db, sale_id, body.recibo_escpos_b64)
    if not ok:
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    return {"success": True}


@router.patch("/sales/{sale_id}/customer", response_model=SaleResponse)
async def reopen_sale_customer(sale_id: str, body: SaleReopenCustomer, db: AsyncSession = Depends(get_db)):
    result = await service.reopen_sale_customer(
        db, sale_id, str(body.customer_id) if body.customer_id else None, str(body.autorizado_por_id), body.autorizado_por_nombre,
    )
    if not result:
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    return result


@router.patch("/sales/{sale_id}/payment-method", response_model=SaleResponse)
async def reopen_sale_payment(sale_id: str, body: SaleReopenPayment, db: AsyncSession = Depends(get_db)):
    """Cambia la forma de pago de una venta ya cerrada.
    ⚠️ Operación de alto riesgo — requiere autorización de supervisor y motivo descriptivo.
    Deja trazabilidad completa en el campo `observaciones` de la venta.
    """
    try:
        result = await service.reopen_sale_payment(
            db,
            sale_id,
            body.forma_pago,
            body.motivo,
            str(body.autorizado_por_id),
            body.autorizado_por_nombre,
            str(body.customer_id) if body.customer_id else None,
            voucher=body.voucher,
            lote=body.lote,
            tarjeta_marca=body.tarjeta_marca,
            terminal_ip=body.terminal_ip,
            moneda=body.moneda,
            monto_moneda=body.monto_moneda,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not result:
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    return result


@router.get("/companies/{company_id}/sales/today")
async def sales_today(company_id: str, db: AsyncSession = Depends(get_db)):
    return await service.get_sales_today(db, company_id)


@router.post("/sales/{sale_id}/cancel", response_model=SaleResponse)
async def cancel_sale(
    sale_id: str,
    motivo: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    motivo = (motivo or "").strip()
    sale = await service.get_sale(db, sale_id)
    if sale and await permisos.regla_empresa(db, sale.company_id, permisos.CONTROL_ESTRICTO):
        await permisos.exigir(db, user, sale.company_id, "sales:cancel")
        if not motivo:
            raise HTTPException(status_code=400, detail="Indicá el motivo de la anulación")
    try:
        result = await service.cancel_sale(db, sale_id, motivo=motivo or None, usuario_id=str(user["id"]))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo cancelar la venta")
    # Mismo patron que create_sale: comprometer la reversion (stock, credito,
    # cuenta por cobrar, puntos) ANTES de los efectos secundarios. Antes, un
    # fallo en la notificacion de WhatsApp (que ya paso, ver el fix de
    # _send_sale_wa mas arriba) hacia ROLLBACK de toda la cancelacion sin
    # avisar -- la API respondia error pero quedaba en un estado ambiguo, y
    # si el error se hubiera tragado en silencio la venta hubiera quedado
    # "cancelada" en la respuesta sin que ninguna reversion real se haya
    # guardado.
    await db.commit()
    await db.refresh(result)

    if result.customer_id:
        try:
            _, customer_phone = await _get_customer_email_phone(db, str(result.customer_id))
            if customer_phone:
                await _send_sale_wa(db, result, customer_phone, tipo="venta.cancelada", extra={"TOTAL": f"{float(result.total):,.0f}"})
        except Exception:
            pass
    try:
        await send_webhook_async(db, "venta.anulada", {
            "sale_id": str(result.id),
            "company_id": str(result.company_id),
            "numero": result.numero,
        })
    except Exception:
        pass
    return result


@router.get("/sales/{sale_id}/items")
async def get_sale_items(sale_id: str, db: AsyncSession = Depends(get_db)):
    return await service.get_sale_items(db, sale_id)


@router.put("/sales/{sale_id}", response_model=SaleResponse)
async def update_sale(sale_id: str, body: SaleUpdate, db: AsyncSession = Depends(get_db)):
    result = await service.update_sale(db, sale_id, body)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo actualizar la venta")
    return result


@router.post("/sales/{sale_id}/payments", response_model=SaleResponse)
async def add_payment_to_sale(sale_id: str, body: SaleAddPayment, db: AsyncSession = Depends(get_db)):
    result = await service.add_payment(db, sale_id, body)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    sale = result["sale"]
    # Mismo motivo que cancel_sale: comprometer el pago ya registrado antes
    # de que una notificacion pueda hacer rollback de todo.
    await db.commit()
    await db.refresh(sale)
    # WhatsApp payment notification
    if sale.customer_id:
        try:
            _, customer_phone = await _get_customer_email_phone(db, str(sale.customer_id))
            if customer_phone:
                await _send_sale_wa(db, sale, customer_phone, tipo="pago.recibido", extra={"MONTO": f"{float(body.monto):,.0f}"})
        except Exception:
            pass
    # Auto-generate InteliCont entry if not yet created
    await _asentar_venta(db, sale)
    # Fire webhook event
    try:
        await send_webhook_async(db, "pago.recibido", {
            "sale_id": str(sale.id),
            "company_id": str(sale.company_id),
            "monto": float(body.monto),
            "payment_method_id": str(body.payment_method_id) if body.payment_method_id else None,
        })
    except Exception:
        pass
    return sale


@router.post("/sales/{sale_id}/link-quote")
async def link_quote(sale_id: str, body: SaleLinkQuote, db: AsyncSession = Depends(get_db)):
    result = await service.link_quote(db, sale_id, str(body.quote_id))
    if not result:
        raise HTTPException(status_code=404, detail="Venta o cotización no encontrada")
    return {"message": "Cotización vinculada", "sale_id": sale_id, "quote_id": str(body.quote_id)}


@router.post("/sales/{sale_id}/link-order")
async def link_order(
    sale_id: str, body: SaleLinkOrder, db: AsyncSession = Depends(get_db), user=Depends(require_auth)
):
    sale = await service.get_sale(db, sale_id)
    if sale:
        await permisos.exigir(db, user, sale.company_id, "orders:manage")
    result = await service.link_order(db, sale_id, str(body.order_id))
    if not result:
        raise HTTPException(status_code=404, detail="Venta o pedido no encontrado")
    return {"message": "Pedido vinculado", "sale_id": sale_id, "order_id": str(body.order_id)}


@router.get("/sales/customer-offers/{customer_id}")
async def get_active_customer_offers_for_pos(
    customer_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Consulta ofertas 1-a-1 activas para aplicar en el POS al ingresar el documento del cliente."""
    from api.src.customer360.service import get_customer_offers
    try:
        offers = await get_customer_offers(db, str(user["company_id"]), customer_id)
        # Filtrar solo aquellas ofertas vigentes y no usadas
        return [o for o in offers if o.get("is_active")]
    except Exception as e:
        return []

