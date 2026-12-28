"""05-05, 05-07, 02-14, 09-17 contra la copia del legacy.   creditos.sh  (partes: cheques ficha diario)
cheques: las autorizaciones reales y los cheques recibidos de octubre a diciembre por la regla de InteliMarket; cobrar con cheque
         sin y con autorizacion, y anular el cobro: saldo, deuda, asiento y autorizacion como antes
ficha:   40 clientes: deuda por tipo, documentos, ultimas pagadas, compras por trimestre
diario:  el Excel de cinco dias de diciembre, renglones y totales por cuenta"""
import asyncio, collections, datetime, io, os, sys, uuid
from decimal import Decimal
import pymysql
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sync_incremental import NS
os.environ.update(JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", SUELDOK_API_KEY="")
import api.src.main  # noqa: F401
from api.src.accounts_receivable.schemas import ReceivablePaymentCreate
from api.src.accounts_receivable.service import create_receivable_payment, void_receivable_payment
from api.src.checks import service as ch
from api.src.checks.schemas import ChequeAuthorizationCreate
from api.src.credit_accounts.ficha import ficha_credito
from api.src.integrated_finance import libro
CID = "00000000-0000-0000-0000-000000000010"
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True, cursorclass=pymysql.cursors.DictCursor); c = my.cursor()
mal = 0; u = lambda k, i: str(uuid.uuid5(NS, f"{k}:{i}")); ent = lambda x: int(round(float(x or 0))); D = datetime.date


def leg(sql, *a): c.execute(sql, a); return c.fetchall()
def igual(que, a, b, ej=()):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:400]} legacy/esperado {str(b)[:400]}", *([] if a == b else [list(ej)[:5]]), flush=True)


