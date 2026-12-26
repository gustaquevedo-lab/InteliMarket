"""Unit tests for Task 2.3: PARESA TXT export (rules 08-01..08-09)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.src.paresa import service as p_service


def test_format_paresa_txt_and_numfac_rules():
    assert p_service.clean_paresa_text("A;B\r\nC\nD") == "A-B*C*D"
    txt = p_service.format_paresa_txt([["9001", "A;B", 100], ["1002", "C\nD", -50]])
    lines = txt.strip().split("\n")
    assert len(lines) == 2
    assert lines[0] == "9001\tA-B\t100"
    assert lines[1] == "1002\tC*D\t-50"
    # Ventas que empiezan con 9 -> '11 + resto; NC -> 10 + resto
    assert p_service.format_paresa_numfac("912345", is_nc=False) == "'1112345"
    assert p_service.format_paresa_numfac("0012345", is_nc=False) == "0012345"
    assert p_service.format_paresa_numfac("2053501", is_nc=True) == "10053501"


@pytest.mark.asyncio
async def test_generate_venta_txt_rejects_today_or_future():
    db = AsyncMock()
    with pytest.raises(ValueError, match="anteriores a hoy"):
        await p_service.generate_venta_txt(db, "00000000-0000-0000-0000-000000000010", date.today())


@pytest.mark.asyncio
async def test_generate_venta_txt_applies_9999_counter_and_nc_negative():
    db = AsyncMock()
    sale_row = SimpleNamespace(
        numero="912345", codisap="SAP001", nombre_com="Kiosco; Norte",
        fecciere=date(2026, 12, 23), cantidad=Decimal("24"), unidades_por_caja=Decimal("12"),
        caja_unit_factor=Decimal("1"), cod_subramo="0", paresa_parclie="555",
        codigo_legacy="555", razon_social="Cliente Uno", precio_unitario=Decimal("5000"),
        descuento_monto=Decimal("0"), linea_total=Decimal("120000"),
        route_session_id="rs-1", legacy_caja_id=274500, categoria="Gaseosas", linea="Cola",
    )
    nc_row = SimpleNamespace(
        numero="2053500", codisap="SAP001", nombre_com="Kiosco Norte",
        fecciere=date(2026, 12, 23), cantidad=Decimal("6"), unidades_por_caja=Decimal("12"),
        caja_unit_factor=Decimal("1"), cod_subramo="5", paresa_parclie="777",
        codigo_legacy="777", razon_social="Cliente Dos", precio_unitario=Decimal("5000"),
        descuento_monto=Decimal("0"), linea_total=Decimal("30000"),
        route_session_id="rs-1", legacy_caja_id=274500, categoria="Gaseosas", linea="Cola",
    )
    r_sales = MagicMock()
    r_sales.fetchall.return_value = [sale_row]
    r_nc = MagicMock()
    r_nc.fetchall.return_value = [nc_row]
    r_batch = MagicMock()
    r_batch.scalar.return_value = None
    db.execute.side_effect = [r_sales, r_nc, r_batch, MagicMock()]

    out = await p_service.generate_venta_txt(db, "00000000-0000-0000-0000-000000000010", date(2026, 12, 23))
    assert out["filas"] == 2
    assert out["ventas_filas"] == 1
    assert out["nc_filas"] == 1
    assert out["cajas_total"] == 1.5
    assert out["monto_total"] == 90000
    l1, l2 = out["content"].strip().split("\n")
    assert l1.startswith("'1112345\tSAP001\tKiosco- Norte\t2026-12-23\t2.00\t9999\tVENTAS MOSTRADOR\t120000")
    assert l2.startswith("10053500\tSAP001\tKiosco Norte\t2026-12-23\t-0.50\t777\tCliente Dos\t-30000")
