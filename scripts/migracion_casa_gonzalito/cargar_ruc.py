"""09-23: pasa el padrón de RUC de Columbia a ruc_padron. Como el legacy (Importruc.exe), agrega solo los que faltan. Lee la copia, no el servidor en uso.
Uso (en el servidor): cargar_ruc.py DSN_POSTGRES"""
import os, sys
import psycopg, pymysql

my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="latin1", ssl_disabled=True, cursorclass=pymysql.cursors.SSCursor)
with psycopg.connect(sys.argv[1]) as pg, my.cursor() as c, pg.cursor() as p:
    p.execute("CREATE TEMP TABLE nuevo (ruc text, dv text, nombre text) ON COMMIT DROP")
    c.execute("SELECT RUC, DV, CAST(NOMBRE AS BINARY) FROM ruc")
    with p.copy("COPY nuevo FROM STDIN") as cp:
        leidos = 0
        for r in c:
            cp.write_row([(x.decode() if isinstance(x, bytes) else x or "").strip() for x in r]); leidos += 1
    p.execute("INSERT INTO ruc_padron (ruc, dv, nombre) SELECT upper(ruc), dv, nombre FROM nuevo WHERE ruc <> '' AND nombre <> '' ON CONFLICT DO NOTHING")
    print("leidos", leidos, "agregados", p.rowcount)
