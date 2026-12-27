"""Regla 09-02: compara el libro contable de InteliMarket con la copia del legacy (assiento + assientohist), solo lectura.
   python comparar_libro.py BASE|prod [HASTA]     HASTA: ultimo dia de FECHA a comparar (la copia llega al 24-dic-2026)"""
import configparser, os, sys, time, uuid
import psycopg, pymysql
sys.path.insert(0, os.path.abspath("scripts/migracion_casa_gonzalito"))
import sync_incremental as s  # correr desde la raiz del repo
c = configparser.ConfigParser(); c.read(os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf")); k = {a: b.strip("'\"") for a, b in c["client"].items()}
my = pymysql.connect(host=k["host"], port=int(k["port"]), user=k["user"], password=k["password"], database="columbia", charset="utf8")
base = sys.argv[1]; hasta = sys.argv[2] if len(sys.argv) > 2 else "2026-12-23"
dsn = s.PG_DSN if base == "prod" else f"postgresql://intelimarket@127.0.0.1:5455/{base}"
pg = psycopg.connect(dsn, options="-c default_transaction_read_only=on")
t = time.time(); leg = {}; cur = my.cursor()
for tabla in ("assiento", "assientohist"):
    cur.execute(f"SELECT IDASIENTO, IDCODICUENT, FECHADOC, FECHA, MONTO, DH FROM {tabla} WHERE FECHA <= %s", (hasta,))
    for i, cta, fd, f, m, dh in cur:
        leg[i] = (str(cta), str(fd or f) if str(fd or f)[:4] != "0000" else str(f), str(f), int(round(float(m or 0))), 1 if dh else 0)
plan = {r[0] for r in pg.execute("SELECT codigo_legacy FROM general_ledger_accounts")}
im = {}
with pg.cursor(name="c") as g:
    g.itersize = 50000
    g.execute("""SELECT e.id, a.codigo_legacy, COALESCE(e.fecha_doc, e.fecha), e.fecha, e.monto, e.tipo FROM general_ledger_entries e
                 LEFT JOIN general_ledger_accounts a ON a.id = e.account_id
                 WHERE e.doc_id IS NULL AND e.fecha <= %s""", (hasta,))
    for i, cta, fd, f, m, tipo in g: im[i] = (cta, str(fd), str(f), int(m), 0 if tipo == "debe" else 1)
faltan = distintas = 0; tot = {}; ej = []; campo = [0] * 5
for i, l in leg.items():
    u = uuid.uuid5(s.NS, f"asiento:{i}"); l = (l[0] if l[0] in plan else None, *l[1:]); r = im.pop(u, None)
    x = tot.setdefault((l[1][:7], l[0]), [0, 0, 0, 0]); x[l[4]] += l[3]
    if r is None: faltan += 1; ej.append((i, l, None)); continue
    y = tot.setdefault((r[1][:7], r[0]), [0, 0, 0, 0]); y[2 + r[4]] += r[3]
    if r != l:
        distintas += 1; ej.append((i, l, r))
        for n in range(5): campo[n] += r[n] != l[n]
for r in im.values(): y = tot.setdefault((r[1][:7], r[0]), [0, 0, 0, 0]); y[2 + r[4]] += r[3]
mal = {a: v for a, v in tot.items() if v[0] != v[2] or v[1] != v[3]}
print(f"legacy {len(leg)} lineas | faltan {faltan} | sobran {len(im)} | distintas {distintas} (cuenta, fecha doc, fecha, monto, debe/haber: {campo})")
print(f"mes y cuenta: iguales {len(tot) - len(mal)} de {len(tot)} | {time.time() - t:.0f} s")
for e in ej[:6]: print("  ", e)
