"""09-16 y 11-17 en la copia de pantallas: mes cerrado e ingresos por equipo. Desde repo_ui: PYTHONPATH=. python periodo_e_ingresos.py"""
import json, secrets, subprocess, urllib.request as u, uuid
from datetime import date
from api.src.auth.jwt import hash_password
B, C, T = "http://127.0.0.1:8099", "00000000-0000-0000-0000-000000000010", "00000000-0000-0000-0000-000000000001"; mal = 0
def h(m, p, t=None, b=None, **cab):
    r = u.Request(B + p, method=m, data=json.dumps(b).encode() if b is not None else None, headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + t} if t else {}), **cab})
    try: x = u.urlopen(r); return x.status, json.loads(x.read() or "null")
    except u.HTTPError as e: return e.code, e.read().decode()[:300]
def sql(q): return [l.split("|") for l in subprocess.run(["psql", "-h", "127.0.0.1", "-p", "5455", "-U", "intelimarket", "pantallas", "-qAtc", q], capture_output=True, text=True, check=True).stdout.splitlines() if l]
def ver(q, ok, d=""):
    global mal; mal += not ok; print("BIEN " if ok else "MAL  ", q, str(d)[:260])
entrar = lambda r: h("GET", f"/api/ensayo/entrar?rol={r}")[1]["access_token"]
adm, con, ven = entrar("admin"), entrar("rbac:Contabilidad"), entrar("vendedor"); F = "/api/v1/integrated-finance/accounting"
PRECIO = 5000 + secrets.randbelow(900)  # el anti-duplicados devuelve la misma venta si se repite el importe
hoy = date.today(); per = lambda: next(x for x in h("GET", f"{F}/periods?company_id={C}", adm)[1] if (x["anio"], x["mes"]) == (hoy.year, hoy.month))
ctas = [x[0] for x in sql(f"SELECT id FROM account_plans WHERE company_id='{C}' AND acepta_asientos AND codigo IN ('1111','4218','1124') ORDER BY codigo LIMIT 2")]
if len(ctas) < 2: ctas = [x[0] for x in sql(f"SELECT a.id FROM account_plans a JOIN general_ledger_accounts g ON g.company_id=a.company_id AND g.codigo_legacy=a.codigo WHERE a.company_id='{C}' AND a.acepta_asientos LIMIT 2")]
asiento = lambda t: h("POST", f"{F}/entries/manual?company_id={C}", t, dict(fecha=str(hoy), concepto="ensayo 09-16", lines=[dict(account_id=ctas[0], tipo="debe", monto=1000), dict(account_id=ctas[1], tipo="haber", monto=1000)]))
r = asiento(ven); ver("un vendedor no carga asientos", r[0] == 403, r)
r = asiento(con); ver("Contabilidad carga un asiento con el mes abierto", r[0] == 201, r if r[0] != 201 else r[1]["asiento_numero"])
p = per()["id"]; r = h("POST", f"{F}/periods/{p}/close", con); ver("Contabilidad cierra el mes", r[0] == 200, r if r[0] != 200 else "")
n = lambda: int(sql(f"SELECT count(*) FROM general_ledger_entries WHERE company_id='{C}'")[0][0]); a = n()
r = asiento(con); ver("mes cerrado: el asiento a mano se rechaza", r[0] == 400 and "cerrado" in r[1], r)
wh = sql(f"SELECT id FROM warehouses WHERE company_id='{C}' AND codigo='D1'")[0][0]; prod = sql(f"SELECT id FROM products WHERE company_id='{C}' AND sku='101'")[0][0]; cli = sql(f"SELECT id FROM customers WHERE company_id='{C}' AND codigo_legacy='1056'")[0][0]
r = h("POST", "/api/v1/sales", adm, dict(company_id=C, warehouse_id=wh, customer_id=cli, condicion="contado", tipo_comprobante="ticket", punto_emision="001", items=[dict(product_id=prod, cantidad=1, precio_unitario=PRECIO, iva_tasa=10)], payments=[dict(forma_pago="EFECTIVO", monto=PRECIO)]))
venta = r[1]["id"] if r[0] == 201 else None; pend = lambda: next((x for x in h("GET", f"{F}/pendientes", adm)[1] if x["doc_id"] == venta), None)
ver("la venta se hace, no asienta y queda pendiente con el motivo", r[0] == 201 and n() == a and pend() and "cerrado" in pend()["motivo"], pend() or r)
r = h("POST", f"{F}/periods/{p}/reopen", con, dict(motivo="ensayo")); ver("Contabilidad no reabre", r[0] == 403, r)
r = h("POST", f"{F}/periods/{p}/reopen", adm, dict(motivo="ensayo")); ver("un administrador reabre", r[0] == 200, r if r[0] != 200 else "")
h("POST", f"{F}/pendientes/reintentar", adm); m = sql(f"SELECT tipo, sum(monto)::bigint FROM general_ledger_entries WHERE doc_id='{venta}' GROUP BY 1 ORDER BY 1")
ver("reabierto, el reintento la asienta y queda balanceada", pend() is None and len(m) == 2 and m[0][1] == m[1][1], m)
# ingresos: usuario descartable, solo en la copia
uid, clave, mail = str(uuid.uuid4()), secrets.token_urlsafe(12), f"ensayo-{secrets.token_hex(4)}@ensayo.test"
sql(f"INSERT INTO users (id, email, password_hash, nombre, rol, activo) VALUES ('{uid}', '{mail}', '{hash_password(clave)}', 'Ensayo Ingresos', 'vendedor', true)"); sql(f"INSERT INTO user_tenants (id, user_id, tenant_id, rol) VALUES (gen_random_uuid(), '{uid}', '{T}', 'vendedor')")
WIN, CEL = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/140.0", "Mozilla/5.0 (Linux; Android 15) Chrome/140.0 Mobile"
r1 = h("POST", "/v1/auth/login", None, dict(email=mail, password=clave), **{"User-Agent": WIN, "X-Forwarded-For": "192.168.1.50"}); r2 = h("POST", "/v1/auth/login", None, dict(email=mail, password=clave), **{"User-Agent": CEL, "X-Forwarded-For": "192.168.1.77"})
r3 = h("POST", "/v1/auth/login", None, dict(email=mail, password="otra"), **{"User-Agent": WIN})
i = h("GET", f"/v1/auth/users/{uid}/ingresos", adm); ver("ingreso desde dos equipos queda registrado; el fallido no", (r1[0], r2[0], r3[0]) == (200, 200, 401) and [(x["ip"], x["equipo"]) for x in i[1]] == [("192.168.1.77", CEL), ("192.168.1.50", WIN)], i)
ver("un vendedor no ve los ingresos", h("GET", f"/v1/auth/users/{uid}/ingresos", ven)[0] == 403)
print(f"{mal} MAL" if mal else "TODO BIEN")
