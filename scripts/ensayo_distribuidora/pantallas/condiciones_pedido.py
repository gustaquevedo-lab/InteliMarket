"""01-15, 01-16 y 03-14 sobre la copia, con levantar.sh corriendo:  python condiciones_pedido.py   (en el servidor)
1. pedidos a credito de octubre a diciembre: dias y forma de pago del legacy contra lo que haria InteliMarket, y el vencimiento de sus facturas
2. el vendedor manda pedidos: cliente sin habilitar, plazo mayor, cheque; uno llega hasta la factura y la planilla de caja
3. SIFEN (simulado) rechaza esa factura: aparece con el motivo, se corrige y se reenvia"""
import collections, json, os, subprocess, sys, threading, time, urllib.error, urllib.request, uuid
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
import pymysql
B, MAL, TOK = "http://127.0.0.1:8099", [], {}


def sql(q):
    r = subprocess.run(["psql", "-h", "127.0.0.1", "-p", "5455", "-U", "intelimarket", "pantallas", "-qAtF|", "-c", q], capture_output=True, text=True)
    if r.returncode: sys.exit(r.stderr)
    return [f.split("|") for f in r.stdout.strip().splitlines()]


def api(quien, metodo, ruta, cuerpo=None, error=False):
    r = urllib.request.Request(B + ruta, method=metodo, data=json.dumps(cuerpo).encode() if cuerpo is not None else None, headers={"Authorization": f"Bearer {TOK.get(quien, '')}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=60) as x: return json.loads(x.read() or "null")
    except urllib.error.HTTPError as e:
        d = f"HTTP {e.code} {e.read().decode()[:500]}"
        return d if error else sys.exit(f"{metodo} {ruta}: {d}")


def ver(que, ok, dato=""):
    print("OK   " if ok else "DIFER", que, dato, flush=True)
    if not ok: MAL.append(que)


# 1 ── legacy
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
c.execute("SELECT REF, TRIM(CODICLIE), CODIFUNC, MAX(DIAS), MAX(FECHA) FROM vpedidos WHERE FECHA >= '2026-10-01' AND DIAS > 0 GROUP BY 1,2,3"); ped = c.fetchall()
FORMA = {1: "efectivo", 2: "cheque_dia", 3: "factura_firmada", 4: "cheque_plazo"}
cli = {r[0]: r[1:] for r in sql("SELECT c.codigo_legacy, c.credito_preventa_habilitado, COALESCE(NULLIF(a.dias_plazo,0),15) FROM customers c LEFT JOIN credit_accounts a ON a.customer_id=c.id WHERE c.codigo_legacy IS NOT NULL")}
cred = [p for p in ped if p[3] < 990]; dias = lambda p: 8 if p[3] // 10 == 80 else p[3] // 10   # 803 = 8 dias, factura firmada
n = collections.Counter((dias(p) if p[3] < 990 else "contado", FORMA.get(p[3] % 10)) for p in ped)
print("      pedidos por dias y forma:", dict(n)); ver("toda forma de pago del legacy tiene la suya", all(k[1] for k in n), len(ped))
sin = [p for p in cred if cli.get(p[1], ("f",))[0] != "t"]; ver("pedidos a credito de clientes sin habilitar", not sin, f"{len(sin)} de {len(cred)} {[(p[1], str(p[4])) for p in sin][:6]}")
largo = [p for p in cred if dias(p) > int(cli[p[1]][1])]; print("      con mas dias que los registrados (irian a aprobacion):", len(largo), dict(collections.Counter(dias(p) for p in largo)))
c.execute("SELECT TRIM(IDCLIENTE), IDVENDEDOR, FECHA, DATEDIFF(FECHA_VTO, FECHA) FROM fac_ventas WHERE FECHA >= '2026-10-01' AND IDTIPO_VENTA=2"); fac = collections.defaultdict(list)
for k, v, f, d in c.fetchall(): fac[k, str(v)].append((f, d))
v = collections.Counter(); raros = []
for ref, k, vend, d, f in cred:
    m = [x for x in fac[k, str(vend)] if 0 <= (x[0] - f).days <= 3]
    if not m: v["sin factura en 3 dias"] += 1; continue
    t = 8 if d // 10 == 80 else d // 10; ok = any(x[1] == t for x in m); v["vence a los dias del pedido" if ok else "de 8 dias, el legacy imprime 80" if t == 8 and any(x[1] == 80 for x in m) else "otro vencimiento"] += 1
    if not ok and t != 8: raros.append((k, str(f), t, m[:2]))
print("      facturas de esos pedidos:", dict(v), raros[:4])

# 2 ── el vendedor
CIA = "00000000-0000-0000-0000-000000000010"; q = f"?company_id={CIA}"
fila = sql(f"""SELECT r.funcionario_codigo, c.id, a.dias_plazo, c.codigo_legacy, r.warehouse_id FROM route_customers rc JOIN sales_routes sr ON sr.id=rc.route_id JOIN sales_reps r ON r.user_id=sr.user_id AND r.activo JOIN customers c ON c.id=rc.customer_id
    JOIN credit_accounts a ON a.customer_id=c.id WHERE c.credito_preventa_habilitado AND a.dias_plazo=15 AND upper(a.tipo_credito)='L' AND r.warehouse_id IS NOT NULL ORDER BY c.codigo_legacy LIMIT 1""")[0]
vend, k, _, cod, dep = fila; TOK["v"] = api("", "GET", f"/api/ensayo/vendedor?codigo={vend}")["access_token"]; TOK["a"] = api("", "GET", "/api/ensayo/entrar?rol=admin")["access_token"]
paq = api("v", "GET", "/api/v1/inteliforce/paquete"); yo = paq["clientes"][k]; ver("el celular recibe habilitado y plazo del cliente", (yo["credito"], yo["ficha"]["dias_plazo"]) == (True, 15), (vend, cod))
prod = next(p for p in paq["productos"] if p["stock"] > 50 and p["escalas"].get(str(yo["politica"])) and p["id"] not in yo["especiales"]); precio = prod["escalas"][str(yo["politica"])][0][1]
def pedir(cliente, **x): return api("v", "POST", "/api/v1/inteliforce/orders", dict(customer_id=cliente, items=[dict(product_id=prod["id"], cantidad=2, precio_unitario=precio, iva_tasa=prod["iva_tasa"])], client_op_id=str(uuid.uuid4()), **x), error=True)
o = pedir(k, condicion="credito", forma_pago="efectivo"); ver("a credito con efectivo no entra", "forma de pago" in str(o), o)
o = pedir(k, condicion="credito", plazo_dias=30, forma_pago="factura_firmada"); ver("30 dias con 15 registrados espera aprobacion y dice por que", o["estado"] == "pendiente_aprobacion" and "30 días" in (o["motivo"] or ""), o)
otro = next(i for i, x in paq["clientes"].items() if not x["credito"]); o = pedir(otro, condicion="credito"); ver("cliente sin habilitar espera aprobacion", o["estado"] == "pendiente_aprobacion" and "El vendedor no puede" in (o["motivo"] or ""), o)
s = sql(f"SELECT motivo, detalle->>'mensaje' FROM credit_approval_requests WHERE order_id='{o['id']}'"); ver("esta en la bandeja con el motivo", len(s) == 1 and "El vendedor no puede" in s[0][1], s)
api("a", "PUT", f"/api/v1/credit-accounts/customer/{otro}/preventa?habilitada=true"); o = pedir(otro, condicion="credito"); ver("habilitado desde la oficina ya no es motivo", "El vendedor no puede" not in (o["motivo"] or ""), o)
ver("el vendedor no puede habilitar", "403" in str(api("v", "PUT", f"/api/v1/credit-accounts/customer/{otro}/preventa?habilitada=true", error=True)))
o = pedir(k, condicion="contado", forma_pago="cheque_dia"); ver("contado con cheque al dia", sql(f"SELECT condicion,forma_pago,plazo_dias FROM sales_orders WHERE id='{o['id']}'")[0] == ["contado", "cheque_dia", ""], o)
o = pedir(k, condicion="credito", plazo_dias=15, forma_pago="cheque_plazo"); ver("15 dias con cheque a plazo queda para cargar", o["estado"] == "aprobado" and not o["motivo"], o)
quien = sql("select id from users where activo and rol='admin' order by id limit 1")[0][0]
vj = api("a", "POST", "/api/v1/distribuidora/viajes/", dict(company_id=CIA, cobrador_id=quien, despachante_id=quien, patente=sql("select patente from trip_vehicles where activo limit 1")[0][0], fecha=str(date.today()), warehouse_id=dep))["id"]
api("a", "PATCH", f"/api/v1/distribuidora/viajes/{vj}/stops{q}", {"stops": [dict(sales_order_id=o["id"], customer_id=k, orden_visita=1)]})
f = api("a", "POST", f"/api/v1/distribuidora/viajes/{vj}/invoice{q}", dict(emitir_sifen=False, abrir_caja=True)); sid = f["facturas"][0]["sale_id"]
r = sql(f"SELECT s.condicion, s.fecha_vencimiento-(s.fecha at time zone 'America/Asuncion')::date, a.fecha_vencimiento-(a.fecha_emision at time zone 'America/Asuncion')::date, so.forma_pago FROM sales s JOIN accounts_receivable a ON a.sale_id=s.id JOIN sales_orders so ON so.sale_id=s.id WHERE s.id='{sid}'")
ver("la factura y la cuenta vencen a los 15 dias, con cheque a plazo", r == [["credito", "15", "15", "cheque_plazo"]], r)

# 3 ── SIFEN simulado: misma regla de claves que el servicio real; rechaza la primera vez
vistos, ultimo = {}, {}
class Fe(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        doc = json.loads(self.rfile.read(int(self.headers["content-length"]))); clave = self.headers["idempotency-key"]; ultimo.update(doc)
        if clave not in vistos: i = len(vistos) + 1; vistos[clave] = dict(cdc=str(i) * 44, documentNumber=f"001-001-{i:07d}", qrUrl="http://qr", **(dict(status="REJECTED", error="RUC del receptor inexistente") if i == 1 else dict(status="APPROVED", error=None)))
        b = json.dumps(vistos[clave]).encode(); self.send_response(201); self.send_header("content-type", "application/json"); self.end_headers(); self.wfile.write(b)
h = HTTPServer(("127.0.0.1", 8098), Fe); threading.Thread(target=h.serve_forever, daemon=True).start()
api("a", "PUT", "/api/v1/intelifact/config", dict(enabled=True, service_base_url="http://127.0.0.1:8098", api_key="simulada", timbrado="1", codigo_establecimiento="001", codigo_punto_expedicion="001"))
em = lambda: api("a", "POST", f"/api/v1/intelifact/ventas/{sid}/emitir"); lista = lambda: [x for x in api("a", "GET", "/api/v1/intelifact/ventas/con-problemas") if x["id"] == sid]
r = em(); x = lista(); ver("rechazada: aparece con el motivo", r["sifen_estado"] == "rechazado" and len(x) == 1 and x[0]["error"] == "RUC del receptor inexistente", x); ver("la electronica informa 15 dias de plazo", ultimo.get("creditTermDays") == 15, ultimo.get("creditTermDays"))
if "dejar" in sys.argv: print("queda rechazada para la pantalla; el simulador sigue", flush=True); time.sleep(60)
r = em(); ver("reenviada: aprobada y sale de la lista", r["sifen_estado"] == "aprobado" and not lista(), r); em(); ver("repetir no emite otra", len(vistos) == 2, len(vistos))
print("COMPLETO" if not MAL else f"{len(MAL)} DIFERENCIAS: {MAL}")
