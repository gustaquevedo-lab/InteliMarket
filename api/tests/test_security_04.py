"""Security tests for task 0.4 (rules 11-09, 11-10, 11-16, 02-12, 04-11)."""
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from api.src.auth import middleware as auth_mw
from api.src.auth import router as auth_router
from api.src.rbac.deps import require_permission

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_request(query: str = "") -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/auth/me",
        "query_string": query.encode("utf-8"),
        "headers": [],
    }
    return Request(scope)


def _mock_db_user_row(activo=True, current_session_id="sid-1", rol="vendedor", is_superadmin=False):
    row = MagicMock()
    row.__iter__ = lambda self: iter((activo, current_session_id, rol, is_superadmin))
    res = MagicMock()
    res.first.return_value = (activo, current_session_id, rol, is_superadmin)
    db = MagicMock()
    db.execute = AsyncMock(return_value=res)
    return db


@pytest.mark.asyncio
async def test_url_query_token_rejected_with_401():
    req = _make_request("token=fake-jwt-token")
    db = _mock_db_user_row()
    with pytest.raises(HTTPException) as exc:
        await auth_mw.get_current_user(req, credentials=None, db=db)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_single_session_mismatch_rejected_with_401():
    req = _make_request()
    creds = MagicMock(credentials="valid-token")
    uid = str(uuid.uuid4())
    db = _mock_db_user_row(activo=True, current_session_id="new-sid", rol="vendedor", is_superadmin=False)
    with patch.object(
        auth_mw,
        "get_current_user_from_token",
        return_value={"sub": uid, "sid": "old-sid", "rol": "vendedor"},
    ):
        with pytest.raises(HTTPException) as exc:
            await auth_mw.get_current_user(req, credentials=creds, db=db)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_single_session_match_allowed():
    req = _make_request()
    creds = MagicMock(credentials="valid-token")
    uid = str(uuid.uuid4())
    db = _mock_db_user_row(activo=True, current_session_id="same-sid", rol="vendedor", is_superadmin=False)
    with patch.object(
        auth_mw,
        "get_current_user_from_token",
        return_value={"sub": uid, "sid": "same-sid", "rol": "admin", "is_superadmin": True},
    ):
        user = await auth_mw.get_current_user(req, credentials=creds, db=db)
    assert user["id"] == uid
    # Rol e is_superadmin se refrescan desde DB (no se confía en claim stale)
    assert user["rol"] == "vendedor"
    assert user["is_superadmin"] is False


@pytest.mark.asyncio
async def test_register_requires_superadmin():
    db = MagicMock()
    body = MagicMock()
    with pytest.raises(HTTPException) as exc:
        await auth_router.register(
            body=body,
            db=db,
            current_user={"id": str(uuid.uuid4()), "rol": "vendedor", "is_superadmin": False},
        )
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_vendedor_denied_by_require_permission():
    checker = require_permission("customers:credit_limit")
    vendedor = {
        "id": str(uuid.uuid4()),
        "tenant_id": str(uuid.uuid4()),
        "rol": "vendedor",
        "is_superadmin": False,
    }
    db = MagicMock()
    with patch("api.src.rbac.service.check_permission", new=AsyncMock(return_value=False)):
        with pytest.raises(HTTPException) as exc:
            await checker(user=vendedor, db=db)
    assert exc.value.status_code == 403


def test_no_hardcoded_secrets_in_frontend_or_sync_scripts():
    targets = [
        REPO_ROOT / "ui-web" / "src" / "pages" / "sueldok" / "SueldokPage.tsx",
        REPO_ROOT / "api" / "src" / "inteliforce" / "service.py",
        REPO_ROOT / "scripts" / "migracion_casa_gonzalito" / "sync_incremental.py",
        REPO_ROOT / "scripts" / "migracion_casa_gonzalito" / "comparar_valores.py",
    ]
    forbidden = ("ifk_santateresa", "ifk_m953H3e", "SyncGonzalito2026ro")
    for path in targets:
        text = path.read_text(encoding="utf-8")
        for secret in forbidden:
            assert secret not in text, f"Secreto expuesto en {path}: {secret}"


@pytest.mark.asyncio
async def test_renovar_sesion_vigente_y_rechazar_la_desplazada():
    from types import SimpleNamespace as NS

    from api.src.auth.jwt import create_refresh_token, decode_token

    u = NS(id=uuid.uuid4(), activo=True, email="a@example.com", nombre="A", rol="operador", is_superadmin=False, current_session_id="nueva")
    res = MagicMock()
    res.scalar_one_or_none.return_value = u
    db = MagicMock(execute=AsyncMock(return_value=res))
    empresa = AsyncMock(return_value=NS(id=uuid.uuid4(), slug="s"))
    with patch.object(auth_router, "get_user_tenants", AsyncMock(return_value=[NS(tenant_id=uuid.uuid4(), rol="operador")])), \
            patch.object(auth_router, "get_tenant_by_id", empresa):
        r = await auth_router.refresh_token_endpoint({"refresh_token": create_refresh_token({"sub": str(u.id), "sid": "nueva"})}, db)
        assert decode_token(r.access_token)["sid"] == decode_token(r.refresh_token)["sid"] == "nueva"
        with pytest.raises(HTTPException) as exc:
            await auth_router.refresh_token_endpoint({"refresh_token": create_refresh_token({"sub": str(u.id), "sid": "vieja"})}, db)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_usuario_borrado_no_sigue_con_su_ingreso_abierto():
    res = MagicMock()
    res.first.return_value = None
    db = MagicMock(execute=AsyncMock(return_value=res))
    uid = str(uuid.uuid4())
    for token, entra in (({"sub": uid, "sid": "s"}, False), ({"sub": uid, "driver_id": uid}, True)):
        with patch.object(auth_mw, "get_current_user_from_token", return_value=token):
            if entra:
                assert (await auth_mw.get_current_user(_make_request(), credentials=MagicMock(credentials="t"), db=db))["id"] == uid
            else:
                with pytest.raises(HTTPException) as exc:
                    await auth_mw.get_current_user(_make_request(), credentials=MagicMock(credentials="t"), db=db)
                assert exc.value.status_code == 401
