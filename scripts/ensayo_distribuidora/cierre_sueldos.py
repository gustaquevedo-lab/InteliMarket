"""10-08/11/12/13/21: reabre un mes de sueldos ya cerrado en una base desechable, arma las novedades para SueldOK, lo cierra y compara con el legacy
los saldos por funcionario, los arrastres y el asiento. Sueldo, bonificacion e IPS salen del legacy (los calcula SueldOK).   cierre_sueldos.sh [2026-11]"""
import asyncio, collections, os, sys
import pymysql
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from api.src.employee_accounts.service import add_months, date_to_ym
from api.src.sueldok import service as sk
CID, YM = "00000000-0000-0000-0000-000000000010", sys.argv[1]
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True, cursorclass=pymysql.cursors.DictCursor); c = my.cursor()
mal = 0


def igual(que, a, b):
    global mal
    dif = {k: (a.get(k), b.get(k)) for k in set(a) | set(b) if (a.get(k) or 0) != (b.get(k) or 0)}
    mal += bool(dif); n = len(set(a) | set(b)); print("OK   " if not dif else "DIFER", que, f"{n - len(dif)} de {n}, InteliMarket {sum(a.values())}, legacy {sum(b.values())}", list(dif.items())[:6] or "")


async def main():
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]))() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID, ym=YM) | p)
        per = (await q("SELECT legacy_periodo_id, fecha_fin, id FROM payroll_periods WHERE company_id=:c AND periodo_ym=:ym")).first(); sig = date_to_ym(add_months(per[1].replace(day=1), 1))
        c.execute("SELECT TRIM(LEADING '0' FROM IDFUNCIONARIOS) f, IDCONCEPTOS k, SUM(MONTO) m FROM cta_cte_funcionarios WHERE IDPERIODO=%s GROUP BY 1,2", (per[0],)); L = {(r["f"], r["k"]): int(r["m"]) for r in c}
        c.execute("SELECT TRIM(LEADING '0' FROM IDFUNCIONARIOS) f, SUM(MONTO) m FROM cta_cte_funcionarios WHERE IDPERIODO=%s AND OBSERVACION LIKE 'Saldo Negativo%%' GROUP BY 1", (per[0] + 1,)); arr = {r["f"]: int(r["m"]) for r in c}
        c.execute("SELECT IDCODICUENT k, DH, SUM(MONTO) m FROM assiento WHERE FECHADOC=%s AND GROUPO IN (SELECT GROUPO FROM assiento WHERE CONCEPTO=%s) AND MONTO>0 GROUP BY 1,2", (per[1], f"Reserva de Assiento Para Cierre de Sueldo #{per[0]}")); asi = {(str(r["k"]), "haber" if r["DH"] else "debe"): int(r["m"]) for r in c}
        c.execute("SELECT IDCODICUENT k, DH, MONTO m FROM assiento WHERE FECHA=%s AND CONCEPTO LIKE 'Provision%%guinaldo%%' AND MONTO>0", (per[1],)); prov = {(str(r["k"]), "haber" if r["DH"] else "debe"): int(r["m"]) for r in c}
        # el mes como estaba antes de cerrarlo
        await q("DELETE FROM employee_account_movements WHERE company_id=:c AND ((periodo_ym=:ym AND tipo IN ('sueldo','bonificacion','ips','saldo_cobrar')) OR (periodo_ym=:s AND concepto LIKE 'Saldo Negativo%'))", s=sig)
        await q("UPDATE employee_account_movements SET cerrado=false WHERE company_id=:c AND periodo_ym=:ym"); await q("UPDATE payroll_periods SET estado='abierto' WHERE company_id=:c AND periodo_ym>=:ym")
        # el legacy puede no grabar el renglon de sueldo de alguien que si esta en su asiento (5007, nov-26)
        sin = [e for e, k in L if k == 8 and (e, 5) not in L]; falta = asi.get(("4222", "debe"), 0) + asi.get(("4227", "debe"), 0) - sum(m for (_, k), m in L.items() if k in (5, 6))
        if len(sin) == 1 and falta > 0: L[(sin[0], 5)] = falta; print("AVISO", f"el legacy no grabo el sueldo de {sin[0]}: {falta}, tomado de su asiento")
        nov = {n["employee_codigo"]: n for n in (await sk.send_period_novedades(db, CID, YM, dry_run=True))["payload"]["novedades"]}
        debe = lambda n: sum(n[k] for k in ("anticipos_gs", "cuotas_gs", "consumos_gs", "terceros_gs", "saldo_negativo_anterior_gs"))
        for q_, f, k in (("anticipos", debe, 1), ("faltantes", lambda n: n["faltantes_gs"], 2), ("sobrantes", lambda n: n["sobrantes_gs"], 3)): igual(f"novedades: {q_} por funcionario", {e: f(n) for e, n in nov.items() if f(n)}, {e: m for (e, x), m in L.items() if x == k})
        gente = {e for e, _ in L}; saldo = {e: L.get((e, 5), 0) + L.get((e, 6), 0) - L.get((e, 8), 0) - (debe(nov[e]) + nov[e]["faltantes_gs"] - nov[e]["sobrantes_gs"] if e in nov else 0) for e in gente}
        igual("saldo a cobrar por funcionario", saldo, {e: m for (e, x), m in L.items() if x == 9})
        # SueldOK simulado: calcula con el sueldo, la bonificacion y el IPS del legacy y descuenta lo que InteliMarket le manda
        recibido, ced = {}, {n["employee_codigo"]: n["cedula"] for n in nov.values()}
        async def simulado(metodo, ruta, json=None, params=None):
            if json: recibido.update({d["ci"]: d["amount"] for d in json["debts"]}); return {"inserted": len(json["debts"]), "updated": 0, "unmatchedCi": []}
            items = []
            for e in sorted(gente):
                su, bo, ip, afavor = L.get((e, 5), 0), L.get((e, 6), 0), L.get((e, 8), 0), max(0, -nov[e]["descuento_gs"]) if e in nov else 0
                de = recibido.get(ced.get(e), 0); items.append(dict(ci=ced.get(e, "x" + e), nombre=e, totalGross=su + bo + afavor, bonus=bo + afavor, ipsWorker=ip, ipsEmployer=round(ip / 9 * 16.5), commercialDeduction=de, totalNet=su + bo + afavor - ip - de))
            items[0]["ipsEmployer"] += asi[("4224", "debe")] - sum(i["ipsEmployer"] for i in items)  # el patronal por persona no esta en el legacy: solo se compara el total
            return {"approvedPayroll": dict(periodo=YM, status="approved", type="monthly", items=items)}
        sk._llamar_sueldok = simulado
        e1 = await sk.send_period_novedades(db, CID, YM); igual("envio a SueldOK (simulado): total neto a descontar", {"t": e1["total_descuento_gs"] - sum(a["monto"] for a in e1["a_favor"])}, {"t": sum(m * (-1 if k == 3 else 1) for (_, k), m in L.items() if k in (1, 2, 3))}); print("      ", e1["status"], "a favor", e1["a_favor"])
        igual("movimientos marcados enviados", {"n": (await q("SELECT count(*) FROM employee_account_movements WHERE company_id=:c AND periodo_ym=:ym AND NOT anulado AND NOT sueldok_synced")).scalar()}, {"n": 0})
        pl = await sk.traer_planilla(db, CID, YM); igual("planilla sin diferencias", {d["nombre"]: 1 for d in pl["diferencias"]}, {})
        neg = {e: -m for e, m in saldo.items() if m < 0 and (e, 5) in L or m < 0 and e in arr}
        cierre = pl["cierre"]; igual("arrastres propuestos por la planilla", {x["employee_codigo"]: x["monto"] for x in cierre["saldos_negativos_detalle"]}, neg)
        await db.commit(); r = await sk.receive_period_closing(db, CID, YM, cierre); await db.commit()
        igual("arrastre al mes siguiente", {x[0]: int(x[1]) for x in await q("SELECT employee_codigo, monto FROM employee_account_movements WHERE company_id=:c AND periodo_ym=:s AND tipo='saldo_negativo_anterior' AND NOT cerrado", s=sig)}, arr)
        en_libro = {(x[0], x[1]): int(x[2]) for x in await q("SELECT a.codigo_legacy, e.tipo, sum(e.monto) FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.doc_tipo='cierre_sueldos' AND e.doc_id=:d GROUP BY 1,2", d=str(per[2]))}
        nuestra = {k: en_libro.pop(k, 0) for k in prov}
        igual("asiento por cuenta en el libro unico", en_libro, asi); igual("provision de aguinaldo (redondeada hacia arriba, hasta 1 Gs. mas)", {k: 1 for k in prov}, {k: 1 for k in prov if 0 <= nuestra[k] - prov[k] <= 1}); print("      ", nuestra, prov)
        igual("movimientos sin cerrar", {"n": (await q("SELECT count(*) FROM employee_account_movements WHERE company_id=:c AND periodo_ym=:ym AND NOT cerrado")).scalar()}, {"n": 0})
        for que, f in (("no se cierra dos veces", sk.receive_period_closing(db, CID, YM, cierre)), ("no se reenvia un mes cerrado", sk.send_period_novedades(db, CID, YM)), ("no se cierra antes de fin de mes", sk.receive_period_closing(db, CID, "2027-12", cierre))):
            try: await f; igual(que, {"pasó": 1}, {})
            except ValueError as e: print("OK   ", que, "|", e); await db.rollback()
    print("CON DIFERENCIAS" if mal else "COMPLETO")
asyncio.run(main())
