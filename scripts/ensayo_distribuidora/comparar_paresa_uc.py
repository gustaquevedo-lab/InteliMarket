"""Archivos CajaUnitaria_, ControlCaja_ y Notas_de_Credito_ (08-10; cuarto argumento: caja_unitaria, control_caja o notas_credito) y cajas unitarias por producto (08-11): consulta ORIGINAL de Paresa.exe contra InteliMarket.
   python comparar_paresa_uc.py BASE 2026-12-01 2026-12-23   (desde el codigo a probar)"""
import asyncio, collections, datetime, logging, os, re, sys; logging.disable(logging.INFO)
B, d1, d2 = sys.argv[1:4]; TIPO = (sys.argv[4:] or ["caja_unitaria"])[0]
SUB = {"caja_unitaria": "41b8c0", "control_caja": "422e90", "notas_credito": "41d0b0"}[TIPO]
os.environ.update(DATABASE_URL=f"postgresql+asyncpg://intelimarket@127.0.0.1:5455/{B}", JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, APP_ENV="development")
sys.path.insert(0, ".")
import pymysql
import api.src.main  # noqa: F401
from sqlalchemy import text
from api.src.db import async_session_factory as S
from api.src.paresa import service as P
A = os.path.expanduser("~/casa-gonzalito/auditoria_dic/")
traza = open(A + "traza/Paresa.exe.txt", encoding="utf8", errors="replace").read()
sql = max(re.findall(r'"([^"\n]*SELECT [^"\n]*)"', traza.split(f"### sub_{SUB}\n")[1].split("\n### ")[0]), key=len)
my = pymysql.connect(read_default_file=A + "lector.cnf", database="columbia", charset="utf8", ssl_disabled=True, read_timeout=120)
def limpio(v): return P.clean_paresa_text(v.decode("latin1") if isinstance(v, bytes) else v)
COL = "NUMFAC CODISAP NOMBRE FECCIERE CANTIDAD PARCLIE RAZONSOCIAL MONTO PRECLISTA PRECVENTA PORDES DESCUENTO CAJAUNIT CATEGORIA LINEA".split()
async def main():
    T, dif, ej = collections.Counter(), collections.Counter(), {}; d = datetime.date.fromisoformat(d1)
    async with S() as db:
        while d <= datetime.date.fromisoformat(d2):
            with my.cursor() as c:
                c.execute(re.sub(r"(FECCIERE[<>]=)' '", rf"\1'{d}'", sql)); r = c.fetchall()
            L = [(limpio(x[0]), limpio(x[1]), limpio(x[2]), str(x[3])[:10], round(float(x[4]), 4), str(x[5]), limpio(x[6]), round(x[7]), round(x[8]), round(x[9]), 0, round(x[11])) + (() if TIPO == "notas_credito" else (round(float(x[12] or 0), 2), limpio(x[13]), limpio(x[14]))) for x in r]
            t = (await P.generate_venta_txt(db, "00000000-0000-0000-0000-000000000010", d, tipo_archivo=TIPO))["content"]
            I = [tuple(float(v) if i in (4, 12) else int(v) if i in (7, 8, 9, 10, 11) else v for i, v in enumerate(l.split("\t"))) for l in t.splitlines()[TIPO == "control_caja":]]
            a, b = collections.Counter(L), collections.Counter(I); so, fa = list((b - a).elements()), list((a - b).elements())
            T["legacy"] += len(L); T["iguales"] += len(L) - len(fa); T["sobran"] += len(so); T["UC legacy"] += sum(x[4] * (x[12:] or [1])[0] for x in L); T["UC im"] += sum(x[4] * (x[12:] or [1])[0] for x in I)
            por = collections.defaultdict(list); [por[x[:2]].append(x) for x in so]
            for x in fa:
                y = por[x[:2]].pop() if por[x[:2]] else None; k = tuple(n for n, p, q in zip(COL, x, y) if p != q) if y else ("SIN LINEA",)
                dif[k] += 1; ej.setdefault(k, (x, y))
            d += datetime.timedelta(1)
    print(dict(T)); [print(n, k, "\n  legacy", ej[k][0], "\n  im    ", ej[k][1]) for k, n in dif.most_common(8)]
asyncio.run(main())
