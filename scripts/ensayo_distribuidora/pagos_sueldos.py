"""10-14, 10-21: paga en una base desechable, con SueldOK simulado, los sueldos de noviembre, el aguinaldo 2026 y las 7 liquidaciones de sep a dic,
y compara cada asiento con el del legacy. Tambien anticipo, anulacion, SueldOK caido y repeticiones.   pagos_sueldos.sh"""
import asyncio, collections, os, sys
from datetime import date
import pymysql
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from api.src.employee_accounts import service as cta
from api.src.employee_accounts.schemas import MovementCreate
from api.src.sueldok import pagos, service as sk
CID = "00000000-0000-0000-0000-000000000010"
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True, cursorclass=pymysql.cursors.DictCursor); c = my.cursor()
mal = 0


def igual(que, a, b):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {a} legacy/esperado {b}")


def leg(grupo):
    c.execute("SELECT IDCODICUENT k, SUM(IF(DH=0,MONTO,-MONTO)) m FROM assiento WHERE GROUPO=%s AND IDCODICUENT>0 GROUP BY 1", (grupo,)); return {str(r["k"]): int(r["m"]) for r in c}


async def main():
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]))() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID) | p)
        banco = {r[0]: str(r[1]) for r in await q("SELECT account_code, id FROM bank_accounts WHERE company_id=:c")}
        saldo_banco = lambda k: q("SELECT saldo_actual FROM bank_accounts WHERE id=:b", b=banco[k])
        ov, evs, avisos, caido = {"liquidations": []}, [], [], [False]

        async def simulado(metodo, ruta, json=None, params=None):
            if caido[0]: raise sk.SueldokNoResponde("SueldOK no responde (prueba)")
            if ruta.endswith("confirm"): avisos.append((json["entityType"], json["entityId"], json["paymentMethod"])); return {"success": True}
            return {"events": evs} if "pending" in ruta else ov
        sk._llamar_sueldok = simulado

        async def asiento(tipo, clave):
            return {r[0]: int(r[1]) for r in await q("""SELECT a.codigo_legacy, sum(CASE WHEN e.tipo='debe' THEN e.monto ELSE -e.monto END) FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id
                WHERE e.company_id=:c AND e.doc_id IN (SELECT id FROM payroll_payment_orders WHERE tipo=:t AND clave=:k) GROUP BY 1 HAVING sum(CASE WHEN e.tipo='debe' THEN e.monto ELSE -e.monto END)<>0""", t=tipo, k=clave)}

        async def ordenes(tipo, clave): return [o for o in (await pagos.listar(db, CID))["ordenes"] if (o["tipo"], o["clave"]) == (tipo, clave) and o["estado"] != "anulada"]

        async def pagar_todo(tipo, clave, f, cuentas=None):
            await pagos.preparar(db, CID, tipo, clave); await db.commit(); r = None
            for o in await ordenes(tipo, clave):
                await pagos.pagar(db, CID, o["id"], banco[(cuentas or {}).get(o["medio"], "11117")], f, "REC"); await db.commit(); r = await pagos.avisar(db, CID, o["id"]); await db.commit()
            return r

        async def falla(que, f, parte):
            try: await f; igual(que, "pasó", "rechazado")
            except ValueError as e: igual(que, parte in str(e), True); print("       |", e)
            await db.rollback()

        por_medio = {"transferencia": "11115", "efectivo": "11117"}
        # el libro como estaba antes de pagar el aguinaldo
        prov = -(await q("SELECT sum(CASE WHEN e.tipo='debe' THEN e.monto ELSE -e.monto END) FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.company_id=:c AND a.codigo_legacy='2147' AND COALESCE(e.fecha_doc,e.fecha)<'2026-12-22'")).scalar()
        await q("UPDATE accounting_periods SET estado='abierto' WHERE company_id=:c")
        await q("DELETE FROM general_ledger_entries e USING general_ledger_accounts a WHERE a.id=e.account_id AND e.company_id=:c AND a.codigo_legacy='2147' AND COALESCE(e.fecha_doc,e.fecha)>='2026-12-22'"); await db.commit()

        # sueldos de noviembre: con tarjeta y sin tarjeta
        s = leg(495633); it = lambda ci, m, card, k: {"nombre": f"P{ci}", "ci": ci, k: m, "bank": "CONTINENTAL" if card else "", "bankAccount": "1" if card else "", "accountNumber": "1" if card else "", "paymentMethod": "transferencia" if card else "efectivo"}
        ov["approvedPayroll"] = dict(id="run1", periodo="2026-11", status="approved", type="monthly", items=[it("1", -s["11115"] - 5000000, True, "totalNet"), it("2", 5000000, True, "totalNet"), it("3", -s["11117"], False, "totalNet"), it("4", -900, False, "totalNet")])
        await falla("sin cierre no hay pago de sueldos", pagos.preparar(db, CID, "sueldos", "2026-11"), "Primero hay que cerrar")
        await q("UPDATE payroll_periods SET sueldok_response=CAST(:r AS jsonb) WHERE company_id=:c AND periodo_ym='2026-11'", r='{"sueldos_a_pagar": %d, "ips_total": 77555699}' % s["2142"]); await db.commit()
        l = await pagos.listar(db, CID); igual("noviembre aparece para pagar", [p["monto"] for p in l["por_pagar"]], [s["2142"]]); print("       IPS", l["ips"])
        antes = (await saldo_banco("11115")).scalar(); await pagos.preparar(db, CID, "sueldos", "2026-11"); await db.commit(); (a, b) = await ordenes("sueldos", "2026-11")
        await falla("no se prepara dos veces", pagos.preparar(db, CID, "sueldos", "2026-11"), "Ya tiene")
        await falla("sin banco no se paga", pagos.pagar(db, CID, a["id"], None, date(2026, 12, 2), ""), "cuenta bancaria")
        await falla("fecha futura no se paga", pagos.pagar(db, CID, a["id"], banco["11115"], date(2027, 6, 1), ""), "futura")
        await pagos.pagar(db, CID, a["id"], banco[por_medio[a["medio"]]], date(2026, 12, 2), "T1"); await db.commit(); r = await pagos.avisar(db, CID, a["id"]); await db.commit()
        igual("a medio pagar no se avisa a SueldOK", (r["sueldok_estado"], avisos), ("sin_avisar", []))
        caido[0] = True; await pagos.pagar(db, CID, b["id"], banco[por_medio[b["medio"]]], date(2026, 12, 2), "T2"); await db.commit(); r = await pagos.avisar(db, CID, b["id"]); await db.commit()
        igual("SueldOK caido: el pago queda y el aviso pendiente", (r["sueldok_estado"], {o["estado"] for o in await ordenes("sueldos", "2026-11")}), ("error", {"pagada"}))
        caido[0] = False; await pagos.avisar(db, CID, b["id"]); await db.commit(); igual("aviso reintentado", ([x[:2] for x in avisos], {o["sueldok_estado"] for o in await ordenes("sueldos", "2026-11")}), ([("payroll", "run1")], {"avisado"}))
        await falla("no se paga dos veces", pagos.pagar(db, CID, a["id"], banco["11115"], date(2026, 12, 2), ""), "pagada")
        igual("asiento de sueldos nov", await asiento("sueldos", "2026-11"), s); igual("saldo del banco", int(antes - (await saldo_banco("11115")).scalar()), -s["11115"])
        mal_plan = ov["approvedPayroll"]["items"][0]; mal_plan["totalNet"] += 7
        for o in (a, b): await pagos.anular(db, CID, o["id"], "prueba", None)
        await db.commit(); igual("anulados: banco y libro como antes", (int((await saldo_banco("11115")).scalar() - antes), (await q("SELECT sum(CASE WHEN tipo='debe' THEN monto ELSE -monto END) FROM general_ledger_entries WHERE doc_id=:d", d=a["id"])).scalar()), (0, 0))
        await falla("planilla cambiada despues del cierre", pagos.preparar(db, CID, "sueldos", "2026-11"), "cambió después"); mal_plan["totalNet"] -= 7
        await pagar_todo("sueldos", "2026-11", date(2026, 12, 2), por_medio)

        # aguinaldo: el libro migrado provisiona, el pago ajusta
        g = leg(497484); ov["approvedAguinaldo"] = dict(id="ag", year=2026, status="approved", totalAguinaldo=-g["11115"] - g["11117"], items=[it("1", -g["11115"], True, "aguinaldoAmount"), it("3", -g["11117"], False, "aguinaldoAmount")])
        await pagar_todo("aguinaldo", "2026", date(2026, 12, 22), por_medio); x = await asiento("aguinaldo", "2026"); igual("aguinaldo: salida de cada banco", {k: x[k] for k in ("11115", "11117")}, {k: g[k] for k in ("11115", "11117")})
        aj = {r[0]: int(r[1]) for r in await q("SELECT a.codigo_legacy, e.monto FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.doc_tipo='ajuste_aguinaldo'")}
        igual("aguinaldo: ajuste = pagado - provisionado", aj.get("42221"), x["2147"] - int(prov)); print("       provisionado", int(prov), "| el legacy tomó", g["2147"], "y ajustó", g["42221"], "| nosotros", aj)

        # liquidaciones
        for grupo in (487038, 487039, 487046, 490006, 492124, 495154, 495529):
            L = leg(grupo); c.execute("SELECT FECHA f, CONCEPTO x FROM assiento WHERE GROUPO=%s AND IDCODICUENT IN (11117,4222) ORDER BY IDCODICUENT LIMIT 1", (grupo,)); r = c.fetchone(); cod = str(grupo); ci = f"99{grupo}"
            await q("INSERT INTO employees (company_id, codigo, nombre, cedula, activo) VALUES (:c, :k, :k, :i, false)", k=cod, i=ci)
            await cta.create_movement(db, CID, MovementCreate(employee_codigo=cod, employee_nombre=cod, cedula=ci, tipo="anticipo", monto=-L["1131"], fecha=date(2026, 12, 20), concepto="deuda", cuotas=2), skip_venc_check=True); await db.commit()
            liq = dict(id=f"liq{grupo}", nombre=cod, ci=ci, montoNeto=-L["11117"], proporcionalSalario=L["4222"], vacaciones=L["4229"], preaviso=L.get("4226", 0), aguinaldo=L["2147"], proporcionalIps=-L["2141"], descuentoComercial=-L["1131"]); ov["liquidations"].append(liq)
            if grupo == 487038:
                liq["descuentoComercial"] -= 10; await falla("liquidacion que no cierra", pagos.preparar(db, CID, "liquidacion", liq["id"]), "sin concepto")
                liq["montoNeto"] += 10; await falla("liquidacion que no descuenta toda la deuda", pagos.preparar(db, CID, "liquidacion", liq["id"]), "cuenta del personal"); liq["descuentoComercial"] += 10; liq["montoNeto"] -= 10
            await pagar_todo("liquidacion", liq["id"], r["f"]); igual(f"liquidacion {grupo}", await asiento("liquidacion", liq["id"]), L)
            igual("   cuenta del funcionario en cero", (await q("SELECT count(*) FROM employee_account_movements WHERE employee_codigo=:k AND NOT cerrado", k=cod)).scalar(), 0)
        (o,) = await ordenes("liquidacion", "liq495529"); await pagos.anular(db, CID, o["id"], "prueba", None); await db.commit()
        igual("liquidacion anulada: la deuda vuelve", (await q("SELECT sum(monto) FROM employee_account_movements WHERE employee_codigo='495529' AND NOT cerrado")).scalar(), 2887179)

        # prestamo aprobado en SueldOK
        nov0 = await sk.send_period_novedades(db, CID, "2026-12", dry_run=True)
        evs.append(dict(entityType="loan", entityId="pre1", amount=1000000, notes="Préstamo en cuotas (3 cuotas): familia", employee=dict(ci="99495154", name="x", bankName="No registrado", accountNumber="No registrada")))
        await pagar_todo("anticipo", "pre1", date(2026, 12, 24)); igual("prestamo: asiento", await asiento("anticipo", "pre1"), {"1131": 1000000, "11117": -1000000})
        igual("prestamo: cuotas", [int(r[0]) for r in await q("SELECT monto FROM employee_account_movements WHERE referencia='SUELDOK-pre1' ORDER BY cuota_numero")], cta.compute_installments(1000000, 3))
        nov1 = await sk.send_period_novedades(db, CID, "2026-12", dry_run=True); igual("SueldOK lo descuenta solo: no se le manda como deuda", nov1["total_descuento_gs"], nov0["total_descuento_gs"])
        pend = "SELECT sum(CASE WHEN signo='debito' THEN monto ELSE -monto END) FROM employee_account_movements WHERE company_id=:c AND employee_codigo='495154' AND NOT cerrado AND anulado=false AND contramovimiento_id IS NULL"
        (o,) = await ordenes("anticipo", "pre1"); await pagos.anular(db, CID, o["id"], "prueba", None); await db.commit(); igual("prestamo anulado: no debe nada", (await q(pend)).scalar(), None)
        n, x = await pagos.excel(db, CID, o["id"]); igual("lista en Excel", x[:2], b"PK"); igual("avisos a SueldOK por tipo", dict(collections.Counter(t for t, *_ in avisos)), {"payroll": 2, "liquidation": 7, "loan": 1})
        igual("asientos pendientes por pagos", (await q("SELECT count(*) FROM accounting_pending WHERE doc_tipo LIKE '%pago_personal%'")).scalar(), 0)
    print("CON DIFERENCIAS" if mal else "COMPLETO")
asyncio.run(main())
