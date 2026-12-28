"""Controles del lote antes de facturar (03-02, 03-03), anulación con decimales y pago a proveedor con aprobación (07-11).
Sobre la copia levantada con levantar.sh nueva: vuelve a poner sin facturar los pedidos de una carga real y la factura de nuevo.   python3 lote_y_pagos.py"""
import json, subprocess, urllib.error, urllib.request
from collections import defaultdict
from math import ceil
B = "http://127.0.0.1:8099/api"; mal = 0
def pedir(m, u, d=None, t=None):
    r = urllib.request.Request(B + u, method=m, data=json.dumps(d).encode() if d is not None else None, headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {t}"} if t else {})})
    try:
        with urllib.request.urlopen(r, timeout=120) as x: return x.status, json.loads(x.read() or "null")
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or "null")
def sql(q):
    r = subprocess.run(["ssh", "intellihouse@minisforum-ia", "psql -h 127.0.0.1 -p 5455 -U intelimarket pantallas -qAt -v ON_ERROR_STOP=1 -F '\t'"], input=q, capture_output=True, text=True)
    if r.returncode: raise SystemExit(r.stderr)
    return [x.split("\t") for x in r.stdout.splitlines()]
def ver(q, ok, d=""):
    global mal; mal += not ok; print("OK   " if ok else "DIFER", q, str(d)[:300])
E1 = pedir("GET", "/ensayo/entrar?rol=admin")[1]; T = E1["access_token"]
C = sql("SELECT id FROM companies WHERE config->>'ventas_control_estricto'='true'")[0][0]; U = sql("SELECT id FROM users WHERE current_session_id='ensayo' LIMIT 1")[0][0]

# --- carga real de más de 20 pedidos
viaje, wh = sql("""SELECT t.id, (SELECT o.warehouse_id FROM trip_stops s JOIN sales_orders o ON o.id=s.sales_order_id WHERE s.trip_id=t.id AND o.warehouse_id IS NOT NULL LIMIT 1) FROM trips t JOIN trip_stops s ON s.trip_id=t.id JOIN sales_orders o ON o.id=s.sales_order_id
    WHERE EXISTS (SELECT 1 FROM sales_order_items i WHERE i.order_id=o.id) GROUP BY t.id, t.fecha HAVING count(*) BETWEEN 20 AND 40 ORDER BY t.fecha DESC LIMIT 1""")[0]
