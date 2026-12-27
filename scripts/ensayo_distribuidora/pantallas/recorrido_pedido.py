"""Sobre la copia: un pedido de oficina con actividad se edita hasta pasar el presupuesto, se aprueba, se carga y se factura.
Comprueba retención, presupuesto, saldo por cobrar, vencimiento y stock.  python recorrido_pedido.py PEDIDO_MODELO credito|contado   (en el servidor, con levantar.sh corriendo)"""
import json, subprocess, sys, urllib.error, urllib.request
from datetime import date

B, PED, COND, MAL = "http://127.0.0.1:8099", sys.argv[1], sys.argv[2], []


def sql(q):
    r = subprocess.run(["psql", "-h", "127.0.0.1", "-p", "5455", "-U", "intelimarket", "pantallas", "-AtF|", "-c", q], capture_output=True, text=True)
    if r.returncode: sys.exit(r.stderr)
    return [f.split("|") for f in r.stdout.strip().splitlines()]


def api(metodo, ruta, cuerpo=None):
    r = urllib.request.Request(B + ruta, method=metodo, data=json.dumps(cuerpo).encode() if cuerpo is not None else None,
                               headers={"Authorization": f"Bearer {TOK}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=60) as x: return json.loads(x.read() or "null")
    except urllib.error.HTTPError as e:
        sys.exit(f"HTTP {e.code} {metodo} {ruta}: {e.read().decode()[:600]}")


def ver(que, ok, dato=""):
    print("ok   " if ok else "MAL  ", que, dato)
    if not ok: MAL.append(que)


TOK = json.load(urllib.request.urlopen(B + "/api/ensayo/entrar?rol=admin"))["access_token"]
oid, cia, cli, dep, plazo = sql(f"select id,company_id,customer_id,warehouse_id,plazo_dias from sales_orders where numero='{PED}'")[0]
items = sql(f"select product_id,cantidad,precio_unitario,actividad_id,iva_tasa from sales_order_items where order_id='{oid}'")
act = next(i[3] for i in items if i[3])
antes = int(float(sql(f"select consumido from actividades where id='{act}'")[0][0]))
stock = lambda: {p: int(float(c)) for p, c in sql(f"select product_id,cantidad from stock where warehouse_id='{dep}' and product_id in ({','.join(repr(i[0]) for i in items)})")}
s0 = stock()

sql(f"update actividades set presupuesto=consumido+10000000 where id='{act}'")
lineas = [dict(product_id=i[0], cantidad=i[1], precio_unitario=i[2], actividad_id=i[3] or None, iva_tasa=i[4]) for i in items]
plazo = plazo if COND == "credito" else None
oid = api("POST", "/api/v1/sales-orders", dict(company_id=cia, customer_id=cli, warehouse_id=dep, condicion=COND, plazo_dias=plazo and int(plazo), estado="borrador", items=lineas))["id"]
print("      pedido", sql(f"select numero,estado,retencion_motivo,total from sales_orders where id='{oid}'")[0])
sql(f"update actividades set presupuesto=consumido+1000 where id='{act}'")
o = api("PUT", f"/api/v1/sales-orders/{oid}", {"items": lineas})
ver("editar y pasarse del presupuesto retiene", o["estado"] == "pendiente_aprobacion" and "actividades" in sql(f"select retencion_motivo from sales_orders where id='{oid}'")[0][0], o["estado"])
api("POST", f"/api/v1/sales-orders/{oid}/approve")
ver("aprobado", sql(f"select estado from sales_orders where id='{oid}'")[0][0] == "aprobado")
quien = sql("select id from users where activo and rol='admin' order by id limit 1")[0][0]
v = api("POST", "/api/v1/distribuidora/viajes/", dict(company_id=cia, cobrador_id=quien, despachante_id=quien, patente=sql("select patente from trip_vehicles where activo limit 1")[0][0], fecha=str(date.today()), warehouse_id=dep))
q = f"?company_id={cia}"
api("PATCH", f"/api/v1/distribuidora/viajes/{v['id']}/stops{q}", {"stops": [dict(sales_order_id=oid, customer_id=cli, orden_visita=1)]})
print("      control de carga:", json.dumps(api("GET", f"/api/v1/distribuidora/viajes/{v['id']}/validate{q}"), ensure_ascii=False)[:400])
f = api("POST", f"/api/v1/distribuidora/viajes/{v['id']}/invoice{q}", dict(emitir_sifen=False))
sid = f["facturas"][0]["sale_id"]; print("      factura", f["facturas"])
tot, desc, est = sql(f"select total,(select sum(descuento_monto) from sale_items where sale_id=s.id),estado from sales s where id='{sid}'")[0]
ver("la factura es igual al pedido", float(tot) == float(sql(f"select total from sales_orders where id='{oid}'")[0][0]), tot)
ahora = int(float(sql(f"select consumido from actividades where id='{act}'")[0][0]))
ver("el presupuesto baja lo descontado", ahora - antes == int(float(desc)) > 0, f"{ahora - antes} = {desc}")
ar = sql(f"select monto_original,saldo_pendiente,fecha_vencimiento-(fecha_emision at time zone 'America/Asuncion')::date from accounts_receivable where sale_id='{sid}'")
ver("queda por cobrar con el plazo autorizado" if plazo else "al contado no genera crédito", len(ar) == 1 and float(ar[0][1]) == float(tot) and ar[0][2] == plazo if plazo else not ar, str(ar))
s1 = stock(); ver("sale del stock", all(s0[i[0]] - s1[i[0]] == int(float(i[1])) for i in items), f"{list(s0.values())} -> {list(s1.values())}")
print(sid); sys.exit(f"MAL: {MAL}" if MAL else 0)
