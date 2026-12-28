"""02-01, 02-09, 02-10: estado de credito L/C/N/S/D contra la copia del legacy, en una base desechable.   credito_estados.sh
1) cada cuenta igual al legacy  2) un pedido a credito y otro al contado por cada cliente L, C y D y por 60 N  3) N->L por el servicio, el pedido pasa y queda historial
4) se estropean 40 cuentas y se corre el conector: vuelven al legacy sin pisar `activo`"""
import asyncio, collections, os, subprocess, sys, uuid
from decimal import Decimal
import pymysql
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from api.src.credit_accounts import service as cr
from api.src.credit_accounts.schemas import CreditAccountUpdate
from api.src.sales_orders.schemas import SalesOrderCreate
from api.src.sales_orders.service import create_order
CID, NS = "00000000-0000-0000-0000-000000000010", None
sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sync_incremental import NS  # el mismo id que usa el conector
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True); c = my.cursor()
mal = 0


def igual(que, a, b):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:500]} legacy/esperado {str(b)[:500]}")


c.execute("SELECT l.IDCLIENTE, l.TIPO, l.LIMITE_CREDITO, l.PLAZO, l.PERMITIDO FROM limite_de_credito l JOIN clientes k ON k.IDCLIENTES=l.IDCLIENTE WHERE l.IDDIVISION=4 ORDER BY l.IDLIMITE")
leg = {str(uuid.uuid5(NS, f"cli:{i.strip()}")): ((t or "N").upper(), int(m or 0), int(p or 0), max(0, int(f or 0))) for i, t, m, p, f in c}


