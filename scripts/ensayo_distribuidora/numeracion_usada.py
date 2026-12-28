"""03-25: resumen de numeración usada de un mes contra Columbia.  En el servidor, desde repo_ui: PYTHONPATH=. python numeracion_usada.py 2026-11
Facturas: tramos corridos por día de fac_ventas con los GRAV/EXENTAS de item_ventas. Notas: por día, cantidad y monto."""
import asyncio, calendar, collections, datetime as dt, os, sys
import pymysql
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from api.src.reports.service import get_fiscal_rg90_ventas

a, m = map(int, sys.argv[1].split("-")); d1, d2 = dt.date(a, m, 1), dt.date(a, m, calendar.monthrange(a, m)[1])
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()


def tramos(filas):
    out = []
    for f, n, *v in sorted(filas):
        if out and out[-1][0] == f and n - out[-1][2] in (0, 1): u = out[-1]; u[2] = n; u[3] += 1; u[4:] = [x + y for x, y in zip(u[4:], v)]
        else: out.append([f, n, n, 1, *v])
    return out


async def main():
    e = create_async_engine(os.environ.get("BASE", "postgresql+asyncpg://intelimarket@127.0.0.1:5455/pantallas"))
    async with AsyncSession(e) as db:
        r = await get_fiscal_rg90_ventas(db, "00000000-0000-0000-0000-000000000010", d1, d2)
    fac = [x for x in r["rangos"] if x["tipo"] == "Factura"]; nc = [x for x in r["rangos"] if x["tipo"] != "Factura"]
    c.execute("SELECT f.FECHA, f.NUMFAC, SUM(i.EXENTAS), SUM(i.GRAV5), SUM(i.GRAV10) FROM fac_ventas f JOIN item_ventas i ON i.IDVENTAS=f.IDFACVENTAS "
              "WHERE f.FECHA BETWEEN %s AND %s GROUP BY f.IDFACVENTAS", (d1, d2))
    leg = tramos([(f.strftime("%d/%m/%Y"), int(n) % 10**7, float(x or 0), float(g5 or 0), float(g10 or 0)) for f, n, x, g5, g10 in c.fetchall()])
    ac = {(x["fecha"], int(x["desde"][-7:]), int(x["hasta"][-7:]), x["cantidad"]): x for x in fac}
    ig = [l for l in leg if tuple(l[:4]) in ac]
    print("tramos de facturas: aca", len(fac), "columbia", len(leg), "iguales", len(ig), "| facturas", sum(x["cantidad"] for x in fac), sum(l[3] for l in leg))
    for l in leg:
        if tuple(l[:4]) not in ac: print("  solo columbia", l[:4])
    for k in sorted(set(ac) - {tuple(l[:4]) for l in leg}): print("  solo aca", k)
    for i, k in enumerate(("exenta", "gravada_5", "gravada_10")):
        malos = [(l[:4], round(l[4 + i]), ac[tuple(l[:4])][k]) for l in ig if abs(l[4 + i] - ac[tuple(l[:4])][k]) > l[3] * 3]
        print(k, "aca", sum(x[k] for x in fac), "columbia", round(sum(l[4 + i] for l in leg), 2), "tramos con mas de 3 Gs por factura", len(malos), malos[:3])
    c.execute("SELECT FECHA, COUNT(*), SUM(MONTO) FROM notacredito WHERE FECHA BETWEEN %s AND %s GROUP BY 1", (d1, d2))
    ln = {f.strftime("%d/%m/%Y"): (n, round(float(x))) for f, n, x in c.fetchall()}; an = collections.defaultdict(lambda: [0, 0])
    for x in nc: an[x["fecha"]][0] += x["cantidad"]; an[x["fecha"]][1] -= x["total"]
    print("notas por dia: iguales", sum(tuple(an[k]) == v for k, v in ln.items()), "de", len(ln), "|", [(k, tuple(an[k]), v) for k, v in ln.items() if tuple(an[k]) != v][:4])
    print("saltos de numeracion", sum(x["salto"] > 0 for x in fac), "numeros faltantes", sum(x["salto"] for x in fac))
asyncio.run(main())
