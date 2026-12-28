"""Un aviso que falla no puede dejar la venta sin asiento ni factura electrónica (03-10)."""
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from api.src.sales import router as R


@pytest.mark.asyncio
async def test_el_aviso_que_falla_no_frena_el_asiento_ni_la_factura(monkeypatch):
    from api.src.intelifact import emision
    asiento, emitir = AsyncMock(), AsyncMock()
    monkeypatch.setattr(R, "_get_customer_email_phone", AsyncMock(return_value=(None, "0981")))
    monkeypatch.setattr(R, "_send_sale_wa", AsyncMock(side_effect=ModuleNotFoundError("pytz")))
    monkeypatch.setattr(R, "_asentar_venta", asiento)
    monkeypatch.setattr(R, "send_webhook_async", AsyncMock())
    monkeypatch.setattr(emision, "config_activa", AsyncMock(return_value=True))
    monkeypatch.setattr(emision, "emitir_venta", emitir)
    venta = SimpleNamespace(id=uuid.uuid4(), company_id=uuid.uuid4(), customer_id=uuid.uuid4(), total=1000, numero="1", estado="confirmado")
    await R.fire_sale_side_effects(AsyncMock(), venta, "ticket")
    asiento.assert_awaited_once()
    emitir.assert_awaited_once()
