"""01-14, 02-04, 05-16: venta al contado contra la copia del legacy, en una base desechable.   contado.sh
Regla: C se bloquea; L y D pasan; el resto se retiene con un pagare o cheque a plazo sin ningun cobro.
1) la regla aplicada con las tablas del legacy a todos los clientes contra el motor  2) pedidos reales del 4312, un L, un D y un C
3) los pedidos al contado del legacy: cuales retuvo y que hubiera hecho InteliMarket"""
import asyncio, collections, os, subprocess, sys, uuid
import pymysql
sys.path.insert(0, os.getcwd()); sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from api.src.credit_accounts.service import evaluate_credit_control
from api.src.sales_orders.schemas import SalesOrderCreate
from api.src.sales_orders.service import create_order
from sync_incremental import NS
CID = "00000000-0000-0000-0000-000000000010"
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
mal = 0; u = lambda k: str(uuid.uuid5(NS, f"cli:{k}"))


def igual(que, a, b):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:500]} legacy/esperado {str(b)[:500]}")


def filas(sql): c.execute(sql); return c.fetchall()


async def main():
    p = subprocess.run([sys.executable, "../sync_desde_copia.py", "--base=" + os.environ["DATABASE_URL"].rsplit("/", 1)[1], "--once=cheques_deuda"], capture_output=True, text=True); print("      ", (p.stdout + p.stderr).strip().splitlines()[-2:])
    tipo = {k.strip(): (t or "N").strip().upper() for k, t in filas("SELECT IDCLIENTE, TIPO FROM limite_de_credito WHERE IDDIVISION=4 ORDER BY IDLIMITE")}
    todos = {r[0].strip() for r in filas("SELECT IDCLIENTES FROM clientes")}
    pag = {r[0].strip() for r in filas("SELECT DISTINCT IDCLIENTES FROM pagares WHERE COBRO=0 AND MONTO>0")}
    chq = {r[0].strip() for r in filas("SELECT DISTINCT IDCLIENTES FROM cheques_recibidos WHERE COBRO=0 AND VALOR>0")}
    regla = lambda k: "cancelado" if (t := tipo.get(k, "N")) == "C" else "libre_contado" if t in "LD" else "pagare_pendiente" if k in pag else "cheques_plazo" if k in chq else "ok"
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID) | p)
        existe = {str(r[0]) for r in await q("SELECT id FROM customers WHERE company_id=:c")}; print("       clientes del legacy que faltan:", len([k for k in todos if u(k) not in existe]))
        res, dif = collections.Counter(), []
        for k in sorted(todos):
            if u(k) not in existe: continue
            r = (await evaluate_credit_control(db, CID, u(k), "contado", 100000))["codigo"]; res[tipo.get(k, "N"), r] += 1
            if r != regla(k): dif.append((k, tipo.get(k), r, regla(k)))
        print("      ", dict(res)); igual(f"decision al contado de {sum(res.values())} clientes: distintos", len(dif), 0); print("      ", dif[:8])

        neto = lambda t, cond: q(f"SELECT coalesce(sum(monto-monto_cobrado),0)::bigint, count(*) FROM checks WHERE company_id=:c AND tipo='{t}' AND {cond} AND observaciones LIKE 'LEGACY:%'")
        for que, t, cond, sql in (("pagares", "pagare", "estado='cartera'", "SELECT SUM(MONTO-COBRO), COUNT(*) FROM pagares WHERE MONTO<>COBRO"), ("cheques a plazo", "cheque", "estado='cartera' AND es_diferido", "SELECT SUM(VALOR-COBRO), COUNT(*) FROM cheques_recibidos WHERE VALOR<>COBRO"),
                                  ("devueltos", "cheque", "estado='rechazado'", "SELECT SUM(VALOR-COBRO), COUNT(*) FROM chequesdevuelta WHERE VALOR<>COBRO")):
            igual(f"saldo de {que}", tuple(int(x) for x in (await neto(t, cond)).one()), tuple(int(x) for x in filas(sql)[0]))

        prod, dep = (await q("SELECT s.product_id, s.warehouse_id FROM stock s JOIN products p ON p.id=s.product_id WHERE p.company_id=:c AND p.activo AND s.cantidad-COALESCE(s.cantidad_reservada,0)>300 ORDER BY (SELECT count(*) FROM price_list_items i WHERE i.product_id=p.id AND i.precio>0) DESC LIMIT 1")).one()
        async def pedido(k):
            o = await create_order(db, SalesOrderCreate(company_id=CID, warehouse_id=dep, customer_id=u(k), condicion="contado", items=[{"product_id": prod, "cantidad": 1, "precio_unitario": 1000, "iva_tasa": 10}]))
            r = (await q("SELECT retencion_motivo, retencion_detalle FROM sales_orders WHERE id=:i", i=o.id)).one(); return o.estado, r[0], str(r[1])
        r = await pedido("4312"); igual("cliente 4312", (r[0], "Cheques a plazo pendientes" in r[2]), ("pendiente_aprobacion", True))
        parcial = {r[0].strip() for r in filas("SELECT DISTINCT IDCLIENTES FROM pagares WHERE COBRO>0 AND MONTO>COBRO")} - pag - chq
        for que, gente, credito in (("L con cheque pendiente", [k for k in chq if tipo.get(k) == "L"], False), ("D con cheque pendiente", [k for k in chq if tipo.get(k) == "D"], False), ("N con pagare cobrado en parte", [k for k in parcial if tipo.get(k, "N") == "N"], False),
                                    ("C", [k for k in tipo if tipo[k] == "C"], True), ("N con pagare sin cobro", [k for k in pag if tipo.get(k, "N") == "N"], True)):
            hechos = []
            for k in sorted(gente):
                if u(k) not in existe: continue
                try: r = await pedido(k)
                except Exception as e: await db.rollback(); r = ("ERROR", str(e)[:80], "")
                hechos.append((k, r))
                if len(hechos) == 5: break
            m = [x for x in hechos if (("cancelado" in x[1][2].lower() or "agar" in x[1][2]) and x[1][0] == "pendiente_aprobacion") != credito]; igual(f"pedido al contado, {que} ({len(hechos)}): {'retenido' if credito else 'no lo retiene el credito'}; distintos", len(m), 0); print("      ", (m or hechos)[:2])
    print("CON DIFERENCIAS" if mal else "COMPLETO")
asyncio.run(main())
