"""01-13: credito disponible contra la copia del legacy, en una base desechable.   disponible.sh
Legacy: limite - (facturas + pagares + cheques devueltos + cheques a plazo + pedidos sin facturar).
1) todos los clientes con limite o deuda, por las cinco pantallas  2) un pedido a credito ocupa lo mismo en todas
3) un cliente pasado del limite que paga una parte sigue pasado"""
import asyncio, os, subprocess, sys, uuid
import pymysql
sys.path.insert(0, os.getcwd()); sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
os.environ.update(JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", SUELDOK_API_KEY="")
import api.src.main  # noqa: F401
from api.src.accounts_receivable.schemas import ReceivablePaymentCreate
from api.src.accounts_receivable.service import create_receivable_payment, void_receivable_payment
from api.src.credit_accounts import service as cr
from api.src.credit_accounts.ficha import ficha_credito
from api.src.customers.service import get_customer_consolidated_debt
from api.src.distribuidora.router import get_credit_limit
from api.src.inteliforce.service import get_customer_360
from api.src.sales_orders.schemas import SalesOrderCreate
from api.src.sales_orders.service import create_order
from sync_incremental import NS
CID = "00000000-0000-0000-0000-000000000010"
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
mal = 0; u = lambda k: str(uuid.uuid5(NS, f"cli:{k}"))


def igual(que, a, b):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:500]} legacy/esperado {str(b)[:500]}", flush=True)


def filas(sql): c.execute(sql); return c.fetchall()


