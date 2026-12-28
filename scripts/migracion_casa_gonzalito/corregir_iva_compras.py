"""Tasa de IVA de los renglones de compra migrados con 0 (07-05): negativos y todo lo anterior a jun-2021.
Lee la copia del legacy (lector.cnf) y solo toca renglones que hoy estan en 0.   uso: corregir_iva_compras.py DSN [--aplicar]"""
import sys, uuid
from pathlib import Path
import psycopg, pymysql

NS = uuid.UUID("c0a5a600-0000-4000-8000-000000000001")
my = pymysql.connect(read_default_file=str(Path.home() / "casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", ssl_disabled=True)
with my.cursor() as c:
    c.execute("""SELECT IDITEMCOMPRAS, CASE WHEN GRAV10<>0 THEN 10 WHEN GRAV5<>0 THEN 5 WHEN GRAV10 IS NULL AND IMPUESTO IN (5,10) THEN IMPUESTO END t
                 FROM item_compras HAVING t IS NOT NULL""")
    b = "".join(f"{uuid.uuid5(NS, f'item_comp:{i}')}\t{t}\n" for i, t in c.fetchall())
with psycopg.connect(sys.argv[1]) as pg, pg.cursor() as c:
    c.execute("SET LOCAL statement_timeout='110s'"); c.execute("CREATE TEMP TABLE t(id uuid primary key, tasa numeric) ON COMMIT DROP")
    with c.copy("COPY t FROM STDIN") as cp: cp.write(b)
    c.execute("SELECT count(*), count(i.id), count(*) FILTER (WHERE i.iva_tasa<>t.tasa AND i.iva_tasa<>0) FROM t LEFT JOIN purchase_order_items i USING(id)")
    print("legacy con tasa, encontrados aca, con otra tasa distinta de 0:", c.fetchone())
    c.execute("UPDATE purchase_order_items i SET iva_tasa=t.tasa FROM t WHERE i.id=t.id AND i.iva_tasa=0"); print("corregidos:", c.rowcount)
    if "--aplicar" not in sys.argv: pg.rollback(); print("ensayo: no se guardo nada")
