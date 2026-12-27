"""Saca de la COPIA del legacy las facturas de compra reales: cabecera, lineas, deuda, costo promedio y asiento.
  python extraer_compras.py 2026-12-01 2026-12-31 salida.json      (en el servidor)"""
import datetime, decimal, json, os, sys
import pymysql
desde, hasta, salida = sys.argv[1:4]
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8",
                     cursorclass=pymysql.cursors.DictCursor, read_timeout=60, ssl_disabled=True)
def q(sql, *p):
    with my.cursor() as c: c.execute(sql, p); return list(c.fetchall())
F = q("SELECT IDFACCOMPRAS ID,IDUNIQUE U,IDCODPROV,(SELECT MAX(p.IDPROVEEDOR) FROM proveedor p WHERE p.CODIGO=IDCODPROV) PROV,NUMFAC,FECHA,FECHADOC,FECHAVEN,IDDEPOSITO,DEXENT,DGRAB,IVA,GRAB5IC,GRAB10IC,TIMBRADO,TIPOOPER FROM fac_compras WHERE FECHA BETWEEN %s AND %s ORDER BY ID", desde, hasta)
en = lambda l: "(" + ",".join(["%s"] * len(l)) + ")"
ids, us, nums = [f["ID"] for f in F], [f["U"] for f in F], sorted({str(f["NUMFAC"]) for f in F})
D = dict(facturas=F,
    items=q("SELECT IDFACCOMPRAS ID,IDPRODUCTO,CANTIDAD,PCANTIDAD,PCCAJA,PPRECIOCOSTO,PDESCUENTO,SUBTOTAL,IMPUESTO,SERVICIO,PRECIOCOSTO FROM item_compras WHERE IDFACCOMPRAS IN " + en(ids) + " ORDER BY IDITEMCOMPRAS", *ids),
    deudas=q("SELECT IDUNIQUE U,MONTO,FECHAVEN FROM ctas_a_pagar WHERE IDUNIQUE IN " + en(us), *us),
    costos=q("SELECT ID,IDUNICO U,IDPROD,CANTIDAD,EXISTTOT,PREPANT,PCOST,PPNUEVO FROM histppromedio WHERE IDUNICO IN " + en(us) + " ORDER BY ID", *us),
    asientos=q("SELECT NUMERDOC,IDCODICUENT,DH,MONTO,FECHA,FECHADOC,GROUPO FROM assiento WHERE FECHA BETWEEN %s AND %s AND CONCEPTO NOT LIKE 'Pago Al%%' AND NUMERDOC IN " + en(nums), desde, hasta, *nums),
    timbrados=q("SELECT IDPROVEEDOR,TIMBRADO,MAX(FECFINAL) FIN,MIN(COALESCE(INACTIVO,0)) INACTIVO FROM timbprov GROUP BY 1,2"))
f = lambda v: float(v) if isinstance(v, decimal.Decimal) else str(v)
json.dump(D, open(salida, "w"), default=f, ensure_ascii=False); os.chmod(salida, 0o600)
print({k: len(v) for k, v in D.items()})
