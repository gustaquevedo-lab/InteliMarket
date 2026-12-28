"""08-24: los dos informes de PARESA que la gerencia abría en la web de Columbia, por día y por línea."""
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace as F

from api.src.paresa import avance


def _datos(por_vendedor=False, metas=None):
    ventas = [F(dia=date(2026, 10, 1), linea_id="a", ventas=D("10.004"), devoluciones=D("0")),
              F(dia=date(2026, 10, 1), linea_id="b", ventas=D("5.004"), devoluciones=D("2")),
              F(dia=date(2026, 10, 2), linea_id="a", ventas=D("0"), devoluciones=D("3"))]
    compras = [] if por_vendedor else [F(dia=date(2026, 10, 3), linea_id="a", compras=D("40"))]
    stock = [] if por_vendedor else [F(linea_id="a", stock=D("7"))]
    metas = metas if metas is not None else [F(linea_id="a", origen="metasvendedores", meta=D("20"))]
    return avance.armar(ventas, compras, stock, metas, {"a": "LATA", "b": "ADES"}, por_vendedor)


def test_por_dia_y_por_linea_suman_lo_mismo_y_el_dia_de_solo_compra_aparece():
    r = _datos()
    assert [(d["fecha"], d["dia"], d["neto"], d["compras"]) for d in r["dias"]] == [
        ("2026-10-01", "jue", 13.01, 0.0), ("2026-10-02", "vie", -3.0, 0.0), ("2026-10-03", "sáb", 0.0, 40.0)]
    assert [x["linea"] for x in r["lineas"]] == ["ADES", "LATA"]
    lata = r["lineas"][1]
    assert (lata["neto"], lata["logro_pct"], lata["falta"], lata["compras"], lata["stock"]) == (7.0, 35.0, 13.0, 40.0, 7.0)
    assert r["lineas"][0]["logro_pct"] is None   # sin meta cargada no se inventa un porcentaje
    assert r["total"]["neto"] == 10.01           # se redondea el total, no cada sumando


def test_un_vendedor_no_ve_compras_ni_stock_como_propios():
    r = _datos(por_vendedor=True)
    assert "compras" not in r["dias"][0] and "stock" not in r["total"]


def test_las_metas_cargadas_en_columbia_no_se_suman_con_las_del_pronostico():
    r = _datos(metas=[F(linea_id="a", origen="metasvendedores", meta=D("20")), F(linea_id="a", origen="forecast", meta=D("30"))])
    assert r["total"]["meta"] == 20.0
    assert _datos(metas=[F(linea_id="a", origen="manual", meta=D("30"))])["total"]["meta"] == 30.0


def test_reglas_del_legacy_en_las_consultas():
    ventas, compras = str(avance.VENTAS), str(avance.COMPRAS)
    assert "es_descuento" in ventas and "'cancelado'" in ventas and "'anulado'" in ventas and "servicio" in ventas
    assert "fecha_documento" in compras
