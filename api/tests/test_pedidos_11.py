"""Tests para tarea 1.1 — Pedido (01-01, 01-02, 01-03, 01-04, 01-18, 01-26)."""

import uuid
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.src.distribuidora.pricing_policy import resolve_policy_price_with_tiers
from api.src.sales_orders import service as so_service


def test_resolve_policy_price_with_tiers():
    prices = {
        "pl1": Decimal("4451"),
        "pl2": Decimal("4040"),
        "pl3": Decimal("3900"),
        "pl4": Decimal("4793"),
        "pl5": Decimal("4351"),
        "pl6": Decimal("4040"),
        "pl7": Decimal("3961"),
    }
    tiers = {
        "pl1": [(3, Decimal("4040")), (6, Decimal("3900"))],
        "pl4": [(6, Decimal("4351"))],
    }
    # Lista 0/1: bajo, en y sobre umbrales CANTIDAD2 / CANTIDAD3
    assert resolve_policy_price_with_tiers(0, 2, prices, tiers) == Decimal("4451")
    assert resolve_policy_price_with_tiers(0, 3, prices, tiers) == Decimal("4040")
    assert resolve_policy_price_with_tiers(0, 6, prices, tiers) == Decimal("3900")
    # Lista 0 con P1=0 -> costo * 1.1 redondeado hacia arriba
    assert resolve_policy_price_with_tiers(0, 1, {"pl1": 0}, {}, costo=Decimal("1001")) == Decimal("1102")
    # Lista 2: P4 por debajo de CANTIDAD5, P5 desde CANTIDAD5
    assert resolve_policy_price_with_tiers(2, 5, prices, tiers) == Decimal("4793")
    assert resolve_policy_price_with_tiers(2, 6, prices, tiers) == Decimal("4351")
    # Lista 5 y 8 y 10
    assert resolve_policy_price_with_tiers(5, 1, prices, tiers) == Decimal("4040")
    assert resolve_policy_price_with_tiers(8, 1, prices, tiers) == Decimal("3961")
    assert resolve_policy_price_with_tiers(10, 1, prices, tiers, costo=Decimal("3200")) == Decimal("3200")


@pytest.mark.asyncio
async def test_generate_order_number_ignores_legacy_prefixes():
    db = AsyncMock()
    r_seq = MagicMock()
    r_seq.scalar.return_value = 0
    db.execute.side_effect = [MagicMock(), r_seq]

    num = await so_service.generate_order_number(db, "00000000-0000-0000-0000-000000000010")
    assert num.startswith("PV-")
    assert num.endswith("-000001")

    r_seq2 = MagicMock()
    r_seq2.scalar.return_value = 41
    db.execute.side_effect = [MagicMock(), r_seq2]
    num2 = await so_service.generate_order_number(db, "00000000-0000-0000-0000-000000000010")
    assert num2.endswith("-000042")


@pytest.mark.asyncio
async def test_reserve_and_release_stock_for_order():
    pid = uuid.uuid4()
    wh_id = uuid.uuid4()
    st = SimpleNamespace(product_id=pid, cantidad=10, cantidad_reservada=2)

    db = AsyncMock()
    scalars = MagicMock()
    scalars.all.return_value = [st]
    res = MagicMock()
    res.scalars.return_value = scalars
    db.execute.return_value = res

    # Reserva 5 (disponible=8) -> cantidad intacta (10), reservada=7
    await so_service.reserve_stock_for_order(db, wh_id, {pid: Decimal("5")})
    assert st.cantidad == 10
    assert st.cantidad_reservada == 7

    # Intentar reservar 4 (disponible=3) -> ValueError
    with pytest.raises(ValueError, match="Stock disponible insuficiente"):
        await so_service.reserve_stock_for_order(db, wh_id, {pid: Decimal("4")})
    assert st.cantidad_reservada == 7

    # Liberar 5 -> reservada=2; liberar mas nunca baja de 0
    order = SimpleNamespace(id=uuid.uuid4(), warehouse_id=wh_id)
    it = SimpleNamespace(product_id=pid, cantidad=Decimal("5"))
    res_items = MagicMock()
    res_items.scalars.return_value = MagicMock(all=MagicMock(return_value=[it]))
    db.execute.side_effect = [res_items, res]
    await so_service.release_stock_for_order(db, order)
    assert st.cantidad == 10
    assert st.cantidad_reservada == 2


def test_inteliforce_uses_sales_orders_and_sales_dedup_checks_id_and_customer():
    if_router = Path("api/src/inteliforce/router.py").read_text(encoding="utf-8")
    assert "create_sales_order" in if_router
    assert 'tipo_comprobante="factura"' not in if_router
    assert "resolve_customer_product_prices" in if_router

    sales_svc = Path("api/src/sales/service.py").read_text(encoding="utf-8")
    assert "if data.items and data.id is None and data.trip_id is None:" in sales_svc
    assert "Sale.customer_id == data.customer_id" in sales_svc

    # Dos client_op_id distintos generan UUID distintos aunque el contenido sea igual
    cid = uuid.uuid4()
    id1 = uuid.uuid5(uuid.NAMESPACE_URL, f"inteliforce_order:{cid}:op-cli-A")
    id2 = uuid.uuid5(uuid.NAMESPACE_URL, f"inteliforce_order:{cid}:op-cli-B")
    assert id1 != id2


@pytest.mark.asyncio
async def test_la_linea_que_no_alcanza_espera_entera():
    """01-09: como en el legacy, la línea entra entera o queda pendiente entera, con el precio y descuento de lo pedido."""
    from api.src.sales_orders.schemas import OrderItemInput

    a, b, sin_stock = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    filas = [SimpleNamespace(product_id=a, cantidad=10, cantidad_reservada=4), SimpleNamespace(product_id=b, cantidad=5, cantidad_reservada=0)]
    db = AsyncMock()
    db.execute.return_value = MagicMock(scalars=MagicMock(return_value=MagicMock(all=MagicMock(return_value=filas))))
    linea = lambda p, c: OrderItemInput(product_id=p, cantidad=Decimal(c), precio_unitario=Decimal("1000"), descuento_unitario=Decimal("50"))
    pedido = [linea(a, 4), linea(a, 3), linea(a, 2), linea(b, 6), linea(sin_stock, 1)]
    entran, esperan = await so_service.separar_faltantes(db, uuid.uuid4(), pedido)
    assert entran == [pedido[0], pedido[2]]
    assert esperan == [pedido[1], pedido[3], pedido[4]]
    assert filas[0].cantidad_reservada == 4   # separar no reserva
