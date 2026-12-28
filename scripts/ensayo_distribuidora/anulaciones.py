"""03-22 en una base desechable (anulaciones.sh): cada nota real de diciembre se rehace, se aprueba y se anula; existencia, deuda, linea de
credito, estado de la factura y libro tienen que quedar como antes. Despues, facturas propias: que se puede anular y que no."""
import asyncio, collections, os, subprocess, sys, time, uuid
from datetime import date
from types import SimpleNamespace as N
import pymysql
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sync_incremental import NS
import api.src.actividades.models  # la clave de sale_items
from api.src.integrated_finance import libro
from api.src.returns.schemas import ReturnApprove, ReturnCreate
from api.src.returns.service import anular_nota, approve_return, create_return
from api.src.ruta_caja.models import RouteLiquidation, RouteSession
from api.src.sales.schemas import SaleCreate
from api.src.sales.service import cancel_sale, create_sale
CID = "00000000-0000-0000-0000-000000000010"; C = uuid.UUID(CID)
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True, cursorclass=pymysql.cursors.DictCursor); c = my.cursor()
mal = 0; u = lambda k, i: str(uuid.uuid5(NS, f"{k}:{i}")); ent = lambda x: int(round(float(x or 0)))


def leg(sql, *a): c.execute(sql, a); return c.fetchall()
def ver(que, ok, dato=""):
    global mal
    mal += not ok; print("OK   " if ok else "DIFER", que, dato, flush=True)


