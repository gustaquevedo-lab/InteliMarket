"""01-23, 01-24 y 01-25: ventas y motivos reales de diciembre cargados como del celular; el informe del dia contra lo que marco Columbia.   cobertura.sh
Columbia guarda los no visitados (CODIPROD=-1, CAN=99) con la fecha del dia, al importar: no se entera de lo que se vende despues."""
import asyncio, collections, os, sys, uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
import pymysql
sys.path.insert(0, os.getcwd()); sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
os.environ.update(JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", SUELDOK_API_KEY="")
import api.src.main  # noqa: F401
from api.src.inteliforce import service as s
from api.src.sales_orders.models import SalesOrder
from api.src.sales_targets.models import SalesRep
from sync_incremental import NS
from zoneinfo import ZoneInfo
CID, PY = "00000000-0000-0000-0000-000000000010", ZoneInfo("America/Asuncion"); mal = 0
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
q = lambda x: (c.execute(x), c.fetchall())[1]
uid = lambda k: str(uuid.uuid5(NS, f"cli:{k}"))


def igual(que, a, b):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, (str(a)[:60] if a == b else f"InteliMarket {str(a)[:500]} esperado {str(b)[:500]}"), flush=True)


def num(x):
    try: return float(x)
    except (TypeError, ValueError): return 0.0


