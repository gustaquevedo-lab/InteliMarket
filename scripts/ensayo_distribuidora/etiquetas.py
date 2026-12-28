"""06-21: etiquetas de facturas de compra reales y de «precios cambiados», contra lo que imprime Etiquetas.exe (copia del 24/12). No escribe.
En el servidor, desde repo_ui: PYTHONPATH=. python /tmp/etiquetas.py [cuantas facturas]"""
import asyncio, os, sys, uuid
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import pymysql
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
import api.src.main  # noqa: F401
from api.src.label_printing.schemas import LabelSourceFilter
from api.src.label_printing.service import resolve_label_items

CID = "00000000-0000-0000-0000-000000000010"
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
NS = uuid.UUID("c0a5a600-0000-4000-8000-000000000001")
ID_COMPRA = lambda i: uuid.uuid5(NS, f"comp:{i}")
SEL = "p.CODIGO, p.COD_BARRA, v.PRECIO1, v.PRECIO2, v.CANTIDAD2, p.IMPUESTO"
iva = lambda x, t: int((Decimal(str(x or 0)) * (100 + int(t if t in (0, 5, 10) else 10)) / 100).quantize(Decimal(1), ROUND_HALF_UP))


def comparar(que, legacy, items):
    aca = {i.sku: i for i in items}
    malos, may, sin = [], 0, 0
    for cod, barra, p1, p2, c2, t, *cant in legacy:
        i = aca.get(cod.strip())
        if not i:
            malos.append((cod, "falta")); continue
        p1, p2 = iva(p1, t), iva(p2, t)
        esperado = (int(c2), p2) if c2 and int(c2) > 1 and 0 < p2 < p1 else None  # con otro valor el cartel anunciaría un mayorista que no conviene
        tramo = next(((e.min_qty, int(e.precio_unitario)) for e in i.escalas if e.min_qty == int(c2 or 0)), None)
        may += esperado is not None; sin += esperado is None
        if int(i.precio_venta) != p1 or tramo != esperado or (i.codigo_barra or "").strip() != (barra or "").strip() or (cant and i.cantidad != int(cant[0])):
            malos.append((cod, (int(i.precio_venta), tramo, i.codigo_barra, i.cantidad), (p1, esperado, barra, *cant)))
    print(que, f"{len(legacy)} en Columbia, {len(items)} aca, {may} con mayorista, {sin} sin; {len(malos)} distintos", malos[:4])
    return len(malos) + abs(len(items) - len(legacy))


async def main():
    e = create_async_engine(os.getenv("DB", "postgresql+asyncpg://intelimarket@127.0.0.1:5455/pantallas")); tot = 0
    async with AsyncSession(e) as db:
        n = int((sys.argv[1:] or [10])[0])
        my.execute("SELECT f.IDFACCOMPRAS, COUNT(DISTINCT i.IDPRODUCTO) n FROM fac_compras f JOIN item_compras i ON i.IDFACCOMPRAS = f.IDFACCOMPRAS WHERE f.FECHA >= '2026-11-01' GROUP BY 1 HAVING n > 4 ORDER BY 1 DESC LIMIT %s", (n,))
        for idf, _ in my.fetchall():
            my.execute(f"SELECT DISTINCT {SEL}, 1 FROM productos p JOIN precios_ventas v ON v.CODIGO = p.CODIGO JOIN item_compras i ON i.IDPRODUCTO = p.CODIGO WHERE i.IDFACCOMPRAS = %s", (idf,))
            tot += comparar(f"compra {idf}:", my.fetchall(), await resolve_label_items(db, CID, LabelSourceFilter(purchase_order_id=ID_COMPRA(idf))))
        for dias in (date(2026, 12, 24), date(2026, 12, 17), date(2026, 11, 24)):
            my.execute(f"SELECT {SEL} FROM productos p JOIN precios_ventas v ON v.CODIGO = p.CODIGO WHERE v.PRECIO1 > 0 AND v.FECMOD >= %s AND p.INACTIVO = 0", (dias,))
            tot += comparar(f"cambiados desde {dias}:", my.fetchall(), await resolve_label_items(db, CID, LabelSourceFilter(precios_desde=dias)))
    print("DIFER" if tot else "TODO IGUAL", tot)
asyncio.run(main())
