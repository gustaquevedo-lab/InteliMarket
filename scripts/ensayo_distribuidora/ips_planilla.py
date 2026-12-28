"""10-10: lo que declararia la planilla de SueldOK (src/utils/rei.js) contra el sueldo, la retencion y el sueldo declarado de Columbia. Solo lee; no imprime personas."""
import os, re, pymysql
from decimal import Decimal, ROUND_HALF_UP
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True); c = my.cursor()
r = lambda x: int(Decimal(x).quantize(Decimal(1), ROUND_HALF_UP))
c.execute("SELECT TABLE_NAME, COLUMN_NAME FROM information_schema.columns WHERE table_schema='columbia' AND (COLUMN_NAME LIKE '%sueldomin%' OR COLUMN_NAME LIKE '%diastrab%')"); print("columnas", c.fetchall())
c.execute("""SELECT p.ID, p.NOMBRE, TRIM(m.IDFUNCIONARIOS), SUM(IF(IDCONCEPTOS=5, MONTO, 0)), SUM(IF(IDCONCEPTOS=8, MONTO, 0)), MAX(f.CI_NUMERO), MAX(CONCAT(f.NOMBRE, f.APELLIDO))
  FROM cta_cte_funcionarios m JOIN periodosueldo p ON p.ID = m.IDPERIODO LEFT JOIN funcionarios f ON TRIM(f.IDFUNCIONARIO) = TRIM(m.IDFUNCIONARIOS)
  WHERE p.FECHAFIN BETWEEN '2026-01-01' AND '2026-12-31' AND IDCONCEPTOS IN (5, 8) GROUP BY 1, 3 HAVING SUM(IDCONCEPTOS=8) > 0 ORDER BY 1""")
tot = {}
for i, n, e, s, ips, ci, nom in c.fetchall():
    s, ips = int(s), int(ips); calc = r(Decimal(ips) / Decimal("0.09")); base = calc if ips > 0 and abs(calc - s) > 100 else s
    t = tot.setdefault((i, n), [0] * 6)
    t[0] += 1; t[1] += base == s; t[2] += r(Decimal(base) * 9 / 100) == ips; t[3] += not re.sub(r"\D", "", ci or ""); t[4] += "," in (nom or ""); t[5] += base - s
for k, t in tot.items(): print(k[1], "personas", t[0], "| base = sueldo pagado", t[1], "| 9% de la base = retenido", t[2], "| sin cedula", t[3], "| coma en nombre", t[4], "| dif de base", t[5])
print("TOTAL", [sum(t[j] for t in tot.values()) for j in range(6)])
