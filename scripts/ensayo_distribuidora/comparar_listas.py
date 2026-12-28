"""11-02: precio que da InteliMarket segun la politica de lista del cliente contra lo facturado por el legacy, con el precio vigente al vender
(precios_ventas_hist guarda la version vieja, con IVA, y la hora en que se la reemplazo; precios_ventas la actual, sin IVA). Solo lee la copia del legacy.
  cd repo && python ../comparar_listas.py [desde] [hasta]"""
import bisect, collections, datetime as dt, os, sys
sys.path.insert(0, os.getcwd())
import pymysql
from decimal import Decimal, ROUND_HALF_UP
from api.src.distribuidora.precios_especiales import aplicar
from api.src.distribuidora.pricing_policy import _precio_lista
DESDE, HASTA = (sys.argv[1:] + ["2026-12-01", "2026-12-24"][len(sys.argv) - 1:])[:2]
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True, cursorclass=pymysql.cursors.DictCursor); c = my.cursor()
def q(s, a=None): c.execute(s, a); return list(c.fetchall())
def partes(ids, n=1000):
    ids = list(ids)
    for i in range(0, len(ids), n): yield ",".join(map(str, ids[i:i + n]))
z = lambda x: str(x).strip()

lista = {z(r["IDCLIENTES"]): r["LISTA"] for r in q("SELECT IDCLIENTES, LISTA FROM clientes")}
iva = {z(r["CODIGO"]): r["IMPUESTO"] if r["IMPUESTO"] in (0, 5, 10) else 10 for r in q("SELECT CODIGO, IMPUESTO FROM productos")}
F = {r["IDFACVENTAS"]: r for r in q("SELECT IDFACVENTAS, IDCLIENTE, FECHA, HORA FROM fac_ventas WHERE FECHA BETWEEN %s AND %s", (DESDE, HASTA))}
I = [r for p in partes(F) for r in q(f"SELECT IDVENTAS v, IDPRODUCTOS p, CANTIDAD cant, PRECVENTA pv, COSTOPROMEDIO costo FROM item_ventas WHERE IDVENTAS IN ({p})")]
actual = {z(r["CODIGO"]): r for r in q("SELECT * FROM precios_ventas")}
hist = collections.defaultdict(list)
for r in q("SELECT * FROM precios_ventas_hist WHERE FECMOD>=%s ORDER BY FECMOD, IDPRECIO", (dt.date.fromisoformat(DESDE) - dt.timedelta(days=4),)): hist[z(r["CODIGO"])].append(r | {"con_iva": 1})
linea = {z(r["CODIGO"]): (z(r["l"]), z(r["pr"])) for r in q("SELECT CODIGO, ID_LINEA l, ID_PROVEEDOR pr FROM productos")}
esp = {}
for r in q("SELECT CODICLIE, CODIPROV, IDLINEA, CODPROD, DESCUENTO FROM precioalt WHERE COALESCE(INACTIVO,0)=0 AND DESCUENTO<>0"):
    for nivel in ("CODPROD", "IDLINEA", "CODIPROV"):
        if z(r[nivel] or 0) not in ("", "0"): esp[z(r["CODICLIE"]), nivel, z(r[nivel])] = Decimal(str(r["DESCUENTO"])); break
def especial(cli, sku): return next((esp[k] for k in ((cli, "CODPROD", sku), (cli, "IDLINEA", linea.get(sku, ("", ""))[0]), (cli, "CODIPROV", linea.get(sku, ("", ""))[1])) if k in esp), None)


def version(sku, t):
    h = hist.get(sku, []); i = bisect.bisect_right([r["FECMOD"] for r in h], t)
    return h[i] if i < len(h) else actual.get(sku)


