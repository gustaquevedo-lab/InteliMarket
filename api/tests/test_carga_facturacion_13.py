"""Tests para Tarea 1.3 Carga y facturación (03-01..03-06, 03-12, 04-01..04-05)."""

from datetime import date, datetime, timezone
from decimal import Decimal
import uuid
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

from api.src.viajes.models import Trip, TripStop
from api.src.viajes.schemas import BatchInvoiceRequest, TripCreate, TripStopAssign
from api.src.sales_orders.models import SalesOrder, SalesOrderItem
from api.src.products.models import Product
from api.src.customers.models import Customer
from api.src.inventory.models import Stock
from api.src.sales.models import Sale
from api.src.sales.schemas import SaleCreate, SaleItemInput
from api.src.fiscal.models import PuntoEmisionSecuencia
from api.src.sifen.models import SifenTimbrado


def _res_scalar(val):
    r = MagicMock()
    r.scalar_one_or_none.return_value = val
    r.scalar.return_value = val
    return r


def _res_list(items):
    r = MagicMock()
    r.scalars.return_value.all.return_value = items
    r.all.return_value = items
    return r


# ── 04-04: Múltiples viajes por cobrador y fecha con chofer y ayudante ───────

@pytest.mark.asyncio
async def test_create_trip_allows_multiple_per_cobrador_and_fecha():
    from api.src.viajes.service import create_trip

    cid = str(uuid.uuid4())
    cob = str(uuid.uuid4())
    desp = str(uuid.uuid4())
    db = AsyncMock()
    added = []
    db.add = MagicMock(side_effect=added.append)

    t1 = await create_trip(db, TripCreate(
        company_id=cid, cobrador_id=cob, patente="ABC123", fecha=date(2026, 12, 25),
        despachante_id=desp, chofer_nombre="Juan", ayudante_nombre="Pedro",
    ))
    t2 = await create_trip(db, TripCreate(
        company_id=cid, cobrador_id=cob, patente="DEF456", fecha=date(2026, 12, 25),
        despachante_id=desp, chofer_nombre="Luis", ayudante_nombre="Mario",
    ))
    assert len(added) == 2
    assert t1.chofer_nombre == "Juan" and t1.ayudante_nombre == "Pedro"
    assert t2.chofer_nombre == "Luis" and t2.ayudante_nombre == "Mario"


# ── 03-01 / 04-01 / 04-02: bloqueos de update_trip_stops ─────────────────────

@pytest.mark.asyncio
async def test_update_trip_stops_blocks_printed_or_invoiced():
    from api.src.viajes.service import update_trip_stops

    trip = Trip(
        id=uuid.uuid4(), company_id=uuid.uuid4(), cobrador_id=uuid.uuid4(),
        patente="ABC123", fecha=date(2026, 12, 25), estado="armando",
        despachante_id=uuid.uuid4(), orden_carga_impresa=True,
    )
    db = AsyncMock()
    with patch("api.src.viajes.service._get_trip_or_404", return_value=trip):
        with pytest.raises(HTTPException) as exc:
            await update_trip_stops(db, str(trip.id), [], str(trip.company_id))
    assert exc.value.status_code == 400

    trip.orden_carga_impresa = False
    trip.facturado_at = datetime.now(timezone.utc)
    with patch("api.src.viajes.service._get_trip_or_404", return_value=trip):
        with pytest.raises(HTTPException) as exc2:
            await update_trip_stops(db, str(trip.id), [], str(trip.company_id))
    assert exc2.value.status_code == 400


