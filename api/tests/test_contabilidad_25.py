"""Unit tests for Task 2.5: Contabilidad & RG90 (rules 09-01..09-21)."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.src.integrated_finance import service as if_service
from api.src.reports import service as rep_service


@pytest.mark.asyncio
async def test_get_pnl_computes_cleanly_without_undefined_vars():
    db = AsyncMock()
    period = SimpleNamespace(
        id=uuid.uuid4(), anio=2026, mes=11,
        fecha_inicio=date(2026, 11, 1), fecha_fin=date(2026, 11, 30),
    )
    r_per = MagicMock()
    r_per.scalar_one_or_none.return_value = period
    rows = [
        SimpleNamespace(account_id="a1", codigo="3112", nombre="Ventas Gravadas", categoria="INGRESO", debe=Decimal("0"), haber=Decimal("1000000")),
        SimpleNamespace(account_id="a2", codigo="4233", nombre="Costo de Ventas", categoria="EGRESO", debe=Decimal("700000"), haber=Decimal("0")),
        SimpleNamespace(account_id="a3", codigo="4222", nombre="Sueldos", categoria="EGRESO", debe=Decimal("100000"), haber=Decimal("0")),
    ]
    r_rows = MagicMock()
    r_rows.fetchall.return_value = rows
    db.execute.side_effect = [r_per, r_rows]

    pnl = await if_service.get_pnl(db, str(uuid.uuid4()), str(period.id))
    assert pnl["total_ingresos"] == 1000000.0
    assert pnl["total_costos"] == 700000.0
    assert pnl["total_gastos"] == 100000.0
    assert pnl["resultado_neto"] == 200000.0


@pytest.mark.asyncio
async def test_get_trial_balance_includes_saldo_anterior_and_filters_company():
    db = AsyncMock()
    period = SimpleNamespace(
        id=uuid.uuid4(), anio=2026, mes=11,
        fecha_inicio=date(2026, 11, 1), fecha_fin=date(2026, 11, 30),
    )
    sqls: list[str] = []

    async def _exec(stmt, params=None):
        sql = str(stmt)
        sqls.append(sql)
        if "FROM accounting_periods" in sql or "accounting_periods" in sql:
            r = MagicMock()
            r.scalar_one_or_none.return_value = period
            return r
        r = MagicMock()
        r.fetchall.return_value = [
            SimpleNamespace(
                account_id="a1", codigo="1115", nombre="Efectivo", tipo="ACTIVO",
                saldo_anterior=Decimal("50000"), debe=Decimal("100000"), haber=Decimal("30000"),
            )
        ]
        return r

    db.execute.side_effect = _exec
    tb = await if_service.get_trial_balance(db, str(uuid.uuid4()), str(period.id))
    assert any("e.company_id = :cid" in s for s in sqls)
    assert tb["items"][0]["saldo_anterior"] == 50000.0
    assert tb["items"][0]["saldo"] == 120000.0


@pytest.mark.asyncio
async def test_get_control_reconciliation_compares_1121_1122_1124_1125():
    db = AsyncMock()
    r_val = MagicMock()
    r_val.scalar.side_effect = [
        1000, 200, 5000, 300,  # aux 1121, 1122, 1124, 1125
        1000, 200, 4900, 300,  # contab 1121, 1122, 1124, 1125
    ]
    db.execute.return_value = r_val
    out = await if_service.get_control_reconciliation(db, str(uuid.uuid4()), date(2026, 12, 24))
    by_code = {i["cuenta"]: i for i in out["items"]}
    assert by_code["1121"]["diferencia"] == 0
    assert by_code["1124"]["diferencia"] == -100


@pytest.mark.asyncio
async def test_get_fiscal_rg90_ventas_exists_and_returns_totals():
    db = AsyncMock()
    r = MagicMock()
    r.mappings.return_value = [
        {"fecha": date(2026, 11, 10), "iva_10": 10000, "iva_5": 0, "total": 110000}
    ]
    db.execute.return_value = r
    out = await rep_service.get_fiscal_rg90_ventas(db, str(uuid.uuid4()), date(2026, 11, 1), date(2026, 11, 30))
    assert out["total_registros"] == 1
    assert out["total_iva_10"] == 10000.0
    assert out["total_general"] == 110000.0
