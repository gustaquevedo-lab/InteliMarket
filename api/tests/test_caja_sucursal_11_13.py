"""11-13: toda acción que cierra, autoriza o deposita cajas mira la sucursal de quien la hace."""
import inspect

import pytest
from fastapi import HTTPException

from api.src.ruta_caja import router as R


@pytest.mark.parametrize("f", ["cambiar_sucursal", "approve_preclose_auth", "virtual_close_session", "close_session", "authorize_liquidation",
                               "observe_liquidation", "reject_liquidation", "create_bank_deposit", "create_global_close"])
def test_mira_la_sucursal(f):
    assert "_solo_su_sucursal(" in inspect.getsource(getattr(R, f))


class _Db:
    def __init__(self, propia, cajas): self.r = [propia, cajas]
    async def execute(self, *a, **k): self.x = self.r.pop(0); return self
    def scalar(self): return self.x
    def all(self): return [(c,) for c in self.x]


@pytest.mark.asyncio
@pytest.mark.parametrize("propia,caja,nivel,pasa", [("2", "1", 1, False), ("2", "2", 1, True), ("2", "1", 2, True), (None, "1", 0, True)])
async def test_regla(monkeypatch, propia, caja, nivel, pasa):
    async def si(*a): return True
    async def niv(*a): return nivel
    monkeypatch.setattr(R, "regla_empresa", si)
    monkeypatch.setattr("api.src.credit_accounts.service.resolve_user_approval_level", niv)
    u = {"id": "u", "tenant_id": "t", "company_id": "c"}
    if pasa:
        await R._solo_su_sucursal(_Db(propia, [caja]), u, sesion="s")
    else:
        with pytest.raises(HTTPException) as e:
            await R._solo_su_sucursal(_Db(propia, [caja]), u, sesion="s")
        assert e.value.status_code == 403