@pytest.mark.asyncio
async def test_update_trip_stops_rejects_zero_price_or_bad_total():
    from api.src.viajes.service import update_trip_stops

    cid = uuid.uuid4()
    trip = Trip(
        id=uuid.uuid4(), company_id=cid, cobrador_id=uuid.uuid4(),
        patente="ABC123", fecha=date(2026, 12, 25), estado="armando",
        despachante_id=uuid.uuid4(), orden_carga_impresa=False, facturado_at=None,
    )
    order = SalesOrder(
        id=uuid.uuid4(), company_id=cid, customer_id=uuid.uuid4(),
        numero="PV-20261225-000001", estado="aprobado", sale_id=None, total=Decimal("10000"),
    )
    bad_item = SalesOrderItem(
        id=uuid.uuid4(), order_id=order.id, product_id=uuid.uuid4(),
        cantidad=Decimal("2"), precio_unitario=Decimal("0"), descuento_unitario=Decimal("0"),
        total=Decimal("0"),
    )
    db = AsyncMock()
    db.execute.side_effect = [_res_scalar(order), _res_list([bad_item])]

    with patch("api.src.viajes.service._get_trip_or_404", return_value=trip):
        with pytest.raises(HTTPException) as exc:
            await update_trip_stops(
                db, str(trip.id),
                [TripStopAssign(sales_order_id=str(order.id), customer_id=str(order.customer_id), orden_visita=1)],
                str(cid),
            )
    assert exc.value.status_code == 400
    assert "precio 0" in exc.value.detail


# ── 03-02 / 03-03: validate_trip_batch detecta faltante agregado ─────────────

@pytest.mark.asyncio
async def test_validate_trip_batch_detects_stock_shortage_and_header_mismatch():
    from api.src.viajes.service import validate_trip_batch

    cid = uuid.uuid4()
    wh = uuid.uuid4()
    pid = uuid.uuid4()
    trip = Trip(id=uuid.uuid4(), company_id=cid, cobrador_id=uuid.uuid4(), warehouse_id=wh,
                patente="XYZ", fecha=date(2026, 12, 25), estado="armando", despachante_id=uuid.uuid4())
    order = SalesOrder(id=uuid.uuid4(), company_id=cid, warehouse_id=wh, numero="PV-1",
                       estado="aprobado", sale_id=None, total=Decimal("50000"))
    stop = TripStop(id=uuid.uuid4(), trip_id=trip.id, sales_order_id=order.id,
                    customer_id=uuid.uuid4(), orden_visita=1)
    item = SalesOrderItem(id=uuid.uuid4(), order_id=order.id, product_id=pid,
                          cantidad=Decimal("10"), precio_unitario=Decimal("4000"),
                          descuento_unitario=Decimal("0"), total=Decimal("40000"))
    prod = Product(id=pid, sku="P1", nombre="Coca", tipo="producto", peso_kg=Decimal("1"))
    stock = Stock(id=uuid.uuid4(), product_id=pid, warehouse_id=wh, cantidad=5)

    db = AsyncMock()
    db.execute.side_effect = [
        _res_list([stop]),
        _res_scalar(order),
        _res_list([item]),
        _res_list([prod]),
        _res_scalar(stock),
    ]
    with patch("api.src.viajes.service._get_trip_or_404", return_value=trip):
        res = await validate_trip_batch(db, str(trip.id), str(cid))

    assert res["ok"] is False
    assert len(res["faltantes"]) == 1
    assert res["faltantes"][0]["faltante"] == 5
    assert any("distinto al detalle" in e for e in res["errores"])


# ── 03-03: _deduct_stock_for_sale no trunca decimales (2.5 -> 3) ─────────────

@pytest.mark.asyncio
async def test_deduct_stock_ceils_fractional_quantity():
    from api.src.sales.service import _deduct_stock_for_sale

    pid = uuid.uuid4()
    wh = uuid.uuid4()
    stock = Stock(id=uuid.uuid4(), product_id=pid, warehouse_id=wh, cantidad=10)
    sale = Sale(id=uuid.uuid4(), company_id=uuid.uuid4(), numero="001-001-0306460")
    data = SaleCreate(
        company_id=sale.company_id,
        warehouse_id=wh,
        items=[SaleItemInput(product_id=pid, cantidad=Decimal("2.5"), precio_unitario=Decimal("1000"))],
    )
    db = AsyncMock()
    db.add = MagicMock()
    db.execute.side_effect = [
        _res_list([]),          # servicios
        _res_scalar(stock),     # stock row
        _res_list([]),          # lots
    ]
    await _deduct_stock_for_sale(db, sale, data)
    assert stock.cantidad == 7  # 10 - ceil(2.5) = 7 (antes truncaba a 2 -> 8)


