"""04-13: la planilla de cada caja (cuenta, efectivo, cheques y diferencia) contra `movimiento` de Columbia, concepto por concepto.
En el servidor, desde repo_ui: PYTHONPATH=. python planilla_caja.py 2026-12-01 2026-12-23"""
import asyncio, collections, datetime as dt, os, sys
import pymysql
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from api.src.ruta_caja.models import RouteLiquidation, RouteSession
from api.src.ruta_caja.rendicion import calcular_rendicion
from api.src.ruta_caja.service import diferencia_liquidacion, movimientos_sesion
from sqlalchemy import select

NOMBRE = {("1", "mercaderias en transito ventas"): "facturas", ("1", "ventas"): "facturas", ("1", "cobros facturas"): "cobros", ("1", "cobros cheques a plazo"): "cobros_cheques_plazo",
          ("1", "cobros cheques devueltos"): "cobros_cheques_devueltos", ("1", "cobros pagares"): "cobros_pagares", ("1", "otros ingresos"): "otros_ingresos",
          ("0", "factura firmada"): "credito", ("0", "devoluciones"): "devoluciones", ("0", "otros egresos"): "gastos", ("0", "pagares"): "pagares",
          ("0", "cheques devueltos"): "cheques_devueltos", ("0", "pagosproveedores"): "pagos_proveedores", ("0", "anticipos/personales"): "anticipos",
          ("0", "efectivo"): "efectivo", ("0", "cheques al dia"): "cheques", ("0", "cheques a plazo"): "cheques"}
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()


async def main(d1, d2):
    e = create_async_engine(os.environ.get("BASE", "postgresql+asyncpg://intelimarket@127.0.0.1:5455/pantallas"))
    async with AsyncSession(e) as db:
        filas = (await db.execute(select(RouteSession, RouteLiquidation).join(RouteLiquidation, RouteLiquidation.route_session_id == RouteSession.id)
                 .where(RouteSession.legacy_caja_id.isnot(None), RouteSession.fecha.between(d1, d2)))).all()
        ids = [int(s.legacy_caja_id) for s, _ in filas]
        c.execute(f"SELECT IDCAJA, CONTROL, CONCEPTO, SUM(MONTO) FROM movimiento WHERE IDCAJA BETWEEN {min(ids)} AND {max(ids)} GROUP BY 1,2,3")
        leg, otros = collections.defaultdict(collections.Counter), collections.Counter()
        for i, ctl, con, m in c.fetchall():
            k = NOMBRE.get((str(int(ctl or 0)), (con or "").strip().lower()))
            if k: leg[int(i)][k] += round(float(m))
            elif m: leg[int(i)]["?" + str(con)] += round(float(m)) * (1 if int(ctl or 0) == 0 else -1); otros[f"{ctl} {con}"] += 1
        r, conc, malas = collections.Counter(), collections.defaultdict(lambda: [0, 0, 0, 0]), []
        for s, l in filas:
            i = int(s.legacy_caja_id)
            if not leg.get(i): r["sin movimientos en Columbia"] += 1; continue
            m = calcular_rendicion(await movimientos_sesion(db, s))
            aca = {k: m[k] for k in set(NOMBRE.values()) if k in m} | {"efectivo": int(l.efectivo_declarado or 0), "cheques": int(l.cheques_declarado or 0)}
            dif = {k: (v, leg[i][k]) for k, v in aca.items() if v != leg[i][k]}
            for k, v in aca.items():
                if v or leg[i][k]: conc[k][0] += 1; conc[k][1] += v == leg[i][k]; conc[k][2] += v; conc[k][3] += leg[i][k]
            entrada = sum(v for k, v in leg[i].items() if k in ("facturas", "cobros", "otros_ingresos") or k.startswith("cobros_"))
            esperada = sum(v for k, v in leg[i].items() if k[0] != "?") - 2 * entrada  # lo que Columbia imprime como SOBRANTE (+) o FALTANTE (-)
            r["cajas"] += 1; r["todos los conceptos iguales"] += not dif; r["diferencia igual a faltante/sobrante"] += int(diferencia_liquidacion(l)) == esperada
            if dif: malas.append((i, str(s.fecha), l.estado, dif))
            elif int(diferencia_liquidacion(l)) != esperada: malas.append((i, "diferencia", int(diferencia_liquidacion(l)), esperada))
    print(dict(r)); print("conceptos sin nombre aca:", dict(otros))
    for k, (n, ok, a, b) in sorted(conc.items()): print(f"{k:26} cajas {n:5} iguales {ok:5}  aca {a:>15,}  columbia {b:>15,}")
    print(len(malas), *malas[:12], sep="\n")
asyncio.run(main(dt.date.fromisoformat(sys.argv[1]), dt.date.fromisoformat(sys.argv[2])))
