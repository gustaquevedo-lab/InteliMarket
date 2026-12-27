"""01-05: precio especial por cliente (precioalt). Cifras de facturas reales del legacy; se admite 1 Gs. mas por el redondeo hacia arriba."""
from decimal import Decimal

import pytest
from pydantic import ValidationError

from api.src.common.money import gs
from api.src.distribuidora.precios_especiales import aplicar
from api.src.distribuidora.schemas import PrecioEspecialCreate


@pytest.mark.parametrize("neto,iva,pct,legacy", [
    (7989, 5, "-5.74", 7907),    # cliente 6887, yerba 500 g: descuento por producto
    (10000, 5, "2", 10710),      # cliente 3894: recargo por proveedor
    (8455, 10, "7", 9952),       # cliente 7361: recargo sobre PARESA
])
def test_porcentaje_sobre_el_precio_de_lista(neto, iva, pct, legacy):
    lista = gs(Decimal(neto) * (100 + iva) / 100)
    assert aplicar(lista, Decimal(pct)) - legacy in (0, 1)


def test_sin_regla_queda_el_precio_de_lista():
    assert aplicar(Decimal(1500), None) == 1500


def test_porcentaje_cero_no_es_regla():
    with pytest.raises(ValidationError):
        PrecioEspecialCreate(customer_id="6f1b1c1e-0000-4000-8000-000000000001", alcance="linea",
                             referencia_id="6f1b1c1e-0000-4000-8000-000000000002", porcentaje=0)