@pytest.mark.asyncio
@pytest.mark.parametrize("estricto", [True, False])
async def test_sin_deposito_solo_vende_quien_no_tiene_control_estricto(estricto):
    from api.src.sales.service import _deduct_stock_for_sale

    pid = uuid.uuid4()
    stock = Stock(id=uuid.uuid4(), product_id=pid, warehouse_id=uuid.uuid4(), cantidad=10)
    sale = Sale(id=uuid.uuid4(), company_id=uuid.uuid4(), numero="001-001-0306461")
    data = SaleCreate(company_id=sale.company_id, items=[SaleItemInput(product_id=pid, cantidad=Decimal("2"), precio_unitario=Decimal("1000"))])
    db = AsyncMock()
    db.add = MagicMock()
    db.execute.side_effect = [_res_list([]), _res_scalar(stock), _res_list([])]
    with patch("api.src.sales_orders.permisos.regla_empresa", AsyncMock(return_value=estricto)):
        if estricto:
            with pytest.raises(ValueError, match="depósito"):
                await _deduct_stock_for_sale(db, sale, data)
            assert stock.cantidad == 10
        else:
            await _deduct_stock_for_sale(db, sale, data)
            assert stock.cantidad == 8


# ── 03-04 / 04-02: romaneo por sector en cajas + sueltas y marca impreso ─────

@pytest.mark.asyncio
async def test_get_trip_romaneo_groups_cajas_y_marca_impresa():
    from api.src.viajes.service import get_trip_romaneo

    cid = uuid.uuid4()
    pid = uuid.uuid4()
    cat_id = uuid.uuid4()
    trip = Trip(id=uuid.uuid4(), company_id=cid, cobrador_id=uuid.uuid4(), patente="CH1",
                fecha=date(2026, 12, 25), estado="armando", despachante_id=uuid.uuid4(),
                orden_carga_impresa=False)
    order = SalesOrder(id=uuid.uuid4(), company_id=cid, customer_id=uuid.uuid4(), numero="PV-1",
                       condicion="contado", total=Decimal("260000"), sale_id=None)
    stop = TripStop(id=uuid.uuid4(), trip_id=trip.id, sales_order_id=order.id,
                    customer_id=order.customer_id, orden_visita=1)
    cust = Customer(id=order.customer_id, razon_social="Cliente Uno", ruc="80012345-6", direccion="Av 1")
    item = SalesOrderItem(id=uuid.uuid4(), order_id=order.id, product_id=pid,
                          cantidad=Decimal("26"), precio_unitario=Decimal("10000"), total=Decimal("260000"))
    prod = Product(id=pid, sku="0755", nombre="Coca 2L", categoria_id=cat_id,
                   unidades_por_caja=12, peso_kg=Decimal("2"))

    db = AsyncMock()
    db.execute.side_effect = [
        _res_list([stop]),
        _res_scalar(order),
        _res_scalar(cust),
        _res_list([item]),
        _res_scalar(prod),
        _res_scalar("Bebidas"),
    ]
    with patch("api.src.viajes.service._get_trip_or_404", return_value=trip):
        out = await get_trip_romaneo(db, str(trip.id), str(cid), mark_printed=True)

    assert trip.orden_carga_impresa is True
    assert out["orden_carga_impresa"] is True
    assert out["total_monto"] == 260000
    assert out["sectores"][0]["sector"] == "Bebidas"
    p = out["sectores"][0]["productos"][0]
    assert p["cajas"] == 2 and p["unidades_sueltas"] == 2.0
    assert p["peso_kg"] == 52.0
    db.commit.assert_called_once()


# ── 03-05 / 04-03 / 04-05: invoice_trip_batch e idempotencia ─────────────────

