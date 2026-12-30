"""03-21 en la copia de pantallas: vender, anular, devolver, pedir, trasladar y dar de baja 2,5 kg. Corre en el servidor."""
import json, subprocess, urllib.request as u
from decimal import Decimal as D
B, C = "http://127.0.0.1:8099", "00000000-0000-0000-0000-000000000010"; mal = 0
def h(m, p, t=None, b=None):
    r = u.Request(B + p, method=m, data=json.dumps(b).encode() if b is not None else None, headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + t} if t else {})})
    try: x = u.urlopen(r); return x.status, json.loads(x.read() or "null")
    except u.HTTPError as e: return e.code, e.read().decode()[:300]
def sql(q): return [l.split("|") for l in subprocess.run(["psql", "-h", "127.0.0.1", "-p", "5455", "-U", "intelimarket", "pantallas", "-Atc", q], capture_output=True, text=True, check=True).stdout.splitlines() if l]
def ver(q, ok, d=""):
    global mal; mal += not ok; print("BIEN " if ok else "MAL  ", q, str(d)[:300])
adm = h("GET", "/api/ensayo/entrar?rol=admin")[1]["access_token"]
wh, otro = (sql(f"SELECT id FROM warehouses WHERE company_id='{C}' AND codigo='{k}'")[0][0] for k in ("D1", "D4"))
p, sku = sql(f"SELECT p.id, p.sku FROM products p JOIN stock s ON s.product_id=p.id AND s.warehouse_id='{wh}' JOIN stock o ON o.product_id=p.id AND o.warehouse_id='{otro}' WHERE p.company_id='{C}' AND p.sku='101'")[0]
sql(f"UPDATE stock SET cantidad=20.75, cantidad_reservada=0 WHERE product_id='{p}' AND warehouse_id='{wh}'"); sql(f"UPDATE stock SET cantidad=3, cantidad_reservada=0 WHERE product_id='{p}' AND warehouse_id='{otro}'"); sql(f"DELETE FROM stock_lots WHERE product_id='{p}'")
hay = lambda w=wh, c="cantidad": D(sql(f"SELECT {c} FROM stock WHERE product_id='{p}' AND warehouse_id='{w}'")[0][0])
kardex = lambda ref: D(sql(f"SELECT COALESCE(sum(cantidad),0) FROM inventory_movements WHERE referencia_id='{ref}'")[0][0])
cli = sql(f"SELECT id FROM customers WHERE company_id='{C}' AND codigo_legacy='1056'")[0][0]
motivo = sql(f"SELECT codigo FROM return_reasons WHERE company_id='{C}' AND activo AND NOT es_descuento LIMIT 1")[0][0]
def vender(c, precio):
    return h("POST", "/api/v1/sales", adm, dict(company_id=C, warehouse_id=wh, customer_id=cli, condicion="contado", tipo_comprobante="ticket", punto_emision="001",
             items=[dict(product_id=p, cantidad=c, precio_unitario=precio, iva_tasa=10)], payments=[dict(forma_pago="EFECTIVO", monto=int(-(-D(str(c)) * precio // 1)))]))
r = vender(2.5, 10001); v = r[1]["id"] if r[0] == 201 else None
ver("vender 2,5 baja 2,5", r[0] == 201 and hay() == D("18.25") and kardex(v) == D("-2.5"), r if r[0] != 201 else hay())
if v:
    ver("el total sigue entero y hacia arriba (2,5 x 10.001 = 25.003)", D(str(r[1]["total"])) == 25003, r[1]["total"])
    asiento = sql(f"SELECT tipo, sum(monto)::bigint, bool_and(monto=trunc(monto)) FROM general_ledger_entries WHERE doc_id='{v}' GROUP BY 1 ORDER BY 1")
    ver("asiento cuadrado y entero", len(asiento) == 2 and asiento[0][1] == asiento[1][1] and all(a[2] == "t" for a in asiento), asiento)
    a = h("POST", f"/api/v1/sales/{v}/cancel?motivo=ensayo", adm); ver("anular vuelve al numero inicial", a[0] == 200 and hay() == D("20.75") and kardex(v) == 0, (a[0], hay(), a[1] if a[0] != 200 else ""))
r = vender(5, 10003); v = r[1]["id"] if r[0] == 201 else None
if v:
    it = sql(f"SELECT id FROM sale_items WHERE sale_id='{v}'")[0][0]
    d = h("POST", "/api/v1/returns", adm, dict(company_id=C, sale_id=v, customer_id=cli, warehouse_id=wh, motivo=motivo, items=[dict(sale_item_id=it, product_id=p, cantidad=2.5, precio_unitario=10003, iva_tasa=10)]))
    a = h("POST", f"/api/v1/returns/{d[1]['id']}/approve", adm, dict(warehouse_id=wh)) if d[0] in (200, 201) else d
    ver("devolver 2,5 de 5 sube 2,5", a[0] == 200 and hay() == D("18.25") and kardex(d[1]["id"]) == D("2.5"), (d[0], a[0], hay(), a[1] if a[0] != 200 else ""))
else: ver("vender 5", False, r)
s0 = hay()
q = h("POST", "/api/v1/sales-orders", adm, dict(company_id=C, customer_id=cli, warehouse_id=wh, condicion="contado", items=[dict(product_id=p, cantidad=1.25, precio_unitario=10000, iva_tasa=10)]))
res = hay(c="cantidad_reservada"); ver("pedir 1,25 reserva 1,25", q[0] in (200, 201) and res == D("1.25"), (q[0], res, q[1] if q[0] > 201 else ""))
if q[0] in (200, 201):
    a = h("POST", f"/api/v1/sales-orders/{q[1]['id']}/status?estado=cancelado&motivo=ensayo", adm); ver("cancelar el pedido suelta la reserva", a[0] == 200 and hay(c="cantidad_reservada") == 0, (a[0], hay(c="cantidad_reservada"), a[1] if a[0] != 200 else ""))
t = h("POST", "/api/v1/inventory/transfers", adm, dict(company_id=C, warehouse_origen_id=wh, warehouse_destino_id=otro, items=[dict(product_id=p, cantidad=0.75)]))
a = h("POST", f"/api/v1/inventory/transfers/{t[1]['id']}/complete", adm) if t[0] == 201 else t
ver("trasladar 0,75", a[0] == 200 and hay() == s0 - D("0.75") and hay(otro) == D("3.75") and hay(c="cantidad_reservada") == 0, (t[0], a[0], hay(), hay(otro), a[1] if a[0] != 200 else ""))
s0 = hay()
m = h("POST", "/api/v1/inventory/movements", adm, dict(company_id=C, warehouse_id=wh, product_id=p, tipo="entrada_ajuste", cantidad=0.35, motivo="ensayo")); ver("movimiento a mano de 0,35", m[0] == 201 and hay() == s0 + D("0.35"), (m[0], hay(), m[1] if m[0] != 201 else ""))
s0 = hay(); prov = sql(f"SELECT supplier_id FROM products WHERE id='{p}'")[0][0]
c = h("POST", "/api/v1/purchase-receipts", adm, dict(company_id=C, supplier_id=prov, warehouse_id=wh, items=[dict(product_id=p, cantidad_recibida=7.125, costo_unitario=2003, lote="DEC1")]))
lote = sql(f"SELECT cantidad_disponible, costo_total::bigint FROM stock_lots WHERE product_id='{p}'"); ver("recibir 7,125 con lote", c[0] == 201 and hay() == s0 + D("7.125") and [D(x[0]) for x in lote] == [D("7.125")], (c[0], hay(), lote, c[1] if c[0] != 201 else ""))
r = vender(2.4, 10009); v = r[1]["id"] if r[0] == 201 else None
ver("vender 2,4 sale del lote", v and D(sql(f"SELECT cantidad_disponible FROM stock_lots WHERE product_id='{p}'")[0][0]) == D("4.725") and kardex(v) == D("-2.4"), r if not v else kardex(v))
if v: h("POST", f"/api/v1/sales/{v}/cancel?motivo=ensayo", adm)
a = h("POST", f"/api/v1/purchase-receipts/{c[1]['id']}/cancel", adm) if c[0] == 201 else c
ver("anular la recepcion vuelve atras", a[0] == 200 and hay() == s0, (a[0], hay(), s0, a[1] if a[0] != 200 else ""))
def firmar(aid):  # en la copia hay una sola sesion de administrador: el que carga y el primero que firma pasan a ser otros
    otros = [x[0] for x in sql("SELECT id FROM users ORDER BY id LIMIT 3")]; sql(f"UPDATE inventory_adjustments SET user_id='{otros[0]}' WHERE id='{aid}'")
    for paso in ("gerencia", "administracion"):
        x = h("POST", f"/api/v1/inventory/adjustments/{aid}/approve-{paso}", adm, dict(comentario="ensayo"))
        if x[0] != 200: break
        if paso == "gerencia": sql(f"UPDATE inventory_adjustments SET aprobado_por_gerencia='{otros[1]}' WHERE id='{aid}'")
    return x
e = h("POST", "/api/v1/inventory/mermas", adm, dict(company_id=C, warehouse_id=wh, product_id=p, cantidad=0.6, motivo="rotura"))
x = firmar(e[1]["id"]) if e[0] == 200 else e
ver("baja de 0,6 con las dos firmas", x[0] == 200 and hay() == s0 - D("0.6"), (e[0], x[0], hay(), x[1] if x[0] != 200 else ""))
z = h("POST", "/api/v1/inventory/physical-sessions", adm, dict(company_id=C, warehouse_id=wh, tipo="parcial", product_ids=[p]))
if z[0] == 201:
    it = h("GET", f"/api/v1/inventory/physical-sessions/{z[1]['id']}", adm)[1]["items"][0]["id"]
    for k in (1, 2): h("PUT", f"/api/v1/inventory/physical-sessions/{z[1]['id']}/items/{it}/count", adm, dict(cantidad=11.111, numero_conteo=k))
    y = h("POST", f"/api/v1/inventory/physical-sessions/{z[1]['id']}/close", adm); x = firmar(y[1]["adjustment_id"]) if y[0] == 200 else y
    ver("contar 11,111 deja 11,111", x[0] == 200 and hay() == D("11.111"), (y[0], x[0], hay(), x[1] if x[0] != 200 else ""))
else: ver("abrir conteo", False, z)
r = vender(float(hay()) + 0.001, 10007); ver("no vende un gramo mas de lo que hay", r[0] in (400, 409, 422) and "nsuficiente" in str(r[1]), r)
f = next((x for x in h("GET", f"/api/v1/warehouses/{wh}/stock", adm)[1] if x["product_id"] == p), {}); ver("el API muestra la fraccion como numero", D(str(f.get("cantidad"))) == hay() and not isinstance(f["cantidad"], str), f.get("cantidad"))
print(f"{mal} MAL" if mal else "TODO BIEN")
