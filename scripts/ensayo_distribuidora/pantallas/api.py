"""Sistema completo sobre la COPIA, para usar las pantallas de verdad. No toca la base en uso: corta toda conexion que no sea 127.0.0.1:5455 (y :8098, el SIFEN simulado de condiciones_pedido.py).
Se corre desde la raiz del codigo a probar:  ENSAYO_DB=pantallas python ../pantallas_api.py     (127.0.0.1:8099)"""
import os, socket, sys
BASE = os.getenv("ENSAYO_DB", "pantallas")
os.environ.update(DATABASE_URL=f"postgresql+asyncpg://intelimarket@127.0.0.1:5455/{BASE}", JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40,
                  APP_ENV="development", APP_DEBUG="false", REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", SUELDOK_API_KEY="", EVOLUTION_API_URL="http://127.0.0.1:1")
_c, _g = socket.socket.connect, socket.getaddrinfo
def con(self, a):
    if isinstance(a, tuple) and a[:2] not in (("127.0.0.1", 5455), ("127.0.0.1", 8098)): raise OSError(f"ensayo: red bloqueada {a}")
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
from api.src.rbac.service import texto_de_rol
assert os.environ["DATABASE_URL"].endswith(f"5455/{BASE}")

@app.get("/api/ensayo/entrar")
async def entrar(rol: str = "admin"):
    """Entra como el primer usuario activo de ese rol, sin clave. Solo existe en este programa de ensayo.
    rol=rbac:Compras entra con ese rol de permisos: en la copia se lo da a uno de los usuarios de prueba, que casi todos son Vendedor."""
    async with S() as db:
        if rol.startswith("rbac:"):
            r = (await db.execute(text("SELECT id FROM rbac_roles WHERE name=:n"), {"n": rol[5:]})).first()
            if not r: raise HTTPException(404, f"no existe el rol {rol[5:]}")
            rol = texto_de_rol(rol[5:]); await db.execute(text("SELECT pg_advisory_xact_lock(1110)"))   # dos roles a la vez no toman al mismo usuario
            if not (await db.execute(text("SELECT 1 FROM users WHERE rol=:r"), {"r": rol})).first():
                i = (await db.execute(text("UPDATE users SET rol=:r WHERE id=(SELECT id FROM users WHERE rol='vendedor' AND activo AND EXISTS (SELECT 1 FROM rbac_user_roles x WHERE x.user_id=users.id) ORDER BY id DESC LIMIT 1) RETURNING id"), {"r": rol})).scalar_one()
                await db.execute(text("UPDATE rbac_user_roles SET role_id=:r WHERE user_id=:i"), {"r": r[0], "i": i})
        u = (await db.execute(text("SELECT u.id,u.email,u.nombre,u.rol,u.is_superadmin,t.id,t.slug FROM users u LEFT JOIN user_tenants ut ON ut.user_id=u.id LEFT JOIN tenants t ON t.id=ut.tenant_id WHERE u.rol=:r AND u.activo ORDER BY (t.id IS NULL),u.id LIMIT 1"), {"r": rol})).first()
        if not u: raise HTTPException(404, f"no hay usuario activo con rol {rol}")
        await db.execute(text("UPDATE users SET current_session_id='ensayo', must_change_password=false WHERE id=:i"), {"i": u[0]}); await db.commit()
    return dict(access_token=create_access_token(dict(sub=str(u[0]), sid="ensayo", user_email=u[1], user_nombre=u[2], rol=u[3], is_superadmin=bool(u[4]), tenant_id=str(u[5]) if u[5] else None, tenant_slug=u[6])),
                refresh_token=create_refresh_token({"sub": str(u[0])}))

@app.get("/api/ensayo/red")
async def red():
    """Comprueba que desde aca no se puede salir a ninguna parte (se espera el error del corte)."""
    import httpx
    try: httpx_r = str((await httpx.AsyncClient(timeout=4).get("http://100.72.38.119:8085/")).status_code)
    except Exception as e: httpx_r = f"cortada: {e}"
    return {"red": httpx_r}

@app.get("/api/ensayo/vendedor")
async def vendedor(codigo: str):
    """Sesion de celular de ese vendedor, sin PIN."""
    async with S() as db:
        r = (await db.execute(text("SELECT id,user_id,company_id,rol,nombre FROM sales_reps WHERE funcionario_codigo=:c AND activo"), {"c": codigo})).first()
    if not r: raise HTTPException(404, f"no hay vendedor {codigo}")
    u, c = str(r[1] or r[0]), str(r[2])
    return dict(access_token=create_access_token(dict(sub=u, id=u, company_id=c, tenant_id=c, rol=r[3], sales_rep_id=str(r[0]))), sales_rep_id=str(r[0]), nombre=r[4], rol=r[3], company_id=c)

@app.get("/api/ensayo/pin")
async def poner_pin(codigo: str, pin: str):
    """PIN de prueba para entrar por la pantalla de la app. Solo existe en la copia. Devuelve con que documento entrar."""
    import bcrypt
    async with S() as db:
        r = (await db.execute(text("UPDATE sales_reps SET pin_hash=:h, cedula='9900'||funcionario_codigo WHERE funcionario_codigo=:c AND activo RETURNING cedula,company_id::text"),
                              dict(c=codigo, h=bcrypt.hashpw(pin.encode(), bcrypt.gensalt()).decode()))).first()
        await db.commit()
    if not r: raise HTTPException(404, f"no hay vendedor {codigo}")
    return dict(cedula=r[0], company_id=r[1])

@app.get("/api/ensayo/ruta-hoy")
async def ruta_hoy(codigo: str):
    """Hace que todas las rutas de ese vendedor valgan hoy, para probar cualquier dia. Devuelve los clientes con GPS."""
    async with S() as db:
        rutas = "(SELECT sr.id FROM sales_routes sr JOIN sales_reps r ON r.user_id=sr.user_id WHERE r.funcionario_codigo=:c AND sr.estado='activo')"
        await db.execute(text(f"UPDATE sales_routes SET dias_semana=NULL WHERE id IN {rutas}"), dict(c=codigo))
        await db.execute(text(f"UPDATE route_customers SET dia_semana=NULL WHERE route_id IN {rutas}"), dict(c=codigo))
        await db.commit()
        cs = await db.execute(text(f"SELECT DISTINCT c.id::text,c.razon_social,c.latitud::float,c.longitud::float FROM route_customers rc JOIN customers c ON c.id=rc.customer_id WHERE rc.route_id IN {rutas}"), dict(c=codigo))
        cs = [dict(r._mapping) for r in cs]
    return dict(total=len(cs), con_gps=[c for c in cs if c["latitud"]])

@app.get("/api/ensayo/campo")
async def campo(codigo: str):
    """Lo ultimo que llego del celular de ese vendedor: pedidos, visitas y marcaciones."""
    async with S() as db:
        q = lambda s: db.execute(text(s), dict(c=codigo))
        filas = lambda r: [{k: str(v) for k, v in x._mapping.items()} for x in r]
        return dict(
            pedidos=filas(await q("SELECT numero,estado,total::int,iva_10::int,iva_5::int,created_at FROM sales_orders WHERE vendedor_codigo=:c AND origen='inteliforce' ORDER BY created_at DESC LIMIT 3")),
            visitas=filas(await q("SELECT v.estado,v.notas,v.checkin_at,v.checkout_at FROM inteliforce_visits v JOIN sales_reps r ON r.id=v.sales_rep_id WHERE r.funcionario_codigo=:c ORDER BY v.created_at DESC LIMIT 2")),
            marcaciones=filas(await q("SELECT s.payload->>'tipo' tipo,s.recorded_at FROM inteliforce_sync_records s JOIN sales_reps r ON r.id::text=s.employee_convex_id WHERE r.funcionario_codigo=:c AND s.record_type='attendance' ORDER BY s.recorded_at DESC LIMIT 3")))

@app.get("/api/ensayo/pedidos")
async def pedidos(prefijo: str):
    """Lo que quedo guardado de los pedidos de celular cuyo codigo empieza asi, y las visitas cuya nota termina igual."""
    async with S() as db:
        q = lambda s, **k: db.execute(text(s), k)
        ps = [dict(r._mapping) for r in await q("SELECT client_op_id,numero,estado,retencion_motivo,retencion_detalle::text detalle,total::int total,iva_10::int iva_10,iva_5::int iva_5,descuento_total::int descuento FROM sales_orders WHERE client_op_id LIKE :p||'%'", p=prefijo)]
        vs = [dict(r._mapping) for r in await q("SELECT estado,notas,checkin_at::text,checkout_at::text FROM inteliforce_visits WHERE notas LIKE '%'||:p", p=prefijo)]
    return dict(pedidos=ps, visitas=vs, estados={e: sum(p["estado"] == e for p in ps) for e in {p["estado"] for p in ps}})
uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("ENSAYO_PUERTO", "8099")), log_level="warning", loop="asyncio")  # uvloop no pasa por socket.connect y se saltea el corte de red
