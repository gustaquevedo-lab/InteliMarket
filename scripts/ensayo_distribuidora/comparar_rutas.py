"""Por vendedor y dia: clientes que el legacy manda al celular (consulta de Palmadm) contra la consulta real de la app.
En el servidor, desde ~/casa-gonzalito/ensayo_pg/repo_ui: python ../comparar_rutas.py"""
import asyncio, configparser, os, sys
from datetime import date, timedelta
from types import SimpleNamespace
os.environ["DATABASE_URL"] = "postgresql+asyncpg://intelimarket@127.0.0.1:5455/pantallas"
sys.path.insert(0, ".")
import pymysql
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
import api.src.inteliforce.service as srv
c = configparser.ConfigParser(); c.read(os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf")); k = c["client"]
my = pymysql.connect(host="127.0.0.1", port=int(k["port"]), user=k["user"].strip("\x27\""), password=k.get("password","").strip("\x27\""), db="columbia")
cur = my.cursor()
cur.execute("SELECT TRIM(c.IDCLIENTES), r.IDFUNCIONARIO, r.DIAS, c.LISTA, IFNULL(c.LIMAUT,0) FROM clientes c JOIN iten_rutas i ON i.IDCLIENTE=c.IDCLIENTES JOIN rutas r ON r.ID=i.IDRUTA WHERE c.INACTIVO=0 AND IFNULL(r.IDFUNCIONARIO,0)>0")
leg, ficha = {}, {}
for cli, f, dias, lista, lim in cur.fetchall():
    ficha[(f, cli)] = (int(lista or 0), str(lim) == "1")
    for d in range(7):
        if int(dias or 0) >> d & 1: leg.setdefault((f, d), set()).add(cli)
async def main():
    S = async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]))
    casos = clientes = 0; mal = []
    async with S() as db:
        reps = (await db.execute(text("SELECT id,company_id,user_id,funcionario_codigo,warehouse_id,rama FROM sales_reps WHERE activo AND funcionario_codigo IS NOT NULL"))).all()
        cod = {str(a): b for a, b in (await db.execute(text("SELECT id,codigo_legacy FROM customers"))).all()}
        lunes = date(2026, 12, 21)
        for r in reps:
            rep = SimpleNamespace(**r._mapping)
            for d in range(7):
                srv.hoy_paraguay = lambda d=d: lunes + timedelta(days=d)
                im = {cod[str(x["customer_id"])] for x in await srv.get_routes_today(db, str(rep.company_id), rep)}
                l = leg.get((rep.funcionario_codigo, d), set())
                if l or im:
                    casos += 1; clientes += len(l)
                    if l != im: mal.append((rep.funcionario_codigo, d + 1, len(l), len(im), sorted(l ^ im)[:3]))
            if any(f == rep.funcionario_codigo for f, _ in leg):
                p = {cod[i]: (v["politica"], v["credito"]) for i, v in (await srv.paquete_offline(db, rep))["clientes"].items()}
                q = {cli: v for (f, cli), v in ficha.items() if f == rep.funcionario_codigo}
                dif = [x for x in q if p.get(x) != q[x]]
                if dif: mal.append((rep.funcionario_codigo, "ficha", len(q), len(dif), [(x, q[x], p.get(x)) for x in dif[:3]]))
    cods = {r.funcionario_codigo for r in reps}
    print(casos, "vendedor-dia;", clientes, "visitas;", len(mal), "distintos", mal)
    print("fichas comparadas", sum(f in cods for f, _ in ficha), "con credito", sum(v[1] for (f, _), v in ficha.items() if f in cods), "| rutas de quien no es vendedor", sorted({f for f, _ in leg} - cods))
asyncio.run(main())
