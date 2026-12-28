"""Base de comisión por vendedor (10-18) contra Columbia: venta sin IVA menos devoluciones sin IVA, por mes calendario.
En el servidor, desde ensayo_pg/repo_ui, con DATABASE_URL a la base pantallas.   comision_real.py [2026-10 2026-11]"""
import asyncio, collections, os, sys
sys.path.insert(0, os.getcwd())
import pymysql
import api.src.main  # noqa: F401
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from api.src.commissions import service as s

CID = "00000000-0000-0000-0000-000000000010"
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True)
c = my.cursor()


async def main():
    ses = async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]))
    async with ses() as db:
        for ym in sys.argv[1:] or ["2026-10", "2026-11"]:
            r = (ym + "-01", ym + "-01"); leg = collections.defaultdict(lambda: [0, 0, 0.0, 0.0])
            c.execute("SELECT f.IDVENDEDOR, COUNT(DISTINCT f.IDFACVENTAS), SUM(i.GRAV10 + i.GRAV5 + i.EXENTAS) FROM fac_ventas f JOIN item_ventas i ON i.IDVENTAS = f.IDFACVENTAS "
                      "WHERE f.FECHA BETWEEN %s AND LAST_DAY(%s) GROUP BY 1", r)
            for v, n, m in c.fetchall(): leg[str(v).strip()][0], leg[str(v).strip()][2] = n, float(m or 0)
            c.execute("SELECT n.IDVENDEDOR, COUNT(DISTINCT n.IDNOTACREDITO), SUM(i.GRAV10 + i.GRAV5 + i.EXENTAS) FROM notacredito n JOIN itemnotacredito i ON i.IDNOTACREDITO = n.IDNOTACREDITO "
                      "WHERE n.FECHA BETWEEN %s AND LAST_DAY(%s) AND n.DESCUENTO = 0 GROUP BY 1", r)
            for v, n, m in c.fetchall(): leg[str(v).strip()][1], leg[str(v).strip()][3] = n, float(m or 0)
            b = await s.get_monthly_commission_base(db, CID, ym)
            im = {x["vendedor_codigo"]: x for x in b["items"]}; iguales = 0
            for v in sorted(leg):
                l, x = leg[v], im.get(v)
                if x is None: print("  no está en InteliMarket:", v, [round(z) for z in l]); continue
                y = [x["facturas_cnt"], x["devoluciones_cnt"], x["venta_bruta_sin_iva_gs"], x["devoluciones_sin_iva_gs"]]
                ok = l[:2] == y[:2] and all(abs(p - q) <= max(5, l[0] + l[1]) for p, q in zip(l[2:], y[2:])); iguales += ok  # 1 Gs por comprobante: allá con decimales
                if not ok: print("  distinto", v, [round(z) for z in l], y)
            print(ym, "vendedores", len(leg), "iguales", iguales, "de más", [v for v in im if v not in leg],
                  "Columbia", round(sum(l[2] for l in leg.values())), round(sum(l[3] for l in leg.values())),
                  "InteliMarket", b["total_venta_bruta_sin_iva_gs"], b["total_devoluciones_sin_iva_gs"], "mora", b["total_descuento_credito_mora_gs"], "base", b["total_base_comisionable_gs"])
asyncio.run(main())
