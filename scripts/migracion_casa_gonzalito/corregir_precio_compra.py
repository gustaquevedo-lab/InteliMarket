"""Una sola vez: purchase_order_items.precio_unitario quedo por BULTO con cantidad en unidades; se pasa a precio por unidad.
  python corregir_precio_compra.py [--aplicar]     (lee la copia del legacy, no el servidor en uso)"""
import os, sys, uuid
import psycopg, pymysql
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sync_incremental import NS, money
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", ssl_disabled=True, read_timeout=120)
with my.cursor() as c:
    c.execute("SELECT IDITEMCOMPRAS, PPRECIOCOSTO, PPRECIOCOSTO * PCANTIDAD / CANTIDAD FROM item_compras WHERE CANTIDAD <> 0 AND PCANTIDAD <> 0 AND CANTIDAD <> PCANTIDAD")
    f = [(str(uuid.uuid5(NS, f"item_comp:{i}")), money(a), money(b)) for i, a, b in c.fetchall()]
url = os.getenv("DB_ENSAYO") or next(l.split("=", 1)[1].strip().strip('"') for l in open(".env") if l.startswith("DATABASE_URL=")).replace("+asyncpg", "")
pg = psycopg.connect(url); c = pg.cursor()
c.execute("CREATE TEMP TABLE t(id uuid PRIMARY KEY, viejo numeric, nuevo numeric)")
with c.copy("COPY t FROM STDIN") as cp:
    for r in f: cp.write_row(r)
# solo donde sigue el valor por bulto: correrlo dos veces no cambia nada
c.execute("UPDATE purchase_order_items i SET precio_unitario = t.nuevo FROM t WHERE i.id = t.id AND i.precio_unitario = t.viejo AND t.viejo <> t.nuevo")
print("lineas por bulto en el legacy:", len(f), "corregidas:", c.rowcount)
pg.commit() if "--aplicar" in sys.argv else (pg.rollback(), print("ensayo: sin guardar, use --aplicar"))
