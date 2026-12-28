"""02-06 y 02-07: pedidos retenidos, la bandeja y su liberacion, en una base desechable.   retenidos.sh"""
import asyncio, os, sys, uuid
import pymysql
sys.path.insert(0, os.getcwd()); sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
os.environ.update(JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", SUELDOK_API_KEY="")
import api.src.main  # noqa: F401
from api.src.credit_accounts import service as cr
from api.src.sales_orders import service as so
from api.src.sales_orders.schemas import SalesOrderCreate, SalesOrderUpdate
from sync_incremental import NS
CID = "00000000-0000-0000-0000-000000000010"
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
mal = 0; u = lambda k: str(uuid.uuid5(NS, f"cli:{k}"))


def igual(que, a, b):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:500]} esperado {str(b)[:500]}", flush=True)


def filas(sql, *a): c.execute(sql, a); return c.fetchall()


async def main():
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID) | p)
        wh = (await q("SELECT s.warehouse_id::text FROM stock s JOIN warehouses w ON w.id=s.warehouse_id WHERE w.company_id=:c GROUP BY 1 ORDER BY sum(s.cantidad) DESC LIMIT 1")).scalar()
        prod = (await q("SELECT p.id::text, p.nombre, p.iva_tasa, p.precio_venta::int FROM stock s JOIN products p ON p.id=s.product_id WHERE s.warehouse_id=:w AND p.activo AND p.precio_venta BETWEEN 5000 AND 20000 ORDER BY s.cantidad-COALESCE(s.cantidad_reservada,0) DESC LIMIT 1", w=wh)).one()
        admin = (await q("SELECT u.id::text, (SELECT id::text FROM tenants LIMIT 1) FROM users u WHERE u.rol='super_admin' ORDER BY u.created_at LIMIT 1")).one()

        def linea(n, **k): return dict(product_id=prod[0], descripcion=prod[1], cantidad=n, precio_unitario=prod[3], iva_tasa=prod[2]) | k

        async def pedido(cli, n, cond, **k):
            return await so.create_order(db, SalesOrderCreate(company_id=CID, warehouse_id=wh, customer_id=cli, condicion=cond, items=[linea(n)], usar_precios_servidor=True, origen="oficina", **k))

        async def bandeja(): return {str(r.order_id): r for r in await cr.list_approval_requests(db, CID)}

        async def reservado(): return int((await q("SELECT cantidad_reservada FROM stock WHERE product_id=:p AND warehouse_id=:w", p=prod[0], w=wh)).scalar() or 0)

        async def deudas(cli): return int((await q("SELECT count(*) FROM accounts_receivable WHERE customer_id=:k", k=cli)).scalar())

        # 1) los clientes que vendio el legacy del 1 al 23 de diciembre: el mismo pedido, por contado y por credito
        tipos = {k.strip(): (t or "N").strip() for k, t in filas("SELECT IDCLIENTE, TIPO FROM limite_de_credito WHERE IDDIVISION=4 ORDER BY IDLIMITE")}
        cheque = {k.strip() for k, in filas("SELECT DISTINCT IDCLIENTES FROM cheques_recibidos WHERE COBRO=0 AND VALOR>0")}
        pagare = {k.strip() for k, in filas("SELECT DISTINCT IDCLIENTES FROM pagares WHERE COBRO=0 AND MONTO>0")}
        existe = {str(r[0]) for r in await q("SELECT id FROM customers WHERE company_id=:c")}
        dia = [k.strip() for k, in filas("SELECT DISTINCT IDCLIENTE FROM fac_ventas WHERE FECHA='2026-12-23'") if k and u(k.strip()) in existe]
        gente = dia[:] + [k for k in tipos if tipos[k] in "LCD" and k not in dia and u(k) in existe]
        dif, cuenta = [], {}
        for k in gente:
            t = tipos.get(k, "N")
            esperado = {"contado": "cancelado" if t == "C" else None if t in "LD" else "pagare_pendiente" if k in pagare else "cheques_plazo" if k in cheque else None,
                        "credito": {"L": None, "C": "cancelado", "D": "no_establecido"}.get(t, "no_habilitado")}
            for cond, esp in esperado.items():
                r = await cr.evaluate_credit_control(db, CID, u(k), cond, 100000); real = None if r["ok"] else r["codigo"]
                cuenta[(cond, esp or "pasa")] = cuenta.get((cond, esp or "pasa"), 0) + 1
                if real != esp and not (real in ("sin_cuenta", "inactivo") and esp == "no_habilitado"): dif.append((k, t, cond, real, esp))
        igual(f"retener o no segun la regla de PedCont, {len(gente)} clientes ({len(dia)} facturados el 23-dic): distintos", len(dif), 0); print("      ", dif[:6], {f"{a}/{b}": n for (a, b), n in cuenta.items()})

        # 2) credito no habilitado: retenido, en la bandeja, y al aprobar queda listo para cargar sin crear deuda todavia
        cli = u(next(k for k in dia if tipos.get(k, "N") == "N" and k not in cheque and k not in pagare))
        r0, d0 = await reservado(), await deudas(cli)
        o = await pedido(cli, 3, "credito"); b = await bandeja()
        igual("credito de un cliente N: retenido y en la bandeja", (o.estado, str(o.id) in b, await reservado() - r0), ("pendiente_aprobacion", True, 3))
        await so.update_order(db, str(o.id), SalesOrderUpdate(items=[linea(5)])); b = await bandeja()
        igual("al corregir la cantidad la bandeja muestra el monto nuevo", (int(b[str(o.id)].monto), await reservado() - r0), (int(o.total), 5))
        r = await cr.approve_credit_request(db, str(b[str(o.id)].id), admin[0], admin[1], "cliente conocido"); await db.refresh(o)
        s = (await q("SELECT estado, aprobado_por::text, aprobado_motivo, aprobado_at IS NOT NULL FROM credit_approval_requests WHERE order_id=:o", o=str(o.id))).one()
        igual("liberado: queda quien, cuando y por que", (r.get("error"), o.estado, tuple(s), str(o.id) in await bandeja(), await deudas(cli) - d0), (None, "aprobado", ("aprobado", admin[0], "cliente conocido", True), False, 0))

        # 3) rechazado: libera la mercaderia; corregido y reenviado vuelve a la bandeja
        o = await pedido(cli, 2, "credito"); sid = str((await bandeja())[str(o.id)].id); r1 = await reservado()
        await cr.reject_credit_request(db, sid, admin[0], admin[1], "debe mucho"); await db.refresh(o)
        igual("rechazado: sale de la bandeja y suelta la mercaderia", (o.estado, str(o.id) in await bandeja(), await reservado() - r1), ("rechazado", False, -2))
        for e in ("borrador", "pendiente_aprobacion"): await so.change_order_status(db, str(o.id), e)
        igual("reenviado: vuelve a la bandeja", (o.estado, str(o.id) in await bandeja(), await reservado() - r1), ("pendiente_aprobacion", True, 0))
        for e in ("borrador", "cancelado"): await so.change_order_status(db, str(o.id), e)
        igual("cancelado: no queda solicitud suelta en la bandeja", (o.estado, str(o.id) in await bandeja(), await reservado() - r1), ("cancelado", False, -2))

        # 4) retenido solo por la actividad, al contado: esta en la bandeja y al aprobar no crea cuenta a cobrar
        o = await pedido(cli, 4, "contado", estado="pendiente_aprobacion", retencion_motivo="actividades", retencion_detalle=[{"motivo": "presupuesto_insuficiente"}]); b = await bandeja()
        igual("retenido por actividad: en la bandeja, con su motivo", (o.estado, (b.get(str(o.id)) and b[str(o.id)].detalle)), ("pendiente_aprobacion", {"mensaje": "La actividad se pasa de lo permitido"}))
        if str(o.id) in b:
            await cr.approve_credit_request(db, str(b[str(o.id)].id), admin[0], admin[1]); await db.refresh(o)
            igual("aprobado: listo para cargar, sin cuenta a cobrar ni solicitud suelta", (o.estado, str(o.id) in await bandeja(), await deudas(cli) - d0), ("aprobado", False, 0))
        o = await pedido(cli, 4, "credito", estado="pendiente_aprobacion", retencion_motivo="actividades", retencion_detalle=[{"motivo": "presupuesto_insuficiente"}]); b = await bandeja()
        igual("por actividad y por credito: una sola solicitud con los dos motivos", (b[str(o.id)].motivo, b[str(o.id)].detalle["mensaje"]), ("no_habilitado, actividades", "La actividad se pasa de lo permitido. No esta Habilitado"))

        # 5) cliente con limite (S): un pedido que entra justo no se cuenta dos veces; al agrandarlo se retiene
        deben = {str(r[0]) for r in await q("SELECT DISTINCT customer_id FROM accounts_receivable WHERE estado IN ('pendiente','parcial')")}
        otro = u(next(k for k in dia if u(k) not in deben and tipos.get(k, "N") == "N" and u(k) != cli and k not in cheque and k not in pagare))
        precio = int((await so.cotizar(db, CID, otro, wh, SalesOrderCreate(company_id=CID, customer_id=otro, items=[linea(10)]).items))["total"])
        n = (await q("UPDATE credit_accounts SET tipo_credito='S', activo=true, limite_credito=:l, saldo_utilizado=0, saldo_disponible=:l WHERE customer_id=:k", l=precio, k=otro)).rowcount; await db.commit(); db.expire_all()
        for est in (None, "aprobado"):
            o = await pedido(otro, 10, "credito", estado=est)
            igual(f"pedido igual al limite, entra como {est or 'oficina'}", (n, o.estado), (1, "aprobado"))
            await so.change_order_status(db, str(o.id), "cancelado")
        o = await pedido(otro, 11, "credito"); igual("un poco mas que el limite: retenido", o.estado, "pendiente_aprobacion")
        o2 = await so.create_order(db, SalesOrderCreate(company_id=CID, warehouse_id=wh, customer_id=cli, condicion="contado", items=[linea(1, descuento_unitario=10)], usar_precios_servidor=True, origen="oficina"))
        igual("descuento a mano: espera a quien aprueba pedidos", (o2.estado, o2.retencion_motivo), ("pendiente_aprobacion", None))
    print("COMPLETO" if not mal else f"CON DIFERENCIAS: {mal}")

asyncio.run(main())