wh = wh or sql(f"SELECT s.warehouse_id FROM stock s JOIN warehouses w ON w.id=s.warehouse_id WHERE w.company_id='{C}' GROUP BY 1 ORDER BY count(*) FILTER (WHERE s.cantidad>0) DESC LIMIT 1")[0][0]   # los importados no traen depósito
O = sql(f"SELECT DISTINCT o.id,o.customer_id,o.numero FROM trip_stops s JOIN sales_orders o ON o.id=s.sales_order_id WHERE s.trip_id='{viaje}' AND EXISTS (SELECT 1 FROM sales_order_items i WHERE i.order_id=o.id)")
L = ",".join(f"'{o[0]}'" for o in O)
sql(f"DELETE FROM trip_stop_items WHERE stop_id IN (SELECT id FROM trip_stops WHERE trip_id='{viaje}'); DELETE FROM trip_stops WHERE trip_id='{viaje}'; UPDATE sales_orders SET estado='aprobado', sale_id=NULL WHERE id IN ({L})")
def cuadrar(): sql(f"UPDATE sales_orders o SET total=(SELECT sum(total) FROM sales_order_items i WHERE i.order_id=o.id) WHERE id IN ({L})")
sql(f"UPDATE sales_order_items SET descuento_pct=0, total=ceil(cantidad*(precio_unitario-coalesce(descuento_unitario,0))) WHERE order_id IN ({L})")   # el pedido importado trae el descuento solo en el total
cuadrar(); cob = sql(f"SELECT cobrador_id FROM trips WHERE id='{viaje}'")[0][0]
s, V = pedir("POST", "/v1/distribuidora/viajes/", {"company_id": C, "cobrador_id": cob, "despachante_id": U, "patente": "ENSAYO", "fecha": "2026-12-28", "warehouse_id": wh}, T); ver("carga nueva", s == 201, V if s != 201 else f"{len(O)} pedidos")
P = {"stops": [{"sales_order_id": o[0], "customer_id": o[1], "orden_visita": i + 1} for i, o in enumerate(O)]}
poner = lambda: pedir("PATCH", f"/v1/distribuidora/viajes/{V['id']}/stops?company_id={C}", P, T)
facturar = lambda: pedir("POST", f"/v1/distribuidora/viajes/{V['id']}/invoice?company_id={C}", {"emitir_sifen": False}, T)
nventas = lambda: sql(f"SELECT count(*) FROM sales WHERE trip_id='{V['id']}'")[0][0]
it, prod, precio = sql(f"SELECT id,product_id,precio_unitario FROM sales_order_items WHERE order_id='{O[0][0]}' LIMIT 1")[0]
# 03-02: al armar y al facturar
sql(f"UPDATE sales_order_items SET precio_unitario=0 WHERE id='{it}'"); s, r = poner(); ver("línea a precio 0: no entra a la carga", s == 400 and "precio 0" in r["detail"], r)
sql(f"UPDATE sales_order_items SET precio_unitario={precio} WHERE id='{it}'; UPDATE sales_orders SET total=total+500 WHERE id='{O[1][0]}'"); s, r = poner(); ver("total alterado: no entra a la carga", s == 400 and "no coincide" in r["detail"], r)
cuadrar(); s, r = poner(); ver("sin errores entra completa", s == 200, r if s != 200 else r["total_monto"])
sql(f"UPDATE sales_order_items SET precio_unitario=0 WHERE id='{it}'; UPDATE sales_orders SET total=total+500 WHERE id='{O[1][0]}'"); s, r = facturar()
ver("alterados después de cargar: no se factura ninguno", s == 400 and "precio 0" in r["detail"]["mensaje"] and "distinto al detalle" in r["detail"]["mensaje"] and nventas() == "0", r["detail"].get("mensaje") if s == 400 else r)
sql(f"UPDATE sales_order_items SET precio_unitario={precio} WHERE id='{it}'"); cuadrar()
# 03-03: faltantes del conjunto contra el cálculo directo
def existencia(): return {(w, p): int(q) for w, p, q in sql(f"SELECT warehouse_id,product_id,sum(cantidad) FROM stock WHERE product_id IN (SELECT product_id FROM sales_order_items WHERE order_id IN ({L})) GROUP BY 1,2")}
def pide():
    d = defaultdict(int)
    for w, p, q in sql(f"SELECT coalesce(o.warehouse_id,'{wh}'),i.product_id,i.cantidad FROM sales_order_items i JOIN sales_orders o ON o.id=i.order_id JOIN products p ON p.id=i.product_id AND p.tipo IS DISTINCT FROM 'servicio' WHERE o.id IN ({L})"): d[w, p] += ceil(float(q))
    return d
