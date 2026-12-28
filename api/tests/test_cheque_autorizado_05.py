"""05-07: el cheque a plazo del cliente pasado de su límite necesita autorización por número, cliente y monto."""
import uuid
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace as N

import pytest

from api.src.accounts_receivable import service as ar
from api.src.checks import service as ch

C, K, HOY = str(uuid.uuid4()), str(uuid.uuid4()), date(2026, 12, 28)


class Db:
    def __init__(self, cuenta):
        self.cuenta = cuenta

    async def execute(self, *a, **k):
        return N(first=lambda: self.cuenta)


def montar(monkeypatch, estricto=True, auth=None):
    async def regla(*a, **k):
        return estricto

    async def buscar(*a, **k):
        return auth
    monkeypatch.setattr("api.src.sales_orders.permisos.regla_empresa", regla)
    monkeypatch.setattr(ch, "buscar_autorizacion", buscar)


@pytest.mark.parametrize("tipo,limite,deuda,monto,pide", [
    ("L", 0, 9_000_000, 1_000_000, False),       # tipo L: no se le pide
    ("N", 5_000_000, 3_000_000, 2_000_000, False),  # llega justo al limite
    ("N", 5_000_000, 3_000_000, 2_000_001, True),
    ("D", 1, 0, 100, True),
])
async def test_cuando_se_pide(monkeypatch, tipo, limite, deuda, monto, pide):
    montar(monkeypatch)
    cuenta = N(tipo=tipo, limite=Decimal(limite), deuda=Decimal(deuda))
    assert await ch.pide_autorizacion(Db(cuenta), C, K, monto) is pide


async def test_sin_cuenta_se_pide_y_sin_control_estricto_no(monkeypatch):
    montar(monkeypatch)
    assert await ch.pide_autorizacion(Db(None), C, K, 1)
    montar(monkeypatch, estricto=False)
    assert not await ch.pide_autorizacion(Db(None), C, K, 1)


async def test_autorizado_por_el_monto_pasa_y_por_mas_no(monkeypatch):
    auth = N(monto=Decimal(500_000))
    montar(monkeypatch, auth=auth)
    assert await ch.exigir_autorizacion(Db(None), C, K, "123", 500_000) is auth
    with pytest.raises(ValueError, match="autorizado por Gs. 500.000"):
        await ch.exigir_autorizacion(Db(None), C, K, "123", 500_001)
    montar(monkeypatch)
    with pytest.raises(ValueError, match="no está autorizado"):
        await ch.exigir_autorizacion(Db(None), C, K, "123", 1)


@pytest.mark.parametrize("forma,dias,error", [("cheque", 30, True), ("cheque", 0, False), ("efectivo", 30, False)])
async def test_solo_el_cheque_a_plazo(monkeypatch, forma, dias, error):
    montar(monkeypatch)
    pago = N(forma_pago=forma, fecha=HOY, cheque_fecha_cobro=HOY + timedelta(dias), customer_id=K, cheque_numero="1", monto_total=Decimal(10))
    assert bool((await ar._cheque_a_plazo_autorizado(Db(None), C, pago))[1]) is error
