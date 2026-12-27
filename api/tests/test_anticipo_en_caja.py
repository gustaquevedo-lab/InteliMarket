"""10-01 / 10-02 / 04-12: el anticipo y el faltante de la caja quedan en la cuenta de una persona identificada."""
import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from api.src.employee_accounts import service as ea
from api.src.ruta_caja.service import _anticipos_al_personal, _validar_anticipos

SES = MagicMock(id=uuid.uuid4(), company_id=uuid.uuid4(), legacy_caja_id=None, fecha=date(2026, 12, 23))
PERSONA = {"codigo": "3396", "nombre": "Ana Prueba", "cedula": "1"}


@pytest.fixture(autouse=True)
def padron(monkeypatch):
    async def persona(db, cid, cod):
        return PERSONA if cod == "3396" else None

    async def abierto(db, cid, d):
        return date(2026, 12, 1) if d < date(2026, 12, 1) else d
    monkeypatch.setattr(ea, "get_employee", persona)
    monkeypatch.setattr(ea, "fecha_en_periodo_abierto", abierto)


def _l(**v):
    return {"tipo": "anticipo", "monto": 1000, "employee_codigo": "3396", "vencimiento": date(2026, 12, 23), **v}


@pytest.mark.asyncio
@pytest.mark.parametrize("cambio,codigo", [
    ({"employee_codigo": None}, 400), ({"employee_codigo": "9"}, 404), ({"monto": 0}, 400), ({"tipo": "gasto"}, 400),
    ({"vencimiento": date(2026, 12, 12)}, 400),      # más de 10 días atrás
])
async def test_no_cierra_con_un_anticipo_incompleto(cambio, codigo):
    with pytest.raises(HTTPException) as e:
        await _validar_anticipos(None, SES, [_l(**cambio)])
    assert e.value.status_code == codigo


@pytest.mark.asyncio
async def test_mes_liquidado_no_recibe_anticipos():
    s = MagicMock(company_id=SES.company_id, fecha=date(2026, 12, 2))
    with pytest.raises(HTTPException) as e:
        await _validar_anticipos(None, s, [_l(vencimiento=date(2026, 11, 28))])
    assert e.value.status_code == 400 and "11/2026" in e.value.detail
    await _validar_anticipos(None, s, [_l(vencimiento=None)])


@pytest.mark.asyncio
async def test_autorizar_crea_las_cuotas_como_el_legacy(monkeypatch):
    """Caja 274196, funcionario 3396: 243.932 en 3 cuotas = 83.932 + 80.000 + 80.000."""
    monkeypatch.setattr(ea, "_ensure_open_period", AsyncMock(return_value=str(uuid.uuid4())))
    it = MagicMock(employee_codigo="3396", monto=Decimal(243932), cuotas=3, vencimiento=date(2026, 12, 22), concepto="COMPRA DE MERCADERIAS", numero="274196")
    r = MagicMock()
    r.scalars.return_value.all.return_value = [it]
    db = AsyncMock(execute=AsyncMock(return_value=r))
    liq = MagicMock(id=uuid.uuid4())
    await _anticipos_al_personal(db, SES, liq, str(uuid.uuid4()))
    filas = [c.args[1] for c in db.execute.call_args_list if len(c.args) > 1 and "fvenc" in c.args[1]]
    assert [(f["monto"], f["fvenc"].isoformat(), f["ym"]) for f in filas] == [
        (83932, "2026-12-22", "2026-12"), (80000, "2027-01-22", "2027-01"), (80000, "2027-02-22", "2027-02")]
    assert {(f["ecod"], f["signo"], f["liq"]) for f in filas} == {("3396", "debito", str(liq.id))}
