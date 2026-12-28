"""04-09, 04-10: todas las cajas cerradas desde octubre pasadas por la regla de InteliMarket que decide si hace falta autorizacion, contra lo que
el supervisor autorizo en el legacy (cajaautoriza). Solo lee la copia del legacy.   cheques.sh lo corre"""
import collections, json, os, sys
import pymysql
sys.path.insert(0, os.getcwd())
from decimal import Decimal
from api.src.ruta_caja.service import compute_auth_snapshot
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True, cursorclass=pymysql.cursors.DictCursor); c = my.cursor()
def leg(sql, *a): c.execute(sql, a); return c.fetchall()
D = "2026-10-01"; ent = lambda x: int(round(float(x or 0)))
cajas = {x["IDCAJA"]: x for x in leg("SELECT IDCAJA, OBSERVACION, FECHA FROM cajas WHERE FECHA >= %s AND CIERE = 1", D)}
lo, hi = min(cajas), max(cajas); mov = collections.defaultdict(collections.Counter)
for x in leg("SELECT IDCAJA, LOWER(TRIM(CONCEPTO)) k, CONTROL, SUM(MONTO) m FROM movimiento WHERE IDCAJA BETWEEN %s AND %s GROUP BY 1,2,3", lo, hi): mov[x["IDCAJA"]][x["CONTROL"], x["k"]] += ent(x["m"])
desc = {x["i"]: ent(x["m"]) for x in leg("SELECT ID_CAJA i, SUM(MONTO) m FROM notacredito WHERE ID_CAJA BETWEEN %s AND %s AND DESCUENTO = 1 GROUP BY 1", lo, hi)}
aut = {x["IDCAJA"]: x for x in leg("SELECT * FROM cajaautoriza WHERE IDCAJA BETWEEN %s AND %s", lo, hi)}
TIPO = {(0, "anticipos/personales"): "anticipo", (0, "pagares"): "pagare_entregado", (0, "otros egresos"): "gasto", (1, "otros ingresos"): "otro_ingreso", (0, "pagosproveedores"): "pago_proveedor"}
CAMPO = dict(anticipos="ANTICIPO", pagares="PAGARES", gastos="OTROEGRESO", otros_ingresos="OTROINGRESO", pagos_proveedores="PAGPROV", descuentos="DESCUENTOS", efectivo_negativo="EFECTIVO")
n = collections.Counter(); falta, sobra, montos, grandes = [], [], [], []
for i in cajas:
    m = mov[i]; its = [dict(tipo=t, monto=m[k]) for k, t in TIPO.items() if m[k]]
    ef = m[0, "efectivo"]; snap, _, req = compute_auth_snapshot(its, Decimal(ef), Decimal(0), Decimal(desc.get(i, 0)))
    n["cajas"] += 1; n["la piden en InteliMarket"] += req; n["autorizadas en el legacy"] += i in aut; n["coinciden"] += req == (i in aut)
    if req and i not in aut: falta.append((i, cajas[i]["OBSERVACION"], {k: v for k, v in snap.items() if v}))
    if not req and i in aut: sobra.append((i, {v: aut[i][v] for v in CAMPO.values() if aut[i][v] not in (0, "0")}))
    if req and i in aut:
        d = {k: (snap[k], abs(ent(aut[i][f]))) for k, f in CAMPO.items() if abs(snap[k] - abs(ent(aut[i][f]))) > 1}
        n["con los mismos montos"] += not d
        if d: montos.append((i, d))
    ch = m[0, "cheques al dia"] + m[0, "cheques a plazo"]
    dif = ef + ch - (sum(v for (k, _), v in m.items() if k == 1) - sum(v for (k, q), v in m.items() if k == 0 and q not in ("efectivo", "cheques al dia", "cheques a plazo")))
    if abs(dif) > 100000: grandes.append((i, dif))
print(dict(n)); print("InteliMarket la pide y el legacy no la tiene:", len(falta), falta[:6]); print("el legacy la tiene y InteliMarket no la pide:", len(sobra), sobra[:6])
print("montos distintos:", len(montos), montos[:6]); print("diferencia de mas de 100.000:", len(grandes), grandes[:12])
json.dump(dict(cajas=[dict(caja=i, dif=d, cobrador=str(leg("SELECT IDCOBRADOR k FROM cajas WHERE IDCAJA=%s", i)[0]["k"]).strip().lstrip("0"), fecha=str(cajas[i]["FECHA"]), mov=[[k, q, v] for (k, q), v in mov[i].items()],
     cta=[[x["OBSERVACION"], ent(x["MONTO"])] for x in leg("SELECT OBSERVACION, MONTO FROM cta_cte_funcionarios WHERE ID_CAJA=%s AND OBSERVACION IN ('Faltante','Sobrante')", i)]) for i, d in grandes]), open("../cajas_grandes.json", "w"))
print("sin movimientos:", sum(not mov[i] for i in cajas))
print("esperando al 24/12 (04-14):", leg("SELECT COUNT(*) n FROM cajas c WHERE CIERE=0 AND AUTORIZA=1 AND NOT EXISTS (SELECT 1 FROM cajaautoriza a WHERE a.IDCAJA=c.IDCAJA)")[0]["n"])
