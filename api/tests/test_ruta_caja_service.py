from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from datetime import date
import uuid


def _mock_db():
    db = MagicMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.execute = AsyncMock()
    db.get = AsyncMock()
    return db


@pytest.mark.asyncio
async def test_open_session_sets_fondo_inicial():
    """open_route_session creates RouteSession with correct fondo_inicial."""
    from api.src.ruta_caja.service import open_route_session
    db = _mock_db()
    db.execute.return_value.scalar_one_or_none = MagicMock(return_value=None)
    session = await open_route_session(
        db,
        company_id="00000000-0000-0000-0000-000000000010",
        cobrador_id=str(uuid.uuid4()),
        route_id=None,
        fecha=date.today(),
        fondo_inicial=50000,
        created_by=str(uuid.uuid4()),
    )
    db.add.assert_called_once()
    added = db.add.call_args[0][0]
    assert added.fondo_inicial == 50000
    assert added.estado == "abierta"


@pytest.mark.asyncio
async def test_open_session_duplicate_returns_409():
    """open_route_session raises HTTPException 409 if session already exists today."""
    from api.src.ruta_caja.service import open_route_session
    from fastapi import HTTPException
    from api.src.ruta_caja.models import RouteSession
    db = _mock_db()
    existing = MagicMock(spec=RouteSession)
    existing.fecha = date.today()
    db.execute.return_value.scalar_one_or_none = MagicMock(return_value=existing)
    with pytest.raises(HTTPException) as exc_info:
        await open_route_session(
            db, "cid", str(uuid.uuid4()), None, date.today(), 0, str(uuid.uuid4())
        )
    assert exc_info.value.status_code == 409


def _sesion(legacy_caja_id=267575):
    ses = MagicMock()
    ses.id = uuid.uuid4()
    ses.cobrador_id = uuid.uuid4()
    ses.fecha = date(2026, 7, 21)
    ses.estado = "abierta"
    ses.legacy_caja_id = legacy_caja_id
    ses.closed_at = None
    return ses


def _filas(*filas):
    return MagicMock(fetchall=MagicMock(return_value=list(filas)))


@pytest.mark.asyncio
async def test_close_session_calcula_esperado_con_la_formula():
    """efectivo_esperado = facturas - credito + cobros + otros ingresos - devoluciones - depositos - gastos."""
    from api.src.ruta_caja.service import close_session
    db = _mock_db()
    db.get.return_value = _sesion()
    db.execute.side_effect = [_filas(
        ("facturas", 2545986, 0), ("cobro", 50344, 0), ("otro_ingreso", 4952, 0),
        ("deposito", 2600382, 0), ("credito", 900, 0),
    ), MagicMock()]
    sid = str(uuid.uuid4())
    await close_session(db, sid, 0, 0, 0, 0, 0, [], closed_by=str(uuid.uuid4()))
    liq_obj = [c[0][0] for c in db.add.call_args_list if hasattr(c[0][0], "efectivo_esperado")][-1]
    assert liq_obj.efectivo_esperado == 0
    assert liq_obj.total_cobrado_ar == 50344


@pytest.mark.asyncio
async def test_close_session_sin_movimientos_espera_cero():
    from api.src.ruta_caja.service import close_session
    db = _mock_db()
    db.get.return_value = _sesion()
    db.execute.side_effect = [_filas()]
    await close_session(db, str(uuid.uuid4()), 30000, 0, 0, 0, 0, [])
    liq_obj = db.add.call_args_list[0][0][0]
    assert liq_obj.efectivo_esperado == 0


@pytest.mark.asyncio
async def test_authorize_faltante_no_lo_aprueba_quien_cerro():
    from api.src.ruta_caja.service import authorize_liquidation
    from fastapi import HTTPException
    db = _mock_db()
    cobrador = str(uuid.uuid4())
    liq = MagicMock(estado="pendiente", efectivo_declarado=900, cheques_declarado=0, efectivo_esperado=1000)
    ses = _sesion()
    ses.closed_by = cobrador
    db.get.side_effect = [liq, ses]
    with pytest.raises(HTTPException) as exc_info:
        await authorize_liquidation(db, str(uuid.uuid4()), supervisor_id=cobrador)
    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_authorize_faltante_otro_supervisor_si_puede():
    from api.src.ruta_caja.service import authorize_liquidation
    db = _mock_db()
    liq = MagicMock(estado="pendiente", efectivo_declarado=900, cheques_declarado=0, efectivo_esperado=1000)
    ses = _sesion()
    ses.closed_by = str(uuid.uuid4())
    db.get.side_effect = [liq, ses]
    r = MagicMock()
    r.first.return_value = r.mappings.return_value.first.return_value = None  # ningún mes liquidado; el cajero no está en el padrón
    db.execute.return_value = r
    out = await authorize_liquidation(db, str(uuid.uuid4()), supervisor_id=str(uuid.uuid4()))
    assert out.estado == "autorizada"


