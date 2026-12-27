"""Frente H: saldos sin doble resta, metas en cajas unitarias, motivo de no venta, comisiones."""
from __future__ import annotations

import asyncio
import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from api.src.auth.middleware import require_auth
from api.src.commissions import service as comm_service
from api.src.commissions.router import router as comm_router
from api.src.employee_accounts import service as emp
from api.src.employee_accounts.router import router as emp_router
from api.src.inteliforce import service as inteli
from api.src.sales_targets import service as targets

CAT = [{"codigo": 0, "concepto": "Sin Dinero"}, {"codigo": 5, "concepto": "Sin Envase"}]


def test_anulacion_no_resta_dos_veces():
    """El filtro de vigentes, ejecutado sobre filas reales, deja fuera original y contramovimiento."""
    with create_engine("sqlite://").connect() as c:
        c.execute(text("CREATE TABLE m (monto INT, signo TEXT, anulado BOOL, contramovimiento_id TEXT)"))
        c.execute(text("INSERT INTO m VALUES (100,'debito',0,NULL),(250,'debito',1,'contra'),(250,'credito',0,'orig')"))
        saldo = c.execute(text(
            f"SELECT SUM(CASE WHEN signo='debito' THEN monto ELSE -monto END) FROM m WHERE {emp._VIGENTE}"
        )).scalar()
    assert saldo == 100


@pytest.mark.parametrize("router,url", [
    (emp_router, "/api/v1/employee-accounts/balances"),
    (comm_router, "/api/v1/commissions/monthly-base?periodo_ym=2026-11"),
])
def test_vendedor_no_ve_saldos_ni_comisiones(router, url):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_auth] = lambda: {"sub": "u", "rol": "vendedor", "company_id": "c"}
    assert TestClient(app).get(url).status_code == 403


def _progreso(filas):
    rep = SimpleNamespace(id=uuid.uuid4(), company_id=uuid.uuid4(), funcionario_codigo="3336", nombre="V")
    metas = MagicMock()
    metas.scalars.return_value.all.return_value = filas
    ventas = MagicMock()
    ventas.first.return_value = SimpleNamespace(venta_gs=Decimal("900000"), unidades=Decimal("660"))
    db = AsyncMock()
    db.execute.side_effect = [metas, ventas]
    res = asyncio.run(targets.get_rep_progress(db, rep, date(2026, 11, 1), date(2026, 11, 30)))
    return res, str(db.execute.call_args_list[1].args[0]), db.execute.call_args_list[1].args[1]


def test_meta_migrada_se_mide_en_cajas_unitarias_y_sin_iva():
    linea = uuid.uuid4()
    res, sql, params = _progreso([SimpleNamespace(
        product_line_id=linea, monto_gs=0, cantidad_unidades=Decimal("640"), origen="metasvendedores")])
    assert res["cumplido"] and res["pct_unidades"] == Decimal("103.1")
    assert res["unidad_medida"] == "cajas_unitarias" and res["sin_iva"]
    assert "caja_unitaria_factor" in sql and "iva_monto" in sql and params["line_ids"] == [linea]


def test_meta_en_guaranies_conserva_el_calculo():
    res, sql, params = _progreso([SimpleNamespace(
        product_line_id=None, monto_gs=1_000_000, cantidad_unidades=0, origen="forecast")])
    assert res["pct_gs"] == Decimal("90.0") and not res["cumplido"]
    assert "caja_unitaria_factor" not in sql and "iva_monto" not in sql and "line_ids" not in params


def _checkout(catalogo, rol="vendedor", **kw):
    visit = SimpleNamespace(estado="abierta", notas=None, rol=rol, company_id=uuid.uuid4(),
                            motivo_no_venta=None, motivo_no_venta_codigo=None)
    r1, r2 = MagicMock(), MagicMock()
    r1.scalar_one_or_none.return_value = visit
    r2.scalar_one_or_none.return_value = catalogo
    db = AsyncMock()
    db.execute.side_effect = [r1, r2]
    args = {"notas": "Cliente sin pedido", "estado": "sin_pedido", **kw}
    asyncio.run(inteli.checkout(db, str(uuid.uuid4()), SimpleNamespace(id=1), None, None,
                                args["notas"], args["estado"], motivo_codigo=args.get("motivo_codigo")))
    return visit, db


def test_sin_pedido_exige_motivo_del_catalogo():
    for kw in ({}, {"motivo_codigo": 99}):
        with pytest.raises(ValueError, match="motivo de no venta"):
            _checkout(CAT, **kw)
    assert _checkout(CAT, motivo_codigo=5)[0].motivo_no_venta == "Sin Envase"
    # App ya instalada: solo manda notas
    assert _checkout(CAT, notas=" 0 ")[0].motivo_no_venta == "Sin Dinero"
    assert _checkout(CAT, notas="sin envase")[0].motivo_no_venta_codigo == 5


def test_empresa_sin_catalogo_cierra_como_antes():
    visit, db = _checkout(None)
    assert visit.estado == "sin_pedido" and visit.motivo_no_venta is None
    db.commit.assert_awaited()


def test_aprobar_dos_veces_se_rechaza():
    db = AsyncMock()
    r = MagicMock()
    r.first.return_value = SimpleNamespace(id="s", estado="aprobada", requiere_aprobacion_dueno=True, total_liquidado_gs=1)
    db.execute.return_value = r
    with pytest.raises(ValueError, match="aprobada"):
        asyncio.run(comm_service.approve_monthly_settlement(db, "c", "s", "u", aprobacion_dueno_confirmada=True))