async def main():
    ped, mot, falta, fechas = collections.OrderedDict(), {}, collections.defaultdict(set), set()
    for ref, k, v, f, p, n, sub, fin, lat, lon, dist in q("SELECT REF,TRIM(CODICLIE),TRIM(CODIFUNC),DATE(FECHA),TRIM(CODIPROD),CAN,SUBTOTAL,FECFIN,LAT,LON,DISTANCE FROM vpedidos WHERE FECHA>='2026-12-12'"):
        fechas.add(f)
        if p == "-1" and n == 99: falta[f, v].add(k); continue
        try: cuando = datetime.strptime(str(fin), "%Y%m%d%H%M%S").replace(tzinfo=PY)
        except ValueError: cuando = datetime(f.year, f.month, f.day, 12, tzinfo=PY)
        if p == "-1": mot[ref, k, v] = (cuando, int(n)); continue
        d = ped.setdefault((ref, k, v), dict(cuando=cuando, total=0, lat=num(lat), lon=num(lon), dist=dist)); d["total"] += int(sub or 0)
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        reps = {r.funcionario_codigo: r for r in (await db.execute(select(SalesRep).where(SalesRep.company_id == uuid.UUID(CID), SalesRep.activo))).scalars()}
        cli = {str(r[0]): (r[1], r[2]) for r in await db.execute(text("SELECT id, latitud, longitud FROM customers WHERE company_id=:c"), {"c": CID})}
        await db.execute(text("DELETE FROM sales_orders WHERE origen='inteliforce'")); await db.execute(text("DELETE FROM inteliforce_visits")); await db.commit()
        # 01-24: cliente sin ubicacion
        n, comp, gps, lej = collections.Counter(), [], {}, []
        for (ref, k, v), d in ped.items():
            if v not in reps or uid(k) not in cli: n["pedidos sin vendedor activo o cliente"] += 1; continue
            tiene = bool(d["lat"] and d["lon"]); dm = await s.ubicar_pedido(db, CID, uid(k), d["lat"], d["lon"], 10) if tiene else None
            db.add(SalesOrder(numero=f"E{len(gps):07d}", company_id=uuid.UUID(CID), customer_id=uuid.UUID(uid(k)), fecha=d["cuando"], total=d["total"], subtotal=d["total"], estado="borrador", origen="inteliforce", vendedor_codigo=v,
                              latitud=d["lat"] if tiene else None, longitud=d["lon"] if tiene else None, distancia_m=dm, client_op_id=ref + k))
            gps[ref, k] = 1; n["pedidos"] += 1; n["con GPS" if tiene else "sin GPS"] += 1
            if dm is not None and num(d["dist"]): comp.append((dm, int(num(d["dist"])))); lej.append((k, d["lat"], d["lon"], [float(x) for x in cli[uid(k)] if x], dm, int(num(d["dist"]))))
        for (ref, k, v), (cuando, m) in mot.items():
            if v not in reps or uid(k) not in cli: continue
            vis = (await s.checkin(db, CID, reps[v], uid(k), None, None, None, offline_at=cuando, client_op_id=ref + k))["visit_id"]
            try: await s.checkout(db, vis, reps[v], None, None, None, "sin_pedido", motivo_codigo=m, offline_at=cuando); n["motivos"] += 1
            except ValueError: n["motivo desconocido"] += 1
        await db.commit(); print("      ", dict(n))
        # la distancia de Columbia es plana, 97.723 m por grado: la real va de 0,95 a 1,15 veces la suya
        # la suya queda escrita con la ubicacion que tenia el cliente ese dia: solo se compara donde su cuenta, rehecha con la de hoy, da lo mismo
        plana = lambda k, la, lo: round((((abs(la) - abs(leg[k][0])) ** 2 + (abs(lo) - abs(leg[k][1])) ** 2) ** .5) * 97723)
        leg = {k: (num(a), num(b)) for k, a, b in q("SELECT TRIM(IDCLIENTES),LAT,LON FROM clientes")}
        movidos = [x for x in lej if abs(plana(*x[:3]) - x[5]) > 5]; comp = [x[4:] for x in lej if abs(plana(*x[:3]) - x[5]) <= 5]
        print("       el cliente cambio de ubicacion despues del pedido:", len(movidos), "pedidos")
        cerca = sum(abs(a - b) <= 30 or .93 <= a / b <= 1.17 for a, b in comp)
        ig = lambda x: abs(x[0] - x[1]) <= 50 or .93 <= x[0] / x[1] <= 1.17
        mis = [x[4:] for x in lej if x not in movidos and cli[uid(x[0])][0] is not None and leg[x[0]][0] and s._haversine_m(float(cli[uid(x[0])][0]), float(cli[uid(x[0])][1]), -abs(leg[x[0]][0]), -abs(leg[x[0]][1])) < 20]
        igual(f"distancia igual a la de Columbia donde el cliente tiene la misma ubicacion ({len(mis)} pedidos): distintas", len([x for x in mis if not ig(x)]), 0)
        print(f"       distancia: {len(comp)} pedidos comparables, {cerca} coinciden ({100 * cerca / len(comp):.1f} %); a mas de 500 m: nuestros {sum(a > 500 for a, _ in comp)}, Columbia {sum(b > 500 for _, b in comp)}")
        [print("       ", x) for x in [y for y in lej if y not in movidos and not (abs(y[4] - y[5]) <= 30 or .93 <= y[4] / y[5] <= 1.17)][:12]]
        cods = {str(r[0]): r[1] for r in await db.execute(text("SELECT id, codigo_legacy FROM customers WHERE company_id=:c"), {"c": CID})}
        orden = sorted(fechas); t, ej, clases = collections.Counter(), [], collections.Counter()
        dias, inact = collections.defaultdict(int), {k for k, in q("SELECT TRIM(IDCLIENTES) FROM clientes WHERE INACTIVO<>0")}
        for v, k, d in q("SELECT TRIM(r.IDFUNCIONARIO),TRIM(i.IDCLIENTE),r.DIAS FROM iten_rutas i JOIN rutas r ON r.ID=i.IDRUTA"): dias[str(v), k] |= int(d or 0)
        vende = collections.defaultdict(set)
        for (_, k, v), d in ped.items(): vende[v, k].add(d["cuando"].date())
        def clase(f, v, k):
            if k in inact: return "cliente hoy inactivo"
            if not dias[v, k]: return "hoy no esta en ninguna ruta del vendedor"
            if not dias[v, k] >> f.weekday() & 1: return "hoy su ruta es de otro dia"
            return "vendido en dias vecinos" if any(abs((x - f).days) <= 3 for x in vende[v, k]) else "es de la ruta de hoy"
        for f in orden:
            filas = {r["vendedor_codigo"]: r for r in await s.reporte_diario(db, CID, f)}
            for v, r in filas.items():
                det = await s.reporte_diario_clientes(db, CID, uuid.UUID(r["sales_rep_id"]), f)
                e = collections.Counter(x["estado"] for x in det)
                if (len(det), e["pedido"], e["no_visitado"], round(sum(x["total_gs"] for x in det))) != (r["clientes_dia"], r["clientes_con_pedido"], r["no_visitados"], r["total_gs"]): t["resumen distinto del detalle"] += 1
                reales = {k: x for k, x in ((a, d) for a, d in ped.items() if a[2] == v and d["cuando"].date() == f and uid(a[1]) in cli)}
                if (len({a[1] for a in reales}), len(reales), sum(d["total"] for d in reales.values())) != (r["clientes_con_pedido"], r["pedidos"], r["total_gs"]): t["ventas distintas de las reales"] += 1
                hs = [d["cuando"] for d in reales.values()] + [w for (_, a, b), (w, _) in mot.items() if b == v and w.date() == f and uid(a) in cli]
                if hs and (r["primera"], r["ultima"]) != (min(hs), max(hs)): t["horarios distintos"] += 1
                t["vendedor-dia"] += 1
                if (f, v) not in falta: t["Columbia no marco la ruta"] += 1; continue
                a, b = {x["codigo"] for x in det if x["estado"] == "no_visitado"}, falta[f, v]
                con = {x["codigo"] for x in det if x["estado"] != "no_visitado"}
                t["vendedor-dia comparados"] += 1; t["iguales"] += a == b; t["en los dos"] += len(a & b); t["solo nuestros"] += len(a - b); t["solo Columbia"] += len(b - a); [clases.update([clase(f, v, k)]) for k in (b - a) - con]; [clases.update(["nuestro: " + clase(f, v, k)]) for k in a - b]; t["  de esos, atendidos ese dia"] += len((b - a) & con)
                if a != b: ej.append((str(f), v, "nuestros", len(a), "Columbia", len(b), "comunes", len(a & b)))
        print("       ", dict(t)); print("       ", dict(clases)); [print("       ", x) for x in sorted(ej, key=lambda x: x[7] - x[5])[-6:]]
        igual("resumen igual a su detalle", t["resumen distinto del detalle"], 0); igual("clientes, pedidos y montos iguales a los reales", t["ventas distintas de las reales"], 0); igual("primera y ultima hora iguales a las reales", t["horarios distintos"], 0)
        # la foto queda fija aunque la ruta cambie
        f = orden[-1]; antes = await s.reporte_diario(db, CID, f); g = await s.guardar_ruta_del_dia(db, CID, f); await db.commit()
        igual("con la foto, el mismo informe", await s.reporte_diario(db, CID, f), antes); igual("la segunda foto no cambia nada", await s.guardar_ruta_del_dia(db, CID, f), 0)
        await db.execute(text("DELETE FROM route_customers")); await db.commit()
        igual(f"sin clientes en las rutas, el dia guardado sigue igual ({g} vendedores)", await s.reporte_diario(db, CID, f), antes)
        # ubicacion
        k = str((await db.execute(text("SELECT id FROM customers WHERE company_id=:c AND latitud IS NULL LIMIT 1"), {"c": CID})).scalar())
        igual("poca precision: no se la pone al cliente", (await s.ubicar_pedido(db, CID, k, -22.55, -55.73, 900), await s._get_customer_coords(db, k)), (None, None))
        igual("sin GPS: nada", await s.ubicar_pedido(db, CID, k, None, None, None), None)
        await s.ubicar_pedido(db, CID, k, -22.55, -55.73, 12); igual("cliente sin ubicacion: toma la del pedido", await s._get_customer_coords(db, k), (-22.55, -55.73))
        igual("el siguiente pedido mide la distancia y no la pisa", (await s.ubicar_pedido(db, CID, k, -22.56, -55.73, 12), await s._get_customer_coords(db, k)), (1112, (-22.55, -55.73)))
    print("COMPLETO" if not mal else f"CON DIFERENCIAS: {mal}")

asyncio.run(main())
