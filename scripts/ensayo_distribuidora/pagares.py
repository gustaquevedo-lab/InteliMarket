"""05-13: los pagares reales del legacy por la caja de InteliMarket, en una base desechable.   pagares.sh
1) los que siguen abiertos, contra el legacy: cantidad, saldo, motivo y lo que muestra la pantalla
2) desde el 1/11, caja por caja: se firman y se cobran en la rendicion como en el legacy; al final el saldo de cada pagare, la deuda de cada
   cliente y la cuenta 1122 de cada mes tienen que ser los del legacy
3) lo que no se puede: cobrar de mas, cobrar suelto, el mismo pagare en dos cajas"""
import asyncio, collections, datetime, os, subprocess, sys, uuid
from decimal import Decimal
import pymysql
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sync_incremental import NS
os.environ.update(JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", SUELDOK_API_KEY="")
import api.src.main  # noqa: F401 — todos los modelos registrados
from fastapi import HTTPException
from api.src.checks import service as ch
from api.src.checks.router import _solo_por_caja
from api.src.ruta_caja import service as caja
from api.src.ruta_caja.schemas import PreCloseAuthRequest
CID = "00000000-0000-0000-0000-000000000010"; D0 = "2026-11-01"
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True, cursorclass=pymysql.cursors.DictCursor); c = my.cursor()
mal = 0; u = lambda k, i: str(uuid.uuid5(NS, f"{k}:{i}")); cli = lambda x: u("cli", x["IDCLIENTES"].strip())


def leg(sql, *a): c.execute(sql, a); return c.fetchall()
def igual(que, a, b, ej=()):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:500]} legacy/esperado {str(b)[:500]}", *([] if a == b else [list(ej)[:5]]), flush=True)


