"""03-11: número que se imprime y salto de numeración en una carga."""
import pytest
from fastapi import HTTPException

from api.src.viajes.impresion import facturas_para_imprimir, numero_visible, saltos


def test_numero_visible():
    assert numero_visible("001-001-0306462", None, None) == "001-001-0306462"
    assert numero_visible("1234567", "200010010303710", None) == "001-001-0303710"
    # la electrónica manda: el número está dentro del CDC
    cdc = "01" + "80000001" + "7" + "002" + "001" + "0000123" + "1" * 20
    assert len(cdc) == 44 and numero_visible("001-001-0306462", "200010010303710", cdc) == "002-001-0000123"
    assert numero_visible("ABC", None, None) == "ABC"


def test_saltos_por_punto_de_emision():
    assert saltos(["001-001-0000010", "001-001-0000011", "001-001-0000012"]) == []
    assert saltos(["001-001-0000015", "001-001-0000010", "001-002-0000900", "001-001-0000011"]) == [
        {"punto": "001-001", "desde": 12, "hasta": 14, "cantidad": 3}]
    assert saltos([]) == [] and saltos(["ABC"]) == []


@pytest.mark.asyncio
async def test_pide_una_sola_cosa():
    with pytest.raises(HTTPException):
        await facturas_para_imprimir(None, "c")
    with pytest.raises(HTTPException):
        await facturas_para_imprimir(None, "c", trip_id="a", session_id="b")