def precio(pol, sku, cant, r, costo):
    con = lambda x: int((Decimal(str(x or 0)) * (100 + (0 if r.get("con_iva") else iva.get(sku, 10))) / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    P = {f"pl{n}": con(r[f"PRECIO{n}"]) for n in range(1, 8)}
    T = {"pl1": [(int(r[f"CANTIDAD{n}"]), P[f"pl{n}"]) for n in (2, 3) if int(r[f"CANTIDAD{n}"] or 0) > 1 and 0 < P[f"pl{n}"] < P["pl1"]],
         "pl4": [(int(r["CANTIDAD5"]), P["pl5"])] if int(r["CANTIDAD5"] or 0) > 1 and 0 < P["pl5"] < P["pl4"] else []}
    return int(_precio_lista(pol, cant, P, T, costo, None) or 0), {v: k for k, v in P.items() if v}


n, dif, tramo, vistos = collections.Counter(), [], collections.Counter(), collections.defaultdict(set)
for i in I:
    f, sku = F[i["v"]], z(i["p"]); cli = z(f["IDCLIENTE"]); pol = lista.get(cli); r0 = actual.get(sku)
    if not r0 or pol is None: n[pol, "sin precio o cliente"] += 1; continue
    t = f["HORA"] if isinstance(f["HORA"], dt.datetime) and f["HORA"].date() == f["FECHA"] else dt.datetime.combine(f["FECHA"], dt.time(12)); pv = round(i["pv"] or 0)
    x, nombres = precio(pol, sku, i["cant"], version(sku, t), i["costo"])
    base = precio(pol, sku, 0, version(sku, t), i["costo"])[0]
    if pol in (0, 1, 2) and x and base:   # 01-04 y 07-18: productos con tramo mas barato, pasado el minimo o por debajo
        lado = "con tramo" if x != base else "debajo del minimo" if precio(pol, sku, 10**9, version(sku, t), i["costo"])[0] != base else None
        if lado: tramo[lado, abs(x - pv) <= 2] += 1; tramo[lado, "productos"] = len(vistos[lado].add(sku) or vistos[lado])
    if abs(x - pv) <= 2: n[pol, "igual"] += 1; continue
    # version vigente en algun momento de los 3 dias previos: pedido tomado antes, o precio cambiado un rato para facturar y repuesto
    antes = [r for r in hist.get(sku, []) if t - dt.timedelta(days=3) <= r["FECMOD"] <= t]
    if any(abs(precio(pol, sku, i["cant"], r, i["costo"])[0] - pv) <= 2 for r in antes): n[pol, "igual a un precio vigente en los 3 dias previos"] += 1; continue
    if not x: n[pol, "producto sin precio de lista: se escribe a mano"] += 1; continue
    e = especial(cli, sku)
    if e is not None and any(abs(int(aplicar(Decimal(x), sg * e)) - pv) <= 2 for sg in (1, -1)): n[pol, "precio especial del cliente"] += 1; continue
    otra = next((k for v, k in nombres.items() if abs(v - pv) <= 2), None)
    n[pol, f"cobro {otra}" if otra else "sin explicar"] += 1; dif.append((pol, str(f["FECHA"]), i["v"], cli, sku, i["cant"], x, pv, otra, round(100 * (pv / x - 1), 1) if x else None))
for pol in sorted({k[0] for k in n}, key=lambda x: -1 if x is None else x):
    s = {k[1]: v for k, v in n.items() if k[0] == pol}; tot = sum(s.values()); mal = sum(v for k, v in s.items() if k.startswith("cobro") or k == "sin explicar"); print(f"LISTA {pol}: {tot - mal} de {tot} |", dict(sorted(s.items(), key=lambda x: -x[1])))
print("DIFERENCIAS de listas 2, 3, 5, 8 y 10 (lista, fecha, factura, cliente, producto, cantidad, InteliMarket, legacy, coincide con, %)")
for d in [d for d in dif if d[0] not in (0, 1)][:70]: print(*d)
print("TRAMOS POR CANTIDAD (01-04, 07-18):", {k: v for k, v in tramo.items()})
