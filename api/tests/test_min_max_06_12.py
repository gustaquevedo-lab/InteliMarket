"""06-12: mínimo y máximo por depósito."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from api.src.inventory.schemas import MinMaxUpdate
from api.src.inventory.service import set_min_max


def _d(mn, mx):
    return MinMaxUpdate(warehouse_id=uuid4(), product_id=uuid4(), stock_minimo=mn, stock_maximo=mx)


@pytest.mark.asyncio
@pytest.mark.parametrize("mn, mx, filas, error", [(24, 48, 1, None), (24, 0, 1, None), (24, 10, 1, "menor"), (24, 48, 0, "existencia")])
async def test_guardar(mn, mx, filas, error):
    db = MagicMock(execute=AsyncMock(return_value=SimpleNamespace(rowcount=filas)), commit=AsyncMock())
    if error:
        with pytest.raises(ValueError, match=error):
            await set_min_max(db, str(uuid4()), _d(mn, mx))
        db.commit.assert_not_awaited()
    else:
        await set_min_max(db, str(uuid4()), _d(mn, mx))
        db.commit.assert_awaited_once()


def test_no_acepta_negativos():
    with pytest.raises(ValidationError):
        _d(-1, 5)
