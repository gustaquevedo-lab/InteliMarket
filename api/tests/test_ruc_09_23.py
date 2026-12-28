"""09-23: dígito verificador y lectura del documento."""
import pytest

from api.src.customers.ruc import candidatos, digito_verificador


@pytest.mark.parametrize("ruc,dv", [("1000060", 7), ("1000080", 1), ("1000180", 8)])
def test_dv(ruc, dv):
    assert digito_verificador(ruc) == dv


@pytest.mark.parametrize("escrito,espera", [("1000060-7", ["1000060"]), ("1.000.060", ["1000060"]), ("10000607", ["10000607", "1000060"]),
                                            ("1023860a", ["1023860A"]), ("", []), ("ABC", [])])
def test_candidatos(escrito, espera):
    assert candidatos(escrito) == espera
