"""Foto de existencia (06-16) y existencia valorizada a una fecha (06-17)."""
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.src.inventory import fotos
from api.src.reports import service


def _db(*resultados):
    db = AsyncMock()
    db.execute = AsyncMock(side_effect=list(resultados))
    return db


def _uno(*valores):
    r = MagicMock()
    r.one.return_value = valores
    return r


@pytest.mark.asyncio
@pytest.mark.parametrize("foto, kardex, espera", [
    (True, date(2026, 1, 1), "foto"),
    (False, date(2025, 12, 31), "kardex"),
    (False, date(2026, 3, 31), "kardex"),   # el cierre del día anterior al primer movimiento se puede calcular
])
async def test_de_donde_sale(foto, kardex, espera):
    assert await fotos.origen_a_fecha(_db(_uno(foto, kardex, None)), "c", date(2026, 3, 31)) == espera


@pytest.mark.asyncio
async def test_sin_datos_lo_dice_en_vez_de_mostrar_lo_de_hoy():
    with pytest.raises(ValueError, match="movimientos desde el 01/01/2026.*foto más cercana es del 30/11/2025"):
        await fotos.origen_a_fecha(_db(_uno(False, date(2026, 1, 1), date(2025, 11, 30))), "c", date(2025, 11, 15))


@pytest.mark.asyncio
async def test_hoy_o_despues_es_la_existencia_actual():
    assert await fotos.origen_a_fecha(None, "c", fotos.hoy()) == "actual"
    assert await fotos.origen_a_fecha(None, "c", None) == "actual"
    with pytest.raises(ValueError, match="cuando el día terminó"):
        await fotos.tomar(None, "c", fotos.hoy())


@pytest.mark.asyncio
@pytest.mark.parametrize("atraso, dias", [(None, 1), (1, 0), (3, 2), (30, fotos.DIAS_ATRAS)])
async def test_completa_los_dias_que_faltan(monkeypatch, atraso, dias):
    ultima = MagicMock()
    ultima.scalar.return_value = fotos.hoy() - timedelta(days=atraso) if atraso else None
    monkeypatch.setattr(fotos, "tomar", AsyncMock(return_value=5))
    hechas = await fotos.tomar_pendientes(_db(ultima), "c")
    assert len(hechas) == dias
    assert not dias or max(hechas) == (fotos.hoy() - timedelta(days=1)).isoformat()


@pytest.mark.asyncio
async def test_informe_trae_detalle_proveedor_y_deposito(monkeypatch):
    def fila(prod, wh, cant, costo, prov="s1"):
        return {"product_id": prod, "sku": prod, "producto": prod, "unidad_medida": "UN", "supplier_id": prov, "supplier_name": prov or "Sin proveedor",
                "warehouse_id": wh, "warehouse_name": wh, "cantidad": Decimal(cant), "costo": Decimal(costo)}
    monkeypatch.setattr(fotos, "origen_a_fecha", AsyncMock(return_value="actual"))
    monkeypatch.setattr(service, "_exec", AsyncMock(return_value=[
        fila("a", "d1", 10, 1000), fila("a", "d2", 5, 1000), fila("b", "d1", 2, 7500, None), fila("c", "d1", -3, 500)]))
    r = await service.get_inventory_valuation(None, "c")
    assert (r["total_value"], r["total_products"], r["total_units"]) == (30000, 2, 17)
    assert r["en_rojo"] == {"articulos": 1, "unidades": -3, "valor": -1500}
    assert {p["supplier_name"]: (p["total_value"], p["percentage"]) for p in r["by_supplier"]} == {"s1": (15000, 50.0), "Sin proveedor": (15000, 50.0)}
    assert sum(w["total_value"] for w in r["by_warehouse"]) == sum(i["valor_total"] for i in r["items"]) == 30000
