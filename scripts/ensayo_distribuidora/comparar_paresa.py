"""Archivo Venta_ de PARESA (08-01 a 08-05): corre la consulta ORIGINAL del Paresa.exe sobre la copia del legacy y la compara,
linea por linea, con lo que genera InteliMarket sobre la copia.   python comparar_paresa.py base 2026-12-01 2026-12-23   (desde el codigo a probar)"""
import asyncio, collections, logging, os, re, sys, datetime; logging.disable(logging.INFO)
B, d1, d2 = sys.argv[1:4]
os.environ.update(DATABASE_URL=f"postgresql+asyncpg://intelimarket@127.0.0.1:5455/{B}", JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, APP_ENV="development")
sys.path.insert(0, ".")
import pymysql
from sqlalchemy import text
from api.src.db import async_session_factory as S
from api.src.paresa import service as P
A = os.path.expanduser("~/casa-gonzalito/auditoria_dic/")
sql = re.search(r'"(.*)"\s*$', open(A + "traza/Paresa.exe.txt", encoding="utf8", errors="replace").read().splitlines()[51])[1]
my = pymysql.connect(read_default_file=A + "lector.cnf", database="columbia", charset="utf8", ssl_disabled=True, read_timeout=120)
CRUDO = []
def limpio(v):
    if isinstance(v, bytes): v = v.decode("latin1")
    return P.clean_paresa_text(v)
def leg(f):
    with my.cursor() as c:
        c.execute(re.sub(r"(FECCIERE[<>]=)' '", rf"\1'{f}'", sql)); r = c.fetchall()
    for x in r:
        if x[7] < 0 and float(x[4]) != round(float(x[4]), 2): CRUDO.append(x[4])
    return [(limpio(a), limpio(b), limpio(n), str(fc)[:10], f"{q:.2f}", str(pc), limpio(rz), round(m), round(pl), round(pv), int(pd), round(ds)) for a, b, n, fc, q, pc, rz, m, pl, pv, pd, ds in r]
async def main():
    async with S() as db:
        await db.execute(text("DELETE FROM paresa_export_batches")); await db.commit()
        cid = "00000000-0000-0000-0000-000000000010"; d = datetime.date.fromisoformat(d1); T = collections.Counter(); COL = "NUMFAC CODISAP NOMBRE FECCIERE CANTIDAD PARCLIE RAZONSOCIAL MONTO PRECLISTA PRECVENTA PORDES DESCUENTO".split(); dif = collections.Counter(); ej = {}
        while d <= datetime.date.fromisoformat(d2):
            L = leg(str(d)); r = await P.generate_venta_txt(db, cid, d); r2 = await P.generate_venta_txt(db, cid, d); h = await P.generate_venta_txt(db, cid, d, modo="historico")
            I = [tuple(x if i not in (7, 8, 9, 10, 11) else int(x) for i, x in enumerate(l.split("\t"))) for l in r["content"].splitlines()]
            a, b = collections.Counter(L), collections.Counter(I); so, fa = list((b - a).elements()), list((a - b).elements())
            n_lote = (await db.execute(text("SELECT count(*) FROM paresa_export_batches WHERE fecha_cierre=:f"), {"f": d})).scalar()
            if L or I: print(d, "legacy", len(L), "InteliMarket", len(I), "iguales", len(L) - len(fa), "faltan", len(fa), "sobran", len(so), "neg", sum(x[7] < 0 for x in L), "a 9999", sum(x[5] == "9999" for x in L), "repetido igual", r["content"] == r2["content"], "historico igual", h["content"] == r["content"], "lotes", n_lote)
            T["leg"] += len(L); T["ok"] += len(L) - len(fa); T["sobran"] += len(so)
            k = lambda x: (x[0], x[1]); por = collections.defaultdict(list)
            for x in so: por[k(x)].append(x)
            for x in fa:
                y = por[k(x)].pop() if por[k(x)] else None; c = tuple(n for n, p, q in zip(COL, x, y) if p != q) if y else ("SIN LINEA",)
                dif[c] += 1; ej.setdefault(c, (x, y))
            d += datetime.timedelta(1)
        print("cantidades de notas con mas de 2 decimales:", len(CRUDO), CRUDO[:3]); print("TOTAL", dict(T)); [print(n, c, "\n    legacy", ej[c][0], "\n    im    ", ej[c][1]) for c, n in dif.most_common(8)]
asyncio.run(main())
