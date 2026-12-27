"""09-10 / 07-10: el pago a proveedor de la caja es de una factura y le baja el saldo al autorizar."""
import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from api.src.financial.models import SupplierInvoice
from api.src.ruta_caja.service import _facturas_pagadas, _validar_pagos

CIA = uuid.uuid4()


def _fac(saldo=1000, **v):
    return SupplierInvoice(**{"id": uuid.uuid4(), "company_id": CIA, "supplier_id": uuid.uuid4(), "numero_factura": "77", "moneda": "PYG",
                              "saldo_pendiente": Decimal(saldo), "estado": "pendiente", **v})


def _db(inv, cuenta="2116", items=()):
    r = MagicMock(scalar=MagicMock(return_value=cuenta), scalar_one_or_none=MagicMock(return_value=inv))
    r.scalars.return_value.all.return_value = list(items)
    return AsyncMock(add=MagicMock(), get=AsyncMock(return_value=inv), execute=AsyncMock(return_value=r))


def _linea(inv, monto, tipo="pago_proveedor"):
    return {"tipo": tipo, "monto": monto, "supplier_invoice_id": inv.id if inv else uuid.uuid4()}


@pytest.mark.asyncio
@pytest.mark.parametrize("inv,montos,tipo,codigo", [
    (_fac(), (600, 500), "pago_proveedor", 400),       # dos líneas de la misma factura pasan el saldo
    (_fac(), (-100,), "pago_proveedor", 400),
    (_fac(-1000), (100,), "pago_proveedor", 400),      # la nota de crédito resta, no suma
    (_fac(estado="pagada"), (100,), "pago_proveedor", 409),
    (_fac(bloqueada_para_pago=True), (100,), "pago_proveedor", 409),
    (_fac(moneda="BRL"), (100,), "pago_proveedor", 400),
    (_fac(company_id=uuid.uuid4()), (100,), "pago_proveedor", 404),
    (None, (100,), "pago_proveedor", 404),
    (_fac(), (100,), "gasto", 400),
])
async def test_no_cierra_con_un_pago_que_no_corresponde(inv, montos, tipo, codigo):
    ls = [_linea(inv, m, tipo) for m in montos]
    for l in ls:
        l["supplier_invoice_id"] = ls[0]["supplier_invoice_id"]
    with pytest.raises(HTTPException) as e:
        await _validar_pagos(_db(inv), CIA, ls)
    assert e.value.status_code == codigo


@pytest.mark.asyncio
async def test_sin_factura_o_sin_cuenta_del_proveedor_no_cierra():
    for db, l in ((_db(_fac()), {"tipo": "pago_proveedor", "monto": 1}), (_db(f := _fac(), cuenta=None), _linea(f, 1))):
        with pytest.raises(HTTPException) as e:
            await _validar_pagos(db, CIA, [l])
        assert e.value.status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize("saldo,monto,queda,estado", [(1000, 1000, 0, "pagada"), (1000, 400, 600, "parcial"), (-1000, -1000, 0, "pagada")])
async def test_autorizar_baja_el_saldo(saldo, monto, queda, estado):
    inv = _fac(saldo)
    assert await _validar_pagos(_db(inv), CIA, [_linea(inv, monto)]) == {str(inv.id): "2116"}
    db = _db(inv, items=[MagicMock(supplier_invoice_id=inv.id, monto=Decimal(monto))])
    await _facturas_pagadas(db, MagicMock(id=uuid.uuid4(), company_id=CIA, legacy_caja_id=None, fecha=date(2026, 12, 23)), MagicMock())
    pago = db.add.call_args[0][0]
    assert (inv.saldo_pendiente, inv.estado, pago.monto, pago.payment_method) == (queda, estado, monto, "caja")
