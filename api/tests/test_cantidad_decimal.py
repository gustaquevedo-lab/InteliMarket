"""03-21: la mercadería por peso se guarda con decimales; la que va por unidad sigue siendo entera."""
from decimal import Decimal

import pytest

from api.src.common.cantidad import Cantidad, a_cantidad, de_bultos
from api.src.inventory import models as M


@pytest.mark.parametrize("entra, sale", [(2.5, Decimal("2.5")), ("17.800", Decimal("17.8")), (3, 3), (3.0, 3), (None, 0), (-0.4, Decimal("-0.4")), (0.1 + 0.2, Decimal("0.3")), (1.23456, Decimal("1.235"))])
def test_a_cantidad(entra, sale):
    r = a_cantidad(entra)
    assert r == sale and type(r) is type(sale)


@pytest.mark.parametrize("bultos, por, son", [(1.917, 12, 23), (7, 3.286, 23), (1.5, 12, 18), (-1.917, 12, -23), (2.5, 1, Decimal("2.5")), (0.999, 1, Decimal("0.999")), (1.02, 12, Decimal("12.24")), (0, 12, 0), (0.0001, 12, Decimal("0.001"))])
def test_de_bultos(bultos, por, son):
    assert de_bultos(bultos, por) == son


def test_cien_no_queda_en_notacion_cientifica():
    assert str(a_cantidad(Decimal("100.000"))) == "100" and str(a_cantidad("100.5")) == "100.5"


def test_columnas_de_existencia_con_decimales():
    for modelo, columnas in ((M.Stock, ("cantidad", "cantidad_reservada")), (M.StockLot, ("cantidad", "cantidad_disponible")),
                             (M.InventoryMovement, ("cantidad",)), (M.StockTransferItem, ("cantidad_enviada", "cantidad_recibida"))):
        for c in columnas:
            assert isinstance(modelo.__table__.c[c].type, Cantidad), (modelo.__name__, c)
    t = Cantidad()
    assert t.process_bind_param(2.5, None) == Decimal("2.500") and t.process_result_value(Decimal("2.000"), None) == 2
