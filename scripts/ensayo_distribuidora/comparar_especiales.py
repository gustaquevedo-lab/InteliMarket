"""01-05: precio que calcula InteliMarket para los clientes con precio especial contra lo que el legacy les facturó.
Solo líneas vendidas después del último cambio de precio del producto (el legacy no guarda el precio de lista viejo).
  cd repo && python ../comparar_especiales.py [base] [desde]        lee las dos copias, no escribe"""
import asyncio, collections, configparser, os, sys, uuid
BASE, DESDE = (sys.argv + ["pantallas", "2026-06-01"][len(sys.argv) - 1:])[1:3]
os.environ.update(DATABASE_URL=f"postgresql+asyncpg://intelimarket@127.0.0.1:5455/{BASE}", JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40)
sys.path.insert(0, ".")
import pymysql
from sqlalchemy import text
import api.src.main  # noqa: F401  registra los modelos
from api.src.db import async_session_factory as S
from api.src.distribuidora.pricing_policy import resolve_customer_product_prices as precios
CID = "00000000-0000-0000-0000-000000000010"
c = configparser.ConfigParser(); c.read(os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf")); k = {a: b.strip("'\"") for a, b in c["client"].items()}
cu = pymysql.connect(host=k.get("host", "127.0.0.1"), port=int(k.get("port", 3306)), user=k["user"], password=k.get("password", ""), db="columbia", charset="utf8").cursor()
def q(s): cu.execute(s); return cu.fetchall()


async def main():
    async with S() as db:
        reglas = {(str(a), str(b)): float(p) for a, b, p in (await db.execute(text("""SELECT DISTINCT ON (r.customer_id, p.id) c.codigo_legacy, p.sku, r.porcentaje FROM customer_price_rules r JOIN customers c ON c.id=r.customer_id
            JOIN products p ON p.id=r.product_id OR p.linea_id=r.linea_id OR p.supplier_id=r.supplier_id ORDER BY r.customer_id, p.id, (r.product_id IS NULL), (r.linea_id IS NULL)"""))).fetchall()}
        ic = dict((str(a), b) for a, b in (await db.execute(text("SELECT codigo_legacy, id FROM customers WHERE id IN (SELECT customer_id FROM customer_price_rules)"))).fetchall())
        ip = dict((str(a), b) for a, b in (await db.execute(text("SELECT sku, id FROM products"))).fetchall())
        cl = {a for a, _ in reglas}; F = {f[0]: f for f in q(f"SELECT IDFACVENTAS, IDCLIENTE, FECHA FROM fac_ventas WHERE FECHA>='{DESDE}'") if str(f[1]).strip() in cl}
        cambio = {str(a).strip(): b for a, b in q("SELECT CODIGO, FECMOD FROM precios_ventas")}; ids = list(F); n, dif = collections.Counter(), []
        I = [r for i in range(0, len(ids), 500) for r in q("SELECT IDVENTAS, IDPRODUCTOS, CANTIDAD, PRECVENTA FROM item_ventas WHERE IDVENTAS IN (%s)" % ",".join(map(str, ids[i:i + 500])))]
        for v, p, cant, pv in I:
            cli, sku = str(F[v][1]).strip(), str(p).strip()
            if (cli, sku) not in reglas: continue
            if cambio.get(sku) and cambio[sku].date() >= F[v][2]: n["precio cambió después: no comparable"] += 1; continue
            x = int((await precios(db, CID, ic[cli], {ip[sku]: cant})).get(ip[sku], 0)); d = x - round(pv)
            n["igual" if d == 0 else "1 o 2 Gs. más por el redondeo hacia arriba" if d in (1, 2) else "distinto"] += 1
            if d not in (0, 1, 2): dif.append((str(F[v][2]), v, cli, sku, cant, reglas[cli, sku], x, pv))
    print(dict(n)); [print("DIFER fecha %s factura %s cliente %s producto %s x%g regla %s%%: InteliMarket %s, legacy %s" % d) for d in dif[:60]]
asyncio.run(main())
