"""08-24: Avance PARESA de tres meses reales contra las mismas consultas de REPORTES.exe en la copia de Columbia, y contra el archivo
TEMP.XLS que dejo la web el 9/10 con el informe por dia. Solo lee.   avance_paresa.sh"""
import asyncio, collections, csv, json, os, subprocess, sys
from datetime import date
from decimal import Decimal
import pymysql
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
os.environ.update(JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", SUELDOK_API_KEY="")
import api.src.main  # noqa: F401
from api.src.paresa.avance import avance_del_mes
CID = "00000000-0000-0000-0000-000000000010"; TOL = 0.05   # el factor de caja unitaria se guarda con 6 decimales: centesimas por dia
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True); c = my.cursor(); mal = 0
UC = "i.CANTIDAD/p.CANT_CAJA*p.CAJAUNIT"; DE = "p.SERVICIO=0 AND p.ID_PROVEEDOR='1'"
PARTES = {
    "ventas": f"FROM fac_ventas f JOIN item_ventas i ON i.IDVENTAS=f.IDFACVENTAS JOIN productos p ON p.CODIGO=i.IDPRODUCTOS LEFT JOIN lineas l ON l.IDLINEAS=p.ID_LINEA WHERE {DE} AND f.FECHA",
    "devoluciones": f"FROM notacredito f JOIN itemnotacredito i ON i.IDNOTACREDITO=f.IDNOTACREDITO JOIN productos p ON p.CODIGO=i.IDPRODUCTOS LEFT JOIN lineas l ON l.IDLINEAS=p.ID_LINEA WHERE {DE} AND f.DESCUENTO=0 AND f.FECHA",
    "compras": f"FROM fac_compras f JOIN item_compras i ON i.IDFACCOMPRAS=f.IDFACCOMPRAS JOIN productos p ON p.CODIGO=i.IDPRODUCTO LEFT JOIN lineas l ON l.IDLINEAS=p.ID_LINEA WHERE {DE} AND f.FECHADOC",
}


def leg(clave, parte, d, h, extra=""):
    c.execute(f"SELECT {clave}, SUM({UC}) {PARTES[parte]} >= '{d}' AND {'f.FECHADOC' if parte == 'compras' else 'f.FECHA'} < '{h}' {extra} GROUP BY 1")
    return {(k.strftime("%Y-%m-%d") if hasattr(k, "strftime") else str(k or "Sin línea").strip().upper()): float(v or 0) for k, v in c.fetchall()}


def compara(que, nuestro, columbia, tol=TOL):
    global mal
    claves = set(nuestro) | set(columbia); dif = {k: (round(nuestro.get(k, 0), 2), round(columbia.get(k, 0), 2)) for k in claves if abs(nuestro.get(k, 0) - columbia.get(k, 0)) > tol}
    mal += bool(dif); print("DIFER" if dif else "OK   ", que, f"{len(claves)} filas; {sum(nuestro.values()):.2f} / {sum(columbia.values()):.2f}", dict(sorted(dif.items())[:12]) if dif else "", flush=True)