async def main():
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID) | p)
        usr = (await q("SELECT id FROM users LIMIT 1")).scalar(); ver("libro activo", await libro.libro_activo(db, C))
        if sys.argv[1] == "notas":
            subprocess.run([sys.executable, "../sync_desde_copia.py", "--base=" + os.environ["DATABASE_URL"].rsplit("/", 1)[1], "--once=notas"], capture_output=True)
            notas = leg("SELECT * FROM notacredito WHERE FECHA >= '2026-12-01' ORDER BY IDNOTACREDITO"); its = collections.defaultdict(list)
            for x in leg("SELECT i.* FROM itemnotacredito i JOIN notacredito n USING(IDNOTACREDITO) WHERE n.FECHA >= '2026-12-01' ORDER BY i.ID"): its[x["IDNOTACREDITO"]].append(x)
            ids = [u("nc", n["IDNOTACREDITO"]) for n in notas]; facs = [u("fac", n["IDFACVENTA"]) for n in notas]
            await q("DELETE FROM return_items WHERE return_id = ANY(CAST(:i AS uuid[]))", i=ids); await q("DELETE FROM returns WHERE id = ANY(CAST(:i AS uuid[]))", i=ids)
            await q("UPDATE sales SET estado='completado' WHERE id = ANY(CAST(:f AS uuid[])) AND estado='devuelto'", f=facs)
            for x in leg("SELECT DISTINCT f.IDFACVENTAS f, f.IDDEPOSITO d FROM fac_ventas f JOIN notacredito n ON n.IDFACVENTA=f.IDFACVENTAS WHERE n.FECHA >= '2026-12-01'"): await q("UPDATE sales SET warehouse_id=:d WHERE id=:f AND warehouse_id IS NULL", f=u("fac", x["f"]), d=u("wh", x["d"] or 1))
            await db.commit()

            async def foto(sale_id, cli):
                return [[tuple(r) for r in (await q(s, s=sale_id, k=cli)).all()] for s in (
                    "SELECT s.id, s.cantidad FROM stock s WHERE s.product_id IN (SELECT product_id FROM sale_items WHERE sale_id=:s) AND s.cantidad<>0 ORDER BY 1",
                    "SELECT id, saldo_pendiente, estado FROM accounts_receivable WHERE sale_id=:s ORDER BY 1", "SELECT id, saldo_utilizado FROM credit_accounts WHERE customer_id=:k ORDER BY 1",
                    "SELECT estado FROM sales WHERE id=:s",
                    "SELECT a.codigo_legacy, SUM(CASE WHEN e.tipo='debe' THEN e.monto ELSE -e.monto END) FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.doc_id IN (SELECT id FROM returns WHERE sale_id=:s) GROUP BY 1 HAVING SUM(CASE WHEN e.tipo='debe' THEN e.monto ELSE -e.monto END)<>0")]
            t = time.time(); r = collections.Counter(); dif = []
            for n in notas:
                if time.time() - t > 45: break
                f, k, x = u("fac", n["IDFACVENTA"]), u("cli", n["IDCLIENTE"].strip()), its[n["IDNOTACREDITO"]]; antes = await foto(f, k)
                lin = {str(p): i for i, p in (await q("SELECT id, product_id FROM sale_items WHERE sale_id=:s", s=f)).all()}
                datos = dict(company_id=C, sale_id=f, motivo="otro", user_id=usr, es_descuento=bool(n["DESCUENTO"]), items=[dict(sale_item_id=None if n["DESCUENTO"] else lin.get(u("prod", y["IDPRODUCTOS"].strip())),
                    product_id=u("prod", y["IDPRODUCTOS"].strip()), descripcion="x", cantidad=y["CANTIDAD"], precio_unitario=ent(y["PRECVENTA"]), iva_tasa=y["TSIVA"]) for y in x])
                try: ret = await create_return(db, ReturnCreate(**datos)); ret = await approve_return(db, str(ret.id), ReturnApprove(aprobado_por=usr)); await db.commit()
                except ValueError: await db.rollback(); r["no entraron"] += 1; continue
                medio = await foto(f, k); r["con deuda rebajada"] += medio[1] != antes[1]; r["mueven existencia"] += medio[0] != antes[0]; r["factura devuelta entera"] += medio[3] != antes[3]; r["con asiento"] += medio[4] != antes[4]
                await anular_nota(db, C, ret.id, "ensayo", usr); await db.commit(); r["anuladas"] += 1
                fin = await foto(f, k)
                if fin != antes: dif.append((n["IDNOTACREDITO"], [(a, b) for a, b in zip(antes, fin) if a != b]))
            print("      ", dict(r), f"de {len(notas)}, {time.time() - t:.0f} s"); ver("todo queda como antes de la nota: distintas", not dif, dif[:3])

            return

        if sys.argv[1] == "pedidos":   # se anula la factura de un pedido del viaje: el pedido vuelve y se factura en otra carga
            from api.src.sales_orders.schemas import SalesOrderCreate
            from api.src.sales_orders.service import create_order
            from api.src.viajes import service as vj
            from api.src.viajes.schemas import BatchInvoiceRequest, TripCreate, TripStopAssign
            cli = (await q("SELECT id FROM customers WHERE company_id=:c AND activo AND NOT credito_preventa_habilitado LIMIT 1")).scalar()
            prods = (await q("SELECT s.product_id, s.warehouse_id FROM stock s JOIN products p ON p.id=s.product_id WHERE p.company_id=:c AND p.activo AND s.cantidad-s.cantidad_reservada>500 AND p.iva_tasa=10 AND s.warehouse_id=(SELECT warehouse_id FROM stock GROUP BY 1 ORDER BY SUM(cantidad) DESC LIMIT 1) ORDER BY s.product_id LIMIT 3")).all(); dep, P = prods[0][1], [x[0] for x in prods]
            st = lambda: q("SELECT SUM(cantidad), SUM(cantidad_reservada) FROM stock WHERE warehouse_id=:d AND product_id = ANY(:p)", d=dep, p=P); s0 = tuple((await st()).one())
            async def pedido(n):
                o = await create_order(db, SalesOrderCreate(company_id=C, customer_id=cli, warehouse_id=dep, user_id=usr, estado="aprobado", usar_precios_servidor=False, evaluar_credito=False, items=[dict(product_id=x, cantidad=n, precio_unitario=11000, iva_tasa=10) for x in P])); await db.commit(); return o.id
            async def viaje(ids):
                t = await vj.create_trip(db, TripCreate(company_id=CID, cobrador_id=str(usr), patente="ENS001", fecha=date.today(), despachante_id=str(usr), warehouse_id=str(dep))); tid = str(t.id)
                await vj.update_trip_stops(db, tid, [TripStopAssign(sales_order_id=str(i), customer_id=str(cli), orden_visita=n + 1) for n, i in enumerate(ids)], CID)
                return tid, await vj.invoice_trip_batch(db, tid, CID, str(usr), BatchInvoiceRequest(emitir_sifen=False))
            ped = lambda i: q("SELECT o.estado, o.sale_id::text, (SELECT SUM(cantidad_pendiente) FROM sales_order_items WHERE order_id=o.id)::int, (SELECT COUNT(*) FROM trip_stops WHERE sales_order_id=o.id), o.rechazado_motivo FROM sales_orders o WHERE o.id=:i", i=i)
            via = lambda t: q("SELECT t.total_monto::int, r.monto_a_rendir::int, (SELECT COUNT(*) FROM trip_stops WHERE trip_id=t.id) FROM trips t LEFT JOIN route_sessions r ON r.id=t.route_session_id WHERE t.id=:t", t=t)
            a, b = await pedido(2), await pedido(5); t1, f1 = await viaje([a, b]); ver("viaje con dos pedidos facturado", tuple((await via(t1)).one()) == (231000, 231000, 2) and tuple((await st()).one()) == (s0[0] - 21, s0[1]), tuple((await via(t1)).one()))
            fb = (await ped(b)).one()[1]; db.expire_all(); await cancel_sale(db, fb, "error de carga", str(usr)); await db.commit()
            r = tuple((await ped(b)).one()); ver("anulada la factura, el pedido vuelve a aprobado, pendiente y fuera del viaje", r[:4] == ("aprobado", None, 15, 0), r)
            ver("el otro sigue facturado", (await ped(a)).one()[0] == "facturado"); ver("viaje y caja bajan por esa factura", tuple((await via(t1)).one()) == (66000, 66000, 1), tuple((await via(t1)).one()))
            ver("la mercaderia vuelve y queda apartada", tuple((await st()).one()) == (s0[0] - 6, s0[1] + 15), tuple((await st()).one()))
            db.expire_all(); t2, f2 = await viaje([b]); r = tuple((await ped(b)).one()); ver("se factura en otro viaje, con otra factura", r[0] == "facturado" and r[1] not in (None, fb) and tuple((await via(t2)).one()) == (165000, 165000, 1), r)
            ver("la mercaderia salio una sola vez y no queda nada apartado", tuple((await st()).one()) == (s0[0] - 21, s0[1]), tuple((await st()).one()))
            m = (await q("SELECT COALESCE(SUM(CASE WHEN tipo='debe' THEN monto ELSE -monto END),0), COUNT(*) FROM general_ledger_entries WHERE doc_id=CAST(:s AS uuid)", s=fb)).one(); g = (await q("SELECT COALESCE(SUM(ABS(x)),0) FROM (SELECT SUM(CASE WHEN tipo='debe' THEN monto ELSE -monto END) x FROM general_ledger_entries WHERE doc_id=CAST(:s AS uuid) GROUP BY account_id) z", s=fb)).scalar(); ver("la factura anulada no deja nada en el libro", g == 0, f"{m[1]} lineas")
            fb2 = r[1]; await q("UPDATE stock SET cantidad_reservada = cantidad_reservada + 1000000 WHERE warehouse_id=:d AND product_id=:p", d=dep, p=P[0]); await db.commit(); db.expire_all()
            await cancel_sale(db, fb2, "otra vez", str(usr)); await db.commit(); r = tuple((await ped(b)).one()); ver("si la mercaderia ya esta comprometida, se anula igual y el pedido queda rechazado con el motivo", r[0] == "rechazado" and "insuficiente" in (r[4] or ""), r)
            return

        if sys.argv[1] == "juntas":   # 24 personas haciendo su nota a la vez, con los mismos productos en distinto orden
            ps = (await q("SELECT s.product_id, s.warehouse_id FROM stock s JOIN products p ON p.id=s.product_id WHERE p.company_id=:c AND p.activo AND s.cantidad>1000 AND p.iva_tasa=10 AND s.warehouse_id=(SELECT warehouse_id FROM stock GROUP BY 1 ORDER BY SUM(cantidad) DESC LIMIT 1) LIMIT 8")).all()
            cli = (await q("SELECT id FROM customers WHERE company_id=:c LIMIT 1")).scalar(); dep = ps[0][1]; total = lambda: q("SELECT SUM(cantidad) FROM stock WHERE warehouse_id=:d AND product_id = ANY(:p)", d=dep, p=[x[0] for x in ps]); vs = []
            for n in range(24):   # cantidades distintas: dos ventas iguales seguidas son un doble clic
                v = await create_sale(db, SaleCreate(company_id=C, customer_id=cli, warehouse_id=dep, user_id=usr, tipo_comprobante="factura", items=[dict(product_id=x[0], cantidad=3 + n, precio_unitario=11000, iva_tasa=10) for x in ps])); await db.commit()
                vs.append((v.id, (await q("SELECT id, product_id FROM sale_items WHERE sale_id=:s", s=v.id)).all()))
            antes = (await total()).scalar(); await db.commit(); Ses = async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"], pool_size=24), expire_on_commit=False)

            async def una(n, v, li, anular):
                async with Ses() as d:
                    li = li[n % 8:] + li[:n % 8]
                    r = await create_return(d, ReturnCreate(company_id=C, sale_id=v, motivo="otro", warehouse_id=dep, user_id=usr, items=[dict(sale_item_id=a, product_id=b, cantidad=2, precio_unitario=11000, iva_tasa=10) for a, b in li])); await d.commit()
                    r = await approve_return(d, str(r.id), ReturnApprove(aprobado_por=usr)); await d.commit(); num = r.numero
                    if anular: await anular_nota(d, C, r.id, "ensayo", usr); await d.commit()
                    return num
            rs = await asyncio.gather(*(una(n, v, li, n % 2) for n, (v, li) in enumerate(vs)), return_exceptions=True); err = collections.Counter(type(getattr(e, "orig", e)).__name__ + " " + str(e)[:110] for e in rs if isinstance(e, Exception))
            ver("24 notas a la vez: con error", not err, dict(err)); ver("numeros distintos", len({x for x in rs if isinstance(x, str)}) == 24 - sum(err.values())); ver("existencia exacta", (await total()).scalar() - antes == 12 * 8 * 2, f"{(await total()).scalar() - antes} de {12 * 8 * 2}")
            return

        async def no(que, cosa, dice):
            try: await cosa; ver(que, False, "se dejo")
            except ValueError as e: ver(que, dice in str(e), str(e))
            await db.rollback()
        async def nota(venta, linea, cant, **mas):
            x = await create_return(db, ReturnCreate(company_id=C, sale_id=venta, motivo="otro", user_id=usr, items=[dict(sale_item_id=linea[0], product_id=linea[1], cantidad=cant, precio_unitario=linea[2], iva_tasa=10)], **mas))
            x = await approve_return(db, str(x.id), ReturnApprove(aprobado_por=usr)); await db.commit(); return N(id=x.id)
        otra = (await q("SELECT id FROM returns WHERE company_id=:c AND estado='aprobado' LIMIT 1")).scalar(); await no("nota del sistema anterior", anular_nota(db, C, otra, "x", usr), "sistema anterior")
        cli = (await q("SELECT customer_id FROM credit_accounts WHERE company_id=:c AND limite_credito>5000000 AND saldo_utilizado=0 LIMIT 1")).scalar()
        prod, dep = (await q("SELECT s.product_id, s.warehouse_id FROM stock s JOIN products p ON p.id=s.product_id WHERE p.company_id=:c AND p.activo AND s.cantidad>500 AND p.iva_tasa=10 LIMIT 1")).one()

        async def venta(cond, ses):
            v = await create_sale(db, SaleCreate(company_id=C, customer_id=cli, warehouse_id=dep, condicion=cond, route_session_id=ses, skip_credit_check=True, tipo_comprobante="factura", user_id=usr, items=[dict(product_id=prod, cantidad=10, precio_unitario=11000, iva_tasa=10)]))
            await libro.asentar_venta(db, v.id); await db.commit(); return N(id=v.id), (await q("SELECT id, product_id, precio_unitario FROM sale_items WHERE sale_id=:s", s=v.id)).one()
        ses = RouteSession(company_id=C, cobrador_id=usr, fecha=date.today(), created_by=usr); db.add(ses); await db.commit(); sid = ses.id
        stock = lambda: q("SELECT cantidad FROM stock WHERE product_id=:p AND warehouse_id=:d", p=prod, d=dep); s0 = (await stock()).scalar()
        deuda = lambda: q("SELECT (SELECT SUM(saldo_pendiente) FROM accounts_receivable WHERE sale_id=:s), (SELECT SUM(saldo_utilizado) FROM credit_accounts WHERE customer_id=:k), (SELECT SUM(saldo_disponible) FROM credit_accounts WHERE customer_id=:k), (SELECT string_agg(estado,',') FROM accounts_receivable WHERE sale_id=:s)", s=v.id, k=cli)
        v, l = await venta("credito", sid); d0 = tuple((await deuda()).one()); n1 = await nota(v.id, l, 4, route_session_id=sid); d1 = tuple((await deuda()).one())
        await no("factura con nota", cancel_sale(db, str(v.id), "x", str(usr)), "notas de crédito")
        await anular_nota(db, C, n1.id, "ensayo", usr); await db.commit(); d2 = tuple((await deuda()).one()); ver("la nota baja la deuda y al anularla vuelve", d0[0] == 110000 and d1[0] == 66000 and d2 == d0, f"{d0} -> {d1} -> {d2}"); await no("anular dos veces", anular_nota(db, C, n1.id, "x", usr), "Solo se anula")
        d9 = (await q("SELECT id FROM warehouses WHERE company_id=:c AND id<>:d LIMIT 1", d=dep)).scalar(); await q("DELETE FROM stock WHERE product_id=:p AND warehouse_id=:d", p=prod, d=d9); await db.commit()   # 06-06: deposito que nunca tuvo el producto
        en9 = lambda: q("SELECT cantidad FROM stock WHERE product_id=:p AND warehouse_id=:d", p=prod, d=d9); n9 = await nota(v.id, l, 3, route_session_id=sid, warehouse_id=d9); a9 = (await en9()).scalar(); s9 = (await stock()).scalar()
        await anular_nota(db, C, n9.id, "ensayo", usr); await db.commit(); k9 = [tuple(x) for x in (await q("SELECT tipo, cantidad, warehouse_id=:d FROM inventory_movements WHERE referencia_id=:i ORDER BY cantidad DESC", d=d9, i=n9.id)).all()]
        ver("devolver a un deposito sin fila de ese producto la crea, y anular la deja en cero en el mismo deposito", (a9, (await en9()).scalar(), (await stock()).scalar() - s9) == (3, 0, 0) and [x[1:] for x in k9] == [(3, True), (-3, True)], k9)
        ver("la nota deja de restar lo devuelto", bool(await nota(v.id, l, 10, route_session_id=sid)), "entra otra por las 10"); n2 = (await q("SELECT id FROM returns WHERE sale_id=:s AND estado='aprobado'", s=v.id)).scalar()
        await q("UPDATE notas_credito_debito SET cdc='1', sifen_estado='aprobado' WHERE sale_id=:s", s=v.id); await db.commit(); d = (await q("SELECT nota_credito_id FROM returns WHERE id=:i", i=n2)).scalar()
        if d: await no("nota aprobada por SIFEN", anular_nota(db, C, n2, "x", usr), "SIFEN")
        else: print("       (sin timbrado de notas en la copia: la nota no tiene documento electronico)")
        await q("UPDATE notas_credito_debito SET cdc=NULL WHERE sale_id=:s", s=v.id); await anular_nota(db, C, n2, "ensayo", usr); await db.commit()
        for estado, dice in (("aprobado", "CDC aprobado"), ("sin_respuesta", "CDC aprobado"), ("pendiente", "falta su respuesta")):
            await q("UPDATE sales SET cdc='1', sifen_estado=:e WHERE id=:s", s=v.id, e=estado); await db.commit(); db.expire_all(); await no(f"factura {estado} en SIFEN", cancel_sale(db, str(v.id), "x", str(usr)), dice)
        await q("UPDATE sales SET cdc=NULL, sifen_estado=NULL WHERE id=:s", s=v.id); await db.commit(); db.expire_all(); ver("factura sin SIFEN: se anula", (await cancel_sale(db, str(v.id), "ensayo", str(usr))).estado == "cancelado"); await db.commit()
        ver("existencia y deuda", ((await stock()).scalar(), (await q("SELECT COALESCE(SUM(saldo_pendiente),0) FROM accounts_receivable WHERE sale_id=:s", s=v.id)).scalar()) == (s0, 0), s0)
        w, lw = await venta("contado", sid); n3 = await nota(w.id, lw, 2, route_session_id=sid)
        await q("UPDATE route_sessions SET estado='cerrada', closed_at=now() WHERE id=:i", i=sid); await db.commit()
        await no("nota de una caja cerrada", anular_nota(db, C, n3.id, "x", usr), "ya se cerró"); await no("factura de una caja cerrada", cancel_sale(db, str(w.id), "x", str(usr)), "ya se cerró")
        li = RouteLiquidation(route_session_id=sid, efectivo_declarado=88000, efectivo_esperado=88000, cheques_declarado=0); db.add(li); await db.commit(); lid = li.id
        await libro.asentar_cierre_caja(db, lid); await db.commit()
        tr = await libro._codigo(db, C, "mercaderias_en_transito_ventas"); docs = [v.id, w.id, n1.id, n2, n3.id, lid]
        m = (await q("SELECT COALESCE(SUM(CASE WHEN e.tipo='debe' THEN e.monto ELSE -e.monto END),0), COUNT(*) FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE a.codigo_legacy=:t AND e.doc_id = ANY(:d)", t=tr, d=docs)).one()
        cierre = (await q("SELECT COUNT(*) FROM general_ledger_entries WHERE doc_id=:l", l=lid)).scalar(); ver("al cerrar la caja no queda nada en transito", m[0] == 0 and cierre > 0, f"{m[1]} lineas, cierre {cierre}, saldo {m[0]}")
        r = (await q("SELECT count(*), count(*) FILTER (WHERE r.estado='anulado'), count(*) FILTER (WHERE (r.estado='aprobado') <> (s.id IS NOT NULL AND s.estado='completado' AND s.total=-r.total)) FROM returns r LEFT JOIN sales s ON s.id=r.id AND s.tipo_comprobante='notacredito' WHERE r.deshacer IS NOT NULL AND r.estado IN ('aprobado','anulado')")).one()
        ver("cada nota aprobada resta en ventas y la anulada deja de restar", r[0] > r[1] > 0 and r[2] == 0, f"{r[0]} notas, {r[1]} anuladas, {r[2]} mal")
asyncio.run(main())
print("COMPLETO" if not mal else f"{mal} DIFERENCIAS")
