"""02-02, 02-03, 01-12: la fórmula del estado S con los deudores reales, en una base desechable.   credito_formula.sh
Hoy ningún cliente usa S: se pone a todos en S y se compara la decisión con la de PedCont (sub_4351d0) calculada desde las tablas de Columbia.
Columbia mira límite y facturas por vendedor; InteliMarket, todo el cliente (una sola línea de crédito). Se compara a nivel cliente."""
import asyncio, collections, datetime, os, subprocess, sys, uuid
from decimal import Decimal
import pymysql
sys.path.insert(0, os.getcwd()); sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from api.src.credit_accounts import service as cr
from sync_incremental import NS
CID = "00000000-0000-0000-0000-000000000010"
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
mal = 0; u = lambda k: str(uuid.uuid5(NS, f"cli:{k}"))


def igual(que, a, b):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:500]} legacy/esperado {str(b)[:500]}", flush=True)


def filas(sql): c.execute(sql); return [(str(r[0] or "").strip(), *r[1:]) for r in c.fetchall()]


async def main():
    for paso in ("limite_credito", "cheques_deuda", "saldo_credito"):
        p = subprocess.run([sys.executable, "../sync_desde_copia.py", "--base=" + os.environ["DATABASE_URL"].rsplit("/", 1)[1], "--once=" + paso], capture_output=True, text=True)
        print("      ", paso, [x[:150] for x in (p.stdout + p.stderr).splitlines() if "rror" in x or "ompleto" in x][-2:])
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID) | p)
        hoy = (await q("SELECT CURRENT_DATE")).scalar(); existe = {str(r[0]) for r in await q("SELECT customer_id FROM credit_accounts WHERE company_id=:c AND activo")}
        deuda, venc, atraso = collections.Counter(), collections.defaultdict(set), collections.Counter()
        for t, m in (("ctas_a_cobrar", "MONTO"), ("pagares", "MONTO"), ("chequesdevuelta", "VALOR"), ("cheques_recibidos", "VALOR")):
            for k, x in filas(f"SELECT IDCLIENTES, SUM({m}-COBRO) FROM {t} WHERE {m}<>COBRO GROUP BY 1"): deuda[k] += int(x)
        for t in ("ctas_a_cobrar", "pagares"):
            for k, f in filas(f"SELECT IDCLIENTES, FECHA_VENCIMIENTO FROM {t} WHERE MONTO>COBRO"):
                atraso[k] = max(atraso[k], (hoy - f).days)
                if t == "ctas_a_cobrar": venc[k].add(f)
        tol = {k: int(d or 0) or 5 for k, d in filas("SELECT IDCLIENTES, DIASCRED FROM clientes")}
        lim = {k: (int(l or 0), max(0, int(p or 0)), int(a or 0)) for k, l, p, a in filas("SELECT IDCLIENTE, LIMITE_CREDITO, PERMITIDO, ATTR FROM limite_de_credito WHERE IDDIVISION=4 ORDER BY IDLIMITE")}
        await q("UPDATE sales_orders SET estado='completado' WHERE estado IN ('pendiente_aprobacion','aprobado','en_preparacion','listo')")   # solo lo del legacy
        await q("UPDATE credit_accounts SET tipo_credito='S' WHERE company_id=:c"); await db.commit()

        PEDIDO = 500_000; gente = [k for k in lim if u(k) in existe]; res, difs, datos = collections.Counter(), [], collections.defaultdict(list)
        def regla(k, permitido):
            if atraso[k] > tol.get(k, 5): return "mora"
            if len(venc[k]) > permitido: return "facturas_permitidas"
            return "ok" if 0 < lim[k][0] and deuda[k] + PEDIDO <= lim[k][0] else "limite_excedido"
        for vuelta, tope in (("con las facturas permitidas de cada uno", None), ("con 99 permitidas, para que decida el limite", 99)):
            if tope: await q("UPDATE credit_accounts SET facturas_permitidas=99 WHERE company_id=:c"); await db.commit(); db.expire_all()
            res.clear(); difs.clear()
            for k in gente:
                r = await cr.evaluate_credit_control(db, CID, u(k), "credito", Decimal(PEDIDO)); e = regla(k, tope or lim[k][1]); res[e] += 1
                if r["codigo"] != e: difs.append((k, r["codigo"], e))
                for campo, n, esp in (("deuda", int(r["deuda_total"]), deuda[k]), ("atraso", r["dias_mora"], max(0, atraso[k])), ("vencimientos", r["facturas_abiertas"], len(venc[k]))):
                    if n != esp: datos[campo].append((k, n, esp))
            igual(f"decision de {len(gente)} clientes {vuelta}: distintas", len(difs), 0); print("      ", dict(res), difs[:6])
        igual("deuda, atraso y vencimientos: distintos", {k: len(v) for k, v in datos.items()}, {}); print("      ", {k: v[:4] for k, v in datos.items()})
        con = [k for k in gente if deuda[k]]; print("       con deuda:", len(con), "suma", sum(deuda[k] for k in con), "| atrasados:", sum(atraso[k] > 0 for k in gente), "| con tolerancia 5:", sum(tol.get(k, 5) == 5 for k in gente))
        solo = [k for k in gente if tol.get(k) == 15 and 5 < atraso[k] <= 15]; print("       con 15 de tolerancia y 6 a 15 dias de atraso, que 5 habria retenido:", len(solo))
        attr = [k for k in gente if lim[k][2]]; print("       con ATTR (cualquier deuda retiene; equivale a 0 permitidas):", len(attr), "con deuda:", sum(deuda[k] > 0 for k in attr))
    print("CON DIFERENCIAS" if mal else "COMPLETO")
asyncio.run(main())
