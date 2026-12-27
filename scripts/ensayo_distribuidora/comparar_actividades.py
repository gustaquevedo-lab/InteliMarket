"""Descuentos por actividad (08-12, 08-13): recalcula con el motor de InteliMarket las facturas reales del legacy y compara linea por linea.
  python comparar_actividades.py base 2026-12-01 2026-12-24      (desde el codigo a probar; solo lee)"""
import asyncio, collections, os, sys
from decimal import Decimal as D
B, d1, d2 = sys.argv[1:4]
os.environ.update(DATABASE_URL=f"postgresql+asyncpg://intelimarket@127.0.0.1:5455/{B}", JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, APP_ENV="development")
sys.path.insert(0, ".")
import pymysql
from sqlalchemy import text
from api.src.db import async_session_factory as S
from api.src.actividades.engine import evaluar
from api.src.actividades.service import vigentes
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="latin1", ssl_disabled=True, read_timeout=120)
with my.cursor() as c:
    c.execute("SELECT IDVENTAS,FECHA,IDPRODUCTOS,CANTIDAD,PRECVENTA,DESCUENTO,IFNULL(ACTIV,'') FROM item_ventas WHERE FECHA BETWEEN %s AND %s ORDER BY ID", (d1, d2)); filas = c.fetchall()
    c.execute("SELECT ID,IDUNICO,TIPOACT FROM actividad"); uni = {str(u): (i, t) for i, u, t in c.fetchall()}
async def main():
    async with S() as db:
        cid = "00000000-0000-0000-0000-000000000010"
        prod = {s: str(i) for s, i in (await db.execute(text("SELECT sku,id FROM products"))).all()}
        leg = {str(i): l for i, l in (await db.execute(text("SELECT id,legacy_id FROM actividades"))).all()}
        por_leg = {l: i for i, l in leg.items()}
        await db.execute(text("UPDATE actividades SET activa=true")); acts = {}   # se deshace: no hay commit
        fac = collections.defaultdict(list)
        for f in filas: fac[str(f[6]).strip() if str(f[6]).strip() not in ('', '0') else f[0]].append(f)   # ACTIV = pedido + actividad: el legacy parte el pedido en facturas de 7 lineas
        T = collections.Counter(); ej = {}; montos = collections.Counter()
        for n, ls in fac.items():
            f = ls[0][1]
            if f not in acts: acts[f] = await vigentes(db, cid, f)
            L = [{"product_id": prod.get(str(l[2]), "?" + str(l[2])), "cantidad": D(str(l[3])), "precio": D(str(l[4])), "costo": None, "actividad_elegida": por_leg.get((uni.get(str(l[6]).strip()[-5:]) or [None])[0])} for l in ls]
            R = evaluar(L, acts[f])
            conf = any(l[5] for l in ls); T["pedidos o actividades"] += 1; T["con descuento"] += conf; ok = True
            for l, r in zip(ls, R):
                a = uni.get(str(l[6]).strip()[-5:]); a = a[0] if a else None; b = leg.get(r["actividad_id"]) if r["actividad_id"] else None
                dl, di = float(l[5] or 0), float(r["descuento_unitario"]); q = float(l[3])
                if not dl and not di: k = "sin descuento en los dos"
                elif dl and not di: k = "solo legacy"
                elif di and not dl: k = "solo InteliMarket"
                elif abs(dl - di) <= 1: k = "igual (1 Gs)" + ("" if a == b else ", otra actividad")
                elif a == b and abs(dl - di) <= float(l[4]) * 0.005: k = "redondeo del legacy (menos de 0,5 % del precio)"
                else: k = "distinto monto" + ("" if a == b else ", otra actividad")
                T[k] += 1; montos[k + " legacy"] += dl * q; montos[k + " im"] += di * q
                if k not in ("sin descuento en los dos", "igual (1 Gs)"): ok = False; ej.setdefault(k, []).append((n, str(f), l[2], float(l[3]), float(l[4]), "leg", dl, a, "im", di, b))
            if conf: T["con descuento identicos"] += ok
        for k, v in T.items(): print(v, k, "| legacy", round(montos[k + " legacy"]), "im", round(montos[k + " im"]))
        pct = collections.defaultdict(collections.Counter)
        for k in ("distinto monto", "solo legacy"):
            for x in ej.get(k, []): pct[(k, x[7])][f"{x[6] / x[4] * 100:.1f}% contra {x[9] / x[4] * 100:.1f}%"] += 1
        for k, v in sorted(pct.items(), key=lambda z: -sum(z[1].values())): print("  ", k, v.most_common(3))
        import random; random.seed(1)
        for k, e in ej.items():
            print("--", k); [print("  ", x) for x in random.sample(e, min(6, len(e)))]
            print("   actividades:", collections.Counter((x[7], x[10]) for x in e).most_common(8))
        await db.rollback()
asyncio.run(main())
