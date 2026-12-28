"""Bonificación en mercadería (01-08): cada venta de 2026 con actividad «N+1» pasa por el motor y se compara con lo que
facturó Columbia. Se corre en el servidor con el motor en PYTHONPATH; solo lee.  python bonificaciones.py CONEXION"""
import collections, sys
from decimal import Decimal as D

import psycopg
from api.src.actividades.engine import evaluar

SQL = """SELECT s.numero, a.id::text, a.nombre, a.alcance_ids::text[], p.id::text, si.cantidad, si.precio_unitario, si.descuento_monto
  FROM actividades a JOIN sale_items si ON si.actividad_id=a.id JOIN sales s ON s.id=si.sale_id JOIN products p ON p.id=si.product_id
 WHERE a.tipo='bonificacion' AND s.fecha>='2026-01-01' ORDER BY s.numero, si.id"""
PAGADAS = """SELECT x.product_id::text, x.cantidad, x.precio_unitario FROM sales s JOIN sale_items x ON x.sale_id=s.id
  WHERE s.numero=%s AND x.total>0 AND x.product_id::text = ANY(%s)"""
with psycopg.connect(sys.argv[1]) as c:
    c.execute("SET default_transaction_read_only=on")
    tr = collections.defaultdict(list)
    for a, d, cada, b, pb, t in c.execute("SELECT actividad_id::text, desde_cantidad, cada, bonifica, producto_bonificado_id::text, tope FROM actividad_tramos"):
        tr[a].append({"desde": d, "cada": cada, "bonifica": b, "producto_bonificado_id": pb, "tope": t})
    g = collections.OrderedDict()
    for n, a, nom, alc, p, q, pr, dto in c.execute(SQL).fetchall():
        g.setdefault((n, a, nom, tuple(alc), dto >= q * pr), []).append((p, q, pr, dto))
    r = collections.Counter()
    for (n, a, nom, alc, regalada), v in g.items():
        act = {"id": a, "tipo": "bonificacion", "producto_ids": list(alc), "tramos": tr[a], "valoriza": "lista" if regalada else "descuento_repartido"}
        lineas = v if not regalada else [(*x, 0) for x in c.execute(PAGADAS, (n, list(alc))).fetchall()]
        res = evaluar([{"product_id": p, "cantidad": q, "precio": pr, "actividad_elegida": a} for p, q, pr, _ in lineas], [act])
        if regalada:
            r["regalada", "igual" if sum(x["cantidad"] for x in res if x["bonificada"]) == sum(x[1] for x in v) else "DIFER"] += 1
            if r["regalada", "DIFER"] and sum(x["cantidad"] for x in res if x["bonificada"]) != sum(x[1] for x in v): print("DIFER", n, nom, v, [x["cantidad"] for x in res if x["bonificada"]])
            continue
        dif = max(abs(x["descuento_unitario"] - o[3] / o[1]) for x, o in zip(res, v))
        k = "igual" if dif == 0 else "1 Gs por unidad (redondeo hacia arriba)" if dif <= 1 else "DIFER"
        r["repartida", k] += 1
        if k == "DIFER": print("DIFER", n, nom, [(str(o[1]), str(o[2]), str(o[3]), str(x["descuento_unitario"])) for x, o in zip(res, v)][:4])
for k, n in sorted(r.items()): print(k, n)
