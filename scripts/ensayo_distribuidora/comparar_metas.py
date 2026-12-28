"""Metas y avance por vendedor (08-23): resultados que el legacy guardo (DFN_01_VD_RESULTADO, extraidos con acc/lee.py) contra get_rep_progress.
   python comparar_metas.py BASE vd.jsonl metas.jsonl 202609 202610 202611   (desde el codigo a probar)"""
import asyncio, calendar, collections, datetime, json, logging, os, sys; logging.disable(logging.INFO)
B, fv, fm, *pers = sys.argv[1:]
os.environ.update(DATABASE_URL=f"postgresql+asyncpg://intelimarket@127.0.0.1:5455/{B}", JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, APP_ENV="development")
sys.path.insert(0, ".")
import api.src.main  # noqa: F401
from sqlalchemy import select, text
from api.src.db import async_session_factory as S
from api.src.sales_targets import service as T
from api.src.sales_targets.models import SalesRep
from scripts.migracion_casa_gonzalito.import_metas_vendedores import norm_name
V, M = collections.defaultdict(float), {}
for l in open(fv):
    d = json.loads(l)
    if d["PERIODO"] in pers: V[d["PERIODO"], str(d["IDVENDEDOR"]).strip(), norm_name(d["LINEAS"])] += d["DB_NETAS"] or 0
for l in open(fm):
    d = json.loads(l)
    if d["_t"] == "METASVENDEDORES" and d["PERIODO"] in pers: M[d["PERIODO"], str(d["VENDEDORID"]).strip(), norm_name(d["LINEA"])] = float(d["OP_VTA"] or 0)
async def main():
    async with S() as db:
        reps = {r.funcionario_codigo: r for r in (await db.execute(select(SalesRep).where(SalesRep.funcionario_codigo.isnot(None)))).scalars()}
        lin = {}
        for i, n in (await db.execute(text("SELECT id, nombre FROM product_lines"))).all(): lin.setdefault(norm_name(n), i)
        for per in pers:
            y, m = int(per[:4]), int(per[4:]); a, b = datetime.date(y, m, 1), datetime.date(y, m, calendar.monthrange(y, m)[1])
            ok = mok = n = 0; difs = []; tot = [0, 0]; porv = collections.defaultdict(lambda: [0, 0, 0, 0])
            for (p, vend, linea), meta in M.items():
                if p != per or not meta: continue
                n += 1; leg = V.get((per, vend, linea), 0.0); r = await T.get_rep_progress(db, reps[vend], a, b, str(lin[linea])) if vend in reps and linea in lin else None
                im, mim = (float(r["unidades"]), float(r["meta_unidades"])) if r else (None, None); ok += r is not None and abs(im - leg) <= 0.011; mok += r is not None and abs(mim - meta) <= 0.01
                tot[0] += leg; tot[1] += im or 0; porv[vend][0] += leg; porv[vend][2] += meta
                if r is None or abs(im - leg) > 0.011: difs.append((round(abs((im or 0) - leg), 2), vend, linea, round(leg, 2), im))
            for v, x in porv.items():
                r = await T.get_rep_progress(db, reps[v], a, b); x[1], x[3] = float(r["unidades"]), float(r["meta_unidades"])
            vok = sum(abs(x[0] - x[1]) <= 0.05 and abs(x[2] - x[3]) <= 0.05 for x in porv.values())
            print(per, "metas", n, "meta igual", mok, "avance igual", ok, "| vendedores", len(porv), "iguales", vok, "| total legacy", round(tot[0], 2), "InteliMarket", round(tot[1], 2))
            for d in sorted(difs, reverse=True)[:8]: print("   ", d)
asyncio.run(main())
