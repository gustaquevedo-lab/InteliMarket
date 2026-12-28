"""01-15, 01-16 y 03-14: forma de pago del pedido, crédito solo a clientes habilitados y reenvío de lo que SIFEN rechazó."""
from types import SimpleNamespace as N
from unittest.mock import AsyncMock

import pytest

from api.src.intelifact.emision import clave_envio
from api.src.sales_orders import service as so


@pytest.mark.parametrize("condicion, forma, queda", [
    ("contado", None, "efectivo"), ("contado", "cheque_dia", "cheque_dia"), (None, None, "efectivo"),
    ("credito", None, "factura_firmada"), ("credito", "cheque_plazo", "cheque_plazo")])
def test_forma_de_pago(condicion, forma, queda):
    assert so.forma_de_pago(condicion, forma) == queda


@pytest.mark.parametrize("condicion, forma", [("contado", "cheque_plazo"), ("credito", "efectivo"), ("credito", "bitcoin")])
def test_forma_que_no_corresponde(condicion, forma):
    with pytest.raises(ValueError, match="forma de pago"):
        so.forma_de_pago(condicion, forma)


@pytest.mark.asyncio
@pytest.mark.parametrize("condicion, habilitado, retiene", [("contado", False, False), ("credito", True, False), ("credito", False, True)])
async def test_credito_solo_a_habilitados(condicion, habilitado, retiene):
    db = N(get=AsyncMock(return_value=N(credito_preventa_habilitado=habilitado)))
    assert bool(await so.controlar_habilitacion(db, "x", condicion)) is retiene


def test_mensaje_para_el_vendedor():
    det = {"mensaje": "Supera el límite", "habilitacion": {"mensaje": "Supera el límite. No habilitado"}}
    assert so.mensaje_retencion(N(estado="pendiente_aprobacion", retencion_detalle=det, retencion_motivo="limite, habilitacion")) == "Supera el límite. No habilitado"
    assert so.mensaje_retencion(N(estado="aprobado", retencion_detalle=det, retencion_motivo="limite")) is None
    acts = [{"actividad_id": "a", "diferencia": 1}]
    assert "actividad" in so.mensaje_retencion(N(estado="pendiente_aprobacion", retencion_detalle=acts, retencion_motivo="actividades"))


def test_lo_rechazado_se_reenvia_con_otra_clave():
    d = {"id": "7", "cdc": "1" * 44, "sifen_estado": "error_envio"}
    assert clave_envio("venta", d) == "venta-7"
    assert clave_envio("venta", {**d, "sifen_estado": "rechazado"}) == "venta-7-" + "1" * 44
    assert clave_envio("venta", {**d, "sifen_estado": "rechazado", "cdc": None}) == "venta-7"
