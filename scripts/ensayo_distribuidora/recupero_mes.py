"""08-20: los comprobantes de fin de mes (retorno e incentivo) hechos por nuestro cierre de rendicion contra los de contabilidad en Columbia, en una base
desechable: se sacan los copiados de ago a nov, se cierra cada proveedor y ciclo, y el saldo de cada cuenta a recuperar tiene que dar igual.   recupero_mes.sh"""
import asyncio, collections, os, subprocess, sys
from decimal import Decimal
import pymysql
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
os.environ.update(JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", SUELDOK_API_KEY="")
import api.src.main  # noqa: F401 — todos los modelos registrados
from api.src.actividades import rendicion as R
CID = "00000000-0000-0000-0000-000000000010"; CICLOS = ("202608", "202609", "202610", "202611")
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True, cursorclass=pymysql.cursors.DictCursor); c = my.cursor(); mal = 0


def leg(sql, *a): c.execute(sql, a); return c.fetchall()
def igual(que, a, b):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:900]} Columbia {str(b)[:900]}", flush=True)


def conector(*args, **env):
    p = subprocess.run([sys.executable, "../sync_desde_copia.py", "--base=" + os.environ["DATABASE_URL"].rsplit("/", 1)[1], *args], capture_output=True, text=True, env=dict(os.environ, **env))
    print("      ", [x[:150] for x in (p.stdout + p.stderr).splitlines() if "actividad" in x or "contab" in x or "rror" in x][-3:], flush=True)


