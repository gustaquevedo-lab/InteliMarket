"""Tests para Tarea 1.5 Rendición (04-06..04-14, 02-16, 05-26)."""

from datetime import date
from decimal import Decimal
import uuid
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

from api.src.ruta_caja.rendicion import calcular_rendicion
from api.src.ruta_caja.models import (
    RouteLiquidation,
    RouteSession,
    RouteSessionAuthorization,
)


def _mock_db():
    db = MagicMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    db.execute = AsyncMock()
    db.get = AsyncMock()
    return db


def _scalar(val):
    r = MagicMock()
    r.scalar_one_or_none.return_value = val
    r.scalar.return_value = val
    return r


def _filas(*filas):
    return MagicMock(fetchall=MagicMock(return_value=list(filas)))


# ── 04-06 & 04-07: casos reales legacy 274545, 271974, 272599, 271859, 272208 ─

@pytest.mark.parametrize("idcaja,mov,entregado", [
    (274545, dict(cobros_cheques_plazo=488_001_121), 488_001_121),
    (271974, dict(otros_ingresos=10_890_000, cheques_devueltos=10_890_000), 0),
    (272599, dict(otros_ingresos=26_100_000, cheques_devueltos=26_100_000), 0),
    (271859, dict(otros_ingresos=33_799_824, anticipos=32_873_749, pagares=287_052, pagos_proveedores=639_023), 0),
    (272208, dict(otros_ingresos=9_560_600, pagares=750_000, pagos_proveedores=8_810_600), 0),
])
def test_rendicion_legacy_q4_cases_zero_diff(idcaja, mov, entregado):
    assert calcular_rendicion(mov)["total"] == entregado


# ── 04-08: account_code obligatorio en otro_ingreso y gasto ──────────────────

@pytest.mark.asyncio
async def test_close_session_requires_account_code_for_gasto_and_otro_ingreso():
    from api.src.ruta_caja.service import close_session

    ses = RouteSession(id=uuid.uuid4(), company_id=uuid.uuid4(), cobrador_id=uuid.uuid4(),
                       fecha=date(2026, 12, 25), estado="abierta", created_by=uuid.uuid4())
    for tipo in ("gasto", "otro_ingreso"):
        db = _mock_db()
        db.get.return_value = ses
        with pytest.raises(HTTPException) as exc:
            await close_session(
                db, str(ses.id), Decimal(0), Decimal(0), Decimal(0), Decimal(0), Decimal(0),
                [{"tipo": tipo, "numero": "1", "monto": Decimal(50000)}],
            )
        assert exc.value.status_code == 400
        assert "account_code" in exc.value.detail


# ── 04-09 & 02-16: autorización previa y hash invalidado si cambia monto ─────

@pytest.mark.asyncio
@patch("api.src.ruta_caja.service.descuentos_sesion", AsyncMock(return_value=0))
async def test_close_session_preclose_auth_required_and_invalidated_on_change():
    from api.src.ruta_caja.service import close_session, compute_auth_snapshot

    ses = RouteSession(id=uuid.uuid4(), company_id=uuid.uuid4(), cobrador_id=uuid.uuid4(),
                       fecha=date(2026, 12, 25), estado="abierta", created_by=uuid.uuid4())
    items = [{"tipo": "gasto", "numero": "G1", "monto": Decimal(50000), "account_code": "5.1.1"}]

    # Sin autorización -> 400
    db = _mock_db()
    db.get.return_value = ses
    db.execute.return_value = _scalar(None)
    with pytest.raises(HTTPException) as exc:
        await close_session(db, str(ses.id), Decimal(0), Decimal(0), Decimal(0), Decimal(0), Decimal(0), items)
    assert exc.value.status_code == 400
    assert "autorización previa" in exc.value.detail

    # Autorización con monto distinto -> invalida y rechaza
    _, old_hash, _ = compute_auth_snapshot(
        [{"tipo": "gasto", "numero": "G1", "monto": Decimal(40000), "account_code": "5.1.1"}],
        Decimal(0), Decimal(0), Decimal(0),
    )
    auth = RouteSessionAuthorization(
        id=uuid.uuid4(), company_id=ses.company_id, route_session_id=ses.id,
        snapshot_hash=old_hash, snapshot_montos={"gastos": 40000}, estado="autorizada",
        solicitado_por=uuid.uuid4(),
    )
    db2 = _mock_db()
    db2.get.return_value = ses
    db2.execute.return_value = _scalar(auth)
    with pytest.raises(HTTPException) as exc2:
        await close_session(db2, str(ses.id), Decimal(0), Decimal(0), Decimal(0), Decimal(0), Decimal(0), items)
    assert exc2.value.status_code == 400
    assert "ya no concuerda" in exc2.value.detail
    assert auth.estado == "invalidada"
    db2.commit.assert_called_once()


@pytest.mark.asyncio
@patch("api.src.ruta_caja.service.descuentos_sesion", AsyncMock(return_value=229030))
async def test_una_nota_por_descuento_pide_autorizacion_aunque_la_pantalla_no_la_declare():
    from api.src.ruta_caja.service import close_session

    ses = RouteSession(id=uuid.uuid4(), company_id=uuid.uuid4(), cobrador_id=uuid.uuid4(),
                       fecha=date(2026, 12, 25), estado="abierta", created_by=uuid.uuid4())
    db = _mock_db()
    db.get.return_value = ses
    db.execute.return_value = _scalar(None)
    with pytest.raises(HTTPException) as exc:
        await close_session(db, str(ses.id), Decimal(0), Decimal(0), Decimal(0), Decimal(0), Decimal(0), [])
    assert "autorización previa" in exc.value.detail


