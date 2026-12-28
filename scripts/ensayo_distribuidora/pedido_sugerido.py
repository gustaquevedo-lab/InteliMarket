"""07-21: el pedido sugerido contra la cuenta de PedcompSug.Exe hecha directo sobre Columbia, por producto. Corre en la copia.
PYTHONPATH=. python pedido_sugerido.py [DIAS] [DEPOSITO]. La venta se compara sin restar devoluciones (como el viejo) y despues restandolas."""
import asyncio, math, os, sys, uuid
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import pymysql
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from api.src.purchases.service import calculate_smart_replenishment_preview

NS = uuid.UUID("c0a5a600-0000-4000-8000-000000000001")
CID = "00000000-0000-0000-0000-000000000010"
DIAS, DEP = int((sys.argv[1:] or [7])[0]), int((sys.argv[2:] or [1])[0])
wid = str(uuid.uuid5(NS, f"wh:{DEP}"))
hoy = date.today(); fin = hoy.replace(day=1) - timedelta(days=1); ini = fin
for _ in range(2): ini = ini.replace(day=1) - timedelta(days=1)
ini = ini.replace(day=1); habiles = (fin - ini).days - 12


async def main():
    my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
    eng = create_async_engine(os.environ.get("BASE", "postgresql+asyncpg://intelimarket@127.0.0.1:5455/pantallas"))
    async with AsyncSession(eng) as db:
        r = await calculate_smart_replenishment_preview(db, CID, dias_cobertura=DIAS, warehouse_id=wid, limit=100000)
        nuestro = {i["sku"]: i for i in r["items"]}
        my.execute("SELECT i.IDPRODUCTOS, SUM(IF(f.FECHA < %s, i.CANTIDAD, 0)), SUM(IF(f.FECHA >= %s, i.CANTIDAD, 0)) FROM fac_ventas f JOIN item_ventas i ON i.IDVENTAS = f.IDFACVENTAS "
                   "WHERE f.FECHA >= %s AND i.IDDEPOSITO = %s GROUP BY 1", (fin + timedelta(1), fin + timedelta(1), ini, DEP))
        venta = {str(a): (Decimal(b), Decimal(c)) for a, b, c in my.fetchall()}
        my.execute("SELECT i.IDPRODUCTOS, SUM(i.CANTIDAD) FROM notacredito n JOIN itemnotacredito i ON i.IDNOTACREDITO = n.IDNOTACREDITO WHERE n.FECHA >= %s AND n.FECHA <= %s AND n.IDDEPOSITO = %s GROUP BY 1", (ini, fin, DEP))
        dev = {str(a): Decimal(b) for a, b in my.fetchall()}
        my.execute("SELECT CODIGO, CANT_CAJA FROM productos"); caja = {str(a): Decimal(b or 0) or Decimal(1) for a, b in my.fetchall()}
        print(f"metodo {r['metodo']}, {ini} a {fin}, {habiles} dias, para {DIAS} dias, deposito {DEP}, {len(nuestro)} productos")
        malv = malc = con = igual_viejo = 0
        for sku, i in nuestro.items():
            v, mes = venta.get(sku, (Decimal(0), Decimal(0))); d = dev.get(sku, Decimal(0))
            tres = sum(Decimal(str(i[f"ventas_mes_{k}"])) for k in (1, 2, 3)); v, d = round(v, 3), round(d, 3)
            if tres != v - d:
                malv += 1; malv < 9 and print("  DIFER venta", sku, i["nombre"], tres, "Columbia", v, "menos", d)
            def viejo(vend, dias):
                if not vend: return None
                x = max(Decimal(0), (vend / dias).quantize(Decimal("0.01"), ROUND_HALF_UP) * DIAS - Decimal(str(i["stock_actual"])))
                if not i["stock_actual"] and vend > 0 and x < 1: x = Decimal(1)
                return math.ceil(x / caja[sku])
            if v - d:
                con += 1
                if viejo(v - d, habiles) != i["cajas_sugeridas"]:
                    malc += 1; malc < 9 and print("  DIFER cajas", sku, i["nombre"], i["cajas_sugeridas"], "Columbia", viejo(v - d, habiles))
                igual_viejo += viejo(v, habiles) == i["cajas_sugeridas"]
        print(f"ventas de 3 meses: {malv} distintos; cajas: {con} productos con venta, {malc} distintos; sin restar devoluciones coincidirian {igual_viejo}")
        print("piden", sum(1 for i in nuestro.values() if i["cajas_sugeridas"]), "productos,", sum(i["cajas_sugeridas"] for i in nuestro.values()), "cajas")
asyncio.run(main())
