"""Unit tests for Task 1.7: Facturas de servicio desde caja (Anexo 13 / H7)."""
from __future__ import annotations

import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from api.src.sales.schemas import SaleItemInput
from api.src.sales.service import _get_or_create_service_product_id


def test_sale_item_service_without_product_requires_description():
    with pytest.raises(ValidationError):
        SaleItemInput(product_id=None, descripcion="   ", cantidad=Decimal("1"), precio_unitario=Decimal("100000"))

    ok = SaleItemInput(
        product_id=None,
        descripcion="INTERESES COBRADOS.",
        cantidad=Decimal("1"),
        precio_unitario=Decimal("150000"),
        iva_tasa=Decimal("10"),
    )
    assert ok.product_id is None
    assert ok.descripcion == "INTERESES COBRADOS."


@pytest.mark.asyncio
async def test_get_or_create_service_product_id_returns_existing_or_creates():
    db = AsyncMock()
    existing_id = uuid.uuid4()
    r = MagicMock()
    r.scalar_one_or_none.return_value = existing_id
    db.execute.return_value = r
    got = await _get_or_create_service_product_id(db, uuid.uuid4())
    assert got == existing_id

    db2 = AsyncMock()
    added = []
    db2.add = MagicMock(side_effect=added.append)
    r2 = MagicMock()
    r2.scalar_one_or_none.return_value = None
    db2.execute.return_value = r2
    await _get_or_create_service_product_id(db2, uuid.uuid4())
    assert len(added) == 1
    assert added[0].sku == "SERVICIO-CAJA"
    assert added[0].tipo == "servicio"
