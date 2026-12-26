"""V5 (claves fuera de los scripts), V6 (tienda publica apagada) y V7 (respaldo)."""
import asyncio
import os
import stat
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from api.src.backups import service as backups
from api.src.db import get_db
from api.src.ecommerce import service as tienda
from api.src.ecommerce.router import router as ecommerce_router

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "migracion_casa_gonzalito"
CON_MYSQL = ["migrate_lineas", "backfill_hora_ventas", "import_roster", "migrate_objetivos",
             "backfill_vendedor", "backfill_costo"]


@pytest.mark.parametrize("nombre", CON_MYSQL)
def test_script_no_trae_clave_escrita(nombre):
    src = (SCRIPTS / f"{nombre}.py").read_text(encoding="utf-8")
    assert "password=" not in src
    assert "postgresql://" not in src
    assert 'raise SystemExit("Falta MYSQL_PASSWORD' in src
    compile(src, nombre, "exec")


def _db_config(config):
    db = MagicMock()
    res = MagicMock()
    res.scalar_one_or_none.return_value = config
    db.execute = AsyncMock(return_value=res)
    return db


async def _pedir(config, metodo, ruta, **kw):
    app = FastAPI()
    app.include_router(ecommerce_router)
    app.dependency_overrides[get_db] = lambda: _db_config(config)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        return await c.request(metodo, ruta, **kw)


@pytest.mark.asyncio
@pytest.mark.parametrize("config", [None, {}, {"tienda_online": "false"}])
@pytest.mark.parametrize("metodo,ruta", [
    ("GET", "/api/v1/ecommerce/catalog"),
    ("GET", f"/api/v1/ecommerce/catalog/{uuid.uuid4()}"),
    ("GET", "/api/v1/ecommerce/categories"),
    ("POST", "/api/v1/ecommerce/auth/register"),
    ("GET", "/api/v1/ecommerce/cart"),
])
async def test_tienda_apagada_no_responde(config, metodo, ruta):
    r = await _pedir(config, metodo, ruta, **({"json": {}} if metodo == "POST" else {}))
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_tienda_encendida_responde():
    with patch.object(tienda, "get_categories", AsyncMock(return_value=[])):
        r = await _pedir({"tienda_online": True}, "GET", "/api/v1/ecommerce/categories")
    assert r.status_code == 200


@pytest.mark.asyncio
async def test_catalogo_usa_stock_real_y_no_inventa_marca():
    def producto(precio):
        return SimpleNamespace(id=uuid.uuid4(), sku="1", nombre="Cosa", descripcion=None, codigo_barra=None,
                               unidad_medida="UN", categoria_id=None, precio_venta=precio, ultimo_costo=1001)
    con, sin = producto(1500), producto(0)
    total, filas, stock = MagicMock(), MagicMock(), MagicMock()
    total.scalar.return_value = 2
    filas.all.return_value = [(con, None), (sin, None)]
    stock.all.return_value = [(con.id, 7)]
    db = MagicMock()
    db.execute = AsyncMock(side_effect=[total, filas, stock])
    r = await tienda.get_catalog(db, str(uuid.uuid4()))
    a, b = r["products"]
    assert (a["stock"], b["stock"]) == (7, 0)
    assert b["precio"] == 1252  # 1001 * 1,25 = 1251,25 hacia arriba
    assert a["descuento"] is None
    assert "Super Extra" not in str(r)


@pytest.mark.asyncio
async def test_respaldo_solo_legible_por_el_dueno(tmp_path, monkeypatch):
    monkeypatch.setattr(backups.settings, "backup_dir", str(tmp_path))
    monkeypatch.setattr(backups.settings, "database_url", "postgresql+asyncpg://u:pw@127.0.0.1:5432/db")
    monkeypatch.setattr(backups.settings, "backup_offsite_target", "")
    db = MagicMock(commit=AsyncMock(), refresh=AsyncMock())

    def fake_run(args, **kwargs):
        Path(args[args.index("-f") + 1]).write_bytes(b"PGDMP")
        return MagicMock(returncode=0, stderr="")

    previo = os.umask(0o002)
    try:
        with patch.object(backups.subprocess, "run", side_effect=fake_run):
            record = await backups.create_backup(db, schema_name="public")
    finally:
        os.umask(previo)
    assert stat.S_IMODE((tmp_path / record.filename).stat().st_mode) == 0o600
    assert stat.S_IMODE(tmp_path.stat().st_mode) == 0o700


@pytest.mark.asyncio
@pytest.mark.parametrize("estado,limpiezas", [("completed", 1), ("failed", 0)])
async def test_job_solo_limpia_vencidos_si_el_respaldo_salio_bien(estado, limpiezas):
    from api.src import scheduler

    tenant = SimpleNamespace(id=uuid.uuid4(), schema_name="public", slug="x")
    res = MagicMock()
    res.scalars.return_value.all.return_value = [tenant]
    sesion = MagicMock()
    sesion.__aenter__ = AsyncMock(return_value=MagicMock(execute=AsyncMock(return_value=res)))
    sesion.__aexit__ = AsyncMock(return_value=False)
    limpiar = AsyncMock()
    with patch.object(scheduler, "async_session_factory", return_value=sesion), \
         patch.object(scheduler, "get_schedule_config", AsyncMock(return_value={"enabled": True})), \
         patch.object(scheduler, "create_backup", AsyncMock(return_value=SimpleNamespace(status=estado))), \
         patch.object(scheduler, "cleanup_expired", limpiar):
        await scheduler.run_scheduled_backups()
    assert limpiar.await_count == limpiezas


@pytest.mark.asyncio
async def test_scheduler_arranca_a_las_02_de_asuncion_con_la_config_guardada():
    from api.src import scheduler

    guardada = {"frequency": "daily", "hour": 3, "minute": 30}
    with patch.object(scheduler, "get_schedule_config", AsyncMock(return_value=guardada)):
        scheduler.start_scheduler()
        job = scheduler.scheduler.get_job("daily_tenant_backups")
        assert str(job.trigger.timezone) == "America/Asuncion"
        assert job.misfire_grace_time == 3600
        await asyncio.sleep(0.05)
        horario = str(scheduler.scheduler.get_job("daily_tenant_backups").trigger)
    scheduler.scheduler.shutdown(wait=False)
    assert "hour='3'" in horario and "minute='30'" in horario
