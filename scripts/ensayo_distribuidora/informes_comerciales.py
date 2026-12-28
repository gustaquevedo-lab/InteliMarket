"""Informes 08-25 y 08-26 contra Columbia (copia del 24-dic) sobre la base real, solo lectura.
   DSN=postgresql+asyncpg://... python informes_comerciales.py 2026-12-01 2026-12-23   (desde el codigo a probar)"""
import asyncio, collections, datetime, logging, os, sys, time; logging.disable(logging.INFO)
os.environ.update(DATABASE_URL=os.environ["DSN"], JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, APP_ENV="development")
sys.path.insert(0, ".")
import pymysql
import api.src.main  # noqa: F401
from sqlalchemy import text
from api.src.db import async_session_factory as S
from api.src.reports import comercial as K
C = "00000000-0000-0000-0000-000000000010"; d1, d2 = map(datetime.date.fromisoformat, sys.argv[1:3]); CORTE = datetime.date(2026, 12, 23)
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="latin1", ssl_disabled=True, read_timeout=120).cursor()
def q(s, *a): my.execute(s, a); return my.fetchall()
def dif(nombre, L, I):
    m = [k for k in set(L) | set(I) if abs(float(L.get(k) or 0) - float(I.get(k) or 0)) > 1]
    print(f"{'IGUAL' if not m else 'DIFER'} {nombre}: {len(L)} en Columbia, {len(I)} aca, {len(m)} distintos; suma {sum(float(v or 0) for v in L.values()):,.0f} / {sum(float(v or 0) for v in I.values()):,.0f}", [(k, L.get(k), I.get(k)) for k in sorted(m, key=str)[:5]])
async def main():
    async with S() as db:
        await db.execute(text("SET default_transaction_read_only=on")); await db.commit()
        for por, col in (("vendedor", "f.IDVENDEDOR"), ("cliente", "f.IDCLIENTE")):
            t = time.time(); r = await K.descuentos(db, C, d1, d2, por); t = time.time() - t
            L = {str(k): v for k, v in q(f"SELECT {col}, SUM(i.DESCUENTO*i.CANTIDAD) FROM item_ventas i JOIN fac_ventas f ON f.IDFACVENTAS=i.IDVENTAS WHERE i.FECHA BETWEEN %s AND %s AND RIGHT(i.ACTIV,5)+0>0 AND i.DESCUENTO<>0 GROUP BY 1", d1, d2) if v}
            dif(f"descuentos por {por} ({t:.1f}s)", L, {f["nombre"].split(" ")[0]: f["descuento"] for f in r["filas"] if f["descuento"]})
            N = {str(k): v for k, v in q(f"SELECT {'IDVENDEDOR' if por == 'vendedor' else 'IDCLIENTE'}, SUM(MONTO) FROM notacredito WHERE FECHA BETWEEN %s AND %s AND DESCUENTO=1 GROUP BY 1", d1, d2)}
            dif(f"notas por {por}", N, {f["nombre"].split(" ")[0]: f["notas"] for f in r["filas"] if f["notas"]})
        r = await K.descuentos(db, C, d1, d2, "nota")
        dif("detalle de notas", {str(int(a)): b for a, b in q("SELECT NUMNOTACRED, MONTO FROM notacredito WHERE FECHA BETWEEN %s AND %s AND DESCUENTO=1", d1, d2)}, {f["nota"]: f["notas"] for f in r["filas"]})
        r = await K.descuentos(db, C, d1, d2, "actividad"); print("por actividad:", len(r["filas"]), "filas,", r["totales"])
        # mismo corte: la copia llega al 24-dic, asi que las ventas posteriores se dejan afuera
        K.hoy_py = lambda: CORTE
        prov = (await db.execute(text("SELECT id FROM suppliers WHERE company_id=:c AND upper(trim(razon_social))='PARAGUAY REFRESCOS'"), {"c": C})).scalar()
        t = time.time(); r = await K.clientes_sin_compra(db, C, 30, str(prov)); print(f"sin compra {time.time()-t:.1f}s", len(r["filas"]))
        ult = dict(q("SELECT f.IDCLIENTE, MAX(i.FECHA) FROM item_ventas i JOIN fac_ventas f ON i.IDVENTAS=f.IDFACVENTAS JOIN productos p ON i.IDPRODUCTOS=p.CODIGO WHERE i.FECHA>='2026-01-01' AND i.FECHA<=%s AND p.ID_PROVEEDOR=1 GROUP BY 1", CORTE))
        act = [x[0] for x in q("SELECT IDCLIENTES FROM clientes WHERE INACTIVO=0")]
        nuevos = {x[0] for x in (await db.execute(text("SELECT c.codigo_legacy FROM customers c WHERE c.company_id=:c AND (NOT c.activo OR EXISTS (SELECT 1 FROM sales s WHERE s.customer_id=c.id AND s.fecha>'2026-12-24 03:00+00'))"), {"c": C})).all()}
        L = {str(c): str(ult.get(c, "")) for c in act if not ult.get(c) or (CORTE - ult[c]).days > 30}
        I = {f["codigo"]: (f["ultima"] if (f["ultima"] or "") >= "2026" else "") for f in r["filas"]}
        m = [k for k in set(L) | set(I) if L.get(k) != I.get(k) and k not in nuevos]
        print("IGUAL" if not m else "DIFER", "sin compra:", len(L), len(I), "distintos", len(m), [(k, L.get(k), I.get(k)) for k in m[:8]])
        fr = dict((int(a or 0), b) for a, b in q("SELECT IDCLIENTE, COUNT(*) FROM material GROUP BY 1")); print("equipos distintos:", sum(f["equipos"] != fr.get(int(f["codigo"] or 0), 0) for f in r["filas"]), [(f["codigo"], f["equipos"], fr.get(int(f["codigo"] or 0), 0)) for f in r["filas"] if f["equipos"] != fr.get(int(f["codigo"] or 0), 0)][:4])
        K.hoy_py = lambda: datetime.date(2026, 12, 28)
        t = time.time(); r = await K.dias_de_stock(db, C); print(f"dias de stock {time.time()-t:.1f}s", len(r["filas"]), "filas, valor", r["totales"], r["filas"][:1], r["filas"][-1:])
asyncio.run(main())
