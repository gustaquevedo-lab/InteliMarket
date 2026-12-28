"""Rutas (01-20): la ubicación que usan las rutas es la que escribe la ficha y la app, y se valida."""
import pytest
from pydantic import ValidationError

from api.src.customers.models import Customer
from api.src.customers.schemas import CustomerUpdate


def test_el_cliente_tiene_la_ubicacion_que_usan_las_rutas():
    assert {"latitud", "longitud"} <= set(Customer.__table__.columns.keys())


def test_ubicacion_fuera_de_rango_se_rechaza():
    assert CustomerUpdate(latitud=-22.547012, longitud=-55.733215).latitud == -22.547012
    with pytest.raises(ValidationError):
        CustomerUpdate(latitud=-122.5)
