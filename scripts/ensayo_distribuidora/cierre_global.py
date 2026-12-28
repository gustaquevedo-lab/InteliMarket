"""04-17 en la copia: hoja del cierre contra los cierres globales reales de Columbia (cajas.DEPOSITO), y un depósito que se revierte y se vuelve a hacer.
En el servidor, desde repo_ui: PYTHONPATH=. python cierre_global.py [cierres=30]"""
import asyncio, collections, os, sys, uuid
import pymysql
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from api.src.ruta_caja import service as s
from api.src.ruta_caja.rendicion import CONTROL_1_KEYS
from api.src.ruta_caja.schemas import BankDepositCreate
sys.argv, args = sys.argv[:1], sys.argv[1:]
CID = "00000000-0000-0000-0000-000000000010"
NOMBRE = {"mercaderias en transito ventas": "facturas", "ventas": "facturas", "cobros facturas": "cobros", "cobros cheques a plazo": "cobros_cheques_plazo", "cobros cheques devueltos": "cobros_cheques_devueltos",
          "cobros pagares": "cobros_pagares", "otros ingresos": "otros_ingresos", "factura firmada": "credito", "devoluciones": "devoluciones", "otros egresos": "gastos", "cheques devueltos": "cheques_devueltos",
          "pagosproveedores": "pagos_proveedores", "anticipos/personales": "anticipos", "pagares": "pagares", "efectivo": "efectivo", "cheques al dia": "cheques", "cheques a plazo": "cheques"}
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
mal = 0


def ver(que, ok, det=""):
    global mal
    mal += not ok; print("OK   " if ok else "DIFER", que, det, flush=True)


