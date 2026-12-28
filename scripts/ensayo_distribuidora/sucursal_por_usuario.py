"""11-13 en la copia de pantallas: un encargado de Santa Rosa (2) no toca cajas de casa central (1); un gerente si. Corre en el servidor."""
import json, subprocess, urllib.parse, urllib.request as u
B, C = "http://127.0.0.1:8099", "00000000-0000-0000-0000-000000000010"; mal = 0
def h(m, p, t=None, b=None):
    r = u.Request(B + p, method=m, data=json.dumps(b).encode() if b is not None else None, headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + t} if t else {})})
    try: x = u.urlopen(r); return x.status, json.loads(x.read() or "null")
    except u.HTTPError as e: return e.code, e.read().decode()[:220]
def sql(q): return [l.split("|") for l in subprocess.run(["psql", "-h", "127.0.0.1", "-p", "5455", "-U", "intelimarket", "pantallas", "-Atc", q], capture_output=True, text=True, check=True).stdout.splitlines() if l]
def ver(q, ok, d=""):
    global mal; mal += not ok; print("BIEN " if ok else "MAL  ", q, str(d)[:200])
def entrar(rol): return h("GET", "/api/ensayo/entrar?rol=" + urllib.parse.quote(rol))[1]["access_token"]
enc, tes, ger, adm = entrar("rbac:Supervisor"), entrar("rbac:" + sql("SELECT name FROM rbac_roles WHERE name ILIKE '%tesorer%' LIMIT 1")[0][0]), entrar("gerente_comercial"), entrar("admin")
import base64
uid = lambda t: json.loads(base64.urlsafe_b64decode(t.split(".")[1] + "=="))["sub"]
for t in (enc, tes, ger):
    i = uid(t)
    if not sql(f"SELECT 1 FROM employees WHERE user_id='{i}'"): sql(f"UPDATE employees SET user_id='{i}' WHERE id=(SELECT id FROM employees WHERE sucursal_codigo='2' AND company_id='{C}' AND user_id NOT IN (SELECT id FROM users WHERE rol<>'vendedor') ORDER BY activo LIMIT 1)")
    sql(f"UPDATE employees SET sucursal_codigo='2' WHERE user_id='{i}'")
cob = sql("SELECT e.user_id FROM employees e JOIN users u ON u.id=e.user_id WHERE e.sucursal_codigo='1' AND e.activo AND NOT EXISTS (SELECT 1 FROM route_sessions r WHERE r.cobrador_id=e.user_id AND r.estado='abierta') LIMIT 2")
hoy = sql("SELECT (now() AT TIME ZONE 'America/Asuncion')::date")[0][0]; P = "/api/v1/distribuidora"; cajas = {}
for suc, (c,) in zip("12", cob):
    s = h("POST", P + "/route-sessions", adm, dict(company_id=C, cobrador_id=c, fecha=hoy, fondo_inicial=0, created_by=C))[1]["id"]
    r = h("POST", f"{P}/route-sessions/{s}/sucursal", adm, dict(sucursal=suc)); cajas[suc] = s; ver(f"caja en sucursal {suc}", r[0] == 200, r)
cerrar = lambda t, s, **k: h("POST", f"{P}/route-sessions/{s}/close", t, dict(efectivo_declarado=1000, cheques_declarado=0, items=[], **k))
r = cerrar(enc, cajas["1"]); ver("encargado no cierra una caja de otra sucursal", r[0] == 403 and "otra sucursal" in r[1], r)
r2 = cerrar(enc, cajas["2"]); ver("cierra la de la suya", r2[0] == 200, r2)
r = h("POST", f"{P}/route-sessions/{cajas['1']}/sucursal", enc, dict(sucursal="2")); ver("no se trae una caja ajena", r[0] == 403, r)
r1 = cerrar(adm, cajas["1"]); ver("el administrador cierra la de casa central", r1[0] == 200, r1)
l1 = r1[1]["id"]; r = h("POST", f"{P}/route-liquidations/{l1}/authorize", enc); ver("encargado no autoriza la ajena", r[0] == 403 and "otra sucursal" in r[1], r)
r = h("POST", P + "/treasury/global-close", tes, dict(fecha=hoy, sucursal="1")); ver("tesoreria de Santa Rosa no hace el cierre global de casa central", r[0] == 403 and "otra sucursal" in r[1], r)
r = h("POST", P + "/treasury/global-close", tes, dict(fecha=hoy, sucursal="2", route_liquidation_ids=[l1])); ver("ni mandando una caja ajena en el de la suya", r[0] == 403 and "otra sucursal" in r[1], r)
r = h("POST", f"{P}/route-liquidations/{l1}/authorize", ger); ver("un gerente de otra sucursal si autoriza", r[0] == 200, r)
print(f"{mal} MAL" if mal else "TODO BIEN")