async def cheques(db, q):
    usr = str((await q("SELECT id FROM users LIMIT 1")).scalar())
    reales = leg("SELECT NOCHEQUE n, TRIM(IDCLIENTES) k, VALOR v, FECHA f FROM cheques_recibidos WHERE FECHA BETWEEN '2026-10-01' AND '2026-12-23' AND VALOR > 0")
    aut = collections.defaultdict(int)
    for x in leg("SELECT NOCHEQUE n, TRIM(CODICLIE) k, MONTO m FROM chequeautorizar"): aut[x["n"].strip(), x["k"]] = max(aut[x["n"].strip(), x["k"]], x["m"])
    await q("DELETE FROM checks WHERE tipo='cheque' AND id NOT IN (SELECT check_id FROM check_events)"); n = collections.Counter(); raros = []
    existe = {str(r[0]) for r in await q("SELECT id FROM customers WHERE company_id=:c", )}
    for (num, k), m in aut.items():
        if any(x["n"] == num and x["k"] == k for x in reales) and u("cli", k) in existe:
            await q("INSERT INTO cheque_authorizations(id,company_id,customer_id,numero,monto,estado,autorizado_por,created_at) VALUES(gen_random_uuid(),:c,:k,:n,:m,'pendiente',:u,now())", k=u("cli", k), n=num, m=m, u=usr)
    for x in reales:
        con = (x["n"].strip(), x["k"]) in aut
        try: a = await ch.exigir_autorizacion(db, CID, u("cli", x["k"]), x["n"], x["v"]); r = "no la pide" if a is None else "pasa"
        except ValueError: r = "rechaza"
        n["autorizado" if con else "sin autorizar", r] += 1
        if con and r == "rechaza": raros.append((x["n"], x["k"], x["v"], aut[x["n"].strip(), x["k"]]))
    print("       cheques reales:", dict(n)); igual("autorizados en el legacy por ese monto y rechazados aca", len([r for r in raros if r[2] <= r[3]]), 0, raros); print("       por mas de lo autorizado:", raros)
    t = {r[0]: r[1] for r in await q("SELECT customer_id::text, upper(tipo_credito) FROM credit_accounts WHERE company_id=:c")}
    s = collections.Counter(t.get(u("cli", x["k"])) for x in reales if (x["n"].strip(), x["k"]) not in aut); print("       sin autorizar en el legacy, por tipo de cliente hoy:", dict(s)); await db.rollback()

    f = (await q("""SELECT a.id, a.customer_id, a.saldo_pendiente FROM accounts_receivable a JOIN credit_accounts x ON x.customer_id=a.customer_id
        WHERE a.company_id=:c AND a.saldo_pendiente > 100000 AND a.estado<>'anulado' AND upper(x.tipo_credito)<>'L' AND x.saldo_utilizado > x.limite_credito ORDER BY a.id LIMIT 1""")).first(); ar, k, saldo = f[0], f[1], int(f[2])
    async def foto(): return [str(tuple(r)) for s in ("SELECT saldo_pendiente, estado FROM accounts_receivable WHERE id=:a", "SELECT saldo_utilizado FROM credit_accounts WHERE customer_id=:k AND company_id=:c",
        "SELECT a.codigo_legacy, SUM(CASE WHEN lower(e.tipo) LIKE '%debe%' THEN e.monto ELSE -e.monto END) FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.company_id=:c GROUP BY 1 HAVING SUM(CASE WHEN lower(e.tipo) LIKE '%debe%' THEN e.monto ELSE -e.monto END)<>0 ORDER BY 1") for r in (await q(s, **({"a": ar} if ":a" in s else {}), **({"k": k} if ":k" in s else {}))).all()]
    pago = lambda monto, forma="cheque": create_receivable_payment(db, CID, ReceivablePaymentCreate(customer_id=k, monto_total=monto, forma_pago=forma, cheque_numero="555001", cheque_banco="BANCO", cheque_fecha_emision=D(2026, 12, 28), cheque_fecha_cobro=D(2027, 1, 27), allocations=[dict(accounts_receivable_id=ar, monto=monto)]), usr)
    antes = await foto(); r = await pago(100000); igual("cliente pasado de su limite, cheque sin autorizar", "no está autorizado" in r.get("error", ""), True, [r]); await db.rollback()
    au = lambda m: ch.create_cheque_authorization(db, CID, ChequeAuthorizationCreate(company_id=CID, customer_id=k, numero="555001", monto=m), usr)
    a = str((await au(80000)).id)
    r = await pago(100000); igual("autorizado por menos", "autorizado por Gs. 80.000" in r.get("error", ""), True, [r]); await db.rollback()
    try: await au(100000); r = "acepta"
    except ValueError as e: r = "rechaza"
    igual("dos autorizaciones del mismo cheque", r, "rechaza"); await ch.cancel_cheque_authorization(db, CID, a); a = str((await au(100000)).id)
    r = await pago(100000); await db.commit(); igual("autorizado por el monto pasa", r.get("error"), None); est = lambda: q("SELECT estado, check_id IS NOT NULL FROM cheque_authorizations WHERE id=:i", i=a)
    igual("la autorizacion queda usada", tuple((await est()).first()), ("usado", True))
    try: await au(100000); x = "acepta"
    except ValueError: x = "rechaza"
    igual("autorizar un cheque ya recibido", x, "rechaza"); await db.rollback()
    igual("el cobro bajo la factura", int((await q("SELECT saldo_pendiente FROM accounts_receivable WHERE id=:a", a=ar)).scalar()), saldo - 100000)
    v = await void_receivable_payment(db, CID, r["id"], "prueba", usr); igual("anula", v.get("error"), None); igual("saldo, deuda del cliente y mayor como antes del cobro", await foto() == antes, True, [z for z in zip(await foto(), antes) if z[0] != z[1]])
    igual("la autorizacion vuelve a servir", tuple((await est()).first()), ("pendiente", False)); v = await void_receivable_payment(db, CID, r["id"], "otra vez", usr); igual("anular dos veces", "ya fue anulado" in v.get("error", ""), True)
    r = await pago(100000, "efectivo"); await db.commit(); igual("en efectivo no pide nada", r.get("error"), None)
    v = await void_receivable_payment(db, CID, r["id"], "prueba", usr); igual("anulado el efectivo: todo como antes", await foto() == antes, True, [z for z in zip(await foto(), antes) if z[0] != z[1]])


