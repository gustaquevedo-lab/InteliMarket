"""08-28: detalle de ventas por proveedor contra item_ventas de la copia de Columbia (solo facturas). Solo lee. En el servidor:
eval "$(grep '^export' ~/casa-gonzalito/auditoria_dic/im)"; DSN=... PYTHONPATH=. python detalle_ventas.py 2026-10-01 2026-10-31 ..."""
import asyncio, os, sys, time
from collections import defaultdict
from datetime import date
import pymysql
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from api.src.reports import comercial as K


async def main():
    my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="latin1", ssl_disabled=True).cursor()
    mal = 0
    async with AsyncSession(create_async_engine(os.environ["DSN"])) as db:
        for d, h in zip(sys.argv[1::2], sys.argv[2::2]):
            t = time.time(); inf = await K.detalle_ventas(db, "00000000-0000-0000-0000-000000000010", date.fromisoformat(d), date.fromisoformat(h)); t1 = time.time() - t
            nos = defaultdict(lambda: [0, 0.0, 0, 0.0])
            for f in inf["filas"]:
                if f["tipo"] == "Venta":
                    x = nos[f["codigo"]]; x[0] += 1; x[1] += f["cantidad"]; x[2] += f["total"]; x[3] += f["cajas"] or 0
            my.execute("""SELECT i.IDPRODUCTOS, COUNT(*), SUM(i.CANTIDAD), SUM(ROUND((i.PRECVENTA-i.DESCUENTO)*i.CANTIDAD)), MAX(p.ID_PROVEEDOR) FROM item_ventas i JOIN fac_ventas f ON f.NUMFAC=i.NUMFAC
                LEFT JOIN productos p ON p.CODIGO=i.IDPRODUCTOS WHERE f.FECHA BETWEEN %s AND %s GROUP BY i.IDPRODUCTOS""", (d, h))
            leg = {str(r[0]).strip(): (int(r[1]), float(r[2]), int(r[3]), r[4]) for r in my.fetchall()}
            igual = [k for k in leg.keys() | nos.keys() if k in leg and k in nos and abs(leg[k][1] - nos[k][1]) < 0.01 and abs(leg[k][2] - nos[k][2]) <= leg[k][0]]
            dif = sorted((leg.keys() | nos.keys()) - set(igual), key=lambda k: -abs(leg.get(k, (0, 0, 0))[2] - nos[k][2])); mal += len(dif)
            quien, a, b = {f["codigo"]: f["proveedor"] for f in inf["filas"]}, defaultdict(int), defaultdict(int)
            for k, v in leg.items(): a[v[3]] += v[2]
            prov = defaultdict(set)
            for k, v in nos.items():
                if k in leg: b[leg[k][3]] += v[2]; prov[leg[k][3]].add(quien[k])
            mezcla = {k: v for k, v in prov.items() if len(v) > 1}; mal += len(mezcla); print("   proveedores", len(a), "con diferencia mayor a 1.000:", {k: a[k] - b[k] for k in a if abs(a[k] - b[k]) > 1000}, "| proveedor de Columbia repartido en varios nuestros:", mezcla)
            print(d, h, f"{len(inf['filas'])} renglones en {t1:.1f} s | productos iguales {len(igual)}, distintos {len(dif)} | Columbia {sum(v[2] for v in leg.values())} nuestro {sum(v[2] for v in nos.values())} | {len(prov)} proveedores")
            for k in dif[:6]: print("   DIFER", k, leg.get(k), nos[k])
    print("DIFERENCIAS:", mal)
asyncio.run(main())
