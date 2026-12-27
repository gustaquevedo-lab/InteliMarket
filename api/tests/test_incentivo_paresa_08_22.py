"""08-22: el incentivo paga por tramos sobre las compras sin IVA. Cifras: asientos «Incentivo Paresa» de 2026."""
import uuid
from decimal import Decimal

import pytest

from api.src.common.money import gs
from api.src.supplier_kpis.models import SupplierKpiIndicator
from api.src.supplier_kpis.service import rebate_por_tramos


def _i(categoria, meta, resultado, tramos=None, peso="0.25", **kw):
    return SupplierKpiIndicator(id=uuid.uuid4(), codigo=categoria, nombre=categoria, categoria=categoria, peso_pct=Decimal(peso),
                                meta=meta, resultado=resultado, reglas_escala=[{"min_pct": a, "rebate_pct": b} for a, b in tramos] if tramos else None, **kw)


def _total(*ind):
    return sum(rebate_por_tramos(ind).values())


@pytest.mark.parametrize("resultado,paga", [(89.9, 0), (90, "0.5"), (99.67, "0.5"), (100, 1), (130, 1), (None, 0)])
def test_paga_el_tramo_alcanzado(resultado, paga):
    assert _total(_i("categoria_venta", 100, resultado, [(90, .5), (100, 1)])) == Decimal(str(paga))


def test_agosto_2026():
    """La planilla de agosto con las compras medidas como compras: 3,5 % con lo cargado; PARESA liquidó 3 %."""
    dos, uno = [(100, 1), (90, .5)], [(100, .5), (90, .25)]
    ind = [_i("compra", 113503, 115636, dos), _i("categoria_venta", 68131, 67905.68, dos), _i("categoria_venta", 24698, 28417.89, uno),
           _i("categoria_venta", 20674, 20593.12, uno), _i("foco", 367, 21.8, [(100, .25)]), _i("foco", 23245, 26879.08, [(100, .25)]),
           _i("foco", 4213, 4766.73, [(100, .25)]), _i("trade_marketing", 80, 85, [(80, .25)]),
           _i("trade_marketing", 75, 82, [(75, .5)], condicion_extra={"min_total_ventas_pct": 80})]
    assert _total(*ind) == Decimal("3.5")


def test_ejecucion_no_paga_si_las_ventas_no_llegan_al_minimo():
    e = dict(condicion_extra={"min_total_ventas_pct": 80})
    assert _total(_i("categoria_venta", 100, 79, [(100, 1)]), _i("trade_marketing", 75, 82, [(75, .5)], **e)) == 0
    assert _total(_i("categoria_venta", 100, 81, [(100, 1)]), _i("trade_marketing", 75, 82, [(75, .5)], **e)) == Decimal("0.5")


def test_sin_tramos_paga_su_peso_al_llegar_a_la_meta():
    assert _total(_i("foco", 100, 99)) == 0
    assert _total(_i("foco", 100, 100)) == Decimal("0.25")


@pytest.mark.parametrize("compras,pct,legacy", [
    (3734259820, "4.5", 168041692), (3620071023, "4.5", 162903196), (3684890860, "4.5", 165820089), (2839920007, "3.75", 106497000),
    (3420753864, "3", 102622616), (3287749105, "4", 131509964), (3606443673, "3", 108193310), (3859465010, "4.5", 173675925),
    (3529753181, "4.5", 158838893)])
def test_incentivo_es_el_porcentaje_ganado_por_las_compras_sin_iva(compras, pct, legacy):
    assert gs(Decimal(compras) * Decimal(pct) / 100) - legacy in (0, 1)
