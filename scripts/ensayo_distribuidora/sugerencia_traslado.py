"""06-12: el traslado sugerido por minimo y maximo contra la formula de TRANSAL sobre la existencia de Columbia de este momento, menos lo reservado para pedidos. No escribe.
En el servidor, desde scripts/migracion_casa_gonzalito: API=carpeta_con_api python sugerencia_traslado.py [origen destino]..."""
import asyncio, os, sys, uuid
sys.path.insert(0, os.getcwd())
args, sys.argv = sys.argv[1:], sys.argv[:1]
import sync_incremental as c
sys.path[:] = [x for x in sys.path if not os.path.exists(os.path.join(x, "api"))]; sys.path.insert(0, os.getenv("API", os.path.expanduser("~/intelimarket")))  # despues del conector, que carga la suya
for k in [k for k in sys.modules if k == 'api' or k.startswith('api.')]: del sys.modules[k]
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from api.src.inventory.service import get_suggested_transfers

pares = list(zip(args[::2], args[1::2])) or [("1", "2"), ("1", "4"), ("4", "1")]
with c.mysql_conn() as my, my.cursor() as cur:
    cur.execute("SELECT CODIGO FROM productos WHERE COALESCE(INACTIVO, 0) = 0"); activos = {str(r[0]).strip() for r in cur.fetchall()}
    cur.execute("SELECT ID_DEPOSITO, IDPRODUCTOS, EXISTENCIA, STOCKMIN, STOCKMAX FROM existencia WHERE ID_DEPOSITO IN %s", (tuple({x for p in pares for x in p}),))
    ex = {}
    for d, p, e, a, b in cur.fetchall():  # repetidos en el mismo deposito: vale el que tiene minimo
        k = (str(d), str(p).strip()); ex[k] = max(ex.get(k, (0, 0, 0)), (float(e or 0), int(a or 0), int(b or 0)), key=lambda x: (x[1], x[0]))


async def main():
    from sqlalchemy import text
    e = create_async_engine(os.environ["SOLO_LEER"], connect_args={"server_settings": {"default_transaction_read_only": "on"}})
    async with AsyncSession(e) as db:
        res = {(str(w), s): int(n) for w, s, n in (await db.execute(text("SELECT s.warehouse_id, p.sku, s.cantidad_reservada FROM stock s JOIN products p ON p.id=s.product_id WHERE s.cantidad_reservada>0"))).fetchall()}
        for o, d in pares:
            leg = {}
            for (dep, p), (hay, mn, mx) in ex.items():
                if dep == d and p in activos and hay < mn and mx:
                    n = min(mx - hay, ex.get((o, p), (0, 0, 0))[0] - res.get((str(c.wh_uuid(o)), p), 0))
                    if n > 0: leg[p] = int(n)
            filas = await get_suggested_transfers(db, str(c.COMPANY_ID), str(c.wh_uuid(o)), str(c.wh_uuid(d)))
            aca = {f["sku"]: int(f["cantidad_sugerida"]) for f in filas}
            dif = {p: (aca.get(p), leg.get(p)) for p in aca.keys() | leg.keys() if aca.get(p) != leg.get(p)}
            print(f"{o} -> {d}: Columbia {len(leg)} productos, {sum(leg.values())} u; aca {len(aca)}, {sum(aca.values())} u; distintos {len(dif)}", dict(list(dif.items())[:8]))
asyncio.run(main())
