"""Saca de la COPIA del legacy los depositos con su asiento y las cajas con faltante o sobrante desde octubre.  Lo corre tesoreria.sh; el JSON no sale del servidor"""
import collections, json, os
import pymysql
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True, cursorclass=pymysql.cursors.DictCursor).cursor()
def leg(sql, *a): c.execute(sql, a); return c.fetchall()
ent = lambda x: int(round(float(x or 0))); D = "2026-10-01"; grupos = {}
for x in leg("SELECT * FROM depositoenbanco WHERE FECHDEP >= %s AND TOTALEFECTIVO + TOTALCHEQUES > 0 ORDER BY ID", D):
    grupos.setdefault(x["GRUPO"], dict(grupo=x["GRUPO"], boletas=[], asiento=[]))["boletas"].append(dict(boleta=str(x["NOBOLETA"]), numero=str(x["NUMCUENTA"]), cuenta=str(x["IDCUENTA"]), efectivo=ent(x["TOTALEFECTIVO"]), cheques=ent(x["TOTALCHEQUES"]), fecha=str(x["FECHDEP"])[:10]))
for x in leg("SELECT ID_CAJAS g, IDCODICUENT k, DH, SUM(MONTO) m FROM assiento WHERE FECHADOC >= %s AND ID_CAJAS BETWEEN %s AND %s AND EXTRA LIKE 'Cierre Del Deposito%%' GROUP BY 1,2,3", D, min(grupos), max(grupos)):
    if x["g"] in grupos and x["m"]: grupos[x["g"]]["asiento"].append([str(x["k"]), "haber" if x["DH"] else "debe", ent(x["m"])])
# el legacy guarda dos veces las boletas si el cierre se corta: los grupos sin comprobante no son depositos
print("cierres cortados, sin comprobante:", {g: len(v["boletas"]) for g, v in grupos.items() if not v["asiento"]}); grupos = {g: v for g, v in grupos.items() if v["asiento"]}
cta = collections.defaultdict(list)
for x in leg("SELECT ID_CAJA, IDFUNCIONARIOS f, OBSERVACION o, MONTO m, FECHAVENCIMIENTO v FROM cta_cte_funcionarios WHERE ID_CAJA >= (SELECT MIN(IDCAJA) FROM cajas WHERE FECHA >= %s) AND OBSERVACION IN ('Faltante','Sobrante')", D): cta[x["ID_CAJA"]].append([str(x["f"]).strip().lstrip("0"), x["o"].lower(), ent(x["m"]), str(x["v"])[:10]])
mov = collections.defaultdict(collections.Counter)
for x in leg("SELECT IDCAJA, LOWER(TRIM(CONCEPTO)) k, CONTROL, SUM(MONTO) m FROM movimiento WHERE IDCAJA BETWEEN %s AND %s GROUP BY 1,2,3", min(cta), max(cta)): mov[x["IDCAJA"]][x["CONTROL"], x["k"]] += ent(x["m"])
cajas = []
for x in leg("SELECT IDCAJA, IDCOBRADOR, FECHA FROM cajas WHERE CIERE = 1 AND IDCAJA BETWEEN %s AND %s ORDER BY IDCAJA", min(cta), max(cta)):
    m = mov[x["IDCAJA"]]; ch = m[0, "cheques al dia"] + m[0, "cheques a plazo"]; cr, dv = m[0, "factura firmada"], m[0, "devoluciones"]
    otros = sum(v for (k, n), v in m.items() if k == 0 and n not in ("efectivo", "cheques al dia", "cheques a plazo", "factura firmada", "devoluciones"))
    f = sum(v for (k, _), v in m.items() if k == 1) - otros   # todo lo que no es firmada ni devolucion va en un solo importe de facturas
    if m[0, "efectivo"] + ch - (f - cr - dv) or x["IDCAJA"] in cta: cajas.append(dict(caja=x["IDCAJA"], cobrador=str(x["IDCOBRADOR"]).strip().lstrip("0"), fecha=str(x["FECHA"])[:10], efectivo=m[0, "efectivo"], cheques=ch, facturas=f, credito=cr, devolucion=dv, cta=cta.get(x["IDCAJA"], [])))
rep = [x["caja"] for x in cajas if len(x["cta"]) != len(set(map(tuple, x["cta"])))]; print("cajas con el mismo cargo asentado dos veces en el legacy:", rep)
for x in cajas: x["cta"] = [list(t) for t in dict.fromkeys(map(tuple, x["cta"]))]
json.dump(dict(grupos=list(grupos.values()), cajas=cajas, rutas=os.getenv("RUTAS", "/(products|companies|users|suppliers?|supplier-portal|price-lists?|warehouses|treasury|route-liquidations|route-session-authorizations|rbac|roles|tenants|imports|customers|categories|brands|marcas|promotions|promociones|banks?|bank-accounts|accounting|libro|ledger|employees?|employee-accounts|vehicles|sales-reps|zones|zonas|rutas|routes|config|settings|actividades|commissions|metas|purchases|purchase-orders|inventory|checks|petty-cash|expenses|gastos|payroll|sueldok|fiscal-points|timbrados|points)(/|$)")), open("../tesoreria.json", "w"))
print("cierres", len(grupos), "boletas", sum(len(g["boletas"]) for g in grupos.values()), "| cajas con diferencia", len(cajas), "| filas en la cuenta del personal", sum(map(len, cta.values())), "sin caja cerrada", len(set(cta) - {x["caja"] for x in cajas}))
