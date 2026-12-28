"""Saca de la copia del legacy las cajas sin carga que retuvieron IVA a proveedores (cuenta 2132).   lo corre retenciones.sh"""
import collections, json, os, re, sys, pymysql
sys.path.insert(0, os.getcwd()); sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sync_incremental import _ap_row, _load_fac_compras_by_idunique
o = dict(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True)
plano = pymysql.connect(**o); my = pymysql.connect(**o, cursorclass=pymysql.cursors.DictCursor); c = my.cursor(); ent = lambda x: int(round(float(x or 0)))
def q(s, *a): c.execute(s, a); return c.fetchall()
FC = _load_fac_compras_by_idunique(plano); ids = [r["k"] for r in q("SELECT DISTINCT ID_CAJAS k FROM assiento WHERE IDCODICUENT=2132 AND DH=1 AND MONTO<>0 AND FECHA>='2026-10-01'")]; sale, C = [], collections.Counter(total=len(ids))
for k in ids:
    mov = q("SELECT CONCEPTO k, CONTROL x, SUM(MONTO) m FROM movimiento WHERE IDCAJA=%s AND MONTO<>0 GROUP BY 1,2", k); raro = {r["k"].strip().lower() for r in mov} - {"pagosproveedores", "otros ingresos", "otros egresos", "anticipos/personales", "efectivo", "cheques al dia"}
    if raro: C["con carga, cobros u otros movimientos"] += 1; continue
    pagos = []
    for p in q("SELECT IDCTAPAGAR i, SUM(MONTO) m FROM pagos WHERE IDCAJA=%s GROUP BY 1", k):
        a = q("SELECT * FROM ctas_a_pagar WHERE IDCTAS_A_PAGAR=%s", p["i"])[0]
        f = _ap_row(a["IDCTAS_A_PAGAR"], a["IDPROVEEDOR"], 0, a["NUMFAC"], a["FECHA"], a["FECHAVEN"], a["MONTO"], 0, a["IDUNIQUE"], {}, FC, set())
        pagos.append(dict(id=p["i"], monto=ent(p["m"]), iva_10=None if f[12] is None else int(f[12]), iva_5=None if f[13] is None else int(f[13])))
    lin = q("SELECT IDCODICUENT a, DH d, MONTO m, CONCEPTO t FROM cajaassiento WHERE ID_CAJAS=%s AND MONTO<>0", k); lib = collections.Counter(); ant = []
    for r in q("SELECT IDCODICUENT a, DH d, MONTO m FROM assiento WHERE ID_CAJAS=%s AND MONTO<>0", k): lib[str(r["a"])] += ent(r["m"]) * (-1 if r["d"] else 1)
    for x in q("SELECT * FROM cta_cte_funcionarios WHERE ID_CAJA=%s AND IDCONCEPTOS=1", k): ant.append(dict(tipo="anticipo", numero=str(k), monto=ent(x["MONTO"]), employee_codigo=str(x["IDFUNCIONARIOS"]).strip().lstrip("0"), cuotas=1, vencimiento="2027-01-15"))
    m = {r["k"].strip().lower(): ent(r["m"]) for r in mov}
    sale.append(dict(caja=k, fecha=str(q("SELECT FECHA f FROM cajas WHERE IDCAJA=%s", k)[0]["f"]), pagos=pagos, anticipos=ant, efectivo=m.get("efectivo", 0), cheques=m.get("cheques al dia", 0), libro={a: v for a, v in lib.items() if v},
                     lineas=[dict(cuenta=str(r["a"]), dh=r["d"], monto=ent(r["m"])) for r in lin], retenido=[ent(r["m"]) for r in lin if str(r["a"]) == "2132"], conceptos=[r["t"] for r in lin if str(r["a"]) == "2132"]))
json.dump(dict(cajas=sale), open(sys.argv[1], "w"), default=str); print(dict(C), "cajas a repetir", len(sale), "retenciones", sum(len(x["retenido"]) for x in sale))
