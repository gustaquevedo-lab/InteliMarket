"""05-21: el banco del cheque se escribe a mano; se reconoce el mismo banco sin confundirlo con otro."""
import pytest

from api.src.ruta_caja.service import _palabras_banco


@pytest.mark.parametrize("cuenta, cheque, igual", [
    ("Banco Continental (Principal)", "CONTINENTAL SA", True),
    ("Banco Nacional de Fomento (BNF)", "FOMENTO", True),
    ("Interfisa Banco", "INTERFISA BANCO", True),
    ("Banco GNB Paraguay (ex BBVA)", "Banco GNB", True),
    ("Banco Continental (Operativa)", "Banco GNB", False),
    ("Banco Familiar", "", False),
])
def test_mismo_banco(cuenta, cheque, igual):
    assert bool(_palabras_banco(cuenta) & _palabras_banco(cheque)) is igual
