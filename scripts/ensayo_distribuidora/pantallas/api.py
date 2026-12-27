"""Sistema completo sobre la COPIA, para usar las pantallas de verdad. No toca la base en uso: corta toda conexion que no sea 127.0.0.1:5455.
Se corre desde la raiz del codigo a probar:  ENSAYO_DB=pantallas python ../pantallas_api.py     (127.0.0.1:8099)"""
import os, socket, sys
BASE = os.getenv("ENSAYO_DB", "pantallas")
os.environ.update(DATABASE_URL=f"postgresql+asyncpg://intelimarket@127.0.0.1:5455/{BASE}", JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40,
                  APP_ENV="development", APP_DEBUG="false", REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", SUELDOK_API_KEY="")
_c, _g = socket.socket.connect, socket.getaddrinfo
def con(self, a):
    if isinstance(a, tuple) and a[:2] != ("127.0.0.1", 5455): raise OSError(f"ensayo: red bloqueada {a}")
    return _c(self, a)
def gai(h, *a, **k):
    if h not in ("127.0.0.1", None): raise OSError(f"ensayo: red bloqueada {h}")
    return _g(h, *a, **k)
socket.socket.connect, socket.getaddrinfo = con, gai
sys.path.insert(0, ".")
import uvicorn
from fastapi import HTTPException
from sqlalchemy import text
from api.src.auth.jwt import create_access_token, create_refresh_token
from api.src.db import async_session_factory as S
from api.src.main import app
assert os.environ["DATABASE_URL"].endswith(f"5455/{BASE}")

@app.get("/api/ensayo/entrar")
async def entrar(rol: str = "admin"):
    """Entra como el primer usuario activo de ese rol, sin clave. Solo existe en este programa de ensayo."""
    async with S() as db:
        u = (await db.execute(text("SELECT u.id,u.email,u.nombre,u.rol,u.is_superadmin,t.id,t.slug FROM users u LEFT JOIN user_tenants ut ON ut.user_id=u.id LEFT JOIN tenants t ON t.id=ut.tenant_id WHERE u.rol=:r AND u.activo ORDER BY (t.id IS NULL),u.id LIMIT 1"), {"r": rol})).first()
        if not u: raise HTTPException(404, f"no hay usuario activo con rol {rol}")
        await db.execute(text("UPDATE users SET current_session_id='ensayo', must_change_password=false WHERE id=:i"), {"i": u[0]}); await db.commit()
    return dict(access_token=create_access_token(dict(sub=str(u[0]), sid="ensayo", user_email=u[1], user_nombre=u[2], rol=u[3], is_superadmin=bool(u[4]), tenant_id=str(u[5]) if u[5] else None, tenant_slug=u[6])),
                refresh_token=create_refresh_token({"sub": str(u[0])}))
uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("ENSAYO_PUERTO", "8099")), log_level="warning")
