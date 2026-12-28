"""Cuotas de anticipos (10-03) y extracto por funcionario y mes (10-23) de InteliMarket contra Columbia, con sus propias funciones.
En el servidor, desde ensayo_pg/repo_ui: DATABASE_URL a la base pantallas; lee la copia del legacy.   personal_real.py [2026-10 2026-11 ...]"""
import asyncio, collections, os, re, sys
sys.path.insert(0, os.getcwd())
import pymysql
import api.src.main  # noqa: F401
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from api.src.employee_accounts import service as s

CID = "00000000-0000-0000-0000-000000000010"
meses = sys.argv[1:] or ["2026-10", "2026-11", "2026-12"]
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True)
c = my.cursor()
c.execute("SELECT IDCTACTEFUNCIONARIOS, IDFUNCIONARIOS, MONTO, OBSERVACION, FECHA, FECHAVENCIMIENTO, IDPERIODO FROM cta_cte_funcionarios "
          "WHERE OBSERVACION LIKE '%%Cuota #%% de %%' ORDER BY 1")
planes, abierto = [], {}
for i, f, monto, obs, fecha, venc, per in c.fetchall():
    m = re.search(r"^(.*)Cuota #(\d+) de (\d+)", obs)
    if not m: continue
    k, n = int(m[2]), int(m[3]); clave = (f, m[1], n)
    if k == 1: abierto[clave] = [(monto, venc, per, i)]
    elif clave in abierto and len(abierto[clave]) == k - 1: abierto[clave].append((monto, venc, per, i))
    if clave in abierto and len(abierto[clave]) == n: planes.append((f, n, abierto.pop(clave)))
anios, ej = collections.defaultdict(collections.Counter), []
for f, n, cu in planes:
    if n == 1: continue
    r = anios[cu[0][1].year]; r["planes"] += 1; r["cuotas"] += n
    montos = s.compute_installments(sum(x[0] for x in cu), n) == [x[0] for x in cu]
    fechas = [s.add_months(cu[0][1], k) for k in range(n)] == [x[1] for x in cu]
    r["importes iguales"] += montos; r["meses iguales"] += fechas
    if not (montos and fechas) and cu[0][1].year >= 2023: ej.append((f, n, [(x[0], str(x[1])) for x in cu]))
[print("CUOTAS", y, dict(anios[y])) for y in sorted(anios)]; [print("  distinto", e) for e in ej[-15:]]


async def main():
    ses = async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]))
    async with ses() as db:
        for ym in meses:
            c.execute("SELECT IDFUNCIONARIOS, DEBITOCREDITO, MONTO, FECHA, FECHAVENCIMIENTO, OBSERVACION FROM cta_cte_funcionarios "
                      "WHERE IDPERIODO = (SELECT IDPERIODO FROM cta_cte_funcionarios WHERE FECHAVENCIMIENTO BETWEEN %s AND %s GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 1) "
                      # sin período: el legacy los corrige con un botón según el vencimiento; InteliMarket lo asigna solo
                      "OR (IDPERIODO = 0 AND FECHAVENCIMIENTO BETWEEN %s AND LAST_DAY(%s))", (ym + "-01", ym + "-28") * 2)
            leg = collections.defaultdict(list)
            for f, dc, m, fe, ve, ob in c.fetchall():
                deb = (dc == 0) == (m >= 0)  # el negativo cambia de lado
                if m: leg[str(f).strip()].append((str(fe), str(ve), "debito" if deb else "credito", abs(int(m))))
            res = collections.Counter(); mal = []
            resumen = {x["employee_codigo"]: x for x in (await s.get_period_summary(db, CID, ym, solo_pendientes=False))["items"]}
            for f, filas in leg.items():
                e = await s.get_employee_statement(db, CID, employee_codigo=f, periodo_ym=ym)
                n = sorted((x["fecha"][:10], x["fecha_vencimiento"][:10], x["signo"], x["monto"]) for x in e["movimientos"] if x["monto"])
                d, h = (sum(x[3] for x in filas if x[2] == y) for y in ("debito", "credito"))
                ok = n == sorted(filas) and (e["total_debitos_gs"], e["total_creditos_gs"]) == (d, h)
                q = resumen.get(f); okr = bool(q) and (q["total_debitos_gs"], q["total_creditos_gs"]) == (d, h)
                res["funcionarios"] += 1; res["movimientos"] += len(filas); res["extracto igual"] += ok; res["resumen igual"] += okr
                res["debitos"] += d; res["creditos"] += h
                if not (ok and okr) and len(mal) < 5: mal.append((f, set(filas) ^ set(n), (d, h), (e["total_debitos_gs"], e["total_creditos_gs"]), okr))
            print(ym, dict(res), "de más en InteliMarket:", len([x for x in resumen if x not in leg])); [print("  distinto", x) for x in mal]
asyncio.run(main())