async def main():
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID) | p)
        p = subprocess.run([sys.executable, "../sync_desde_copia.py", "--base=" + os.environ["DATABASE_URL"].rsplit("/", 1)[1], "--once=cheques_deuda"], capture_output=True, text=True)
        print("      ", [l for l in (p.stdout + p.stderr).splitlines() if "cheques_deuda" in l or "rror" in l][-3:])
        us = [str(r[0]) for r in await q("SELECT id FROM users ORDER BY id LIMIT 3")]; vende, sup = us[0], us[1]

        # 1) los abiertos
        ab = leg("SELECT * FROM pagares WHERE MONTO-COBRO<>0")
        pan = [x for x in await ch.list_checks(db, CID, vigente_only=True, limit=2000) if x["tipo"] == "pagare" and x["estado"] == "cartera"]
        igual("pagares abiertos en la pantalla (cantidad, saldo)", (len(pan), int(sum(x["monto"] - x["monto_cobrado"] for x in pan))), (len(ab), sum(x["MONTO"] - x["COBRO"] for x in ab)))
        mot = {str(x["id"]): (x["observaciones"] or "").partition(" ")[2] for x in pan}
        d = [x["IDPAGARES"] for x in ab if " ".join((x["MOTIVO"] or "").split())[:20].lower() != " ".join(mot.get(u("pagare", x["IDPAGARES"]), "?").split())[:20].lower()]
        igual("pagares sin el motivo de Columbia", len(d), 0, d)
        s = await ch.get_checks_summary(db, CID, True); venc = [x for x in ab if x["FECHA_VENCIMIENTO"] < datetime.date.today()]
        igual("en mora (cantidad, saldo)", (s["cant_pagares_vencidos"], int(s["total_pagares_vencidos"])), (len(venc), sum(x["MONTO"] - x["COBRO"] for x in venc)))

        # 2) desde el 1/11: queda solo lo que ya existia, con el saldo de esa fecha
        nuevos = leg("SELECT * FROM pagares WHERE FECHA >= %s ORDER BY IDPAGARES", D0); cob = leg("SELECT * FROM cobrospagares WHERE FECHA >= %s ORDER BY IDCOBROS", D0)
        ids = {x["IDPAGARES"] for x in nuevos}; viejos = [x for x in leg("SELECT * FROM pagares WHERE FECHA < %s AND (MONTO-COBRO<>0 OR IDPAGARES IN (SELECT IDPAGARES FROM cobrospagares WHERE FECHA >= %s))", D0, D0)]
        post = collections.Counter()
        for x in cob: post[x["IDPAGARES"]] += x["MONTO"]
        await q("UPDATE checks SET estado='anulado' WHERE company_id=:c AND tipo='pagare'"); await q("UPDATE credit_accounts SET saldo_utilizado=0, saldo_disponible=limite_credito WHERE company_id=:c")
        id_ = {}
        for x in viejos:
            id_[x["IDPAGARES"]] = i = str(uuid.uuid4())
            await q("INSERT INTO checks(id,company_id,customer_id,tipo,numero,monto,monto_cobrado,moneda,fecha_emision,fecha_vencimiento,estado,es_diferido) VALUES(:i,:c,:k,'pagare',:n,:m,:g,'PYG',:e,:e,'cartera',false)", i=i, k=cli(x), n=x["NUMERO"], m=x["MONTO"], g=x["COBRO"] - post[x["IDPAGARES"]], e=x["FECHA"])
            await q("UPDATE credit_accounts SET saldo_utilizado=saldo_utilizado+:m WHERE company_id=:c AND customer_id=:k", m=x["MONTO"] - x["COBRO"] + post[x["IDPAGARES"]], k=cli(x))
        await db.commit(); print(f"       al 1/11: {len(viejos)} abiertos; se firman {len(nuevos)} por {sum(x['MONTO'] for x in nuevos)} y se cobran {len(cob)} por {sum(x['MONTO'] for x in cob)}")
        # sin linea de credito en Columbia el ajuste no tiene donde anotarse: la deuda se mira en los documentos
        deuda = lambda: q("SELECT customer_id::text, SUM(monto-monto_cobrado)::bigint FROM checks WHERE company_id=:c AND tipo='pagare' AND estado='cartera' GROUP BY 1")
        cuenta = str((await q("SELECT codigo_legacy FROM general_ledger_accounts WHERE company_id=:c AND codigo_legacy IN (SELECT account_code FROM accounting_role_mappings WHERE company_id=:c AND role_key='sobrante-faltante') LIMIT 1")).scalar())

        async def rendir(fecha, items):
            """caja propia con esas lineas; lo que falta para cuadrar entra como otro ingreso, como en Columbia"""
            s = await caja.open_route_session(db, CID, vende, None, fecha, Decimal(0), vende, allow_multiple=True); await db.commit()
            ent = sum(i["monto"] for i in items if i["tipo"] == "pagare_entregado"); cb = sum(i["monto"] for i in items if i["tipo"] == "cobro_pagare")
            if ent > cb: items = [*items, dict(tipo="otro_ingreso", numero="1", monto=ent - cb, account_code=cuenta)]
            if ent:
                a = await caja.request_preclose_authorization(db, CID, str(s.id), vende, PreCloseAuthRequest(pagares=ent, otros_ingresos=max(ent - cb, 0))); await caja.approve_preclose_authorization(db, str(a.id), sup)
            l = await caja.close_session(db, str(s.id), Decimal(max(cb - ent, 0)), 0, 0, 0, 0, items, closed_by=vende)
            return s, l

        por = collections.defaultdict(lambda: [None, [], []])
        for x in nuevos: por[x["ID_CAJA"]][0] = x["FECHA"]; por[x["ID_CAJA"]][1].append(x)
        for x in cob: por[x["ID_CAJAS"]][0] = por[x["ID_CAJAS"]][0] or x["FECHA"]; por[x["ID_CAJAS"]][2].append(x)
        err, dif = [], []
        for caja_, (fecha, firma, cobra) in sorted(por.items()):
            its = [dict(tipo="pagare_entregado", numero=x["NUMERO"], monto=x["MONTO"], concepto=x["MOTIVO"], customer_id=cli(x)) for x in firma]
            for x in cobra:   # se elige de la lista que ofrece la pantalla, buscando por el numero
                ops = [o for o in await caja.documentos_por_cobrar(db, CID, "cobro_pagare", x["NUMEDOCU"]) if o["id"] == id_.get(x["IDPAGARES"])]
                if not ops or ops[0]["customer_id"] != cli(x): err.append((caja_, "no lo ofrece", x["NUMEDOCU"])); continue
                its.append(dict(tipo="cobro_pagare", numero=x["NUMEDOCU"], monto=x["MONTO"], check_id=ops[0]["id"], customer_id=ops[0]["customer_id"]))
            try:
                s, l = await rendir(fecha, its)
                if caja.diferencia_liquidacion(l): dif.append((caja_, int(caja.diferencia_liquidacion(l))))
                await caja.authorize_liquidation(db, str(l.id), sup)
            except HTTPException as e: await db.rollback(); err.append((caja_, e.detail)); continue
            hay = [tuple(r) for r in await q("SELECT id::text, numero, customer_id::text, monto::bigint FROM checks WHERE route_session_id=:s AND tipo='pagare' AND fecha_emision=:f AND estado='cartera'", s=s.id, f=fecha)]
            for x in firma:
                m = [h for h in hay if h[1:] == (x["NUMERO"], cli(x), x["MONTO"])]
                if not m: err.append((caja_, "no quedo el pagare", x["NUMERO"], hay)); continue
                id_[x["IDPAGARES"]] = m[0][0]; hay.remove(m[0])
        igual(f"cajas con pagares ({len(por)}): con error", len(err), 0, err); igual("cajas que no cuadran", len(dif), 0, dif)
        ult = {x["IDPAGARES"]: x["MONTO"] - x["COBRO"] for x in [*viejos, *nuevos]}
        nu = {str(r[0]): int(r[1]) for r in await q("SELECT id, monto-monto_cobrado FROM checks WHERE company_id=:c AND tipo='pagare' AND estado<>'anulado'")}
        d = [(k, nu.get(id_.get(k)), v) for k, v in ult.items() if nu.get(id_.get(k)) != v]; igual(f"saldo de cada pagare ({len(ult)}): distintos", len(d), 0, d)
        igual("saldo total de pagares", sum(nu.values()), int(leg("SELECT SUM(MONTO-COBRO) m FROM pagares")[0]["m"]))
        es = collections.Counter()
        for x in ab: es[cli(x)] += x["MONTO"] - x["COBRO"]
        igual(f"deuda por pagares de cada cliente ({len(es)})", {k: int(v) for k, v in await deuda()}, dict(es))
        lin = {str(r[0]): int(r[1]) for r in await q("SELECT customer_id, saldo_utilizado FROM credit_accounts WHERE company_id=:c", )}; d = [(k, lin[k], v) for k, v in es.items() if k in lin and lin[k] != v]
        igual(f"linea de credito usada, clientes con linea ({sum(k in lin for k in es)}): distintas", len(d), 0, d)
        cerr = "ID_CAJAS IN (SELECT IDCAJA FROM cajas WHERE CIERE=1)"
        l1 = {(r["m"], r["d"]): int(r["t"]) for r in leg(f"SELECT MONTH(FECHA) m, DH d, SUM(MONTO) t FROM assiento WHERE IDCODICUENT=1122 AND FECHA >= %s GROUP BY 1,2", D0)}
        n1 = {(int(r[0]), int(r[1])): int(r[2]) for r in await q("SELECT extract(month FROM s.fecha), CASE WHEN g.tipo='debe' THEN 0 ELSE 1 END, SUM(g.monto) FROM general_ledger_entries g JOIN general_ledger_accounts a ON a.id=g.account_id JOIN route_liquidations l ON l.id=g.doc_id JOIN route_sessions s ON s.id=l.route_session_id WHERE g.doc_tipo='cierre_caja' AND a.codigo_legacy='1122' AND s.legacy_caja_id IS NULL GROUP BY 1,2")}
        sin = leg("SELECT MONTH(p.FECHA) m, 1 d, SUM(p.MONTO) t FROM cobrospagares p WHERE p.FECHA >= %s AND NOT EXISTS (SELECT 1 FROM assiento a WHERE a.IDCODICUENT=1122 AND a.DH=1 AND a.NUMERDOC=CAST(p.ID_CAJAS AS CHAR)) GROUP BY 1", D0)
        for r in sin: l1[r["m"], r["d"]] = l1.get((r["m"], r["d"]), 0) + int(r["t"]); print(f"       cobrados en cajas que Columbia todavia no asento: mes {r['m']}, {int(r['t'])}")
        igual("cuenta 1122 por mes (debe 0, haber 1)", dict(sorted(n1.items())), dict(sorted(l1.items())))

        # 3) lo que no se puede
        async def no(que, cod, f):
            try: r = await f(); r = r if isinstance(r, dict) else {}
            except HTTPException as e: await db.rollback(); r = dict(status=e.status_code, error=e.detail)
            igual(que, r.get("status"), cod); print("       ", r.get("error"))
        k = max(nu, key=nu.get); cl = str((await q("SELECT customer_id FROM checks WHERE id=:i", i=k)).scalar()); L = lambda m: [dict(tipo="cobro_pagare", numero="x", monto=m, check_id=k, customer_id=cl)]; hoy = datetime.date(2026, 12, 28)
        await no("cobrar mas que el saldo", 400, lambda: rendir(hoy, L(nu[k] + 1)))
        await no("cobrar suelto, fuera de la caja", 409, lambda: _solo_por_caja(db, CID))
        a, b = [str((await rendir(hoy, L(nu[k])))[1].id) for _ in range(2)]; await caja.authorize_liquidation(db, a, sup)
        await no("el mismo pagare cobrado en dos cajas: la segunda no se autoriza", 409, lambda: caja.authorize_liquidation(db, b, sup))
        igual("la segunda caja sigue pendiente", (await q("SELECT estado FROM route_liquidations WHERE id=:i", i=b)).scalar(), "pendiente")
    print("CON DIFERENCIAS" if mal else "COMPLETO")


asyncio.run(main())
