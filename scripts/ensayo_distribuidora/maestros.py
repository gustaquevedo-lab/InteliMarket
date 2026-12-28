"""11-03, 11-04 y 11-16 contra la API de la copia (127.0.0.1:8099): RUC repetido, borrado con movimientos, ingreso y sesiones. Escribe solo en la copia."""
import json, secrets, urllib.error, urllib.request
import psycopg
B, CID = "http://127.0.0.1:8099", "00000000-0000-0000-0000-000000000010"; mal = 0
db = psycopg.connect("host=127.0.0.1 port=5455 user=intelimarket dbname=pantallas", autocommit=True)
uno = lambda q, *a: db.execute(q, a).fetchone()


def pedir(m, ruta, cuerpo=None, tok=None):
    h = {"Content-Type": "application/json"} | ({"Authorization": f"Bearer {tok}"} if tok else {})
    try:
        with urllib.request.urlopen(urllib.request.Request(B + ruta, json.dumps(cuerpo).encode() if cuerpo is not None else None, h, method=m)) as r: t = r.read(); return r.status, json.loads(t) if t else None
    except urllib.error.HTTPError as e:
        t = e.read().decode(errors="replace")
        try: return e.code, json.loads(t)
        except ValueError: return e.code, t[:200]


def bien(q, ok, d=""):
    global mal; mal += not ok; print("OK   " if ok else "FALLA", q, d)


adm = pedir("GET", "/api/ensayo/entrar?rol=admin")[1]["access_token"]
print("== 11-03 altas")
rep = uno("SELECT ruc FROM customers WHERE company_id=%s AND activo AND ruc ~ '^[0-9]{6,}-[0-9]$' AND ruc NOT LIKE '4444%%' GROUP BY ruc HAVING count(*)>1 ORDER BY count(*) DESC LIMIT 1", CID)[0]
nuevos = []
for ruc in ("44444401-7", "44444401-7", rep):
    s, r = pedir("POST", "/api/v1/customers", dict(company_id=CID, razon_social="ENSAYO MAESTROS", ruc=ruc), adm)
    bien(f"alta con RUC {ruc}", s == 201, r.get("aviso") if s == 201 else r); nuevos += [r["id"]] if s == 201 else []
print("      clientes activos con RUC repetido en la copia:", *uno("SELECT count(*), coalesce(sum(n),0) FROM (SELECT count(*) n FROM customers WHERE company_id=%s AND activo AND ruc ~ '^[0-9]{5,}-[0-9]$' GROUP BY ruc HAVING count(*)>1) x", CID))
print("== 11-04 borrado")
borrar = lambda tipo, i: pedir("DELETE", f"/api/v1/{tipo}/{i}", tok=adm)
if nuevos:
    bien("cliente sin movimientos: se borra", borrar("customers", nuevos[0])[0] == 204 and not uno("SELECT 1 FROM customers WHERE id=%s", nuevos[0]))
CON = {"facturas y deuda": "EXISTS (SELECT 1 FROM sales WHERE customer_id=c.id) AND EXISTS (SELECT 1 FROM accounts_receivable a WHERE a.customer_id=c.id AND a.saldo_pendiente>0) AND EXISTS (SELECT 1 FROM credit_accounts k WHERE k.customer_id=c.id)",
       "cheques": "EXISTS (SELECT 1 FROM checks k WHERE k.customer_id=c.id)", "solo facturas": "EXISTS (SELECT 1 FROM sales WHERE customer_id=c.id) AND NOT EXISTS (SELECT 1 FROM accounts_receivable a WHERE a.customer_id=c.id)"}
