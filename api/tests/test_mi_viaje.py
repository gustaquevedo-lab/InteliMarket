"""04-19: el viaje del repartidor sale con sus paradas y con nombres, no con códigos internos."""
import uuid
from datetime import date, datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.src.viajes import service
from api.src.viajes.models import Trip
from api.src.viajes.schemas import TripResponse


@pytest.mark.asyncio
async def test_mi_viaje_trae_paradas_con_nombres():
    t, s, x = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    trip = Trip(id=t, company_id=x, cobrador_id=x, despachante_id=x, patente="ABC 123", fecha=date(2026, 12, 28), estado="listo",
                orden_carga_impresa=False, created_at=datetime.now(timezone.utc))
    parada = dict(id=s, trip_id=t, sales_order_id=x, customer_id=x, orden_visita=1, estado="pendiente", firmado=False, observaciones=None,
                  visited_at=None, cliente="DESPENSA UNO", direccion=None, telefono=None, pedido="P-1", factura="001-001-0000001", condicion="credito", total=30000)
    item = dict(id=x, stop_id=s, sales_order_item_id=x, product_id=x, cantidad_asignada=5, cantidad_entregada=0, cantidad_rechazada=0,
                cantidad_faltante=0, nc_id=None, producto="GASEOSA", sku="1")
    r = [MagicMock(), MagicMock(), MagicMock()]
    r[0].scalar_one_or_none.return_value = trip
    r[1].mappings.return_value = [parada]
    r[2].mappings.return_value = [item]
    db = MagicMock(execute=AsyncMock(side_effect=r))
    out = TripResponse.model_validate(await service.get_mi_viaje_hoy(db, str(x), str(x), trip.fecha))
    assert [(p.cliente, p.factura, [i.producto for i in p.items]) for p in out.stops] == [("DESPENSA UNO", "001-001-0000001", ["GASEOSA"])]
