"""01-22: los motivos de no venta reales de octubre a diciembre, cargados como visitas del celular, contra el legacy.   no_venta.sh"""
import asyncio, collections, os, sys, uuid
from datetime import datetime
import pymysql
sys.path.insert(0, os.getcwd()); sys.path.insert(0, "scripts/migracion_casa_gonzalito")
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
os.environ.update(JWT_SECRET_KEY="ensayo-" + "x" * 40, APP_SECRET_KEY="ensayo-" + "y" * 40, REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", SUELDOK_API_KEY="")
import api.src.main  # noqa: F401
from api.src.inteliforce import service as s
from api.src.sales_targets.models import SalesRep
from sync_incremental import NS
CID = "00000000-0000-0000-0000-000000000010"
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor(); mal = 0


def igual(que, a, b):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:600]} legacy/esperado {str(b)[:600]}", flush=True)


async def main():
    c.execute("SELECT CODIGO, CONCEPTO FROM palmconcept"); cat = {int(k): v.strip() for k, v in c.fetchall()}
    c.execute("SELECT DISTINCT REF, CODICLIE, CODIFUNC, FECHA, CAN, FECFIN FROM vpedidos WHERE CODIPROD='-1' AND FECHA>='2026-10-01' AND CAN<>99"); filas = c.fetchall()
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        reps = {r.funcionario_codigo: r for r in (await db.execute(select(SalesRep).where(SalesRep.company_id == uuid.UUID(CID)))).scalars()}
        existe = {str(r[0]) for r in await db.execute(text("SELECT id FROM customers WHERE company_id=:c"), {"c": CID})}
        igual("catalogo", {m["codigo"]: m["concepto"] for m in await s.get_motivos_no_venta(db, CID)}, cat)
        esperado, fuera, sin_motivo, rechazos = collections.Counter(), collections.Counter(), 0, collections.Counter()
        for ref, cli, fun, fecha, can, fin in filas:
            k = str(uuid.uuid5(NS, f"cli:{(cli or '').strip()}")); rep = reps.get((fun or "").strip())
            if not rep or k not in existe: fuera["sin vendedor" if not rep else "sin cliente"] += 1; continue
            try: cuando = datetime.strptime(str(fin), "%Y%m%d%H%M%S").replace(year=fecha.year, month=fecha.month, day=fecha.day)
            except ValueError: cuando = datetime(fecha.year, fecha.month, fecha.day, 12)
            cuando = cuando.replace(tzinfo=s.PY_TZ if hasattr(s, "PY_TZ") else __import__("zoneinfo").ZoneInfo("America/Asuncion"))
            v = (await s.checkin(db, CID, rep, k, None, None, None, offline_at=cuando, client_op_id=f"{ref}|{cli}|{can}"))["visit_id"]
            try: await s.checkout(db, v, rep, None, None, None, "sin_pedido", offline_at=cuando)
            except ValueError: sin_motivo += 1
            try: await s.checkout(db, v, rep, None, None, None, "sin_pedido", motivo_codigo=int(can), offline_at=cuando)
            except ValueError: rechazos[can] += 1; continue
            esperado[(str(fecha), rep.funcionario_codigo, cat[can])] += 1
        n = sum(esperado.values()); igual("cerrar sin motivo: rechazado siempre", sin_motivo, n + sum(rechazos.values()))
        print("      ", len(filas), "motivos del legacy;", n, "cargados;", dict(fuera), "codigos fuera del catalogo", dict(rechazos))
        real, visitas = collections.Counter(), 0
        for f in sorted({k[0] for k in esperado}):
            for r in await s.reporte_diario(db, CID, datetime.strptime(f, "%Y-%m-%d").date()):
                visitas += r["sin_pedido"]
                for m, x in r["motivos"].items(): real[(f, r["vendedor_codigo"], m)] += x
        dif = {k: (real[k], esperado[k]) for k in real | esperado if real[k] != esperado[k]}
        igual(f"informe por dia, vendedor y motivo ({len(esperado)} renglones, {len({k[0] for k in esperado})} dias): distintos", dif, {})
        igual("visitas sin pedido", visitas, n); tot = collections.Counter()
        for k, x in real.items(): tot[k[2]] += x
        print("      ", dict(tot))
    print("COMPLETO" if not mal else f"CON DIFERENCIAS: {mal}")

asyncio.run(main())
