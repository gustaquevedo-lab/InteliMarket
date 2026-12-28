"""03-22: qué frena la anulación de una nota de crédito. El ida y vuelta completo se prueba con datos en anulaciones.sh."""
import uuid
from types import SimpleNamespace as N
from unittest.mock import AsyncMock

import pytest

from api.src.returns.service import anular_nota


def nota(**k):
    return N(**{"id": uuid.uuid4(), "estado": "aprobado", "deshacer": {"deudas": {}}, "sale_id": None, "route_session_id": None,
                "nota_credito_id": None, "fecha_aprobacion": None, **k})


def base(*respuestas):
    db = N(execute=AsyncMock(side_effect=[N(scalar_one_or_none=lambda r=r: r, scalar=lambda r=r: r) for r in respuestas]))
    return db


@pytest.mark.asyncio
@pytest.mark.parametrize("respuestas, motivo, error", [
    ((None,), "x", "No se encontró"),
    ((nota(estado="anulado"),), "x", "Solo se anula"),
    ((nota(id=uuid.uuid5(uuid.NAMESPACE_DNS, "nc")),), "x", "sistema anterior"),
    ((nota(deshacer=None),), "x", "sistema anterior"),
    ((nota(),), "  ", "motivo"),
    ((nota(sale_id=1), N(estado="cancelado")), "x", "factura de esta nota"),
    ((nota(), 1), "x", "ya se cerró"),
    ((nota(nota_credito_id=1), None, N(cdc="1", sifen_estado="aprobado")), "x", "SIFEN"),
])
async def test_no_se_anula(respuestas, motivo, error):
    with pytest.raises(ValueError, match=error):
        await anular_nota(base(*respuestas), uuid.uuid4(), uuid.uuid4(), motivo, uuid.uuid4())
