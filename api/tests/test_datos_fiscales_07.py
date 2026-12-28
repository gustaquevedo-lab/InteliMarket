"""Tests para tarea 0.7 — Datos fiscales (03-07, 03-15, 09-22, 11-19)."""

import importlib.util
import sys
import types
import uuid
from datetime import date


def _load_sync_incremental():
    for mod in ("psycopg", "pymysql", "pymysql.cursors"):
        if mod not in sys.modules and importlib.util.find_spec(mod) is None:
            sys.modules[mod] = types.ModuleType(mod)
    spec = importlib.util.spec_from_file_location(
        "sync_incremental_07",
        "scripts/migracion_casa_gonzalito/sync_incremental.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_sifen_estado_from_fe_never_returns_pendiente():
    sync = _load_sync_incremental()
    cdc = "01800054270001001030507822026122110134340757"
    # Con CDC pero sin respuesta de la DNIT no se puede afirmar que este aprobado.
    assert sync._sifen_estado_from_fe(0, cdc) == "sin_respuesta"
    assert sync._sifen_estado_from_fe(None, cdc) == "sin_respuesta"
    assert sync._sifen_estado_from_fe(5, cdc) == "sin_respuesta"
    assert sync._sifen_estado_from_fe(2, cdc) == "rechazado_legacy"
    assert sync._sifen_estado_from_fe(3, cdc) == "rechazado_legacy"
    assert sync._sifen_estado_from_fe(4, cdc) == "aprobado"
    assert sync._sifen_estado_from_fe(1, cdc) == "aprobado"
    assert sync._sifen_estado_from_fe(6, cdc) == "cancelado_legacy"
    assert sync._sifen_estado_from_fe(0, "0") is None
    assert sync._sifen_estado_from_fe(0, None) is None


def test_ap_row_populates_timbrado_from_fac_compras():
    sync = _load_sync_incremental()
    sup_uuid = uuid.uuid4()
    po_uuid = uuid.uuid5(sync.NS, "comp:109228")
    idunique_map = {290592: (109228, date(2026, 10, 29), "17090459", 21000, 79000)}

    row = sync._ap_row(
        98804, "22", 1, "10010005710", date(2026, 11, 2), date(2026, 11, 2),
        100000, 0, 290592, {"22": sup_uuid}, idunique_map, {po_uuid}
    )
    # (id, company_id, supplier_id, numero_factura, timbrado, fecha_emision, ...)
    assert row[4] == "17090459"
    assert row[5] == date(2026, 10, 29)
    assert row[10] == po_uuid
    assert row[12:] == (7182, 1000)  # iva_10 e iva_5, para proponer la retencion (09-11)


def test_sync_notas_sets_vendedor_factura_numero_and_returns_ids(monkeypatch):
    sync = _load_sync_incremental()
    captured = {}

    class FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, *args, **kwargs):
            pass

        def fetchall(self):
            return [
                (293690, "C1", 200010010052210.0, 50000, date(2026, 12, 1), "DEVOLUCION", None, "4043", 2993467, 200010010280767.0, 1),
            ]

    class FakeMy:
        def cursor(self):
            return FakeCursor()

    def fake_upsert(pg, table, cols, rows, conflict_col="id", update_cols=None):
        captured["cols"] = cols
        captured["rows"] = rows
        return len(rows)

    monkeypatch.setattr(sync, "DRY_RUN", True)
    monkeypatch.setattr(sync, "get_watermark", lambda pg, entity: (0, None))
    monkeypatch.setattr(sync, "set_watermark", lambda *a, **kw: None)
    monkeypatch.setattr(sync, "legacy_id_set", lambda my, t, c: {"C1"})
    monkeypatch.setattr(sync, "depositos_cargados", lambda pg: {str(sync.wh_uuid(1))})
    monkeypatch.setattr(sync, "upsert", fake_upsert)

    ids, max_id = sync.sync_notas(None, FakeMy())
    assert ids == {293690}
    assert max_id == 293690
    idx = {c: i for i, c in enumerate(captured["cols"])}
    r = captured["rows"][0]
    assert r[idx["factura_numero"]] == "200010010052210"
    assert r[idx["vendedor_codigo"]] == "4043"
    assert "IDFAC=2993467" in r[idx["observaciones"]]
    assert r[idx["warehouse_id"]] == sync.wh_uuid(1)  # sin depósito, la devolución no resta en los informes por depósito


def test_sync_compras_sets_numero_factura_timbrado_fecha_documento(monkeypatch):
    sync = _load_sync_incremental()
    captured = {}

    class FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, *args, **kwargs):
            pass

        def fetchall(self):
            return [
                (109228, 109228, "22", "10010003442", date(2026, 11, 1), date(2026, 10, 29),
                 "17090459", 110000, 100000, 0, 0, 110000),
            ]

    class FakeMy:
        def cursor(self):
            return FakeCursor()

    def fake_upsert(pg, table, cols, rows, conflict_col="id", update_cols=None):
        captured["cols"] = cols
        captured["rows"] = rows
        return len(rows)

    sup_uuid = uuid.uuid4()
    monkeypatch.setattr(sync, "DRY_RUN", True)
    monkeypatch.setattr(sync, "get_watermark", lambda pg, entity: (0, None))
    monkeypatch.setattr(sync, "set_watermark", lambda *a, **kw: None)
    monkeypatch.setattr(sync, "upsert", fake_upsert)

    sync.sync_compras(None, FakeMy(), {"22": sup_uuid}, full=False)
    idx = {c: i for i, c in enumerate(captured["cols"])}
    r = captured["rows"][0]
    assert r[idx["numero_factura"]] == "10010003442"
    assert r[idx["timbrado"]] == "17090459"
    assert r[idx["fecha_documento"]] == date(2026, 10, 29)
