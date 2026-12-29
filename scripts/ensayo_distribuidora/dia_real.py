"""Repite en la COPIA un dia real del legacy y compara resultado por resultado. No toca la base en uso: corta toda conexion que no sea 127.0.0.1:5455.
  python ../dia_real.py cargas dia.json salida.json     pedidos, precios, reserva, carga, orden de carga y factura (fac_resumen del dia)
  python ../dia_real.py cajas  dia.json salida.json     viajes, firmadas, cobros, rendicion y cierre global (el grupo elegido)
Cada parte usa su propia base (ENSAYO_DB) para correr a la vez. Los pedidos se rehacen desde las facturas: el legacy borra el pedido al facturar."""
import asyncio, collections, datetime, json, math, os, re, socket, sys, traceback, uuid
PARTE, ENTRADA, SALIDA = sys.argv[1:4]; BASE = os.getenv("ENSAYO_DB", "intelimarket")
os.environ.update(DATABASE_URL=f"postgresql+asyncpg://intelimarket@127.0.0.1:5455/{BASE}", JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40,
                  APP_ENV="development", APP_DEBUG="false", REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", SUELDOK_API_KEY="")
_c, _g = socket.socket.connect, socket.getaddrinfo
def con(self, a):
    if isinstance(a, tuple) and a[:2] != ("127.0.0.1", 5455): raise OSError(f"ensayo: red bloqueada {a}")
    return _c(self, a)
def gai(h, *a, **k):
    if h not in ("127.0.0.1", None): raise OSError(f"ensayo: red bloqueada {h}")
    return _g(h, *a, **k)
socket.socket.connect, socket.getaddrinfo = con, gai
sys.path.insert(0, ".")
import logging; logging.basicConfig(level=logging.ERROR); logging.getLogger("sqlalchemy").setLevel(logging.CRITICAL)
import httpx
from sqlalchemy import text
from api.src.main import app
from api.src.db import async_session_factory as S
if os.getenv("ENSAYO_PERFIL"):
    import time, atexit
    from sqlalchemy import event
    from sqlalchemy.engine import Engine
    T = collections.defaultdict(lambda: [0, 0.0]); T0 = time.time()
    event.listen(Engine, "before_cursor_execute", lambda c, cu, st, p, x, m: setattr(x, "_t", time.time()))
    def _fin(c, cu, st, p, x, m): t = T[" ".join(st.split())[:210]]; t[0] += 1; t[1] += time.time() - x._t
    event.listen(Engine, "after_cursor_execute", _fin)
    atexit.register(lambda: (print("SQL", round(sum(t[1] for t in T.values()), 1), "de", round(time.time() - T0, 1), "s"), [print(f"SQL {t[1]:6.1f}s {t[0]:6d}x {k}") for k, t in sorted(T.items(), key=lambda x: -x[1][1])[:16]]))
from fastapi import Depends, Request
from api.src.auth.middleware import get_current_user, require_auth
from api.src.db import get_db
from api.src.sales_orders.permisos import exigir_modulo
CID, TID = "00000000-0000-0000-0000-000000000010", "00000000-0000-0000-0000-000000000001"
NS = None
act, U, C = {}, {}, collections.defaultdict(lambda: dict(n=0, mal=[]))   # C: controles
async def quien(request: Request, db=Depends(get_db)):   # el usuario es de mentira, la regla de escritura (11-10) es la verdadera
    await exigir_modulo(db, dict(act), request.method, request.url.path); return dict(act)
app.dependency_overrides[get_current_user] = quien
if require_auth is not get_current_user: app.dependency_overrides[require_auth] = quien
def como(k): act.clear(); act.update(U[k])
def igual(control, im, leg, det=""):
    c = C[control]; c["n"] += 1
    if im != leg: c["mal"].append(f"{det}: InteliMarket {im}, legacy {leg}")
    return im == leg
def cerca(control, im, leg, tol, det=""):
    """Igual salvo el redondeo: la regla del dueno redondea cada linea hacia arriba; el legacy, el total."""
    if im != leg and abs(im - leg) <= tol: C[control + " (con redondeo)"]["n"] += 1; igual(control, leg, leg, det); return True
    return igual(control, im, leg, det)
def partidas(l): return 2 * sum(1 for i in l if i["CANTIDAD"] % 1)   # lineas por peso
def cierto(control, cond, det=""):
    c = C[control]; c["n"] += 1
    if not cond: c["mal"].append(str(det)[:400])
    return bool(cond)
async def q(sql, **p):
    async with S() as db:
        r = await db.execute(text(sql), p); rows = r.fetchall() if r.returns_rows else []; await db.commit(); return rows
def u5(t): return str(uuid.uuid5(NS, t))
def ent(v): return int(math.ceil(round(float(v or 0), 6)))
def grupo(l, k):
    o = collections.OrderedDict()
    for x in l: o.setdefault(k(x), []).append(x)
    return o
def cod(v): return str(v).strip()


async def base():
    global NS
    import re
    NS = uuid.UUID(re.search(r"^NS = uuid\.UUID\([\"'](.+?)[\"']\)", open("scripts/migracion_casa_gonzalito/sync_incremental.py").read(), re.M)[1])
    for k, rol in (("vend", "vendedor"), ("sup", "supervisor"), ("ger", "gerente_comercial"), ("adm", "admin"), ("dir", "super_admin")):
        r = (await q("SELECT id,rol FROM users WHERE rol=:r AND activo ORDER BY id LIMIT 1", r=rol))[0]
        U[k] = dict(id=str(r[0]), sub=str(r[0]), rol=r[1], is_superadmin=False, tenant_id=TID, company_id=CID)


async def stock_para(items):
    """Devuelve al deposito lo que el legacy vendio despues de la foto: la mercaderia estaba el dia que se repite."""
    dem = collections.Counter()
    for i in items: dem[(u5(f"wh:{i['IDDEPOSITO']}"), u5(f"prod:{cod(i['IDPRODUCTOS'])}"))] += float(i["CANTIDAD"] or 0)
    for (w, p), n in dem.items():
        await q("UPDATE stock SET cantidad=GREATEST(cantidad,0)+CAST(:n AS numeric) WHERE warehouse_id=:w AND product_id=:p", n=n, w=w, p=p)
        if not await q("SELECT 1 FROM stock WHERE warehouse_id=:w AND product_id=:p", w=w, p=p):
            await q("INSERT INTO stock(id,warehouse_id,product_id,cantidad,cantidad_reservada) VALUES(gen_random_uuid(),:w,:p,:n,0)", n=n, w=w, p=p)
    return dem


def plazo_pactado(f):
    if f["MODOPAGO"] == 803: return 8   # el celular solo ofrece 8, 15 y 30; el legacy guarda "8 dias" como 803 y le pone 80 al vencimiento
    return (datetime.date.fromisoformat(f["FECHA_VTO"]) - datetime.date.fromisoformat(f["FECHA"])).days


async def pedido(h, fs, its, iva, control):
    """Un pedido por el mismo camino que la oficina. Devuelve el pedido aprobado."""
    f = fs[0]; cred = f["IDTIPO_VENTA"] == 2
    dias = plazo_pactado(f)
    c = dict(company_id=CID, warehouse_id=u5(f"wh:{f['IDDEPOSITO']}"), customer_id=u5(f"cli:{f['IDCLIENTE']}"), condicion="credito" if cred else "contado", vendedor_codigo=cod(f["IDVENDEDOR"]) or None,
             usar_precios_servidor=False, items=[dict(product_id=u5(f"prod:{cod(i['IDPRODUCTOS'])}"), cantidad=i["CANTIDAD"], precio_unitario=i["PRECVENTA"],
             descuento_unitario=i["DESCUENTO"], iva_tasa=iva.get(u5(f"prod:{cod(i['IDPRODUCTOS'])}"), 10)) for i in its])
    if cred: c["plazo_dias"] = dias
    como("adm"); r = await h.post("/api/v1/sales-orders", json=c)
    if cred and r.status_code == 400 and "plazo" in r.text.lower():
        cierto(control + " plazo", False, f"cliente {f['IDCLIENTE']}, {dias} dias: {r.text[:120]}"); c.pop("plazo_dias"); r = await h.post("/api/v1/sales-orders", json=c)
    elif cred:
        cierto(control + " plazo", True)
        reg = await q("SELECT dias_plazo FROM credit_accounts WHERE customer_id=:c", c=c["customer_id"]); reg = (reg[0][0] if reg else 0) or 15
        if r.status_code == 201: igual("plazo mayor al del cliente pide autorizacion", "plazo" in (r.json().get("retencion_motivo") or "") and r.json()["estado"] == "pendiente_aprobacion", dias > reg, f"cliente {f['IDCLIENTE']}, pide {dias}, tiene {reg}")
    if not cierto(control + " creado", r.status_code == 201, f"cliente {f['IDCLIENTE']}: {r.status_code} {r.text[:250]}"): return None
    return r.json()
async def aprobar(h, o):
    e = o["estado"]
    for paso in {"borrador": ("pendiente_aprobacion", "aprobado"), "pendiente_aprobacion": ("aprobado",)}.get(e, ()):
        como("adm"); r = await h.post(f"/api/v1/sales-orders/{o['id']}/status?estado={paso}")
        if r.status_code == 403 and "Director" in r.text: como("dir"); r = await h.post(f"/api/v1/sales-orders/{o['id']}/status?estado={paso}")
        if r.status_code != 200: return cierto("pedido aprobado", False, r.text[:250])
    return cierto("pedido aprobado", True)


async def viaje(h, cuerpo, pedidos):
    V = "/api/v1/distribuidora"; como("sup")
    r = await h.post(RUTA["crear"], json=cuerpo)
    if not cierto("viaje creado", r.status_code == 201, r.text[:250]): return None
    t = r.json()["id"]
    r = await h.patch(RUTA["paradas"].replace("{trip_id}", t), json=dict(stops=[dict(sales_order_id=o["id"], customer_id=o["customer_id"], orden_visita=n) for n, o in enumerate(pedidos, 1)]))
    if not cierto("pedidos en la carga", r.status_code == 200, r.text[:300]): return None
    return r.json()
RUTA = {}


async def cargas(h, D):
    iva = {str(r[0]): float(r[1]) for r in await q("SELECT id,iva_tasa FROM products WHERE iva_tasa IS NOT NULL")}
    prod = {cod(p["CODIGO"]): p for p in D["productos"]}
    ids = {c["IDFACRESUMEN"] for c in D["cargas"]}; F = [f for f in D["facturas"] if f["IDRESUMEN"] in ids]; fid = {f["IDFACVENTAS"] for f in F}
    items = grupo([i for i in D["items"] if i["IDVENTAS"] in fid], lambda i: i["IDVENTAS"])
    # 01-03 precio de lista por cliente
    from api.src.distribuidora.pricing_policy import resolve_customer_product_prices as precios
    pol = {str(r[0]): r[1] for r in await q("SELECT id,precio_politica FROM customers")}; porlista = collections.Counter(); esp = {(str(r[0]), str(r[1])) for r in await q("SELECT r.customer_id, p.id FROM customer_price_rules r JOIN products p ON p.id=r.product_id OR p.linea_id=r.linea_id OR p.supplier_id=r.supplier_id")}; tabla = {cod(p["CODIGO"]): p for p in D["precios"]}
    def medio(p, x):
        t = tabla.get(p, {}); return any(abs(float(t.get(f"PRECIO{n}") or 0) * (100 + float(prod[p]["IMPUESTO"])) / 100 - (x - .5)) < 1e-3 for n in range(1, 8))
    async with S() as db:
        for f in F:
            cant = collections.Counter()
            for i in items[f["IDFACVENTAS"]]: cant[uuid.UUID(u5(f"prod:{cod(i['IDPRODUCTOS'])}"))] += i["CANTIDAD"]
            res = await precios(db, CID, u5(f"cli:{f['IDCLIENTE']}"), cant)
            for i in items[f["IDFACVENTAS"]]:
                l = pol.get(u5(f"cli:{f['IDCLIENTE']}")); x = int(res.get(uuid.UUID(u5(f"prod:{cod(i['IDPRODUCTOS'])}")), 0)); par = x - ent(i["PRECVENTA"]) == 1 and medio(cod(i["IDPRODUCTOS"]), x)
                if par: porlista["mitad"] += 1   # el neto con IVA termina justo en ,5: el legacy redondea al par y la regla del dueno es hacia arriba
                if (u5(f"cli:{f['IDCLIENTE']}"), u5(f"prod:{cod(i['IDPRODUCTOS'])}")) in esp:   # 01-05: el porcentaje va sobre el precio de lista ya entero, hacia arriba las dos veces: hasta 2 Gs. mas
                    cierto("precio especial por cliente", x - ent(i["PRECVENTA"]) in (0, 1, 2), f"factura {f['IDFACVENTAS']} producto {cod(i['IDPRODUCTOS'])}: InteliMarket {x}, legacy {i['PRECVENTA']:g}"); continue
                if x - par != ent(i["PRECVENTA"]) and str(tabla.get(cod(i["IDPRODUCTOS"]), {}).get("FECMOD") or "")[:10] > str(f["FECHA"])[:10]: porlista["despues"] += 1; continue   # el legacy no guarda el precio que tenia ese dia
                if RETOCADOS.get((f["IDFACVENTAS"], cod(i["IDPRODUCTOS"]))) == (x, ent(i["PRECVENTA"])): C["precio rebajado a mano en el legacy (en InteliMarket: descuento con aprobacion)"]["n"] += 1; continue
                igual(f"precio lista {l}", x - par, ent(i["PRECVENTA"]), f"factura {f['IDFACVENTAS']} producto {cod(i['IDPRODUCTOS'])} x{i['CANTIDAD']:g}")
    C["precio con mitad exacta (+1 por la regla de redondeo)"]["n"] = porlista["mitad"]
    if porlista["despues"]: C["precio cambiado en el legacy despues de la venta (no comparable)"]["n"] = porlista["despues"]
    malas = set()   # el propio legacy sumo mal: total distinto de la suma de sus lineas
    for f in F:
        s_ = sum((i["PRECVENTA"] - i["DESCUENTO"]) * i["CANTIDAD"] for i in items[f["IDFACVENTAS"]])
        if abs(s_ - f["MONTO"]) > 5: malas.add(f["IDFACVENTAS"]); C["factura mal sumada en el legacy (se compara contra sus lineas)"]["n"] += 1; f["MONTO"] = ent(s_); [i.update(IMPUESTO=(i["PRECVENTA"] - i["DESCUENTO"]) * i["CANTIDAD"] * float(prod[cod(i["IDPRODUCTOS"])]["IMPUESTO"]) / (100 + float(prod[cod(i["IDPRODUCTOS"])]["IMPUESTO"]))) for i in items[f["IDFACVENTAS"]]]
    dem = await stock_para([i for l in items.values() for i in l])
    foto = {(str(r[0]), str(r[1])): (r[2], r[3]) for r in await q("SELECT warehouse_id,product_id,cantidad::float,cantidad_reservada::float FROM stock")}
    numeros = lambda: q("SELECT (SELECT md5(string_agg(f::text,'' ORDER BY f::text)) FROM punto_emision_secuencias f),(SELECT count(*) FROM sales),(SELECT count(*) FROM inventory_movements)"); num0 = await numeros()
    porcarga = grupo(F, lambda f: f["IDRESUMEN"]); resumen = grupo(D["item_resumen"], lambda i: i["ID_RESUMEN"]); hechos = {}
    for c in D["cargas"]:
        rid = c["IDFACRESUMEN"]; gs = grupo(porcarga[rid], lambda f: (f["IDCLIENTE"], f["MODOPAGO"])); hechos[rid] = []
        if len(gs) != c["PEDIDOS"]: gs = grupo(porcarga[rid], lambda f: f["IDCLIENTE"])
        igual("pedidos por carga", len(gs), c["PEDIDOS"], f"carga {rid}")
        for fs in gs.values():
            its = [i for f in fs for i in items[f["IDFACVENTAS"]]]; o = await pedido(h, fs, its, iva, "pedido")
            if not o: continue
            cerca("total del pedido", int(float(o["total"])), sum(ent(f["MONTO"]) for f in fs), partidas(its), f"carga {rid} cliente {fs[0]['IDCLIENTE']} " + " ".join(f"{cod(i['IDPRODUCTOS'])}:{i['CANTIDAD']}x{i['PRECVENTA']}-{i['DESCUENTO']}" for i in its if i["CANTIDAD"] % 1)); hechos[rid].append((o, fs, its))
    igual("pedir no gasta numeros de factura ni crea ventas ni movimientos (01-01)", [tuple(x) for x in await numeros()], [tuple(x) for x in num0])
    # 01-02 reserva
    ahora = {(str(r[0]), str(r[1])): (r[2], r[3]) for r in await q("SELECT warehouse_id,product_id,cantidad::float,cantidad_reservada::float FROM stock")}
    for k, n in dem.items(): igual("reserva sube lo pedido y el stock no se mueve", (round(ahora[k][0] - foto[k][0], 2), round(ahora[k][1] - foto[k][1], 2)), (0, round(n, 2)), f"producto {k[1][:8]}")
    for c in D["cargas"]:
        rid = c["IDFACRESUMEN"]
        for o, *_ in hechos[rid]: await aprobar(h, o)
        fun = U["vend"]["id"]
        t = await viaje(h, dict(company_id=CID, cobrador_id=fun, patente="REPETIR", fecha=D["fecha"], despachante_id=U["sup"]["id"], warehouse_id=u5(f"wh:{c['DEPOSITO']}"), punto_emision="001"), [o for o, *_ in hechos[rid]])
        if not t: continue
        F_ = porcarga[rid]; tot, tol = sum(ent(f["MONTO"]) for f in F_), partidas([i for f in F_ for i in items[f["IDFACVENTAS"]]])
        cerca("monto de la carga", int(float(t["total_monto"] or 0)), tot, tol, f"carga {rid}")
        cerca("peso de la carga", round(float(t.get("peso_total_kg") or 0), 1), round(float(c["PESO"]), 1), .11, f"carga {rid}")
        r = await h.get(RUTA["romaneo"].replace("{trip_id}", t["id"])); 
        if cierto("orden de carga responde", r.status_code == 200, r.text[:250]):
            im, sec = {}, {}
            for s in r.json()["sectores"]:
                for p in s["productos"]: im[p["product_id"]] = p; sec[p["product_id"]] = s["sector"]
            lg = collections.Counter(); ls = {}
            for i in resumen[rid]: lg[cod(i["IDPRODUCTO"])] += i["CANTIDAD"]; ls[u5(f"prod:{cod(i['IDPRODUCTO'])}")] = cod(i["SECTOR"])
            igual("productos de la carga", len(im), len(lg), f"carga {rid}")
            for p, n in lg.items():
                x = im.get(u5(f"prod:{p}"))
                if not igual("cantidad por producto", x and x["cantidad_total"], n, f"carga {rid} producto {p}"): continue
                cc = int(prod[p]["CANT_CAJA"] or 0) if p in prod else 0; cj = int(n // cc) if cc > 1 else 0
                igual("cajas y unidades por producto", (x["cajas"], round(x["unidades_sueltas"], 2)), (cj, round(n - cj * cc, 2)), f"carga {rid} producto {p} x{n:g}, {cc} por caja")
            a = grupo(sec, lambda p: sec[p]); b = grupo([p for p in ls if p in sec], lambda p: ls[p])
            igual("cortes por sector", sorted(map(sorted, a.values())) == sorted(map(sorted, b.values())), True, f"carga {rid}: {sorted(a)[:4]} contra {sorted(b)[:4]}")
        como("sup"); cu = dict(punto_emision="001", emitir_sifen=False, abrir_caja=True); r = await h.post(RUTA["facturar"].replace("{trip_id}", t["id"]), json=cu)
        if not cierto("carga facturada", r.status_code == 200, f"carga {rid}: {r.text[:300]}"): continue
        cerca("total facturado por carga", r.json()["total_facturado"], tot, tol, f"carga {rid}"); igual("una sola factura por pedido", len(r.json()["facturas"]), len(hechos[rid]), f"carga {rid}, pedido mas largo {max(len(x[2]) for x in hechos[rid])} lineas")
        r2 = await h.post(RUTA["facturar"].replace("{trip_id}", t["id"]), json=cu); cierto("repetir no duplica", r2.status_code == 200 and {x["sale_id"] for x in r2.json()["facturas"]} == {x["sale_id"] for x in r.json()["facturas"]}, r2.text[:200])
        for o, fs, its in hechos[rid]:
            v = (await q("SELECT s.total,s.iva_10,s.iva_5 FROM sales s JOIN sales_orders o ON o.sale_id=s.id WHERE o.id=:o", o=o["id"]))[0]
            cerca("total de cada factura", int(v[0]), sum(ent(f["MONTO"]) for f in fs), partidas(its), f"carga {rid} cliente {fs[0]['IDCLIENTE']}")
            cerca("IVA de cada factura", int((v[1] or 0) + (v[2] or 0)), int(round(sum(i["IMPUESTO"] for i in its))), len(its) + 1, f"carga {rid} cliente {fs[0]['IDCLIENTE']}")
    fin = {(str(r[0]), str(r[1])): (r[2], r[3]) for r in await q("SELECT warehouse_id,product_id,cantidad::float,cantidad_reservada::float FROM stock")}
    for k, n in dem.items(): igual("facturar baja el stock y libera la reserva", (round(foto[k][0] - fin[k][0], 2), round(fin[k][1] - foto[k][1], 2)), (round(n, 2), 0), f"producto {k[1][:8]}")


CLIENTE_CAJA = "cli:3393"   # movimiento no guarda el cliente; el pagaré del 23/12 es de este
CONCEPTO = {"cobros facturas": "cobro", "cobros cheques a plazo": "cobro_cheque_plazo", "cobros cheques devueltos": "cobro_cheque_devuelto", "cobros pagares": "cobro_pagare", "otros ingresos": "otro_ingreso",
            "factura firmada": "credito", "devoluciones": "devolucion", "otros egresos": "gasto", "pagares": "pagare_entregado", "cheques devueltos": "cheque_devuelto", "pagosproveedores": "pago_proveedor", "anticipos/personales": "anticipo"}
def anticipos_de(D, i):
    """Los anticipos reales de la caja, uno por entrega: las cuotas del legacy (Cuota #k de n) se juntan en una linea."""
    r = []
    for x in sorted((x for x in D["funcionarios"] if x["ID_CAJA"] == i and x["IDCONCEPTOS"] == 1), key=lambda x: x["IDCTACTEFUNCIONARIOS"]):
        m = re.search(r"^(.*?)-Cuota #(\d+) de (\d+)", x["OBSERVACION"] or "")
        if m and int(m[2]) > 1: r[-1]["monto"] += ent(x["MONTO"]); continue
        r.append(dict(tipo="anticipo", numero=str(i), concepto=(m[1] if m else x["OBSERVACION"]) or "ANTICIPO", monto=ent(x["MONTO"]), employee_codigo=str(x["IDFUNCIONARIOS"]).strip().lstrip("0"), cuotas=int(m[3]) if m else 1, vencimiento=str(x["FECHAVENCIMIENTO"])[:10]))
    return r


# (factura, producto): (precio de lista, precio cobrado). En diciembre 43 de 46.258 lineas salieron rebajadas 1 %, 6,5 % o 9,1 % a mano; esta es la unica del dia
RETOCADOS = {(3018877, "2941"): (9283, 9190)}


async def nota_de_credito(h, n, its, sid, s, iva, aplicar=None):
    """Una nota de credito real, por el mismo camino que la oficina: se crea, se aprueba y queda en la caja que la rinde."""
    lin, usado = [], collections.Counter()
    ven = await q("SELECT i.id::text,p.sku,i.cantidad FROM sale_items i JOIN products p ON p.id=i.product_id WHERE i.sale_id=:s", s=s)
    for x in its:
        si = next((v for v in ven if cod(v[1]) == cod(x["IDPRODUCTOS"]) and float(v[2]) - usado[v[0]] >= x["CANTIDAD"]), None)
        if si: usado[si[0]] += x["CANTIDAD"]
        pid = u5(f"prod:{cod(x['IDPRODUCTOS'])}"); lin.append(dict(sale_item_id=si and si[0], product_id=pid, cantidad=x["CANTIDAD"], precio_unitario=ent(x["SUBTOTAL"] / x["CANTIDAD"]), iva_tasa=iva.get(pid, 10)))
    det = f"caja {n['ID_CAJA']} nota {n['IDNOTACREDITO']}"; como("adm"); total = ent(n["MONTO"])
    c = dict(company_id=CID, sale_id=s, customer_id=u5(f"cli:{n['IDCLIENTE']}"), motivo=n.get("motivo") or ("acuerdo_comercial" if n["DESCUENTO"] else "no_es_su_pedido"), route_session_id=sid, warehouse_id=u5(f"wh:{n['IDDEPOSITO']}"), user_id=U["adm"]["id"], aplicar_a_sale_id=aplicar)
    c.update(dict(es_descuento=True, tipo="descuento", monto_descuento=total) if n["DESCUENTO"] else dict(items=lin))
    r = await h.post("/api/v1/returns", json=c)
    if not cierto("nota de credito creada", r.status_code == 201, f"{det}: {r.status_code} {r.text[:200]}"): return
    for x in its: await q("UPDATE products SET costo_promedio=:c WHERE id=:p AND CAST(:c AS numeric)>0", c=x["COSTOPROMEDIO"], p=u5(f"prod:{cod(x['IDPRODUCTOS'])}"))
    como("vend"); a = await h.post(f"/api/v1/returns/{r.json()['id']}/approve", json={}); cierto("el vendedor no aprueba la nota", a.status_code == 403, f"{det}: {a.status_code}")
    como("ger"); a = await h.post(f"/api/v1/returns/{r.json()['id']}/approve", json={})
    if cierto("nota de credito aprobada", a.status_code == 200, f"{det}: {a.text[:200]}"): cerca("total de la nota de credito", int(float(a.json()["total"])), total, 2 * len(its), det)


async def comparar_asiento(D, i, sid, tol, tol_costo):
    """09-04/06/08: lo que cada cuenta sube o baja por la caja entera (ventas, notas, cobros y cierre) contra el libro real."""
    lg, im = collections.Counter(), collections.Counter()
    for x in D["libro"]:
        if x["ID_CAJAS"] == i: lg[{"152": "1152"}.get(str(x["IDCODICUENT"]), str(x["IDCODICUENT"]))] += x["MONTO"] * (-1 if x["DH"] else 1)   # 152: 1152 mal tipeada en el legacy
    pend = await q("SELECT doc_tipo,motivo FROM accounting_pending WHERE doc_id IN (SELECT id FROM route_liquidations WHERE route_session_id=:s UNION SELECT id FROM sales WHERE route_session_id=:s UNION SELECT id FROM returns WHERE route_session_id=:s)", s=sid)
    cierto("caja sin asientos pendientes", not pend, f"caja {i}: {[tuple(p) for p in pend][:3]}")
    for k, tp, m in await q("""SELECT a.codigo_legacy,e.tipo,sum(e.monto) FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.doc_id IN (
            SELECT id FROM route_liquidations WHERE route_session_id=:s UNION SELECT id FROM sales WHERE route_session_id=:s UNION SELECT id FROM returns WHERE route_session_id=:s
            UNION SELECT id FROM receivable_payments WHERE route_session_id=:s) GROUP BY 1,2""", s=sid): im[k] += int(m) * (1 if tp == "debe" else -1)
    for k in sorted(set(lg) | set(im) - {"0"}):
        if round(lg[k]) or im[k]:
            cerca("asiento de la caja: costo y mercaderia" if k in ("4233", "1212") else "asiento de la caja por cuenta", im[k], round(lg[k]), tol_costo if k in ("4233", "1212") else tol, f"caja {i} cuenta {k}"); CTA[k] += im[k] - round(lg[k])
CTA, HECHAS = collections.Counter(), set()


async def cajas(h, D):
    prep = os.getenv("ENSAYO_PREPARAR")   # deja UNA caja facturada y repartida, sin rendir, para cargarla por la pantalla (pantallas/flujo_caja.cjs)
    if prep: D["cajas_grupo"] = [c for c in D["cajas_grupo"] if c["IDCAJA"] == int(prep)]; D["cobros"] = []
    iva = {str(r[0]): float(r[1]) for r in await q("SELECT id,iva_tasa FROM products WHERE iva_tasa IS NOT NULL")}
    G = D["cajas_grupo"]; ig = {c["IDCAJA"] for c in G}; F = [f for f in D["facturas"] if f["ID_CAJA"] in ig]; fid = {f["IDFACVENTAS"] for f in F}
    items = grupo([i for i in D["items"] if i["IDVENTAS"] in fid], lambda i: i["IDVENTAS"]); await stock_para([i for l in items.values() for i in l])
    chapa = {c["IDCAMIONES"]: c["CHAPA"] for c in D["camiones"]}; por = lambda k, c: grupo(D[k], lambda x: x[c])
    facs, movs, res, firm, cob = grupo(F, lambda f: f["ID_CAJA"]), por("movimiento", "IDCAJA"), por("rescamion", "IDCAJA"), por("firmadas", "ID_CAJA"), por("cobros", "ID_CAJAS")
    usuarios = [str(r[0]) for r in await q("SELECT id FROM users WHERE activo ORDER BY id")]; assert len(usuarios) >= len(G)
    aut = {u5(f"cli:{f['CODICLIE']}") for f in D["firmantes"]}; im = {str(r[0]) for r in await q("SELECT id FROM customers WHERE factura_firmada_autorizada")}
    igual("lista de clientes que firman", len(im & aut), len(aut), "autorizados"); cierto("lista de clientes que firman", not im - aut, f"{len(im - aut)} de mas")
    # los cobros del grupo ya estaban aplicados en la foto: se devuelve el saldo para volver a cobrarlos
    antes = {}
    for c in D["cobros"]:
        k = u5(f"ar:{c['IDCTAACOBRAR']}"); r = await q("SELECT saldo_pendiente FROM accounts_receivable WHERE id=:k", k=k)
        if r: antes.setdefault(k, int(r[0][0]))
        await q("UPDATE accounts_receivable SET saldo_pendiente=saldo_pendiente+CAST(:m AS int),estado='pendiente' WHERE id=:k", m=ent(c["MONTO"]), k=k)
    # lo mismo con las facturas de proveedor que pagaron estas cajas (09-10)
    pagos, prov = grupo(D["pagos"], lambda x: x["IDCAJA"]), {}
    for x in D["pagos"]:
        k = u5(f"ap:{x['IDCTAPAGAR']}"); r = await q("SELECT saldo_pendiente FROM supplier_invoices WHERE id=:k", k=k)
        if cierto("factura de proveedor del pago", r, f"pago {x['IDPAGOS']}"): prov.setdefault(k, int(r[0][0])); await q("UPDATE supplier_invoices SET saldo_pendiente=saldo_pendiente+CAST(:m AS int),estado='pendiente' WHERE id=:k", m=int(round(x["MONTO"])), k=k)
    tot_v, pactado, nf, notas = {}, {}, {f["NUMFAC"]: f for f in D["numfac"]}, collections.Counter()
    for x in D["notas_firmadas"]: notas[x["IDFACVENTA"]] += ent(x["MONTO"])
    notas_de, inota = por("notas", "ID_CAJA"), grupo(D["items_notas"], lambda x: x["IDNOTACREDITO"])
    liqs, venta, cuentas = [], {}, collections.defaultdict(lambda: collections.Counter())
    primera = next((c["IDCAJA"] for c in G if cob.get(c["IDCAJA"])), None)
    for n, c in enumerate(sorted(G, key=lambda c: c["IDCAJA"] == primera)):   # la que prueba el bloqueo va ultima
        i, cobrador = c["IDCAJA"], usuarios[n]; sid = None
        if facs.get(i):
            os_ = []
            for f in facs[i]:
                o = await pedido(h, [f], items[f["IDFACVENTAS"]], iva, "pedido de caja")
                if o: os_.append((o, f)); await aprobar(h, o)
            rs = res.get(i) or [None]; r0 = rs[0]
            cu = dict(company_id=CID, cobrador_id=cobrador, patente=(chapa.get(r0["IDCAMION"]) or "SIN-CAMION")[:15] if r0 else "SIN-CAMION", fecha=c["FECHA"][:10], despachante_id=U["sup"]["id"], warehouse_id=u5(f"wh:{facs[i][0]['IDDEPOSITO']}"), punto_emision="001",
                      **(dict(chofer_nombre=cod(r0["IDCHOFER"]), ayudante_nombre=cod(r0["IDADJUDANTE"])) if r0 else {}))
            t = await viaje(h, cu, [o for o, _ in os_])
            if not t: continue
            cst = {cod(x["IDPRODUCTOS"]): x["COSTOPROMEDIO"] for f in facs[i] for x in items[f["IDFACVENTAS"]]}   # el costo promedio que habia ese dia
            await q("UPDATE products p SET costo_promedio=x.c FROM unnest(CAST(:i AS uuid[]),CAST(:c AS numeric[])) x(i,c) WHERE p.id=x.i", i=[u5(f"prod:{k}") for k in cst], c=[str(v) for v in cst.values()])
            r = await h.post(RUTA["facturar"].replace("{trip_id}", t["id"]), json=dict(punto_emision="001", emitir_sifen=False, abrir_caja=True))
            if not cierto("carga de la caja facturada", r.status_code == 200, f"caja {i}: {r.text[:300]}"): continue
            sid = r.json()["route_session_id"]
            for o, f in os_: venta[f["NUMFAC"]], tt = (await q("SELECT s.id::text,s.total FROM sales_orders o JOIN sales s ON s.id=o.sale_id WHERE o.id=:o", o=o["id"]))[0]; tot_v[venta[f["NUMFAC"]]] = int(tt); pactado[f["NUMFAC"]] = plazo_pactado(f)
            if r0:
                p = lambda s: s.replace("{trip_id}", t["id"]); a = await h.post(p(RUTA["confirmar"]))
                if a.status_code == 409: cierto("camion con exceso de peso: avisa y deja aceptar", "excede" in a.text); a = await h.post(p(RUTA["confirmar"]) + "&aceptar_exceso=true")
                if cierto("camion acepta la carga", a.status_code == 200, f"caja {i}: {a.text[:200]}"):
                    a = await h.post(p(RUTA["salida"]), json=dict(km_salida=int(r0["KILOMSALIDA"]))); cierto("salida registrada", a.status_code == 200, a.text[:200]); act.clear(); act.update(U["vend"], id=cobrador, sub=cobrador)
                    nfac = {o["id"]: f["NUMFAC"] for o, f in os_}
                    for s in await q("SELECT id,sales_order_id::text FROM trip_stops WHERE trip_id=:t", t=t["id"]):
                        its = await q("SELECT s.id,s.cantidad_asignada,p.sku,o.total/NULLIF(o.cantidad,0) FROM trip_stop_items s JOIN products p ON p.id=s.product_id JOIN sales_order_items o ON o.id=s.sales_order_item_id WHERE s.stop_id=:s", s=s[0]); rec = collections.Counter()
                        # 03-23 (rechazos.sh): lo devuelto de esta factura en la misma caja lo rechaza el cliente al recibir, en vez de cargarlo despues en la oficina
                        mias = [x for x in notas_de.get(i, []) if os.getenv("ENSAYO_RECHAZOS") and not x["DESCUENTO"] and x["NUMFAC"] == nfac.get(s[1])]; lin = [z for x in mias for z in inota[x["IDNOTACREDITO"]]]
                        for z in lin:
                            e = min((v for v in its if cod(v[2]) == cod(z["IDPRODUCTOS"]) and float(v[1]) - rec[v[0]] >= z["CANTIDAD"]), key=lambda v: abs(float(v[3] or 0) - z["SUBTOTAL"] / z["CANTIDAD"]), default=None)
                            if cierto("renglon devuelto encontrado en el reparto", e, f"caja {i} factura {nfac.get(s[1])} {cod(z['IDPRODUCTOS'])}"): rec[e[0]] += z["CANTIDAD"]
                        hay_ = lambda: q("SELECT COALESCE(sum(cantidad),0) FROM stock"); st = (await hay_())[0][0]
                        for z in lin: await q("UPDATE products SET costo_promedio=:c WHERE id=:p AND CAST(:c AS numeric)>0", c=z["COSTOPROMEDIO"], p=u5(f"prod:{cod(z['IDPRODUCTOS'])}"))
                        a = await h.post(p(RUTA["entregar"]).replace("{stop_id}", str(s[0])), json=dict(firmado=True, items=[dict(stop_item_id=str(x[0]), cantidad_entregada=float(x[1]) - rec[x[0]], cantidad_rechazada=rec[x[0]], cantidad_faltante=0) for x in its]))
                        cierto("entrega confirmada", a.status_code == 200, a.text[:200])
                        if mias and a.status_code == 200:
                            det = f"caja {i} factura {nfac[s[1]]:.0f}"; HECHAS.update(x["IDNOTACREDITO"] for x in mias); nc = await q("SELECT r.id,r.total,r.estado,r.route_session_id::text FROM returns r WHERE r.sale_id=:v", v=venta[nfac[s[1]]])
                            igual("el rechazo deja una nota aprobada, de su factura y en su caja", [x[2:] for x in nc], [("aprobado", str(sid))], det); cerca("total de la nota del rechazo", int(sum(x[1] for x in nc)), sum(ent(x["MONTO"]) for x in mias), 2 * len(lin), det)
                            # 04-19: la base de comision suma los renglones negativos de cada vendedor
                            com = await q("SELECT COALESCE(sum(-n.total),0), bool_and(n.vendedor_codigo IS NOT DISTINCT FROM v.vendedor_codigo), max(v.vendedor_codigo) FROM sales v JOIN returns r ON r.sale_id=v.id JOIN notas_credito_debito d ON d.id=r.nota_credito_id LEFT JOIN sales n ON n.numero='NC'||d.numero AND n.company_id=v.company_id AND n.total<0 WHERE v.id=:v", v=venta[nfac[s[1]]])
                            igual("el rechazo resta en la comision del mismo vendedor", (int(com[0][0]), com[0][1], bool(com[0][2])), (int(sum(x[1] for x in nc)), True, True), det)
                            igual("unidades que vuelven al deposito", round(float((await hay_())[0][0] - st), 2), round(sum(z["CANTIDAD"] for z in lin), 2), det)
                            todo = all(float(x[1]) == rec[x[0]] for x in its); igual("estado de la parada", (await q("SELECT estado FROM trip_stops WHERE id=:s", s=s[0]))[0][0], "rechazado_total" if todo else "rechazado_parcial", det)
                    como("sup"); a = await h.post(p(RUTA["llegada"]), json=dict(km_llegada=int(rs[-1]["KILOMLLEGADA"]))); cierto("llegada registrada", a.status_code == 200, a.text[:200])
                    v = (await q("SELECT patente,chofer_nombre,ayudante_nombre,km_salida,km_llegada FROM trips WHERE id=:t", t=t["id"]))[0]
                    igual("camion, chofer, ayudante y km", tuple(v), (cu["patente"], cu["chofer_nombre"], cu["ayudante_nombre"], int(r0["KILOMSALIDA"]), int(rs[-1]["KILOMLLEGADA"])), f"caja {i}")
                cierto("un registro de camion por caja", len({x["IDCAMION"] for x in rs}) == 1, f"caja {i}: el legacy anoto {len(rs)} camiones")
        else:
            como("sup"); r = await h.post("/api/v1/distribuidora/route-sessions", json=dict(company_id=CID, cobrador_id=cobrador, fecha=c["FECHA"][:10], created_by=U["sup"]["id"]))
            if not cierto("caja sin carga abierta", r.status_code == 200, f"caja {i}: {r.text[:200]}"): continue
            sid = r.json()["id"]
        como("adm")
        if prep:
            num = {str(r[0]): r[1] for r in await q("SELECT id,numero FROM sales WHERE route_session_id=:s", s=sid)}; suma = lambda l: sum(ent(m["MONTO"]) if m["MONTO"] > 0 else int(round(m["MONTO"])) for m in l)
            dev = grupo(json.load(open(os.environ["ENSAYO_NOTAS"])), lambda x: x["factura"]); cj = lambda *n: suma(m for m in movs[i] if m["CONCEPTO"].strip().lower() in n)
            json.dump(dict(sesion=sid, fecha=c["FECHA"][:10], firmadas=[dict(factura=num[venta[x["NUMERO"]]], monto=ent(x["MONTO"])) for x in firm.get(i, [])],
                devoluciones=[dict(factura=num[venta[f["NUMFAC"]]], motivo=l[0]["motivo"], items=[dict(sku=cod(x["sku"]), cantidad=x["cantidad"]) for x in l]) for f in facs[i] if (l := dev.get(f["IDFACVENTAS"]))],
                movimientos=[dict(cuenta=str(x["IDCODICUENT"]), concepto=x["CONCEPTO"], monto=ent(x["MONTO"])) for x in D["asientos"] if x["ID_CAJAS"] == i], cheques=[dict(monto=ent(x["VALOR"]), vence=str(x["FECVEN"])[:10]) for x in D["cheques"] if x["ID_CAJA"] == i],
                efectivo=cj("efectivo"), legacy=dict(facturas=cj("mercaderias en transito ventas"), firmadas=cj("factura firmada"), devoluciones=cj("devoluciones"))), open(os.environ["ENSAYO_PLAN"], "w")); return
        falta = {}   # 05-03: facturas a credito firmadas por menos: el cliente uso ahi notas de otras facturas
        for x in firm.get(i, []):
            fx = nf.get(x["NUMERO"])
            if fx and venta.get(x["NUMERO"]) and fx["IDTIPO_VENTA"] == 2: falta[str(x["IDCLIENTES"]).strip(), venta[x["NUMERO"]]] = tot_v[venta[x["NUMERO"]]] - notas[fx["IDFACVENTAS"]] - ent(x["MONTO"])
        for x in [x for x in notas_de.get(i, []) if x["IDNOTACREDITO"] not in HECHAS]:   # 09-06: las 126 notas, 71 de facturas de otra caja
            s = venta.get(x["NUMFAC"]) or u5(f"fac:{x['IDFACVENTA']}")
            if cierto("nota con su factura", await q("SELECT 1 FROM sales WHERE id=:s", s=s), f"caja {i} nota {x['IDNOTACREDITO']}"): 
                ap = None if x["NUMFAC"] in venta and s in tot_v and any(f["NUMFAC"] == x["NUMFAC"] for f in facs.get(i, [])) else next((k for k, m in falta.items() if k[0] == str(x["IDCLIENTE"]).strip() and m >= ent(x["MONTO"])), None)
                if ap: falta[ap] -= ent(x["MONTO"])
                await nota_de_credito(h, x, inota[x["IDNOTACREDITO"]], sid, s, iva, ap and ap[1])
        como("adm")
        for x in firm.get(i, []):   # 05-03
            s = venta.get(x["NUMERO"]); det = f"caja {i} factura {x['NUMERO']:.0f}"
            if not cierto("firmada con su factura", s, det): continue
            ya = await q("SELECT 1 FROM accounts_receivable WHERE sale_id=:s", s=s)
            if not ya:
                r = await h.post(f"/api/v1/companies/{CID}/accounts-receivable/signed-invoices", json=dict(sale_id=s, monto=min(ent(x["MONTO"]), tot_v[s]), route_session_id=sid))
                cierto("firmada aceptada", r.status_code in (200, 201), f"{det}: {r.text[:200]}")
            v = await q("SELECT monto_original,fecha_vencimiento FROM accounts_receivable WHERE sale_id=:s", s=s)
            if v:
                tipo = "de factura a credito" if ya else "de factura contado"
                fx = nf[x["NUMERO"]]; ap = int((await q("SELECT COALESCE(sum(total),0) FROM returns WHERE aplicar_a_sale_id=:s AND estado='aprobado'", s=s))[0][0])
                if ap: cerca("deuda de la firmada con notas de otras facturas", int((await q("SELECT sum(saldo_pendiente) FROM accounts_receivable WHERE sale_id=:s", s=s))[0][0]), ent(x["MONTO"]), partidas(items[fx["IDFACVENTAS"]]), det)
                cerca(f"monto firmado {tipo}", int(v[0][0]) - (notas[fx["IDFACVENTAS"]] if ya else 0) - ap, ent(x["MONTO"]), partidas(items[fx["IDFACVENTAS"]]), det); hoy = (await q("SELECT (now() AT TIME ZONE 'America/Asuncion')::date"))[0][0]
                if ya: ctl, espera = "vencimiento de la firmada al plazo pactado, factura a credito", pactado[x["NUMERO"]]
                else: ctl, espera = "vencimiento de la firmada al plazo del cliente, factura contado", (await q("SELECT COALESCE(NULLIF(max(a.dias_plazo),0),15) FROM credit_accounts a JOIN sales s ON s.customer_id=a.customer_id WHERE s.id=:s", s=s))[0][0]
                igual(ctl, (v[0][1] - hoy).days if v[0][1] else None, espera, f"{det} (dias desde la firma; el legacy pone siempre 15)")
        for x in cob.get(i, []):   # 05-04
            r = await h.post(f"/api/v1/companies/{CID}/accounts-receivable/payments", json=dict(customer_id=u5(f"cli:{x['IDCLIENTES']}"), monto_total=ent(x["MONTO"]), forma_pago="efectivo", route_session_id=sid, cobrador_id=cobrador, allocations=[dict(accounts_receivable_id=u5(f"ar:{x['IDCTAACOBRAR']}"), monto=ent(x["MONTO"]))]))
            cierto("cobro registrado", r.status_code in (200, 201), f"caja {i} cuenta {x['IDCTAACOBRAR']}: {r.status_code} {r.text[:200]}")
        its, tot, snap = [], collections.Counter(), collections.Counter()
        for m in movs.get(i, []):
            k = m["CONCEPTO"].strip().lower(); tot[(m["CONTROL"], k)] += ent(m["MONTO"]) if m["MONTO"] > 0 else int(round(m["MONTO"])); cuentas["legacy"][(m["CONTROL"], m["CONCEPTO"].strip())] += int(round(m["MONTO"]))
            if k in CONCEPTO and CONCEPTO[k] not in ("cobro", "gasto", "otro_ingreso", "pago_proveedor", "anticipo"): its.append(dict(tipo=CONCEPTO[k], numero=str(i), monto=ent(m["MONTO"]), **({"customer_id": u5(CLIENTE_CAJA)} if CONCEPTO[k] in ("pagare_entregado", "cheque_devuelto") else {})))
        its += [dict(tipo="pago_proveedor", numero=str(x["COMPROBANTE"] or i)[:50], concepto=x["CONCEPTO"], monto=int(round(x["MONTO"])), supplier_invoice_id=u5(f"ap:{x['IDCTAPAGAR']}")) for x in pagos.get(i, [])]
        its += anticipos_de(D, i)
        its += [dict(tipo="otro_ingreso" if x["DH"] else "gasto", numero=str(x["NUMERDOC"] or i), concepto=x["CONCEPTO"], monto=ent(x["MONTO"]), account_code=str(x["IDCODICUENT"])) for x in D["asientos"] if x["ID_CAJAS"] == i]
        its += [dict(tipo="cheque", numero=str(x["NOCHEQUE"]), monto=ent(x["VALOR"]), vencimiento=str(x["FECVEN"])[:10], customer_id=u5(f"cli:{x['IDCLIENTES']}")) for x in D["cheques"] if x["ID_CAJA"] == i]
        for x in its: snap[x["tipo"]] += x["monto"]
        for x in its:   # 05-07: ese día Créditos autorizó los cheques a plazo de quien estaba pasado de su límite
            if x["tipo"] == "cheque": await q("INSERT INTO cheque_authorizations(id,company_id,customer_id,numero,monto,estado,autorizado_por,created_at) VALUES(gen_random_uuid(),:c,:k,:n,:m,'pendiente',:u,now())", u=U["ger"]["id"], c=CID, k=x["customer_id"], n=x["numero"], m=x["monto"])
        ef, ch = tot[(0, "efectivo")], tot[(0, "cheques al dia")] + tot[(0, "cheques a plazo")]
        if i == primera:   # 04-15 / 05-22: con una caja abierta con movimientos no se cierra
            como("adm"); r = await h.post("/api/v1/distribuidora/treasury/global-close", json=dict(company_id=CID, fecha=c["FECHA"][:10], sucursal="1", route_liquidation_ids=liqs))
            cierto("con caja abierta con movimientos no cierra", r.status_code == 400 and "abierta" in r.text, f"{r.status_code} {r.text[:200]}")
        como("sup"); A = dict(anticipos=snap["anticipo"], pagares=snap["pagare_entregado"], gastos=snap["gasto"], otros_ingresos=snap["otro_ingreso"], pagos_proveedores=abs(snap["pago_proveedor"]), efectivo_negativo=-min(ef, 0))
        if any(A.values()) or any(x["DESCUENTO"] for x in notas_de.get(i, [])):   # el descuento lo suma el servidor
            r = await h.post(f"/api/v1/distribuidora/route-sessions/{sid}/request-auth", json=A); ok = r.status_code == 200; como("ger")
            if ok: r = await h.post(f"/api/v1/distribuidora/route-session-authorizations/{r.json()['id']}/approve"); ok = r.status_code == 200
            cierto("autorizacion previa", ok, f"caja {i}: {r.text[:200]}")
        como("adm"); r = await h.post(f"/api/v1/distribuidora/route-sessions/{sid}/close", json=dict(efectivo_declarado=ef, cheques_declarado=ch, items=its, diferencia_aprobada_motivo="repeticion"))
        if not cierto("caja cerrada", r.status_code == 200, f"caja {i}: {r.text[:300]}"): continue
        L = r.json(); dl = ef + ch - (sum(v for (k, _), v in tot.items() if k == 1) - sum(v for (k, n_), v in tot.items() if k == 0 and n_ not in ("efectivo", "cheques al dia", "cheques a plazo")))
        tol = partidas([z for f in facs.get(i, []) for z in items[f["IDFACVENTAS"]]]); cerca("diferencia de caja", int(float(L["diferencia"])), dl, tol, f"caja {i}")
        r = (await h.get(f"/api/v1/distribuidora/route-sessions/{sid}")).json()["rendicion"]
        for k, v in dict(facturas="Mercaderias en Transito Ventas", cobros="Cobros Facturas", credito="Factura Firmada", devoluciones="Devoluciones", gastos="Otros Egresos", otros_ingresos="Otros Ingresos", anticipos="Anticipos/Personales", pagos_proveedores="PagosProveedores", cobros_cheques_plazo="Cobros Cheques a Plazo", pagares="Pagares").items():
            cerca("importe por concepto en cada caja", r[k], sum(b for (_, a), b in tot.items() if a == v.lower()), tol, f"caja {i} {v}"); cuentas["im"][v] += r[k]
        cuentas["im"]["Efectivo"] += int(float(L["efectivo_declarado"])); cuentas["im"]["Cheques"] += int(float(L["cheques_declarado"])); como("ger")
        r = await h.post(f"/api/v1/distribuidora/route-liquidations/{L['id']}/authorize")
        if cierto("rendicion autorizada", r.status_code == 200, f"caja {i}: {r.text[:200]}"):
            liqs.append(L["id"]); await comparar_asiento(D, i, sid, tol + len(facs.get(i, [])) + sum(len(items[f["IDFACVENTAS"]]) for f in facs.get(i, [])) + 2 * len(notas_de.get(i, [])),
                # el legacy asienta el costo con decimales y en el renglon guarda el entero: hasta medio Gs. por unidad
                ent(sum(abs(z["CANTIDAD"]) for f in facs.get(i, []) for z in items[f["IDFACVENTAS"]]) / 2 + sum(z["CANTIDAD"] for x in notas_de.get(i, []) for z in inota[x["IDNOTACREDITO"]])))
    hoy_s = {k: int((await q("SELECT saldo_pendiente FROM accounts_receivable WHERE id=:k", k=k))[0][0]) for k in antes}
    for k, v in prov.items(): igual("saldo de la factura de proveedor despues del pago", int((await q("SELECT saldo_pendiente FROM supplier_invoices WHERE id=:k", k=k))[0][0]), v, f"factura {k[:8]}")
    for k, v in antes.items(): igual("saldo de la cuenta despues del cobro", hoy_s[k], v, f"cuenta {k[:8]}")
    lf = sorted((-1 if x["DEBITOCREDITO"] == 0 else 1) * ent(x["MONTO"]) for x in D["funcionarios"] if (x["OBSERVACION"] or "").strip().lower() in ("faltante", "sobrante"))
    igual("faltantes y sobrantes al empleado (sin los de 1 a 5 Gs. del redondeo por peso)", sorted(int(r[0]) for r in await q("SELECT CASE WHEN tipo='faltante' THEN -monto ELSE monto END FROM employee_account_movements WHERE tipo IN ('faltante','sobrante') AND liquidation_id=ANY(CAST(:l AS uuid[])) AND monto>5", l=liqs)), [x for x in lf if abs(x) > 5], "grupo")
    por = lambda filas: sorted(collections.Counter(filas).items())
    igual("anticipos por funcionario, mes y cuota (10-02)", por((r[0], str(r[1]), int(r[2])) for r in await q("SELECT employee_codigo,fecha_vencimiento,monto FROM employee_account_movements WHERE tipo='anticipo' AND liquidation_id=ANY(CAST(:l AS uuid[]))", l=liqs)),
          por((str(x["IDFUNCIONARIOS"]).strip().lstrip("0"), str(x["FECHAVENCIMIENTO"])[:10], ent(x["MONTO"])) for x in D["funcionarios"] if x["IDCONCEPTOS"] == 1), "grupo")
    cierto("todo faltante o sobrante tiene funcionario y mes", not await q("SELECT 1 FROM employee_account_movements WHERE liquidation_id=ANY(CAST(:l AS uuid[])) AND (employee_codigo IS NULL OR periodo_ym IS NULL)", l=liqs), "grupo")
    print("diferencia por cuenta, todas las cajas (Gs.):", {k: v for k, v in CTA.items() if v})
    como("adm"); ba = (await q("SELECT id FROM bank_accounts WHERE company_id=:c AND activo LIMIT 1", c=CID))[0][0]
    for n, x in enumerate(d for d in D["depositos"] if d["TOTALCHEQUES"] + d["TOTALEFECTIVO"] > 0):
        r = await h.post("/api/v1/distribuidora/treasury/bank-deposit", json=dict(company_id=CID, fecha=D["fecha"], bank_account_id=str(ba), bank_name="Interfisa", account_number=str(x["NUMCUENTA"]), monto_efectivo=ent(x["TOTALEFECTIVO"]), monto_cheques=ent(x["TOTALCHEQUES"]), referencia=str(x["NOBOLETA"]), route_liquidation_ids=liqs if n == 0 else [], created_by=U["ger"]["id"]))
        cierto("deposito registrado", r.status_code == 200, r.text[:250])
    r = await h.post("/api/v1/distribuidora/treasury/global-close", json=dict(company_id=CID, fecha=D["fecha"], sucursal="1", route_liquidation_ids=liqs))
    if cierto("cierre global", r.status_code == 200, r.text[:300]):
        g = r.json(); lg = cuentas["legacy"]; igual("cajas del grupo", len(g["route_liquidation_ids"]), len(G), "grupo")
        igual("efectivo del grupo", g["total_efectivo"], lg[(0, "Efectivo")], "grupo"); igual("cheques del grupo", g["total_cheques"], lg[(0, "Cheques al Dia")] + lg[(0, "Cheques a Plazo")], "grupo")
        igual("depositado del grupo", g["total_depositado"], ent(sum(x["TOTALEFECTIVO"] + x["TOTALCHEQUES"] for x in D["depositos"])), "grupo")
        r = await h.post("/api/v1/distribuidora/treasury/global-close", json=dict(company_id=CID, fecha=D["fecha"], sucursal="1", route_liquidation_ids=liqs)); cierto("una caja no entra en dos cierres", r.status_code == 400, r.text[:200])
        for (k, v), m in lg.items():
            if v in cuentas["im"] and v != "Efectivo": cerca("total por concepto del grupo", cuentas["im"][v], m, partidas(D["items"]), v)


async def fijar_stock(w, p, n):
    await q("DELETE FROM stock WHERE warehouse_id=:w AND product_id=:p", w=w, p=p)
    await q("INSERT INTO stock(id,warehouse_id,product_id,cantidad,cantidad_reservada) VALUES(gen_random_uuid(),:w,:p,:n,0)", w=w, p=p, n=n)
async def hay(w, p):
    r = await q("SELECT cantidad,cantidad_reservada FROM stock WHERE warehouse_id=:w AND product_id=:p", w=w, p=p); return tuple(map(float, r[0])) if r else (0, 0)


async def traslados(h, D):
    """Traslados reales entre depositos (06-09): saldo de los dos lados y dos lineas de kardex por producto."""
    for g, its in grupo(D["traslados"], lambda x: x["GRUPO"]).items():
        o, d = u5(f"wh:{its[0]['DEPORIG']}"), u5(f"wh:{its[0]['DEPACT']}"); dem = collections.Counter()
        for i in its: dem[u5(f"prod:{cod(i['CODIPROD'])}")] += int(i["TRANSFERIR"])
        for p, n in dem.items(): await fijar_stock(o, p, n + 7); await fijar_stock(d, p, 3)
        c = dict(company_id=CID, warehouse_origen_id=o, warehouse_destino_id=d, items=[dict(product_id=p, cantidad=n) for p, n in dem.items()])
        como("adm"); r = await h.post("/api/v1/inventory/transfers", json=c)
        if not cierto("traslado creado", r.status_code == 201, f"{g}: {r.status_code} {r.text[:250]}"): continue
        t = r.json()["id"]
        for p, n in dem.items(): igual("traslado pendiente reserva y no mueve", await hay(o, p), (n + 7, n), f"{g} {p}")
        r = await h.post(f"/api/v1/inventory/transfers/{t}/complete")
        if not cierto("traslado completado", r.status_code == 200, f"{g}: {r.status_code} {r.text[:250]}"): continue
        k = collections.defaultdict(list)
        for w, p, n in await q("SELECT warehouse_id,product_id,cantidad FROM inventory_movements WHERE referencia_id=:t", t=t): k[str(p)].append((str(w), int(n)))
        for p, n in dem.items():
            igual("saldo del origen", await hay(o, p), (7, 0), f"{g} {p}"); igual("saldo del destino", await hay(d, p), (n + 3, 0), f"{g} {p}")
            igual("dos lineas de kardex", sorted(k[p]), sorted([(o, -n), (d, n)]), f"{g} {p}")
        r = await h.post(f"/api/v1/inventory/transfers/{t}/complete"); cierto("un traslado no se completa dos veces", r.status_code == 400, r.text[:150])


async def conteos(h, D):
    """Conteos reales (06-07): diferencias, existencia final y asiento contra lo que grabo el legacy."""
    await q("INSERT INTO rbac_permissions(name,description,module) VALUES('inventory:approve_gerencia','x','inventory') ON CONFLICT DO NOTHING")   # la firma del gerente la asigna el dueno: aca solo en la copia
    await q("INSERT INTO rbac_role_permissions(tenant_id,role_id,permission_id) SELECT :t,r.id,p.id FROM rbac_roles r, rbac_permissions p WHERE r.name='Gerente Comercial' AND p.name='inventory:approve_gerencia' ON CONFLICT DO NOTHING", t=TID)
    lg = {a["NUMERDOC"]: (str(a["IDCODICUENT"]), a["MONTO"]) for a in D["asientos"]}
    c = D["conteos"][0]; w = u5(f"wh:{c['DEPOSITO']}"); p = u5(f"prod:{cod(c['CODIPROD'])}"); como("adm")
    r = await h.post("/api/v1/inventory/adjustments", json=dict(company_id=CID, warehouse_id=w, motivo_codigo="conteo_fisico", motivo_detalle="Ajuste manual del ensayo, un producto", items=[dict(product_id=p, cantidad_sistema=5, cantidad_fisica=4)], evidencia_urls=["/static/ensayo.jpg"]))
    cierto("ajuste manual creado", r.status_code == 201, f"{r.status_code} {r.text[:250]}")
    for g, its in grupo(D["conteos"], lambda x: x["IDUNICO"]).items():
        w = u5(f"wh:{its[0]['DEPOSITO']}"); por = {}
        for i in its: por.setdefault(u5(f"prod:{cod(i['CODIPROD'])}"), i)
        for p, i in por.items():
            await fijar_stock(w, p, int(i["STPC"])); await q("UPDATE products SET costo_promedio=:c, activo=true WHERE id=:p", c=ent(i["PP"]), p=p)
        como("adm"); r = await h.post("/api/v1/inventory/physical-sessions", json=dict(company_id=CID, warehouse_id=w, tipo="parcial", product_ids=list(por)))
        if not cierto("conteo creado", r.status_code == 201, f"{g}: {r.status_code} {r.text[:250]}"): continue
        s = r.json()["id"]; items = (await h.get(f"/api/v1/inventory/physical-sessions/{s}")).json()["items"]
        if not igual("productos del conteo", len(items), len(por), g): continue
        async def contar(x):
            for n in (1, 2):
                r = await h.put(f"/api/v1/inventory/physical-sessions/{s}/items/{x['id']}/count", json=dict(cantidad=por[x["product_id"]]["STDEP"], numero_conteo=n))
                if r.status_code != 200: cierto("linea contada", False, f"{g}: {r.status_code} {r.text[:200]}")
        r = await h.post(f"/api/v1/inventory/physical-sessions/{s}/close"); cierto("sin contar todo no cierra", r.status_code == 400, r.text[:150])
        for k in range(0, len(items), 8): await asyncio.gather(*(contar(x) for x in items[k:k + 8]))
        como("adm"); r = await h.post(f"/api/v1/inventory/physical-sessions/{s}/close")
        if not cierto("conteo cerrado", r.status_code == 200, f"{g}: {r.status_code} {r.text[:250]}"): continue
        j = r.json(); igual("productos con diferencia", j["items_con_diferencia"], sum(i["STPC"] != i["STDEP"] for i in por.values()), g)
        if not j["adjustment_id"]: continue
        for k, paso in (("ger", "approve-gerencia"), ("adm", "approve-administracion")):
            como(k); r = await h.post(f"/api/v1/inventory/adjustments/{j['adjustment_id']}/{paso}", json={}); cierto("ajuste " + paso, r.status_code == 200, f"{g}: {r.status_code} {r.text[:250]}")
        for p, i in por.items(): igual("existencia queda en lo contado", (await hay(w, p))[0], int(i["STDEP"]), f"{g} {i['CODIPROD']}")
        a = {(x[0], x[1]): int(x[2]) for x in await q("SELECT a.codigo_legacy,e.tipo,e.monto FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.doc_id=:i", i=j["adjustment_id"])}
        cuenta, monto = lg.get(str(g), (None, 0)); mov = sum(abs(i["STPC"] - i["STDEP"]) for i in por.values())
        exacto = sum((i["STPC"] - i["STDEP"]) * (i["PP"] or 0) for i in por.values())
        igual("regla del legacy: faltante x promedio = asiento", round(exacto), round(monto), g)
        cerca("asiento del conteo", a.get((cuenta, "debe"), 0), round(monto), mov, f"{g} {a}"); igual("contra mercaderias", a.get(("1212", "haber"), 0), a.get((cuenta, "debe"), 0), g)


async def mermas(h, D):
    """06-14, 06-15: las bajas reales de los depositos de vencidos y averiados, producto por producto con las dos firmas, y el tablero antes y despues."""
    await q("INSERT INTO rbac_permissions(name,description,module) VALUES('inventory:approve_gerencia','x','inventory') ON CONFLICT DO NOTHING")
    await q("INSERT INTO rbac_role_permissions(tenant_id,role_id,permission_id) SELECT :t,r.id,p.id FROM rbac_roles r, rbac_permissions p WHERE r.name='Gerente Comercial' AND p.name='inventory:approve_gerencia' ON CONFLICT DO NOTHING", t=TID)
    como("adm"); T = "/api/v1/shrinkage/dashboard"; ceros = lambda d: (d["kpis"]["merma_total_gs"], d["kpis"]["merma_tasa_pct"], sum(x["monto"] for x in d["descomposicion"].values()), d["categorias_criticas"], d["bajas"])
    async def tablero(d, a):
        r = await h.get(T, params=dict(fecha_desde=d, fecha_hasta=a)); return r.json() if cierto("tablero responde", r.status_code == 200, f"{r.status_code} {r.text[:250]}") else None
    igual("tablero sin mermas: todo en cero", ceros(await tablero("2026-08-01", "2026-08-31")), (0, 0, 0, [], []), "agosto")
    lg = {a["NUMERDOC"]: a["MONTO"] for a in D["asientos"] if str(a["IDCODICUENT"]) == "4235"}; gr = {g: i for g, i in grupo(D["conteos"], lambda x: x["IDUNICO"]).items() if str(i[0]["DEPOSITO"]) in ("5", "9", "11")}
    nov = [g for g, i in gr.items() if str(i[0]["FECHA"])[:7] == "2026-11"]; t = await tablero("2026-11-01", "2026-11-30"); print("       bajas de noviembre:", nov, "asientos legacy", [lg.get(str(g)) for g in nov], "tablero", t["kpis"]["merma_total_gs"], t["descomposicion"]["caducidad_vencimiento"])
    cerca("tablero de noviembre = asientos de baja del legacy", t["kpis"]["merma_total_gs"], round(sum(lg.get(str(g), 0) for g in nov)), sum(abs(i["STPC"] - i["STDEP"]) for g in nov for i in gr[g]))
    hoy = str((await q("SELECT (now() AT TIME ZONE 'America/Asuncion')::date"))[0][0]); suma = 0; bajas = 0
    for g, its in gr.items():
        w = u5(f"wh:{its[0]['DEPOSITO']}"); total = 0; mov = 0
        for i in its:
            p = u5(f"prod:{cod(i['CODIPROD'])}"); n = int(i["STPC"] - i["STDEP"]); mov += abs(n)
            if n <= 0: continue
            await fijar_stock(w, p, int(i["STPC"])); await q("UPDATE products SET costo_promedio=:c, activo=true WHERE id=:p", c=ent(i["PP"]), p=p)
            c = dict(company_id=CID, warehouse_id=w, product_id=p, motivo="vencido", cantidad=int(i["STPC"]) + 1); como("adm")
            r = await h.post("/api/v1/inventory/mermas", json=c); cierto("baja mayor al stock rechazada", r.status_code == 400, r.text[:150])
            r = await h.post("/api/v1/inventory/mermas", json=c | dict(cantidad=n))
            if not cierto("baja cargada", r.status_code == 200, f"{g}: {r.status_code} {r.text[:250]}"): continue
            j = r.json(); igual("la baja espera la firma y no descuenta", (j["estado"], (await hay(w, p))[0]), ("pendiente_gerencia", int(i["STPC"])), g)
            r = await h.post(f"/api/v1/inventory/adjustments/{j['id']}/approve-administracion", json={}); cierto("administracion no firma antes que gerencia", r.status_code == 400, r.text[:150])
            for k, paso in (("ger", "approve-gerencia"), ("adm", "approve-administracion")):
                como(k); r = await h.post(f"/api/v1/inventory/adjustments/{j['id']}/{paso}", json={}); cierto("baja " + paso, r.status_code == 200, f"{g}: {r.status_code} {r.text[:250]}")
            igual("existencia despues de la baja", (await hay(w, p))[0], int(i["STDEP"]), f"{g} {i['CODIPROD']}"); bajas += 1
            a = {(x[0], x[1]): int(x[2]) for x in await q("SELECT a.codigo_legacy,e.tipo,e.monto FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.doc_id=:i", i=j["id"])}
            igual("asiento de la baja", a, {("4235", "debe"): n * ent(i["PP"]), ("1212", "haber"): n * ent(i["PP"])} if ent(i["PP"]) else {}, f"{g} {i['CODIPROD']}"); total += a.get(("4235", "debe"), 0)
        exacto = sum((i["STPC"] - i["STDEP"]) * (i["PP"] or 0) for i in its); print("       baja", g, "InteliMarket", total, "al promedio exacto", round(exacto), "asiento legacy", lg.get(str(g)))
        cerca("importe de la baja = asiento del legacy", total, round(lg.get(str(g), 0)), mov, g); suma += total
    como("adm"); t = await tablero(hoy, hoy); igual("tablero de hoy: solo las bajas cargadas", (t["kpis"]["merma_total_gs"], t["descomposicion"]["caducidad_vencimiento"]["monto"], sum(b["total_gs"] for b in t["bajas"]), len(t["bajas"])), (suma, suma, suma, bajas))


async def compras(h, D):
    """Facturas de proveedor reales (07-01/03/07/15/16): carga directa y comparacion de total, IVA, deuda, stock, costo, asiento y libro."""
    como("adm"); por = {k: v for k, v in grupo(D["items"], lambda x: x["ID"]).items()}
    deu = {d["U"]: d for d in D["deudas"]}; cos = grupo(D["costos"], lambda x: x["U"]); asi = grupo(D["asientos"], lambda x: x["NUMERDOC"])
    veces = collections.Counter(str(f["NUMFAC"]) for f in D["facturas"]); tim = {(str(t["IDPROVEEDOR"]), str(t["TIMBRADO"])): t for t in D["timbrados"]}
    libro_im = []; libro_lg = []; tot = collections.Counter(); t_reg = lambda f: tim.get((str(f["IDCODPROV"]), str(f["TIMBRADO"])))
    r = await h.post("/api/v1/financial/invoices", json=dict(company_id=CID, supplier_id=u5(f"prov:{D['facturas'][0]['PROV']}"), numero_factura="solo-total", fecha_emision="2026-12-20", fecha_vencimiento="2026-12-20", total=1000)); cierto("la via vieja, solo con el total, no entra", r.status_code == 400 and "con su detalle" in r.text, f"{r.status_code} {r.text[:200]}")
    await q("DELETE FROM purchase_order_items WHERE purchase_order_id IN (SELECT id FROM purchase_orders WHERE fecha_documento>='2026-10-01')"); await q("DELETE FROM purchase_orders WHERE fecha_documento>='2026-10-01'")
    for f in D["facturas"]:
        its = por[f["ID"]]; sup = u5(f"prov:{f['PROV']}"); w = u5(f"wh:{f['IDDEPOSITO']}"); num = str(f["NUMFAC"]); et = f"{f['ID']} {num}"
        total = round(f["DEXENT"] + f["DGRAB"] + f["IVA"]); aparte = f["TIPOOPER"] == 5; h_ = {c["IDPROD"]: c for c in cos.get(f["U"], [])}
        mov = collections.Counter()
        for i in its:
            if not i["SERVICIO"]: mov[cod(i["IDPRODUCTO"])] += i["CANTIDAD"]
        for p, n in mov.items():
            c = h_.get(p); ex = int(round(float(c["EXISTTOT"]))) if c else 10 ** 5
            await q("UPDATE stock SET cantidad=0 WHERE product_id=:p", p=u5(f"prod:{p}")); await fijar_stock(w, u5(f"prod:{p}"), ex)
            await q("UPDATE products SET costo_promedio=:c, activo=true WHERE id=:p", c=float(c["PREPANT"]) if c else 1000, p=u5(f"prod:{p}"))
        cuerpo = dict(supplier_id=sup, warehouse_id=w, numero_factura=num if veces[num] == 1 else f"{num}-{f['ID']}", timbrado=str(f["TIMBRADO"]), fecha_documento=f["FECHADOC"], fecha_registro=f["FECHA"],
                      tipo_comprobante="nota_credito" if total < 0 else "factura", descuento_aparte=aparte, total_exenta=f["DEXENT"], total_gravada_5=f["GRAB5IC"], total_gravada_10=f["GRAB10IC"],
                      items=[dict(product_id=u5(f"prod:{cod(i['IDPRODUCTO'])}"), cantidad=i["PCANTIDAD"], unidades_empaque=round(i["CANTIDAD"] / i["PCANTIDAD"], 3) if i["PCANTIDAD"] else 1, precio_unitario=i["PPRECIOCOSTO"], total=i["SUBTOTAL"], iva_tasa=i["IMPUESTO"]) for i in its])
        r = await h.post("/api/v1/purchases/direct-invoice", json=cuerpo | dict(total_gravada_10=f["GRAB10IC"] + 100 + len(its), confirmar_timbrado=True)); cierto("con 100 Gs. de diferencia no entra", r.status_code == 400 and ("Descuadre" in r.text or not t_reg(f)), f"{et}: {r.status_code} {r.text[:150]}")
        r = await h.post("/api/v1/purchases/direct-invoice", json=cuerpo | dict(total_exenta=0, total_gravada_5=0, total_gravada_10=0, confirmar_timbrado=True)); cierto("sin totales de cabecera no entra", r.status_code == 400 and ("Faltan los totales" in r.text or not t_reg(f)), f"{et}: {r.status_code} {r.text[:150]}")
        r = await h.post("/api/v1/purchases/direct-invoice", json=cuerpo)
        t = tim.get((str(f["IDCODPROV"]), str(f["TIMBRADO"]))); vencido = not t or t["FIN"] < f["FECHADOC"]
        if not t: C["timbrado que el legacy ya no tiene"]["n"] += 1; continue
        if r.status_code == 400 and "vencido o inactivo" in r.text:
            C["timbrado vencido o de baja: pide confirmar"]["n"] += 1; cuerpo["confirmar_timbrado"] = True; r = await h.post("/api/v1/purchases/direct-invoice", json=cuerpo)
        else: cierto("vencido a la fecha nunca entra sin confirmar", not vencido, et)
        if r.status_code == 400 and "más que la existencia" in r.text:
            C["nota de credito sin existencia: pide confirmar"]["n"] += 1; cuerpo["confirmar_sin_existencia"] = True; r = await h.post("/api/v1/purchases/direct-invoice", json=cuerpo)
        if not cierto("factura registrada", r.status_code == 201, f"{et}: {r.status_code} {r.text[:250]}"): continue
        d = r.json(); igual("total de la factura", d["total"], total, et)
        if veces[num] == 1: r2 = await h.post("/api/v1/purchases/direct-invoice", json=cuerpo); cierto("repetida no entra", r2.status_code == 409, f"{et}: {r2.status_code}")
        x = (await q("SELECT iva_10+iva_5, saldo_pendiente, fecha_vencimiento, purchase_order_id FROM supplier_invoices WHERE id=:i", i=d["id"]))[0]
        cerca("IVA de la factura", int(x[0]), int(f["IVA"]), 1, et); dl = deu.get(f["U"])
        if dl: igual("deuda con el proveedor", (int(x[1]), str(x[2])), (int(dl["MONTO"]), dl["FECHAVEN"]), et)
        igual("lineas guardadas", (await q("SELECT count(*) FROM purchase_order_items WHERE purchase_order_id=:i", i=x[3]))[0][0], len(its), et)
        for p, n in mov.items():
            c = h_.get(p); ex = int(round(float(c["EXISTTOT"]))) if c else 10 ** 5; pid = u5(f"prod:{p}")
            igual("existencia despues de la compra", round((await hay(w, pid))[0], 2), round(ex + n, 2), f"{et} {p}")
            y = (await q("SELECT costo_promedio, ultimo_costo FROM products WHERE id=:p", p=pid))[0]; una = [i for i in its if cod(i["IDPRODUCTO"]) == p]
            if c and len(una) == 1 and n > 0 and n % 1 == 0:   # por kilo: InteliMarket no guarda decimales de existencia
                cerca("costo promedio", float(y[0]), float(c["PPNUEVO"]), 1.5, f"{et} {p}"); cerca("ultimo costo", float(y[1]), float(una[0]["PRECIOCOSTO"]), 1, f"{et} {p}")
        if veces[num] == 1:
            lg = collections.Counter(); im = collections.Counter()
            for a in asi.get(num, []): lg[str(a["IDCODICUENT"])] += a["MONTO"] * (1 if a["DH"] == 0 else -1)
            fe = set()
            for k, tp, m, fa in await q("SELECT a.codigo_legacy,e.tipo,e.monto,e.fecha FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.doc_id=:i", i=d["id"]): im[k] += int(m) * (1 if tp == "debe" else -1); fe.add(str(fa))
            if not lg: C["asiento: sin asiento en el legacy"]["n"] += 1; continue
            mal = {k: (im[k], round(lg[k])) for k in set(im) | set(lg) if abs(im[k] - lg[k]) > (abs(lg[k]) / 5000 if aparte else 5)}   # con bonificacion el legacy redondea el bruto por bulto
            clase = "gasto o servicio" if all(i["SERVICIO"] for i in its) else "bonificacion PARESA" if aparte else "mercaderia"
            if clase == "gasto o servicio": cierto("un gasto no toca mercaderias", not {"1211", "1212"} & set(im), f"{et} {dict(im)}")
            if aparte: cierto("la bonificacion va a descuentos obtenidos", im["1151"] < 0 and "1151" in lg, f"{et} {dict(im)}")
            cierto("asiento por cuenta: " + clase, not mal, f"{et} {f['TIPOOPER']}: (InteliMarket, legacy) {mal}"); igual("mes del asiento", {x[:7] for x in fe}, {a["FECHA"][:7] for a in asi[num]}, et)   # el legacy asienta al cerrar, a veces dias despues
            for k in im: tot[k] += im[k] - lg[k]
    print("diferencia acumulada por cuenta (Gs.):", {k: round(v) for k, v in tot.items() if abs(v) >= 1})


async def recepciones(h, D):
    """Las compras reales de mercaderia por el otro camino (06-03, 07-09, 07-13, 07-20): orden, recepcion, deuda, costo, asiento, y anulacion que deja todo como antes."""
    como("adm"); por = grupo(D["items"], lambda x: x["ID"]); deu = {d["U"]: d for d in D["deudas"]}; cos = grupo(D["costos"], lambda x: x["U"]); asi = grupo(D["asientos"], lambda x: x["NUMERDOC"]); n_ = 0
    for f in D["facturas"]:
        its = por.get(f["ID"], []); total = round(f["DEXENT"] + f["DGRAB"] + f["IVA"]); prods = [u5(f"prod:{cod(i['IDPRODUCTO'])}") for i in its]
        if f["TIPOOPER"] == 5 or total <= 0 or not its or any(i["SERVICIO"] or i["CANTIDAD"] % 1 or i["CANTIDAD"] <= 0 for i in its) or len(set(prods)) < len(prods): continue
        et = f"{f['ID']} {f['NUMFAC']}"; sup = u5(f"prov:{f['PROV']}"); w = u5(f"wh:{f['IDDEPOSITO']}"); h_ = {u5(f"prod:{cod(c['IDPROD'])}"): c for c in cos.get(f["U"], [])}; n_ += 1
        for p, i in zip(prods, its):
            c = h_.get(p); await q("UPDATE stock SET cantidad=0 WHERE product_id=:p", p=p); await fijar_stock(w, p, int(round(float(c["EXISTTOT"]))) if c else 1000)
            await q("UPDATE products SET costo_promedio=:c, ultimo_costo=:c, activo=true WHERE id=:p", c=float(c["PREPANT"]) if c else 1000, p=p); await q("DELETE FROM product_cost_history WHERE product_id=:p", p=p)
        foto = lambda: q("SELECT p.id, ceil(p.costo_promedio), ceil(p.ultimo_costo), (SELECT SUM(cantidad) FROM stock WHERE product_id=p.id) FROM products p WHERE p.id = ANY(CAST(:p AS uuid[])) ORDER BY 1", p=prods); antes = await foto()
        lineas = [dict(product_id=p, cantidad=i["CANTIDAD"], precio_unitario=math.ceil(round(i["SUBTOTAL"] / i["CANTIDAD"], 4)), iva_tasa=i["IMPUESTO"]) for p, i in zip(prods, its)]
        cu = dict(company_id=CID, supplier_id=sup, items=lineas, total_factura_proveedor=total, update_default_supplier=True)
        if n_ == 1: r = await h.post("/api/v1/purchase-orders", json=cu | dict(total_factura_proveedor=total * 2)); cierto("un total que no es redondeo no entra", r.status_code == 400, f"{r.status_code} {r.text[:200]}")
        r = await h.post("/api/v1/purchase-orders", json=cu)
        if not cierto("orden creada", r.status_code == 201, f"{et}: {r.status_code} {r.text[:200]}"): continue
        o = r.json(); igual("total de la orden", int(float(o["total"])), total, et); igual("pedir no cambia costos", await foto(), antes, et)
        r = await h.get(f"/api/v1/purchase-orders/{o['id']}/items"); igual("la orden conserva la tasa de IVA", sorted(int(float(x["iva_tasa"])) for x in r.json()), sorted(i["IMPUESTO"] for i in its), et)
        await h.post(f"/api/v1/purchase-orders/{o['id']}/confirm")
        rec = dict(purchase_order_id=o["id"], warehouse_id=w, proveedor_ref=str(f["NUMFAC"]), items=[dict(product_id=x["product_id"], cantidad_recibida=x["cantidad"], costo_unitario=x["precio_unitario"], lote="L1" if n_ % 2 else None) for x in lineas])
        r = await h.post("/api/v1/purchase-receipts", json=rec)
        if not cierto("recepcion registrada", r.status_code == 201, f"{et}: {r.status_code} {r.text[:200]}"): continue
        rid = r.json()["id"]; inv = await q("SELECT id,total,saldo_pendiente,iva_10+iva_5,fecha_vencimiento=fecha_emision FROM supplier_invoices WHERE receipt_id=:r", r=rid)
        if not igual("una sola deuda", len(inv), 1, et): continue
        inv = inv[0]; igual("deuda con el proveedor", (int(inv[1]), int(inv[2])), (total, int(deu[f["U"]]["MONTO"]) if f["U"] in deu else total), et); cierto("sin plazo vence el mismo dia", inv[4], et); cerca("IVA de la recepcion", int(inv[3]), int(f["IVA"]), sum(int(i["CANTIDAD"]) for i in its) // 11 + len(its), et)
        for x, a in zip(await foto(), antes):
            c = h_.get(str(x[0])); i = its[prods.index(str(x[0]))]; igual("existencia sube en unidades", int(x[3]), int(a[3]) + int(i["CANTIDAD"]), et)
            if c: cerca("costo promedio", int(x[1]), round(float(c["PPNUEVO"])), 2, f"{et} {x[0]}")   # la orden lleva el precio por unidad ya redondeado hacia arriba
        g = {k: int(m) for k, m in await q("SELECT a.codigo_legacy,SUM(CASE WHEN e.tipo='debe' THEN e.monto ELSE -e.monto END) FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.doc_id=:i GROUP BY 1", i=inv[0])}
        lg = collections.Counter()
        for a in asi.get(str(f["NUMFAC"]), []): lg[str(a["IDCODICUENT"])] += a["MONTO"] * (1 if a["DH"] == 0 else -1)
        tol = sum(int(i["CANTIDAD"]) for i in its) // 11 + len(its)
        if lg and sum(1 for y in D["facturas"] if y["NUMFAC"] == f["NUMFAC"]) == 1: mal = {k: (g.get(k, 0), round(lg[k])) for k in set(g) | set(lg) if abs(g.get(k, 0) - lg[k]) > tol}; cierto("asiento por cuenta", not mal, f"{et} {mal}")
        if n_ % 3 == 0:   # con un pago, o con parte ya vendida, no se anula
            await q("UPDATE supplier_invoices SET saldo_pendiente=total-1 WHERE id=:i", i=inv[0]); r = await h.post(f"/api/v1/purchase-receipts/{rid}/cancel"); cierto("con pagos no se anula", r.status_code == 400 and "pagos" in r.text, f"{r.status_code} {r.text[:200]}"); await q("UPDATE supplier_invoices SET saldo_pendiente=total WHERE id=:i", i=inv[0])
            await q("UPDATE stock_lots SET cantidad_disponible=cantidad_disponible-1 WHERE product_id=:p AND referencia LIKE :r", p=prods[0], r="%" + (await q("SELECT numero FROM purchase_receipts WHERE id=:i", i=rid))[0][0]); r = await h.post(f"/api/v1/purchase-receipts/{rid}/cancel"); cierto("con mercaderia ya vendida no se anula", r.status_code == 400 and "ya se vendio" in r.text, f"{r.status_code} {r.text[:200]}")
            await q("UPDATE stock_lots SET cantidad_disponible=cantidad WHERE product_id=:p", p=prods[0])
        r = await h.post(f"/api/v1/purchase-receipts/{rid}/cancel")
        if any(int(a[3]) < 0 for a in antes): cierto("si dejaria existencia negativa no se anula", r.status_code == 400 and "quedan" in r.text, f"{et}: {r.status_code} {r.text[:200]}"); continue
        if not cierto("recepcion anulada", r.status_code == 200, f"{et}: {r.status_code} {r.text[:200]}"): continue
        igual("anular deja existencia y costos como antes", await foto(), antes, et); z = (await q("SELECT estado,saldo_pendiente FROM supplier_invoices WHERE id=:i", i=inv[0]))[0]; igual("anular deja la deuda en cero", (z[0], int(z[1])), ("anulada", 0), et)
        g = await q("SELECT a.codigo_legacy,SUM(CASE WHEN e.tipo='debe' THEN e.monto ELSE -e.monto END) FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.doc_id=:i GROUP BY 1 HAVING SUM(CASE WHEN e.tipo='debe' THEN e.monto ELSE -e.monto END)<>0", i=inv[0]); cierto("anular revierte el asiento", not g, f"{et} {g}")
        igual("kardex de ida y vuelta", int((await q("SELECT COALESCE(SUM(cantidad),0) FROM inventory_movements WHERE referencia_id=:r", r=rid))[0][0]), 0, et); igual("la orden queda para recibir de nuevo", (await q("SELECT estado FROM purchase_orders WHERE id=:i", i=o["id"]))[0][0], "confirmado", et)
    print("       facturas reales por orden y recepcion:", n_)


async def diferencias(h, D):
    """04-09, 04-10, 04-14: las cajas del legacy con diferencia grande, el tope justo, la caja vacia y la lista de liquidaciones de cada dia."""
    B = "/api/v1/distribuidora"; cob = U["vend"]["id"]; codigo = lambda c: q("UPDATE employees SET user_id=CASE WHEN codigo=:k THEN CAST(:u AS uuid) END WHERE codigo=:k OR user_id=:u", k=c, u=cob)
    await q("UPDATE sales_reps SET user_id=NULL WHERE user_id=:u", u=cob)
    async def abrir(fecha):
        como("sup"); r = await h.post(f"{B}/route-sessions", json=dict(company_id=CID, cobrador_id=cob, fecha=fecha, created_by=U["sup"]["id"])); assert r.status_code == 200, r.text; return r.json()["id"]
    async def cerrar(quien, sid, ef, ch, its, motivo=None):
        como(quien); return await h.post(f"{B}/route-sessions/{sid}/close", json=dict(efectivo_declarado=ef, cheques_declarado=ch, items=its, diferencia_aprobada_motivo=motivo))
    venta = (await q("SELECT id FROM sales WHERE condicion='contado' AND estado<>'anulado' AND route_session_id IS NULL LIMIT 1"))[0][0]
    for c in D["cajas"]:
        det = f"caja {c['caja']}"; m = {(k, n): v for k, n, v in c["mov"]}; g = lambda *n: sum(m.get((0, x), 0) for x in n); sid = await abrir(c["fecha"]); await codigo(c["cobrador"])
        fac = m.get((1, "mercaderias en transito ventas"), 0); await q("UPDATE sales SET route_session_id=NULL WHERE id=:v", v=venta)
        if fac: await q("UPDATE sales SET route_session_id=:s,total=:t WHERE id=:v", s=sid, t=fac, v=venta)
        its = [dict(tipo=t, numero=str(c["caja"]), monto=m[k, n], account_code="4213" if t in ("gasto", "otro_ingreso") else None, **(dict(employee_codigo=c["cobrador"], cuotas=4, vencimiento="2027-01-15") if t == "anticipo" else {}))
               for (k, n), t in {(0, "otros egresos"): "gasto", (1, "otros ingresos"): "otro_ingreso", (0, "anticipos/personales"): "anticipo", (0, "factura firmada"): "credito", (0, "devoluciones"): "devolucion"}.items() if m.get((k, n))]
        s_ = lambda t: sum(x["monto"] for x in its if x["tipo"] == t); A = dict(gastos=s_("gasto"), otros_ingresos=s_("otro_ingreso"), anticipos=s_("anticipo")); ef, ch = g("efectivo"), g("cheques al dia", "cheques a plazo")
        r = await cerrar("adm", sid, ef, ch, its, "x"); cierto("sin autorizacion previa no cierra", r.status_code == 400 and "autorización previa" in r.text, f"{det}: {r.text[:200]}")
        for cambio in (1, 0):
            como("sup"); r = await h.post(f"{B}/route-sessions/{sid}/request-auth", json=A | dict(gastos=A["gastos"] + cambio)); como("ger"); r = await h.post(f"{B}/route-session-authorizations/{r.json()['id']}/approve"); cierto("la aprueba otra persona", r.status_code == 200, r.text[:200])
            if cambio: r = await cerrar("adm", sid, ef, ch, its, "x"); cierto("con el monto cambiado tampoco", r.status_code == 400 and "ya no concuerda" in r.text, f"{det}: {r.text[:200]}")
        r = await cerrar("sup", sid, ef, ch, its); cierto("diferencia mayor al tope: pide aprobacion", r.status_code == 400 and "supera el límite" in r.text, f"{det}: {r.text[:200]}")
        r = await cerrar("sup", sid, ef, ch, its, "yo mismo"); cierto("no alcanza con el supervisor", r.status_code == 403 and "No tienes permiso" not in r.text, f"{det}: {r.text[:200]}")
        r = await cerrar("adm", sid, ef, ch, its, "aprobada"); 
        if not cierto("la cierra el administrador (al gerente le falta el permiso de operar la caja)", r.status_code == 200, f"{det}: {r.text[:250]}"): continue
        igual("diferencia de la caja", int(float(r.json()["diferencia"])), c["dif"], det); como("ger"); r = await h.post(f"{B}/route-liquidations/{r.json()['id']}/authorize"); cierto("autorizada", r.status_code == 200, f"{det}: {r.text[:200]}")
        igual("faltante o sobrante al mismo funcionario", [tuple(x) for x in await q("SELECT employee_codigo, tipo, CAST(monto AS bigint) FROM employee_account_movements WHERE route_session_id=:s AND tipo IN ('faltante','sobrante')", s=sid)], [(c["cobrador"], o.lower(), v) for o, v in c["cta"]], det)
        print("      ", det, "diferencia", c["dif"], c["cta"])
    sid = await abrir("2026-12-23"); r = await cerrar("sup", sid, 100001, 0, []); cierto("100.001 pide aprobacion", r.status_code == 400, r.text[:200]); r = await cerrar("sup", sid, 100000, 0, []); cierto("100.000 cierra", r.status_code == 200, r.text[:200])
    sid = await abrir("2026-12-23"); r = await cerrar("sup", sid, 0, 0, []); cierto("caja vacia no cierra", r.status_code == 400 and "no tiene movimientos" in r.text, r.text[:200]); r = await cerrar("adm", sid, 0, 0, [], "sin uso"); cierto("caja vacia la cierra el administrador", r.status_code == 200, r.text[:200])
    sid = await abrir("2026-12-23"); await q("UPDATE employees SET user_id=NULL WHERE user_id=:u", u=cob); await q("UPDATE sales SET route_session_id=:s,total=5000 WHERE id=:v", s=sid, v=venta); r = await cerrar("adm", sid, 0, 0, [], "x"); cierto("faltante de quien no esta en el padron no cierra", r.status_code == 400 and "padrón" in r.text, r.text[:200])
    como("ger"); dias = await q("SELECT s.fecha, COUNT(*) FROM route_liquidations l JOIN route_sessions s ON s.id=l.route_session_id WHERE s.company_id=:c AND s.fecha>='2026-12-01' GROUP BY 1 ORDER BY 1", c=CID)
    for f, n in dias: igual("liquidaciones que muestra la pantalla cada dia de diciembre", sum(1 for x in (await h.get(f"{B}/route-sessions", params=dict(company_id=CID, fecha=str(f)))).json() if x["liquidation"]), n, str(f))
    print("       dias", len(dias), "liquidaciones", sum(n for _, n in dias)); p = (await h.get(f"{B}/route-sessions/pending-authorizations", params=dict(company_id=CID))).json()
    igual("bandeja de pendientes", (len(p["pending_liquidations"]), len(p["preclose_authorizations"])), tuple((await q("SELECT (SELECT COUNT(*) FROM route_liquidations l JOIN route_sessions s ON s.id=l.route_session_id WHERE l.estado='pendiente' AND s.company_id=:c),(SELECT COUNT(*) FROM route_session_authorizations WHERE estado='pendiente')", c=CID))[0]))


async def retenciones(h, D):
    """09-11: las cajas reales sin carga que pagaron a proveedores reteniendo IVA: el monto que propone la pantalla y el asiento, contra el legacy."""
    B = "/api/v1/distribuidora"; cob = [str(r[0]) for r in await q("SELECT id FROM users WHERE activo ORDER BY id")]; tot = collections.Counter()
    await q("UPDATE supplier_invoices SET saldo_pendiente=0, estado='pagada' WHERE saldo_pendiente<>0")
    for n, c in enumerate(D["cajas"]):
        i = c["caja"]; det = f"caja {i}"; its = []
        for f in c["pagos"]:
            await q("UPDATE supplier_invoices SET saldo_pendiente=CAST(:m AS numeric), estado='pendiente', bloqueada_para_pago=false, moneda='PYG', iva_10=CAST(:a AS numeric), iva_5=CAST(:b AS numeric) WHERE id=:i", m=f["monto"], a=f["iva_10"], b=f["iva_5"], i=u5(f"ap:{f['id']}"))
        como("sup"); por = {f["id"]: f for f in (await h.get(f"{B}/facturas-por-pagar")).json()}; prop = []
        for f in c["pagos"]:
            x = por.get(u5(f"ap:{f['id']}"))
            if not cierto("la factura aparece por pagar", bool(x), f"{det} {f}"): continue
            its.append(dict(tipo="pago_proveedor", numero=str(x["numero"]), monto=f["monto"], supplier_invoice_id=x["id"]))
            if x["retencion"] and x["retencion"]["monto"]: prop.append(x["retencion"]["monto"]); igual("cuenta de la retencion", x["retencion"]["cuenta"], "2132", det)
        for m in c["retenido"]:
            tot["retenciones"] += 1; tot["monto"] += m
            if any(abs(m - x) <= 1 for x in prop): tot["igual a una factura"] += 1
            elif abs(m - sum(prop)) <= len(prop): tot["igual a la suma de las facturas"] += 1
            else: tot["otro monto"] += 1; OTROS.append((i, m, prop[:6], c["conceptos"][:2]))
        its += [dict(tipo="otro_ingreso" if x["dh"] else "gasto", numero=str(i), monto=x["monto"], account_code=x["cuenta"]) for x in c["lineas"]] + c["anticipos"]
        r = await h.post(f"{B}/route-sessions", json=dict(company_id=CID, cobrador_id=cob[n % len(cob)], fecha=c["fecha"], created_by=U["sup"]["id"])); sid = r.json()["id"]; s_ = lambda t: sum(x["monto"] for x in its if x["tipo"] == t)
        r = await h.post(f"{B}/route-sessions/{sid}/request-auth", json=dict(gastos=s_("gasto"), otros_ingresos=s_("otro_ingreso"), anticipos=s_("anticipo"), pagos_proveedores=abs(s_("pago_proveedor")))); como("ger"); await h.post(f"{B}/route-session-authorizations/{r.json()['id']}/approve")
        como("adm"); r = await h.post(f"{B}/route-sessions/{sid}/close", json=dict(efectivo_declarado=c["efectivo"], cheques_declarado=c["cheques"], items=its, diferencia_aprobada_motivo="ensayo"))
        if not cierto("caja cerrada", r.status_code == 200, f"{det}: {r.text[:250]}"): continue
        como("ger"); r = await h.post(f"{B}/route-liquidations/{r.json()['id']}/authorize")
        if not cierto("caja autorizada", r.status_code == 200, f"{det}: {r.text[:250]}"): continue
        im = {k: int(m) for k, m in await q("SELECT a.codigo_legacy,SUM(CASE WHEN e.tipo='debe' THEN e.monto ELSE -e.monto END) FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.doc_id IN (SELECT id FROM route_liquidations WHERE route_session_id=:s) GROUP BY 1", s=sid) if m}
        mal = {k: (im.get(k, 0), v) for k in {*im, *c["libro"]} if im.get(k, 0) != (v := c["libro"].get(k, 0))}; cierto("asiento de la caja igual cuenta por cuenta", not mal, f"{det}: (InteliMarket, legacy) {mal}")
        igual("saldo de las facturas pagadas", (await q("SELECT COALESCE(SUM(saldo_pendiente),0) FROM supplier_invoices WHERE id = ANY(CAST(:i AS uuid[]))", i=[u5(f"ap:{f['id']}") for f in c["pagos"]]))[0][0], 0, det)
    print("      ", dict(tot)); [print("       otro monto:", *x) for x in OTROS[:25]]
OTROS = []


async def notas(h, D):
    """03-18, 03-20, 03-21: el informe por motivo de 2026 y las cajas reales con descuentos: autorizacion, devoluciones y existencia."""
    B = "/api/v1/distribuidora"; como("adm"); r = await h.get("/api/v1/returns/motivos/catalogo"); cat = {m["codigo"]: m for m in r.json()}
    igual("motivos con su marca", {(m["codigo"], m["es_descuento"]) for m in cat.values()}, {(c, bool(d)) for c, d in D["motivos"]})
    r = await h.get("/api/v1/returns/por-motivo", params=dict(desde="2026-01-01", hasta=D["hasta"])); im = {(x["codigo"], x["es_descuento"]): (x["cantidad"], int(x["total"])) for x in r.json()}
    lg = {(c, bool(d)): (n, m) for c, d, n, m in D["informe"]}
    for k in sorted({*im, *lg}): igual("informe por motivo: cantidad", im.get(k, (0, 0))[0], lg.get(k, (0, 0))[0], str(k)); cerca("informe por motivo: monto", im.get(k, (0, 0))[1], lg.get(k, (0, 0))[1], 5, str(k))
    print("       notas de 2026: InteliMarket", sum(v[0] for v in im.values()), sum(v[1] for v in im.values()), "legacy", sum(v[0] for v in lg.values()), sum(v[1] for v in lg.values()))
    iva = {str(x[0]): float(x[1]) for x in await q("SELECT id,iva_tasa FROM products WHERE iva_tasa IS NOT NULL")}
    cob = [str(x[0]) for x in await q("SELECT id FROM users WHERE activo ORDER BY id")]; tot = collections.Counter()
    fac = [u5(f"fac:{n['IDFACVENTA']}") for c in D["cajas"] for n in c["notas"]]
    await q("DELETE FROM return_items WHERE return_id IN (SELECT id FROM returns WHERE sale_id = ANY(CAST(:f AS uuid[])))", f=fac); await q("DELETE FROM returns WHERE sale_id = ANY(CAST(:f AS uuid[]))", f=fac)
    n = D["cajas"][0]["notas"][0]; como("adm")
    for m, d in (("otro", False), ("acuerdo_comercial", False), ("no_es_su_pedido", True)):
        r = await h.post("/api/v1/returns", json=dict(company_id=CID, sale_id=u5(f"fac:{n['IDFACVENTA']}"), motivo=m, **(dict(es_descuento=True, monto_descuento=1000) if d else dict(items=[])))); cierto("motivo que no corresponde se rechaza", r.status_code == 400, f"{m} {d}: {r.status_code} {r.text[:120]}")
    for k, c in enumerate(D["cajas"]):
        i = c["caja"]; det = f"caja {i}"; como("sup"); r = await h.post(f"{B}/route-sessions", json=dict(company_id=CID, cobrador_id=cob[0], fecha=str(datetime.date(2027, 1, 1) + datetime.timedelta(days=k)), created_by=U["sup"]["id"])); sid = r.json()["id"]
        ventas = sorted({u5(f"fac:{n['IDFACVENTA']}") for n in c["notas"]})
        await q("UPDATE sales SET route_session_id=:s, condicion='contado', estado='completado' WHERE id = ANY(CAST(:v AS uuid[]))", s=sid, v=ventas)
        await q("UPDATE accounts_receivable SET saldo_pendiente=0 WHERE sale_id = ANY(CAST(:v AS uuid[]))", v=ventas)
        fisicas = [n for n in c["notas"] if not n["DESCUENTO"]]; desc = [n for n in c["notas"] if n["DESCUENTO"]]
        async def hay(): return (await q("SELECT COALESCE(SUM(cantidad),0) FROM stock"))[0][0]
        a = await hay()
        for n in fisicas: await nota_de_credito(h, n, n["items"], sid, u5(f"fac:{n['IDFACVENTA']}"), iva)
        igual("unidades que volvieron a la existencia", round(float(await hay() - a), 2), round(sum(x["CANTIDAD"] for n in fisicas for x in n["items"]), 2), det)
        for n in desc[:-1]: await nota_de_credito(h, n, [], sid, u5(f"fac:{n['IDFACVENTA']}"), iva)
        parcial = sum(ent(n["MONTO"]) for n in desc[:-1])
        async def autorizar():
            como("sup"); r = await h.post(f"{B}/route-sessions/{sid}/request-auth", json=dict()); como("ger"); await h.post(f"{B}/route-session-authorizations/{r.json()['id']}/approve"); return r.json()["snapshot_montos"]["descuentos"]
        async def cerrar():
            venta = int((await q("SELECT SUM(total) FROM sales WHERE route_session_id=:s", s=sid))[0][0]); d = int((await q("SELECT COALESCE(SUM(total),0) FROM returns WHERE route_session_id=:s AND estado='aprobado'", s=sid))[0][0])
            como("adm"); return await h.post(f"{B}/route-sessions/{sid}/close", json=dict(efectivo_declarado=venta - d, cheques_declarado=0, items=[]))
        igual("descuentos por autorizar antes de la ultima nota", await autorizar(), parcial, det)
        await nota_de_credito(h, desc[-1], [], sid, u5(f"fac:{desc[-1]['IDFACVENTA']}"), iva)
        r = await cerrar(); cierto("otro descuento despues de autorizar: no cierra", r.status_code == 400 and "autoriz" in r.text, f"{det}: {r.status_code} {r.text[:200]}")
        igual("descuentos autorizados = cajaautoriza", await autorizar(), c["autorizado"], det)
        r = await cerrar()
        if not cierto("autorizada, cierra", r.status_code == 200, f"{det}: {r.status_code} {r.text[:200]}"): continue
        igual("la caja cierra sin diferencia", int(float(r.json()["diferencia"])), 0, det)
        como("adm"); p = (await h.get(f"{B}/route-sessions/{sid}/planilla")).json(); dv = sum(int(x["total"]) for x in p["devoluciones"])
        cerca("devoluciones en la rendicion = movimiento Devoluciones", dv, c["devoluciones"], 2 * len(c["notas"]), det); tot["notas"] += len(c["notas"]); tot["monto"] += dv; tot["legacy"] += c["devoluciones"]
    print("      ", len(D["cajas"]), "cajas", dict(tot))


async def permisos(h, D):
    """02-12: un vendedor no puede tocar limites, plazos, deudas ni autorizaciones; quien corresponde si. Cada ruta de credito que escribe, con su rol."""
    N = "00000000-0000-0000-0000-0000000000ff"; P = "/api/v1"
    a, cli, lim = [str(x) for x in (await q("SELECT id,customer_id,limite_credito::bigint FROM credit_accounts WHERE company_id=:c AND limite_credito>0 ORDER BY id LIMIT 1", c=CID))[0]]
    prov, po = N, N
    sol = [str((await q("INSERT INTO credit_approval_requests(company_id,customer_id,credit_account_id,monto,estado,nivel_requerido) VALUES(:c,:k,:a,9000000,'pendiente',2) RETURNING id", c=CID, k=cli, a=a))[0][0])]
    fijas = {("PATCH", f"{P}/credit-accounts/{a}"): dict(limite_credito=int(lim) * 2), ("POST", f"{P}/credit-accounts"): dict(company_id=CID, customer_id=cli, limite_credito=9), ("POST", f"{P}/credit-accounts/{a}/payment"): dict(monto=1000),
             ("PUT", f"{P}/distribuidora/credit/{CID}/{cli}"): dict(limite_credito=9), ("POST", f"{P}/distribuidora/credit-authorizations/{CID}"): dict(customer_id=cli, monto_solicitado=9, motivo="x"), ("POST", f"{P}/distribuidora/credit-authorizations/{N}/approve?monto=9"): None,
             ("POST", f"{P}/distribuidora/credit-authorizations/{N}/reject"): None, ("POST", f"{P}/distribuidora/po-approvals/{N}/approve"): dict(aprobador_id=N), ("POST", f"{P}/distribuidora/po-approvals/{N}/reject"): dict(aprobador_id=N),
             ("POST", f"{P}/customer-advances"): dict(customer_id=cli, monto=1000), ("POST", f"{P}/customer-advances/{N}/apply"): dict(accounts_receivable_id=N, monto=1), ("POST", f"{P}/credit-accounts/bulk-suspend"): {}, ("PUT", f"{P}/credit-accounts/approval-tiers/config"): {},
             ("PATCH", f"{P}/credit-accounts/mora/config"): {}, ("POST", f"{P}/credit-accounts/mora/aplicar"): None, ("PATCH", f"{P}/credit-accounts/dunning/config"): {}, ("POST", f"{P}/credit-accounts/dunning/run"): None,
             ("POST", f"{P}/credit-approval-requests/{{sol}}/approve"): {}, ("POST", f"{P}/credit-approval-requests/{{sol}}/reject"): dict(motivo="x"), ("POST", f"{P}/credit-approval-requests/{{sol}}/actividades"): dict(accion="aprobar"), ("POST", f"{P}/credit-accounts/approvals/{{sol}}/actividades"): dict(accion="aprobar"),
             ("POST", f"{P}/receivable-writeoff-requests/{{baja}}/approve"): None, ("POST", f"{P}/receivable-writeoff-requests/{{baja}}/reject"): dict(motivo="x")}
    ar = str((await q("SELECT id FROM accounts_receivable WHERE company_id=:c AND saldo_pendiente>0 AND estado<>'anulado' ORDER BY id LIMIT 1", c=CID))[0][0])
    como("vend"); r = await h.post(f"{P}/receivable-writeoff-requests", json=dict(accounts_receivable_id=ar, motivo="ensayo")); cierto("el vendedor puede pedir una baja", r.status_code == 200, r.text[:200])
    baja = str((await q("SELECT id FROM receivable_writeoff_requests ORDER BY created_at DESC LIMIT 1"))[0][0])
    antes = await q("SELECT count(*),sum(limite_credito),sum(saldo_utilizado) FROM credit_accounts"); cubiertas = set()
    for (m, u), b in fijas.items():
        u = u.replace("{sol}", sol[0]).replace("{baja}", baja); cubiertas.add((m, re.sub(r"[0-9a-f-]{36}", "{}", u.split("?")[0])))
        como("vend"); r = await h.request(m, u, json=b); cierto("vendedor: 403 en cada accion de credito", r.status_code == 403, f"{m} {u}: {r.status_code} {r.text[:140]}")
    igual("nada cambio en las cuentas", await q("SELECT count(*),sum(limite_credito),sum(saldo_utilizado) FROM credit_accounts"), antes)
    for ruta, ms in app.openapi()["paths"].items():   # ninguna ruta de credito que escribe queda sin probar
        for m in {x.upper() for x in ms} - {"GET", "HEAD", "OPTIONS"}:
            k = re.sub(r"\{\w+\}", "{}", ruta)
            if re.search(r"/credit-|/distribuidora/credit|/customer-advances|writeoff|/po-approvals", k): cierto("ruta de credito cubierta", (m, k) in cubiertas or k == f"{P}/receivable-writeoff-requests", f"{m} {k}")
    como("adm"); r = await h.patch(f"{P}/credit-accounts/{a}", json=dict(limite_credito=int(lim) * 2)); cierto("administrador cambia el limite", r.status_code == 200 and int(float(r.json()["limite_credito"])) == int(lim) * 2, r.text[:200])
    como("sup"); r = await h.patch(f"{P}/credit-accounts/{a}", json=dict(limite_credito=1)); print("       supervisor cambia limite:", r.status_code); como("ger"); r = await h.patch(f"{P}/credit-accounts/{a}", json=dict(limite_credito=int(lim))); print("       gerente comercial cambia limite:", r.status_code)
    como("ger"); r = await h.post(f"{P}/credit-approval-requests/{sol[0]}/approve", json={}); cierto("gerente comercial firma lo que pide gerente", r.status_code == 200, r.text[:200])
    como("ger"); r = await h.post(f"{P}/receivable-writeoff-requests/{baja}/reject", json=dict(motivo="ensayo")); print("       gerente comercial resuelve la baja:", r.status_code, r.text[:80])


async def actividades(h, D):
    """09-01: el cierre de la rendicion de actividades con los importes que escribio contabilidad, contra el comprobante real de cada fin de mes."""
    for (ciclo, cta, contra, monto) in D["retornos"]:
        det = f"{ciclo} cuenta {cta}"; sid = (await q("""SELECT a.supplier_id FROM actividades a JOIN actividad_aplicaciones p ON p.actividad_id=a.id WHERE a.ciclo=:k AND a.cuenta_contable=:t GROUP BY 1 ORDER BY sum(p.descuento_monto) DESC LIMIT 1""", k=ciclo, t=cta))[0][0]
        como("ger"); v = await h.get("/api/v1/actividades/rendiciones/previa", params=dict(supplier_id=str(sid), ciclo=ciclo)); otras = [x["cuenta"] for x in v.json().get("cuentas", [])]
        r = await h.post("/api/v1/actividades/rendiciones/cerrar", json=dict(supplier_id=str(sid), ciclo=ciclo, montos={**{c: 0 for c in otras}, cta: monto}))
        if not cierto("rendicion cerrada", r.status_code == 200, f"{det}: {r.status_code} {r.text[:250]}"): continue
        im = [(c, t, int(m), str(f)) for c, t, m, f in await q("SELECT a.codigo_legacy,e.tipo,e.monto,e.fecha::date FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.doc_id=:i ORDER BY e.tipo", i=r.json()["rendicion_id"])]
        igual("asiento igual al del legacy: cuentas, lado e importe", [x[:3] for x in im], [(cta, "debe", monto), (contra, "haber", monto)], det); FECHAS[ciclo, im[0][3] if im else None] += 1
        r = await h.post("/api/v1/actividades/rendiciones/cerrar", json=dict(supplier_id=str(sid), ciclo=ciclo)); cierto("no se cierra dos veces", r.status_code == 409, f"{det}: {r.status_code}")
    print("       fecha de cada asiento:", dict(FECHAS))
FECHAS = collections.Counter()


async def depositos(h, D):
    """04-16, 05-20, 09-09: cada boleta desde octubre en su banco, y el asiento de cada cierre contra el comprobante del legacy."""
    B = "/api/v1/distribuidora/treasury/bank-deposit"; banco = {str(r[1]): str(r[0]) for r in await q("SELECT id,account_code FROM bank_accounts WHERE company_id=:c", c=CID)}; tot = collections.Counter()
    for g in D["grupos"]:
        det = f"cierre {g['grupo']}"; ids = []
        for b in g["boletas"]:
            c = dict(company_id=CID, fecha=b["fecha"], bank_account_id=banco[b["cuenta"]], bank_name="Banco", account_number=b["numero"], monto_efectivo=b["efectivo"], monto_cheques=b["cheques"], referencia=b["boleta"], route_liquidation_ids=[], created_by=U["adm"]["id"])
            if not tot["n"]: como("vend"); r = await h.post(B, json=c); cierto("el vendedor no deposita", r.status_code == 403, f"{r.status_code} {r.text[:150]}")
            como("adm"); r = await h.post(B, json=c); tot["n"] += 1
            if cierto("boleta registrada", r.status_code == 200, f"{det} boleta {b['boleta']}: {r.status_code} {r.text[:250]}"): ids.append(r.json()["id"])
        im = {(k, t): int(m) for k, t, m in await q("SELECT a.codigo_legacy,e.tipo,sum(e.monto) FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.doc_id=ANY(CAST(:i AS uuid[])) GROUP BY 1,2", i=ids)}
        igual("asiento del deposito por cuenta y lado", im, {(k, t): m for k, t, m in g["asiento"]}, det); igual("asiento cuadrado", sum(v for (_, t), v in im.items() if t == "debe"), sum(v for (_, t), v in im.items() if t == "haber"), det)
        for (k, t), m in im.items(): tot[k, t] += m
    print("       totales:", dict(tot))


async def faltantes(h, D):
    """04-12, 10-04: todas las cajas con faltante o sobrante desde octubre, cerradas de nuevo: mismo funcionario, signo y monto."""
    B = "/api/v1/distribuidora"; cob = U["vend"]["id"]; meses = collections.Counter(); await q("UPDATE sales_reps SET user_id=NULL WHERE user_id=:u", u=cob)
    venta = (await q("SELECT id FROM sales WHERE condicion='contado' AND estado<>'anulado' AND route_session_id IS NULL LIMIT 1"))[0][0]
    for c in D["cajas"]:
        det = f"caja {c['caja']}"; como("sup"); r = await h.post(f"{B}/route-sessions", json=dict(company_id=CID, cobrador_id=cob, fecha=c["fecha"], created_by=U["sup"]["id"]))
        if not cierto("caja abierta", r.status_code == 200, f"{det}: {r.text[:200]}"): continue
        sid = r.json()["id"]; await q("UPDATE employees SET user_id=CASE WHEN codigo=:k THEN CAST(:u AS uuid) END WHERE codigo=:k OR user_id=:u", k=c["cobrador"], u=cob)
        await q("UPDATE sales SET route_session_id=:s,total=:t WHERE id=:v", s=sid, t=c["facturas"], v=venta); its = [dict(tipo=t, numero=str(c["caja"]), monto=c[t]) for t in ("credito", "devolucion") if c[t]]
        como("adm"); r = await h.post(f"{B}/route-sessions/{sid}/close", json=dict(efectivo_declarado=c["efectivo"], cheques_declarado=c["cheques"], items=its, diferencia_aprobada_motivo="ensayo"))
        if not cierto("caja cerrada", r.status_code == 200, f"{det}: {r.text[:250]}"): continue
        L = r.json()["id"]
        if not meses: como("vend"); r = await h.post(f"{B}/route-liquidations/{L}/authorize"); cierto("el vendedor no autoriza", r.status_code == 403, f"{r.status_code} {r.text[:150]}"); como("adm"); r = await h.post(f"{B}/route-liquidations/{L}/authorize"); cierto("quien cerro no autoriza su diferencia", r.status_code == 403, f"{r.status_code} {r.text[:150]}")
        como("ger"); r = await h.post(f"{B}/route-liquidations/{L}/authorize")
        if not cierto("caja autorizada", r.status_code == 200, f"{det}: {r.text[:250]}"): continue
        im = [tuple(x) for x in await q("SELECT employee_codigo,tipo,CAST(monto AS bigint),fecha_vencimiento::text FROM employee_account_movements WHERE route_session_id=:s AND tipo IN ('faltante','sobrante')", s=sid)]
        igual("mismo funcionario, signo y monto", [x[:3] for x in im], [(k, t, m) for k, t, m, _ in c["cta"]], det); meses[(c["cta"] or [[0] * 4])[0][3][:7] if c["cta"] else None, im[0][3][:7] if im else None] += 1
    print("       mes legacy, mes InteliMarket:", dict(meses))


async def maestros(h, D):
    """11-10, 04-11: con usuario vendedor, cada ruta que escribe maestros, usuarios, empresa, rendiciones o tesoreria da 403; el administrador entra."""
    N = "00000000-0000-0000-0000-0000000000ff"; otras = []
    # rutas que miran quien es adentro (despues de leer el pedido) o que son de otro publico
    adentro = re.compile(r"/auth/users|/rbac/|/actividades$|^/api/v1/(credit-accounts/approvals|credit-approval-requests)|/client-app/|/supplier-portal/(?!admin)|/promotions/calculate|/commissions/simulate|/crm/|/intelientregas/routes/[^/]+/(start|complete)|/inteliforce/")
    for ruta, ms in app.openapi()["paths"].items():
        if not re.search(D["rutas"], ruta) or re.search("/v1/auth/(login|logout|refresh|me)|whatsapp|/sync|/send|/enviar|sifen|/ai/", ruta) or ruta.startswith("/v1/"): continue
        for m in {x.upper() for x in ms} - {"GET", "HEAD", "OPTIONS"}:
            u = re.sub(r"\{\w+\}", N, ruta); como("vend"); r = await h.request(m, u, json={}, params=dict(company_id=CID))
            if adentro.search(ruta): otras.append(f"{r.status_code} {m} {ruta}  {r.text[:70]}"); continue
            cierto("vendedor: 403 en cada ruta que escribe maestros", r.status_code == 403, f"{r.status_code} {m} {ruta} {r.text[:80]}")
    print("       se controlan adentro o no son de oficina:", len(otras)); print("\n".join("       " + x for x in sorted(otras)))
    prod, cli, cta = [str((await q(f"SELECT id FROM {t} WHERE company_id=:c ORDER BY id LIMIT 1", c=CID))[0][0]) for t in ("products", "customers", "credit_accounts")]; foto = lambda: q("SELECT (SELECT md5(string_agg(p::text,'' ORDER BY id)) FROM products p WHERE id=:p),(SELECT c::text FROM companies c WHERE id=:c),(SELECT limite_credito FROM credit_accounts WHERE id=:a),(SELECT x::text FROM customers x WHERE id=:k),(SELECT count(*) FROM warehouses),(SELECT count(*) FROM users)", p=prod, c=CID, a=cta, k=cli)
    antes = await foto(); casos = [("PATCH", f"/api/v1/credit-accounts/{cta}", dict(limite_credito=1)), ("PATCH", f"/api/v1/products/{prod}", dict(nombre="x")), ("PUT", f"/api/v1/products/{prod}", dict(nombre="x")), ("PATCH", f"/api/v1/companies/{CID}", dict(razon_social="x")), ("PUT", f"/api/v1/companies/{CID}", dict(razon_social="x")),
        ("PATCH", f"/api/v1/customers/{cli}", dict(razon_social="x")), ("PUT", f"/api/v1/customers/{cli}", dict(razon_social="x")), ("POST", "/api/v1/warehouses", dict(company_id=CID, codigo="X9", nombre="x")), ("POST", "/api/v1/auth/users", dict(email="x@example.com", nombre="Ensayo", rol="vendedor")), ("POST", "/api/v1/rbac/roles", dict(name="x"))]
    for m, u, b in casos:
        como("vend"); r = await h.request(m, u, json=b)
        if r.status_code != 405: cierto("vendedor: 403 con datos reales y pedido completo", r.status_code == 403, f"{m} {u}: {r.status_code} {r.text[:120]}")
    igual("nada cambio: producto, empresa, limite, cliente, depositos, usuarios", await foto(), antes)
    como("adm"); U_ = {**act, "is_superadmin": False}; act.clear(); act.update(U_)
    r = await h.post("/api/v1/warehouses", json=casos[7][2]); cierto("administrador crea un deposito", r.status_code == 201, f"{r.status_code} {r.text[:200]}")
    r = await h.patch(casos[0][1], json=dict(limite_credito=1)); cierto("administrador cambia un limite", r.status_code == 200, f"{r.status_code} {r.text[:200]}")


async def lecturas(h, D):
    """11-10: que consultas de oficina responde el servidor a un vendedor (solo mira; lista lo que contesta)."""
    N = "00000000-0000-0000-0000-0000000000ff"; como("vend"); abiertas = []
    for ruta, ms in app.openapi()["paths"].items():
        if "get" not in ms or ruta.startswith("/v1/") or re.search("whatsapp|/sync|sifen|/ai/|/stream|/ws", ruta): continue
        if not re.search(LECTURA_OFICINA, ruta): continue
        u = ruta.replace("{company_id}", CID); u = re.sub(r"\{\w+\}", N, u); r = await h.get(u, params=dict(company_id=CID, desde="2026-12-01", hasta="2026-12-23", fecha="2026-12-23", fecha_desde="2026-12-01", fecha_hasta="2026-12-23"))
        if r.status_code != 403: abiertas.append(f"{r.status_code} {len(r.content):7d} {ruta}")
    print("ABIERTAS", len(abiertas)); print("\n".join(abiertas))
LECTURA_OFICINA = "finan|accounting|libro|bank|treasury|tesoreria|expens|petty|payable|receivable|checks|purchase|supplier|payroll|sueldok|employee|commission|report|analytics|dashboard|audit|credit|ledger|budget|cash|caja|fiscal|rbac|auth/users|margin|cost|profit|bi/"


async def main():
    await base(); D = json.load(open(ENTRADA)); P = app.openapi()["paths"]; v = [p for p in P if "/trips" in p or "/viajes" in p]
    fin = lambda s, m, sin="#": next(p for p in v if p.endswith(s) and m in P[p] and sin not in p) + "?company_id=" + CID
    RUTA.update(crear=min((p for p in v if "post" in P[p] and "vehicle" not in p), key=len), paradas=fin("/stops", "patch"), romaneo=fin("/romaneo", "get"), facturar=fin("/invoice", "post"), confirmar=fin("/confirm", "post", "stop"), salida=fin("/salida", "post"), llegada=fin("/llegada", "post"), entregar=fin("/stops/{stop_id}/confirm", "post"))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://e", follow_redirects=True) as h:
        await {"cargas": cargas, "cajas": cajas, "traslados": traslados, "conteos": conteos, "mermas": mermas, "compras": compras, "recepciones": recepciones, "diferencias": diferencias, "retenciones": retenciones, "notas": notas, "permisos": permisos, "depositos": depositos, "faltantes": faltantes, "maestros": maestros, "lecturas": lecturas, "actividades": actividades}[PARTE](h, D)
err = None
try: asyncio.run(asyncio.wait_for(main(), float(os.getenv("ENSAYO_LIMITE", "110"))))
except BaseException as e: err = f"{type(e).__name__}: {e}"[:300]; traceback.print_exc(limit=-3)
json.dump({"parte": PARTE, "error": err, "controles": {k: {"n": c["n"], "mal": len(c["mal"]), "ejemplos": c["mal"][:5]} for k, c in C.items()}}, open(SALIDA, "w"), ensure_ascii=False, indent=1)
for k, c in C.items(): print(f"{'OK   ' if not c['mal'] else 'DIFER'} {k}: {c['n'] - len(c['mal'])} de {c['n']}" + "".join(f"\n        {m[:260]}" for m in c["mal"][:3]))
print("ERROR", err) if err else print("COMPLETO")
