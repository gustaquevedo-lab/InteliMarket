"""02-18: en una base desechable.   faltantes.sh
1) las reservas reales del legacy cargadas como pedidos: lo pedido, la existencia y lo que falta contra sus tablas
2) un pedido retenido por credito aparta la mercaderia: otro no la puede usar hasta que se cancela"""
import asyncio, os, sys, uuid
import pymysql
sys.path.insert(0, os.getcwd()); sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from api.src.sales_orders.schemas import SalesOrderCreate
from api.src.sales_orders.service import change_order_status, create_order, list_faltantes
from sync_incremental import NS
CID = "00000000-0000-0000-0000-000000000010"
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
mal = 0


def igual(que, a, b):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:500]} legacy/esperado {str(b)[:500]}", flush=True)


def filas(sql): c.execute(sql); return c.fetchall()


async def main():
    res = {(int(d), p.strip()): int(n) for d, p, n in filas("SELECT ID_DEPOSITO, IDPRODUCTO, SUM(CANTIDAD) FROM reservas GROUP BY 1,2 HAVING SUM(CANTIDAD)>0")}
    ex = {(int(d), p.strip()): int(round(float(n or 0))) for d, p, n in filas("SELECT ID_DEPOSITO, IDPRODUCTOS, EXISTENCIA FROM existencia")}
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID) | p)
        dep = {str(r[1]): str(r[0]) for r in await q("SELECT id, codigo FROM warehouses WHERE company_id=:c")}; prod = {r[1]: str(r[0]) for r in await q("SELECT id, sku FROM products WHERE company_id=:c")}
        cli = str((await q("SELECT customer_id FROM credit_accounts WHERE company_id=:c AND tipo_credito='N' LIMIT 1")).scalar())
        await q("UPDATE sales_orders SET estado='cancelado' WHERE estado IN ('borrador','pendiente_aprobacion','aprobado','en_preparacion','listo')")
        sin = [k for k in res if f"D{k[0]}" not in dep or k[1] not in prod]; print("       reservas sin deposito o producto aca:", sin)
        for d in sorted({k[0] for k in res}):   # dos pedidos por deposito: el informe los tiene que sumar
            for mitad in (0, 1):
                o = str(uuid.uuid4()); await q("INSERT INTO sales_orders(id,company_id,warehouse_id,customer_id,numero,estado,condicion,total) VALUES(:o,:c,:w,:k,:n,'aprobado','contado',0)", o=o, w=dep[f"D{d}"], k=cli, n=f"ENSAYO-{d}-{mitad}")
                for (dd, p), n in res.items():
                    x = n // 2 if mitad else n - n // 2
                    if dd == d and x and (dd, p) not in sin: await q("INSERT INTO sales_order_items(id,order_id,product_id,cantidad,precio_unitario,total) VALUES(gen_random_uuid(),:o,:p,:n,1,0)", o=o, p=prod[p], n=x)
        await db.commit()
        todo = {(f["warehouse_id"], f["product_id"]): (f["pedido"], f["existencia"], f["faltante"]) for f in await list_faltantes(db, CID, None, True)}
        esp = {(dep[f"D{d}"], prod[p]): (n, ex.get((d, p), 0), max(0, n - max(0, ex.get((d, p), 0)))) for (d, p), n in res.items() if (d, p) not in sin}
        dif = [(k, todo.get(k), v) for k, v in esp.items() if todo.get(k) != v]
        igual(f"pedido, existencia y falta de {len(esp)} productos ({sum(v[0] for v in esp.values())} unidades): distintos", len(dif), 0); print("      ", dif[:4])
        solo = await list_faltantes(db, CID); igual("los que faltan", len(solo), sum(v[2] > 0 for v in esp.values())); print("       faltan", sum(f["faltante"] for f in solo), "unidades;", [(f["sku"], f["faltante"], [d["numero"] for d in f["detalle"]]) for f in solo[:3]])
        igual("cada faltante dice en que pedidos, y suman lo pedido", [f["sku"] for f in solo if sum(d["cantidad"] for d in f["detalle"]) != f["pedido"]], [])
        w = dep["D6"]; igual("un solo deposito", {f["warehouse_id"] for f in await list_faltantes(db, CID, w, True)}, {w} if any(k[0] == 6 for k in res) else set())
        await q("UPDATE sales_orders SET estado='cancelado' WHERE numero LIKE 'ENSAYO-%'"); await db.commit(); igual("cancelados, no falta nada", len(await list_faltantes(db, CID, None, True)), 0)

        p, w, hay, ya = (await q("SELECT s.product_id, s.warehouse_id, s.cantidad, coalesce(s.cantidad_reservada,0) FROM stock s JOIN products p ON p.id=s.product_id WHERE p.company_id=:c AND p.activo AND p.iva_tasa=10 AND s.cantidad-COALESCE(s.cantidad_reservada,0) BETWEEN 20 AND 60 AND EXISTS (SELECT 1 FROM price_list_items i WHERE i.product_id=p.id AND i.precio>0) LIMIT 1")).one(); libre = int(hay - ya)
        pedir = lambda n, cond: create_order(db, SalesOrderCreate(company_id=CID, warehouse_id=w, customer_id=cli, condicion=cond, items=[{"product_id": p, "cantidad": n, "precio_unitario": 1000, "iva_tasa": 10}]))
        o = await pedir(libre, "credito"); oid = str(o.id); igual("pedido retenido por credito", o.estado, "pendiente_aprobacion")
        async def intento(n):
            try: r = await pedir(n, "contado"); return r.estado
            except ValueError as e: await db.rollback(); return str(e)
        r = await intento(1); igual("otro pedido no usa lo apartado", "Stock disponible insuficiente" in r and "disponible=0" in r, True)
        await change_order_status(db, oid, "rechazado")
        r = await intento(1); igual("rechazado el primero, el otro entra", "insuficiente" in r, False)
    print("CON DIFERENCIAS" if mal else "COMPLETO")
asyncio.run(main())
