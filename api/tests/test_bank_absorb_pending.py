"""Tests unitarios para record_or_absorb_bank_tx (anti-duplicación de pendientes de extracto)."""

import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.src.financial.models import BankAccount, BankTransaction
from api.src.financial.service import record_or_absorb_bank_tx


def _make_mock_db(candidates):
    db = MagicMock()
    res = MagicMock()
    scalars = MagicMock()
    scalars.all.return_value = candidates
    res.scalars.return_value = scalars
    db.execute = AsyncMock(return_value=res)
    db.add = MagicMock()
    return db


@pytest.mark.asyncio
async def test_absorbs_pending_extract_without_changing_balance():
    cid = uuid.uuid4()
    acc_id = uuid.uuid4()
    account = BankAccount(
        id=acc_id,
        company_id=cid,
        banco="BANCO INTERFISA-CTE",
        tipo="corriente",
        numero_cuenta="259058910",
        moneda="PYG",
        saldo_inicial=Decimal("0"),
        saldo_actual=Decimal("26694725"),
    )
    pending_tx = BankTransaction(
        id=uuid.uuid4(),
        company_id=cid,
        bank_account_id=acc_id,
        fecha=date(2026, 11, 27),
        tipo="debito",
        monto=Decimal("1670000"),
        moneda="PYG",
        descripcion="TRANSFERENCIA ENVIADA",
        referencia="2611277615740",
        categoria="pendiente_conciliacion",
        conciliado=False,
    )
    db = _make_mock_db([pending_tx])

    bt, absorbed = await record_or_absorb_bank_tx(
        db,
        company_id=cid,
        bank_account=account,
        fecha=date(2026, 11, 28),
        tipo="debito",
        monto=Decimal("1670000"),
        moneda="PYG",
        descripcion="Pago OP-20261128-0001 - PROVEEDOR X",
        referencia="2611277615740",
        contraparte="PROVEEDOR X",
        categoria="proveedores",
        conciliado=True,
    )

    assert absorbed is True
    assert bt.id == pending_tx.id
    assert bt.conciliado is True
    assert bt.categoria == "proveedores"
    assert "OP-20261128-0001" in bt.descripcion
    # El saldo oficial anclado del extracto NO debe volver a restarse
    assert account.saldo_actual == Decimal("26694725")


@pytest.mark.asyncio
async def test_creates_new_tx_and_updates_balance_when_no_pending():
    cid = uuid.uuid4()
    acc_id = uuid.uuid4()
    account = BankAccount(
        id=acc_id,
        company_id=cid,
        banco="BANCO INTERFISA-CTE",
        tipo="corriente",
        numero_cuenta="259058910",
        moneda="PYG",
        saldo_inicial=Decimal("0"),
        saldo_actual=Decimal("26694725"),
    )
    db = _make_mock_db([])

    bt, absorbed = await record_or_absorb_bank_tx(
        db,
        company_id=cid,
        bank_account=account,
        fecha=date(2026, 11, 28),
        tipo="debito",
        monto=Decimal("500000"),
        moneda="PYG",
        descripcion="Pago OP-20261128-0002 - PROVEEDOR Y",
        referencia="999888777",
        contraparte="PROVEEDOR Y",
        categoria="proveedores",
        conciliado=True,
    )

    assert absorbed is False
    assert bt.conciliado is True
    assert bt.monto == Decimal("500000")
    assert account.saldo_actual == Decimal("26194725")
