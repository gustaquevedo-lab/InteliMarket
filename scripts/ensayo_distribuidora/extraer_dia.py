"""Saca de la COPIA del legacy (nunca del MySQL en uso) un dia de cargas y un cierre global, a un JSON fijo.
  python extraer_dia.py 2026-12-23 6583 salida.json      (en el servidor; el JSON tiene datos de clientes: no sacarlo de ahi)"""
import datetime, decimal, json, os, sys
import pymysql
fecha, grupo, salida = sys.argv[1:4]
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8",
                     cursorclass=pymysql.cursors.DictCursor, read_timeout=60, ssl_disabled=True)
def q(sql, *p):
    with my.cursor() as c:
        c.execute(sql, p); return list(c.fetchall())
def por(sql, ids, *p):
    r = []
    ids = sorted(ids)
    for k in range(0, len(ids), 500):
        r += q(sql.replace("(?)", "(" + ",".join(["%s"] * len(ids[k:k + 500])) + ")"), *ids[k:k + 500], *p)
    return r
cargas_dia = q("SELECT * FROM fac_resumen WHERE FECHA=%s", fecha)
cajas_dia = q("SELECT * FROM cajas WHERE FECHA=%s", fecha)
cajas_grupo = q("SELECT * FROM cajas WHERE DEPOSITO=%s", grupo)
ic = {c["IDCAJA"] for c in cajas_dia + cajas_grupo}; ig = {c["IDCAJA"] for c in cajas_grupo}
F = "SELECT IDFACVENTAS,IDVENDEDOR,IDCLIENTE,IDRESUMEN,IDDEPOSITO,NUMFAC,MONTO,FECHA,FECHA_VTO,HORA,MODOPAGO,ID_CAJA,IDTIPO_VENTA FROM fac_ventas WHERE "
fac = {f["IDFACVENTAS"]: f for f in por(F + "ID_CAJA IN (?)", ic) + por(F + "IDRESUMEN IN (?)", {c["IDFACRESUMEN"] for c in cargas_dia})}
D = dict(
    fecha=fecha, grupo=int(grupo), cargas=cargas_dia, cajas_dia=cajas_dia, cajas_grupo=cajas_grupo, facturas=list(fac.values()),
    items=por("SELECT ID,IDVENTAS,IDDEPOSITO,IDPRODUCTOS,CANTIDAD,PRECVENTA,DESCUENTO,IMPUESTO,SUBTOTAL,ACTIV,COSTOPROMEDIO,EXENTAS,GRAV5,GRAV10,TSIVA FROM item_ventas WHERE IDVENTAS IN (?)", set(fac)),
    item_resumen=por("SELECT ID_RESUMEN,IDPRODUCTO,CANTIDAD,PRECVENTA,DEPOSITO,PESO,SECTOR FROM item_resumen WHERE ID_RESUMEN IN (?)", {c["IDFACRESUMEN"] for c in cargas_dia}),
    movimiento=por("SELECT IDCAJA,CONCEPTO,CONTROL,MONTO,GRUPO FROM movimiento WHERE IDCAJA IN (?)", ic),
    rescamion=por("SELECT * FROM rescamion WHERE IDCAJA IN (?)", ic),
    camiones=q("SELECT * FROM camiones"),
    firmadas=por("SELECT * FROM ctas_a_cobrar WHERE ID_CAJA IN (?)", ig), cobros=por("SELECT * FROM cobros WHERE ID_CAJAS IN (?)", ig),
    cheques=por("SELECT * FROM cheques_recibidos WHERE ID_CAJA IN (?)", ig), notas=por("SELECT * FROM notacredito WHERE ID_CAJA IN (?)", ig),
    efectivo=por("SELECT * FROM efectivo WHERE IDCAJA IN (?)", ig), asientos=por("SELECT * FROM cajaassiento WHERE ID_CAJAS IN (?)", ig),
    funcionarios=por("SELECT * FROM cta_cte_funcionarios WHERE ID_CAJA IN (?)", ig),
    firmantes=[r["c"] for r in q("SELECT DISTINCT IDCLIENTE c FROM facfirmclie")] if q("SHOW COLUMNS FROM facfirmclie LIKE 'IDCLIENTE'") else q("SELECT * FROM facfirmclie"),
    depositos=q("SELECT * FROM depositoenbanco WHERE GRUPO=%s", grupo))
D["cuentas"] = por("SELECT IDCTA_A_COBRAR,IDCLIENTES,NUMERO,MONTO,COBRO,FECHA_VENCIMIENTO FROM ctas_a_cobrar WHERE IDCTA_A_COBRAR IN (?)", {c["IDCTAACOBRAR"] for c in D["cobros"]})
D["numfac"] = por("SELECT IDFACVENTAS,NUMFAC,FECHA,ID_CAJA,IDTIPO_VENTA,MONTO FROM fac_ventas WHERE NUMFAC IN (?)", {f["NUMERO"] for f in D["firmadas"]})
D["productos"] = por("SELECT CODIGO,NOMBRE,CANT_CAJA,PESO_BRUTO,PESO_LIQUIDO,ID_CATEGORIA,SERVICIO,IMPUESTO FROM productos WHERE CODIGO IN (?)", {i["IDPRODUCTOS"] for i in D["items"]})
D["precios"] = por("SELECT CODIGO,PRECIO1,PRECIO2,PRECIO3,PRECIO4,PRECIO5,PRECIO6,PRECIO7,FECMOD FROM precios_ventas WHERE CODIGO IN (?)", {i["IDPRODUCTOS"] for i in D["items"]})
D["precioalt"] = q("SELECT * FROM precioalt")
D["notas_firmadas"] = por("SELECT IDFACVENTA,MONTO FROM notacredito WHERE IDFACVENTA IN (?)", {f["IDFACVENTAS"] for f in D["numfac"]})
D["items_notas"] = por("SELECT IDNOTACREDITO,IDPRODUCTOS,CANTIDAD,PRECVENTA,DESCUENTO,COSTOPROMEDIO,SUBTOTAL,TSIVA FROM itemnotacredito WHERE IDNOTACREDITO IN (?)", {n["IDNOTACREDITO"] for n in D["notas"]})
D["libro"] = por("SELECT IDASIENTO,ID_CAJAS,GROUPO,IDCODICUENT,CONCEPTO,DH,MONTO,FECHADOC FROM assiento WHERE ID_CAJAS IN (?)", ig)
D["pagos"] = por("SELECT IDPAGOS,IDCTAPAGAR,IDCAJA,MONTO,COMPROBANTE,CONCEPTO FROM pagos WHERE IDCAJA IN (?)", ig)
json.dump(D, open(salida, "w"), default=lambda v: float(v) if isinstance(v, decimal.Decimal) else str(v), ensure_ascii=False)
print({k: len(v) for k, v in D.items() if isinstance(v, list)})
