"""Lee de la copia del legacy las notas de credito de 2026 por motivo y las cajas de diciembre con descuentos.   motivos_notas_datos.py SALIDA"""
import collections, json, os, sys
import pymysql
sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sync_incremental import _MOTIVOS_NC, _texto_concepto
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True, cursorclass=pymysql.cursors.DictCursor).cursor()
def leg(sql): c.execute(sql); return c.fetchall()
con = leg("SELECT Id_CONCEPTONOTACREDITO i, CONCEPTO t, TIPO d FROM conceptonotacredito"); cod = {_texto_concepto(x["t"]): _MOTIVOS_NC[x["i"]][0] for x in con}
inf = collections.defaultdict(lambda: [0, 0])
for x in leg("SELECT CONCEPTO t, DESCUENTO d, COUNT(*) n, SUM(ROUND(MONTO)) m FROM notacredito WHERE FECHA BETWEEN '2026-01-01' AND '2026-12-23' GROUP BY 1,2"):
    k = (cod.get(_texto_concepto(x["t"]), "otro"), x["d"]); inf[k][0] += x["n"]; inf[k][1] += int(x["m"])
ids = ",".join(str(x["i"]) for x in leg("SELECT DISTINCT ID_CAJA i FROM notacredito WHERE DESCUENTO=1 AND FECHA>='2026-12-01'"))
notas = collections.defaultdict(list); its = collections.defaultdict(list)
for x in leg(f"SELECT i.IDNOTACREDITO n, TRIM(i.IDPRODUCTOS) IDPRODUCTOS, i.CANTIDAD, i.SUBTOTAL, i.COSTOPROMEDIO FROM itemnotacredito i JOIN notacredito n USING(IDNOTACREDITO) WHERE n.ID_CAJA IN ({ids}) ORDER BY i.ID"): its[x.pop("n")].append(x)
for x in leg(f"SELECT IDNOTACREDITO, IDFACVENTA, TRIM(IDCLIENTE) IDCLIENTE, MONTO, ID_CAJA, DESCUENTO, IDDEPOSITO, CONCEPTO FROM notacredito WHERE ID_CAJA IN ({ids}) ORDER BY IDNOTACREDITO"):
    notas[x["ID_CAJA"]].append(x | dict(motivo=cod[_texto_concepto(x.pop("CONCEPTO"))], items=its[x["IDNOTACREDITO"]]))
aut = {x["i"]: int(x["d"]) for x in leg(f"SELECT IDCAJA i, DESCUENTOS d FROM cajaautoriza WHERE IDCAJA IN ({ids}) ORDER BY ID")}
mov = {x["i"]: int(x["m"]) for x in leg(f"SELECT IDCAJA i, SUM(MONTO) m FROM movimiento WHERE IDCAJA IN ({ids}) AND CONCEPTO='Devoluciones' GROUP BY 1")}
json.dump(dict(hasta="2026-12-23", motivos=[(_MOTIVOS_NC[x["i"]][0], not x["d"]) for x in con], informe=[(*k, *v) for k, v in inf.items()],
               cajas=[dict(caja=i, fecha="2026-12-23", notas=n, autorizado=aut.get(i), devoluciones=mov.get(i, 0)) for i, n in notas.items()]), open(sys.argv[1], "w"), default=str)
print("cajas:", len(notas), "notas:", sum(map(len, notas.values())))
