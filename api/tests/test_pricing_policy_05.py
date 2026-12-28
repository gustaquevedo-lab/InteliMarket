"""Tests para tarea 0.5 — Clientes y productos (reglas 11-02, 11-06, 01-19, 02-05, 08-11)."""

import importlib.util
import sys
import types
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from api.src.distribuidora.pricing_policy import (
    POLICY_TO_BASE_SLUG,
    policy_base_slug,
    resolve_policy_price,
)
from api.src.products.schemas import ProductCreate


def _load_sync_incremental():
    for mod in ("psycopg", "pymysql", "pymysql.cursors"):
        if mod not in sys.modules and importlib.util.find_spec(mod) is None:
            sys.modules[mod] = types.ModuleType(mod)
    spec = importlib.util.spec_from_file_location(
        "sync_incremental_05",
        "scripts/migracion_casa_gonzalito/sync_incremental.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_policy_to_base_slug_mapping():
    assert POLICY_TO_BASE_SLUG[0] == "pl1"
    assert POLICY_TO_BASE_SLUG[1] == "pl1"
    assert POLICY_TO_BASE_SLUG[2] == "pl4"
    assert POLICY_TO_BASE_SLUG[3] == "pl3"
    assert POLICY_TO_BASE_SLUG[5] == "pl6"
    assert POLICY_TO_BASE_SLUG[8] == "pl7"
    assert POLICY_TO_BASE_SLUG[10] is None
    assert policy_base_slug(None) == "pl1"
    assert policy_base_slug(8) == "pl7"
    assert policy_base_slug(10) is None


def test_resolve_policy_price_ranges_and_cost():
    prices = {
        "pl1": 10000,
        "pl2": 9500,
        "pl3": 9000,
        "pl4": 8800,
        "pl5": 8500,
        "pl6": 8000,
        "pl7": 7800,
    }
    assert resolve_policy_price(0, prices) == Decimal("10000")
    assert resolve_policy_price(2, prices) == Decimal("8500")
    assert resolve_policy_price(3, prices) == Decimal("9000")
    assert resolve_policy_price(5, prices) == Decimal("7800")
    assert resolve_policy_price(8, prices) == Decimal("7800")
    assert resolve_policy_price(10, prices, costo=Decimal("6500")) == Decimal("6500")
    assert resolve_policy_price(10, prices, costo=None) is None
    assert resolve_policy_price(8, {"pl1": 10000}) == Decimal("10000")


def test_product_create_requires_unidades_por_caja_for_physical():
    cid = uuid4()
    with pytest.raises(ValidationError):
        ProductCreate(company_id=cid, nombre="Gaseosa", tipo="producto", unidades_por_caja=Decimal("0"))
    with pytest.raises(ValidationError):
        ProductCreate(company_id=cid, nombre="Gaseosa", tipo="producto", unidades_por_caja=None)
    with pytest.raises(ValidationError):
        ProductCreate(company_id=cid, nombre="Gaseosa", tipo="producto", unidades_por_caja=Decimal("10000"))

    ok = ProductCreate(company_id=cid, nombre="Gaseosa", tipo="producto", unidades_por_caja=Decimal("6"))
    assert ok.unidades_por_caja == Decimal("6")

    svc = ProductCreate(company_id=cid, nombre="Flete", tipo="servicio", tipo_producto="servicio")
    assert svc.unidades_por_caja is None


def test_sync_clientes_does_not_write_credito_limite(monkeypatch):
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
                ("C001", "CLI UNO", None, None, "123", "80000001", "1", "Dir", "PJC", "0981", "a@b.com",
                 1, 0, 0, 2, None, "OBRERO", "0", "HOGAR", "C", "IMPORTES CONSOLIDADOS", "0", "N"),
                ("C002", "CLI OCHO", None, None, "456", "80000002", "2", "Dir", "PJC", "0982", "b@b.com",
                 0, 30, 0, 8, None, "0", None, "0", ".", None, "271525", ""),
            ]

    class FakeMy:
        def cursor(self):
            return FakeCursor()

    def fake_upsert(pg, table, cols, rows, conflict_col="id", update_cols=None):
        captured["table"] = table
        captured["cols"] = cols
        captured["rows"] = rows
        return len(rows)

    monkeypatch.setattr(sync, "get_watermark", lambda pg, entity: (0, None))
    monkeypatch.setattr(sync, "set_watermark", lambda *a, **kw: None)
    monkeypatch.setattr(sync, "upsert", fake_upsert)

    sync.sync_clientes(None, FakeMy(), full=False)

    assert captured["table"] == "customers"
    assert "credito_limite" not in captured["cols"]
    assert "precio_politica" in captured["cols"]
    assert "credito_preventa_habilitado" in captured["cols"]
    col_idx = {c: i for i, c in enumerate(captured["cols"])}
    r1, r2 = captured["rows"]
    assert r1[col_idx["precio_politica"]] == 2
    assert r1[col_idx["price_list_id"]] == sync.plist_id("pl4")
    # 11-01: lo que el legacy rellena con 0, N o punto queda vacío
    ficha = ("barrio", "zona", "canal_venta", "categoria_cliente", "contribuyente", "telefono2", "observacion")
    assert [r1[col_idx[c]] for c in ficha] == ["OBRERO", None, "HOGAR", "C", "IMPORTES CONSOLIDADOS", None, None]
    assert [r2[col_idx[c]] for c in ficha] == [None, None, None, None, None, "271525", None]
    assert r1[col_idx["credito_preventa_habilitado"]] is True
    assert r2[col_idx["precio_politica"]] == 8
    assert r2[col_idx["price_list_id"]] == sync.plist_id("pl7")
    assert r2[col_idx["credito_preventa_habilitado"]] is False
