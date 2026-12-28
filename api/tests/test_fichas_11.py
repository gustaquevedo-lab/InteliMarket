"""11-01 y 11-05: quién puede cambiar crédito y lista, y qué se guarda con la lista elegida."""
import asyncio
import uuid

import pytest
from fastapi import HTTPException

from api.src.customers import router, service

USUARIO = {"id": str(uuid.uuid4()), "tenant_id": str(uuid.uuid4())}


@pytest.mark.parametrize("campos, tiene, pasa", [
    ({"observacion", "barrio"}, set(), True),
    ({"precio_politica"}, {"customers:credit_limit"}, False),
    ({"precio_politica"}, {"price_lists:write"}, True),
    ({"credito_preventa_habilitado"}, {"price_lists:write"}, False),
    ({"credito_limite", "price_list_id"}, {"customers:credit_limit", "price_lists:write"}, True),
])
def test_credito_y_lista_piden_permiso(monkeypatch, campos, tiene, pasa):
    async def permiso(db, uid, tid, p):
        return p in tiene
    monkeypatch.setattr(router.rbac_service, "check_permission", permiso)
    if pasa:
        asyncio.run(router._exigir_permisos(None, USUARIO, campos))
    else:
        with pytest.raises(HTTPException) as e:
            asyncio.run(router._exigir_permisos(None, USUARIO, campos))
        assert e.value.status_code == 403


class _Db:
    def __init__(self):
        self.pedidas = []

    async def execute(self, sql, params):
        self.pedidas.append(params["n"])
        return type("R", (), {"scalar": lambda s: "id de " + params["n"]})()


def test_la_lista_guarda_su_precio_base():
    db = _Db()
    for politica, base in ((0, "Precio 1"), (2, "Precio 4"), (5, "Precio 6"), (8, "Precio 7")):
        datos = {"precio_politica": politica}
        asyncio.run(service._con_lista(db, "c", datos))
        assert datos["price_list_id"] == "id de " + base
    datos = {"precio_politica": 10}  # venta a costo: no tiene lista
    asyncio.run(service._con_lista(db, "c", datos))
    assert datos["price_list_id"] is None and len(db.pedidas) == 4
    with pytest.raises(ValueError):
        asyncio.run(service._con_lista(db, "c", {"precio_politica": 77}))


def test_padron_solo_cambia_lo_enviado_y_no_borra_nombre_ni_estado():
    import pytest
    from pydantic import ValidationError
    from api.src.employee_accounts.schemas import EmployeeUpdate
    from api.src.employee_accounts.service import _limpios

    assert _limpios(EmployeeUpdate(cargo=" chofer ", telefono="  ").model_dump(exclude_unset=True)) == {"cargo": "chofer", "telefono": None}
    for campo in ("nombre", "activo"):
        with pytest.raises(ValidationError):
            EmployeeUpdate(**{campo: None})
