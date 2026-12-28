"""06-05 en la copia: vender con y sin stock, desde un depósito y sin decir cuál; el kardex baja lo mismo que la existencia. Desde repo_ui: PYTHONPATH=. python venta_deposito.py"""
import asyncio
from decimal import Decimal
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
import api.src.actividades.models  # noqa: F401  (clave foránea de sale_items)
from api.src.sales.schemas import SaleCreate, SaleItemInput
from api.src.sales.service import create_sale
CID = "00000000-0000-0000-0000-000000000010"


async def main():
    e = create_async_engine("postgresql+asyncpg://intelimarket@127.0.0.1:5455/pantallas"); mal = 0
    async with AsyncSession(e, expire_on_commit=False) as db:
        uno = lambda q, **p: db.execute(text(q), p)
        r = (await uno("""SELECT s.product_id, s.warehouse_id, s.cantidad, w.nombre, p.sku FROM stock s JOIN warehouses w ON w.id=s.warehouse_id JOIN products p ON p.id=s.product_id
                          WHERE p.company_id=:c AND p.activo AND p.tipo<>'servicio' AND s.cantidad BETWEEN 20 AND 200 AND EXISTS (SELECT 1 FROM stock x WHERE x.product_id=p.id AND x.warehouse_id<>s.warehouse_id AND x.cantidad>s.cantidad+50)
                          ORDER BY p.sku LIMIT 1""", c=CID)).first()
        cli = (await uno("SELECT id FROM customers WHERE company_id=:c AND activo LIMIT 1", c=CID)).scalar()
        u = (await uno("SELECT id FROM users LIMIT 1")).scalar()
        foto = lambda: uno("SELECT warehouse_id, cantidad FROM stock WHERE product_id=:p ORDER BY 1", p=r.product_id)
        antes = {x[0]: x[1] for x in (await foto()).fetchall()}; print(f"producto {r.sku} en {r.nombre}: {r.cantidad}; otros depósitos: {[v for k, v in antes.items() if k != r.warehouse_id]}")
        for que, wh, n, debe in (("más de lo que hay ahí, aunque otro depósito tenga", r.warehouse_id, r.cantidad + 1, False), ("sin decir el depósito", None, 1, False), ("con stock", r.warehouse_id, 5, True)):
            sid = None
            try:
                v = await create_sale(db, SaleCreate(company_id=CID, warehouse_id=wh, customer_id=cli, condicion="contado", tipo_comprobante="ticket", user_id=u, items=[SaleItemInput(product_id=r.product_id, cantidad=Decimal(n), precio_unitario=Decimal(1000))]))
                await db.commit(); sid = v.id; res = "vendió"
            except ValueError as x: await db.rollback(); res = str(x)
            ahora = {x[0]: x[1] for x in (await foto()).fetchall()}; esp = {**antes, r.warehouse_id: antes[r.warehouse_id] - (n if debe else 0)}
            kardex = (await uno("SELECT COALESCE(SUM(cantidad),0) FROM inventory_movements WHERE referencia_id=:s AND warehouse_id=:w", s=sid, w=r.warehouse_id)).scalar() if sid else 0
            ok = (sid is not None) == debe and ahora == esp and int(kardex) == (-n if debe else 0); mal += not ok; print("OK   " if ok else "DIFER", que, "->", res, "| kardex", int(kardex))
            if sid:
                c = (await uno("SELECT m.costo_unitario, i.costo_unitario, p.costo_promedio FROM inventory_movements m JOIN sale_items i ON i.sale_id=m.referencia_id AND i.product_id=m.product_id JOIN products p ON p.id=m.product_id WHERE m.referencia_id=:s", s=sid)).first()
                bien = c[0] == c[1] and c[0] > 0; mal += not bien; print("OK   " if bien else "DIFER", "costo del kardex, de la venta y promedio:", *map(str, c))
    print("DIFERENCIAS:", mal)
asyncio.run(main())
