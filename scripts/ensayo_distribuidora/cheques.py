"""05-06, 05-08, 05-10, 05-11: los cheques reales del legacy por el servicio de InteliMarket, en una base desechable.   cheques.sh
1) cartera a plazo, al dia sin depositar y devueltos al 24/12, contra el legacy
2) del 14 al 23 de diciembre, dia por dia: entran los recibidos por la caja, la agenda ofrece los que vencen y se pasan al dia los que paso el legacy;
   al final la deuda de cada cliente es la que quedo en el legacy, y el asiento de cada dia tambien
3) los devueltos de 2026: la deuda sube por su valor y el asiento es el del legacy
4) cobrar una factura con cheque a plazo no baja la deuda; anular ese cobro tampoco la cambia"""
import asyncio, collections, datetime, os, subprocess, sys, time, uuid
from decimal import Decimal
import pymysql
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sync_incremental import NS
os.environ.update(JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", SUELDOK_API_KEY="")
import api.src.main  # noqa: F401 — todos los modelos registrados
from api.src.accounts_receivable.schemas import ReceivablePaymentCreate
from api.src.accounts_receivable.service import bounce_client_cheque, create_receivable_payment, void_receivable_payment
from api.src.checks import service as ch
from api.src.ruta_caja import service as caja
from api.src.ruta_caja.models import RouteLiquidation, RouteLiquidationItem, RouteSession
CID = "00000000-0000-0000-0000-000000000010"
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True, cursorclass=pymysql.cursors.DictCursor); c = my.cursor()
mal = 0; u = lambda k, i: str(uuid.uuid5(NS, f"{k}:{i}")); ent = lambda x: int(round(float(x or 0))); cli = lambda x: u("cli", x["IDCLIENTES"].strip())


def leg(sql, *a): c.execute(sql, a); return c.fetchall()
def igual(que, a, b, ej=()):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:500]} legacy/esperado {str(b)[:500]}", *([] if a == b else [list(ej)[:5]]), flush=True)


