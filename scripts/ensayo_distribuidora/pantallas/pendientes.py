"""01-09 y 01-10 sobre la copia, con levantar.sh corriendo:  python pendientes.py   (en el servidor)
1. los pedidos reales de diciembre que en Columbia dejaron algo en PPENDIENTE, mandados desde el celular: tiene que quedar pendiente lo mismo
2. reenvio, volver a cargar, quitar, vencimiento a los 30 dias, permisos y una actividad a la que le falta una parte"""
import collections, datetime, json, os, subprocess, sys, urllib.error, urllib.request, uuid
import pymysql
B, MAL, TOK, CIA = "http://127.0.0.1:8099", [], {}, "00000000-0000-0000-0000-000000000010"


def sql(q):
    r = subprocess.run(["psql", "-h", "127.0.0.1", "-p", "5455", "-U", "intelimarket", "pantallas", "-qAtF|", "-c", q], capture_output=True, text=True)
    if r.returncode: sys.exit(r.stderr)
    return [f.split("|") for f in r.stdout.strip().splitlines()]


def api(quien, metodo, ruta, cuerpo=None, error=False):
    r = urllib.request.Request(B + ruta, method=metodo, data=json.dumps(cuerpo).encode() if cuerpo is not None else None, headers={"Authorization": f"Bearer {TOK.get(quien, '')}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=60) as x: return json.loads(x.read() or "null")
    except urllib.error.HTTPError as e:
        d = f"HTTP {e.code} {e.read().decode()[:400]}"
        return d if error else sys.exit(f"{metodo} {ruta}: {d}")


def ver(que, ok, dato=""):
    print("OK   " if ok else "DIFER", que, dato, flush=True)
    if not ok: MAL.append(que)


def stock(dep, cant):   # {producto: disponible}
    for p, n in cant.items():
        sql(f"INSERT INTO stock (id, warehouse_id, product_id, cantidad, cantidad_reservada) SELECT gen_random_uuid(),'{dep}','{p}',0,0 WHERE NOT EXISTS (SELECT 1 FROM stock WHERE warehouse_id='{dep}' AND product_id='{p}')")
        sql(f"UPDATE stock SET cantidad=COALESCE(cantidad_reservada,0)+{n} WHERE warehouse_id='{dep}' AND product_id='{p}'")


# 1 ── lo real
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
q = lambda s: (c.execute(s), c.fetchall())[1]
dia = lambda x: x.date() if isinstance(x, datetime.datetime) else x
ped = collections.defaultdict(list)
for ref, k, v, f, p, n, pr in q("SELECT REF, TRIM(CODICLIE), TRIM(CODIFUNC), FECHA, TRIM(CODIPROD), CAN, PRECIO FROM vpedidos WHERE FECHA>='2026-12-12' AND CODIPROD<>'-1' AND CAN>0"): ped[ref, k, v, dia(f)].append((p, int(n), int(pr)))
donde = collections.defaultdict(list)
for clave, l in ped.items():
    for p, n, pr in l: donde[clave[1], p].append((clave, n, pr))
espera, sin = collections.defaultdict(collections.Counter), 0
for k, f, p, n, pr in q("SELECT TRIM(CODICLIE), FECHA, TRIM(CODIPROD), CAN, PRECIO FROM PPENDIENTE"):
    m = [x for x in donde[k, p] if abs((x[0][3] - dia(f)).days) <= 2 and x[1] == int(n)]
    if m: espera[min(m, key=lambda x: abs((x[0][3] - dia(f)).days))[0]][p, int(n), int(pr)] += 1
    else: sin += 1
cod = {r[1]: r[0] for r in sql("SELECT id, sku FROM products")}; cli = {r[1]: r[0] for r in sql("SELECT id, codigo_legacy FROM customers WHERE codigo_legacy IS NOT NULL")}
rep = {r[0]: r[1] for r in sql("SELECT funcionario_codigo, warehouse_id FROM sales_reps WHERE activo AND user_id IS NOT NULL AND warehouse_id IS NOT NULL")}
print(f"      pedidos reales con pendientes: {len(espera)}, lineas {sum(sum(x.values()) for x in espera.values())}; no se pudo ubicar su pedido: {sin}", flush=True)
fac = collections.defaultdict(list)   # el celular de Columbia manda Precio 1 y al importar se recalcula: vale lo facturado
for k, p, f, m, pr in q("SELECT TRIM(f.IDCLIENTE), TRIM(i.IDPRODUCTOS), f.FECHA, i.CANTIDAD, i.PRECVENTA FROM fac_ventas f JOIN item_ventas i ON i.IDVENTAS=f.IDFACVENTAS WHERE f.FECHA>='2026-12-12'"): fac[k, p, int(m)].append((dia(f), float(pr)))
n, ej, precios = collections.Counter(), [], collections.Counter()
for clave, falta in espera.items():
    _, k, v, _ = clave; l = ped[clave]
    if v not in rep or k not in cli or any(p not in cod for p, _, _ in l): n["fuera: vendedor sin usuario, cliente o producto"] += 1; continue
    if v not in TOK: TOK[v] = api("", "GET", f"/api/ensayo/vendedor?codigo={v}")["access_token"]
    pide, disp = collections.Counter(), {}
    for p, m, _ in l: pide[p] += m
    for p in pide: disp[cod[p]] = pide[p]
    for (p, m, _), _x in falta.items(): disp[cod[p]] = m - 1   # habia, pero no alcanzaba: el caso que podria partirse
    stock(rep[v], disp)
    o = api(v, "POST", "/api/v1/inteliforce/orders", dict(customer_id=cli[k], condicion="contado", forma_pago="efectivo", client_op_id=str(uuid.uuid4()), items=[dict(product_id=cod[p], cantidad=m, precio_unitario=pr) for p, m, pr in l]), error=True)
    if isinstance(o, str): n["rechazado por otra causa"] += 1; ej.append((clave[1], o[:160])); continue
    quedo = collections.Counter((r[0], int(float(r[1]))) for r in sql(f"SELECT p.sku, b.cantidad FROM order_backlog b JOIN products p ON p.id=b.product_id WHERE b.order_id='{o['id']}'"))
    entro = collections.Counter((r[0], int(float(r[1]))) for r in sql(f"SELECT p.sku, i.cantidad FROM sales_order_items i JOIN products p ON p.id=i.product_id WHERE i.order_id='{o['id']}'"))
    debe = collections.Counter({(p, m): x for (p, m, _), x in falta.items()}); resto = collections.Counter((p, m) for p, m, _ in l) - debe
    n["pedidos iguales" if (quedo, entro) == (debe, resto) else "pedidos distintos"] += 1
    n["lineas pendientes"] += sum(quedo.values()); n["lineas que entraron"] += sum(entro.values()); n["unidades pendientes"] += sum(a[1] * b for a, b in quedo.items())
    if not entro: n["pedidos sin nada para llevar"] += 1; n["  de esos, quedaron rechazados y en cero"] += o["estado"] == "rechazado" and o["total"] == 0
    if (quedo, entro) != (debe, resto): ej.append((clave[1], "debe", debe, "quedo", quedo))
    for p, m, x in sql(f"SELECT p.sku, i.cantidad::int, i.precio_unitario::int FROM sales_order_items i JOIN products p ON p.id=i.product_id WHERE i.order_id='{o['id']}'"):
        g = [y for d, y in fac[k, p, int(m)] if 0 <= (d - clave[3]).days <= 4]
        t = "sin factura igual" if not g else "igual a lo facturado" if any(int(x) == y for y in g) else "1 Gs mas (regla de redondeo)" if any(int(x) - y == 1 for y in g) else "distinto de lo facturado"
        precios[t] += 1; t.startswith("dist") and ej.append(("precio", k, str(clave[3]), p, m, "nuestro", x, "facturado", g))
    res = sql(f"SELECT count(*) FROM stock WHERE warehouse_id='{rep[v]}' AND cantidad_reservada>cantidad AND product_id IN ({','.join(chr(39)+cod[p]+chr(39) for p in pide)})"); n["reservado de mas"] += int(res[0][0])
for a, b in n.items(): print("     ", a, b)
print("      precio de las lineas que entraron:", dict(precios))
for e in ej[:10]: print("      ej", e)
ver("cada pedido deja pendiente lo mismo que Columbia", n["pedidos distintos"] == 0 and n["rechazado por otra causa"] == 0, n["pedidos iguales"]); ver("nada reservado de mas", n["reservado de mas"] == 0)

# 2 ── el recorrido
TOK["a"] = api("", "GET", "/api/ensayo/entrar?rol=admin")["access_token"]; base = f"/api/v1/companies/{CIA}/sales-orders/pendientes"
v = next(iter(set(TOK) - {"a"})); dep = rep[v]; paq = api(v, "GET", "/api/v1/inteliforce/paquete"); k = next(i for i, x in paq["clientes"].items() if not x["especiales"])
def prods(n): return [p for p in paq["productos"] if p["escalas"].get(str(paq["clientes"][k]["politica"]))][:n]
a, b2 = prods(2); op = str(uuid.uuid4()); stock(dep, {a["id"]: 10, b2["id"]: 3})
cuerpo = dict(customer_id=k, condicion="contado", forma_pago="efectivo", client_op_id=op, items=[dict(product_id=a["id"], cantidad=10, precio_unitario=1), dict(product_id=b2["id"], cantidad=5, precio_unitario=1)])
o = api(v, "POST", "/api/v1/inteliforce/orders", cuerpo); ver("el celular dice que quedo pendiente", "Quedó pendiente por falta de mercadería: 5 " in (o["motivo"] or "") and o["total"] > 0, o)
o2 = api(v, "POST", "/api/v1/inteliforce/orders", cuerpo); ver("reenviar no duplica", o2 == o and sql(f"SELECT count(*) FROM order_backlog WHERE order_id='{o['id']}'") == [["1"]], o2)
fila = next(x for x in api("a", "GET", base) if x["pedido"] == o["numero"]); ver("la oficina lo ve con lo que hay", (fila["cantidad"], fila["disponible"]) == (5, 3), fila)
r = api("a", "POST", base + "/reincorporar", {"ids": [fila["id"]]}, error=True); ver("sin mercaderia no se carga y sigue pendiente", "HTTP 400" in str(r) and sql(f"SELECT estado FROM order_backlog WHERE id='{fila['id']}'") == [["pendiente"]], r)
ver("el vendedor no puede cargarlo", "403" in str(api(v, "POST", base + "/reincorporar", {"ids": [fila["id"]]}, error=True)))
stock(dep, {b2["id"]: 5}); sql(f"UPDATE order_backlog SET precio_unitario=777, descuento_unitario=7 WHERE id='{fila['id']}'")
r = api("a", "POST", base + "/reincorporar", {"ids": [fila["id"]]}); ver("con mercaderia vuelve a ser pedido, al precio que tenia", int(float(r["total"])) == 770 * 5 and r["estado"] in ("aprobado", "pendiente_aprobacion"), {x: r[x] for x in ("numero", "total", "estado")})
ver("queda enlazado, con vendedor y stock apartado", sql(f"SELECT b.estado, b.nuevo_order_id, o.vendedor_codigo FROM order_backlog b JOIN sales_orders o ON o.id=b.nuevo_order_id WHERE b.id='{fila['id']}'") == [["reincorporado", r["id"], v]] and sql(f"SELECT cantidad-cantidad_reservada FROM stock WHERE warehouse_id='{dep}' AND product_id='{b2['id']}'") == [["0"]])
ver("no se carga dos veces", "ya no está pendiente" in str(api("a", "POST", base + "/reincorporar", {"ids": [fila["id"]]}, error=True)))
def otro():
    x = api(v, "POST", "/api/v1/inteliforce/orders", cuerpo | {"client_op_id": str(uuid.uuid4())}); return x, next(y for y in api("a", "GET", base) if y["pedido"] == x["numero"])
stock(dep, {a["id"]: 10, b2["id"]: 0}); x, y = otro(); ver("quitar", api("a", "POST", base + "/quitar", {"ids": [y["id"]]}) == {"quitadas": 1} and y["id"] not in [z["id"] for z in api("a", "GET", base)])
stock(dep, {a["id"]: 10}); x, y = otro()
for d, esta in ((30, True), (31, False)):
    sql(f"UPDATE order_backlog SET fecha=now()-interval '{d} days' WHERE id='{y['id']}'"); ver(f"a los {d} dias {'sigue' if esta else 'ya no'} aparece", (y["id"] in [z["id"] for z in api("a", "GET", base)]) == esta)
# 01-10: actividad de escala con dos productos; falta uno, el otro conserva lo prometido
pol = str(paq["clientes"][k]["politica"]); por = {p["id"]: p for p in paq["productos"]}; hecho = False
for act in paq.get("actividades", []):
    ids = [i for i in act["producto_ids"] if i in por and por[i]["escalas"].get(pol)]
    if act["tipo"] != "escala" or len(ids) < 2 or not act["tramos"] or float(act["saldo"]) < 1e6: continue
    t = act["tramos"][0]; cant = max(2, int(float(t["desde"]) + 1) // 2 + 1); p1, p2 = ids[:2]; stock(dep, {p1: 0, p2: 0}); stock(dep, {p1: cant, p2: cant})
    def manda(desc1, desc2): return dict(customer_id=k, condicion="contado", forma_pago="efectivo", client_op_id=str(uuid.uuid4()), items=[dict(product_id=p, cantidad=cant, precio_unitario=1, actividad_id=act["id"], descuento_unitario=d) for p, d in ((p1, desc1), (p2, desc2))])
    o = api(v, "POST", "/api/v1/inteliforce/orders", manda(0, 0), error=True)
    if isinstance(o, str): print("      ", o); continue
    lin = lambda oid: {r[0]: (r[1], r[2]) for r in sql(f"SELECT product_id, precio_unitario, descuento_unitario FROM sales_order_items WHERE order_id='{oid}'")}
    # el descuento del servidor, con todo en existencia
    cot = api("a", "POST", "/api/v1/sales-orders/cotizar", dict(company_id=CIA, customer_id=k, warehouse_id=dep, items=[dict(product_id=p, cantidad=cant, actividad_id=act["id"]) for p in (p1, p2)]), error=True)
    ds = {x["product_id"]: int(float(x["descuento_unitario"])) for x in cot.get("items", cot.get("lineas", []))} if isinstance(cot, dict) else {}
    if not ds.get(p1) or not ds.get(p2): continue
    stock(dep, {p1: cant, p2: cant - 1}); o = api(v, "POST", "/api/v1/inteliforce/orders", manda(ds[p1], ds[p2]))
    e = lin(o["id"]); f = sql(f"SELECT product_id, descuento_unitario, actividad_id FROM order_backlog WHERE order_id='{o['id']}'")
    ver("actividad con faltante: lo que entra conserva el descuento y lo que espera tambien", list(e) == [p1] and int(e[p1][1]) == ds[p1] and f == [[p2, str(ds[p2]), act["id"]]] and o["estado"] == "aprobado", (act["nombre"], ds, e, f, o["estado"], o["motivo"])); hecho = True; break
ver("se probo una actividad", hecho)
print("COMPLETO" if not MAL else f"{len(MAL)} DIFERENCIAS: {MAL}")
