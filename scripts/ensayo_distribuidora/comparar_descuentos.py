"""08-14 y 08-16: descuento y actividad de cada línea vendida, copia del legacy contra InteliMarket. Solo lectura.
   python comparar_descuentos.py [desde_id]      PG_DSN y ~/casa-gonzalito/auditoria_dic/lector.cnf"""
import collections, os, sys, uuid
from decimal import Decimal
import psycopg, pymysql
sys.path.insert(0, os.path.expanduser("~/intelimarket")); sys.path.insert(0, os.path.expanduser("~/intelimarket/scripts/migracion_casa_gonzalito"))
import sync_incremental as s
desde = int(sys.argv[1]) if len(sys.argv) > 1 else 20034878
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="latin1")
pg = psycopg.connect(s.PG_DSN); pg.read_only = True
c = my.cursor()
c.execute("SELECT IDUNICO, ID, NOMBRE, PRESUPUESTO, MONTO, SUPERADO, CICLO FROM actividad"); acts = c.fetchall()
idu = {str(a[0]).strip(): uuid.uuid5(s.NS, f"actividad:{a[1]}") for a in acts}
c.execute("SELECT ID, FECHA, CANTIDAD, DESCUENTO, ACTIV FROM item_ventas WHERE ID>%s AND DESCUENTO>0", (desde,)); leg = c.fetchall()
im = {r[0]: r[1:] for r in pg.execute("SELECT id, descuento_monto, actividad_id FROM sale_items WHERE descuento_monto>0 OR actividad_id IS NOT NULL")}
mes = collections.defaultdict(lambda: [0, 0, 0, 0, 0, 0, 0]); sin = collections.Counter(); dif = []
for i, f, cant, d, activ in leg:
    m = mes[str(f)[:7]]; v = s.money(Decimal(str(d)) * Decimal(str(cant))); x = im.get(uuid.uuid5(s.NS, f"item:{i}")); a = s.actividad_de_activ(activ, idu)
    m[0] += 1; m[1] += v
    if x is None: m[4] += 1; continue
    m[2] += 1; m[3] += x[0]
    if x[0] != v: m[5] += 1; dif.append((i, v, x[0]))
    if x[1] != a: m[6] += 1
    if x[1] is None: sin[(str(f)[:7], str(activ or "").strip()[-5:])] += 1
print("mes      lineas legacy / Gs | lineas InteliMarket / Gs | faltan | monto distinto | actividad distinta")
for k in sorted(mes): print(k, *mes[k])
print("sin actividad en InteliMarket:", sin.most_common(8)); print("ejemplos monto:", dif[:5])
uso = collections.Counter()
for i, f, cant, d, activ in leg:
    uso[str(activ or "").strip()[-5:].lstrip("0")] += Decimal(str(d)) * Decimal(str(cant))
for ciclo in ("202612", "202611"):
    l = [a for a in acts if str(a[6]).strip() == ciclo]
    ig = sum(abs(uso[str(a[0]).strip()] - Decimal(str(a[4] or 0))) <= max(Decimal(100), Decimal(str(a[4] or 0)) / 200) for a in l)
    print(ciclo, "actividades", len(l), "| descuento de las lineas = MONTO del legacy (0,5 %):", ig, "| marcadas SUPERADO:", sum(str(a[5]).strip() not in ("", "0", "None", "N") for a in l),
          "| consumo > presupuesto:", sum(uso[str(a[0]).strip()] > Decimal(str(a[3] or 0)) for a in l))
    for a in sorted(l, key=lambda a: -abs(uso[str(a[0]).strip()] - Decimal(str(a[4] or 0))))[:6]: print("   ", a[2], "presup", a[3], "MONTO", a[4], "lineas", int(uso[str(a[0]).strip()]), "SUP", a[5])
