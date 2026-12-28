"""05-24: el asiento de cada caja real que movio cheques, pagares o devueltos, contra el del legacy, cuenta por cuenta, en una base desechable.   asientos_caja.sh
Los conceptos de la caja salen de `movimiento` y van por su tipo de linea; las lineas a las que el usuario les elige la cuenta (egresos, ingresos,
pagos, depositos) se toman del asiento con la cuenta que eligio (NUMERDOC es ahi el comprobante: la caja esta en ID_CAJAS). La mercaderia de la carga entra por su cuenta: su asiento lo prueba dia_real.sh.
Despues: el cheque devuelto dentro de una caja se asienta una sola vez, aunque pase el repaso de pendientes."""
import asyncio, collections, datetime, os, sys, uuid
from decimal import Decimal
import pymysql
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sync_incremental import NS
os.environ.update(JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", SUELDOK_API_KEY="")
import api.src.main  # noqa: F401 — todos los modelos registrados
from api.src.integrated_finance import libro
from api.src.ruta_caja import service as caja
from api.src.ruta_caja.models import RouteLiquidation, RouteLiquidationItem, RouteSession
CID = "00000000-0000-0000-0000-000000000010"; D0, D1 = "2026-11-01", "2026-12-23"
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True, cursorclass=pymysql.cursors.DictCursor); c = my.cursor()
mal = 0; u = lambda k, i: str(uuid.uuid5(NS, f"{k}:{i}")); ent = lambda x: int(round(float(x or 0)))
# concepto de movimiento -> tipo de linea nuestra; los cheques y el efectivo van aparte
TIPO = {"factura firmada": "credito", "pagares": "pagare_entregado", "cheques devueltos": "cheque_devuelto", "cobros facturas": "cobro", "cobros cheques a plazo": "cobro_cheque_plazo",
        "cobros cheques devueltos": "cobro_cheque_devuelto", "cobros pagares": "cobro_pagare"}
SISTEMA = {*TIPO, "cheques a plazo", "cheques al dia", "efectivo"}


def leg(sql, *a): c.execute(sql, a); return c.fetchall()
def igual(que, a, b, ej=()):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:500]} legacy/esperado {str(b)[:500]}", *([] if a == b else [list(ej)[:6]]), flush=True)


