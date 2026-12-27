"""Una sola vez: pone a las facturas ya copiadas el deposito del que salieron (fac_ventas.IDDEPOSITO). Lee la COPIA del legacy.
   python completar_deposito_ventas.py BASE_PG_DSN [desde AAAA-MM-DD]     Solo llena las que lo tienen vacio."""
import os, sys, uuid
import psycopg, pymysql
NS = uuid.UUID(next(l for l in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sync_incremental.py")) if l.startswith("NS = uuid.UUID(")).split('"')[1])
desde = sys.argv[2] if len(sys.argv) > 2 else "2025-01-01"
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", ssl_disabled=True, read_timeout=60)
with my.cursor() as c:
    c.execute("SELECT MIN(IDFACVENTAS) FROM fac_ventas WHERE FECHA >= %s", (desde,)); a = c.fetchone()[0]
    c.execute("SELECT IDFACVENTAS, IDDEPOSITO FROM fac_ventas WHERE IDFACVENTAS >= %s", (a,)); filas = c.fetchall()
pares = [(str(uuid.uuid5(NS, f"fac:{i}")), str(uuid.uuid5(NS, f"wh:{d}" if d else "wh:default"))) for i, d in filas]
pg = psycopg.connect(sys.argv[1]); n = 0
with pg.cursor() as c:
    c.execute("CREATE TEMP TABLE t_dep (i uuid PRIMARY KEY, w uuid)")
    with c.copy("COPY t_dep FROM STDIN") as f:
        for par in pares: f.write_row(par)
    c.execute("ANALYZE t_dep")
    c.execute("""UPDATE sales s SET warehouse_id = t.w FROM t_dep t JOIN warehouses x ON x.id = t.w WHERE s.id = t.i AND s.warehouse_id IS NULL""")
    n = c.rowcount
pg.commit(); print("facturas leidas", len(pares), "| con deposito nuevo", n)
