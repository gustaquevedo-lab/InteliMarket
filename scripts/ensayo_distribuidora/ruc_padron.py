"""09-23 en el servidor: compara ruc_padron con la tabla ruc de Columbia, el digito verificador calculado, y 20 busquedas por la pantalla. Uso: ruc_padron.py DSN [URL_API]"""
import json, os, sys, urllib.request as u
sys.path.insert(0, "."); import psycopg, pymysql
from api.src.customers.ruc import digito_verificador as dv
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="latin1", ssl_disabled=True); c = my.cursor()
c.execute("SELECT RUC, DV, CAST(NOMBRE AS BINARY) FROM ruc"); L = {r[0].strip().upper(): (r[1].strip(), (r[2] or b"").decode().strip()) for r in c.fetchall()}
with psycopg.connect(sys.argv[1]) as pg: I = {r[0]: (r[1], r[2]) for r in pg.execute("SELECT ruc, dv, nombre FROM ruc_padron")}
print("columbia", len(L), "intelimarket", len(I), "iguales", sum(I.get(k) == v for k, v in L.items()), "sin nombre en columbia", sum(not v[1] for v in L.values()))
mal = [k for k, v in L.items() if str(dv(k)) != v[0]]; print("digito calculado distinto:", len(mal), mal[:5])
if len(sys.argv) > 2:
    t = json.loads(u.urlopen(sys.argv[2] + "/api/ensayo/entrar?rol=admin").read())["access_token"]
    ks = sorted(k for k in L if L[k][1])[::len(L) // 20][:20]; ok = 0
    for k in ks:
        r = json.loads(u.urlopen(u.Request(f"{sys.argv[2]}/api/v1/customers/lookup-ruc/{k}-{L[k][0]}", headers={"Authorization": "Bearer " + t})).read())
        ok += r["ruc"] == f"{k}-{L[k][0]}" and (r["razon_social"] == L[k][1] or r["fuente"] != "Padrón RUC")
        if r["fuente"] != "Padrón RUC": print("ya es", r["fuente"])
    print("busquedas", ok, "de", len(ks))