async def main():
    e = create_async_engine("postgresql+asyncpg://intelimarket@127.0.0.1:5455/pantallas")
    async with AsyncSession(e, expire_on_commit=False) as db:
        uno = lambda q, **p: db.execute(text(q), p)
        c.execute("SELECT DEPOSITO, MIN(FECHA), GROUP_CONCAT(IDCAJA) FROM cajas WHERE DEPOSITO>0 AND FECHA>='2026-11-20' AND IDCAJA>270000 GROUP BY 1 ORDER BY 1 DESC LIMIT %s", (int(args[0]) if args else 30,))
        grupos = c.fetchall(); iguales = n_cajas = 0; ejemplo = None
        for g, f, cajas in grupos:
            ids = [int(x) for x in cajas.split(",")]
            c.execute(f"SELECT CONTROL, CONCEPTO, SUM(MONTO) FROM movimiento WHERE IDCAJA IN ({cajas}) GROUP BY 1,2")
            leg = collections.Counter()
            for ctl, con, m in c.fetchall(): leg[NOMBRE.get(con.strip().lower(), con)] += round(float(m))
            liqs = [r[0] for r in (await uno("SELECT l.id FROM route_liquidations l JOIN route_sessions r ON r.id=l.route_session_id WHERE r.company_id=:c AND r.legacy_caja_id = ANY(:i)", c=CID, i=ids)).fetchall()]
            h = await s.planilla_cierre(db, CID, liqs); aca = {**h["conceptos"], "efectivo": h["efectivo"], "cheques": h["cheques"]}
            dif = {k: (aca.get(k, 0), leg.get(k, 0)) for k in {*aca, *leg} if aca.get(k, 0) != leg.get(k, 0)}
            entra, sale = sum(v for k, v in leg.items() if k in CONTROL_1_KEYS), sum(v for k, v in leg.items() if k not in CONTROL_1_KEYS)
            bien = not dif and h["sobrante"] - h["faltante"] == sale - entra; iguales += bien; n_cajas += len(ids)
            if not bien: print("   cierre", g, f, len(ids), "cajas,", len(liqs), "aca", dif, h["sobrante"] - h["faltante"], sale - entra)
        ver("hoja del cierre igual a Columbia", iguales == len(grupos), f"{iguales} de {len(grupos)} cierres, {n_cajas} cajas")

        u = (await uno("SELECT id FROM users LIMIT 1")).scalar()
        b = (await uno("SELECT id, banco, numero_cuenta FROM bank_accounts WHERE company_id=:c AND account_code IS NOT NULL LIMIT 1", c=CID)).first()
        dia = (await uno("SELECT r.fecha, COALESCE(r.sucursal,'1') AS suc, array_agg(l.id) AS ids, SUM(l.efectivo_declarado)::bigint AS ef FROM route_liquidations l JOIN route_sessions r ON r.id=l.route_session_id "
                         "WHERE r.company_id=:c AND l.estado='autorizada' AND l.global_closing_id IS NULL AND l.bank_deposit_id IS NULL AND r.fecha>='2026-12-01' "
                         "GROUP BY 1,2 HAVING SUM(l.efectivo_declarado)>0 AND COUNT(*) BETWEEN 5 AND 60 ORDER BY 1 DESC LIMIT 1", c=CID)).first()
        chq = (await uno("SELECT id, monto::bigint AS m FROM checks WHERE company_id=:c AND estado='cartera' AND tipo='cheque' AND COALESCE(es_diferido,false)=false AND bank_deposit_id IS NULL LIMIT 3", c=CID)).fetchall()
        liqs, chs, total = [str(x) for x in dia.ids], [str(x.id) for x in chq], int(dia.ef) + sum(x.m for x in chq)
        print("  día", dia.fecha, "sucursal", dia.suc, len(liqs), "cajas,", len(chs), "cheques, total", total)

        async def foto():
            r = (await uno("""SELECT (SELECT saldo_actual::bigint FROM bank_accounts WHERE id=:b), (SELECT count(*) FROM route_liquidations WHERE id=ANY(:l) AND bank_deposit_id IS NULL AND global_closing_id IS NULL),
                (SELECT count(*) FROM checks WHERE id=ANY(:h) AND estado='cartera' AND bank_deposit_id IS NULL),
                (SELECT COALESCE(SUM(CASE WHEN e.tipo='debe' THEN e.monto ELSE -e.monto END),0)::bigint FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id
                  JOIN bank_accounts k ON k.account_code=a.codigo_legacy WHERE k.id=:b AND e.company_id=:c)""", b=b.id, l=liqs, h=chs, c=CID)).first()
            return tuple(int(x) for x in r)
        ref = "ENS-" + uuid.uuid4().hex[:6]
        dep = lambda: s.create_bank_deposit(db, BankDepositCreate(company_id=CID, fecha=dia.fecha, bank_account_id=str(b.id), bank_name=b.banco, account_number=b.numero_cuenta or "x", monto_efectivo=int(dia.ef), monto_cheques=0,
                                                                  referencia=ref, route_liquidation_ids=liqs, cash_session_ids=[], check_ids=chs, created_by=str(u)))
        cerrar = lambda: s.create_global_closing(db, CID, dia.fecha, dia.suc, str(u), liqs)
        f0 = await foto(); await dep(); g1 = await cerrar(); f1 = await foto()
        ver("al depositar suben banco y libro por el total", (f1[0] - f0[0], f1[3] - f0[3]) == (total, total) and f1[1:3] == (0, 0), f"{f0} {f1}")
        await s.revert_global_closing(db, CID, g1["id"], "ensayo", str(u)); f2 = await foto()
        ver("al revertir todo queda como antes: banco, cajas, cheques y libro", f2 == f0, str(f2))
        h = await s.planilla_cierre_global(db, CID, g1["id"]); ver("la hoja del cierre revertido se puede reimprimir", h["estado"] == "revertido" and len(h["cajas"]) == len(liqs) and h["efectivo"] == dia.ef, f"{h['revertido_motivo']}, {len(h['depositos'])} boleta")
        await dep(); g2 = await cerrar(); f3 = await foto(); ver("depositar de nuevo no duplica", f3 == f1 and len(g2["bank_deposit_ids"]) == 1, f"{f3} grupo {g2['grupo_numero']}")
        if chs:
            await uno("UPDATE checks SET estado='rechazado' WHERE id=:i", i=chs[0]); await db.commit()
            try: await s.revert_global_closing(db, CID, g2["id"], "x", str(u)); ver("no revierte si un cheque ya volvió del banco", False)
            except s.HTTPException as x: await db.rollback(); ver("no revierte si un cheque ya volvió del banco", x.status_code == 409 and await foto() == f3 or f3[2] != (await foto())[2], x.detail[:120])
            await uno("UPDATE checks SET estado='depositado' WHERE id=:i", i=chs[0]); await db.commit()
        await s.revert_global_closing(db, CID, g2["id"], "fin del ensayo", str(u)); ver("queda todo como al empezar", await foto() == f0)
    print("DIFERENCIAS:", mal)
asyncio.run(main())
