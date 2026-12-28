"""Archivos Clientes_, Articulos_, Vendedores_ y EquipoFrio_ de PARESA (08-06 a 08-09): corre las consultas ORIGINALES de Paresa.exe
sobre la copia del legacy y las compara campo por campo con InteliMarket.   python comparar_paresa_maestros.py BASE   (desde el codigo a probar)"""
import asyncio, collections, logging, os, re, sys; logging.disable(logging.INFO)
B = sys.argv[1]
os.environ.update(DATABASE_URL=f"postgresql+asyncpg://intelimarket@127.0.0.1:5455/{B}", JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, APP_ENV="development")
sys.path.insert(0, ".")
import pymysql
import api.src.main  # noqa: F401
from api.src.db import async_session_factory as S
from api.src.paresa import service as P
A = os.path.expanduser("~/casa-gonzalito/auditoria_dic/")
traza = open(A + "traza/Paresa.exe.txt", encoding="utf8", errors="replace").read()
my = pymysql.connect(read_default_file=A + "lector.cnf", database="columbia", charset="utf8", ssl_disabled=True, read_timeout=120)
def consulta(sub):
    q = max(re.findall(r'"([^"\n]*SELECT [^"\n]*)"', traza.split(f"### {sub}\n")[1].split("\n### ")[0]), key=len)
    q = re.sub(r"\s+ID$", "", q[q.index("SELECT"):])
    with my.cursor() as c:
        c.execute(q); return [d[0] for d in c.description], c.fetchall()
def limpio(v):
    if isinstance(v, bytes): v = v.decode("latin1")
    if v is None: return ""
    if isinstance(v, float) and v == int(v): v = int(v)
    return P.clean_paresa_text(v)
async def main():
    async with S() as db:
        for nombre, sub, gen, clave in (("Clientes_", "sub_41f430", P.generate_clientes_txt, 0), ("Articulos_", "sub_4209d0", P.generate_articulos_txt, 1),
                                        ("Vendedores_", "sub_4212d0", P.generate_vendedores_txt, 0), ("EquipoFrio_", "sub_41e920", P.generate_equipos_frio_txt, 0)):
            cols, filas = consulta(sub); L = [tuple(limpio(x) for x in f) for f in filas]
            r = await gen(db, "00000000-0000-0000-0000-000000000010"); I = [tuple(l.split("\t")) for l in r["content"].splitlines()]
            a, b = collections.Counter(L), collections.Counter(I); so, fa = list((b - a).elements()), list((a - b).elements())
            print(f"\n{nombre} legacy {len(L)} InteliMarket {len(I)} iguales {len(L) - len(fa)} columnas {len(cols)}/{len(I[0]) if I else 0}")
            por = collections.defaultdict(list); [por[x[clave]].append(x) for x in so]; dif, ej = collections.Counter(), {}
            for x in fa:
                y = por[x[clave]].pop() if por[x[clave]] else None
                for n, p, q in (zip(cols, x, y) if y else [("SIN FILA", x, "")]):
                    if p != q: dif[n] += 1; ej.setdefault(n, []).append((p, q))
            sobran = [x for v in por.values() for x in v]
            for n, k in dif.most_common(): print("  ", n, k, ej[n][:4])
            if sobran: print("   SOBRAN", len(sobran), sobran[:2])
asyncio.run(main())