async def main():
    conector("--once=actividades", SYNC_ACTIVIDADES_CICLO_MIN="202608"); conector("--once=descuentos", "--desde-id=%d" % (leg("SELECT MIN(ID) i FROM item_ventas WHERE IDVENTAS >= (SELECT MIN(IDFACVENTAS) FROM fac_ventas WHERE FECHA >= '2026-08-01')")[0]["i"] - 1))
    conector("--once=contab_ventana", CONTAB_DESDE="2024-01-01")
    # el comprobante de fin de mes es el grupo que tiene el retorno de PARESA
    grupos = {x["GROUPO"]: f"{x['FECHA']:%Y%m}" for x in leg("SELECT GROUPO, FECHA FROM assiento WHERE IDCODICUENT=1151 AND DH=0 AND CONCEPTO LIKE 'Retorno%%' AND FECHA BETWEEN '2026-08-01' AND '2026-11-30 23:59:59'")}
    lin = leg("SELECT GROUPO, IDCODICUENT, DH, MONTO, CONCEPTO FROM assiento WHERE GROUPO IN (%s) AND IDCODICUENT<>0" % ",".join(map(str, grupos)))
    otras = {x["IDCODICUENT"] for x in lin} - {1151, 11512, 11517, 11519, 3131, 31312, 31315, 31320}; igual("comprobantes de fin de mes; otras cuentas en ellos", (len(grupos), otras), (4, set()))
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID) | p); usr = str((await q("SELECT id FROM users ORDER BY id LIMIT 1")).scalar())
        for t in ("supplier_kpi_periods", "supplier_kpi_indicators"):   # objetivos cargados en produccion, por la consulta de solo lectura
            r = subprocess.run(["./im", f"SELECT jsonb_agg(t)::text FROM {t} t"], capture_output=True, text=True, cwd=os.path.expanduser("~/casa-gonzalito/auditoria_dic")).stdout
            await db.execute(text(f"TRUNCATE {t} CASCADE")); await db.execute(text(f"INSERT INTO {t} SELECT * FROM json_populate_recordset(NULL::{t}, CAST(:j AS json))"), {"j": next(x for x in r.splitlines() if x.startswith("["))})
        await db.commit()
        CTAS = ["1151", "11512", "11517", "11519", "3131", "31312", "31315", "31320"]
        saldo = lambda: q("""SELECT to_char(m, 'YYYYMM'), a.codigo_legacy, COALESCE(SUM(CASE WHEN e.tipo='debe' THEN e.monto ELSE -e.monto END),0)::bigint FROM generate_series(date '2026-08-01', date '2026-11-01', interval '1 month') m
            JOIN general_ledger_entries e ON e.fecha < m + interval '1 month' AND e.origen_legacy IS DISTINCT FROM 'assientohist' JOIN general_ledger_accounts a ON a.id=e.account_id WHERE a.codigo_legacy = ANY(:q) GROUP BY 1,2""", q=CTAS)
        antes = {(m, k): v for m, k, v in await saldo()}
        n = (await q("DELETE FROM general_ledger_entries WHERE grupo_comprobante = ANY(:g) AND fecha BETWEEN '2026-08-01' AND '2026-11-30'", g=list(grupos))).rowcount; await db.commit(); print("       lineas de contabilidad sacadas", n)
        sin = {(m, k): v for m, k, v in await saldo()}; print("       saldo 1151 a nov sin ellas", sin[("202611", "1151")], "con ellas", antes[("202611", "1151")])
        cerradas = 0; calc = {}; real = {}
        for g, ciclo in sorted(grupos.items(), key=lambda x: x[1]):
            deb = [x for x in lin if x["GROUPO"] == g and x["DH"] == 0]; inc = next(x for x in deb if x["CONCEPTO"].lower().startswith("incentivo")); real[ciclo] = int(inc["MONTO"])
            montos = {str(x["IDCODICUENT"]): Decimal(x["MONTO"]) for x in deb if x is not inc}
            provs = (await q("SELECT DISTINCT supplier_id, cuenta_contable FROM actividades WHERE company_id=:c AND ciclo=:k AND cuenta_contable = ANY(:q)", k=ciclo, q=list(montos))).fetchall()
            # una actividad de otro proveedor puede llevar la misma cuenta: el comprobante es del que mas desconto en ella
            prev = {str(x): await R.obtener_previa_rendicion(db, CID, str(x), ciclo) for x in {p[0] for p in provs}}
            dueno = {k: max((s for s, v in prev.items() if v["puede_cerrar"]), key=lambda s: sum(x["descontado"] for x in prev[s]["cuentas"] if x["cuenta"] == k)) for k in montos}
            for s in set(dueno.values()):
                pv = prev[s]; paresa = dueno["1151"] == s
                if paresa: calc[ciclo] = pv["incentivo"] and pv["incentivo"]["monto"]; igual(f"{ciclo} {pv['supplier_nombre']}: el incentivo va a la cuenta", pv["cuenta_notas"], "1151")
                await R.cerrar_rendicion(db, CID, s, ciclo, usr, {x["cuenta"]: montos.pop(x["cuenta"]) if dueno.get(x["cuenta"]) == s else Decimal(0) for x in pv["cuentas"]}, None, Decimal(inc["MONTO"]) if paresa else None); await db.commit(); cerradas += 1
            if montos: print("       sin rendir en InteliMarket", ciclo, montos)
        print("       rendiciones cerradas", cerradas)
        desp = {(m, k): v for m, k, v in await saldo()}
        for k in CTAS: igual(f"saldo de {k} al cierre de ago, sep, oct, nov", [desp.get((m, k), 0) for m in CICLOS], [antes.get((m, k), 0) for m in CICLOS])
        vivo = {x["IDCODICUENT"]: int(round(x["s"])) for x in leg("SELECT IDCODICUENT, SUM(IF(DH=0,MONTO,-MONTO)) s FROM assiento WHERE IDCODICUENT IN (1151,11512,11517,11519) AND FECHA<'2026-12-01' GROUP BY 1")}
        igual("saldo a nov contra assiento", {int(k): desp[("202611", k)] for k in CTAS[:4]}, vivo)
        print("       incentivo propuesto por nuestros objetivos", calc, "| contabilidad", real)
        pend = await R.pendiente_por_rendicion(db, CID); s = await R.saldos_de_cuentas(db, CID, CTAS[:4])
        print("       pendiente por rendicion", [(r[0], r[1], int(r[2]), pend.get(str(r[3]), 0)) for r in (await q("SELECT r.ciclo, left(s.razon_social,20), r.monto, r.id FROM actividad_rendiciones r JOIN suppliers s ON s.id=r.supplier_id ORDER BY 1,3 DESC"))], "| saldos de hoy", s)
    print("CON DIFERENCIAS" if mal else "COMPLETO")


asyncio.run(main())