@pytest.mark.asyncio
async def test_authorize_already_authorized_returns_409():
    """authorize_liquidation raises 409 if estado != 'pendiente'."""
    from api.src.ruta_caja.service import authorize_liquidation
    from fastapi import HTTPException
    db = _mock_db()
    liq = MagicMock()
    liq.estado = "autorizada"
    db.get.return_value = liq
    with pytest.raises(HTTPException) as exc_info:
        await authorize_liquidation(db, str(uuid.uuid4()), supervisor_id=str(uuid.uuid4()))
    assert exc_info.value.status_code == 409


@pytest.mark.asyncio
async def test_sesion_propia_usa_cobros_de_ar_con_zona_asuncion():
    """Una sesion sin caja legacy toma los cobros en efectivo de AR del dia, en America/Asuncion."""
    from api.src.ruta_caja import service
    db = _mock_db()
    db.get.return_value = _sesion(legacy_caja_id=None)
    db.execute.side_effect = [_filas(), MagicMock(fetchone=MagicMock(return_value=(0, 0))), _filas(),
                              MagicMock(scalar=MagicMock(return_value=120000))]
    with patch.object(service, "descuentos_sesion", AsyncMock(return_value=0)):
        await service.close_session(db, str(uuid.uuid4()), 120000, 0, 0, 0, 0, [])
    assert "AT TIME ZONE" in str(db.execute.call_args_list[3][0][0])
    liq_obj = db.add.call_args_list[0][0][0]
    assert liq_obj.efectivo_esperado == 120000


@pytest.mark.asyncio
async def test_sesion_propia_descuenta_lo_que_el_cliente_rechazo():
    """Contado 50.620 y credito 50.620; rechazos de 10.124 (contado) y 5.000 (credito): se rinden 40.496."""
    from api.src.ruta_caja import service
    db = _mock_db()
    ses = _sesion(legacy_caja_id=None)
    db.execute.side_effect = [_filas(("facturas", 101240, 50620)), MagicMock(fetchone=MagicMock(return_value=(15124, 5000))), _filas(),
                              MagicMock(scalar=MagicMock(return_value=0))]
    r = service.calcular_rendicion(await service.movimientos_sesion(db, ses))
    assert (r["credito"], r["devoluciones"], r["total"]) == (45620, 15124, 40496)


@pytest.mark.asyncio
async def test_contado_que_el_cliente_firmo_no_se_le_exige_al_cobrador():
    """Contado 100.000 firmado entero; despues devuelve 20.000: 80.000 por cobrar, 20.000 devueltos, nada para entregar."""
    from api.src.ruta_caja import service
    db = _mock_db()
    db.execute.side_effect = [_filas(("facturas", 100000, 0)), MagicMock(fetchone=MagicMock(return_value=(20000, 0))),
                              _filas((100000, 20000)), MagicMock(scalar=MagicMock(return_value=0))]
    r = service.calcular_rendicion(await service.movimientos_sesion(db, _sesion(legacy_caja_id=None)))
    assert (r["credito"], r["devoluciones"], r["total"]) == (80000, 20000, 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("accion", ["observe_liquidation", "reject_liquidation"])
async def test_rendicion_devuelta_reabre_la_caja(accion):
    from api.src.ruta_caja import service
    db = _mock_db()
    ses = _sesion()
    ses.estado = "cerrada"
    db.get.side_effect = [MagicMock(estado="pendiente"), ses]
    await getattr(service, accion)(db, str(uuid.uuid4()), str(uuid.uuid4()), "falta el recibo")
    assert ses.estado == "abierta"
