"""Tests para Tarea 1.4 Devoluciones y notas (03-13, 03-16, 03-17, 03-19, 03-21, 03-23, 03-24)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid
import httpx
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

from api.src.returns.models import Return, ReturnItem
from api.src.returns.schemas import ReturnApprove, ReturnCreate, ReturnItemInput
from api.src.sales.models import Sale, SaleItem
from api.src.sales_orders.models import SalesOrder, SalesOrderItem
from api.src.inventory.models import InventoryMovement, Stock
from api.src.fiscal.models import NotaCreditoDebito
from api.src.viajes.models import Trip, TripStop, TripStopItem
from api.src.viajes.schemas import StopConfirmInput, TripStopItemConfirm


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


@pytest.fixture(autouse=True)
def _sin_reflejo(request, monkeypatch):
    """El reflejo de la nota en `sales` consulta la base: se prueba en notas_credito.sh y anulaciones.sh; acá, solo su forma."""
    if "reflejo" not in request.node.name:
        monkeypatch.setattr("api.src.returns.service._reflejar_en_ventas", AsyncMock())


@pytest.mark.asyncio
@pytest.mark.parametrize("estricto", [True, False])
async def test_reflejo_de_la_nota_en_ventas(estricto):
    from api.src.returns.service import _reflejar_en_ventas
    nota = Return(id=uuid.uuid4(), company_id=uuid.uuid4(), numero="DEV-1", motivo="x", total=Decimal(21500), iva_10=Decimal(1000), iva_5=Decimal(500), vendedor_codigo="7")
    items = [ReturnItem(product_id=uuid.uuid4(), cantidad=Decimal(1), precio_unitario=Decimal(t), total=Decimal(t), iva_monto=Decimal(i), iva_tasa=Decimal(k))
             for t, i, k in ((11000, 1000, 10), (10500, 500, 5))]
    added, db = [], AsyncMock()
    db.add = MagicMock(side_effect=added.append)
    with patch("api.src.returns.service.regla_empresa", AsyncMock(return_value=estricto)):
        await _reflejar_en_ventas(db, nota, items, None, NotaCreditoDebito(numero="001-001-0053561"), False)
    if not estricto:   # Supermercado sigue igual
        assert added == []
        return
    v = next(x for x in added if isinstance(x, Sale))
    assert (v.id, v.numero, v.tipo_comprobante, v.vendedor_codigo) == (nota.id, "NC001-001-0053561", "notacredito", "7")
    assert (v.total, v.base_gravada_10, v.base_gravada_5, v.base_exenta, v.iva_10, v.iva_5) == (-21500, -10000, -10000, 0, -1000, -500)
    assert [i.total for i in added if isinstance(i, SaleItem)] == [-11000, -10500]


# ── 03-17: tope 48h en Supermercado vs sin tope en Distribuidora ─────────────

@pytest.mark.asyncio
async def test_returns_max_hours_supermercado_vs_distribuidora():
    from api.src.returns.service import create_return

    cid = uuid.uuid4()
    sale = Sale(
        id=uuid.uuid4(),
        company_id=cid,
        customer_id=uuid.uuid4(),
        numero="001-001-0000100",
        fecha=datetime.now(timezone.utc) - timedelta(days=35),
        total=Decimal("500000"),
        vendedor_codigo="4059",
    )
    data = ReturnCreate(
        company_id=cid,
        sale_id=sale.id,
        motivo="corto_vencimiento",
        items=[ReturnItemInput(product_id=uuid.uuid4(), cantidad=Decimal("1"), precio_unitario=Decimal("100000"))],
    )

    # Supermercado (48h por defecto / None) -> rechaza factura de 35 días
    db = AsyncMock()
    db.add = MagicMock()
    db.execute.side_effect = [_res_scalar(sale), _res_scalar(None)]
    with patch("api.src.returns.service.generate_return_number", return_value="DEV-20261225-000001"), \
         patch("api.src.returns.service._acreditado", return_value={}):
        with pytest.raises(ValueError, match="48 horas"):
            await create_return(db, data)

    # Distribuidora (returns_max_hours = 0) -> permite y hereda vendedor_codigo
    db2 = AsyncMock()
    db2.add = MagicMock()
    db2.execute.side_effect = [
        _res_scalar(sale),
        _res_scalar("0"),          # returns_max_hours = 0
        _res_list([]),             # sale items
        _res_scalar("Producto"),   # product name
        _res_scalar(Decimal("0")), # ya acreditado
    ]
    with patch("api.src.returns.service.generate_return_number", return_value="DEV-20261225-000002"), \
         patch("api.src.returns.service.regla_empresa", return_value=False), \
         patch("api.src.returns.service._acreditado", return_value={}):
        ret = await create_return(db2, data)
    assert ret.vendedor_codigo == "4059"
    assert ret.total == Decimal("100000")


# ── 03-16: extraer punto de emisión desde factura migrada 15 dígitos y tope ──

def test_extract_punto_emision_from_legacy_15_digits():
    from api.src.returns.service import _extract_punto_emision_from_sale

    s1 = Sale(numero="306459", factura_numero="200010010306459")
    assert _extract_punto_emision_from_sale(s1) == "001"
    s2 = Sale(numero="001-003-0000042", factura_numero=None)
    assert _extract_punto_emision_from_sale(s2) == "003"


@pytest.mark.asyncio
async def test_create_return_blocks_exceeding_original_invoice():
    from api.src.returns.service import create_return

    cid = uuid.uuid4()
    sale = Sale(
        id=uuid.uuid4(), company_id=cid, numero="001-001-0306459",
        fecha=datetime.now(timezone.utc), total=Decimal("100000"),
    )
    data = ReturnCreate(
        company_id=cid, sale_id=sale.id, es_descuento=True,
        monto_descuento=Decimal("60000"), iva_tasa_descuento=Decimal("10"),
        motivo="acuerdo_comercial",
    )
    db = AsyncMock()
    db.add = MagicMock()
    db.execute.side_effect = [
        _res_scalar(sale),
        _res_scalar("0"),
        _res_scalar(Decimal("50000")),  # ya acreditado 50.000 + 60.000 > 100.000
    ]
    with patch("api.src.returns.service.generate_return_number", return_value="DEV-1"):
        with pytest.raises(ValueError, match="supera el total"):
            await create_return(db, data)


# ── 03-16: lo devuelto en el sistema anterior tambien cuenta ─────────────────

async def _acreditado_de(estricto):
    from api.src.returns.service import _acreditado
    cid, pid, l1, l2, otra = (uuid.uuid4() for _ in range(5)); D = Decimal
    db = AsyncMock()
    db.execute.side_effect = [
        _res_list([(cid, False, l1, pid, D(2), D(2000)),        # nota propia, con su renglon
                   (cid, False, None, pid, D(3), D(3000)),      # nota importada: solo dice el producto
                   (cid, False, otra, pid, D(2), D(2000)),      # nota importada vieja: apunta a su propio renglon
                   (cid, True, l1, pid, D(9), D(900))]),        # descuento: no gasta cantidad
        _res_list([(l1, pid, D(4)), (l2, pid, D(10))]),
    ]
    with patch("api.src.returns.service.regla_empresa", return_value=estricto):
        r = await _acreditado(db, uuid.uuid4())
    return r.get(str(l1)), r.get(str(l2))


@pytest.mark.asyncio
async def test_lo_devuelto_en_el_sistema_anterior_se_reparte_por_producto():
    assert await _acreditado_de(True) == ((Decimal(4), Decimal(4000)), (Decimal(3), Decimal(3000)))


@pytest.mark.asyncio
async def test_sin_control_estricto_las_devoluciones_cuentan_como_antes():
    assert await _acreditado_de(False) == ((Decimal(11), Decimal(2900)), None)


@pytest.mark.asyncio
@pytest.mark.parametrize("pedido,ya,espera", [
    ([1], (Decimal(2), Decimal(668)), 332),      # 3 unidades por 1000: 334 + 334 + 332, nunca 1002
    ([1, 1], (Decimal(2), Decimal(668)), None),  # el mismo renglon dos veces no pasa el saldo
    ([1], (Decimal(0), Decimal(0)), 334),
])
async def test_la_ultima_nota_del_renglon_se_lleva_el_saldo(pedido, ya, espera):
    from api.src.returns.service import create_return
    cid, pid = uuid.uuid4(), uuid.uuid4()
    sale = Sale(id=uuid.uuid4(), company_id=cid, numero="1", total=Decimal(1000), warehouse_id=uuid.uuid4())
    si = SaleItem(id=uuid.uuid4(), sale_id=sale.id, product_id=pid, cantidad=Decimal(3), precio_unitario=Decimal(400), descuento_monto=Decimal(200), total=Decimal(1000))
    data = ReturnCreate(company_id=cid, sale_id=sale.id, motivo="faltante", items=[
        ReturnItemInput(product_id=pid, descripcion="x", cantidad=Decimal(c), precio_unitario=Decimal(400)) for c in pedido])
    db = AsyncMock(); db.add = MagicMock()
    db.execute.side_effect = [_res_scalar(sale), _res_list([si]), _res_scalar(ya[1])]
    with patch("api.src.returns.service.generate_return_number", return_value="DEV-1"), \
         patch("api.src.returns.service.regla_empresa", return_value=True), \
         patch("api.src.returns.service._acreditado", return_value={str(si.id): ya}):
        if espera is None:
            with pytest.raises(ValueError, match="Disponible para devolver"):
                await create_return(db, data)
        else:
            assert (await create_return(db, data)).total == espera


# ── 03-19: NC por descuento sin mercadería no toca stock ─────────────────────

@pytest.mark.asyncio
async def test_discount_credit_note_computes_iva_and_skips_stock():
    from api.src.returns.service import create_return, approve_return

    cid = uuid.uuid4()
    sale = Sale(
        id=uuid.uuid4(), company_id=cid, numero="306459", factura_numero="200010010306459",
        fecha=datetime.now(timezone.utc), total=Decimal("500000"), vendedor_codigo="4059",
    )
    data = ReturnCreate(
        company_id=cid, sale_id=sale.id, es_descuento=True,
        monto_descuento=Decimal("110000"), iva_tasa_descuento=Decimal("10"),
        motivo="acuerdo_comercial",
    )
    db = AsyncMock()
    db.add = MagicMock()
    db.execute.side_effect = [_res_scalar(sale), _res_scalar("0"), _res_scalar(Decimal("0"))]
    with patch("api.src.returns.service.generate_return_number", return_value="DEV-DESC-1"):
        ret = await create_return(db, data)

    assert ret.es_descuento is True
    assert ret.total == Decimal("110000")
    assert ret.iva_10 == Decimal("10000")
    assert ret.subtotal == Decimal("100000")

    # Aprobar NC descuento -> genera NotaCreditoDebito, NO toca Stock ni InventoryMovement
    added = []
    db_app = AsyncMock()
    db_app.add = MagicMock(side_effect=added.append)
    db_app.execute.side_effect = [
        _res_list([]),             # return_items vacío
        _res_scalar(sale),         # sale
        _res_scalar("17090459"),   # timbrado
        _res_list([]),             # AR
        _res_list([]),             # SalePayment
    ]
    with patch("api.src.returns.service.get_return", return_value=ret), \
         patch("api.src.returns.service.reserve_fiscal_invoice_number", return_value="001-001-0053502"):
        await approve_return(db_app, str(ret.id), ReturnApprove(aprobado_por=uuid.uuid4()))

    assert not any(isinstance(x, (Stock, InventoryMovement)) for x in added)
    ncs = [x for x in added if isinstance(x, NotaCreditoDebito)]
    assert len(ncs) == 1
    assert ncs[0].es_descuento is True
    assert ncs[0].vendedor_codigo == "4059"
    assert ncs[0].numero == "001-001-0053502"


# ── 03-21: devolución física de 2.5 kg suma ceil (3) ─────────────────────────

@pytest.mark.asyncio
async def test_approve_return_ceils_fractional_quantity():
    from api.src.returns.service import approve_return

    cid = uuid.uuid4()
    wh = uuid.uuid4()
    pid = uuid.uuid4()
    ret = Return(
        id=uuid.uuid4(), company_id=cid, warehouse_id=wh, sale_id=None,
        numero="DEV-2", tipo="devolucion", motivo="faltante", estado="pendiente",
        es_descuento=False, total=Decimal("25000"), subtotal=Decimal("22727"), iva_10=Decimal("2273"),
    )
    ri = ReturnItem(
        id=uuid.uuid4(), return_id=ret.id, product_id=pid,
        cantidad=Decimal("2.5"), precio_unitario=Decimal("10000"), iva_tasa=Decimal("10"),
        iva_monto=Decimal("2273"), total=Decimal("25000"),
    )
    st = Stock(id=uuid.uuid4(), warehouse_id=wh, product_id=pid, cantidad=10)
    db = AsyncMock()
    db.add = MagicMock()
    db.execute.side_effect = [_res_list([ri]), _res_scalar(st)]
    with patch("api.src.returns.service.get_return", return_value=ret), \
         patch("api.src.fiscal.service.get_fiscal_config", return_value=None):
        await approve_return(db, str(ret.id), ReturnApprove(aprobado_por=uuid.uuid4(), warehouse_id=wh))
    assert st.cantidad == 13  # 10 + ceil(2.5) = 13


# ── 03-13: emisión electrónica NC vía Intelifact ─────────────────────────────

@pytest.mark.asyncio
async def test_armar_y_emitir_nota_credito_intelifact():
    from api.src.intelifact import emision as em

    fac = {"cdc": "01800123456001001000000122026120112345678901", "total": 200000}
    nota = {"id": uuid.uuid4(), "motivo": "Acuerdo comercial", "iva_10": 10000, "iva_5": 0, "total": 110000,
            "created_at": datetime(2026, 12, 20, 14, 0, tzinfo=timezone.utc)}

    # Sin CDC -> error
    with pytest.raises(ValueError, match="CDC"):
        em.armar_nota_credito(nota, [], None, {"cdc": None, "total": 200000}, ("001", "001"))

    # Monto supera factura -> error (evita rechazo 2417)
    with pytest.raises(ValueError, match="supera"):
        em.armar_nota_credito({**nota, "total": 250000}, [], None, fac, ("001", "001"))

    doc = em.armar_nota_credito(nota, [], {"razon_social": "Cliente SA", "ruc": "80012345-6"}, fac, ("001", "001"))
    assert doc["documentType"] == 5
    assert doc["associatedDocumentCdc"] == fac["cdc"]
    assert doc["items"][0]["taxPercent"] == 10 and doc["items"][0]["unitPrice"] == 110000

    # emitir_nota_credito envía con idempotency-key nc-{id}
    seen = []
    def handler(req: httpx.Request):
        seen.append(req)
        return httpx.Response(200, json={"status": "APPROVED", "cdc": "9999", "documentNumber": "001-001-0053502", "qrUrl": "https://qr"})

    db = AsyncMock()
    db.execute.side_effect = [
        MagicMock(mappings=lambda: MagicMock(first=lambda: {**nota, "company_id": uuid.uuid4(), "sale_id": uuid.uuid4(), "numero": "001-001-0053502", "sifen_estado": None, "cdc": None})),
        MagicMock(mappings=lambda: MagicMock(first=lambda: {**fac, "id": uuid.uuid4(), "branch_id": None, "customer_id": None})),
        MagicMock(mappings=lambda: MagicMock(all=lambda: [])),
        MagicMock(), MagicMock(),  # la nota y su reflejo en ventas
    ]
    cfg = {"service_base_url": "https://intelifact.test", "api_key": "k", "codigo_establecimiento": "001",
           "codigo_punto_expedicion": "001", "puntos_por_sucursal": None, "timbrado": "17090459"}
    with patch("api.src.intelifact.emision.config_activa", return_value=cfg):
        res = await em.emitir_nota_credito(db, str(nota["id"]), transport=httpx.MockTransport(handler))
    assert res["sifen_estado"] == "aprobado"
    assert seen[0].headers["idempotency-key"] == f"nc-{nota['id']}"


# ── 03-23: confirm_stop crea Return/NC real o falla 400 sin silenciar ────────

@pytest.mark.asyncio
async def test_confirm_stop_requires_real_invoice_and_creates_return():
    from api.src.viajes.service import confirm_stop

    cid = uuid.uuid4()
    cob = uuid.uuid4()
    stop_id = uuid.uuid4()
    si_id = uuid.uuid4()
    order = SalesOrder(id=uuid.uuid4(), company_id=cid, sale_id=None, warehouse_id=uuid.uuid4())
    stop = TripStop(id=stop_id, trip_id=uuid.uuid4(), sales_order_id=order.id, customer_id=uuid.uuid4(), estado="pendiente")
    trip = Trip(id=stop.trip_id, company_id=cid, warehouse_id=order.warehouse_id)
    body = StopConfirmInput(
        items=[TripStopItemConfirm(stop_item_id=str(si_id), cantidad_entregada=Decimal("0"),
                                   cantidad_rechazada=Decimal("2"), cantidad_faltante=Decimal("0"))],
        firmado=False,
    )

    # Sin sale_id real -> 400 (nunca pasa sales_order_id ni silencia)
    db = AsyncMock()
    db.get.return_value = order
    db.execute.side_effect = [_res_scalar(stop), _res_scalar(trip)]
    with pytest.raises(HTTPException) as exc:
        await confirm_stop(db, str(stop_id), body, str(cid), str(cob))
    assert exc.value.status_code == 400

    # Con sale_id real -> llama create_return + approve_return y asigna nc_id
    sale_id = uuid.uuid4()
    order.sale_id = sale_id
    prod_id = uuid.uuid4()
    stop_item = TripStopItem(id=si_id, stop_id=stop_id, sales_order_item_id=uuid.uuid4(),
                             product_id=prod_id, cantidad_asignada=Decimal("5"))
    sale_item = SaleItem(id=uuid.uuid4(), sale_id=sale_id, product_id=prod_id,
                         precio_unitario=Decimal("10000"), iva_tasa=Decimal("10"))
    fake_nc_id = uuid.uuid4()
    fake_ret = MagicMock(id=uuid.uuid4(), nota_credito_id=fake_nc_id)

    db2 = AsyncMock()
    db2.get.return_value = order
    db2.execute.side_effect = [
        _res_scalar(stop),
        _res_scalar(trip),
        _res_list([sale_item]),
        _res_scalar(stop_item),
        _res_scalar(SalesOrderItem(precio_unitario=Decimal("10000"), iva_tasa=Decimal("10"))),
        _res_list([stop_item]),
    ]
    with patch("api.src.returns.service.create_return", return_value=fake_ret) as mock_cr, \
         patch("api.src.returns.service.approve_return", return_value=fake_ret) as mock_ap:
        await confirm_stop(db2, str(stop_id), body, str(cid), str(cob))
    assert mock_cr.call_args.args[1].sale_id == sale_id
    mock_ap.assert_called_once()
    assert stop_item.nc_id == fake_nc_id


@pytest.mark.asyncio
async def test_devolver_un_producto_sin_existencia_en_el_deposito():
    """Se caia: Stock no tiene company_id."""
    from api.src.returns.service import approve_return
    ret = Return(id=uuid.uuid4(), company_id=uuid.uuid4(), numero="DEV-1", estado="pendiente", tipo="devolucion", motivo="faltante", es_descuento=False, warehouse_id=uuid.uuid4(), total=Decimal(1000))
    added, db = [], AsyncMock()
    db.add = MagicMock(side_effect=added.append)
    db.execute.side_effect = [_res_list([ReturnItem(product_id=uuid.uuid4(), cantidad=Decimal(2), total=Decimal(1000), iva_monto=Decimal(91), iva_tasa=Decimal(10))]), _res_scalar(None)]
    with patch("api.src.returns.service.get_return", return_value=ret), patch("api.src.returns.service.libro.libro_activo", return_value=False), \
         patch("api.src.fiscal.service.get_fiscal_config", return_value=None):
        await approve_return(db, str(ret.id), ReturnApprove(aprobado_por=uuid.uuid4()))
    assert [x.cantidad for x in added if isinstance(x, Stock)] == [2]


# ── 03-18: motivos por empresa, con la marca de mercadería o descuento ──────

def _db_motivos(filas):
    db = AsyncMock()
    r = MagicMock()
    r.mappings.return_value.all.return_value = filas
    db.execute.return_value = r
    return db


@pytest.mark.asyncio
@pytest.mark.parametrize("motivo,descuento,pasa", [
    ("no_es_su_pedido", False, True), ("promocion_2x1", True, True),
    ("no_es_su_pedido", True, False), ("promocion_2x1", False, False), ("otro", False, False),
])
async def test_motivo_debe_corresponder_al_tipo_de_nota(motivo, descuento, pasa):
    from api.src.returns.service import validar_motivo

    db = _db_motivos([dict(codigo="no_es_su_pedido", nombre="No es su pedido", es_descuento=False),
                      dict(codigo="promocion_2x1", nombre="Acciones 2x1", es_descuento=True)])
    data = ReturnCreate(company_id=uuid.uuid4(), sale_id=uuid.uuid4(), motivo=motivo, es_descuento=descuento, items=[])
    if pasa:
        await validar_motivo(db, data)
    else:
        with pytest.raises(ValueError):
            await validar_motivo(db, data)


@pytest.mark.asyncio
async def test_empresa_sin_catalogo_conserva_la_lista_general():
    from api.src.returns.service import RETURN_MOTIVOS, catalogo_motivos, validar_motivo

    db = _db_motivos([])
    assert [m["codigo"] for m in await catalogo_motivos(db, uuid.uuid4())] == RETURN_MOTIVOS
    await validar_motivo(db, ReturnCreate(company_id=uuid.uuid4(), sale_id=uuid.uuid4(), motivo="garantia", items=[]))


def test_rechazo_toma_el_renglon_que_corresponde():
    """03-23: el mismo producto cobrado y bonificado en la misma factura: cada renglon rechazado va contra su linea."""
    from decimal import Decimal
    from types import SimpleNamespace as N

    from api.src.viajes.service import _linea_facturada

    cobrada = N(id=1, product_id="p", cantidad=Decimal(10), precio_unitario=Decimal(1000), total=Decimal(10000))
    regalo = N(id=2, product_id="p", cantidad=Decimal(1), precio_unitario=Decimal(1000), total=Decimal(0))
    lineas = [cobrada, regalo]
    pedido = lambda n, total: (N(product_id="p", cantidad_asignada=Decimal(n)), N(precio_unitario=Decimal(1000), total=Decimal(total)))
    assert _linea_facturada(lineas, *pedido(1, 0)).id == 2
    assert _linea_facturada(lineas, *pedido(10, 10000)).id == 1
    iguales = [N(id=k, product_id="p", cantidad=Decimal(5), precio_unitario=Decimal(1000), total=Decimal(5000)) for k in (1, 2)]
    assert {_linea_facturada(iguales, *pedido(5, 5000)).id for _ in range(2)} == {1, 2}
    assert _linea_facturada([], *pedido(1, 0)) is None
