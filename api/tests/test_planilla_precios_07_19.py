"""Planilla de precios (07-19): margen sobre el precio sin IVA y redondeo hacia arriba al cambiar por porcentaje."""
from decimal import Decimal

from api.src.distribuidora.planilla_precios import margen, nuevo_precio


def test_margen_sobre_precio_sin_iva():
    assert margen(1954, 1705, 10) == 4.0      # 1445: la pantalla vieja decía 12,7
    assert margen(1954, 0, 10) is None and margen(0, 1705, 10) is None
    assert margen(1000, 1100, 10) < 0


def test_porcentaje_sobre_precio_y_sobre_costo():
    assert nuevo_precio(1567, 0, 10, 3, "precio") == Decimal(1615)      # 1614,01
    assert nuevo_precio(None, 1705, 10, 4, "costo") == Decimal(1951)    # 1705 x 1,04 x 1,1 = 1950,52
    assert nuevo_precio(None, 0, 10, 4, "costo") is None and nuevo_precio(None, 1705, 10, 4, "precio") is None
