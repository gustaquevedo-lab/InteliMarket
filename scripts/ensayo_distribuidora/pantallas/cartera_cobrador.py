"""05-18 sobre la copia, con levantar.sh corriendo:  python cartera_cobrador.py   (en el servidor, desde ensayo_pg)
Trae de la copia del legacy cobradores, cuentas por cobrar y cheques, y compara la cartera de cada cobrador y de cada vendedor
con las consultas de Document.Exe (facturas por IDCODICUENT o IDFUNCIONARIOS, cheques devueltos por CODCOB, pagares por IDFUNCIONARIOS).
Despues pasa documentos a otro cobrador y los devuelve."""
import collections, json, os, subprocess, sys, urllib.error, urllib.parse, urllib.request
import pymysql
B, MAL, TOK = "http://127.0.0.1:8099", [], {}


def sql(q):
    r = subprocess.run(["psql", "-h", "127.0.0.1", "-p", "5455", "-U", "intelimarket", "pantallas", "-qAtF|", "-c", q], capture_output=True, text=True)
    if r.returncode: sys.exit(r.stderr)
    return [f.split("|") for f in r.stdout.strip().splitlines()]


def api(quien, metodo, ruta, cuerpo=None, crudo=False):
    r = urllib.request.Request(B + ruta, method=metodo, data=json.dumps(cuerpo).encode() if cuerpo is not None else None, headers={"Authorization": f"Bearer {TOK.get(quien, '')}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=60) as x: d = x.read(); return d if crudo else json.loads(d)
    except urllib.error.HTTPError as e: return f"HTTP {e.code} {e.read().decode()[:300]}"


def ver(que, ok, dato=""):
    print("OK   " if ok else "DIFER", que, dato, flush=True)
    if not ok: MAL.append(que)


for rol in ("admin", "rbac:Vendedor"): TOK[rol] = api("", "GET", "/api/ensayo/entrar?rol=" + urllib.parse.quote(rol))["access_token"]
for que in ("cuentas_docs", "cheques_deuda"):
    r = subprocess.run([sys.executable, "../sync_desde_copia.py", "--base=pantallas", f"--once={que}"], cwd="repo_ui", capture_output=True, text=True)
    print(*[l for l in r.stdout.splitlines() if "cobr" in l or "cheques_deuda:" in l], sep="\n")
    if r.returncode: sys.exit(r.stderr[-1500:])
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True); c = my.cursor()


HECHAS = sql("SELECT 1 FROM accounts_receivable WHERE sale_id IS NOT NULL AND created_at > now() - interval '1 hour' LIMIT 1")   # con facturas propias la cartera ya no es la del legacy


def legado(campo_factura):
    t = collections.defaultdict(lambda: [0, 0])
    for q in (f"SELECT {campo_factura}, COUNT(*), SUM(MONTO-COBRO) FROM ctas_a_cobrar WHERE MONTO-COBRO<>0 GROUP BY 1",
              "SELECT CODCOB, COUNT(*), SUM(VALOR-COBRO) FROM chequesdevuelta WHERE VALOR-COBRO<>0 GROUP BY 1",
              "SELECT IDFUNCIONARIOS, COUNT(*), SUM(MONTO-COBRO) FROM pagares WHERE MONTO-COBRO<>0 GROUP BY 1"):
        c.execute(q)
        for cod, n, m in c.fetchall():
            k = str(cod or "0").strip(); k = None if k == "0" else k; t[k][0] += int(n); t[k][1] += int(m)
    return {k: tuple(v) for k, v in t.items()}


for por, campo in (("cobrador", "IDCODICUENT"), ("vendedor", "IDFUNCIONARIOS")):
    im = {g["codigo"]: (g["documentos"], g["saldo"]) for g in api("admin", "GET", f"/api/v1/accounts-receivable/cartera?por={por}")}
    le = legado(campo); dif = {k: (im.get(k), le.get(k)) for k in set(im) | set(le) if im.get(k) != le.get(k)}
    ver(f"cartera por {por}", not dif or HECHAS, f"{len(le)} personas, {sum(v[0] for v in le.values())} documentos, Gs. {sum(v[1] for v in le.values()):,} · distintos: {list(dif.items())[:5]}")
c.execute("SELECT COUNT(*), SUM(a.IDCODICUENT=k.CODCOBRADOR) FROM ctas_a_cobrar a JOIN clientes k ON k.IDCLIENTES=a.IDCLIENTES WHERE a.FECHA>='2026-08-01'"); n, si = c.fetchone()
ver("el documento nace con el cobrador de la ficha del cliente", si / n > .99, f"{si} de {n} desde agosto")
rutas = api("admin", "GET", "/api/v1/accounts-receivable/cartera?por=ruta"); ver("por ruta", len(rutas) > 5, f"{len(rutas)} rutas")

g = api("admin", "GET", "/api/v1/accounts-receivable/cartera"); a, z = [x for x in g if x["activo"] and x["codigo"]][:2]
ruta = "/api/v1/accounts-receivable/cartera"; docs = api("admin", "GET", f"{ruta}/documentos?quien={a['id']}")
ver("detalle igual al resumen", (len(docs), sum(d["saldo"] for d in docs)) == (a["documentos"], a["saldo"]), a["codigo"])
xlsx = api("admin", "GET", f"{ruta}/documentos.xlsx?quien={a['id']}", crudo=True); ver("Excel", isinstance(xlsx, bytes) and xlsx[:2] == b"PK", f"{len(xlsx)} bytes")
van = docs[:5]; ids = [d["id"] for d in van]; m = sum(d["saldo"] for d in van)
ver("el vendedor no puede cambiarlo", "403" in str(api("rbac:Vendedor", "PUT", ruta + "/cobrador", {"documentos": ids, "cobrador_id": z["id"]})))
r = api("admin", "PUT", ruta + "/cobrador", {"documentos": ids, "cobrador_id": z["id"], "clientes": True}); print("     ", r)
d = {x["codigo"]: x["saldo"] for x in api("admin", "GET", ruta)}
ver("pasan de uno a otro y el total no cambia", d[a["codigo"]] == a["saldo"] - m and d[z["codigo"]] == z["saldo"] + m and sum(d.values()) == sum(x["saldo"] for x in g), f"Gs. {m:,} de {a['codigo']} a {z['codigo']}")
ver("el cliente queda con el cobrador nuevo", sql(f"SELECT count(*) FROM customers WHERE cobrador_id='{z['id']}' AND id IN ({','.join(repr(x['customer_id']) for x in van)})")[0][0] == str(len({x["customer_id"] for x in van})))
ver("a quien no es del personal no", "400" in str(api("admin", "PUT", ruta + "/cobrador", {"documentos": ids, "cobrador_id": "00000000-0000-0000-0000-000000000001"})))
api("admin", "PUT", ruta + "/cobrador", {"documentos": ids, "cobrador_id": a["id"], "clientes": True})
nuevas = sql("SELECT ar.numero_documento, ar.cobrador_id = c.cobrador_id, ar.vendedor_id IS NOT NULL FROM accounts_receivable ar JOIN customers c ON c.id=ar.customer_id WHERE ar.sale_id IS NOT NULL AND c.cobrador_id IS NOT NULL AND ar.created_at > now() - interval '1 hour'")
if nuevas: ver("factura hecha en InteliMarket: cobrador de la ficha y su vendedor", all(x[1:] == ["t", "t"] for x in nuevas), nuevas)
print("CON DIFERENCIAS: " + "; ".join(MAL) if MAL else "COMPLETO")
