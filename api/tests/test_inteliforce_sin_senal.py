"""Trabajo sin señal del vendedor (01-26, 01-27): lo que baja el celular y lo que manda tiene que dar lo mismo que el servidor."""
import json
import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest

from api.src.actividades.service import auditar
from api.src.distribuidora.pricing_policy import _precio_lista, escala_de_precios
from api.src.inteliforce.service import visita_uuid
from api.src.sales_orders.models import SalesOrder

PRECIOS = {"pl1": Decimal("10500"), "pl3": Decimal("9900"), "pl4": Decimal("9800"), "pl6": Decimal("9700"), "pl7": Decimal("9650.4")}
TRAMOS = {"pl1": [(6, Decimal("10200")), (12, Decimal("10000.3"))], "pl4": [(24, Decimal("9500"))]}


@pytest.mark.parametrize("precios", [PRECIOS, {}, {"pl1": Decimal("0")}])
@pytest.mark.parametrize("policy", [0, 1, 2, 3, 5, 6, 8, 10])
def test_la_escala_del_celular_da_el_precio_del_servidor(policy, precios):
    tramos = TRAMOS if precios else {}
    escala = escala_de_precios(policy, precios, tramos, Decimal("8000.5"), Decimal("11000"))
    for cantidad in range(1, 40):
        en_celular = next((p for desde, p in reversed(escala) if cantidad >= desde), None)
        assert en_celular == _precio_lista(policy, cantidad, precios, tramos, Decimal("8000.5"), Decimal("11000"))


def test_visita_sin_senal_siempre_es_la_misma():
    rep, otro = SimpleNamespace(id=uuid.uuid4()), SimpleNamespace(id=uuid.uuid4())
    real = uuid.uuid4()
    assert visita_uuid(rep, str(real)) == real
    assert visita_uuid(rep, "vis_1") == visita_uuid(rep, "vis_1") != visita_uuid(otro, "vis_1")


def test_el_detalle_de_un_pedido_retenido_se_puede_guardar():
    o = SalesOrder(retencion_detalle=[{"valor": Decimal("1500"), "producto": uuid.uuid4()}])
    assert json.loads(json.dumps(o.retencion_detalle))[0]["valor"] == 1500


def _linea(descuento, actividad):
    return {"product_id": "p", "cantidad": 3, "descuento_unitario": Decimal(descuento), "actividad_id": actividad}


def test_actividad_elegida_sin_descuento_no_va_a_aprobacion():
    assert auditar([_linea(0, "a")], [_linea(0, None)], {"a": Decimal(0)}) == []


@pytest.mark.parametrize("celular,servidor", [(500, 0), (0, 500), (500, 400)])
def test_descuento_distinto_si_va_a_aprobacion(celular, servidor):
    assert auditar([_linea(celular, "a")], [_linea(servidor, "a")], {"a": Decimal(10**6)})


@pytest.mark.parametrize("lat, espera", [(None, "Llegada sin GPS"), (-22.12, None)])
def test_llegada_sin_gps_queda_anotada_y_no_en_cero(monkeypatch, lat, espera):
    import asyncio
    from unittest.mock import AsyncMock, MagicMock

    from api.src.inteliforce import service
    monkeypatch.setattr(service, "_get_customer_coords", AsyncMock(return_value=(-22.12, -56.5)))
    monkeypatch.setattr(service, "_get_poi_range", AsyncMock(return_value=150.0))
    db = MagicMock(commit=AsyncMock(), refresh=AsyncMock())
    rep = SimpleNamespace(id=uuid.uuid4(), rol="vendedor")
    r = asyncio.run(service.checkin(db, str(uuid.uuid4()), rep, str(uuid.uuid4()), lat, lat and -56.5, None))
    visita = db.add.call_args[0][0]
    assert r["ok"] and visita.checkin_lat == lat and visita.notas == espera


def test_minutos_trabajados_descuenta_almuerzo_y_para_en_la_salida():
    from datetime import datetime, timezone
    from api.src.inteliforce.service import minutos_trabajados

    h = lambda hora, minuto=0: datetime(2026, 12, 23, hora, minuto, tzinfo=timezone.utc)
    dia = [(h(10), "entrada"), (h(15), "almuerzo_inicio"), (h(16), "almuerzo_fin"), (h(20, 30), "salida")]
    assert minutos_trabajados(dia, h(23)) == 9 * 60 + 30
    assert minutos_trabajados(dia[:2], h(15, 40)) == 5 * 60
    assert minutos_trabajados(dia[:1], h(10, 18)) == 18
    assert minutos_trabajados([], h(23)) == 0


def test_ordenar_visitas_una_sola_vez_por_cliente():
    from api.src.inteliforce import service

    # «b» está en dos rutas del mismo día; «c» solo se visita el martes.
    filas = [{"customer_id": c, "dias": d} for c, d in (("a", [1]), ("b", [1, 3]), ("c", [2]), ("b", [1]), ("d", [1]))]
    assert service.ordenar_visitas(filas, 1) == {"a": 1, "b": 2, "d": 3}
    assert service.ordenar_visitas(filas, 3) == {"b": 1}
    assert service.ordenar_visitas(filas, 0) == {}


def test_actividades_usadas_van_por_nombre_y_solo_las_vigentes():
    from api.src.actividades.service import emparejar_usadas

    # Cada mes se cargan de nuevo con otro número; «VIEJA» ya no está vigente y «B» está cargada dos veces.
    acts = [{"id": "1", "nombre": "PETROBRAS COCA 8%"}, {"id": "2", "nombre": "B"}, {"id": "3", "nombre": "b "}]
    filas = [("c1", "B"), ("c1", "Petrobras  coca 8%"), ("c1", "VIEJA"), ("c2", "VIEJA"), ("c1", "B ")]
    assert emparejar_usadas(filas, acts) == {"c1": ["2", "3", "1"]}