async def main():
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID) | p); usr, sup = [r[0] for r in await q("SELECT id FROM users ORDER BY id LIMIT 2")]
        cajas = {x["IDCAJA"]: x for x in leg("SELECT IDCAJA, FECHA, FECCIERE FROM cajas WHERE CIERE=1 AND FECHA BETWEEN %s AND %s AND IDCAJA IN (SELECT IDCAJA FROM movimiento WHERE CONCEPTO LIKE '%%heque%%' OR CONCEPTO LIKE '%%agare%%')", D0, D1)}
        I = ",".join(map(str, cajas)); mov, asi, chq = (collections.defaultdict(list) for _ in range(3))
        for x in leg(f"SELECT IDCAJA, CONCEPTO, CONTROL, MONTO FROM movimiento WHERE IDCAJA IN ({I})"): mov[x["IDCAJA"]].append(x)
        for x in leg(f"SELECT ID_CAJAS, IDCODICUENT, DH, MONTO, CONCEPTO FROM assiento WHERE ID_CAJAS IN ({I})"): asi[x["ID_CAJAS"]].append(x)
        for x in leg(f"SELECT ID_CAJA, NOCHEQUE, VALOR, FECVEN FROM cheques_recibidos WHERE ID_CAJA IN ({I}) UNION ALL SELECT ID_CAJA, NOCHEQUE, VALOR, NULL FROM cheques_al_dia WHERE ID_CAJA IN ({I})"): chq[x["ID_CAJA"]].append(x)
        plan = {r[0] for r in await q("SELECT codigo_legacy FROM general_ledger_accounts WHERE company_id=:c")}
        n, dif, sin, bien = collections.Counter(), [], [], collections.Counter(); tot = [collections.Counter(), collections.Counter()]
        for i, x in sorted(cajas.items()):
            if not asi[i]: sin.append(i); continue
            fecha = x["FECHA"]; its = []; ef = pl = ad = 0
            for m in mov[i]:
                k = m["CONCEPTO"].strip().lower(); v = ent(m["MONTO"])
                if k in TIPO: its.append(dict(tipo=TIPO[k], numero=str(i), monto=v)); n[TIPO[k]] += 1
                elif k == "efectivo": ef += v
                elif k == "cheques a plazo": pl += v
                elif k == "cheques al dia": ad += v
            # el cheque del dia y el de plazo se distinguen solo por su vencimiento
            reales = [(h["NOCHEQUE"], ent(h["VALOR"]), h["FECVEN"] or fecha) for h in chq[i]]
            if (sum(v for _, v, f in reales if f > fecha), sum(v for _, v, f in reales if f <= fecha)) != (pl, ad):
                n["cajas donde la fecha del cheque no dice lo que Columbia anoto"] += 1; reales = [("P", pl, fecha + datetime.timedelta(9)), ("D", ad, fecha)]
            for no, v, f in reales:
                if v: its.append(dict(tipo="cheque", numero=str(no or i)[:50], monto=v, vencimiento=f)); n["cheques"] += 1
            for a in asi[i]:   # lo que lleva la cuenta que eligio quien cargo
                if a["CONCEPTO"].strip().lower() in SISTEMA: continue
                its.append(dict(tipo="otro_ingreso" if a["DH"] else "gasto", numero=str(i), monto=ent(a["MONTO"]), account_code=str(a["IDCODICUENT"])))
                if str(a["IDCODICUENT"]) not in plan: n[f"cuenta {a['IDCODICUENT']} fuera del plan"] += 1
            ses = RouteSession(id=uuid.uuid4(), company_id=uuid.UUID(CID), cobrador_id=usr, fecha=fecha, created_by=usr, estado="cerrada", closed_at=x["FECCIERE"] or datetime.datetime.combine(fecha, datetime.time(12)))
            if ses.closed_at.tzinfo is None if isinstance(ses.closed_at, datetime.datetime) else True:
                d = ses.closed_at; ses.closed_at = datetime.datetime(d.year, d.month, d.day, 15, tzinfo=datetime.timezone.utc)
            liq = RouteLiquidation(id=uuid.uuid4(), route_session_id=ses.id, estado="autorizada", efectivo_declarado=ef, cheques_declarado=pl + ad, efectivo_esperado=ef + pl + ad)
            db.add(ses); await db.flush(); db.add(liq); await db.flush()
            for d in its: db.add(RouteLiquidationItem(liquidation_id=liq.id, **d))
            await db.flush(); ok = await libro.asentar_cierre_caja(db, liq.id)
            nu, le = collections.Counter(), collections.Counter()
            for k, t, v in await q("SELECT a.codigo_legacy, g.tipo, SUM(g.monto) FROM general_ledger_entries g JOIN general_ledger_accounts a ON a.id=g.account_id WHERE g.doc_id=:i GROUP BY 1,2", i=liq.id): nu[k] += int(v) if t == "debe" else -int(v)
            for a in asi[i]: le[str(a["IDCODICUENT"])] += ent(a["MONTO"]) if a["DH"] == 0 else -ent(a["MONTO"])
            nu, le = ({k: v for k, v in z.items() if v} for z in (nu, le)); tot[0].update(nu); tot[1].update(le)
            # el asiento de Columbia a veces no cuadra por unos guaranies: el nuestro cierra siempre y la diferencia queda en efectivo
            propio = round(sum(float(a["MONTO"]) * (1 if a["DH"] == 0 else -1) for a in asi[i])); d = {k: nu.get(k, 0) - le.get(k, 0) for k in {*nu, *le} if nu.get(k, 0) != le.get(k, 0)}
            if ok and propio and d == {"1115": -propio}: bien["cajas"] += 1; n["iguales; el de Columbia no cuadra"] += 1; n["Gs que le faltan o sobran"] += propio
            elif nu != le or not ok:
                motivo = (await q("SELECT motivo FROM accounting_pending WHERE doc_id=:i", i=liq.id)).scalar()
                dif.append((i, motivo, {k: (nu.get(k, 0), le.get(k, 0)) for k in {*nu, *le} if nu.get(k, 0) != le.get(k, 0)}))
            else: bien["cajas"] += 1
        await db.commit(); print("      ", dict(n)); print(f"       {len(cajas)} cajas con documentos; sin asiento en Columbia: {sin}")
        print("       mayores a 5 Gs:", [x for x in dif if any(abs(a - b) > 5 for a, b in x[2].values())]); igual(f"cajas con el asiento igual por cuenta ({bien['cajas']} de {len(cajas) - len(sin)}): distintas", len(dif), 0, dif)
        docs = ("1115", "1116", "1121", "1122", "1124", "1125"); tot[1]["1115"] -= n["Gs que le faltan o sobran"]; igual("neto por cuenta de documentos (efectivo de Columbia con lo que no le cuadra)", {k: tot[0][k] for k in docs}, {k: tot[1][k] for k in docs})

        # el devuelto dentro de la caja, con un cheque que ya estaba en InteliMarket
        cl = (await q("SELECT customer_id FROM credit_accounts WHERE company_id=:c LIMIT 1")).scalar(); k = str(uuid.uuid4()); hoy = datetime.date(2026, 12, 28)
        await q("INSERT INTO checks(id,company_id,customer_id,tipo,numero,monto,moneda,fecha_vencimiento,estado,es_diferido) VALUES(:i,:c,:k,'cheque','ENS-1',900000,'PYG',:e,'cartera',false)", i=k, k=cl, e=hoy); await db.commit()
        s = await caja.open_route_session(db, CID, str(usr), None, hoy, Decimal(0), str(usr), allow_multiple=True); await db.commit()
        # el cliente trae la plata en el momento: entra como otro ingreso
        from api.src.ruta_caja.schemas import PreCloseAuthRequest
        a = await caja.request_preclose_authorization(db, CID, str(s.id), str(usr), PreCloseAuthRequest(otros_ingresos=900000)); await caja.approve_preclose_authorization(db, str(a.id), str(sup))
        l = await caja.close_session(db, str(s.id), 0, 0, 0, 0, 0, [dict(tipo="cheque_devuelto", numero="ENS-1", monto=900000, customer_id=cl), dict(tipo="otro_ingreso", numero="1", monto=900000, account_code="1117")], closed_by=str(usr))
        await caja.authorize_liquidation(db, str(l.id), str(sup))
        en = lambda: q("SELECT COALESCE(SUM(CASE WHEN g.tipo='debe' THEN g.monto ELSE -g.monto END),0)::bigint FROM general_ledger_entries g JOIN general_ledger_accounts a ON a.id=g.account_id WHERE a.codigo_legacy='1125' AND (g.doc_id=:l OR g.doc_id IN (SELECT id FROM check_events WHERE check_id=:k))", l=l.id, k=k)
        igual("devuelto en la caja: sube 1125 una vez", (await en()).scalar(), 900000)
        await libro.contabilizar_pendientes(db, uuid.UUID(CID), hoy, datetime.date(2026, 12, 31)); await db.commit()
        igual("y despues del repaso de pendientes sigue siendo una", (await en()).scalar(), 900000)
    print("CON DIFERENCIAS" if mal else "COMPLETO")


asyncio.run(main())
