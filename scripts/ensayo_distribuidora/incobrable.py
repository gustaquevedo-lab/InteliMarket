"""05-19 en la copia de pantallas: castiga una factura vencida y mira el asiento y la cartera. Corre en el servidor."""
import json, subprocess, urllib.request as u
B, C = "http://127.0.0.1:8099", "00000000-0000-0000-0000-000000000010"; mal = 0
def h(m, p, t=None, b=None):
    r = u.Request(B + p, method=m, data=json.dumps(b).encode() if b is not None else None, headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + t} if t else {})})
    try: x = u.urlopen(r); return x.status, json.loads(x.read() or "null")
    except u.HTTPError as e: return e.code, e.read().decode()[:220]
def sql(q): return [l.split("|") for l in subprocess.run(["psql", "-h", "127.0.0.1", "-p", "5455", "-U", "intelimarket", "pantallas", "-Atc", q], capture_output=True, text=True, check=True).stdout.splitlines() if l]
def ver(q, ok, d=""):
    global mal; mal += not ok; print("BIEN " if ok else "MAL  ", q, str(d)[:200])
adm, ger, ven = (h("GET", f"/api/ensayo/entrar?rol={r}")[1]["access_token"] for r in ("admin", "gerente_comercial", "vendedor"))
P = "/api/v1/receivable-writeoff-requests"
cartera = lambda: int(float(sql(f"SELECT COALESCE(SUM(saldo_pendiente),0) FROM accounts_receivable WHERE company_id='{C}' AND estado IN ('pendiente','parcial')")[0][0]))
mayor = lambda k: int(float(sql(f"SELECT COALESCE(SUM(CASE WHEN e.tipo='debe' THEN monto ELSE -monto END),0) FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE a.company_id='{C}' AND a.codigo_legacy='{k}'")[0][0]))
q = f"SELECT id, saldo_pendiente::bigint FROM accounts_receivable WHERE company_id='{C}' AND estado='pendiente' AND saldo_pendiente>0 AND fecha_vencimiento::date {{}} ORDER BY fecha_vencimiento LIMIT 1"
vieja, nueva = sql(q.format("< current_date-90"))[0], sql(q.format("> current_date-30"))[0]; monto = int(vieja[1])
r = h("POST", P, ven, dict(accounts_receivable_id=nueva[0], motivo="ensayo")); ver("una factura reciente no se castiga", r[0] == 400 and "60" in r[1], r)
r = h("POST", P, ger, dict(accounts_receivable_id=vieja[0], motivo="ensayo: cliente cerro")); ver("la pide el gerente", r[0] == 200, r)
rid = next(x["id"] for x in h("GET", P, adm)[1] if x["accounts_receivable_id"] == vieja[0])
r = h("POST", f"{P}/{rid}/approve", ven); ver("un vendedor no la aprueba", r[0] == 403, r)
r = h("POST", f"{P}/{rid}/approve", ger); ver("no la aprueba quien la pidio", r[0] == 403, r)
c0, g0, f0 = cartera(), mayor("4218"), mayor("1124")
r = h("POST", f"{P}/{rid}/approve", adm); ver("la aprueba otra persona", r[0] == 200 and r[1]["completo"], r)
ver("sale de la cartera", c0 - cartera() == monto, f"{monto}"); ver("4218 Incobrables al debe", mayor("4218") - g0 == monto); ver("1124 Facturas firmadas al haber", f0 - mayor("1124") == monto)
r = h("POST", f"{P}/{rid}/approve", adm); ver("no se aprueba dos veces", r[0] == 400, r)
print(f"{mal} MAL" if mal else "TODO BIEN")
