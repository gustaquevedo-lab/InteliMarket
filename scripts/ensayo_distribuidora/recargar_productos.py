import os, sys
os.environ["PG_DSN"] = "postgresql://intelimarket@127.0.0.1:5455/base_ensayo"   # solo la copia
sys.path[:0] = [".", "scripts/migracion_casa_gonzalito"]; sys.argv = ["x", "--full"]
import pymysql, sync_incremental as s
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="latin1", ssl_disabled=True)
pg = s.pg_conn(); assert pg.info.port == 5455
s.sync_productos(pg, my, s.sync_categorias(pg, my), s.sync_proveedores(pg, my), full=True)
with pg.cursor() as c:
    c.execute("SELECT count(*),count(categoria_id),count(linea_id),(SELECT count(sector) FROM product_lines) FROM products"); print("productos, con categoria, con linea, lineas con sector:", c.fetchone())
    pg.commit(); pg.autocommit = True; c.execute("ANALYZE products"); c.execute("ANALYZE sales"); c.execute("ANALYZE sales_orders")
