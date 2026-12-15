"""Verifica que get_inventory_valuation use el snapshot oficial cuando existe para fecha_corte."""

from datetime import date
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.src.reports import service


@pytest.mark.asyncio
async def test_get_inventory_valuation_uses_official_snapshot(monkeypatch):
    calls = []

    async def fake_exec(db, query, params=None):
        calls.append(query)
        res = MagicMock()
        if "FROM inventory_valuation_snapshots" in query:
            res.mappings.return_value = [{"total_valor": 2380885012, "origen": "legacy_oficial", "nota": "Cierre"}]
            return [{"total_valor": 2380885012, "origen": "legacy_oficial", "nota": "Cierre"}]
        return [
            {
                "product_id": "p1",
                "sku": "123",
                "producto": "TEST",
                "unidad_medida": "UN",
                "supplier_id": None,
                "supplier_name": "Sin Proveedor",
                "warehouse_id": "w1",
                "warehouse_name": "Central",
                "costo_unitario": 1000,
                "stock": 5,
                "valor_total": 5000,
            }
        ]

    monkeypatch.setattr(service, "_exec", fake_exec)
    out = await service.get_inventory_valuation(AsyncMock(), "00000000-0000-0000-0000-000000000010", fecha_corte=date(2026, 1, 31))
    assert out["total_value"] == 2380885012.0
    assert out["total_value_reconstruido_sku"] == 5000.0
    assert out["snapshot_oficial"]["origen"] == "legacy_oficial"
    assert any("correccion_sistema" in q for q in calls)
