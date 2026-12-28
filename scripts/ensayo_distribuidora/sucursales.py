"""04-22: sucursal de cada caja contra cajas.SURCUSAL de la copia del legacy. python sucursales.py BASE DESDE  (BASE = DSN; en producción solo lee)"""
import os, sys
import psycopg, pymysql
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
c.execute("SELECT IDCAJA, SURCUSAL FROM cajas WHERE FECHA >= %s", (sys.argv[2],)); leg = {i: str(s or "1") for i, s in c.fetchall()}
with psycopg.connect(sys.argv[1]) as p:
    p.read_only = True
    aca = dict(p.execute("SELECT legacy_caja_id, sucursal FROM route_sessions WHERE legacy_caja_id = ANY(%s)", (list(leg),)).fetchall())
dif = {i: (aca[i], leg[i]) for i in aca if aca[i] != leg[i]}
print(f"{len(leg)} cajas en Columbia, {len(aca)} aca, {len(aca) - len(dif)} con la misma sucursal, {len(dif)} distintas", dict(list(dif.items())[:5]))
