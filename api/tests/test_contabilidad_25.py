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
        r.scalar.return_value = None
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
async def test_los_ejercicios_archivados_no_se_suman_al_libro_vivo():
    """El libro vivo abre con los saldos del archivado: sumar los dos daba 59.582 millones donde hay 3.189 (09-18)."""
    db, cid = AsyncMock(), str(uuid.uuid4())
    db.execute.return_value = MagicMock(scalar=MagicMock(return_value=date(2023, 12, 31)))
    assert await if_service._libro(db, cid, date(2026, 11, 30)) == "e.origen_legacy IS DISTINCT FROM 'assientohist'"
    assert await if_service._libro(db, cid, date(2023, 6, 30)) == "e.origen_legacy = 'assientohist'"
    db.execute.return_value = MagicMock(first=MagicMock(return_value=SimpleNamespace(id=uuid.uuid4())))
    with pytest.raises(ValueError, match="31/12/2023"):
        await if_service.get_ledger_by_account(db, cid, "1124", date(2023, 12, 1), date(2024, 1, 31))


@pytest.mark.asyncio
async def test_conciliacion_de_una_fecha_sin_foto_no_inventa_saldos():
    from api.src.integrated_finance import conciliacion
    db, r = AsyncMock(), MagicMock()
    r.scalars.return_value.all.return_value = [date(2026, 12, 27)]
    r.all.return_value = []
    db.execute.return_value = r
    out = await conciliacion.conciliar(db, str(uuid.uuid4()), date(2026, 12, 1))
    assert (out["sin_foto"], out["items"], out["fechas"]) == (True, [], ["2026-12-27"])
    r.all.return_value = [SimpleNamespace(cuenta="1124", contable=1095067153, documentos=1094391577)]
    out = await conciliacion.conciliar(db, str(uuid.uuid4()), date(2026, 12, 27))
    assert [(i["cuenta"], i["diferencia"]) for i in out["items"]] == [("1124", 675576)]


def _venta(**k):
    base = {c: 0 for c in ("base_10", "base_5", "exenta", "iva_10", "iva_5", "total")}
    base.update({c: None for c in ("cdc", "factura_numero", "ci", "nc_monto", "nc_iva_10", "nc_iva_5", "nc_exenta", "factura_referencia", "timbrado_referencia")})
    base.update(fecha=date(2026, 11, 10), tipo_comprobante="factura", numero="1", timbrado="17090459", condicion="contado",
                ruc="80005427-0", razon_social="X")
    return {**base, **k}


@pytest.mark.asyncio
async def test_get_fiscal_rg90_ventas_exists_and_returns_totals():
    db = AsyncMock()
    r = MagicMock()
    r.mappings.return_value = [
        _venta(total=110000, base_10=100000, iva_10=10000, cdc="01800054270001001030645922026122410527097444"),
        _venta(tipo_comprobante="notacredito", numero="NC294870", factura_numero="200010010053387", total=-42000,
               nc_monto=42000, nc_iva_10=0, nc_iva_5=2000, nc_exenta=0, factura_referencia="200010010301798", timbrado_referencia="16000001"),
    ]
    db.execute.return_value = r
    out = await rep_service.get_fiscal_rg90_ventas(db, str(uuid.uuid4()), date(2026, 11, 1), date(2026, 11, 30))
    assert (out["total_registros"], out["total_iva_10"], out["total_iva_5"], out["total_general"]) == (2, 10000, -2000, 68000)
    fac, nc = out["registros"]
    assert (fac["numero_comprobante"], fac["tipo_comprobante"]) == ("001-001-0306459", 109)
    assert (nc["numero_comprobante"], nc["comprobante_asociado_numero"], nc["gravada_5"], nc["exenta"]) == (
        "001-001-0053387", "001-001-0301798", -40000, 0)
    assert nc["comprobante_asociado_timbrado"] == "16000001"  # el de la factura, no el de la nota
    assert [(x["numero_comprobante"], x["motivo"]) for x in out["a_revisar"]] == [("001-001-0053387", "Sin código electrónico")]
    # el archivo no puede salir vacio
    import io, zipfile
    from api.src.reports.export_service import export_fiscal_rg90_ventas_zip
    z, _ = export_fiscal_rg90_ventas_zip(out)
    lineas = zipfile.ZipFile(io.BytesIO(z)).read(zipfile.ZipFile(io.BytesIO(z)).namelist()[0]).decode().splitlines()
    assert len(lineas) == 2 and ",110000,0,0,110000," in lineas[0] and ",0,42000,0,42000," in lineas[1]
