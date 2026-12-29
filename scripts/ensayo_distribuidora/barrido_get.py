"""Todas las consultas GET del API sobre la copia, para comparar antes y despues de un cambio grande. En el servidor, desde repo_ui:
PYTHONPATH=. python barrido_get.py guardar /tmp/antes.json   |   barrido_get.py comparar /tmp/antes.json"""
import json, re, subprocess, sys, urllib.parse, urllib.request as u
from concurrent.futures import ThreadPoolExecutor
B, C = "http://127.0.0.1:8099", "00000000-0000-0000-0000-000000000010"
def sql(q): return (subprocess.run(["psql", "-h", "127.0.0.1", "-p", "5455", "-U", "intelimarket", "pantallas", "-Atc", q], capture_output=True, text=True).stdout.splitlines() or [""])[0].split("|")[0]
def g(p, t=None):
    try:
        with u.urlopen(u.Request(B + p, headers={"Authorization": "Bearer " + t} if t else {}), timeout=45) as x:
            if "event-stream" in (x.headers.get("content-type") or ""): return x.status, "<en vivo>"
            b = x.read(); return x.status, (json.loads(b) if "json" in (x.headers.get("content-type") or "") else f"<{len(b) > 0}>")
    except u.HTTPError as e: return e.code, None
    except Exception as e: return type(e).__name__, None
t = g("/api/ensayo/entrar?rol=admin")[1]["access_token"]
prod = sql(f"SELECT p.id FROM products p JOIN stock s ON s.product_id=p.id JOIN warehouses w ON w.id=s.warehouse_id WHERE p.company_id='{C}' AND p.sku='101' AND w.codigo='D1'")
def uno(tabla, donde="true"): return sql(f"SELECT id FROM {tabla} WHERE {donde} ORDER BY created_at DESC, id LIMIT 1")
ids = {"company_id": C, "cid": C, "product_id": prod, "warehouse_id": sql(f"SELECT id FROM warehouses WHERE company_id='{C}' AND codigo='D1'"), "sale_id": uno("sales", f"company_id='{C}' AND tipo_comprobante='factura'"),
       "order_id": uno("sales_orders"), "customer_id": uno("customers"), "supplier_id": uno("suppliers"), "transfer_id": uno("stock_transfers"), "return_id": uno("returns"), "trip_id": uno("delivery_trips"),
       "adjustment_id": uno("inventory_adjustments"), "receipt_id": uno("purchase_receipts"), "po_id": uno("purchase_orders")}
fijos = {"company_id": C, "product_id": prod, "warehouse_id": ids["warehouse_id"], "customer_id": ids["customer_id"], "fecha_desde": "2026-12-01", "fecha_hasta": "2026-12-15", "desde": "2026-12-01", "hasta": "2026-12-15", "fecha": "2026-12-15", "q": "coca", "limit": 50}
from api.src.main import app
urls = []
for p, ms in app.openapi()["paths"].items():
    if "get" not in ms or re.search(r"/ensayo/|stream|/events|/ws|whatsapp|sifen|health|/backup", p): continue
    faltan = [x for x in re.findall(r"{(\w+)}", p) if not ids.get(x)]
    if faltan: continue
    q = {x["name"]: fijos[x["name"]] for x in ms["get"].get("parameters", []) if x["in"] == "query" and x["name"] in fijos and (x.get("required") or x["name"] == "company_id" or "limit" == x["name"])}
    urls.append(re.sub(r"{(\w+)}", lambda m: ids[m[1]], p) + ("?" + urllib.parse.urlencode(q) if q else ""))
with ThreadPoolExecutor(6) as ex: r = dict(zip(urls, ex.map(lambda x: g(x, t), urls)))
def norm(x):
    if isinstance(x, dict): return {k: norm(v) for k, v in x.items() if not re.search(r"generad|timestamp|updated_at|_at$|hora|token|uptime|ahora", k)}
    if isinstance(x, list): return sorted((norm(v) for v in x), key=lambda v: json.dumps(v, sort_keys=True))
    if isinstance(x, (int, float)) and not isinstance(x, bool): return float(x)
    return x
if sys.argv[1] == "guardar":
    json.dump(r, open(sys.argv[2], "w")); from collections import Counter; print(len(r), "consultas", Counter(str(v[0]) for v in r.values()))
else:
    a = json.load(open(sys.argv[2])); peor = dif = 0
    def donde(x, y, k=""):
        if type(x) is not type(y): return f"{k}: {str(x)[:60]} ({type(x).__name__}) -> {str(y)[:60]} ({type(y).__name__})"
        if isinstance(x, dict):
            for c in x.keys() | y.keys():
                if x.get(c) != y.get(c): return donde(x.get(c), y.get(c), f"{k}.{c}")
        if isinstance(x, list):
            if len(x) != len(y): return f"{k}: {len(x)} -> {len(y)} filas"
            for i, (m, n) in enumerate(zip(x, y)):
                if m != n: return donde(m, n, f"{k}[{i}]")
        return f"{k}: {str(x)[:60]} -> {str(y)[:60]}"
    for k in r:
        if k not in a: continue
        if a[k][0] != r[k][0]: peor += 1; print("ESTADO", k[:150], a[k][0], "->", r[k][0])
        elif norm(a[k][1]) != norm(r[k][1]): dif += 1; print("DIFIERE", k[:110], donde(norm(a[k][1]), norm(r[k][1]))[:200])
    print(f"{len(r)} consultas, {peor} cambian de estado, {dif} con otro contenido")
