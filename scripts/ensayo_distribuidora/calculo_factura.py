"""03-08: recalcula con nuestra función de venta todas las facturas de un período y compara total e IVA con Columbia y con lo
que quedó en el documento electrónico (QR).   En el servidor, desde repo_ui: PYTHONPATH=. python calculo_factura.py lineas.tsv qr.txt
lineas: IDVENTAS CANTIDAD PRECVENTA DESCUENTO IMPUESTO SUBTOTAL GRAV5 GRAV10 EXENTAS | qr: IDVENTAS|total|iva"""
import collections, sys
from decimal import Decimal as D

from api.src.sales.service import calculate_taxes

F = collections.defaultdict(lambda: {"aca": D(0), "iva": D(0), "col": D(0), "civa": D(0), "kilo": False, "ok": True, "n": 0})
r = collections.Counter(); ej = []  # las facturas de servicio traen SUBTOTAL 0: se comparan en servicios.sh
for l in open(sys.argv[1], encoding="latin-1").read().splitlines()[1:]:
    v, can, pre, des, imp, sub, g5, g10, ex = l.split("\t")
    can, pre, des, sub = D(can), D(pre), D(des), D(sub)
    if sub == 0 and can * pre and des == 0: r["lineas de servicio aparte"] += 1; continue
    t = calculate_taxes({"cantidad": can, "precio_unitario": pre, "descuento_unitario": des, "iva_tasa": 10 if D(g10) else 5 if D(g5) else 0})
    f = F[v]; f["n"] += 1; f["aca"] += t["total"]; f["iva"] += t["iva_monto"]; f["col"] += sub; f["civa"] += D(g10) / 10 + D(g5) / 20
    r["lineas"] += 1
    if can % 1: r["por kilo"] += 1; f["kilo"] = True
    if t["total"] != sub:
        r["linea distinta por kilo" if can % 1 else "linea distinta entera"] += 1
        if not can % 1 or abs(t["total"] - sub) >= 2: ej.append((v, can, pre, des, sub, t["total"]))
for f in F.values():
    r["facturas"] += 1; d = f["aca"] - f["col"]
    r["total igual" if d == 0 else "total hasta 1 Gs por linea" if 0 < d <= f["n"] else "total distinto"] += 1
    if d: print("  factura con diferencia:", f["n"], "lineas, por kilo" if f["kilo"] else "lineas", d)
    r["iva a menos de 1 Gs por linea" if abs(f["iva"] - f["civa"]) <= f["n"] else "iva distinto"] += 1
print(dict(r)); print("total aca", sum(f["aca"] for f in F.values()), "columbia", sum(f["col"] for f in F.values()), "iva aca", sum(f["iva"] for f in F.values()), "columbia", round(sum(f["civa"] for f in F.values()), 2))
q = collections.Counter(); dif = collections.Counter()
for l in open(sys.argv[2]).read().splitlines():
    v, tot, iva = l.split("|")
    if v not in F or not iva: continue
    f = F[v]; q["con QR"] += 1; q["total igual al QR"] += f["aca"] == D(tot); q["total a 1 Gs por linea del QR"] += abs(f["aca"] - D(tot)) <= f["n"]; d = int(abs(f["iva"] - D(iva))); q["iva a 1 Gs o menos"] += d <= 1; q["iva hasta 1 Gs por linea"] += d <= f["n"]; q["mas"] += d > f["n"]
print(dict(q)); print(*ej[:12], sep="\n")
