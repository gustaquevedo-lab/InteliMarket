"""Saca de la COPIA del legacy los traslados y conteos fisicos reales con su costo promedio de ese dia y su asiento.
  python extraer_stock.py 2026-12-10 2026-10-01 salida.json      (traslados desde, conteos desde; en el servidor)"""
import datetime, decimal, json, os, sys
import pymysql
t_desde, c_desde, salida = sys.argv[1:4]
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8",
                     cursorclass=pymysql.cursors.DictCursor, read_timeout=60, ssl_disabled=True)
def q(sql, *p):
    with my.cursor() as c: c.execute(sql, p); return list(c.fetchall())
D = dict(
    traslados=q("SELECT GRUPO,CODIPROD,TRANSFERIR,DEPORIG,DEPACT,FECHA,COSTO FROM transalon WHERE FECHA>=%s AND ACK=1 ORDER BY ID", t_desde),
    conteos=q("""SELECT i.IDUNICO,i.GRUPO,i.DEPOSITO,i.CODIPROD,i.FECHA,i.STPC,i.STDEP,
                        (SELECT h.PPNUEVO+0 FROM histppromedio h WHERE h.IDPROD=i.CODIPROD AND h.FECHA<=i.FECHA ORDER BY h.ID DESC LIMIT 1) PP
                 FROM inventario i WHERE i.FECHA>=%s ORDER BY i.ID""", c_desde))
ids = sorted({c["IDUNICO"] for c in D["conteos"]})
D["asientos"] = q("SELECT NUMERDOC,IDCODICUENT,DH,MONTO FROM assiento WHERE CONCEPTO LIKE 'Ajuste%%Por Inventario' AND NUMERDOC IN (" + ",".join(["%s"] * len(ids)) + ")", *[str(i) for i in ids])
f = lambda v: float(v) if isinstance(v, decimal.Decimal) else str(v)
json.dump(D, open(salida, "w"), default=f, ensure_ascii=False); os.chmod(salida, 0o600)
print({k: len(v) for k, v in D.items()}, "conteos", len(ids))
