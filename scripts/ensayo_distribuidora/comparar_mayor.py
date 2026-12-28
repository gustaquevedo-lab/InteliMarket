"""09-18: mayor por cuenta de un mes (la función de InteliMarket) contra assiento del legacy, línea por línea y con saldo. Solo lectura.

Uso, desde ensayo_pg/repo_ui:  python ../comparar_mayor.py BASE 202611
"""
import asyncio
import collections
import datetime
import logging
import os
import sys

import pymysql

logging.disable(logging.INFO)
os.environ.update(JWT_SECRET_KEY="x" * 40, APP_SECRET_KEY="y" * 40, APP_ENV="development")
sys.path.insert(0, ".")
import api.src.main  # noqa: E402,F401
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine  # noqa: E402

from api.src.integrated_finance import service  # noqa: E402

C = "00000000-0000-0000-0000-000000000010"
base, ym = sys.argv[1:3]
a = datetime.date(int(ym[:4]), int(ym[4:]), 1)
b = (a + datetime.timedelta(days=32)).replace(day=1)
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"),
                     database="columbia", charset="utf8", ssl_disabled=True).cursor()


async def main():
    motor = create_async_engine(f"postgresql+asyncpg://intelimarket@127.0.0.1:5455/{base}")
    my.execute("SELECT IDCODICUENT, SUM(IF(FECHADOC<%s,IF(DH=0,MONTO,-MONTO),0)), SUM(FECHADOC<%s) FROM assiento WHERE IDCODICUENT<>0 GROUP BY 1", (a, a))
    previo = {str(r[0]): (float(r[1] or 0), int(r[2] or 0)) for r in my.fetchall()}
    my.execute("SELECT IDCODICUENT, FECHADOC, GROUPO, NUMERDOC, DH, MONTO FROM assiento WHERE FECHADOC>=%s AND FECHADOC<%s AND IDCODICUENT<>0", (a, b))
    leg = collections.defaultdict(list)
    for cta, f, g, n, dh, m in my.fetchall():
        leg[str(cta)].append((str(f), g, (n or "").strip(), int(bool(dh)), float(m or 0)))
    lineas = iguales = ctas_ok = 0
    malas = []
    async with AsyncSession(motor) as db:
        for cta, filas in sorted(leg.items()):
            r = await service.get_ledger_by_account(db, C, cta, a, b - datetime.timedelta(days=1))
            im = sorted((m["fecha"], m["grupo_comprobante"], (m["numero_documento"] or "").strip(), 0 if m["debe"] else 1, m["debe"] or m["haber"]) for m in r["movimientos"])
            # el signo de un importe 0 no se puede leer del lado
            clave = lambda t: (t[0], t[1], t[2], t[3] if t[4] else 0, round(t[4]))
            x, y = collections.Counter(map(clave, filas)), collections.Counter(map(clave, im))
            comunes = sum((x & y).values())
            lineas += len(filas)
            iguales += comunes
            ant, n = previo.get(cta, (0, 0))
            ok = comunes == len(filas) == len(im) and abs(r["saldo_anterior"] - ant) <= max(5, n)
            ctas_ok += ok
            if not ok or cta == "2116":
                malas.append((cta, len(filas), len(im), comunes, "anterior", round(ant), round(r["saldo_anterior"]), list((x - y).items())[:2], list((y - x).items())[:2]))
    print(ym, "cuentas", len(leg), "iguales", ctas_ok, "| líneas", lineas, "iguales", iguales)
    for m in malas[:14]:
        print("  ", m)

asyncio.run(main())
