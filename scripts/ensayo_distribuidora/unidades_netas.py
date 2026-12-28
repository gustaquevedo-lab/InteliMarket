"""Unidades vendidas menos devueltas por producto en un mes: InteliMarket contra Columbia (copia del 24/12). No escribe.
En el servidor: SOLO_LEER=DSN python unidades_netas.py [2026-11]"""
import os, sys
import psycopg, pymysql
mes = sys.argv[1] if len(sys.argv) > 1 else "2026-11"; d = mes + "-01"
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
leg, bruto = {}, {}
for tabla, cab, enlace, pk, sg in (("item_ventas", "fac_ventas", "IDVENTAS", "IDFACVENTAS", 1), ("itemnotacredito", "notacredito", "IDNOTACREDITO", "IDNOTACREDITO", -1)):
    c.execute(f"SELECT i.IDPRODUCTOS, SUM(i.CANTIDAD) FROM {cab} f JOIN {tabla} i ON i.{enlace}=f.{pk} WHERE f.FECHA >= %s AND f.FECHA < %s + INTERVAL 1 MONTH GROUP BY 1", (d, d))
    for p, n in c.fetchall():
        p = str(p).strip(); leg[p] = round(leg.get(p, 0) + sg * float(n), 3); bruto[p] = bruto.get(p, 0) + float(n)
with psycopg.connect(os.environ["SOLO_LEER"], options="-c default_transaction_read_only=on") as pg:
    aca = {p: float(n) for p, n in pg.execute("""SELECT p.sku, SUM(CASE WHEN si.total < 0 OR s.tipo_comprobante = 'notacredito' THEN -si.cantidad ELSE si.cantidad END) FROM sale_items si JOIN sales s ON s.id = si.sale_id JOIN products p ON p.id = si.product_id
        WHERE s.fecha AT TIME ZONE 'America/Asuncion' >= %s::date AND s.fecha AT TIME ZONE 'America/Asuncion' < %s::date + INTERVAL '1 month' AND s.estado NOT IN ('anulado', 'cancelado') GROUP BY 1""", (d, d)).fetchall()}
dif = {p: (aca.get(p, 0), leg.get(p, 0)) for p in aca.keys() | leg.keys() if abs(aca.get(p, 0) - leg.get(p, 0)) > 0.001}
print(f"{mes}: {len(leg)} productos, {len(dif)} distintos; netas Columbia {sum(leg.values()):,.0f}, aca {sum(aca.values()):,.0f}; antes se contaban {sum(bruto.values()):,.0f}", dict(list(dif.items())[:8]))
