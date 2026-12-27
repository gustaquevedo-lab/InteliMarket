"""08-17: el Excel de actividades que genera InteliMarket contra la consulta V_actividades de ConAct (Actividades.mdb)
recalculada sobre la copia del legacy. Solo lectura.   python comparar_rendicion.py BASE [ciclo] [desde_id hasta_id]"""
import asyncio, collections, io, os, sys
from decimal import Decimal
import openpyxl, pymysql
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from api.src.actividades.rendicion import generar_excel_previa, obtener_previa_rendicion
from api.src.common.money import gs
base, ciclo = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "202611"
CIA = "00000000-0000-0000-0000-000000000010"
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="latin1")
c = my.cursor()
c.execute("SELECT IDUNICO, NOMBRE, REFUNILEVER, ID FROM actividad WHERE CICLO=%s", (ciclo,)); act = {str(r[0]).strip(): r for r in c.fetchall()}
dia = f"{ciclo[:4]}-{ciclo[4:]}"
c.execute("SELECT MIN(IDFACVENTAS), MAX(IDFACVENTAS) FROM fac_ventas WHERE FECHA BETWEEN %s AND %s", (dia + "-01", dia + "-31")); a, z = c.fetchone()
c.execute("SELECT IDFACVENTAS, NUMFAC, FECHA, IDCLIENTE FROM fac_ventas WHERE IDFACVENTAS BETWEEN %s AND %s", (a, z)); fac = {r[0]: r for r in c.fetchall()}
c.execute("SELECT CODIGO, CODISAP, NOMBRE FROM productos"); prod = {str(r[0]).strip(): r for r in c.fetchall()}
leg = collections.Counter(); datos = {}
c.execute("SELECT IDVENTAS, IDPRODUCTOS, CANTIDAD, PRECVENTA, DESCUENTO, ACTIV FROM item_ventas WHERE IDVENTAS BETWEEN %s AND %s AND DESCUENTO>0", (a, z))
for idv, p, q, pv, d, av in c.fetchall():
    u = str(av or "").strip()[-5:].lstrip("0"); f = fac.get(idv)
    if u not in act or not f: continue
    p = str(p).strip()
    k = (act[u][1].strip()[:50], str(act[u][2] or "").strip(), str(int(f[1])), f[2].strftime("%d/%m/%Y"), p, str(prod[p][1] or "").strip() if p in prod else "",
         float(q), int(gs(pv)), int(gs(Decimal(str(pv)) * Decimal(str(q)))), int(gs(Decimal(str(d)) * Decimal(str(q)))))
    leg[k] += 1

async def main():
    e = create_async_engine(f"postgresql+asyncpg://intelimarket@127.0.0.1:5455/{base}"); im = collections.Counter(); prev = Decimal(0)
    async with AsyncSession(e) as db:
        provs = (await db.execute(text("select distinct supplier_id from actividades where company_id=:c and ciclo=:k"), {"c": CIA, "k": ciclo})).scalars().all()
        for s in provs:
            prev += Decimal(str((await obtener_previa_rendicion(db, CIA, s, ciclo))["total_rendicion"]))
            ws = openpyxl.load_workbook(io.BytesIO(await generar_excel_previa(db, CIA, s, ciclo)))["Detalle"]
            filas = list(ws.iter_rows(values_only=True)); t = filas[0]
            for r in filas[1:-1]:
                x = dict(zip(t, r)); im[(x["Actividad"].strip(), x["Código de la Actividad"] or "", str(x["Factura Nro"]).strip(), x["Fecha"], x["Código Producto"], x["Referencia Vendida"] or "",
                    x["Cantidad"], x["Precio Venta"], x["Total Vendido"], x["Descuento"])] += 1
    await e.dispose()
    ig = sum((leg & im).values())
    print(ciclo, "proveedores", len(provs), "| lineas legacy", sum(leg.values()), "InteliMarket", sum(im.values()), "| identicas en las 10 columnas", ig)
    print("descuento legacy", sum(k[9] * n for k, n in leg.items()), "InteliMarket", sum(k[9] * n for k, n in im.items()), "previa", prev)
    print("total vendido legacy", sum(k[8] * n for k, n in leg.items()), "InteliMarket", sum(k[8] * n for k, n in im.items()))
    sl, si = leg - im, im - leg; porque = collections.Counter(); idx = {(k[2], k[4], k[9]): k for k in si}
    nom = ["actividad", "codigo", "factura", "fecha", "producto", "referencia", "cantidad", "precio", "vendido", "descuento"]
    for k in sl:
        o = idx.get((k[2], k[4], k[9])); porque[tuple(n for n, x, y in zip(nom, k, o) if x != y) if o else "sin par"] += sl[k]
    print("diferencias:", porque.most_common(8)); print("legacy", list(sl)[:3]); print("intelimarket", list(si)[:3])
asyncio.run(main())