@pytest.mark.asyncio
async def test_invoice_trip_batch_opens_session_links_stops_and_is_idempotent():
    from api.src.viajes.service import invoice_trip_batch

    cid = uuid.uuid4()
    uid = uuid.uuid4()
    trip = Trip(id=uuid.uuid4(), company_id=cid, cobrador_id=uuid.uuid4(), patente="CH1",
                fecha=date(2026, 12, 25), estado="armando", despachante_id=uid,
                route_session_id=None, facturado_at=None)
    order = SalesOrder(id=uuid.uuid4(), company_id=cid, customer_id=uuid.uuid4(), numero="PV-1",
                       condicion="contado", total=Decimal("100000"), sale_id=None, estado="aprobado")
    stop = TripStop(id=uuid.uuid4(), trip_id=trip.id, sales_order_id=order.id,
                    customer_id=order.customer_id, orden_visita=1)
    item = SalesOrderItem(id=uuid.uuid4(), order_id=order.id, product_id=uuid.uuid4(),
                          cantidad=Decimal("2"), precio_unitario=Decimal("50000"),
                          descuento_pct=Decimal("0"), iva_tasa=Decimal("10"), total=Decimal("100000"))
    fake_session = MagicMock(id=uuid.uuid4(), monto_a_rendir=Decimal("0"))
    fake_sale = Sale(id=uuid.uuid4(), company_id=cid, numero="001-001-0306460", total=Decimal("100000"))

    db = AsyncMock()
    db.execute.side_effect = [
        _res_scalar(trip),          # FOR UPDATE trip
        _res_list([stop]),          # stops
        _res_scalar(order),         # FOR UPDATE order
        _res_list([item]),          # order_items
    ]
    with patch("api.src.viajes.service.validate_trip_batch", return_value={"ok": True, "errores": [], "faltantes": [], "total_pedidos": 1, "total_monto": 100000, "total_peso_kg": 1.0}), \
         patch("api.src.ruta_caja.service.open_route_session", return_value=fake_session) as mock_open, \
         patch("api.src.sales_orders.service.release_stock_for_order") as mock_rel, \
         patch("api.src.sales.service.create_sale", return_value=fake_sale) as mock_sale, \
         patch("api.src.intelifact.emision.config_activa", return_value=False), \
         patch("api.src.intelicont.service.generate_sale_entry"):
        res = await invoice_trip_batch(db, str(trip.id), str(cid), str(uid), BatchInvoiceRequest(punto_emision="001"))

    assert res["idempotent"] is False
    assert res["total_facturado"] == 100000
    assert res["route_session_id"] == str(fake_session.id)
    assert stop.route_session_id == fake_session.id
    assert order.estado == "facturado" and order.sale_id == fake_sale.id
    assert trip.facturado_at is not None
    mock_open.assert_called_once()
    assert mock_open.call_args.kwargs["allow_multiple"] is True
    mock_rel.assert_called_once()
    assert mock_sale.call_args.args[1].skip_credit_check is True

    # Re-llamada idempotente no vuelve a crear facturas
    db.execute.side_effect = [_res_scalar(trip), _res_list([fake_sale])]
    res2 = await invoice_trip_batch(db, str(trip.id), str(cid), str(uid), BatchInvoiceRequest(punto_emision="001"))
    assert res2["idempotent"] is True
    assert len(res2["facturas"]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("plazo_pedido, dias", [(32, 32), (None, 20)])
async def test_factura_vence_al_plazo_del_pedido_o_del_cliente(plazo_pedido, dias):
    from datetime import datetime, timedelta
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo
    from api.src.viajes.service import invoice_trip_batch

    cid, uid = uuid.uuid4(), uuid.uuid4()
    trip = Trip(id=uuid.uuid4(), company_id=cid, cobrador_id=uuid.uuid4(), patente="CH1",
                fecha=date(2026, 1, 1), estado="armando", route_session_id=None, facturado_at=None)
    order = SalesOrder(id=uuid.uuid4(), company_id=cid, customer_id=uuid.uuid4(), numero="PV-1", condicion="credito",
                       plazo_dias=plazo_pedido, total=Decimal("1000"), sale_id=None, estado="aprobado")
    stop = TripStop(id=uuid.uuid4(), trip_id=trip.id, sales_order_id=order.id, orden_visita=1)
    item = SalesOrderItem(id=uuid.uuid4(), order_id=order.id, product_id=uuid.uuid4(), cantidad=Decimal("1"),
                          precio_unitario=Decimal("1000"), descuento_pct=Decimal("0"), iva_tasa=Decimal("10"), total=Decimal("1000"))
    db = AsyncMock()
    db.execute.side_effect = [_res_scalar(trip), _res_list([stop]), _res_scalar(order), _res_list([item])]
    venta = Sale(id=uuid.uuid4(), company_id=cid, numero="1", total=Decimal("1000"))
    with patch("api.src.viajes.service.validate_trip_batch", return_value={"ok": True, "total_monto": 1000}), \
         patch("api.src.sales_orders.service.release_stock_for_order"), \
         patch("api.src.credit_accounts.service.get_credit_account_by_customer", return_value=SimpleNamespace(dias_plazo=20)), \
         patch("api.src.sales.service.create_sale", return_value=venta) as crear, \
         patch("api.src.intelicont.service.generate_sale_entry"):
        await invoice_trip_batch(db, str(trip.id), str(cid), str(uid), BatchInvoiceRequest(abrir_caja=False, emitir_sifen=False))
    hoy = datetime.now(ZoneInfo("America/Asuncion")).date()
    assert crear.call_args.args[1].fecha_vencimiento == hoy + timedelta(days=dias)


# ── 03-06 / 03-12: numeración fiscal y sin fallback legacy SIFEN ─────────────

@pytest.mark.asyncio
async def test_reserve_fiscal_number_sequence_and_no_legacy_sifen():
    from api.src.fiscal.service import reserve_fiscal_invoice_number
    from api.src.sales.router import fire_sale_side_effects

    sec = PuntoEmisionSecuencia(
        id=uuid.uuid4(), company_id=uuid.uuid4(), timbrado_id=uuid.uuid4(),
        establecimiento="001", punto_emision="001", tipo_documento="factura",
        numero_actual=306460, numero_final=9999999, activo=True,
    )
    timb = SifenTimbrado(
        id=sec.timbrado_id, company_id=sec.company_id, numero="17090459",
        fecha_inicio=date(2024, 3, 13), fecha_fin=date(2028, 12, 31), activo=True,
    )
    db = AsyncMock()
    db.execute.side_effect = [_res_scalar(sec), _res_scalar(timb)]
    num = await reserve_fiscal_invoice_number(db, str(sec.company_id), "001", "factura")
    assert num == "001-001-0306460"
    assert sec.numero_actual == 306461

    sale = Sale(id=uuid.uuid4(), company_id=sec.company_id, numero=num, total=Decimal("50000"), customer_id=None)
    with patch("api.src.sales.router.emit_sale_completed"), \
         patch("api.src.sales.router.generate_sale_entry"), \
         patch("api.src.sales.router.send_webhook_async"), \
         patch("api.src.intelifact.emision.config_activa", return_value=False), \
         patch("api.src.sifen.service.send_sale_to_sifen") as mock_legacy_sifen:
        await fire_sale_side_effects(db, sale, "factura")
    mock_legacy_sifen.assert_not_called()


@pytest.mark.asyncio
async def test_camion_con_exceso_avisa_y_se_puede_aceptar():
    from fastapi import HTTPException
    from api.src.viajes.models import TripVehicle
    from api.src.viajes.service import confirm_trip

    cid = uuid.uuid4()
    trip = Trip(id=uuid.uuid4(), company_id=cid, cobrador_id=uuid.uuid4(), patente="HBV116",
                fecha=date(2026, 12, 23), estado="armando", despachante_id=uuid.uuid4())
    stop = TripStop(id=uuid.uuid4(), trip_id=trip.id, sales_order_id=uuid.uuid4(), customer_id=uuid.uuid4(), orden_visita=1)
    camion = TripVehicle(company_id=cid, patente="HBV116", max_weight_kg=Decimal("1800"))
    peso = MagicMock()
    peso.scalar.return_value = Decimal("3545.69")
    for aceptar in (False, True):
        db = AsyncMock()
        db.execute.side_effect = [_res_list([stop]), peso, _res_scalar(camion)]
        with patch("api.src.viajes.service._get_trip_or_404", return_value=trip):
            if aceptar:
                assert (await confirm_trip(db, str(trip.id), str(cid), aceptar_exceso=True)).estado == "listo"
            else:
                with pytest.raises(HTTPException) as e:
                    await confirm_trip(db, str(trip.id), str(cid))
                assert e.value.status_code == 409