async def ficha(db, q):
    ks = [x["k"] for x in leg("(SELECT TRIM(IDCLIENTES) k FROM ctas_a_cobrar WHERE MONTO>COBRO GROUP BY 1 ORDER BY SUM(MONTO-COBRO) DESC LIMIT 20) UNION (SELECT TRIM(IDCLIENTES) FROM cheques_recibidos WHERE VALOR>COBRO GROUP BY 1 ORDER BY SUM(VALOR-COBRO) DESC LIMIT 12) UNION (SELECT TRIM(IDCLIENTES) FROM chequesdevuelta WHERE VALOR>COBRO GROUP BY 1 ORDER BY MAX(FECHA) DESC LIMIT 8) UNION (SELECT TRIM(IDCLIENTES) FROM pagares WHERE MONTO>COBRO GROUP BY 1 ORDER BY SUM(MONTO-COBRO) DESC LIMIT 5)")]
    dif = collections.defaultdict(list); ms = []
    for k in ks:
        t0 = asyncio.get_event_loop().time(); f = await ficha_credito(db, CID, u("cli", k)); ms.append(asyncio.get_event_loop().time() - t0)
        if not f: dif["sin ficha"].append(k); continue
        pend = {t: leg(s, k) for t, s in dict(factura="SELECT NUMERO n, MONTO-COBRO m FROM ctas_a_cobrar WHERE MONTO<>COBRO AND IDCLIENTES=%s", cheque="SELECT NOCHEQUE n, VALOR-COBRO m FROM cheques_recibidos WHERE VALOR>COBRO AND IDCLIENTES=%s",
            pagare="SELECT NUMERO n, MONTO-COBRO m FROM pagares WHERE MONTO>COBRO AND IDCLIENTES=%s", devuelto="SELECT NOCHEQUE n, VALOR-COBRO m FROM chequesdevuelta WHERE VALOR>COBRO AND IDCLIENTES=%s").items()}
        for t, l in pend.items():
            a, b = sorted(int(d["saldo"]) for d in f["documentos"] if d["tipo"] == t), sorted(ent(x["m"]) for x in l)
            if a != b: dif[f"documentos {t}"].append((k, len(a), sum(a), len(b), sum(b)))
        a = {(x["anho"], x["trimestre"]): int(x["total"]) for x in f["trimestres"]}; b = {(x["a"], x["t"]): ent(x["m"]) for x in leg("SELECT YEAR(FECHA) a, QUARTER(FECHA) t, SUM(MONTO) m FROM fac_ventas WHERE FECHA>='2025-01-01' AND IDCLIENTE=%s GROUP BY 1,2", k)}
        if d := {q_: (a.get(q_), b.get(q_)) for q_ in a.keys() | b.keys() if abs(a.get(q_, 0) - b.get(q_, 0)) > 100}: dif["trimestres"].append((k, d))
        b = leg("SELECT a.IDCTA_A_COBRAR i, a.MONTO m, a.FECHA_VENCIMIENTO v, (SELECT MAX(FECHA) FROM cobros WHERE IDCTAACOBRAR=a.IDCTA_A_COBRAR) p FROM ctas_a_cobrar a WHERE a.MONTO<=a.COBRO AND a.IDCLIENTES=%s ORDER BY a.FECHA_VENCIMIENTO DESC LIMIT 10", k)
        a = sorted((x["vence"], x["pagado"], int(x["monto"])) for x in f["cobrados"] if x["vence"]); b = sorted((x["v"], x["p"], ent(x["m"])) for x in b)
        if [x[0] for x in a] != [x[0] for x in b]: dif["vencimientos de las 10 ultimas pagadas"].append((k, a[:2], b[:2]))
        elif collections.Counter(a) != collections.Counter(b) and len({x[0] for x in b}) == len(b): dif["fecha de pago"].append((k, [z for z in zip(a, b) if z[0] != z[1]][:2]))
    print(f"       {len(ks)} clientes, la ficha tarda {sorted(ms)[len(ms) // 2] * 1000:.0f} ms, la peor {max(ms) * 1000:.0f} ms")
    for t in ["sin ficha", *(f"documentos {t}" for t in ("factura", "cheque", "pagare", "devuelto")), "trimestres", "vencimientos de las 10 ultimas pagadas", "fecha de pago"]: igual(f"clientes con diferencia en {t}", len(dif[t]), 0, dif[t])


async def diario(db, q):
    from openpyxl import load_workbook
    for d in (18, 21, 22, 23, 24):
        ws = load_workbook(io.BytesIO(await libro.diario_xlsx(db, CID, D(2026, 12, d), D(2026, 12, d))), read_only=True).active; f = list(ws.iter_rows(min_row=2, values_only=True)); tot = f.pop()
        l = leg("SELECT IDCODICUENT k, DH, MONTO m FROM assiento WHERE FECHADOC=%s AND MONTO<>0", f"2026-12-{d}"); a, b = collections.Counter(), collections.Counter()
        for x in f: a[str(x[3]), 0] += x[6]; a[str(x[3]), 1] += x[7]
        for x in l: b[str(x["k"]), x["DH"]] += float(x["m"])
        igual(f"{d}/12: renglones con importe", sum(1 for x in f if x[6] or x[7]), len(l)); dd = {k: (a[k], round(b[k])) for k in a.keys() | b.keys() if abs(a[k] - b[k]) > len(l)}
        igual(f"{d}/12: cuentas con otro total, de {len({k[0] for k in b})}", len(dd), 0, dd.items()); igual(f"{d}/12: el total del pie es la suma", (tot[6], tot[7]), (sum(x[6] for x in f), sum(x[7] for x in f)))


async def main():
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        await globals()[sys.argv[1]](db, lambda sql, **p: db.execute(text(sql), (dict(c=CID) if ":c" in sql else {}) | p))
    print("COMPLETO" if not mal else f"{mal} DIFERENCIAS")
asyncio.run(main())