D = pide(); w0, p0 = max(D, key=D.get); sql(f"UPDATE stock SET cantidad={D[w0, p0] - 3} WHERE warehouse_id='{w0}' AND product_id='{p0}'")
H = existencia(); mano = {p: n - H.get((w, p), 0) for (w, p), n in D.items() if H.get((w, p), 0) < n}; val = pedir("GET", f"/v1/distribuidora/viajes/{V['id']}/validate?company_id={C}", t=T)[1]
ver("faltantes de la carga = pedido menos existencia", mano[p0] == 3 and {f["product_id"]: f["faltante"] for f in val["faltantes"]} == mano, f"{len(mano)} productos con faltante de {len(D)}")
s, r = facturar(); ver("con faltantes no se factura ninguno", s == 400 and nventas() == "0", r["detail"]["mensaje"] if s == 400 else r)
# 2,5 unidades: sale 3 y al anular vuelven 3
sql(f"UPDATE sales_order_items SET cantidad=2.5, total=ceil(2.5*(precio_unitario-coalesce(descuento_unitario,0))) WHERE id='{it}'"); cuadrar(); D = pide()
sql("".join(f"INSERT INTO stock (id,warehouse_id,product_id,cantidad) SELECT gen_random_uuid(),'{w}','{p}',0 WHERE NOT EXISTS (SELECT 1 FROM stock WHERE warehouse_id='{w}' AND product_id='{p}'); UPDATE stock SET cantidad=greatest(cantidad,{n}) WHERE warehouse_id='{w}' AND product_id='{p}';" for (w, p), n in D.items()))
s, r = poner(); H = existencia(); s, F = facturar(); ver("factura el lote entero", s == 200 and len(F["facturas"]) == len(O), F if s != 200 else f"{len(F['facturas'])} facturas por {F['total_facturado']}")
if s == 200:
    Z = existencia(); ver("cada producto baja lo pedido", all(H[k] - Z[k] == n for k, n in D.items()), f"{len(D)} productos")
    venta = sql(f"SELECT sale_id FROM sales_orders WHERE id='{O[0][0]}'")[0][0]; q0 = {(w, p): ceil(float(q)) for w, p, q in sql(f"SELECT coalesce(o.warehouse_id,'{wh}'),i.product_id,i.cantidad FROM sales_order_items i JOIN sales_orders o ON o.id=i.order_id JOIN products p ON p.id=i.product_id AND p.tipo IS DISTINCT FROM 'servicio' WHERE o.id='{O[0][0]}'")}
    s, r = pedir("POST", f"/v1/sales/{venta}/cancel?motivo=ensayo", t=T); A = existencia(); ver("anular 2,5 devuelve las 3 que salieron", s == 200 and all(A[k] - Z[k] == n for k, n in q0.items()), r if s != 200 else {k[1][:8]: (n, A[k] - Z[k]) for k, n in q0.items()})

# --- 07-11
f1 = sql("SELECT id,supplier_id,saldo_pendiente FROM supplier_invoices WHERE saldo_pendiente BETWEEN 1000000 AND 9000000 AND estado='pendiente' ORDER BY saldo_pendiente DESC LIMIT 1")[0]
ficha = lambda p: pedir("GET", f"/v1/purchases/suppliers/{p}/360", t=T)[1]; tot = lambda d: sum(x["saldo_pendiente"] for x in d["invoices"]) if "invoices" in d else sum(x["saldo_pendiente"] for x in next(v for v in d.values() if isinstance(v, list) and v and "saldo_neto_real" in v[0]))
a = ficha(f1[1]); m = int(f1[2]) // 2; s, r = pedir("POST", f"/v1/financial/invoices/{f1[0]}/pay", {"payment_method": "transferencia", "monto": m, "referencia": "ENSAYO-1"}, T); d = ficha(f1[1])
ver("pago parcial: baja el saldo y queda en el extracto", s == 200 and not r["pending_approval"] and tot(a) - tot(d) == m and "ENSAYO-1" in json.dumps(d), r)
f2 = sql("SELECT id,supplier_id,saldo_pendiente FROM supplier_invoices WHERE saldo_pendiente > 10000000 AND estado='pendiente' ORDER BY saldo_pendiente LIMIT 1")[0]; saldo = lambda: int(sql(f"SELECT saldo_pendiente FROM supplier_invoices WHERE id='{f2[0]}'")[0][0])
s, r = pedir("POST", f"/v1/financial/invoices/{f2[0]}/pay", {"payment_method": "transferencia", "monto": int(f2[2])}, T); ver("pago grande espera aprobación", s == 200 and r["pending_approval"] and saldo() == int(f2[2]), r)
ap = f"/v1/financial/ap/approvals/{r['request_id']}/approve"
X = pedir("GET", "/ensayo/entrar?rol=rbac:Compras")[1]["access_token"]; s, r = pedir("POST", ap, t=X); ver("sin permiso no aprueba", s == 403, r)
s, r = pedir("POST", ap, t=T); ver("primera persona", s == 200 and not r["completo"] and saldo() == int(f2[2]), r)
s, r = pedir("POST", ap, t=T); ver("la misma persona no completa", s in (400, 403), r)
G = pedir("GET", "/ensayo/entrar?rol=super_admin")[1]["access_token"]; s, r = pedir("POST", ap, t=G)
ver("la segunda persona completa y recién ahí se paga", s == 200 and r["completo"] and saldo() == 0, r)
print(f"{mal} MAL" if mal else "TODO BIEN")
