"""09-12: asientos de cierre de inventario de Columbia recalculados con la cuenta de libro.asentar_ajuste_inventario.
   Columbia no guarda el costo promedio de ese dia en el conteo: se toma el de la ultima venta del producto hasta el cierre.
   python asiento_inventario.py 2026-07-01   (desde el codigo a probar; solo lee)"""
import asyncio, os, sys, uuid
from decimal import Decimal as D
from types import SimpleNamespace as N
sys.path.insert(0, "."); os.environ.setdefault("JWT_SECRET_KEY", "e" * 40); os.environ.setdefault("APP_SECRET_KEY", "e" * 40)
import pymysql
from api.src.integrated_finance import libro
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="latin1", ssl_disabled=True, read_timeout=120).cursor()
def q(s, *a): my.execute(s, a); return my.fetchall()
async def main():
    ok = 0; tot = [0, 0]; cierres = q("SELECT IDUNICO, MIN(FECHA) FROM inventario WHERE FECHA>=%s GROUP BY 1 ORDER BY 1", sys.argv[1])
    for uni, f in cierres:
        items = []
        for prod, dif in q("SELECT CODIPROD, STDEP-STPC FROM inventario WHERE IDUNICO=%s AND STDEP<>STPC", uni):
            c = q("SELECT COSTOPROMEDIO FROM item_ventas WHERE IDPRODUCTOS=%s AND FECHA<=%s AND COSTOPROMEDIO>0 ORDER BY FECHA DESC, ID DESC LIMIT 1", prod, f) or q("SELECT PRECIOPROMEDIO FROM productos WHERE CODIGO=%s", prod)
            items.append(N(diferencia=dif, costo_unitario=c[0][0] if c else 0))
        salida = []
        async def asentar(db, cid, origen, ref, fecha, glosa, lineas, numero=None): salida.extend(lineas); return True
        async def fila(db, sql, **k): return N(company_id=uuid.uuid4(), codigo=str(uni))
        async def filas(db, sql, **k): return items
        async def contabilizar(db, cid, origen, ref, construir): return await construir()
        libro.asentar, libro._fila, libro._filas, libro.contabilizar = asentar, fila, filas, contabilizar
        await libro.asentar_ajuste_inventario(None, uni)
        (rol, lado, monto) = salida[0]
        L = q("SELECT IDCODICUENT, DH, MONTO FROM assiento WHERE NUMERDOC=%s AND IDCODICUENT IN (3114,4235) AND CONCEPTO LIKE 'Ajuste%%Inventario'", uni)
        cta, dh, m = L[0] if L else (None, None, 0)
        igual = str(cta) == rol[1] and (dh == 1) == (lado == "haber") or not (m or monto); cerca = abs(D(m) - D(monto)) <= max(D(5), D(m) * D("0.01"))
        ok += igual and cerca; tot[0] += int(m); tot[1] += int(monto)
        print("IGUAL" if igual and cerca else "DIFER", uni, f, len(items), "productos | Columbia", cta, "haber" if dh == 1 else "debe", int(m), "| aca", rol[1], lado, int(monto))
    print(ok, "de", len(cierres), tot)
asyncio.run(main())