async def main():
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID) | p)
        p = subprocess.run([sys.executable, "../sync_desde_copia.py", "--base=" + os.environ["DATABASE_URL"].rsplit("/", 1)[1], "--once=cheques_deuda"], capture_output=True, text=True)
        print("      ", [l for l in (p.stdout + p.stderr).splitlines() if "cheques_deuda" in l or "rror" in l][-3:])
        usr = (await q("SELECT id FROM users LIMIT 1")).scalar()
        # 1) cartera
        ab = {k: leg(s)[0] for k, s in dict(plazo="SELECT COUNT(*) n, SUM(VALOR-COBRO) m FROM cheques_recibidos WHERE VALOR-COBRO<>0", dia="SELECT COUNT(*) n, SUM(VALOR) m FROM cheques_al_dia WHERE DEPOSITADO=0 AND FECHA>='2026-01-01'",
              dev="SELECT COUNT(*) n, SUM(VALOR-COBRO) m FROM chequesdevuelta WHERE VALOR-COBRO<>0").items()}; ab = {k: (v["n"], ent(v["m"])) for k, v in ab.items()}
        a = await ch.list_maturing_checks(db, CID, datetime.date(2030, 1, 1)); igual("cartera a plazo", (a["count"], int(a["total"])), ab["plazo"])
        s = (await caja.get_treasury_daily_summary(db, CID, datetime.date(2026, 12, 24)))["pending_checks_al_dia"]; igual("al dia sin depositar, en Tesoreria", (len(s), sum(x["monto"] for x in s)), ab["dia"])
        s = await ch.list_checks(db, CID, vigente_only=True, limit=2000); d = [x for x in s if x["tipo"] == "cheque" and x["estado"] == "rechazado"]; todos = await ch.list_checks(db, CID, estado="rechazado", limit=2000)
        igual("en la pantalla de Cheques aparecen todos los devueltos", len(d), len(todos)); igual("devueltos", (len(todos), int(sum(x["monto"] - x["monto_cobrado"] for x in todos))), ab["dev"]); print(f"       en la pantalla de Cheques: {len(s)} documentos de 2026")

        # 05-14: la ficha de cada deudor (la que ve el vendedor) contra las cuatro tablas de deuda, y buscar por numero y por cliente
        from api.src.inteliforce.service import get_customer_360
        deu = collections.defaultdict(lambda: [0, 0, 0, 0])
        for n_, sql in enumerate(("SELECT IDCLIENTES, SUM(MONTO-COBRO) m FROM ctas_a_cobrar WHERE MONTO-COBRO<>0 GROUP BY 1", "SELECT IDCLIENTES, SUM(VALOR-COBRO) m FROM cheques_recibidos WHERE VALOR-COBRO<>0 GROUP BY 1",
                                  "SELECT IDCLIENTES, SUM(VALOR-COBRO) m FROM chequesdevuelta WHERE VALOR-COBRO<>0 GROUP BY 1", "SELECT IDCLIENTES, SUM(MONTO-COBRO) m FROM pagares WHERE MONTO-COBRO<>0 GROUP BY 1")):
            for x in leg(sql): deu[cli(x)][n_] += ent(x["m"])
        dif, tot, sin = [], collections.Counter(), 0
        for k, v in deu.items():
            f = await get_customer_360(db, CID, k)
            if not f: sin += 1; continue
            m = [int(f[a]) for a in ("cuentas_por_cobrar_pendiente", "cheques_en_cartera", "cheques_rechazados", "pagares")]; tot["im"] += int(f["deuda_total_consolidada"]); tot["leg"] += sum(v)
            if m != v or int(f["deuda_total_consolidada"]) != sum(v): dif.append((k[:8], m, v))
        igual(f"ficha de {len(deu) - sin} deudores (facturas, a plazo, devueltos, pagares y total): distintas", len(dif), 0, dif); igual("deuda sumada de las fichas", tot["im"], tot["leg"]); print("       deudores que no son clientes de InteliMarket:", sin)
        mu = leg("(SELECT NOCHEQUE, IDCLIENTES, VALOR-COBRO m, 'cartera' e FROM cheques_recibidos WHERE VALOR-COBRO<>0 ORDER BY VALOR DESC LIMIT 20) UNION ALL (SELECT NOCHEQUE, IDCLIENTES, VALOR-COBRO, 'rechazado' FROM chequesdevuelta WHERE VALOR-COBRO<>0 LIMIT 20) UNION ALL (SELECT NOCHEQUE, IDCLIENTES, VALOR, 'aldia' FROM cheques_al_dia WHERE DEPOSITADO=0 AND FECHA>='2026-01-01' LIMIT 20)")
        perd = []
        for x in mu:
            for f in (dict(search=(x["NOCHEQUE"] or "0").strip()), dict(customer_id=cli(x))):
                if not any(int(y["monto"] - y["monto_cobrado"]) == ent(x["m"]) and str(y["customer_id"]) == cli(x) and (y["estado"] == "rechazado") == (x["e"] == "rechazado") for y in await ch.list_checks(db, CID, limit=2000, **f)): perd.append((x["NOCHEQUE"], x["e"], list(f)[0]))
        igual(f"{len(mu)} cheques buscados por numero y por cliente: sin encontrar", len(perd), 0, perd)

        # 2) una semana y media, dia por dia
        async def deudas(): return {str(r[0]): int(r[1]) for r in await q("SELECT customer_id, saldo_utilizado FROM credit_accounts WHERE company_id=:c AND saldo_utilizado<>0")}
        await q("UPDATE checks SET estado='anulado' WHERE company_id=:c"); await q("UPDATE credit_accounts SET saldo_utilizado=0, saldo_disponible=limite_credito WHERE company_id=:c"); await db.commit()
        D0, D1 = "2026-12-14", "2026-12-23"
        rec = {x["IDCHEQUESRECIBIDOS"]: x for x in leg("SELECT * FROM cheques_recibidos WHERE FECHA <= %s AND (FECHA >= %s OR VALOR-COBRO<>0 OR IDCHEQUESRECIBIDOS IN (SELECT IDCHEQUESRECIBIDOS FROM cobroschequesrecibidos WHERE FECHA >= %s))", D1, D0, D0)}
        cob = leg("SELECT c.*, (SELECT COUNT(*) FROM cheques_al_dia d WHERE d.ID_CAJA=c.ID_CAJAS AND d.IDCLIENTES=c.IDCLIENTES AND d.NOCHEQUE=c.NOCHEQUE AND d.VALOR=c.MONTO) pasa FROM cobroschequesrecibidos c WHERE c.FECHA >= %s ORDER BY c.IDCOBROS", D0)
        antes = collections.Counter()
        for x in cob: antes[x["IDCHEQUESRECIBIDOS"]] += x["MONTO"]
        id_ = {}
        for i, x in rec.items():
            if str(x["FECHA"]) >= D0: continue
            saldo = x["VALOR"] - x["COBRO"] + antes[i]; id_[i] = str(uuid.uuid4())
            await q("INSERT INTO checks(id,company_id,customer_id,tipo,numero,monto,moneda,fecha_emision,fecha_vencimiento,estado,es_diferido) VALUES(:i,:c,:k,'cheque',:n,:m,'PYG',:e,:v,'cartera',true)", i=id_[i], k=cli(x), n=x["NOCHEQUE"] or "0", m=saldo, e=x["FECHA"], v=x["FECVEN"])
            await q("UPDATE credit_accounts SET saldo_utilizado=saldo_utilizado+:m WHERE company_id=:c AND customer_id=:k", m=saldo, k=cli(x))
        await db.commit(); print(f"       pendientes al empezar el 14/12: {len(id_)}"); n = collections.Counter(); fuera, al_recibir, asi = [], [], []
        for dia in sorted({str(x["FECHA"]) for x in [*rec.values(), *cob] if D0 <= str(x["FECHA"]) <= D1}):
            fd = datetime.date.fromisoformat(dia); por = collections.defaultdict(list)
            for i, x in rec.items():
                if str(x["FECHA"]) == dia: por[x["ID_CAJA"]].append(x)
            for k, l in por.items():   # 05-06: entran al autorizar la rendicion
                ses = RouteSession(id=uuid.uuid4(), company_id=uuid.UUID(CID), cobrador_id=usr, fecha=fd, created_by=usr, estado="cerrada"); liq = RouteLiquidation(id=uuid.uuid4(), route_session_id=ses.id, estado="pendiente")
                db.add(ses); await db.flush(); db.add(liq); await db.flush()
                for x in l: db.add(RouteLiquidationItem(liquidation_id=liq.id, tipo="cheque", numero=x["NOCHEQUE"] or "0", monto=x["VALOR"], customer_id=uuid.UUID(cli(x)), vencimiento=x["FECVEN"]))
                await db.flush(); a0 = sum((await deudas()).values()); await caja._cheques_a_cartera(db, ses, liq, str(usr)); await db.commit(); plazo = [x for x in l if x["FECVEN"] > fd]
                if sum((await deudas()).values()) - a0 != sum(x["VALOR"] for x in plazo): al_recibir.append(k)
                hay = collections.defaultdict(list)
                for r in await q("SELECT id, customer_id, numero, monto FROM checks WHERE route_session_id=:s", s=ses.id): hay[str(r[1]), r[2], int(r[3])].append(str(r[0]))
                for x in l: id_[x["IDCHEQUESRECIBIDOS"]] = hay[cli(x), (x["NOCHEQUE"] or "0").strip(), x["VALOR"]].pop(); n["recibidos"] += 1; n["recibidos ya vencidos o del dia"] += x["FECVEN"] <= fd; n["monto recibido"] += x["VALOR"]
            hoy = [x for x in cob if str(x["FECHA"]) == dia]; pasan = [x for x in hoy if x["pasa"]]
            for x in hoy:   # los que se cobraron en la caja sin pasar a cheque al dia
                if x["pasa"]: continue
                r = await ch.aplicar_cobro(db, CID, id_[x["IDCHEQUESRECIBIDOS"]], Decimal(x["MONTO"]), "efectivo", str(usr), a_plazo=True); n["cobrados en la caja"] += 1
                if not r.get("ok"): fuera.append((dia, x["NOCHEQUE"], r))
            await db.commit()
            if not pasan: continue
            hasta = max(rec[x["IDCHEQUESRECIBIDOS"]]["FECVEN"] for x in pasan); ag = {str(x["id"]) for x in (await ch.list_maturing_checks(db, CID, hasta))["items"]}
            ids = [id_[x["IDCHEQUESRECIBIDOS"]] for x in pasan]; f = [x["NOCHEQUE"] for x, i in zip(pasan, ids) if i not in ag]
            if f: fuera.append((dia, f))
            t = await ch.transfer_matured_checks(db, CID, [uuid.UUID(i) for i in ids if i in ag], str(usr)); n["pasados al dia"] += t["transferred"]; n["monto pasado"] += sum(x["MONTO"] for x in pasan); n["ofrecidos y no pasados ese dia"] += len(ag - set(ids))
            ev = await q("SELECT a.codigo_legacy, g.tipo, SUM(g.monto) FROM general_ledger_entries g JOIN general_ledger_accounts a ON a.id=g.account_id WHERE g.doc_tipo='cheque_al_dia' AND g.doc_id IN (SELECT id FROM check_events WHERE check_id = ANY(CAST(:i AS uuid[]))) GROUP BY 1,2", i=ids)
            m = sum(x["MONTO"] for x in pasan); g = {(r[0], r[1]): int(r[2]) for r in ev}
            if g != {("1116", "debe"): m, ("1121", "haber"): m}: asi.append((dia, m, g))
            print(f"       {dia}: recibidos {sum(map(len, por.values()))}, vencen hasta {hasta}, agenda {len(ag)}, pasados {len(ids)} por {m}", flush=True)
        print("      ", dict(n)); igual("cheques que el legacy paso y la agenda no ofrecia", len(fuera), 0, fuera); igual("cajas donde recibir a plazo no sube la deuda por su valor", len(al_recibir), 0, al_recibir); igual("dias con asiento distinto (1116 contra 1121)", len(asi), 0, asi)
        espera = collections.Counter(); tarde = collections.Counter()
        for x in cob:
            if str(x["FECHA"]) > D1: tarde[x["IDCHEQUESRECIBIDOS"]] += x["MONTO"]
        for i, x in rec.items():
            v = x["VALOR"] - x["COBRO"] + tarde[i]
            if x["FECVEN"] > x["FECHA"] or str(x["FECHA"]) < D0: espera[cli(x)] += v
        espera = {k: v for k, v in espera.items() if v}; de = await deudas()
        igual(f"deuda por cheques a plazo de cada cliente al cierre del 23/12 ({len(espera)} clientes, {sum(espera.values())}): distintas", len(d := [(k, de.get(k, 0), espera.get(k, 0)) for k in {*de, *espera} if de.get(k, 0) != espera.get(k, 0)]), 0, d)

        # 3) devueltos de 2026
        dv = leg("SELECT * FROM chequesdevuelta WHERE FECHA >= '2026-01-01'"); a0 = sum(de.values()); ids, err = [], []
        banco = str((await q("SELECT id FROM bank_accounts WHERE company_id=:c AND account_code='11117'")).scalar())
        for x in dv:
            i = str(uuid.uuid4()); await q("INSERT INTO checks(id,company_id,customer_id,tipo,numero,monto,moneda,fecha_vencimiento,estado,es_diferido,observaciones) VALUES(:i,:c,:k,'cheque',:n,:m,'PYG',:e,'acreditado',false,'LEGACY:chk_dia:0')", i=i, k=cli(x), n=x["NOCHEQUE"] or "0", m=x["VALOR"], e=x["FECHA"]); await db.commit()
            r = await bounce_client_cheque(db, CID, i, "Sin fondos", str(usr))
            if r.get("status") != 400: err.append((x["NOCHEQUE"], "acepto sin banco"))
            await db.rollback(); r = await bounce_client_cheque(db, CID, i, "Sin fondos", str(usr), banco); ids.append(i)
            if not r.get("ok"): err.append((x["NOCHEQUE"], r))
        igual(f"{len(dv)} devueltos de 2026: rechazados o sin pedir banco", len(err), 0, err); tot = sum(x["VALOR"] for x in dv); igual("la deuda sube por su valor", sum((await deudas()).values()) - a0, tot)
        g = {(r[0], r[1]): int(r[2]) for r in await q("SELECT a.codigo_legacy, g.tipo, SUM(g.monto) FROM general_ledger_entries g JOIN general_ledger_accounts a ON a.id=g.account_id WHERE g.doc_tipo='cheque_rechazado' AND g.doc_id IN (SELECT id FROM check_events WHERE check_id = ANY(CAST(:i AS uuid[]))) GROUP BY 1,2", i=ids)}
        igual("asiento de los devueltos (1125 contra 11117)", g, {("1125", "debe"): tot, ("11117", "haber"): tot})
        lg = ent(leg("SELECT SUM(MONTO) m FROM assiento WHERE IDCODICUENT='1125' AND DH=0 AND ID_CAJAS IN (SELECT ID_CAJA FROM chequesdevuelta WHERE FECHA>='2026-01-01')")[0]["m"]); igual("lo mismo que asento el legacy en 1125", tot, lg)

        # 4) factura cobrada con cheque a plazo
        fac = (await q("SELECT DISTINCT ON (customer_id) id, customer_id, saldo_pendiente FROM accounts_receivable WHERE company_id=:c AND saldo_pendiente>0 AND estado<>'anulado' ORDER BY customer_id, id LIMIT 60")).all()
        for r in fac: await q("UPDATE credit_accounts SET saldo_utilizado=saldo_utilizado+:m WHERE company_id=:c AND customer_id=:k", m=r[2], k=r[1])
        await db.commit(); a0 = await deudas(); err, pag = [], []
        for r in fac:   # 05-07: el que pasa su limite necesita la autorizacion de Creditos
            await q("INSERT INTO cheque_authorizations(id,company_id,customer_id,numero,monto,estado,autorizado_por,created_at) VALUES(gen_random_uuid(),:c,:k,'777',:m,'pendiente',:u,now())", k=r[1], m=r[2], u=usr)
            x = await create_receivable_payment(db, CID, ReceivablePaymentCreate(customer_id=r[1], monto_total=r[2], forma_pago="cheque", cheque_numero="777", cheque_banco="BANCO", cheque_fecha_emision=datetime.date(2026, 12, 23), cheque_fecha_cobro=datetime.date(2027, 1, 22), allocations=[dict(accounts_receivable_id=r[0], monto=r[2])]), str(usr))
            await db.commit()
            if x.get("error"): err.append(x["error"]); continue
            pag.append(x["id"])
            if (await q("SELECT saldo_pendiente FROM accounts_receivable WHERE id=:i", i=r[0])).scalar() != 0 or (await q("SELECT es_diferido AND estado='cartera' FROM checks WHERE receivable_payment_id=:i", i=x["id"])).scalar() is not True: err.append(str(r[0]))
        igual(f"{len(fac)} facturas cobradas con cheque a plazo: con error", len(err), 0, err); igual("la deuda de los clientes no cambio", await deudas() == a0, True)
        for i in pag[:10]: await void_receivable_payment(db, CID, i, "prueba", str(usr))
        await db.commit(); igual("ni al anular 10 de esos cobros", await deudas() == a0, True)
    print("COMPLETO" if not mal else f"{mal} DIFERENCIAS")
asyncio.run(main())
