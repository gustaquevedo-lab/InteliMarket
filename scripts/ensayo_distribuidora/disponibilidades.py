"""05-25 y 05-21 en la copia: cajas y bancos por mes contra el libro de Columbia, saldo de cada banco y boleta de un depósito con cheques.
En el servidor, desde repo_ui: PYTHONPATH=. python disponibilidades.py [desde hasta]; con SOLO_LEER=DSN compara esa base sin escribir y no hace la boleta."""
import asyncio, os, sys, uuid
from datetime import date
import pymysql
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

args, sys.argv = sys.argv[1:], sys.argv[:1]
from api.src.financial.service import list_bank_accounts
from api.src.integrated_finance import libro
from api.src.ruta_caja import service as s
from api.src.ruta_caja.schemas import BankDepositCreate
CID = "00000000-0000-0000-0000-000000000010"
d, h = (date.fromisoformat(x) for x in (args or ["2026-01-01", "2026-11-30"]))
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
c.execute("""SELECT a.IDCODICUENT, IF(a.FECHADOC < %s, '', DATE_FORMAT(a.FECHADOC, '%%Y-%%m')), SUM(IF(a.DH=1,0,a.MONTO)), SUM(IF(a.DH=1,a.MONTO,0)) FROM assiento a JOIN plan_de_cuentas p ON p.CODICUENT=a.IDCODICUENT
             WHERE p.SECTOR LIKE '%%dispon%%' AND a.FECHADOC <= %s GROUP BY 1, 2""", (d, h))
leg = {(str(a), m): (round(x), round(y)) for a, m, x, y in c.fetchall()}


async def main():
    solo = os.getenv("SOLO_LEER"); e = create_async_engine(solo or "postgresql+asyncpg://intelimarket@127.0.0.1:5455/pantallas", connect_args={"server_settings": {"default_transaction_read_only": "on"}} if solo else {})
    async with AsyncSession(e, expire_on_commit=False) as db:
        r = await libro.disponibilidades(db, CID, d, h); aca, sal = {}, {}
        for x in r["cuentas"]:
            for m, y in x["meses"].items():
                if y["debe"] or y["haber"]: aca[x["codigo"], m] = (y["debe"], y["haber"])
            sal[x["codigo"]] = x["saldo"]
        mes = {k: v for k, v in leg.items() if k[1]}; dif = {k: (aca.get(k), v) for k, v in mes.items() if aca.get(k) != v}
        print(f"{len(mes)} cuenta-mes en Columbia, {len(mes) - len(dif)} iguales; distintos:", dict(list(dif.items())[:6]), "| de más acá:", [k for k in aca if k not in mes])
        sl = {}
        for (a, _), (x, y) in leg.items(): sl[a] = sl.get(a, 0) + x - y
        ds = {a: (sal.get(a, 0), v) for a, v in sl.items() if sal.get(a, 0) != v}
        print(f"saldos al {h}: {len(sl) - len(ds)} de {len(sl)} iguales; distintos:", ds)
        if solo: return
        async def bancos():
            await list_bank_accounts(db, CID); return (await db.execute(text("SELECT id, banco, numero_cuenta, account_code, saldo_actual FROM bank_accounts WHERE company_id=:c"), {"c": CID})).fetchall()
        b = await bancos(); print("bancos:", [(x.account_code, int(x.saldo_actual)) for x in b])
        ch = (await db.execute(text("SELECT id, monto::bigint m FROM checks WHERE company_id=:c AND estado='cartera' AND tipo='cheque' AND es_diferido=false AND bank_deposit_id IS NULL AND banco<>'' ORDER BY banco DESC LIMIT 6"), {"c": CID})).fetchall()
        k = next(x for x in b if x.account_code == "11115"); u = (await db.execute(text("SELECT id FROM users LIMIT 1"))).scalar()
        dep = await s.create_bank_deposit(db, BankDepositCreate(company_id=CID, fecha=libro.hoy(), bank_account_id=str(k.id), bank_name=k.banco, account_number=k.numero_cuenta, referencia="ENS-" + uuid.uuid4().hex[:5], monto_efectivo=12345678, monto_menudo=4500, check_ids=[str(x.id) for x in ch], created_by=str(u)))
        bo = await s.boleta_deposito(db, CID, str(dep.id)); print("boleta", bo["referencia"], bo["total"], bo["total"] == 12350178 + sum(x.m for x in ch) == 12350178 + sum(x["monto"] for x in bo["detalle_cheques"]), [(x["banco"], x["mismo_banco"]) for x in bo["detalle_cheques"]])
        k2 = next(x for x in await bancos() if x.account_code == "11115"); print("el saldo sube por el depósito:", int(k2.saldo_actual))
asyncio.run(main())
