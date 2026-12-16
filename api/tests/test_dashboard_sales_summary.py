"""Verifica exclusión de devoluciones y desglose 3-vías en get_sales_summary."""

from datetime import date
from unittest.mock import AsyncMock

import pytest

from api.src.reports import service


def test_reconcile_payment_breakdown_matches_net_total():
    ef, ot, cr = service._reconcile_payment_breakdown(
        44786787.0, 15585247.0, 10078004.0, 19123547.0
    )
    assert ef + ot + cr == 44786787.0
    assert ot == 10078004.0
    assert cr == 19123547.0
    assert ef == 15585236.0


@pytest.mark.asyncio
async def test_get_sales_summary_excludes_returns_from_sales_and_margin(monkeypatch):
    captured = {}

    async def fake_exec(db, query, params=None):
        captured["query"] = query

        class _Res:
            def first(self):
                return {
                    "total_ventas": 10,
                    "monto_bruto": 1000000,
                    "monto_iva_10": 90909,
                    "monto_iva_5": 0,
                    "items_bruto": 20,
                    "costo_bruto": 800000,
                    "ret_monto": 200000,
                    "ret_items": 4,
                    "ret_costo": 150000,
                    "raw_efectivo": 300000,
                    "raw_otros": 200000,
                    "raw_credito": 300000,
                }

        return _Res()

    monkeypatch.setattr(service, "_exec", fake_exec)
    out = await service.get_sales_summary(
        AsyncMock(), "00000000-0000-0000-0000-000000000010", fecha_desde=date(2026, 12, 16)
    )
    assert "v.estado NOT IN ('cancelado', 'devuelto')" in captured["query"]
    assert out["monto_total"] == 800000.0
    assert out["costo_total"] == 650000.0
    assert out["margen_bruto_gs"] == 150000.0
    assert out["total_items"] == 16
    assert out["ventas_contado_efectivo"] == 300000.0
    assert out["ventas_otros_medios"] == 200000.0
    assert out["ventas_credito"] == 300000.0