async def main():
    metas = collections.defaultdict(float)
    for l in open(os.path.expanduser("~/casa-gonzalito/auditoria_dic/acc/metas.jsonl"), encoding="utf-8"):
        o = json.loads(l)
        if o.get("_t") == "METASVENDEDORES":
            metas[str(o.get("PERIODO")), str(o["LINEA"]).strip().upper()] += float(o["OP_VTA"] or 0)
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]))() as db:
        # la base de ensayo es vieja: el factor de caja unitaria, como esta hoy en produccion (solo lectura; aca no se graba nada)
        sql = "SELECT 'F|'||p.id||'|'||p.caja_unitaria_factor FROM products p JOIN suppliers u ON u.id=p.supplier_id WHERE upper(trim(u.razon_social))='PARAGUAY REFRESCOS' AND p.caja_unitaria_factor IS NOT NULL"
        fs = [x.split("|") for x in subprocess.run(["./im", sql], capture_output=True, text=True, cwd=os.path.expanduser("~/casa-gonzalito/auditoria_dic")).stdout.splitlines() if x.startswith("F|")]
        n = sum([(await db.execute(text("UPDATE products SET caja_unitaria_factor=:f WHERE id=:i AND caja_unitaria_factor IS DISTINCT FROM :f"), {"i": i, "f": Decimal(f)})).rowcount for _, i, f in fs]); print("       factores puestos al dia", n, "de", len(fs))
        for d, h in ((date(2026, 10, 1), "2026-11-01"), (date(2026, 11, 1), "2026-12-01"), (date(2026, 12, 1), "2026-12-24")):
            r = await avance_del_mes(db, CID, d); m = r["mes"]
            for parte in PARTES:
                compara(f"{m} {parte} por dia", {x["fecha"]: x[parte] for x in r["dias"] if x["fecha"] < h and x[parte]}, {k: v for k, v in leg("DATE(%s)" % ("f.FECHADOC" if parte == "compras" else "f.FECHA"), parte, d, h).items() if v})
                if m != "2026-12":   # diciembre sigue abierto: por linea se compara el mes cerrado
                    compara(f"{m} {parte} por linea", {x["linea"].upper(): x[parte] for x in r["lineas"] if x[parte]}, {k: v for k, v in leg("l.NOMBRE", parte, d, h).items() if v}, 0.3)
            compara(f"{m} meta por linea", {x["linea"].upper(): x["meta"] for x in r["lineas"] if x["meta"]}, {k: v for (p, k), v in metas.items() if p == m.replace("-", "") and v})
            if m == "2026-11":
                c.execute("SELECT DISTINCT IDVENDEDOR FROM fac_ventas WHERE FECHA >= '2026-11-01' AND FECHA < '2026-12-01'")
                vs = [str(v[0]) for v in c.fetchall()]; a, b = {}, {}
                for v in vs:
                    t = (await avance_del_mes(db, CID, d, v))["total"]; a[v] = t["neto"]
                for parte, s in (("ventas", 1), ("devoluciones", -1)):
                    for k, v in leg("f.IDVENDEDOR", parte, d, h).items(): b[k] = b.get(k, 0) + s * v
                compara("2026-11 venta neta por vendedor", {k: v for k, v in a.items() if v}, {k: v for k, v in b.items() if k in vs and round(v, 2)}, 0.3)
            if m == "2026-10":   # el informe de verdad, bajado de la web el 9/10 a la tarde: el dia 9 estaba a medio cargar
                filas = list(csv.DictReader(open(os.path.expanduser("~/casa-gonzalito/legacy_code/Webnew/htdocs/Consultas/TEMP.XLS"), encoding="latin1"), delimiter="\t"))[:-1]
                f = lambda x: "20%s-%s-%s" % tuple(reversed(x["FECHA"].split("/")))
                corte = max(map(f, filas)); nd = {x["fecha"]: x for x in r["dias"] if x["fecha"] <= corte}
                compara("archivo real: ventas", {k: v["ventas"] for k, v in nd.items()}, {f(x): float(x["VENTAS"]) for x in filas}); compara("archivo real: devoluciones", {k: -v["devoluciones"] for k, v in nd.items()}, {f(x): float(x["DEVO"]) for x in filas})
                # despues de esa foto se cargo una devolucion a PARESA con fecha 8/10: se le saca
                c.execute(f"SELECT DATE(f.FECHADOC), SUM({UC}) {PARTES['compras']} >= '2026-10-01' AND f.FECHADOC <= '{corte}' AND i.CANTIDAD < 0 GROUP BY 1"); neg = {str(k): float(v) for k, v in c.fetchall()}; print("       devoluciones a PARESA cargadas despues", neg)
                compara("archivo real: compras", {k: v["compras"] - neg.get(k, 0) for k, v in nd.items()}, {f(x): float(x["COMPRAS"]) for x in filas})
    print("COMPLETO" if not mal else f"{mal} DIFERENCIAS")


asyncio.run(main())
