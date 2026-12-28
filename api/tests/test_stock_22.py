"""Unit tests for Task 2.2: Stock (rules 06-07..06-14)."""
from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from api.src.inventory import service as inv_service


@pytest.mark.asyncio
async def test_create_transfer_validates_available_and_reserves():
    db = AsyncMock()
    db.add = MagicMock()
    db.refresh = AsyncMock()
    pid = uuid.uuid4()
    wh_orig = uuid.uuid4()
    wh_dest = uuid.uuid4()
    src = SimpleNamespace(cantidad=10, cantidad_reservada=6)  # only 4 available

    data = SimpleNamespace(
        company_id=uuid.uuid4(),
        warehouse_origen_id=wh_orig,
        warehouse_destino_id=wh_dest,
        observaciones="test",
        items=[{"product_id": str(pid), "cantidad": 5}],
    )
    with patch.object(inv_service, "get_stock", new=AsyncMock(return_value=src)):
        with pytest.raises(ValueError, match="disponible"):
            await inv_service.create_transfer(db, data)

    data.items = [{"product_id": str(pid), "cantidad": 3}]
    with patch.object(inv_service, "get_stock", new=AsyncMock(return_value=src)):
        await inv_service.create_transfer(db, data)
    assert src.cantidad_reservada == 9


@pytest.mark.asyncio
async def test_complete_transfer_releases_reservation_and_writes_two_movements():
    db = AsyncMock()
    added = []
    db.add = MagicMock(side_effect=added.append)
    db.refresh = AsyncMock()
    tid = uuid.uuid4()
    pid = uuid.uuid4()
    wh_orig = uuid.uuid4()
    wh_dest = uuid.uuid4()
    tr = SimpleNamespace(
        id=tid, company_id=uuid.uuid4(), codigo="TRF-1",
        warehouse_origen_id=wh_orig, warehouse_destino_id=wh_dest,
        estado="pendiente", fecha_recepcion=None, user_id_recepcion=None,
    )
    item = SimpleNamespace(product_id=pid, variant_id=None, cantidad_enviada=4, cantidad_recibida=0)
    src = SimpleNamespace(cantidad=10, cantidad_reservada=4, costo_unitario=Decimal("1000"))
    dest = SimpleNamespace(cantidad=2, cantidad_reservada=0, costo_unitario=Decimal("1000"))

    r1 = MagicMock()
    r1.scalar_one_or_none.return_value = tr
    r2 = MagicMock()
    r2.scalars.return_value.all.return_value = [item]
    r3 = MagicMock()
    r3.all.return_value = [(wh_orig, "Central"), (wh_dest, "Capitán Bado")]
    db.execute.side_effect = [r1, r2, r3]

    with patch.object(inv_service, "get_stock", new=AsyncMock(side_effect=[src, dest])):
        await inv_service.complete_transfer(db, str(tid))
    assert src.cantidad == 6
    assert src.cantidad_reservada == 0
    assert dest.cantidad == 6
    assert len(added) == 2  # origen (-) y destino (+)
    assert [m.motivo for m in added] == ["Transferencia a Capitán Bado (TRF-1)", "Transferencia de Central (TRF-1)"]


def test_codigo_y_monto_del_ajuste():
    # inventory_adjustments.codigo es varchar(20): con 22 y 24 letras ningun ajuste ni conteo se podia guardar
    assert all(len(inv_service._codigo_ajuste(p)) == 20 for p in ("ADJ", "ATF"))
    # faltante negativo, sobrante positivo, entero hacia arriba
    assert inv_service._impacto(-3, Decimal("1000.5")) == Decimal("-3002")
    assert inv_service._impacto(2, 1500) == Decimal("3000")


@pytest.mark.asyncio
async def test_close_physical_session_blocks_uncounted_and_uses_signed_net():
    db = AsyncMock()
    db.add = MagicMock()
    sid = uuid.uuid4()
    session = SimpleNamespace(
        id=sid, company_id=uuid.uuid4(), warehouse_id=uuid.uuid4(),
        codigo="TF-1", tipo="general", estado="en_conteo",
    )
    uncounted = SimpleNamespace(estado="pendiente", cantidad_conteo_1=None, diferencia=0, costo_unitario=1000)
    r1 = MagicMock()
    r1.scalar_one_or_none.return_value = session
    r2 = MagicMock()
    r2.scalars.return_value.all.return_value = [uncounted]
    db.execute.side_effect = [r1, r2]

    with pytest.raises(ValueError, match="sin contar"):
        await inv_service.close_physical_session(db, str(sid))

    # Signed net sum: +2 * 1000 + (-5) * 1000 = -3000 (not abs 7000)
    i1 = SimpleNamespace(
        product_id=uuid.uuid4(), product_nombre="A", product_sku="1",
        estado="contado", cantidad_sistema=10, cantidad_conteo_1=12, cantidad_final=12,
        diferencia=2, costo_unitario=1000, impacto_gs=2000,
    )
    i2 = SimpleNamespace(
        product_id=uuid.uuid4(), product_nombre="B", product_sku="2",
        estado="contado", cantidad_sistema=10, cantidad_conteo_1=5, cantidad_final=5,
        diferencia=-5, costo_unitario=1000, impacto_gs=5000,
    )
    r1b = MagicMock()
    r1b.scalar_one_or_none.return_value = session
    r2b = MagicMock()
    r2b.scalars.return_value.all.return_value = [i1, i2]
    db.execute.side_effect = [r1b, r2b]
    with patch.object(inv_service, "_write_audit_log", new=AsyncMock()):
        await inv_service.close_physical_session(db, str(sid))
    assert session.diferencia_total_gs == -3000.0


@pytest.mark.asyncio
async def test_record_quick_merma_rejects_over_stock():
    db = AsyncMock()
    db.add = MagicMock()
    prod = SimpleNamespace(nombre="Gaseosa", costo_promedio=Decimal("5000"), ultimo_costo=Decimal("5000"))
    db.get.return_value = prod
    st = SimpleNamespace(cantidad=3)
    for estricto in (False, True):
      with patch.object(inv_service, "get_stock", new=AsyncMock(return_value=st)), \
              patch("api.src.sales_orders.permisos.regla_empresa", new=AsyncMock(return_value=estricto)):
        with pytest.raises(ValueError, match="supera el stock disponible"):
            await inv_service.record_quick_merma(
                db, str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4()), 5, "vencido"
            )


@pytest.mark.asyncio
async def test_traslado_rechaza_cantidad_no_positiva_y_mismo_deposito():
    a, b, p = uuid.uuid4(), uuid.uuid4(), str(uuid.uuid4())
    for destino, n in ((b, 0), (b, -5), (a, 3)):
        datos = SimpleNamespace(company_id=uuid.uuid4(), warehouse_origen_id=a, warehouse_destino_id=destino, observaciones=None, items=[{"product_id": p, "cantidad": n}])
        with pytest.raises(ValueError):
            await inv_service.create_transfer(AsyncMock(), datos)
