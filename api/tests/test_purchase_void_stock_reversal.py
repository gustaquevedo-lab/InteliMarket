"""Tests for stock reversal when force-deleting POs or voiding direct-receipt invoices."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from api.src.financial.service import void_supplier_invoice
from api.src.purchases.service import delete_purchase_order


@pytest.mark.asyncio
async def test_delete_purchase_order_force_calls_cancel_receipt():
    po_id = uuid.uuid4()
    rec_id = uuid.uuid4()

    order = MagicMock(id=po_id, numero="OC-TEST-001")
    receipt = MagicMock(id=rec_id, numero="REC-TEST-001", estado="completado")

    po_res = MagicMock()
    po_res.scalar_one_or_none.return_value = order

    recs_res = MagicMock()
    recs_res.scalars.return_value.all.return_value = [receipt]

    nc_res = MagicMock()
    nc_res.scalars.return_value.all.return_value = []

    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[
        po_res,
        recs_res,
        nc_res,
        MagicMock(),  # UPDATE supplier_invoices
        MagicMock(),  # DELETE supplier_nc_requests
        MagicMock(),  # DELETE purchase_receipt_items
        MagicMock(),  # DELETE nemuha_record_map (receipts)
        MagicMock(),  # UPDATE customer_lost_demands
        MagicMock(),  # DELETE purchase_order_items
        MagicMock(),  # DELETE purchase_order_history
        MagicMock(),  # DELETE nemuha_record_map (orders)
    ])

    with patch("api.src.purchases.service.cancel_receipt", new_callable=AsyncMock) as mock_cancel:
        res = await delete_purchase_order(db, str(po_id), force=True)

    mock_cancel.assert_awaited_once_with(db, str(rec_id))
    assert res["ok"] is True
    db.delete.assert_any_await(receipt)
    db.delete.assert_any_await(order)
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_delete_purchase_order_force_aborts_if_stock_already_sold():
    po_id = uuid.uuid4()
    rec_id = uuid.uuid4()

    order = MagicMock(id=po_id, numero="OC-TEST-002")
    receipt = MagicMock(id=rec_id, numero="REC-TEST-002", estado="completado")

    po_res = MagicMock()
    po_res.scalar_one_or_none.return_value = order

    recs_res = MagicMock()
    recs_res.scalars.return_value.all.return_value = [receipt]

    nc_res = MagicMock()
    nc_res.scalars.return_value.all.return_value = []

    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[po_res, recs_res, nc_res])

    with patch(
        "api.src.purchases.service.cancel_receipt",
        new_callable=AsyncMock,
        side_effect=ValueError("No se puede anular: parte del stock de esta recepcion ya se vendio"),
    ):
        with pytest.raises(HTTPException) as exc_info:
            await delete_purchase_order(db, str(po_id), force=True)

    assert exc_info.value.status_code == 400
    assert "ya se vendio" in exc_info.value.detail
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_void_supplier_invoice_direct_receipt_reverts_stock():
    company_id = uuid.uuid4()
    inv_id = uuid.uuid4()
    rec_id = uuid.uuid4()

    inv = MagicMock(
        id=inv_id,
        company_id=company_id,
        purchase_order_id=None,
        receipt_id=rec_id,
        numero_factura="001-001-0000123",
        supplier_id=uuid.uuid4(),
        cdc=None,
        total=100000,
        notas="",
    )
    rec = MagicMock(
        id=rec_id,
        numero="REC-DIRECT-001",
        purchase_order_id=None,
        estado="completado",
        supplier_invoice_id=inv_id,
    )

    empty_scalars = MagicMock()
    empty_scalars.scalars.return_value.all.return_value = []
    empty_scalars.scalars.return_value.first.return_value = None

    db = AsyncMock()
    db.get = AsyncMock(side_effect=[inv, rec])
    db.execute = AsyncMock(return_value=empty_scalars)

    with patch("api.src.purchases.service.cancel_receipt", new_callable=AsyncMock) as mock_cancel:
        res = await void_supplier_invoice(
            db,
            company_id,
            inv_id,
            {"nombre": "Admin", "email": "admin@extra.com.py"},
            motivo="Prueba",
        )

    mock_cancel.assert_awaited_once_with(db, str(rec_id))
    assert res["success"] is True
    assert inv.receipt_id is None
    assert rec.supplier_invoice_id is None
    db.delete.assert_awaited_once_with(inv)
