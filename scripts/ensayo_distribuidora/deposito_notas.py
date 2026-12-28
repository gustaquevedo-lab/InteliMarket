"""Una sola vez: poner a las notas de credito migradas el deposito que tienen en Columbia (notacredito.IDDEPOSITO). Lee la copia del legacy.
DSN="host=... dbname=..." [VIVO=ultimo IDNOTACREDITO de la copia] python deposito_notas.py [--aplicar]"""
import os, sys, uuid
import psycopg, pymysql
NS = uuid.UUID("c0a5a600-0000-4000-8000-000000000001")
if os.environ.get("VIVO"):  # las posteriores a la copia, del Columbia en uso (lectura liviana por clave)
    sys.path.insert(0, os.path.expanduser("~/intelimarket/scripts/migracion_casa_gonzalito"))
    import sync_incremental
    my = sync_incremental.mysql_conn().cursor()
else:
    my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
my.execute("SELECT IDNOTACREDITO, IDDEPOSITO FROM notacredito WHERE IDDEPOSITO > 0 AND IDNOTACREDITO > %s", (int(os.environ.get("VIVO") or 0),))
filas = my.fetchall()
with psycopg.connect(os.environ["DSN"]) as pg, pg.cursor() as c:
    c.execute("SELECT id FROM warehouses"); deps = {r[0] for r in c.fetchall()}
    c.execute("CREATE TEMP TABLE t (id uuid, w uuid)")
    with c.copy("COPY t FROM STDIN") as cp:
        for n, d in filas:
            w = uuid.uuid5(NS, f"wh:{d}")
            if w in deps: cp.write_row((uuid.uuid5(NS, f"nc:{n}"), w))
    c.execute("UPDATE sales s SET warehouse_id = t.w FROM t WHERE t.id = s.id AND s.tipo_comprobante = 'notacredito' AND s.warehouse_id IS NULL")
    n = c.rowcount
    c.execute("SELECT count(*), count(*) FILTER (WHERE warehouse_id IS NULL) FROM sales WHERE tipo_comprobante = 'notacredito'")
    print(len(filas), "en Columbia;", n, "actualizadas; notas y sin deposito:", c.fetchone())
    if "--aplicar" not in sys.argv: pg.rollback(); print("ENSAYO: no se guardo")
