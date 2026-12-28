"""05-09: cambiar la fecha de cobro de un cheque a plazo, con motivo e historial."""
import uuid
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.src.checks import service

CID = "00000000-0000-0000-0000-000000000010"


@pytest.mark.asyncio
@pytest.mark.parametrize("cambios, nueva, motivo, ok", [
    ({}, date(2027, 1, 15), "Lo pidió el cliente", True),
    ({}, date(2027, 1, 15), "  ", False),
    ({}, date(2026, 12, 30), "misma fecha", False),
    ({"tipo": "pagare"}, date(2027, 1, 15), "x", False),
    ({"es_diferido": False}, date(2027, 1, 15), "x", False),
    ({"estado": "depositado"}, date(2027, 1, 15), "x", False),
])
async def test_solo_cheque_a_plazo_en_cartera_y_con_motivo(cambios, nueva, motivo, ok):
    ch = SimpleNamespace(**{"id": uuid.uuid4(), "tipo": "cheque", "estado": "cartera", "es_diferido": True, "fecha_vencimiento": date(2026, 12, 30), "updated_at": None, **cambios})
    db = AsyncMock(add=MagicMock()); db.execute.return_value = MagicMock(scalar_one_or_none=MagicMock(return_value=ch))
    r = await service.update_check_due_date(db, CID, str(ch.id), nueva, motivo, str(uuid.uuid4()))
    assert ("ok" in r) is ok
    if ok:
        assert ch.fecha_vencimiento == nueva and db.add.call_args.args[0].motivo == "Fecha de cobro 30/12/2026 → 15/01/2027: Lo pidió el cliente"
        db.commit.assert_awaited_once()
    else:
        assert r["status"] == 400 and ch.fecha_vencimiento == date(2026, 12, 30); db.add.assert_not_called()
