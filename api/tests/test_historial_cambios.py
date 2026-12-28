"""11-14: el rastro de cambios se firma solo al escribir, en empresas con control estricto, y se repite tras cada confirmación."""
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.src.historial import service
from api.src.rbac import service as rbac
from api.src.sales_orders import permisos

USER = {"id": str(uuid.uuid4()), "tenant_id": str(uuid.uuid4()), "company_id": str(uuid.uuid4()), "is_superadmin": True}


@pytest.mark.asyncio
@pytest.mark.parametrize("metodo,estricto,firma", [("PATCH", True, True), ("GET", True, False), ("PATCH", False, False)])
async def test_firma_solo_al_escribir_con_control_estricto(monkeypatch, metodo, estricto, firma):
    monkeypatch.setattr(permisos, "regla_empresa", AsyncMock(return_value=estricto))
    db = SimpleNamespace(info={}, execute=AsyncMock())
    await service.firmar(db, USER, metodo)
    assert (db.info.get("firma") == {"u": USER["id"], "e": USER["company_id"]}) is firma


def test_cada_transaccion_nueva_lleva_la_firma():
    conexion = MagicMock()
    service._firmar_transaccion(SimpleNamespace(info={}), None, conexion)
    assert not conexion.execute.called
    service._firmar_transaccion(SimpleNamespace(info={"firma": {"u": "a", "e": "b"}}), None, conexion)
    assert conexion.execute.call_args.args[1] == {"u": "a", "e": "b"}


@pytest.mark.asyncio
async def test_guardar_permisos_toca_solo_la_diferencia():
    a, b, c = (uuid.uuid4() for _ in range(3))
    res = MagicMock()
    res.scalars.return_value.all.return_value = [a, b]
    nuevos = []
    db = SimpleNamespace(execute=AsyncMock(return_value=res), add_all=lambda x: nuevos.extend(x), commit=AsyncMock())
    await rbac.set_role_permissions(db, uuid.uuid4(), [b, c, c], uuid.uuid4())
    assert [n.permission_id for n in nuevos] == [c] and db.execute.await_count == 2
