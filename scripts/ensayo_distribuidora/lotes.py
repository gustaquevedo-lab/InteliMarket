"""06-20 en la copia de pantallas: recibe un lote con vencimiento, traslada una parte, vende mas que el lote y anula. Corre en el servidor."""
import json, subprocess, urllib.request as u
from datetime import date, timedelta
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
# un producto con poca existencia en Central, con otra fila en Santa Rosa y sin lotes
p, sku, hay, prov = sql(f"""SELECT p.id, p.sku, s.cantidad::int, p.supplier_id FROM products p JOIN stock s ON s.product_id=p.id AND s.warehouse_id='{wh}' JOIN stock o ON o.product_id=p.id AND o.warehouse_id='{otro}'
  WHERE p.company_id='{C}' AND p.activo AND p.tipo<>'servicio' AND s.cantidad BETWEEN 5 AND 30 AND p.costo_promedio>1000 AND p.supplier_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM stock_lots l WHERE l.product_id=p.id) ORDER BY p.sku LIMIT 1""")[0]
hay = int(hay); st = lambda w: int(sql(f"SELECT cantidad::int FROM stock WHERE product_id='{p}' AND warehouse_id='{w}'")[0][0])
vence = str(date.today() + timedelta(days=20)); print("     producto", sku, "con", hay, "en Central")
r = h("POST", "/api/v1/purchase-receipts", adm, dict(company_id=C, supplier_id=prov, warehouse_id=wh, items=[dict(product_id=p, cantidad_recibida=20, costo_unitario=2000, lote="ENSAYO1", fecha_vencimiento=vence)]))
ver("recibe 20 con lote y vencimiento", r[0] == 201 and st(wh) == hay + 20, r if r[0] != 201 else "")
lote = lambda: next((x for x in h("GET", f"/api/v1/companies/{C}/inventory/lots/expiries", adm)[1]["lots"] if x["product_id"] == p), {}).get("cantidad_disponible", 0)
ver("se ve en vencimientos a 30 dias", lote() == 20, lote())
n = hay + 8  # sale casi todo: quedan 12 de los 20 del lote
r = h("POST", "/api/v1/inventory/transfers", adm, dict(company_id=C, warehouse_origen_id=wh, warehouse_destino_id=otro, items=[dict(product_id=p, cantidad=n)]))
r2 = h("POST", f"/api/v1/inventory/transfers/{r[1]['id']}/complete", adm) if r[0] == 201 else r
ver("traslada", st(wh) == 12, (r[0], r2[0], st(wh), r2[1] if r2[0] >= 400 else ""))
ver("vencimientos muestra solo lo que quedo", lote() == 12, lote())
sql(f"UPDATE stock SET cantidad = 30 WHERE product_id='{p}' AND warehouse_id='{wh}'")  # existencia sin lote, para vender mas que el lote
cli = sql(f"SELECT id FROM customers WHERE company_id='{C}' AND codigo_legacy='1056'")[0][0]; o0 = st(otro)
def vender(c):
    return h("POST", "/api/v1/sales", adm, dict(company_id=C, warehouse_id=wh, customer_id=cli, condicion="contado", tipo_comprobante="ticket", punto_emision="001",
             items=[dict(product_id=p, cantidad=c, precio_unitario=5000, iva_tasa=10)], payments=[dict(forma_pago="EFECTIVO", monto=5000 * c)]))
r = vender(25); ver("vende 25 (20 del lote y 5 sin lote)", r[0] == 201 and st(wh) == 5, r if r[0] != 201 else "")
if r[0] == 201:
    m = sql(f"SELECT tipo, cantidad::int, costo_unitario::bigint FROM inventory_movements WHERE referencia_id='{r[1]['id']}' ORDER BY tipo"); costo = int(float(sql(f"SELECT costo_unitario FROM sale_items WHERE sale_id='{r[1]['id']}'")[0][0]))
    ver("el kardex baja 25 y lo que no era del lote va al costo de la venta", sum(int(x[1]) for x in m) == -25 and [int(x[2]) for x in m if x[0] == "salida_venta"] == [costo], (m, costo))
    sql(f"UPDATE stock SET cantidad = 30 WHERE product_id='{p}' AND warehouse_id='{wh}'"); sql(f"UPDATE stock_lots SET cantidad_disponible=20, cantidad=20 WHERE product_id='{p}'")
    r = vender(4); a = h("POST", f"/api/v1/sales/{r[1]['id']}/cancel?motivo=ensayo", adm)
    ver("anular una venta toda de lote vuelve a Central", a[0] == 200 and st(wh) == 30 and st(otro) == o0, (a[0], st(wh), st(otro), o0))
print(f"{mal} MAL" if mal else "TODO BIEN")
