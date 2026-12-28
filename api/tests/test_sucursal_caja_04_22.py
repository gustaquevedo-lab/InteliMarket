"""04-22: la caja nace en la sucursal de quien la abre y se puede cambiar mientras no entró en un cierre global."""
import uuid
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from api.src.ruta_caja import service as s

CID = "00000000-0000-0000-0000-000000000010"


def _db(padron, ses=None, cerrada=None):
    async def ejecutar(q, p=None):
        sql, r = str(q), MagicMock()
        r.scalar_one_or_none.return_value = ses
        r.scalar.return_value = padron.get((p or {}).get("u")) if "FROM employees" in sql else cerrada
        return r
    return AsyncMock(add=MagicMock(), execute=AsyncMock(side_effect=ejecutar))


@pytest.mark.asyncio
async def test_nace_en_la_sucursal_de_quien_la_abre():
    abre, cobra = str(uuid.uuid4()), str(uuid.uuid4())
    for padron, esperada in (({abre: "2", cobra: "3"}, "2"), ({cobra: "3"}, "3"), ({}, "1")):
        ses = await s.open_route_session(_db(padron), CID, cobra, None, date(2026, 12, 28), 0, abre, allow_multiple=True)
        assert ses.sucursal == esperada


@pytest.mark.asyncio
@pytest.mark.parametrize("nueva, cerrada, codigo", [("3", None, None), ("9", None, 400), ("3", 1, 409)])
async def test_cambio_de_sucursal(nueva, cerrada, codigo):
    ses = SimpleNamespace(id=uuid.uuid4(), sucursal="1"); db = _db({}, ses, cerrada)
    with patch.object(s, "sucursales", new=AsyncMock(return_value=[{"codigo": "1", "nombre": "A"}, {"codigo": "3", "nombre": "B"}])):
        if codigo:
            with pytest.raises(HTTPException) as e:
                await s.cambiar_sucursal(db, CID, str(ses.id), nueva)
            assert e.value.status_code == codigo and ses.sucursal == "1"
        else:
            await s.cambiar_sucursal(db, CID, str(ses.id), nueva)
            assert ses.sucursal == "3"; db.commit.assert_awaited_once()
