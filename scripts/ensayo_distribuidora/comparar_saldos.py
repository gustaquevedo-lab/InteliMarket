"""09-15: saldos por cuenta y mes, por fecha del documento (FECHADOC), legacy contra InteliMarket. Solo lectura.

Uso, desde ensayo_pg/repo_ui:  python ../comparar_saldos.py BASE 202607 202608 ...
"""
import collections
import datetime
import os
import sys

import psycopg
import pymysql

base, meses = sys.argv[1], sys.argv[2:]
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"),
                     database="columbia", charset="utf8", ssl_disabled=True).cursor()
pg = psycopg.connect(f"postgresql://intelimarket@127.0.0.1:5455/{base}")
for ym in meses:
    a = datetime.date(int(ym[:4]), int(ym[4:]), 1)
    b = (a + datetime.timedelta(days=32)).replace(day=1)
    my.execute("SELECT a.IDCODICUENT, SUM(IF(a.DH=0,a.MONTO,0)), SUM(IF(a.DH=0,0,a.MONTO)), COUNT(*) FROM assiento a "
               "WHERE a.FECHADOC>=%s AND a.FECHADOC<%s GROUP BY 1", (a, b))
    leg = {str(r[0]): (round(float(r[1] or 0)), round(float(r[2] or 0)), r[3]) for r in my.fetchall()}
    im = {str(r[0]): (round(float(r[1] or 0)), round(float(r[2] or 0)), r[3]) for r in pg.execute(
        "SELECT ca.codigo_legacy, SUM(g.monto) FILTER (WHERE g.tipo = 'debe'), SUM(g.monto) FILTER (WHERE g.tipo = 'haber'), COUNT(*) FROM general_ledger_entries g LEFT JOIN general_ledger_accounts ca "
        "ON ca.id = g.account_id WHERE COALESCE(g.fecha_doc, g.fecha) >= %s AND COALESCE(g.fecha_doc, g.fecha) < %s GROUP BY 1", (a, b)).fetchall()}
    malas = [(k, leg.get(k), im.get(k)) for k in sorted(set(leg) | set(im)) if k not in leg or k not in im or leg[k][2] != im[k][2]
             or max(abs(leg[k][i] - im[k][i]) for i in (0, 1)) > leg[k][2]]  # hasta 1 Gs por linea: el legacy guarda centavos
    suma = lambda d, i: sum(v[i] for v in d.values())
    print(ym, "cuentas", len(leg), "iguales", len(leg) - sum(1 for m in malas if m[1]), "| lineas", suma(leg, 2), suma(im, 2),
          "| debe - haber legacy", suma(leg, 0) - suma(leg, 1), "InteliMarket", suma(im, 0) - suma(im, 1))
    for m in malas[:8]:
        print("   ", m)
