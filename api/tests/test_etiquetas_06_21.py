"""06-21: la etiqueta lleva el mayorista que de verdad se cobra (tramos de Precio 1), nunca uno inventado."""
import re
import uuid
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.src.label_printing.schemas import LabelSourceFilter
from api.src.label_printing.service import resolve_label_items

RAIZ = Path(__file__).resolve().parents[2]


async def _sql(filtro):
    p = MagicMock(id=uuid.uuid4(), sku="1", nombre="A", codigo_barra=None, precio_regular=0, precio_venta=2100, costo_promedio=1, categoria=None)
    productos = MagicMock(); productos.scalars.return_value.all.return_value = [p]; productos.all.return_value = [(p, date(2026, 12, 1), "PROV")]
    tramos = MagicMock(); tramos.scalars.return_value.all.return_value = [MagicMock(product_id=p.id, min_qty=24, precio_unitario=1900)]
    db = AsyncMock(); db.execute.side_effect = [productos, tramos]
    items = await resolve_label_items(db, str(uuid.uuid4()), filtro)
    return items, [str(c.args[0].compile(compile_kwargs={"literal_binds": True})) for c in db.execute.call_args_list]


@pytest.mark.asyncio
async def test_el_mayorista_sale_de_los_tramos_de_precio_1():
    for filtro in (LabelSourceFilter(precios_desde=date(2026, 12, 21)), LabelSourceFilter(purchase_order_id=uuid.uuid4())):
        items, sql = await _sql(filtro)
        assert (items[0].cantidad, items[0].escalas[0].min_qty, items[0].escalas[0].precio_unitario) == (1, 24, 1900)
        assert "'Precio 1'" in sql[1]


@pytest.mark.asyncio
async def test_precios_cambiados_cuenta_desde_la_medianoche_de_asuncion():
    _, sql = await _sql(LabelSourceFilter(precios_desde=date(2026, 12, 21)))
    assert "2026-12-21 00:00:00-03:00" in sql[0] and "activo" in sql[0]


def test_la_pantalla_no_inventa_un_mayorista():
    assert not re.search(r"\*\s*0\.9\b", (RAIZ / "ui-web/src/pages/labels/LabelsPage.tsx").read_text())