async def main():
    for paso in ("cheques_deuda", "saldo_credito"):
        p = subprocess.run([sys.executable, "../sync_desde_copia.py", "--base=" + os.environ["DATABASE_URL"].rsplit("/", 1)[1], "--once=" + paso], capture_output=True, text=True); print("      ", [x for x in (p.stdout + p.stderr).splitlines() if "saldo de" in x or "cheques_deuda" in x or "Error" in x][-1:])
    deuda = {}
    for t in ("SELECT IDCLIENTES, SUM(MONTO-COBRO) FROM ctas_a_cobrar GROUP BY 1", "SELECT IDCLIENTES, SUM(MONTO-COBRO) FROM pagares GROUP BY 1", "SELECT IDCLIENTES, SUM(VALOR-COBRO) FROM chequesdevuelta GROUP BY 1", "SELECT IDCLIENTES, SUM(VALOR-COBRO) FROM cheques_recibidos GROUP BY 1"):
        for k, m in filas(t): deuda[(k or "").strip()] = deuda.get((k or "").strip(), 0) + int(m or 0)
    limite = {k.strip(): int(m or 0) for k, m in filas("SELECT IDCLIENTE, LIMITE_CREDITO FROM limite_de_credito WHERE IDDIVISION=4 ORDER BY IDLIMITE")}
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID) | p); existe = {str(r[0]) for r in await q("SELECT id FROM customers WHERE company_id=:c")}
        # la copia de InteliMarket puede traer pedidos propios: se cierran para comparar solo lo del legacy
        await q("UPDATE sales_orders SET estado='completado' WHERE estado IN ('pendiente_aprobacion','aprobado','en_preparacion','listo')"); await db.commit()

        async def vistas(k):
            a = await cr.get_credit_account_by_customer(db, CID, k); await cr._pedidos_abiertos(db, [a])
            f = await ficha_credito(db, CID, k); d = await get_customer_consolidated_debt(db, CID, k); m = await get_customer_360(db, CID, k); g = await get_credit_limit(CID, k, db, None)
            return dict(cuenta=int(a.saldo_disponible) - int(a.pedidos_abiertos), ficha=f["disponible"], deudas=int(d["saldo_disponible"]), celular=int(m["saldo_disponible"]), limites=int(g["limite_disponible"]))
        gente = [k for k in limite if u(k) in existe and (limite[k] > 1 or deuda.get(k))]; dif = {}; cuentas = {str(r[0]): int(r[1]) for r in await q("SELECT customer_id, saldo_disponible FROM credit_accounts WHERE company_id=:c")}
        d1 = [(k, cuentas.get(u(k)), limite[k] - deuda.get(k, 0)) for k in limite if u(k) in existe and cuentas.get(u(k)) != limite[k] - deuda.get(k, 0)]
        igual(f"disponible guardado de {len(limite)} clientes: distintos", len(d1), 0); print("      ", d1[:4])
        muestra = sorted(gente, key=lambda k: -deuda.get(k, 0))[:120] + [k for k in gente if limite[k] > 1 and not deuda.get(k)][:80]
        for k in muestra:
            for v, n in (await vistas(u(k))).items():
                esp = limite[k] - deuda.get(k, 0); esp = max(0, esp) if v == "celular" else esp   # al vendedor se le muestra 0, no negativo
                if n != esp: dif.setdefault(v, []).append((k, n, esp))
        igual(f"disponible en las cinco pantallas, {len(muestra)} clientes ({sum(limite[k] < deuda.get(k, 0) for k in muestra)} pasados de su limite): distintos", {v: len(x) for v, x in dif.items()}, {}); print("      ", {v: x[:3] for v, x in dif.items()})

        prod, dep = (await q("SELECT s.product_id, s.warehouse_id FROM stock s JOIN products p ON p.id=s.product_id WHERE p.company_id=:c AND p.activo AND s.cantidad-COALESCE(s.cantidad_reservada,0)>300 ORDER BY (SELECT count(*) FROM price_list_items i WHERE i.product_id=p.id AND i.precio>0) DESC LIMIT 1")).one()
        k = u(next(k for k in muestra if limite[k] > deuda.get(k, 0) > 0)); antes = await vistas(k)
        o = await create_order(db, SalesOrderCreate(company_id=CID, warehouse_id=dep, customer_id=k, condicion="credito", items=[{"product_id": prod, "cantidad": 2, "precio_unitario": 1000, "iva_tasa": 10}])); T = int(o.total)
        igual(f"un pedido a credito de {T} ({o.estado}) lo ocupa en todas", await vistas(k), {v: n - T for v, n in antes.items()})
        await q("UPDATE sales_orders SET estado='cancelado' WHERE id=:i", i=o.id); await db.commit(); igual("cancelado, vuelve", await vistas(k), antes)
        r = await cr.resumen_credito(db, CID); igual("total disponible: los pasados no restan", int(r["disponible"]), sum(max(n, 0) for n in cuentas.values()))

        ar, k, saldo, disp = (await q("SELECT a.id, a.customer_id, a.saldo_pendiente::bigint, x.saldo_disponible::bigint FROM accounts_receivable a JOIN credit_accounts x ON x.customer_id=a.customer_id WHERE a.company_id=:c AND a.saldo_pendiente>200000 AND a.estado<>'anulado' AND x.limite_credito>1 AND x.saldo_disponible<-1000000 ORDER BY a.id LIMIT 1")).first()
        usr = str((await q("SELECT id FROM users LIMIT 1")).scalar()); ver = lambda: q("SELECT saldo_disponible::bigint FROM credit_accounts WHERE customer_id=:k", k=k)
        p = await create_receivable_payment(db, CID, ReceivablePaymentCreate(customer_id=k, monto_total=100000, forma_pago="efectivo", allocations=[dict(accounts_receivable_id=ar, monto=100000)]), usr); await db.commit()
        igual(f"pasado por {-disp}, paga 100.000", (p.get("error"), (await ver()).scalar()), (None, disp + 100000))
        await void_receivable_payment(db, CID, p["id"], "ensayo", usr); await db.commit(); igual("cobro anulado, vuelve", (await ver()).scalar(), disp)
    print("CON DIFERENCIAS" if mal else "COMPLETO")
asyncio.run(main())