async def main():
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID) | p)

        async def cuentas(): return {str(r[0]): (r[1], int(r[2]), int(r[3] or 0), int(r[4] or 0)) for r in await q("SELECT customer_id, tipo_credito, limite_credito, dias_plazo, facturas_permitidas FROM credit_accounts WHERE company_id=:c")}
        im = await cuentas(); difs = {k: (im.get(k), v) for k, v in leg.items() if im.get(k) != v}
        igual(f"estado, limite, plazo y facturas de {len(leg)} clientes: distintos", len(difs), 0); print("      ", collections.Counter(v[0] for v in leg.values()), list(difs.items())[:4])
        print("       cuentas solo en InteliMarket (deudores sin fila de limite):", collections.Counter(im[k][0] for k in im.keys() - leg.keys()))
        igual("limite en la ficha del cliente: distintos", (await q("SELECT count(*) FROM customers k JOIN credit_accounts a ON a.customer_id=k.id WHERE a.company_id=:c AND (k.credito_limite IS DISTINCT FROM a.limite_credito)")).scalar(), 0)

        prod, dep = (await q("SELECT s.product_id, s.warehouse_id FROM stock s JOIN products p ON p.id=s.product_id WHERE p.company_id=:c AND p.activo AND p.iva_tasa=10 AND s.cantidad-COALESCE(s.cantidad_reservada,0)>300 ORDER BY (SELECT count(*) FROM price_list_items i WHERE i.product_id=p.id AND i.precio>0) DESC, s.cantidad DESC LIMIT 1")).one()

        async def pedido(cli, cond):
            o = await create_order(db, SalesOrderCreate(company_id=CID, warehouse_id=dep, customer_id=cli, condicion=cond, items=[{"product_id": prod, "cantidad": 1, "precio_unitario": 1000, "iva_tasa": 10}]))
            r = (await q("SELECT retencion_motivo, retencion_detalle FROM sales_orders WHERE id=:i", i=o.id)).one()
            return o.estado, r[0], r[1]
        activos = {str(r[0]) for r in await q("SELECT id FROM customers WHERE company_id=:c AND activo")}
        gente = [k for k in leg if leg[k][0] in "LCD"] + [k for k in leg if leg[k][0] == "N" and k in activos][:60]
        c.execute("SELECT DISTINCT TRIM(IDCLIENTE) FROM fac_ventas WHERE FECHA>='2026-07-01' AND IDTIPO_VENTA=2"); reales = {str(uuid.uuid5(NS, f"cli:{r[0]}")) for r in c} & leg.keys()   # 05-15: los que compraron a credito
        gente += sorted(reales - set(gente)); print("       con facturas a credito desde julio:", len(reales), collections.Counter(leg[k][0] for k in reales))
        espera = {"L": None, "C": "Tiene Cancelado sus Compras", "N": "No esta Habilitado", "D": "No esta Establecido"}
        res, raros = collections.Counter(), []
        for cond in ("credito", "contado"):
            for k in gente:
                t = leg[k][0]
                try: est, mot, det = await pedido(k, cond)
                except Exception as e: await db.rollback(); est, mot, det = "ERROR", type(e).__name__, str(e)[:120]
                msj = " / ".join(sorted({str(x.get("mensaje") or x.get("motivo")) for x in (det if isinstance(det, list) else [det] if isinstance(det, dict) else [])})) or (det if est == "ERROR" else "")
                res[(cond, t, est, msj)] += 1
                if cond == "credito" and (est == "aprobado") != (t == "L") or cond == "credito" and espera[t] and espera[t] not in msj: raros.append((t, k, est, mot, det))
        for k, n in sorted(res.items()): print("      ", n, k)
        igual("a credito: L pasa; C, N y D quedan retenidos con el mensaje del legacy. Distintos", len(raros), 0); print("      ", raros[:3])

        n = next(k for k in gente if leg[k][0] == "N"); a = await cr.get_credit_account_by_customer(db, CID, n)
        igual("N antes del cambio", (await pedido(n, "credito"))[0] != "aprobado", True)
        await cr.update_credit_account(db, str(a.id), CreditAccountUpdate(tipo_credito="l", dias_plazo=20, motivo="ensayo"), None)
        igual("N->L: el siguiente pedido pasa", (await pedido(n, "credito"))[0], "aprobado")
        h = await cr.list_credit_account_history(db, CID, str(a.id)); igual("historial", sorted((x.campo, x.valor_anterior, x.valor_nuevo, x.motivo) for x in h), sorted([("tipo_credito", "N", "L", "ensayo"), ("dias_plazo", str(leg[n][2]), "20", "ensayo")]))
        # 05-17: cambiar el limite y ver el efecto justo en el borde (estado S: deuda mas pedidos mas este pedido)
        s_ = (await q("""SELECT a.customer_id::text FROM credit_accounts a JOIN customers k ON k.id=a.customer_id WHERE a.company_id=:c AND a.tipo_credito='N' AND k.activo AND a.saldo_utilizado=0
            AND NOT EXISTS (SELECT 1 FROM sales_orders o WHERE o.customer_id=a.customer_id AND o.estado NOT IN ('entregado','cancelado','facturado')) LIMIT 1""")).scalar(); b = await cr.get_credit_account_by_customer(db, CID, s_)
        async def limpiar(): await q("UPDATE sales_orders SET estado='cancelado' WHERE customer_id=:k", k=s_); await db.commit()
        await pedido(s_, "credito"); T = int((await q("SELECT max(total) FROM sales_orders WHERE customer_id=:k AND estado='pendiente_aprobacion'", k=s_)).scalar()); await limpiar()
        await cr.update_credit_account(db, str(b.id), CreditAccountUpdate(tipo_credito="S", limite_credito=T - 1, motivo="baja"), None); r = await pedido(s_, "credito"); await limpiar()
        igual(f"pedido de {T}, limite 1 menos", (r[0], r[2]["mensaje"] if isinstance(r[2], dict) else r[2][0]["mensaje"]), ("pendiente_aprobacion", "Supera límite de crédito"))
        await cr.update_credit_account(db, str(b.id), CreditAccountUpdate(limite_credito=T, motivo="sube"), None); igual("limite justo", (await pedido(s_, "credito"))[0], "aprobado"); igual("el segundo ya no entra: cuenta el pedido anterior", (await pedido(s_, "credito"))[0], "pendiente_aprobacion")
        igual("historial del limite", [(int(float(x.valor_anterior)), int(float(x.valor_nuevo))) for x in await cr.list_credit_account_history(db, CID, str(b.id)) if x.campo == "limite_credito" and x.motivo == "sube"], [(T - 1, T)])
        await cr.update_credit_account(db, str(a.id), CreditAccountUpdate(activo=False), None)
        igual("suspender el credito no toca al cliente", (await q("SELECT activo FROM customers WHERE id=:i", i=n)).scalar(), n in activos)
        r = await cr.bulk_suspend_credit(db, CID, str(uuid.uuid4()), "ensayo"); igual("suspension masiva: quedan L y D", (await q("SELECT count(*) FROM credit_accounts WHERE company_id=:c AND tipo_credito IN ('L','D')")).scalar(), 0); print("      ", r)

        otros = [k for k in gente if k != n][:40]
        await q("UPDATE credit_accounts SET tipo_credito='S', limite_credito=limite_credito+7, dias_plazo=3, facturas_permitidas=9 WHERE company_id=:c AND customer_id=ANY(CAST(:k AS uuid[]))", k=otros); await db.commit()
        for paso in ("limite_credito",):
            p = subprocess.run([sys.executable, "../sync_desde_copia.py", "--base=" + os.environ["DATABASE_URL"].rsplit("/", 1)[1], "--once=" + paso], capture_output=True, text=True); print("      ", (p.stdout + p.stderr).strip().splitlines()[-3:])
        im = await cuentas(); difs = {k: (im.get(k), v) for k, v in leg.items() if im.get(k) != v}; igual("despues del conector: distintos", len(difs), 0); print("      ", list(difs.items())[:3])
        igual("el conector no reactiva la cuenta suspendida", (await q("SELECT activo FROM credit_accounts WHERE id=:i", i=a.id)).scalar(), False)
        igual("disponible recalculado: distintos", (await q("SELECT count(*) FROM credit_accounts WHERE company_id=:c AND saldo_disponible<>GREATEST(limite_credito-saldo_utilizado,0)")).scalar(), 0)
    print("CON DIFERENCIAS" if mal else "COMPLETO")
asyncio.run(main())
