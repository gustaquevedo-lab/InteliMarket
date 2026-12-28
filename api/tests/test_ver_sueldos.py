"""Ver sueldos con sueldok:view (gerencia comercial) sin poder pagar ni entrar a SueldOK como dueño."""
import uuid
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from api.src.sueldok import router


@pytest.mark.asyncio
@pytest.mark.parametrize("rol, estricto, permiso, ve, opera", [
    ("admin", False, False, True, True),
    ("gerente_comercial", True, True, True, False),
    ("vendedor", True, False, False, False),
    ("gerente_comercial", False, True, False, False),  # sin control estricto (Supermercado) nada cambia
])
async def test_ver_y_operar(monkeypatch, rol, estricto, permiso, ve, opera):
    monkeypatch.setattr(router.permisos, "regla_empresa", AsyncMock(return_value=estricto))
    monkeypatch.setattr(router.permisos, "tiene_permiso", AsyncMock(return_value=permiso))
    user = {"rol": rol, "company_id": uuid.uuid4()}
    if ve:
        await router._exigir_ver_sueldos(user, None)
    else:
        with pytest.raises(HTTPException):
            await router._exigir_ver_sueldos(user, None)
    if opera:
        router._exigir_rol_sueldos(user)
    else:
        with pytest.raises(HTTPException):
            router._exigir_rol_sueldos(user)
