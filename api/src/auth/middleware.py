"""Auth middleware"""

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional

from api.src.db import get_db
from api.src.auth.jwt import get_current_user_from_token

from sqlalchemy import select
from api.src.auth.models import User

security = HTTPBearer(auto_error=False)


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> dict:
    token_str = None
    if credentials and credentials.credentials:
        token_str = credentials.credentials
    elif request and (request.query_params.get("token") or request.query_params.get("auth_token")):
        token_str = request.query_params.get("token") or request.query_params.get("auth_token")

    if not token_str:
        raise HTTPException(status_code=401, detail="No se proporcionó token de autenticación")

    try:
        user = get_current_user_from_token(token_str)
        if "sub" in user and "id" not in user:
            user["id"] = user["sub"]
        cid = user.get("company_id")
        if not cid or cid == "00000000-0000-0000-0000-000000000001":
            user["company_id"] = "00000000-0000-0000-0000-000000000010"
        if "tenant_id" not in user or not user["tenant_id"]:
            user["tenant_id"] = "00000000-0000-0000-0000-000000000001"

        # ── VALIDACIÓN DE USUARIO ACTIVO Y REGISTRO DE SESIÓN EN DB ─────────
        user_id = user.get("id")
        if user_id:
            import uuid
            from sqlalchemy import text
            uid = uuid.UUID(str(user_id)) if isinstance(user_id, str) else user_id
            db_res = await db.execute(select(User.activo, User.nombre, User.email).where(User.id == uid))
            db_user_row = db_res.first()
            if db_user_row:
                if not db_user_row[0]:
                    raise HTTPException(status_code=403, detail="Usuario desactivado")
                if db_user_row[1]:
                    user["nombre"] = db_user_row[1]
                if db_user_row[2]:
                    user["email"] = db_user_row[2]
                u_name = db_user_row[1] or user.get("nombre") or db_user_row[2] or user.get("email") or "Usuario"
                try:
                    await db.execute(
                        text("SELECT set_config('app.current_user_name', :u, false), set_config('app.current_user_id', :uid, false)"),
                        {"u": str(u_name), "uid": str(uid)},
                    )
                except Exception:
                    await db.rollback()

        return user

    except ValueError as e:
        raise HTTPException(status_code=401, detail=str(e))


async def require_auth(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await get_current_user(request, credentials, db)