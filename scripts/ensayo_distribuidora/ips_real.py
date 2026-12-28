"""10-09: IPS de Columbia mes a mes contra la formula de SueldOK (convex/payroll.js: Math.round(base * 9 %) y 16,5 %). Solo lee."""
import os, pymysql
from decimal import Decimal, ROUND_HALF_UP
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True); c = my.cursor()
r = lambda x: int(Decimal(x).quantize(Decimal(1), ROUND_HALF_UP))
c.execute("""SELECT p.ID, p.NOMBRE, p.FECHAFIN, TRIM(m.IDFUNCIONARIOS), SUM(IF(IDCONCEPTOS=5, MONTO, 0)), SUM(IF(IDCONCEPTOS=8, MONTO, 0)), SUM(IDCONCEPTOS=8) FROM cta_cte_funcionarios m
             JOIN periodosueldo p ON p.ID = m.IDPERIODO WHERE p.FECHAFIN BETWEEN '2026-01-01' AND '2026-12-31' AND IDCONCEPTOS IN (5, 8) GROUP BY 1, 4 ORDER BY 1""")
meses = {}
for i, n, f, e, s, ips, k in c.fetchall():
    if k: meses.setdefault((i, n, f), []).append((e, int(s), int(ips)))
tot = ok = arriba = 0
for (i, n, f), L in meses.items():
    bien = [x for x in L if r(Decimal(x[1]) * 9 / 100) == x[2]]; tot += len(L); ok += len(bien); arriba += sum(-(-x[1] * 9 // 100) == x[2] for x in L)
    c.execute("SELECT SUM(MONTO) FROM assiento WHERE FECHADOC=%s AND IDCODICUENT='4224' AND DH=0 AND GROUPO IN (SELECT GROUPO FROM assiento WHERE CONCEPTO LIKE %s)", (f, f"%Cierre de Sueldo #{i}%"))
    pat = int((c.fetchone() or [0])[0] or 0); nuestro = sum(r(Decimal(x[1]) * 165 / 1000) for x in L)
    print(n, "personas", len(L), "iguales", len(bien), "obrero", sum(x[2] for x in L), "| patronal Columbia", pat, "SueldOK", nuestro, "dif", nuestro - pat, [x for x in L if x not in bien][:4])
print("TOTAL", tot, "iguales con redondeo normal", ok, "| hacia arriba", arriba)
