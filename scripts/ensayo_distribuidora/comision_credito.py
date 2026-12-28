"""10-19 y 10-20 en la copia: el crédito vencido de más de 60 días se descuenta una sola vez y vuelve al cobrarse. Escribe en la base."""
import asyncio, os, sys
sys.path.insert(0, os.getcwd())
import api.src.main  # noqa: F401
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from api.src.commissions import service as s
CID = "00000000-0000-0000-0000-000000000010"; mal = 0


def bien(q, ok):
    global mal; mal += not ok; print("OK   " if ok else "FALLA", q)


async def main():
    ses = async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]))
    async with ses() as db:
        sql = lambda q, **k: db.execute(text(q), k)
        reglas = (await sql("SELECT count(*) FROM commission_rules")).scalar()
        # lo esperado, calculado aparte: saldo vencido sin su IVA, por factura
        esp = (await sql("""SELECT count(*), sum(ceil(ar.saldo_pendiente * (v.total - v.iva_10 - v.iva_5) / v.total)) FROM accounts_receivable ar
            JOIN sales v ON v.factura_numero = ar.numero_documento AND v.customer_id = ar.customer_id AND v.tipo_comprobante = 'factura'
            WHERE ar.saldo_pendiente > 0 AND ar.fecha_vencimiento <= '2026-09-01' AND ar.estado IN ('pendiente','parcial') AND trim(v.vendedor_codigo) NOT IN ('4059', '')""")).first()
        base = await s.get_monthly_commission_base(db, CID, "2026-10")
        en_lista = sum(len(v) for v in (await s._ajustes_credito(db, CID, __import__("datetime").date(2026, 9, 1))).values())
        print("vencidas al 1/9:", esp[0], int(esp[1]), "| tomadas por la función:", en_lista, "| de vendedores con venta en octubre:", base["total_descuento_credito_mora_gs"])
        bien("toma todas las vencidas", en_lista == esp[0])
        ven = max(base["items"], key=lambda i: len([a for a in i["ajustes_credito"]]))["vendedor_codigo"]
        rep = (await sql("SELECT id FROM sales_reps WHERE company_id = :c AND trim(funcionario_codigo) = :v LIMIT 1", c=CID, v=ven)).scalar()
        await sql("""INSERT INTO sales_rep_compensation_config (id, company_id, sales_rep_id, comision_base_pct, movilidad_base_gs, activo)
                     SELECT gen_random_uuid(), :c, :r, 1, 0, true WHERE NOT EXISTS (SELECT 1 FROM sales_rep_compensation_config WHERE sales_rep_id = :r AND activo)""", c=CID, r=rep)
        it = lambda r: next(i for i in r["items"] if i["vendedor_codigo"] == ven)
        sim = lambda ym: s.simulate_monthly_settlements(db, CID, ym, modo="simulacion_reglas_agosto", persist=True)
        o, n = it(await sim("2026-10")), it(await sim("2026-11"))
        print("vendedor", ven, "octubre descuenta", o["facturas_mora_cnt"], o["descuento_credito_mora_gs"], "| noviembre sin aprobar octubre", n["facturas_mora_cnt"], n["descuento_credito_mora_gs"])
        bien("base = neta menos vencido", o["base_comisionable_gs"] == o["venta_neta_sin_iva_gs"] - o["descuento_credito_mora_gs"] and o["descuento_credito_mora_gs"] > 0)
        uid = (await sql("SELECT id FROM users LIMIT 1")).scalar()
        await s.approve_monthly_settlement(db, CID, o["settlement_id"], str(uid), True)
        hechos = (await sql("SELECT count(*), sum(monto_ajuste_gs) FROM commission_credit_adjustments WHERE settlement_id = :i", i=o["settlement_id"])).first()
        bien("al aprobar quedan escritas las facturas descontadas", (hechos[0], int(hechos[1])) == (o["facturas_mora_cnt"], o["descuento_credito_mora_gs"]))
        sp = await db.begin_nested()
        try: await s.approve_monthly_settlement(db, CID, n["settlement_id"], str(uid), True); bien("la simulación vieja de noviembre no se aprueba", False)
        except ValueError as e: bien(f"la simulación vieja de noviembre no se aprueba: {e}", True)
        await sp.rollback()
        n2 = it(await sim("2026-11"))
        bien("noviembre recalculado no repite las de octubre", n2["descuento_credito_mora_gs"] == n["descuento_credito_mora_gs"] - o["descuento_credito_mora_gs"])
        a = o["ajustes_credito"][0]
        await sql("UPDATE accounts_receivable SET saldo_pendiente = 0, estado = 'pagado' WHERE id = CAST(:i AS uuid)", i=a["receivable_id"])
        n3 = it(await sim("2026-11")); bien(f"cobrada la {a['numero']}, vuelve a la base", n3["reintegro_credito_cobrado_gs"] == a["monto_gs"] and n3["base_comisionable_gs"] == n2["base_comisionable_gs"] + a["monto_gs"])
        await s.approve_monthly_settlement(db, CID, n3["settlement_id"], str(uid), True)
        d = it(await sim("2026-12")); bien("y no vuelve dos veces", d["reintegro_credito_cobrado_gs"] == 0)
        bien("ningún cálculo creó reglas", (await sql("SELECT count(*) FROM commission_rules")).scalar() == reglas)
        await db.rollback()
        print("CON FALLAS" if mal else "COMPLETO (deshecho)")
asyncio.run(main())
