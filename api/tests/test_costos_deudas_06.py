"""Tests para tarea 0.6 — Costos y deudas (06-02, 07-08, 07-10, 07-12, 02-10, 05-01, 05-02)."""

import importlib.util
import sys
import types
import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock


def _load_sync_incremental():
    for mod in ("psycopg", "pymysql", "pymysql.cursors"):
        if mod not in sys.modules and importlib.util.find_spec(mod) is None:
            sys.modules[mod] = types.ModuleType(mod)
    spec = importlib.util.spec_from_file_location(
        "sync_incremental_06",
        "scripts/migracion_casa_gonzalito/sync_incremental.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_sync_productos_uses_preciopromedio_for_costo_promedio(monkeypatch):
    sync = _load_sync_incremental()
    captured = {}

    class FakeCursor:
        def __init__(self, mode="cols"):
            self.mode = mode
            self.sql = ""

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql, *args, **kwargs):
            self.sql = sql

        def fetchall(self):
            if "SHOW COLUMNS" in self.sql:
                return []
            if "FROM presentacion" in self.sql:
                return [(9, "CAJA X12"), (0, "N")]
            return [
                ("2262", None, "PROD 2262", 1, "1", 0, 0, None, None, 6760, Decimal("7202.32"), 8, Decimal("2.80"), None, 7, 5, 50, 30, 2.2, 1.5, "SAP X4", 9, 1),
                ("3012", None, "PROD 3012", 1, "1", 0, 0, None, None, 14836, Decimal("14828.78"), 6, Decimal("1.0"), None, 7, 0, 0, 0, 0.0, 1.0, "N", 0, 0),
                ("21", None, "PROD 21", 1, "1", 0, 0, None, None, 4333, Decimal("4333.27"), 12, Decimal("1.0"), None, 7, 10, 60, 10, 0.5, 0.0, "0", None, 0),
                ("1445", None, "PROD 1445", 1, "1", 0, 0, None, None, 1705, Decimal("1585.23"), 12, Decimal("1.0"), None, None, None, None, None, None, None, None, None, None),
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
    monkeypatch.setattr(sync, "upsert", fake_upsert)
    linea = uuid.uuid4()
    monkeypatch.setattr(sync, "sync_lineas", lambda pg, my: {7: linea})

    sync.sync_productos(None, FakeMy(), {}, sup_map={"1": uuid.uuid4()}, full=False)

    idx = {c: i for i, c in enumerate(captured["cols"])}
    by_sku = {r[idx["sku"]]: (r[idx["costo_promedio"]], r[idx["ultimo_costo"]]) for r in captured["rows"]}
    # la tasa y la línea salen del producto del legacy; sin tasa, 10 %
    extra = {r[idx["sku"]]: (r[idx["iva_tasa"]], r[idx["linea_id"]]) for r in captured["rows"]}
    assert extra == {"2262": (5, linea), "3012": (0, linea), "21": (10, linea), "1445": (10, None)}
    assert {r[idx["sku"]]: r[idx["cajas_por_pallet"]] for r in captured["rows"]} == {"2262": 50, "3012": None, "21": 60, "1445": None}
    ficha = [idx[c] for c in ("cajas_por_piso", "peso_bruto_kg", "comision", "referencia_proveedor", "presentacion", "envase_retornable")]
    assert {r[idx["sku"]]: tuple(r[i] for i in ficha) for r in captured["rows"]} == {
        "2262": (30, Decimal("2.200"), 1.5, "SAP X4", "CAJA X12", True), "3012": (None, None, 1.0, None, None, False),
        "21": (10, Decimal("0.500"), 0.0, None, None, False), "1445": (None, None, None, None, None, False)}
    assert by_sku["2262"] == (7203, 6760)
    assert by_sku["3012"] == (14829, 14836)
    assert by_sku["21"] == (4334, 4333)
    assert by_sku["1445"] == (1586, 1705)


def test_ar_row_preserves_cancelado_balance_and_negative_overpayment():
    sync = _load_sync_incremental()
    row_canc = sync._ar_row(
        1, "C1", date(2026, 12, 30), 1001, 500000, 100000, date(2026, 12, 1), {"C1"}
    )
    assert row_canc is not None
    # monto_original=500000, saldo_pendiente=400000, estado='parcial'
    assert row_canc[7] == 500000
    assert row_canc[8] == 400000
    assert row_canc[10] == "parcial"

    row_neg = sync._ar_row(
        2, "C1", date(2026, 12, 30), 1002, 100000, 123906, date(2026, 12, 1), {"C1"}
    )
    assert row_neg[8] == -23906
    assert row_neg[10] == "parcial"

    row_paid = sync._ar_row(
        3, "C1", date(2026, 12, 30), 1003, 100000, 100000, date(2026, 12, 1), {"C1"}
    )
    assert row_paid[8] == 0
    assert row_paid[10] == "pagado"


def test_ap_row_preserves_credit_note_and_links_by_idunique():
    sync = _load_sync_incremental()
    sup_uuid = uuid.uuid4()
    sup_map = {"22": sup_uuid}
    fc_id = 109228
    po_uuid = uuid.uuid5(sync.NS, f"comp:{fc_id}")
    idunique_map = {290592: (fc_id, date(2026, 10, 29))}

    row = sync._ap_row(
        98804, "22", 1, "10010005710", date(2026, 11, 2), date(2026, 11, 2),
        -622200, 0, 290592, sup_map, idunique_map, {po_uuid}
    )
    assert row[2] == sup_uuid
    assert row[4] is None  # timbrado sin info en tupla legacy de 2 elementos
    assert row[5] == date(2026, 10, 29)  # fecha_emision desde FECHADOC
    assert row[7] == -622200
    assert row[8] == -622200  # saldo negativo conservado (07-12)
    assert row[10] == po_uuid  # enlazado por IDUNIQUE (07-10)
    assert row[11] == "pendiente"


def test_sync_limite_credito_preserves_activo_and_loads_tipo_permitidas(monkeypatch):
    sync = _load_sync_incremental()
    calls = []

    def fake_fetch(my, sql, pk_col_idx=0, batch_size=2000, sleep_s=0.05):
        yield [
            (10, "C1", 5000000, 15, "L", 4),
            (20, "C2", 0, 0, "D", 0),
        ]

    def fake_upsert(pg, table, cols, rows, conflict_col="id", update_cols=None):
        calls.append((table, cols, rows, update_cols))
        return len(rows)

    monkeypatch.setattr(sync, "DRY_RUN", True)
    monkeypatch.setattr(sync, "_fetch_chunked_by_pk", fake_fetch)
    monkeypatch.setattr(sync, "legacy_id_set", lambda my, t, c: {"C1", "C2"})
    monkeypatch.setattr(sync, "set_watermark", lambda *a, **kw: None)
    monkeypatch.setattr(sync, "upsert", fake_upsert)

    my = MagicMock()
    my.cursor.return_value.__enter__.return_value.fetchall.return_value = [("C1", 15)]
    sync.sync_limite_credito(None, my)

    ca_call = next(c for c in calls if c[0] == "credit_accounts")
    _tbl, cols, rows, update_cols = ca_call
    assert "tipo_credito" in cols
    assert "facturas_permitidas" in cols
    assert "activo" not in update_cols
    idx = {c: i for i, c in enumerate(cols)}
    assert rows[0][idx["tipo_credito"]] == "L"
    assert rows[0][idx["facturas_permitidas"]] == 4
    assert rows[0][idx["dias_plazo"]] == 15
    assert [r[idx["dias_tolerancia"]] for r in rows] == [15, 0]  # 0 en la ficha: vale lo general (02-03)
    assert rows[1][idx["tipo_credito"]] == "D"
    assert rows[1][idx["facturas_permitidas"]] == 0
