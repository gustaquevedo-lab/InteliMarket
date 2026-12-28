"""03-16, 03-17, 03-19: las notas de credito reales de diciembre, rehechas por el servicio en una base desechable.   notas_credito.sh
1) el conector ata las notas a su factura; lo ya devuelto por producto es la suma de las notas con mercaderia del legacy
   (item_ventas.LUGAR no sirve de vara: en facturas viejas quedo corto y a veces suma los descuentos)
2) cada nota de diciembre se saca y se vuelve a hacer: monto, IVA, vendedor, cliente, deposito y existencia
3) sobre facturas con devolucion parcial: el saldo pasa, uno mas no"""
import asyncio, collections, math, os, subprocess, sys, time, uuid
import pymysql
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sync_incremental import NS  # el mismo id que usa el conector
import api.src.main  # registra todas las tablas
from api.src.returns.schemas import ReturnApprove, ReturnCreate
from api.src.returns.service import approve_return, create_return, get_returned_quantities
CID, DESDE = "00000000-0000-0000-0000-000000000010", "2026-12-01"
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True, cursorclass=pymysql.cursors.DictCursor); c = my.cursor()
mal = 0; TOL = 200; lejos = collections.defaultdict(list); u = lambda k, i: str(uuid.uuid5(NS, f"{k}:{i}")); ent = lambda x: int(round(float(x or 0)))


def leg(sql, *a): c.execute(sql, a); return c.fetchall()
def igual(que, a, b, ej=()):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:400]} legacy/esperado {str(b)[:400]}", *([] if a == b else [list(ej)[:4]]), flush=True)


