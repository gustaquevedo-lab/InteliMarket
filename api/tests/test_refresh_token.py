"""La renovación de sesión fallaba siempre: usaba un campo que no existe."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.src.auth import router as auth_router
from api.src.auth.jwt import create_refresh_token, decode_token
from api.src.tenants.models import UserTenant


@pytest.mark.asyncio
async def test_refresh_devuelve_sesion_nueva(monkeypatch):
    uid, tid = uuid.uuid4(), uuid.uuid4()
    user = SimpleNamespace(id=uid, activo=True, email="c@x.test", nombre="C", rol="cajero", is_superadmin=False)
    res_user, res_roles = MagicMock(), MagicMock()
    res_user.scalar_one_or_none.return_value = user
    res_roles.all.return_value = []
    db = MagicMock(execute=AsyncMock(side_effect=[res_user, res_roles]))
    monkeypatch.setattr(auth_router, "get_user_tenants", AsyncMock(return_value=[UserTenant(user_id=uid, tenant_id=tid)]))
    monkeypatch.setattr(auth_router, "get_tenant_by_id", AsyncMock(return_value=SimpleNamespace(id=tid, slug="s")))

    out = await auth_router.refresh_token_endpoint({"refresh_token": create_refresh_token({"sub": str(uid)})}, db)

    assert decode_token(out.access_token)["tenant_id"] == str(tid)
