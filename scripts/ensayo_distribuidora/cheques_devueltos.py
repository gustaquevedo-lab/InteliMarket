"""05-12: cada cheque devuelto que el legacy cobro desde 2025, cobrado otra vez por el servicio, en el mismo orden; el saldo tiene que ser el del
legacy despues de cada cobro y la linea del cliente bajar por lo cobrado. En la copia; se deshace al final."""
import asyncio, collections, os, sys, uuid
from decimal import Decimal
import pymysql
sys.path.insert(0, os.getcwd()); sys.path.insert(0, "scripts/migracion_casa_gonzalito")
import api.src.main  # noqa: F401
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sync_incremental import NS
from api.src.checks.models import Check
from api.src.checks.service import aplicar_cobro
CID = uuid.UUID("00000000-0000-0000-0000-000000000010")
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True, cursorclass=pymysql.cursors.DictCursor); c = my.cursor()
mal = 0


def ver(q, ok, d=""):
    global mal
    mal += not ok; print("OK   " if ok else "DIFER", q, d)


async def main():
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        c.execute("""SELECT * FROM chequesdevuelta WHERE ID IN (SELECT IDCHEQUEDEVUELTA FROM cobroschequesdevueltas WHERE FECHA >= '2025-01-01')"""); D = {x["ID"]: x for x in c.fetchall()}
        c.execute("SELECT * FROM cobroschequesdevueltas ORDER BY FECHA, IDCOBROSCHDEV"); K = collections.defaultdict(list)
        for x in c.fetchall(): K[x["IDCHEQUEDEVUELTA"]].append(x)
        usr = (await db.execute(text("SELECT id FROM users LIMIT 1"))).scalar(); r = collections.Counter(); dif, linea = [], []
        for i, d in D.items():
            cli = uuid.uuid5(NS, f"cli:{d['IDCLIENTES'].strip()}")
            if not (await db.execute(text("SELECT 1 FROM customers WHERE id=:i"), {"i": cli})).scalar(): r["cliente que no esta"] += 1; continue
            kid = uuid.uuid4(); k = Check(id=kid, company_id=CID, customer_id=cli, numero=d["NOCHEQUE"].strip() or "s/n", banco="x", monto=Decimal(d["VALOR"]), tipo="cheque", estado="rechazado", fecha_emision=d["FECHA"], fecha_vencimiento=d["FECHA"], es_diferido=True)
            db.add(k); await db.flush()
            usado = lambda: db.execute(text("SELECT SUM(saldo_utilizado) FROM credit_accounts WHERE customer_id=:i"), {"i": cli})
            await db.execute(text("UPDATE credit_accounts SET saldo_utilizado = saldo_utilizado + :m, saldo_disponible = saldo_disponible - :m WHERE customer_id=:i"), {"m": d["VALOR"], "i": cli}); db.expire_all(); a = (await usado()).scalar(); s = d["VALOR"]
            for x in K[i]:
                s -= x["MONTO"]; z = await aplicar_cobro(db, str(CID), str(kid), Decimal(x["MONTO"]), "efectivo", str(usr)); r["cobros"] += 1; r["monto"] += x["MONTO"]
                if z.get("error") or int(z["saldo"]) != s or (z["estado"] == "acreditado") != (s == 0): dif.append((i, x["IDCOBROSCHDEV"], z, s))
            await db.flush(); b = (await usado()).scalar()
            if a is not None and a - b != d["VALOR"] - s: linea.append((i, a, b, d["VALOR"] - s))
            leg = d["VALOR"] - d["COBRO"]; r["cheques"] += 1; r["con cobro parcial"] += len(K[i]) > 1 or leg > 0; r["cancelados"] += s == 0; r["saldo que queda"] += s
            if leg != s: r["el legacy tiene otro cobro acumulado"] += 1; dif.append((i, "COBRO", d["COBRO"], d["VALOR"] - s))
            if s > 0 and not (await aplicar_cobro(db, str(CID), str(kid), Decimal(s + 1), "efectivo", str(usr))).get("error"): dif.append((i, "dejo cobrar de mas"))
        print("      ", dict(r)); ver("saldo despues de cada cobro: distintos", not dif, dif[:5]); ver("linea del cliente: distintas", not linea, linea[:3]); await db.rollback()
    print("CON DIFERENCIAS" if mal else "COMPLETO")
asyncio.run(main())
