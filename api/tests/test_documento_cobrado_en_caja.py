"""04-08 / 05-12: el cheque o pagaré cobrado en la caja queda cobrado al autorizar la rendición."""
import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from api.src.checks import service as checks
from api.src.checks.models import Check
from api.src.ruta_caja.service import _validar_documentos

CIA = uuid.uuid4()


def _doc(tipo, estado, monto=1000, cobrado=0, a_plazo=True):
    return Check(id=uuid.uuid4(), company_id=CIA, customer_id=uuid.uuid4(), tipo=tipo, numero="77", monto=Decimal(monto),
                 monto_cobrado=Decimal(cobrado), estado=estado, es_diferido=a_plazo)


def _db(ch):
    db = AsyncMock(add=MagicMock(), get=AsyncMock(return_value=ch))
    db.execute.return_value = MagicMock(scalar_one_or_none=MagicMock(return_value=ch))
    return db


@pytest.mark.asyncio
@pytest.mark.parametrize("tipo,estado,a_plazo,baja_deuda", [
    ("cheque", "cartera", True, True),     # a plazo: es deuda del cliente hasta cobrarse (05-06)
    ("cheque", "rechazado", False, True),
    ("pagare", "cartera", False, True),
])
async def test_cobro_parcial_y_total(tipo, estado, a_plazo, baja_deuda):
    ch = _doc(tipo, estado); db = _db(ch)
    with patch("api.src.accounts_receivable.service._adjust_credit_balance", new=AsyncMock()) as ajuste:
        r = await checks.aplicar_cobro(db, CIA, ch.id, Decimal(400), "efectivo", None, a_plazo=a_plazo)
        assert (r["saldo"], ch.estado) == (600.0, estado)
        r = await checks.aplicar_cobro(db, CIA, ch.id, Decimal(600), "efectivo", None, a_plazo=a_plazo)
        assert (r["saldo"], ch.estado) == (0.0, "acreditado")
    assert ajuste.await_count == (2 if baja_deuda else 0)
    db.commit.assert_not_awaited()  # lo confirma la rendición entera


@pytest.mark.asyncio
async def test_por_su_pantalla_un_cheque_en_cartera_sigue_sin_cobrarse_asi():
    ch = _doc("cheque", "cartera")
    assert (await checks.collect_check(_db(ch), CIA, ch.id, Decimal(1), "efectivo", None))["status"] == 400


@pytest.mark.asyncio
@pytest.mark.parametrize("ch,tipo,montos,codigo", [
    (_doc("pagare", "cartera"), "cobro_pagare", (600, 500), 400),          # dos líneas del mismo documento pasan el saldo
    (_doc("pagare", "acreditado"), "cobro_pagare", (100,), 409),
    (_doc("cheque", "cartera"), "cobro_cheque_devuelto", (100,), 409),
    (_doc("pagare", "cartera"), "gasto", (100,), 400),
    (None, "cobro_pagare", (100,), 404),
])
async def test_no_cierra_con_un_documento_que_no_corresponde(ch, tipo, montos, codigo):
    with pytest.raises(HTTPException) as e:
        await _validar_documentos(_db(ch), CIA, [{"tipo": tipo, "check_id": uuid.uuid4(), "monto": m} for m in montos])
    assert e.value.status_code == codigo


@pytest.mark.asyncio
async def test_cierra_con_el_saldo_justo_y_sin_documento_no_consulta():
    await _validar_documentos(_db(_doc("pagare", "cartera", 1000, 300)), CIA, [{"tipo": "cobro_pagare", "check_id": uuid.uuid4(), "monto": 700}])
    db = _db(None); await _validar_documentos(db, CIA, [{"tipo": "cobro_pagare", "monto": 700}]); db.get.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("estricto", [True, False])
async def test_con_control_estricto_no_se_cobra_suelto(estricto):
    """05-13: por fuera de la caja bajaría la deuda sin plata ni asiento. Sin control estricto sigue como estaba."""
    from api.src.checks import router
    regla = patch("api.src.sales_orders.permisos.regla_empresa", new=AsyncMock(return_value=estricto))
    with regla, patch.object(router.service, "collect_check", new=AsyncMock(return_value={"ok": True})) as cobro:
        pide = router.collect_check(str(uuid.uuid4()), MagicMock(monto=1, forma_pago="efectivo"), AsyncMock(), {"id": "u", "company_id": str(CIA)})
        if estricto:
            with pytest.raises(HTTPException) as e:
                await pide
            assert e.value.status_code == 409 and cobro.await_count == 0
        else:
            assert (await pide)["ok"]