async def main():
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID) | p)
        t = time.time(); p = subprocess.run([sys.executable, "../sync_desde_copia.py", "--base=" + os.environ["DATABASE_URL"].rsplit("/", 1)[1], "--once=notas"], capture_output=True, text=True)
        subprocess.run([sys.executable, "../sync_desde_copia.py", "--base=" + os.environ["DATABASE_URL"].rsplit("/", 1)[1], "--once=motivos_nc"], capture_output=True)  # toda la historia: la base modelo ya trae la marca de avance
        print("      ", [l for l in (p.stdout + p.stderr).splitlines() if "devoluciones" in l or "rror" in l][-4:], f"{time.time() - t:.0f} s")
        notas = leg("SELECT * FROM notacredito WHERE FECHA >= %s ORDER BY IDNOTACREDITO", DESDE)
        its = collections.defaultdict(list)
        for x in leg("SELECT i.* FROM itemnotacredito i JOIN notacredito n USING(IDNOTACREDITO) WHERE n.FECHA >= %s ORDER BY i.ID", DESDE): its[x["IDNOTACREDITO"]].append(x)
        im = {str(r[0]): (str(r[1]), r[2]) for r in await q("SELECT id, sale_id, es_descuento FROM returns WHERE company_id=:c AND fecha >= '2026-11-30'")}
        d = [n["IDNOTACREDITO"] for n in notas if im.get(u("nc", n["IDNOTACREDITO"])) != (u("fac", n["IDFACVENTA"]), bool(n["DESCUENTO"]))]
        igual(f"{len(notas)} notas de diciembre con su factura y la marca de descuento: distintas", len(d), 0, d)
        sin = {u("nc", x["i"]) for x in leg("SELECT n.IDNOTACREDITO i FROM notacredito n LEFT JOIN fac_ventas f ON f.IDFACVENTAS=n.IDFACVENTA WHERE f.IDFACVENTAS IS NULL")}
        d = [tuple(map(str, x[1:])) for x in await q("SELECT id, numero, fecha::date, total FROM returns WHERE company_id=:c AND sale_id IS NULL") if str(x[0]) not in sin]
        hay = {x["i"] for x in leg(f"SELECT IDNOTACREDITO i FROM notacredito WHERE IDNOTACREDITO IN ({','.join([x[0][2:] for x in d] or ['0'])})")}
        print("       borradas en el legacy:", [x[0] for x in d if int(x[0][2:]) not in hay]); d = [x for x in d if int(x[0][2:]) in hay]
        igual(f"notas de toda la historia sin factura (en el legacy son {len(sin)}): de mas", len(d), 0, d)

        fac = sorted({n["IDFACVENTA"] for n in notas}); lug = collections.Counter(); dev = collections.Counter()
        acred = {}; lista = ",".join(map(str, fac)); vend = {(x["f"], x["p"]): float(x["c"]) for x in leg(f"SELECT IDVENTAS f, TRIM(IDPRODUCTOS) p, SUM(CANTIDAD) c FROM item_ventas WHERE IDVENTAS IN ({lista}) GROUP BY 1,2")}
        for x in leg(f"SELECT n.IDFACVENTA f, TRIM(i.IDPRODUCTOS) p, SUM(i.CANTIDAD) c FROM notacredito n JOIN itemnotacredito i USING(IDNOTACREDITO) WHERE n.IDFACVENTA IN ({lista}) AND n.DESCUENTO=0 GROUP BY 1,2"):
            if (x["f"], x["p"]) not in vend or x["c"] > vend[x["f"], x["p"]]: print("       nota por mas de lo vendido:", x)
            acred[(x["f"], x["p"])] = x["c"]; lug[(u("fac", x["f"]), u("prod", x["p"]))] += min(float(x["c"]), vend.get((x["f"], x["p"]), 0))
        prod = {str(r[0]): str(r[1]) for r in await q("SELECT id, product_id FROM sale_items WHERE sale_id = ANY(CAST(:f AS uuid[]))", f=[u("fac", i) for i in fac])}
        for i in fac:
            for sid, n in (await get_returned_quantities(db, uuid.UUID(u("fac", i)))).items(): dev[(u("fac", i), prod[sid])] += float(n)
        d = {k: (dev[k], lug[k]) for k in dev.keys() | lug.keys() if dev[k] != lug[k]}
        igual(f"lo ya devuelto por producto en {len(fac)} facturas ({sum(lug.values())} unidades en el legacy): distintos", len(d), 0, d.items())

        ids = [u("nc", n["IDNOTACREDITO"]) for n in notas]
        await q("DELETE FROM return_items WHERE return_id = ANY(CAST(:i AS uuid[]))", i=ids); await q("DELETE FROM returns WHERE id = ANY(CAST(:i AS uuid[]))", i=ids)
        await q("UPDATE sales SET estado='completado' WHERE id = ANY(CAST(:f AS uuid[])) AND estado='devuelto'", f=[u("fac", i) for i in fac])
        # la copia es anterior a que el conector trajera el deposito de la factura; en la base real ya estan todas
        for x in leg(f"SELECT IDFACVENTAS f, IDDEPOSITO d FROM fac_ventas WHERE IDFACVENTAS IN ({lista})"): await q("UPDATE sales SET warehouse_id=:d WHERE id=:f AND warehouse_id IS NULL", f=u("fac", x["f"]), d=u("wh", x["d"] or 1))
        # idem el descuento del renglon (conector: sync_descuentos_actividad)
        await q("UPDATE sale_items i SET descuento_monto=v.d, total=v.t FROM unnest(CAST(:i AS uuid[]), CAST(:d AS numeric[]), CAST(:t AS numeric[])) v(id,d,t) WHERE i.id=v.id", **dict(zip("idt", map(list, zip(*[
            (u("item", x["ID"]), ent(x["DESCUENTO"] * x["CANTIDAD"]), ent(x["SUBTOTAL"])) for x in leg(f"SELECT ID, DESCUENTO, CANTIDAD, SUBTOTAL FROM item_ventas WHERE IDVENTAS IN ({lista}) AND DESCUENTO > 0")])))))
        renglon = collections.defaultdict(list)
        for r in await q("SELECT sale_id, product_id, id, cantidad, total FROM sale_items WHERE sale_id = ANY(CAST(:f AS uuid[]))", f=[u("fac", i) for i in fac]): renglon[str(r[0]), str(r[1])].append([str(r[2]), float(r[3]), float(r[4]) / float(r[3] or 1)])

        def elegir(f, y):
            """El renglon que elegiria quien hace la nota: mismo producto, mismo precio neto y con saldo."""
            l = min((l for l in renglon[u("fac", f), u("prod", y["IDPRODUCTOS"].strip())] if l[1] >= y["CANTIDAD"]), key=lambda l: abs(l[2] - y["PRECVENTA"] + y["DESCUENTO"]), default=None)
            if l: l[1] -= y["CANTIDAD"]
            return l and l[0]
        for n in leg(f"SELECT n.IDFACVENTA f, i.* FROM notacredito n JOIN itemnotacredito i USING(IDNOTACREDITO) WHERE n.IDFACVENTA IN ({lista}) AND n.DESCUENTO=0 AND n.FECHA < %s", DESDE): elegir(n["f"], n)
        await db.commit()
        usr = (await q("SELECT id FROM users LIMIT 1")).scalar(); espejo = {}; res, err, pasadas, dif, t = collections.Counter(), [], [], [], time.time()
        stock = lambda: q("SELECT COALESCE(sum(cantidad),0) FROM stock")
        antes = (await stock()).scalar(); entra = 0
        for n in notas:
            i, tipo = n["IDNOTACREDITO"], "descuento" if n["DESCUENTO"] else "mercaderia"; x = its[i]; tasas = {float(y["TSIVA"]) for y in x}
            datos = dict(company_id=CID, sale_id=u("fac", n["IDFACVENTA"]), motivo="otro", user_id=usr)
            lineas = [dict(sale_item_id=None if n["DESCUENTO"] else elegir(n["IDFACVENTA"], y), product_id=u("prod", y["IDPRODUCTOS"].strip()), descripcion=y["IDPRODUCTOS"], cantidad=y["CANTIDAD"], precio_unitario=ent(y["PRECVENTA"]), iva_tasa=y["TSIVA"]) for y in x]
            if n["DESCUENTO"] and len(tasas) == 1: datos.update(es_descuento=True, monto_descuento=ent(n["MONTO"]), iva_tasa_descuento=tasas.pop())
            else: datos.update(es_descuento=bool(n["DESCUENTO"]), items=lineas)
            try:
                r = await create_return(db, ReturnCreate(**datos)); r = await approve_return(db, str(r.id), ReturnApprove(aprobado_por=usr)); await db.commit()
            except ValueError as e:
                await db.rollback()
                de_mas = any(vend.get((n["IDFACVENTA"], y["IDPRODUCTOS"].strip()), 0) < float(acred.get((n["IDFACVENTA"], y["IDPRODUCTOS"].strip()), 0)) for y in x) or sum(ent(m["MONTO"]) for m in leg("SELECT MONTO FROM notacredito WHERE IDFACVENTA=%s", n["IDFACVENTA"])) > ent(leg("SELECT MONTO FROM fac_ventas WHERE IDFACVENTAS=%s", n["IDFACVENTA"])[0]["MONTO"])
                (pasadas if de_mas else err).append((i, tipo, str(e)[:160])); continue
            espejo[str(r.id)] = i
            res[(tipo, "con numero" if r.nota_credito_numero else r.nota_credito_error)] += 1; entra += 0 if n["DESCUENTO"] else sum(math.ceil(y["CANTIDAD"]) for y in x)  # la existencia es entera
            iva = lambda k: sum(ent(y["IMPUESTO"]) for y in x if float(y["TSIVA"]) == k)
            a = (int(r.total), str(r.vendedor_codigo or "").lstrip("0"), str(r.customer_id), str(r.warehouse_id)); b = (ent(n["MONTO"]), str(n["IDVENDEDOR"] or "").strip().lstrip("0"), u("cli", n["IDCLIENTE"].strip()), u("wh", n["IDDEPOSITO"]))
            if any(y["CANTIDAD"] % 1 for y in x) and abs(a[0] - b[0]) <= len(x): b = (a[0], *b[1:])  # kilos: 1 Gs hacia arriba
            if a != b or abs(int(r.iva_10) - iva(10)) > len(x) or abs(int(r.iva_5) - iva(5)) > len(x): dif.append((i, tipo, [tuple(map(str, z)) for z in await q("SELECT i.descripcion, i.cantidad, i.precio_unitario, i.total, s.cantidad, s.precio_unitario, s.descuento_monto, s.total FROM return_items i JOIN sale_items s ON s.id=i.sale_item_id WHERE i.return_id=:r", r=r.id)], [(p, w) for p, w in zip(a, b) if p != w], int(r.iva_10) - iva(10), int(r.iva_5) - iva(5)))
            res["iva identico" if (int(r.iva_10), int(r.iva_5)) == (iva(10), iva(5)) else "iva a menos de 1 Gs por renglon"] += 1
        print("      ", dict(res), f"{time.time() - t:.0f} s")
        print(f"       frenadas porque el legacy acredito mas de lo vendido: {len(pasadas)}", pasadas)
        igual(f"{len(notas)} notas rehechas: rechazadas sin razon", len(err), 0, err); igual("con monto, IVA, vendedor, cliente o deposito distinto", len(dif), 0, dif)
        igual("unidades que volvieron a la existencia", float((await stock()).scalar() - antes), float(entra))

        # 03-24: las mismas notas vistas por comisiones, metas, informes y libro de IVA: migradas contra hechas aca
        import datetime
        from api.src.commissions.service import get_monthly_commission_base
        from api.src.reports import service as rep
        from api.src.sales_targets.service import _real_sales as ventas_meta
        D, H = datetime.date(2026, 12, 1), datetime.date(2026, 12, 31)
        await q("UPDATE sales s SET fecha=v.fecha FROM unnest(CAST(:a AS uuid[]), CAST(:b AS text[])) m(a,b) JOIN sales v ON v.numero=m.b WHERE s.id=m.a", a=list(espejo), b=[f"NC{i}" for i in espejo.values()])
        igual("notas reflejadas en ventas", (await q("SELECT count(*) FROM sales WHERE id=ANY(CAST(:a AS uuid[])) AND tipo_comprobante='notacredito' AND timbrado='17090459'", a=list(espejo))).scalar(), len(espejo))

        async def vista():
            out = {}
            b = await get_monthly_commission_base(db, CID, "2026-12")
            for x in b["items"]: out[f"comision {x['vendedor_codigo']}"] = {k: v for k, v in x.items() if isinstance(v, int)}
            r = await rep.get_fiscal_rg90_ventas(db, CID, D, H); out["RG90"] = r["totales"]
            g = await rep.get_executive_sales_profitability(db, CID, D, H); out["gerencial"] = {k: v for k, v in g.items() if isinstance(v, (int, float))}
            out["por proveedor"] = {str(x.get("supplier_id") or x.get("proveedor")): x.get("total_ventas", x.get("total")) for x in await rep.get_sales_by_supplier(db, CID, D, H)}
            for v in list(b["items"]):
                m = await ventas_meta(db, CID, v["vendedor_codigo"], D, H, None); out[f"meta {v['vendedor_codigo']}"] = {"gs": float(m[0]), "unidades": float(m[1])}
            return out
        pone = lambda ids, e, col: q(f"UPDATE sales SET estado=:e WHERE {col}=ANY(CAST(:i AS {'uuid' if col == 'id' else 'text'}[]))", i=list(ids), e=e)
        migr = [f"NC{i}" for i in espejo.values()]
        await pone(espejo, "anulado", "id"); vm = await vista(); await pone(espejo, "completado", "id"); await pone(migr, "anulado", "numero"); vp = await vista()
        for k in vm: 
            for c2, val in vm[k].items():
                if isinstance(val, (int, float)): lejos[k.split()[0]].append((abs(float(vp.get(k, {}).get(c2) or 0) - float(val)), k, c2, val, vp.get(k, {}).get(c2)))
        for grupo, l in lejos.items():
            l.sort(key=lambda x: -x[0]); print(f"       {grupo}: {len(l)} cifras, {sum(x[0] == 0 for x in l)} identicas, la mas lejana {l[0]}")
            igual(f"{grupo}: cifras a mas de {TOL} Gs", sum(x[0] > TOL for x in l), 0, l)
        await pone(migr, "completado", "numero"); await db.rollback()

        # PARESA: la nota propia sale en el archivo de la caja que la rindio
        from api.src.paresa.service import PROVEEDOR_PARESA, generate_venta_txt
        nid, lineas = (await q(f"SELECT s.id, count(*) FROM sales s JOIN sale_items i ON i.sale_id=s.id JOIN products p ON p.id=i.product_id JOIN suppliers sup ON sup.id=p.supplier_id WHERE s.id=ANY(CAST(:a AS uuid[])) AND NOT COALESCE(s.es_descuento,false) AND p.unidades_por_caja>0 AND p.tipo<>'servicio' AND {PROVEEDOR_PARESA} GROUP BY 1 ORDER BY 2 DESC LIMIT 1", a=list(espejo))).one()
        ses, dia = (await q("SELECT id, COALESCE((closed_at AT TIME ZONE 'America/Asuncion')::date, fecha) FROM route_sessions WHERE company_id=:c AND estado='cerrada' AND legacy_caja_id IS NOT NULL ORDER BY fecha DESC LIMIT 1")).one()
        await q("UPDATE returns SET route_session_id=NULL WHERE id=ANY(CAST(:a AS uuid[]))", a=list(espejo)); a0 = await generate_venta_txt(db, CID, dia); await q("UPDATE returns SET route_session_id=:s WHERE id=:n", s=ses, n=nid); a1 = await generate_venta_txt(db, CID, dia)
        igual("PARESA: renglones de la nota en su caja", a1["filas"] - a0["filas"], lineas); await db.rollback()

        dias = {r["i"]: r["d"] for r in leg("SELECT n.IDNOTACREDITO i, DATEDIFF(n.FECHA, f.FECHA) d FROM notacredito n JOIN fac_ventas f ON f.IDFACVENTAS=n.IDFACVENTA WHERE n.FECHA >= %s", DESDE)}
        print(f"       pasadas las 48 horas: {sum(v > 2 for v in dias.values())}; de mas de 30 dias: {sum(v > 30 for v in dias.values())}; la mas vieja: {max(dias.values())} dias")
        sobra = paso = prueba = tope = 0
        for i in fac:
            f = u("fac", i); ya = await get_returned_quantities(db, uuid.UUID(f)); lin = (await q("SELECT id, product_id, cantidad, precio_unitario, iva_tasa FROM sale_items WHERE sale_id=:f", f=f)).all()
            l = next((l for l in lin if 0 < ya.get(str(l[0]), 0) < l[2]), None)
            if not l: continue
            prueba += 1; resta = l[2] - ya[str(l[0])]
            for cant in (resta + 1, resta):
                try:
                    await create_return(db, ReturnCreate(company_id=CID, sale_id=f, motivo="otro", items=[dict(sale_item_id=l[0], product_id=l[1], cantidad=cant, precio_unitario=l[3], iva_tasa=l[4])])); sobra += cant > resta; paso += cant == resta
                except ValueError as e:
                    if cant == resta and "supera el total" in str(e) and any(n["IDFACVENTA"] == i and n["DESCUENTO"] for n in leg("SELECT IDFACVENTA, DESCUENTO FROM notacredito WHERE IDFACVENTA=%s", i)): tope += 1
                    elif cant == resta: print("       no paso el saldo:", i, str(e)[:200])
                await db.rollback()
            if prueba == 150: break
        igual(f"{prueba} facturas con devolucion parcial: una unidad de mas, aceptadas", sobra, 0); igual(f"el saldo justo, aceptadas ({tope} no entran porque ya se desconto parte del monto)", paso, prueba - tope)
    print("COMPLETO" if not mal else f"{mal} DIFERENCIAS")
asyncio.run(main())
