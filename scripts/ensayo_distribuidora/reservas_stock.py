"""06-10: en una base desechable.   reservas_stock.sh
1) corre la copia de reservas del conector y compara, producto por producto y deposito por deposito, disponible = existencia - reservas del legacy
2) un traslado por mas de lo disponible se rechaza y uno por lo disponible aparta la mercaderia"""
import asyncio, os, sys, uuid
import psycopg, pymysql
sys.path.insert(0, os.getcwd()); sys.path.insert(0, "scripts/migracion_casa_gonzalito")
import api.src.main  # noqa: F401  (registra todos los modelos)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
import sync_incremental as si
from api.src.inventory import service as inv
from api.src.inventory.schemas import TransferCreate
CID = "00000000-0000-0000-0000-000000000010"
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True)
PRAL = "33f0f489-7e2a-5e19-8008-778088ada0a6"
mal = 0


def igual(que, a, b):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:400]} legacy/esperado {str(b)[:400]}", flush=True)


def filas(sql):
    with my.cursor() as c: c.execute(sql); return c.fetchall()


async def main():
    clave = lambda d, p: (str(si.wh_uuid(d)), str(uuid.uuid5(si.NS, f"prod:{str(p).strip()}")))
    ex = {}   # los depositos 0 y 9999, que el legacy no tiene en su lista, van juntos al deposito principal
    for d, p, n in filas("SELECT ID_DEPOSITO, IDPRODUCTOS, EXISTENCIA FROM existencia"):
        if not p: continue
        if 1 <= int(d) <= 11: ex[clave(d, p)] = int(round(float(n or 0)))
        else: k = (PRAL, clave(1, p)[1]); ex[k] = ex.get(k, 0) + int(round(float(n or 0)))
    res = {clave(d, p): int(n) for d, p, n in filas("SELECT ID_DEPOSITO, IDPRODUCTO, SUM(CANTIDAD) FROM reservas GROUP BY 1,2 HAVING SUM(CANTIDAD)>0")}
    pg = psycopg.connect(os.environ["DATABASE_URL"].replace("+asyncpg", ""))
    si.sync_reservas(pg, my)
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        im = {(str(r[0]), str(r[1])): (int(r[2]), int(r[3] or 0)) for r in await db.execute(text(
            "SELECT s.warehouse_id, s.product_id, s.cantidad, s.cantidad_reservada FROM stock s JOIN warehouses w ON w.id=s.warehouse_id WHERE w.company_id=:c"), dict(c=CID))}
        print("       productos y depositos:", len(im), "con reserva en el legacy:", len(res), "unidades:", sum(res.values()))
        igual("reservas sin fila de stock aca", [k for k in res if k not in im], [])
        igual("disponible distinto en los reservados", {k: (im[k][0] - im[k][1], ex.get(k, 0) - n) for k, n in res.items() if k in im and im[k][0] - im[k][1] != ex.get(k, 0) - n}, {})
        igual("reservado donde el legacy no reserva", [k for k, v in im.items() if v[1] and k not in res], [])
        igual("disponible distinto en el resto", {k: (v[0], ex.get(k, 0)) for k, v in im.items() if k not in res and v[0] != ex.get(k, 0)}, {})
        n = 0
        for (w, p), r in res.items():
            hay = im[w, p][0] - r
            if hay <= 0: continue
            destino = next(k[0] for k in im if k[0] != w); n += 1
            def cuerpo(x): return TransferCreate(company_id=CID, warehouse_origen_id=w, warehouse_destino_id=destino, items=[dict(product_id=p, cantidad=x)])
            try: await inv.create_transfer(db, cuerpo(hay + 1)); igual("traslado por mas de lo disponible", "aceptado", "rechazado")
            except ValueError: pass
            await db.rollback()
            await inv.create_transfer(db, cuerpo(hay)); s = await inv.get_stock(db, w, p)
            if (s.cantidad, s.cantidad_reservada) != im[w, p][:1] + (im[w, p][0],): igual("traslado por lo disponible", (s.cantidad, s.cantidad_reservada), (im[w, p][0], im[w, p][0]))
            await db.rollback()
        igual("productos con traslado probado", n > 0, True); print("       traslados probados:", n)
        for x in (0, -5):
            try: await inv.create_transfer(db, cuerpo(x)); igual(f"traslado por {x}", "aceptado", "rechazado")
            except ValueError as e: igual(f"traslado por {x} rechazado", bool(str(e)), True)
            await db.rollback()
    print("COMPLETO" if not mal else f"CON DIFERENCIAS: {mal}")


asyncio.run(main())
