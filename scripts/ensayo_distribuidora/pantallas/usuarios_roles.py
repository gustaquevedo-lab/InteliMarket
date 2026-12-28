"""11-11: alta y cambio de rol por la API de la copia, y que puede hacer cada rol segun los niveles del legacy.
   Antes: levantar.sh.   python3 usuarios_roles.py"""
import json, os, secrets, urllib.error, urllib.request
B, CID, N = os.environ.get("B", "http://127.0.0.1:8099"), "00000000-0000-0000-0000-000000000010", "00000000-0000-0000-0000-0000000000ff"
mal = n = 0
def pedir(m, ruta, tok=None, body=None):
    r = urllib.request.Request(B + ruta, method=m, data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + tok} if tok else {})})
    try:
        with urllib.request.urlopen(r, timeout=60) as x: return x.status, json.loads(x.read() or b"null")
    except urllib.error.HTTPError as e:
        t = e.read()
        try: return e.code, json.loads(t)
        except ValueError: return e.code, t[:200]
def ver(que, ok, det=""):
    global mal, n; n += 1
    if not ok: mal += 1; print("MAL ", que, det)
adm = pedir("GET", "/api/ensayo/entrar?rol=admin")[1]["access_token"]
roles = {r["name"]: r["id"] for r in pedir("GET", "/api/v1/rbac/roles", adm)[1]}
TEXTO = {"Administrador": "admin", "Caja y Tesorería": "tesoreria", "Compras": "compras", "Contabilidad": "contador", "Créditos": "creditos", "Depósito": "deposito",
         "Facturación": "facturacion", "Gerente Comercial": "gerente_comercial", "Supervisor": "supervisor", "Vendedor": "vendedor"}
def ficha(i): return next(u for u in pedir("GET", "/api/v1/auth/users", adm)[1] if u["id"] == i)
def alta(rol, **k):
    clave = secrets.token_urlsafe(12); mail = f"ensayo.{secrets.token_hex(4)}@example.com"
    c, u = pedir("POST", "/api/v1/auth/users", adm, dict(email=mail, nombre="Ensayo " + rol, rol=rol, role_id=roles[rol], password=clave, **k))
    ver(f"alta {rol}", c == 201, (c, u)); c, s = pedir("POST", "/api/v1/auth/login", body=dict(email=mail, password=clave)); ver(f"entra {rol}", c == 200, (c, s))
    return u["id"], (s or {}).get("access_token")
# accion del legacy: (nivel que pedia, metodo, ruta, cuerpo, roles que la tienen aca). Con datos invalidos: 403 = no puede; otra respuesta = paso el control.
ACC = {"cambiar precios (5)": ("POST", "/api/v1/price-lists", {}, {"Administrador", "Compras", "Gerente Comercial"}),
       "crear usuarios (5)": ("POST", "/api/v1/auth/users", {"email": "x@example.com", "nombre": "Prueba", "rol": "vendedor", "role_id": N}, {"Administrador"}),
       "cambiar numeracion o empresa (5)": ("PATCH", f"/api/v1/companies/{CID}", {"config": 1}, {"Administrador"}),
       "asientos (5)": ("POST", "/api/v1/integrated-finance/accounting/entries", {}, {"Administrador", "Contabilidad"}),
       "periodos (5)": ("POST", "/api/v1/integrated-finance/accounting/periods", {}, {"Administrador", "Contabilidad"}),
       "cta. cte. de funcionarios (4)": ("GET", "/api/v1/employee-accounts/balances", None, {"Administrador", "Caja y Tesorería", "Contabilidad", "Gerente Comercial", "Supervisor"}),
       "mirar bancos (oficina)": ("GET", "/api/v1/financial/banks", None, set(TEXTO) - {"Vendedor", "Depósito"}),
       "ver usuarios (5)": ("GET", "/api/v1/auth/users", None, {"Administrador"})}
tok = {}
for r, t in TEXTO.items():
    i, tok[r] = alta(r); f = ficha(i); ver(f"{r}: texto y rol", (f["rol"], f["role_names"]) == (t, [r]), f)
    if not tok[r]: continue
    for a, (m, ruta, body, pueden) in ACC.items():
        c, x = pedir(m, ruta, tok[r], body); ver(f"{r}: {a}", (c != 403) == (r in pueden), (c, str(x)[:160]))
# cambio de rol: por la pantalla de usuarios (con id), por la de roles (solo el nombre) y edicion que no toca el rol
i, t = alta("Vendedor"); ver("vendedor no mira bancos", pedir("GET", "/api/v1/financial/banks", t)[0] == 403)
c, u = pedir("PATCH", f"/api/v1/auth/users/{i}", adm, dict(nombre="Ensayo", rol="Contabilidad", role_id=roles["Contabilidad"])); ver("pasa a Contabilidad", (c, u.get("rol"), u.get("role_names")) == (200, "contador", ["Contabilidad"]), u)
ver("y mira bancos sin volver a entrar", pedir("GET", "/api/v1/financial/banks", t)[0] == 200)
c, u = pedir("PATCH", f"/api/v1/auth/users/{i}", adm, dict(telefono="0981000000", rol="contador")); ver("cambiar el telefono no toca el rol", (c, u.get("rol"), u.get("role_names")) == (200, "contador", ["Contabilidad"]), u)
c, u = pedir("PATCH", f"/api/v1/auth/users/{i}", adm, dict(rol="supervisor")); ver("por nombre pasa a Supervisor", (c, u.get("rol"), u.get("role_names")) == (200, "supervisor", ["Supervisor"]), u)
ver("suma Vendedor", pedir("POST", f"/api/v1/rbac/users/{i}/roles", adm, dict(role_id=roles["Vendedor"]))[0] == 200); ver("sigue supervisor", ficha(i)["rol"] == "supervisor", ficha(i)["rol"])
ver("saca Supervisor", pedir("DELETE", f"/api/v1/rbac/users/{i}/roles/{roles['Supervisor']}", adm)[0] == 200); ver("queda vendedor", ficha(i)["rol"] == "vendedor", ficha(i)["rol"])
ver("rol inexistente se rechaza", pedir("PATCH", f"/api/v1/auth/users/{i}", adm, dict(role_id=N))[0] == 400)
ver("un supervisor no cambia roles", pedir("PATCH", f"/api/v1/auth/users/{i}", tok["Supervisor"], dict(role_id=roles["Administrador"]))[0] == 403)
print(f"{n - mal} de {n} bien"); raise SystemExit(bool(mal))
