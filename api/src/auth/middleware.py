"""Auth middleware"""

import uuid
from typing import Optional

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.auth.jwt import get_current_user_from_token
from api.src.auth.models import User
from api.src.db import get_db

security = HTTPBearer(auto_error=False)


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> dict:
    token_str = None
    if credentials and credentials.credentials:
        token_str = credentials.credentials

    if not token_str:
        raise HTTPException(status_code=401, detail="No se proporcionó token de autenticación")

    try:
        user = get_current_user_from_token(token_str)
        if "sub" in user and "id" not in user:
            user["id"] = user["sub"]
        if "company_id" not in user:
            user["company_id"] = "00000000-0000-0000-0000-000000000010"
        if "tenant_id" not in user or not user["tenant_id"]:
            user["tenant_id"] = "00000000-0000-0000-0000-000000000001"

        # Validación de usuario activo, sesión única y rol vigente en BD
        user_id = user.get("id")
        if user_id:
            try:
                uid = uuid.UUID(str(user_id)) if isinstance(user_id, str) else user_id
            except ValueError:
                raise HTTPException(status_code=401, detail="Token inválido")
            db_res = await db.execute(
                select(User.activo, User.current_session_id, User.rol, User.is_superadmin).where(User.id == uid)
            )
            db_user_row = db_res.first()
            # solo el ingreso de un usuario lleva `sid`: choferes y vendedores sin usuario entran con el suyo
            if not db_user_row and user.get("sid"):
                raise HTTPException(status_code=401, detail="El usuario ya no existe")
            if db_user_row:
                activo, current_sid, rol, is_superadmin = db_user_row
                if not activo:
                    raise HTTPException(status_code=403, detail="Usuario desactivado")
                token_sid = user.get("sid")
                if token_sid and current_sid and token_sid != current_sid:
                    raise HTTPException(status_code=401, detail="Sesión reemplazada por otro inicio de sesión")
                user["rol"] = rol
                user["is_superadmin"] = bool(is_superadmin or rol == "super_admin")
                from api.src.historial.service import firmar  # aca para no importar en circulo
                from api.src.sales_orders.permisos import exigir_modulo

                await exigir_modulo(db, user, request.method, request.url.path)
                await firmar(db, user, request.method)

        return user

    except ValueError as e:
        raise HTTPException(status_code=401, detail=str(e))


async def require_auth(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await get_current_user(request, credentials, db)