cuenta = lambda i: uno("SELECT (SELECT count(*) FROM sales WHERE customer_id=%s),(SELECT count(*) FROM accounts_receivable WHERE customer_id=%s),(SELECT count(*) FROM checks WHERE customer_id=%s),(SELECT count(*) FROM credit_accounts WHERE customer_id=%s)", i, i, i, i)
for q, cond in CON.items():
    f = uno(f"SELECT c.id FROM customers c WHERE c.company_id=%s AND c.activo AND {cond} LIMIT 1", CID)
    if not f: print("      sin caso:", q); continue
    a = cuenta(f[0]); s, r = borrar("customers", f[0]); q2 = uno("SELECT activo FROM customers WHERE id=%s", f[0])
    bien(f"cliente con {q}: queda inactivo con todo lo suyo", s == 204 and q2 == (False,) and cuenta(f[0]) == a, (s, r, a))
for tipo, sql, tabla in (("products", "SELECT p.id FROM products p WHERE p.activo AND EXISTS (SELECT 1 FROM sale_items i WHERE i.product_id=p.id) LIMIT 1", "products"),
                         ("suppliers", "SELECT s.id FROM suppliers s WHERE s.activo AND EXISTS (SELECT 1 FROM purchase_orders o WHERE o.supplier_id=s.id) LIMIT 1", "suppliers")):
    i = uno(sql)[0]; s, r = borrar(tipo, i); bien(f"{tipo}: queda inactivo, no se borra", s in (200, 204) and uno(f"SELECT activo FROM {tabla} WHERE id=%s", i) == (False,), (s, r))
print("== 11-16 ingreso")
mail, clave = f"ensayo.{secrets.token_hex(4)}@example.com", secrets.token_urlsafe(12)
s, u = pedir("POST", "/api/v1/auth/users", dict(email=mail, password=clave, nombre="Ensayo ingreso " + mail[7:15], rol="operador"), adm); bien("usuario de prueba creado en la copia", s == 201, "" if s == 201 else u)
entrar = lambda p: pedir("POST", "/api/v1/auth/login", dict(email=mail, password=p)); yo = lambda t: pedir("GET", "/api/v1/auth/me", tok=t)[0]
for q, p in (("vacía", ""), ("de un espacio", " "), ("equivocada", "x" + clave)): bien(f"clave {q}: no entra", entrar(p)[0] in (401, 422))
_, a = entrar(clave); bien("con su clave entra", yo(a["access_token"]) == 200)
bien("sin token no entra", pedir("GET", "/api/v1/auth/me")[0] == 401)
bien("token en la dirección no sirve", pedir("GET", f"/api/v1/auth/me?token={a['access_token']}&access_token={a['access_token']}")[0] == 401)
_, b = entrar(clave); bien("segundo ingreso: la primera sesión queda afuera", yo(a["access_token"]) == 401 and yo(b["access_token"]) == 200)
renovar = lambda t: pedir("POST", "/api/v1/auth/refresh", dict(refresh_token=t["refresh_token"]))
bien("y no vuelve renovando", renovar(a)[0] == 401); s, r = renovar(b); bien("la vigente renueva, dos veces", s == 200 and yo(r["access_token"]) == 200 and renovar(r)[0] == 200)
bien("registro público sin sesión", pedir("POST", "/api/v1/auth/register", dict(email="a@example.com", password="Abcdef123!", nombre="aa", tenant_nombre="aa"))[0] in (401, 403))
for ruta in ("/api/v1/sifen/send", f"/api/v1/sifen/retry/{CID}"): bien(f"sin sesión: {ruta}", pedir("POST", ruta, {})[0] == 401)
afuera = lambda: yo(r["access_token"]) in (401, 403) and pedir("GET", f"/api/v1/companies/{CID}/customers?limit=1", tok=r["access_token"])[0] in (401, 403) and renovar(r)[0] in (401, 403) and entrar(clave)[0] in (401, 403)
bien("desactivado: queda afuera y no renueva", pedir("PATCH", f"/api/v1/auth/users/{u['id']}", dict(activo=False), adm)[0] == 200 and afuera())
bien("borrado: queda afuera aunque tenga su ingreso abierto", pedir("DELETE", f"/api/v1/auth/users/{u['id']}", tok=adm)[0] == 200 and afuera())
print("CON FALLAS" if mal else "COMPLETO")
