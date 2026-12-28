"""Tests for sync_incremental watermark timezone handling and price lists (task 0.3)."""
import importlib.util
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock
from uuid import UUID
from zoneinfo import ZoneInfo

for _mod in ("psycopg", "pymysql", "pymysql.cursors"):
    if _mod not in sys.modules and importlib.util.find_spec(_mod) is None:
        sys.modules[_mod] = MagicMock()

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "migracion_casa_gonzalito" / "sync_incremental.py"

spec = importlib.util.spec_from_file_location("sync_incremental", SCRIPT_PATH)
sync_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync_mod)


def _mock_pg_returning(row):
    cur = MagicMock()
    cur.fetchone.return_value = row
    cur.__enter__.return_value = cur
    cur.__exit__.return_value = False
    pg = MagicMock()
    pg.cursor.return_value = cur
    return pg, cur


def test_get_watermark_converts_to_asuncion_not_utc():
    # 18:14:41 UTC en diciembre (PYT = UTC-3) es 15:14:41 en Pedro Juan Caballero
    pg, _ = _mock_pg_returning((0, datetime(2026, 12, 24, 18, 14, 41, tzinfo=timezone.utc)))
    last_id, ts = sync_mod.get_watermark(pg, "stock")
    assert last_id == 0
    assert ts == datetime(2026, 12, 24, 15, 14, 41)
    assert ts.tzinfo is None


def test_set_watermark_tags_naive_datetime_with_asuncion_tz(monkeypatch):
    monkeypatch.setattr(sync_mod, "DRY_RUN", False)
    pg, cur = _mock_pg_returning(None)
    naive_local = datetime(2026, 12, 24, 15, 14, 41)
    sync_mod.set_watermark(pg, "stock", last_synced_at=naive_local)

    args = cur.execute.call_args[0][1]
    passed_ts = args[2]
    assert passed_ts.tzinfo == ZoneInfo("America/Asuncion")
    assert passed_ts.hour == 15
    assert passed_ts.minute == 14
    assert passed_ts.second == 41
    pg.commit.assert_called_once()


def test_watermark_roundtrip_zero_drift(monkeypatch):
    monkeypatch.setattr(sync_mod, "DRY_RUN", False)
    pg_write, cur_write = _mock_pg_returning(None)
    original_local = datetime(2026, 12, 24, 15, 14, 41)
    sync_mod.set_watermark(pg_write, "precios", last_synced_at=original_local)
    stored_utc = cur_write.execute.call_args[0][1][2].astimezone(timezone.utc)

    pg_read, _ = _mock_pg_returning((0, stored_utc))
    _, read_back = sync_mod.get_watermark(pg_read, "precios")
    assert read_back == original_local


def test_price_lists_include_sugerido():
    assert len(sync_mod.ALL_PRICE_LISTS) == 8
    assert sync_mod.ALL_PRICE_LISTS[-1] == ("plsug", "Precio Sugerido")
    assert sync_mod.plist_id("plsug") == UUID("b87ba712-1eca-5f35-9364-6363788f3589")


def test_texto_de_cada_renglon_de_servicio():
    f = sync_mod.textos_por_renglon
    assert f(["Comisión octubre", "Comisión unidades"], 2) == ["Comisión octubre", "Comisión unidades"]
    assert f(["0", "Internet setiembre"], 2) == ["Internet setiembre"] * 2  # no se sabe de cuál es: va en los dos
    assert f(["Introducción", "5 % desde 5 cajas"], 1) == ["Introducción / 5 % desde 5 cajas"]
    assert f([], 1) == [None]


def test_cajas_copiadas_abiertas_se_vuelven_a_leer():
    """04-18: una caja copiada abierta se cierra dias despues; antes nunca se volvia a leer."""
    import uuid
    abierta = uuid.uuid5(sync_mod.NS, "caja:90000")
    ids = sync_mod.cajas_a_releer(100000, {abierta}, recientes=10, alcance=20000)
    assert ids == [90000, *range(99991, 100001)]
    assert sync_mod.cajas_a_releer(0, set()) == []
