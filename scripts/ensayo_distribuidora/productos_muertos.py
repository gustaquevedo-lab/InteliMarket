"""06-18 y 06-19 en la copia de pantallas: detecta una existencia tocada a mano e inactiva productos muertos. Corre en el servidor."""
import json, subprocess, urllib.request as u
B, C = "http://127.0.0.1:8099", "00000000-0000-0000-0000-000000000010"; mal = 0
def h(m, p, t=None, b=None):
    r = u.Request(B + p, method=m, data=json.dumps(b).encode() if b is not None else None, headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + t} if t else {})})
    try: x = u.urlopen(r); return x.status, json.loads(x.read() or "null")
    except u.HTTPError as e: return e.code, e.read().decode()[:220]
def sql(q): return [l.split("|") for l in subprocess.run(["psql", "-h", "127.0.0.1", "-p", "5455", "-U", "intelimarket", "pantallas", "-Atc", q], capture_output=True, text=True, check=True).stdout.splitlines() if l]
def ver(q, ok, d=""):
    global mal; mal += not ok; print("BIEN " if ok else "MAL  ", q, str(d)[:200])
adm, ven = (h("GET", f"/api/ensayo/entrar?rol={r}")[1]["access_token"] for r in ("admin", "vendedor"))
R = "/api/reports/comercial/"
FIN = "(date_trunc('month', current_date) - interval '1 day')::date"
sql(f"""INSERT INTO stock_fotos (company_id, fecha, warehouse_id, product_id, cantidad, costo)
    SELECT '{C}', {FIN}, s.warehouse_id, s.product_id, sum(s.cantidad) - COALESCE(max(m.q), 0), 0 FROM stock s JOIN warehouses w ON w.id = s.warehouse_id
    LEFT JOIN (SELECT warehouse_id, product_id, sum(cantidad) q FROM inventory_movements WHERE created_at >= ({FIN} + 1)::timestamp AT TIME ZONE 'America/Asuncion' GROUP BY 1, 2) m
      ON m.warehouse_id = s.warehouse_id AND m.product_id = s.product_id
    WHERE w.company_id = '{C}' GROUP BY 3, 4 ON CONFLICT DO NOTHING""")
antes = h("GET", R + "stock_kardex", adm)[1]; print("     ", antes["titulo"], len(antes["filas"]), "diferencias")
clave = lambda f: (f["deposito"], f["codigo"])
s = sql(f"SELECT s.id, p.sku FROM stock s JOIN products p ON p.id=s.product_id JOIN warehouses w ON w.id=s.warehouse_id WHERE w.codigo='D1' AND w.company_id='{C}' AND p.sku='101'")[0]
sql(f"UPDATE stock SET cantidad = cantidad + 7 WHERE id='{s[0]}'")
d = {clave(f): f["diferencia"] for f in h("GET", R + "stock_kardex", adm)[1]["filas"]}; a = {clave(f): f["diferencia"] for f in antes["filas"]}
cambio = {k: d.get(k, 0) - a.get(k, 0) for k in d.keys() | a.keys() if d.get(k, 0) != a.get(k, 0)}
sql(f"UPDATE stock SET cantidad = cantidad - 7 WHERE id='{s[0]}'")
ver("encuentra las 7 unidades agregadas a mano, y nada mas", list(cambio.values()) == [7] and list(cambio)[0][1] == "101", cambio)
m = h("GET", R + "sin_movimiento?dias=300", adm)[1]["filas"]; print("     ", len(m), "productos muertos")
vivo = sql("SELECT id FROM products WHERE sku='101'")[0][0]; dos = [m[0]["id"], m[1]["id"]]
r = h("POST", R + "sin_movimiento/inactivar", ven, dict(ids=dos)); ver("un vendedor no puede", r[0] == 403, r)
r = h("POST", R + "sin_movimiento/inactivar", adm, dict(ids=dos + [vivo])); ver("inactiva los dos muertos y saltea el que tiene existencia", r == (200, {"inactivados": 2, "pedidos": 3}), r)
ver("el producto vivo sigue activo", sql(f"SELECT activo FROM products WHERE id='{vivo}'")[0][0] == "t")
ver("salen del listado", len(h("GET", R + "sin_movimiento?dias=300", adm)[1]["filas"]) == len(m) - 2)
sql(f"UPDATE products SET activo=true WHERE id IN ('{dos[0]}','{dos[1]}')")
print(f"{mal} MAL" if mal else "TODO BIEN")