# ── 04-10 & 05-26: tope Gs 100.000 ──────────────────────────────────────────

@pytest.mark.asyncio
@patch("api.src.employee_accounts.service.get_employee_by_user", AsyncMock(return_value={"codigo": "1"}))
async def test_close_session_blocks_diff_over_100k_without_supervisor():
    from api.src.ruta_caja.service import close_session

    ses = RouteSession(id=uuid.uuid4(), company_id=uuid.uuid4(), cobrador_id=uuid.uuid4(),
                       fecha=date(2026, 12, 25), estado="abierta", created_by=uuid.uuid4(), legacy_caja_id=999)

    # Diferencia 100.001 -> bloquea
    db = _mock_db()
    db.get.return_value = ses
    db.execute.side_effect = [_filas(("facturas", 200000, 0)), _scalar("100000")]
    with pytest.raises(HTTPException) as exc:
        await close_session(db, str(ses.id), Decimal(99999), Decimal(0), Decimal(0), Decimal(0), Decimal(0), [])
    assert exc.value.status_code == 400
    assert "100.000" in exc.value.detail

    # Diferencia 99.999 -> cierra ok
    db2 = _mock_db()
    db2.get.return_value = ses
    db2.execute.side_effect = [_filas(("facturas", 200000, 0))]
    liq = await close_session(db2, str(ses.id), Decimal(100001), Decimal(0), Decimal(0), Decimal(0), Decimal(0), [])
    assert liq.efectivo_esperado == 200000
    assert ses.estado == "cerrada"


# ── 04-12: faltante/sobrante genera EmployeeAccountMovement ──────────────────

@pytest.mark.asyncio
async def test_authorize_liquidation_records_employee_account_movement():
    from api.src.ruta_caja.service import authorize_liquidation

    cob_id = uuid.uuid4()
    sup_id = uuid.uuid4()
    ses = RouteSession(id=uuid.uuid4(), company_id=uuid.uuid4(), cobrador_id=cob_id,
                       fecha=date(2026, 12, 25), estado="cerrada", closed_by=cob_id, created_by=cob_id)
    liq = RouteLiquidation(id=uuid.uuid4(), route_session_id=ses.id,
                           efectivo_declarado=Decimal(450000), cheques_declarado=Decimal(0),
                           efectivo_esperado=Decimal(500000), estado="pendiente")
    db = _mock_db()
    db.get.side_effect = [liq, ses]
    db.execute.return_value = MagicMock()  # sin cheques en la rendicion
    db.execute.return_value.scalars.return_value.all.return_value = []
    persona = {"codigo": "4013", "nombre": "Ana Prueba", "cedula": "1"}
    with patch("api.src.employee_accounts.service.get_employee_by_user", AsyncMock(return_value=persona)), \
            patch("api.src.employee_accounts.service.fecha_en_periodo_abierto", AsyncMock(return_value=ses.fecha)), \
            patch("api.src.employee_accounts.service._ensure_open_period", AsyncMock(return_value=str(uuid.uuid4()))):
        await authorize_liquidation(db, str(liq.id), str(sup_id))
    movs = [c.args[1] for c in db.execute.call_args_list if len(c.args) > 1 and "fvenc" in c.args[1]]
    assert len(movs) == 1
    m = movs[0]
    assert (m["tipo"], m["signo"], m["monto"], m["euid"], m["ecod"], m["ym"]) == ("faltante", "debito", 50000, str(cob_id), "4013", "2026-12")
    assert str(liq.employee_account_entry_id) == m["id"]


# ── 04-14: list_route_sessions incluye liquidation y cobrador_nombre ─────────

@pytest.mark.asyncio
async def test_list_route_sessions_attaches_liquidation():
    from api.src.ruta_caja.service import list_route_sessions

    cid = uuid.uuid4()
    cob_id = uuid.uuid4()
    ses = RouteSession(id=uuid.uuid4(), company_id=cid, cobrador_id=cob_id,
                       fecha=date(2026, 12, 25), estado="cerrada", created_by=cob_id)
    liq = RouteLiquidation(id=uuid.uuid4(), route_session_id=ses.id,
                           efectivo_declarado=Decimal(100), cheques_declarado=Decimal(0),
                           efectivo_esperado=Decimal(100), estado="pendiente")

    r_ses = MagicMock()
    r_ses.scalars.return_value.all.return_value = [ses]
    r_liq = MagicMock()
    r_liq.scalars.return_value.all.return_value = [liq]
    r_usr = MagicMock()
    r_usr.all.return_value = [(cob_id, "Juan Perez")]

    db = _mock_db()
    r_items = MagicMock()
    r_items.scalars.return_value.all.return_value = []
    db.execute.side_effect = [r_ses, r_liq, r_items, r_usr]

    out = await list_route_sessions(db, str(cid), fecha=date(2026, 12, 25))
    assert len(out) == 1
    assert out[0]["cobrador_nombre"] == "Juan Perez"
    assert out[0]["liquidation"]["id"] == liq.id
    assert out[0]["liquidation"]["diferencia"] == Decimal(0)
