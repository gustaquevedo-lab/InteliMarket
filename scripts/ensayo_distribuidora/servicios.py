"""03-09: condición de venta, vencimiento y facturas de servicio contra la copia del legacy, en una base desechable.   servicios.sh
1) historia: importe y texto de los renglones de servicio, y vencimiento de la cuenta por cobrar de cada factura a crédito de 2026
2) las facturas de servicio reales de 2026 emitidas de nuevo por la ruta de la caja: total, IVA, vencimiento, cuenta por cobrar y asiento"""
import asyncio, collections, datetime, os, subprocess, sys, uuid
import pymysql
sys.path.insert(0, os.getcwd()); sys.path.insert(0, "scripts/migracion_casa_gonzalito")
import api.src.main  # noqa: F401
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from api.src.ruta_caja.router import create_service_invoice
from api.src.ruta_caja.schemas import ServiceInvoiceRequest
from sync_incremental import NS, textos_por_renglon
CID, TID = "00000000-0000-0000-0000-000000000010", "00000000-0000-0000-0000-000000000001"
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
mal = 0; u = lambda k: str(uuid.uuid5(NS, k))


def igual(que, a, b):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:400]} legacy/esperado {str(b)[:400]}")


def filas(sql): c.execute(sql); return c.fetchall()


async def main():
    global mal
    base = os.environ["DATABASE_URL"].rsplit("/", 1)[1]
    for vuelta in (1, 2):
        p = subprocess.run([sys.executable, "../sync_desde_copia.py", "--base=" + base, "--once=servicios", "--full"], capture_output=True, text=True)
        print("      ", next((l for l in p.stdout.splitlines() if "servicio" in l and "revisadas" in l), (p.stdout + p.stderr)[-600:]))
    if vuelta == 2: igual("segunda pasada no toca nada", " 0 renglones" in p.stdout, True)
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID) | p)
        # 1) historia
        leg = collections.defaultdict(list)
        for idf, num, monto, iid in filas("SELECT f.IDFACVENTAS, f.NUMFAC, f.MONTO, i.ID FROM fac_ventas f JOIN item_ventas i ON i.IDVENTAS=f.IDFACVENTAS WHERE f.IDTIPO_VENTA IN (4,6) AND i.IDPRODUCTOS IN ('991','992','994')"): leg[u(f"fac:{idf}")].append((int(num), int(monto)))
        textos = collections.defaultdict(list)
        for n, d in filas("SELECT NUMFAC, DETALLE FROM ventservicio ORDER BY ID"): textos[int(n or 0)].append((d or "").strip())
        nos = {str(r[0]): r[1:] for r in await q("SELECT s.id, sum(i.total)::bigint, count(*), array_agg(i.descripcion) FROM sales s JOIN sale_items i ON i.sale_id=s.id WHERE s.id = ANY(CAST(:i AS uuid[])) GROUP BY 1", i=list(leg))}
        igual("facturas de servicio con renglones", len(nos), len(leg))
        print('      ', [(leg[k], nos[k]) for k in leg if k in nos and nos[k][0] != leg[k][0][1]][:5]); igual("  suma de renglones = monto de la factura: distintas", sum(1 for k, v in leg.items() if k in nos and nos[k][0] != v[0][1]), 0)
        con = [k for k, v in leg.items() if any(t and t != "0" for t in textos[v[0][0]])]
        igual("  con texto en Columbia y sin texto acá", sum(1 for k in con if None in nos[k][2]), 0); print("       con texto:", len(con), "de", len(leg))
        nuestras = collections.defaultdict(set)
        for doc, cli, vto in await q("SELECT numero_documento, customer_id::text, fecha_vencimiento FROM accounts_receivable WHERE company_id=:c AND sale_id IS NULL AND fecha_emision >= '2026-01-01'"): nuestras[doc, cli].add(str(vto))
        ctas = filas("SELECT NUMERO, TRIM(IDCLIENTES), FECHA_VENCIMIENTO, DATEDIFF(FECHA_VENCIMIENTO, FECHA) FROM ctas_a_cobrar WHERE FECHA >= '2026-01-02'")
        falta = [x for x in ctas if (str(int(x[0])), u(f"cli:{x[1]}")) not in nuestras]; dist = [x for x in ctas if str(x[2]) not in nuestras.get((str(int(x[0])), u(f"cli:{x[1]}")), {str(x[2])})]
        igual("cuentas por cobrar de 2026 con otro vencimiento", len(dist), 0); print("       comparadas", len(ctas) - len(falta), "sin pareja", len(falta), "plazos del legacy", collections.Counter(x[3] for x in ctas).most_common(5), dist[:3], falta[:3])

        # 2) emitirlas de nuevo
        usuario = (await q("SELECT u.id FROM users u LIMIT 1")).scalar(); quien = dict(id=str(usuario), company_id=CID, tenant_id=TID, role="admin")
        facs = filas("SELECT f.IDFACVENTAS, TRIM(f.IDCLIENTE), f.IDTIPO_VENTA, f.MONTO, f.ID_CAJA, f.NUMFAC, f.FECHA FROM fac_ventas f WHERE f.IDTIPO_VENTA IN (4,6) AND f.FECHA >= '2026-01-01' ORDER BY 1")
        its = collections.defaultdict(list)
        for i, cant, pre, imp in filas(f"SELECT i.IDVENTAS, i.CANTIDAD, i.PRECVENTA, i.GRAV10, i.GRAV5 FROM item_ventas i WHERE i.IDVENTAS IN ({','.join(str(f[0]) for f in facs)})".replace("i.GRAV10, i.GRAV5", "IF(i.GRAV5>0,5,IF(i.GRAV10>0,10,IF(i.EXENTAS>0,0,10)))")): its[i].append((cant, pre, imp))
        vence = {int(n): d for n, d in filas("SELECT NUMERO, DATEDIFF(FECHA_VENCIMIENTO, FECHA) FROM ctas_a_cobrar WHERE FECHA >= '2026-01-01'")}
        from sqlalchemy import event
        @event.listens_for(db.bind.sync_engine, "handle_error")
        def _(ctx):
            if "aborted" not in str(ctx.original_exception): res["SQL", str(ctx.original_exception)[:200], str(ctx.statement)[:120]] += 1
        sid = str(uuid.uuid4())
        await q("INSERT INTO route_sessions (id, company_id, cobrador_id, fecha, estado, created_by) VALUES (:i, :c, :u, '2027-03-01', 'abierta', :u)", i=sid, u=usuario); await db.commit()
        hoy = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-3))).date()
        res, plazo, cuentas, esperado, malos = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter(), []
        for idf, cli, tipo, monto, caja, num, fecha in facs:
            if not its[idf]: print('       sin renglones en Columbia:', int(num), int(monto)); continue
            cond = "credito" if tipo == 6 else "contado"; monto = int(monto)
            tx = textos_por_renglon(textos[int(num)], len(its[idf]))
            try:
                r = await create_service_invoice(sid, ServiceInvoiceRequest(customer_id=u(f"cli:{cli}"), condicion=cond, items=[dict(descripcion=t or "Servicio", cantidad=a, precio_unitario=b, iva_tasa=g) for (a, b, g), t in zip(its[idf], tx)]), db, quien)
            except Exception as e:
                await db.rollback(); res[cond, "ERROR " + (str(getattr(e, "detail", "") or repr(e)))[:260]] += 1; continue
            res[cond, r["estado"]] += 1
            if r["total"] != monto: malos.append((num, r["total"], monto))
            ar = (await q("SELECT monto_original::bigint, fecha_vencimiento FROM accounts_receivable WHERE sale_id=:i", i=r["id"])).all()
            asi = (await q("SELECT a.codigo_legacy, (CASE WHEN g.tipo='debe' THEN g.monto ELSE 0 END)::bigint, (CASE WHEN g.tipo='haber' THEN g.monto ELSE 0 END)::bigint FROM general_ledger_entries g JOIN general_ledger_accounts a ON a.id=g.account_id WHERE g.doc_id::text=:i", i=r["id"])).all()
            if r["estado"] != "confirmado":
                mot = (await q("SELECT motivo, detalle->>'mensaje' FROM credit_approval_requests WHERE sale_id=:i ORDER BY 1 LIMIT 1", i=r["id"])).first()
                res["motivo", cond, str(mot)[:110]] += 1; mal += bool(ar or asi); continue
            if cond == "credito":
                if [int(x[0]) for x in ar] != [monto]: malos.append((num, "deuda", ar))
                else:
                    igual_v = (await q("SELECT fecha_vencimiento FROM sales WHERE id=:i", i=r["id"])).scalar() == ar[0][1]; res["vencimiento guardado en la factura", igual_v] += 1
                    plazo[(ar[0][1] - hoy).days, vence.get(int(num))] += 1
            elif ar: malos.append((num, "contado con deuda", ar))
            iva = sum((int(a * b) * 2 + 11) // 22 if g == 10 else (int(a * b) * 2 + 21) // 42 if g == 5 else 0 for a, b, g in its[idf])
            for k, d, h in asi: cuentas[cond, k] += d - h
            exenta = sum(int(a * b) for a, b, g in its[idf] if not g); esperado[cond, "3111"] -= exenta; esperado[cond, "3112"] -= monto - iva - exenta; esperado[cond, "1213"] -= iva; esperado[cond, "1127"] += monto
        print("      ", dict(res)); igual('no se pudieron emitir o quedaron retenidas', sum(n for k, n in res.items() if k[0] in ('contado', 'credito') and k[1] != 'confirmado'), 0); igual("facturas con total, deuda o condición distinta", len(malos), 0); print("      ", malos[:6])
        print("       (plazo nuestro, plazo de Columbia): facturas", dict(plazo)); igual("mismo plazo", sum(n for (a, b), n in plazo.items() if b is not None and a != b), 0); print("       a crédito sin cuenta por cobrar en Columbia:", [(int(f[5]), int(f[3]), str(f[6])) for f in facs if f[2] == 6 and int(f[5]) not in vence])
        igual("asientos por cuenta", {k: v for k, v in sorted(cuentas.items()) if v}, {k: v for k, v in sorted(esperado.items()) if v})
        tx = (await q("SELECT count(*) FILTER (WHERE i.descripcion IS NOT NULL), count(*) FROM sale_items i JOIN sales s ON s.id=i.sale_id WHERE s.route_session_id=:s", s=sid)).one(); igual("renglones con su texto", tx[0], tx[1])
        # cierre: se entrega lo cobrado al contado y el crédito queda en 1124, como la caja de Columbia
        from api.src.ruta_caja import service as caja
        contado = sum(int(f[3]) for f in facs if f[2] == 4); credito = sum(int(f[3]) for f in facs if f[2] == 6)
        liq = await caja.close_session(db, sid, contado, 0, 0, 0, 0, [], closed_by=str(usuario)); igual("lo que tiene que entregar la caja", int(liq.efectivo_esperado), contado)
        igual("diferencia de la caja", int(caja.diferencia_liquidacion(liq)), 0); print("       liquidación", liq.estado); lid = str(liq.id)
        otro = (await q("SELECT id::text FROM users WHERE id <> :u LIMIT 1", u=usuario)).scalar()
        if liq.estado == "pendiente": await caja.authorize_liquidation(db, lid, otro)
        saldo = {k: int(v) for k, v in await q("""SELECT a.codigo_legacy, sum(CASE WHEN g.tipo='debe' THEN g.monto ELSE -g.monto END) FROM general_ledger_entries g JOIN general_ledger_accounts a ON a.id=g.account_id
            WHERE g.doc_id::text = :l OR g.doc_id IN (SELECT id FROM sales WHERE route_session_id=:s) GROUP BY 1""", l=lid, s=sid)}
        print("       mayor después del cierre", saldo); igual("firmadas (1124) y en tránsito (1127) después del cierre", (saldo.get("1124", 0), saldo.get("1127", 0)), (credito, 0))
    print("COMPLETO" if not mal else f"DIFERENCIAS {mal}")

asyncio.run(main())
