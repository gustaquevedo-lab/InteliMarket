"""Fotos de existencia contra el legacy (06-16) y existencia reconstruida contra esas fotos (06-17, 06-04). Solo lee.
   python stock_a_fecha.py [intelimarket|pantallas]      desde ~/casa-gonzalito/auditoria_dic, con la copia del legacy"""
import csv, io, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
base = sys.argv[1] if len(sys.argv) > 1 else "intelimarket"


def leg(q):
    return list(csv.reader(io.StringIO(subprocess.run(["./leg", q], capture_output=True, text=True, check=True).stdout), delimiter="\t"))[1:]


def im(q):
    env = dict(PGPASSWORD="intelimarket_dev", PGOPTIONS="-c default_transaction_read_only=on -c statement_timeout=30000", PATH="/usr/bin:/bin")
    dst = ["-h", "localhost", "-U", "intelimarket", base] if base == "intelimarket" else ["-h", "127.0.0.1", "-p", "5455", "-U", "intelimarket", base]
    r = subprocess.run(["psql", *dst, "-A", "-t", "-F", "\t", "-c", q], capture_output=True, text=True, check=True, env=env)
    return list(csv.reader(io.StringIO(r.stdout), delimiter="\t"))


REC = """SELECT f.fecha, w.codigo, p.sku, f.cantidad, COALESCE(s.c, 0) - COALESCE(m.q, 0) FROM stock_fotos f
  JOIN warehouses w ON w.id = f.warehouse_id JOIN products p ON p.id = f.product_id
  LEFT JOIN (SELECT warehouse_id, product_id, SUM(cantidad) c FROM stock GROUP BY 1, 2) s USING (warehouse_id, product_id)
  LEFT JOIN (SELECT warehouse_id, product_id, SUM(cantidad) q FROM inventory_movements
             WHERE created_at >= ('%s'::date + 1)::timestamp AT TIME ZONE 'America/Asuncion' GROUP BY 1, 2) m USING (warehouse_id, product_id)
  WHERE f.fecha = '%s' AND f.origen = 'legacy'"""
FECHAS = ("2026-01-31", "2026-02-28", "2026-03-31")
with ThreadPoolExecutor(5) as t:
    a = t.submit(leg, "SELECT FECHA, COUNT(*), SUM(EXISTENCIA), SUM(EXISTENCIA*PRECPROM) FROM ciereexis WHERE EXISTENCIA<>0 AND FECHA>'2000-01-01' GROUP BY 1")
    b = t.submit(im, "SELECT fecha, COUNT(*), SUM(cantidad), SUM(cantidad*costo) FROM stock_fotos WHERE origen='legacy' GROUP BY 1")
    recs = {f: t.submit(im, REC % (f, f)) for f in FECHAS}
    a, b = ({x[0]: tuple(float(v) for v in x[1:]) for x in y.result()} for y in (a, b))
    iguales = sum(a[f] == b.get(f) for f in a)
    print(f"fotos: {iguales} de {len(a)} iguales en lineas, unidades y valor")
    mal = [f for f in sorted(a) if a[f] != b.get(f)]   # las viejas difieren solo por productos que el legacy ya borro
    for f in mal[-3:]:
        print("   DIFIERE", f, a[f], b.get(f))
    print("   la ultima que difiere es del", mal[-1] if mal else "ninguna")
    for f in FECHAS:
        r = [(x[1], x[2], float(x[3]), float(x[4])) for x in recs[f].result()]
        mal = [x for x in r if abs(x[2] - x[3]) > 2]
        print(f"existencia al {f} reconstruida: {len(r) - len(mal)} de {len(r)} iguales a la foto; {sum(x[2] for x in r):.0f} contra {sum(x[3] for x in r):.0f}")
        for x in sorted(mal, key=lambda x: -abs(x[2] - x[3]))[:5]:
            print("     ", x)
