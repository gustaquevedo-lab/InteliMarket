"""Un solo libro: las operaciones propias asientan en general_ledger_entries (sobre SQLite en memoria)."""
import asyncio
import uuid
from datetime import date
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from api.src.integrated_finance import libro

EMPRESA = "00000000-0000-0000-0000-000000000010"

ROLES = {
    "efectivo": "1115", "cheques_al_dia": "1116", "cheques_a_plazo": "1121", "pagares": "1122",
    "factura_firmada": "1124", "cheques_devueltos": "1125", "mercaderias_en_transito_ventas": "1127",
    "sobrante-faltante": "1131", "mercaderias_exentas": "1211", "mercaderias_gravadas": "1212", "iva": "1213",
    "ventas_mercaderias_exentas": "3111", "ventas_mercaderias_gravadas": "3112",
    "costo_de_ventas_exentas": "4232", "costo_de_ventas_gravadas": "4233", "cobros_facturas": "1124",
    "cobros_cheques_a_plazo": "1121", "cobros_cheques_devueltos": "1125", "cobros_pagares": "1122",
    "sueldos_y_jornales": "4222", "ips": "2141", "anticipos_personales": "0",
}
PLAN = set(ROLES.values()) - {"0"} | {"11117", "2116", "4101", "4301"}

TABLAS = """
accounting_role_mappings(company_id, role_key, account_code)
general_ledger_accounts(id, company_id, codigo_legacy, sector, subrubro)
general_ledger_entries(id, company_id, account_id, numero_documento, fecha, fecha_doc, concepto, monto, tipo,
    origen_legacy, grupo_comprobante, doc_tipo, doc_id, doc_linea, created_at)
accounting_pending(company_id, doc_tipo, doc_id, motivo, PRIMARY KEY (company_id, doc_tipo, doc_id))
accounting_periods(company_id, anio, mes, estado)
account_plans(company_id, codigo, nombre)
sales(id, company_id, numero, fecha, condicion, moneda, total, iva_10, iva_5, base_exenta, route_session_id,
    trip_id, estado, tipo_comprobante)
sale_items(id, sale_id, cantidad, costo_unitario, iva_tasa)
sale_payments(sale_id, forma_pago)
accounts_receivable(id, sale_id, tipo, estado, monto_original, created_at)
returns(id, company_id, numero, aplicar_a_sale_id, sale_id, total, iva_10, iva_5, es_descuento, estado, fecha_aprobacion, route_session_id)
return_items(return_id, sale_item_id, product_id, cantidad, total, iva_tasa)
receivable_payments(id, company_id, numero_recibo, fecha, forma_pago, monto_total, monto_retencion,
    bank_account_id, cheque_id, anulado, route_session_id)
supplier_invoice_payments(id, invoice_id, payment_method, monto, moneda, fecha_pago, bank_account_id, route_session_id)
supplier_invoices(id, company_id, supplier_id, numero_factura, fecha_emision, fecha_recepcion, total, iva_10, iva_5, moneda,
    receipt_id, estado, asiento_lineas)
suppliers(id, cuenta_contable)
purchase_receipt_items(receipt_id, product_id, cantidad_recibida, costo_unitario)
inventory_movements(referencia_id, product_id, tipo, costo_unitario)
products(id, tipo, iva_tasa, cuenta_servicio, costo_promedio)
bank_accounts(id, company_id, account_code)
bank_deposits(id, company_id, fecha, referencia, bank_account_id, monto_efectivo, monto_menudo, monto_cheques)
route_sessions(id, company_id, fecha, legacy_caja_id, closed_at)
route_liquidations(id, route_session_id, cheques_declarado, efectivo_declarado, efectivo_esperado, estado)
route_liquidation_items(liquidation_id, tipo, monto, account_code, vencimiento)
check_events(id, check_id, estado_anterior, estado_nuevo, motivo, created_at)
checks(id, company_id, numero, monto, tipo, es_diferido, bank_deposit_id)
"""


def nuevo() -> str:
    return str(uuid.uuid4())


async def _insert(db, tabla, **v):
    await db.execute(text(f"INSERT INTO {tabla} ({', '.join(v)}) VALUES ({', '.join(':' + k for k in v)})"), v)


def correr(prueba, con_roles=True):
    async def _run():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as c:
            for t in TABLAS.replace("\n    ", " ").strip().split("\n"):
                await c.execute(text(f"CREATE TABLE {t.replace('(', ' (', 1)}"))
        async with AsyncSession(engine) as db:
            if con_roles:
                for k, v in ROLES.items():
                    await _insert(db, "accounting_role_mappings", company_id=EMPRESA, role_key=k, account_code=v)
            for code in PLAN:
                await _insert(db, "general_ledger_accounts", id=f"acc-{code}", company_id=EMPRESA, codigo_legacy=code, sector=code)
            await prueba(db)
        await engine.dispose()

    asyncio.run(_run())


async def saldos(db, doc_tipo=None) -> dict:
    """cuenta -> debe - haber."""
    rows = (await db.execute(text(
        """SELECT a.codigo_legacy, SUM(CASE WHEN e.tipo = 'debe' THEN e.monto ELSE -e.monto END)
           FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id = e.account_id
           WHERE :t IS NULL OR e.doc_tipo = :t GROUP BY 1"""), {"t": doc_tipo})).fetchall()
    return {k: int(v) for k, v in rows if v}


async def venta(db, total=110000, iva=10000, condicion="contado", sesion=None, sid=None, **extra):
    sid = sid or nuevo()
    await _insert(db, "sales", id=sid, company_id=EMPRESA, numero="001-001-1", fecha="2026-12-10", condicion=condicion,
                  moneda="PYG", total=total, iva_10=iva, iva_5=0, base_exenta=0, route_session_id=sesion,
                  estado="confirmado", tipo_comprobante="factura", **extra)
    await _insert(db, "sale_items", sale_id=sid, cantidad=3, costo_unitario=20000, iva_tasa=10)
    return sid


def test_venta_en_reparto_va_a_transito_y_no_se_duplica():
    async def p(db):
        sid = await venta(db, sesion=nuevo())
        assert await libro.asentar_venta(db, sid) is True
        assert await libro.asentar_venta(db, sid) is False
        assert await saldos(db) == {"1127": 110000, "3112": -100000, "1213": -10000, "4233": 60000, "1212": -60000}
        origen = (await db.execute(text("SELECT DISTINCT origen_legacy FROM general_ledger_entries"))).scalars().all()
        assert origen == ["intelimarket"]

    correr(p)


def test_lo_migrado_no_se_vuelve_a_asentar():
    async def p(db):
        sid = await venta(db, sid=str(uuid.uuid5(uuid.NAMESPACE_URL, "venta:1")))
        assert await libro.asentar_venta(db, sid) is False
        assert await saldos(db) == {}

    correr(p)


def test_empresa_sin_roles_no_cambia():
    async def p(db):
        sid = await venta(db)
        assert await libro.asentar_venta(db, sid) is None
        assert await saldos(db) == {}

    correr(p, con_roles=False)


def test_falta_de_cuenta_queda_pendiente_y_no_graba_nada():
    async def p(db):
        pago = nuevo()
        await _insert(db, "receivable_payments", id=pago, company_id=EMPRESA, numero_recibo="R1", fecha="2026-12-10",
                      forma_pago="tarjeta", monto_total=5000, monto_retencion=0)
        assert await libro.asentar_cobro(db, pago) is False
        assert await saldos(db) == {}
        pend = await libro.listar_pendientes(db, EMPRESA)
        assert [x["doc_tipo"] for x in pend] == ["cobro"] and "tarjeta" in pend[0]["motivo"]

    correr(p)


def test_reintentar_asienta_lo_pendiente_cuando_se_corrige_la_causa():
    async def p(db):
        await _insert(db, "accounting_periods", company_id=EMPRESA, anio=2026, mes=12, estado="cerrado")
        sid = await venta(db)
        assert await libro.asentar_venta(db, sid) is False
        assert (await libro.reintentar_pendientes(db, EMPRESA))["asentados"] == 0
        await db.execute(text("UPDATE accounting_periods SET estado = 'abierto'"))
        r = await libro.reintentar_pendientes(db, EMPRESA)
        assert r == {"asentados": 1, "pendientes": []} and await saldos(db)
        assert (await libro.reintentar_pendientes(db, EMPRESA))["asentados"] == 0

    correr(p)


def test_periodo_cerrado_no_asienta():
    async def p(db):
        await _insert(db, "accounting_periods", company_id=EMPRESA, anio=2026, mes=12, estado="cerrado")
        assert await libro.asentar_venta(db, await venta(db)) is False
        assert await saldos(db) == {}
        assert "cerrado" in (await libro.listar_pendientes(db, EMPRESA))[0]["motivo"]

    correr(p)


def test_cierre_de_caja_cancela_el_transito_con_devolucion_credito_y_faltante():
    async def p(db):
        sesion, liq, dev = nuevo(), nuevo(), nuevo()
        await _insert(db, "route_sessions", id=sesion, company_id=EMPRESA, fecha="2026-12-10")
        contado = await venta(db, 110000, 10000, sesion=sesion)
        await venta(db, 55000, 5000, condicion="credito", sesion=sesion)
        await _insert(db, "returns", id=dev, company_id=EMPRESA, numero="DEV-1", sale_id=contado, total=11000,
                      iva_10=1000, iva_5=0, es_descuento=False, estado="aprobado", fecha_aprobacion="2026-12-10")
        await _insert(db, "return_items", return_id=dev, cantidad=1, total=11000, iva_tasa=10)
        await libro.asentar_venta(db, contado)
        await libro.asentar_devolucion(db, dev)
        # esperado 99.000 (165.000 - 55.000 credito - 11.000 devolucion); entrega 98.000 -> faltante 1.000
        await _insert(db, "route_liquidations", id=liq, route_session_id=sesion, cheques_declarado=0,
                      efectivo_declarado=98000, efectivo_esperado=99000, estado="autorizada")
        await _insert(db, "route_liquidation_items", liquidation_id=liq, tipo="devolucion", monto=11000)
        assert await libro.asentar_cierre_caja(db, liq) is True, await libro.listar_pendientes(db, EMPRESA)
        assert await saldos(db, "cierre_caja") == {"1115": 98000, "1124": 55000, "1131": 1000, "1127": -154000}
        assert "1127" not in await saldos(db)
        debe, haber = (await db.execute(text(
            "SELECT SUM(CASE WHEN tipo='debe' THEN monto END), SUM(CASE WHEN tipo='haber' THEN monto END) FROM general_ledger_entries"
        ))).one()
        assert debe == haber

        # 09-14: rehacer con la caja ya cerrada no mueve la devolución a efectivo
        assert (await libro.regenerar(db, EMPRESA, "devolucion", dev, "x"))["cambio"] is False
        assert (await libro.regenerar(db, EMPRESA, "cierre_caja", liq, "x"))["cambio"] is False
        # y si la nota cambia de importe, el cierre se rehace con ella: el tránsito sigue en cero
        await db.execute(text("UPDATE returns SET total = 22000, iva_10 = 2000"))
        await db.execute(text("UPDATE return_items SET total = 22000"))
        assert (await libro.regenerar(db, EMPRESA, "devolucion", dev, "importe corregido"))["cambio"] is True
        assert "1127" not in await saldos(db)
        assert (await saldos(db, "cierre_caja"))["1127"] == -143000

    correr(p)


def test_pago_a_proveedor_en_la_caja_va_dentro_del_cierre():
    """Como la caja 274363 del legacy: facturas y notas del proveedor pagadas con la caja chica, sin pasar por el efectivo."""
    async def p(db):
        sesion, liq, pago, fac, prov = (nuevo() for _ in range(5))
        await _insert(db, "route_sessions", id=sesion, company_id=EMPRESA, fecha="2026-12-10")
        await _insert(db, "route_liquidations", id=liq, route_session_id=sesion, cheques_declarado=0, efectivo_declarado=0, efectivo_esperado=0, estado="autorizada")
        await _insert(db, "suppliers", id=prov, cuenta_contable="2116")
        await _insert(db, "supplier_invoices", id=fac, company_id=EMPRESA, numero_factura="1", supplier_id=prov)
        await _insert(db, "supplier_invoice_payments", id=pago, invoice_id=fac, payment_method="caja", monto=100000, moneda="PYG", fecha_pago="2026-12-10", route_session_id=sesion)
        for tipo, monto, cuenta in (("pago_proveedor", 100000, "2116"), ("pago_proveedor", -30000, "2116"), ("otro_ingreso", 70000, "1122")):
            await _insert(db, "route_liquidation_items", liquidation_id=liq, tipo=tipo, monto=monto, account_code=cuenta)
        assert await libro.asentar_pago_proveedor(db, pago) is False
        assert await libro.asentar_cierre_caja(db, liq) is True, await libro.listar_pendientes(db, EMPRESA)
        rows = (await db.execute(text("""SELECT a.codigo_legacy, e.tipo, e.monto FROM general_ledger_entries e
            JOIN general_ledger_accounts a ON a.id = e.account_id ORDER BY e.doc_linea"""))).fetchall()
        assert {tuple(r) for r in rows} == {("2116", "debe", 100000), ("2116", "haber", 30000), ("1122", "haber", 70000)}

    correr(p)


def test_nota_de_factura_de_otra_caja_se_rinde_en_la_suya_y_con_la_fecha_del_cierre():
    """71 de las 126 notas del cierre 6583 eran de facturas viejas: la nota pasa por el transito de la caja que la rinde."""
    async def p(db):
        vieja, sesion, liq, dev = nuevo(), nuevo(), nuevo(), nuevo()
        for s in (vieja, sesion):
            await _insert(db, "route_sessions", id=s, company_id=EMPRESA, fecha="2026-11-28", closed_at="2026-12-01")
        factura_vieja = await venta(db, 55000, 5000, condicion="credito", sesion=vieja)
        await venta(db, 110000, 10000, sesion=sesion)
        await _insert(db, "returns", id=dev, company_id=EMPRESA, numero="DEV-2", sale_id=factura_vieja, total=11000, route_session_id=sesion,
                      iva_10=1000, iva_5=0, es_descuento=True, estado="aprobado", fecha_aprobacion="2026-12-01")
        await libro.asentar_devolucion(db, dev)
        await _insert(db, "route_liquidations", id=liq, route_session_id=sesion, cheques_declarado=0,
                      efectivo_declarado=99000, efectivo_esperado=99000, estado="autorizada")
        await _insert(db, "route_liquidation_items", liquidation_id=liq, tipo="devolucion", monto=11000)
        assert await libro.asentar_cierre_caja(db, liq) is True, await libro.listar_pendientes(db, EMPRESA)
        assert await saldos(db, "cierre_caja") == {"1115": 99000, "1127": -99000}
        fechas = (await db.execute(text("SELECT DISTINCT fecha FROM general_ledger_entries WHERE doc_tipo='cierre_caja'"))).scalars().all()
        assert [str(f)[:10] for f in fechas] == ["2026-12-01"]

    correr(p)


def test_nota_de_otra_factura_descontada_de_la_que_firma_en_la_caja():
    """Caja 273892: factura a credito de 13.137.960 firmada por 12.271.642 con tres notas de facturas viejas por 866.318."""
    async def p(db):
        vieja, sesion, liq, dev = nuevo(), nuevo(), nuevo(), nuevo()
        for s in (vieja, sesion):
            await _insert(db, "route_sessions", id=s, company_id=EMPRESA, fecha="2026-12-23", closed_at="2026-12-23")
        factura_vieja = await venta(db, 1100000, 100000, sesion=vieja)
        hoy = await venta(db, 13137960, 1194360, condicion="credito", sesion=sesion)
        await _insert(db, "returns", id=dev, company_id=EMPRESA, numero="DEV-9", sale_id=factura_vieja, aplicar_a_sale_id=hoy, total=866318,
                      route_session_id=sesion, iva_10=78756, iva_5=0, es_descuento=True, estado="aprobado", fecha_aprobacion="2026-12-23")
        await libro.asentar_devolucion(db, dev)
        await _insert(db, "route_liquidations", id=liq, route_session_id=sesion, cheques_declarado=0,
                      efectivo_declarado=0, efectivo_esperado=0, estado="autorizada")
        assert await libro.asentar_cierre_caja(db, liq) is True, await libro.listar_pendientes(db, EMPRESA)
        assert await saldos(db, "cierre_caja") == {"1124": 12271642, "1127": -12271642}

    correr(p)


def test_devolucion_vuelve_al_costo_promedio_de_hoy():
    async def p(db):
        dev, prod = nuevo(), nuevo()
        await _insert(db, "products", id=prod, costo_promedio=21500)
        await _insert(db, "returns", id=dev, company_id=EMPRESA, numero="DEV-3", sale_id=await venta(db), total=11000, iva_10=1000, iva_5=0,
                      es_descuento=False, estado="aprobado", fecha_aprobacion="2026-12-10")
        await _insert(db, "return_items", return_id=dev, product_id=prod, cantidad=2, total=11000, iva_tasa=10)
        assert await libro.asentar_devolucion(db, dev) is True
        assert await saldos(db) == {"3112": 10000, "1213": 1000, "1115": -11000, "1212": 43000, "4233": -43000}

    correr(p)


def test_cierre_de_caja_con_factura_de_contado_firmada():
    async def p(db):
        sesion, liq = nuevo(), nuevo()
        await _insert(db, "route_sessions", id=sesion, company_id=EMPRESA, fecha="2026-12-10")
        await venta(db, 110000, 10000, sesion=sesion)
        firmada = await venta(db, 55000, 5000, sesion=sesion)
        await _insert(db, "accounts_receivable", id=nuevo(), sale_id=firmada, tipo="factura_firmada", estado="pendiente",
                      monto_original=55000, created_at="2026-12-10")
        await _insert(db, "route_liquidations", id=liq, route_session_id=sesion, cheques_declarado=0,
                      efectivo_declarado=110000, efectivo_esperado=110000, estado="autorizada")
        assert await libro.asentar_cierre_caja(db, liq) is True, await libro.listar_pendientes(db, EMPRESA)
        assert await saldos(db, "cierre_caja") == {"1115": 110000, "1124": 55000, "1127": -165000}

    correr(p)


def test_deposito_como_el_comprobante_492523_del_legacy():
    async def p(db):
        banco, dep = nuevo(), nuevo()
        await _insert(db, "bank_accounts", id=banco, company_id=EMPRESA, account_code="11117")
        await _insert(db, "bank_deposits", id=dep, company_id=EMPRESA, fecha="2026-11-03", referencia="6532",
                      bank_account_id=banco, monto_efectivo=117617499, monto_menudo=0, monto_cheques=72055585)
        assert await libro.asentar_deposito(db, dep) is True
        assert await saldos(db) == {"11117": 189673084, "1115": -117617499, "1116": -72055585}

    correr(p)


async def _factura(db, productos, total, iva, cuenta="2116"):
    inv, rec, prov = nuevo(), nuevo(), nuevo()
    await _insert(db, "suppliers", id=prov, cuenta_contable=cuenta)
    await _insert(db, "supplier_invoices", id=inv, company_id=EMPRESA, supplier_id=prov, numero_factura="F1",
                  fecha_emision="2026-11-05", total=total, iva_10=iva, iva_5=0, moneda="PYG", receipt_id=rec, estado="pendiente")
    for tipo, cta, costo in productos:
        pid = nuevo()
        await _insert(db, "products", id=pid, tipo=tipo, iva_tasa=10, cuenta_servicio=cta)
        await _insert(db, "purchase_receipt_items", receipt_id=rec, product_id=pid, cantidad_recibida=1, costo_unitario=costo)
    return inv


def test_compra_de_mercaderia_y_factura_de_servicio_va_a_gasto():
    async def p(db):
        mercaderia = await _factura(db, [("producto", None, 174534688)], 174534688, 15866790)
        await libro.asentar_compra(db, mercaderia)
        assert await saldos(db) == {"1212": 158667898, "1213": 15866790, "2116": -174534688}
        servicio = await _factura(db, [("servicio", "4301", 110000)], 110000, 10000)
        await libro.asentar_compra(db, servicio)
        s = await saldos(db)
        assert s["4301"] == 100000 and s["1212"] == 158667898

    correr(p)


def test_anulacion_revierte_y_el_barrido_no_duplica():
    async def p(db):
        sid = await venta(db)
        r = await libro.contabilizar_pendientes(db, EMPRESA, date(2026, 12, 1), date(2026, 12, 31))
        assert r["venta"] == 1
        r = await libro.contabilizar_pendientes(db, EMPRESA, date(2026, 12, 1), date(2026, 12, 31))
        assert r["venta"] == 0 and r["anulaciones"] == 0
        await db.execute(text("UPDATE sales SET estado = 'cancelado' WHERE id = :i"), {"i": sid})
        r = await libro.contabilizar_pendientes(db, EMPRESA, date(2026, 12, 1), date(2026, 12, 31))
        assert r["anulaciones"] == 1
        assert await saldos(db) == {}

    correr(p)


def test_diario_excel_cuadra():
    async def p(db):
        await libro.asentar(db, EMPRESA, "x", nuevo(), date(2026, 12, 10), "=2+2", [("1115", "debe", Decimal("10.2")), ("3112", "haber", 11)])
        ws = load_workbook(BytesIO(await libro.diario_xlsx(db, EMPRESA, date(2026, 12, 1), date(2026, 12, 31)))).active
        filas = list(ws.iter_rows(values_only=True))
        assert len(filas) == 4 and filas[-1][6:] == (11, 11)
        assert filas[1][5] == "'=2+2"

    correr(p)


def test_factura_directa_usa_la_cuenta_de_cada_linea_y_la_nota_de_credito_la_invierte():
    async def p(db):
        for total, iva, signo in ((110000, 10000, 1), (-110000, -10000, -1)):
            inv, prov = nuevo(), nuevo()
            await _insert(db, "suppliers", id=prov, cuenta_contable="2116")
            await _insert(db, "supplier_invoices", id=inv, company_id=EMPRESA, supplier_id=prov, numero_factura="F9",
                          fecha_emision="2026-11-05", total=total, iva_10=iva, iva_5=0, moneda="PYG", estado="pendiente",
                          asiento_lineas='[{"cuenta": "4301", "monto": %d}]' % (signo * 100000))
            assert await libro.asentar_compra(db, inv) is True
            if signo == 1:
                assert await saldos(db) == {"4301": 100000, "1213": 10000, "2116": -110000}
        assert not any((await saldos(db)).values())

    correr(p)


def test_factura_no_se_anula_contra_la_cuenta_del_proveedor():
    async def p(db):
        for cuenta, asienta in (("2141", False), ("2116", True)):   # el IPS: la deuda nace en 2141 y su factura la pasa a la cuenta del proveedor
            inv, prov = nuevo(), nuevo()
            await _insert(db, "suppliers", id=prov, cuenta_contable=cuenta)
            await _insert(db, "supplier_invoices", id=inv, company_id=EMPRESA, supplier_id=prov, numero_factura="IPS",
                          fecha_emision="2026-12-04", total=78798705, iva_10=0, iva_5=0, moneda="PYG", estado="pendiente",
                          asiento_lineas='[{"cuenta": "2141", "monto": 78798705}]')
            assert await libro.asentar_compra(db, inv) is asienta
        assert await saldos(db) == {"2141": 78798705, "2116": -78798705}
        motivo = (await db.execute(text("SELECT motivo FROM accounting_pending"))).scalar_one()
        assert "misma cuenta (2141)" in motivo

    correr(p)


def test_asiento_a_mano_entra_al_libro_y_se_reversa_una_vez():
    async def p(db):
        d = date(2026, 12, 20)
        num = await libro.numero_a_mano(db, EMPRESA, "M", d)
        assert num == "M26122000001"
        doc = uuid.uuid4()
        assert await libro.asentar(db, EMPRESA, "manual", doc, d, "Alquiler", [("4101", "debe", 500000, "Depósito"), ("1115", "haber", 500000, None)], num)
        assert await saldos(db) == {"4101": 500000, "1115": -500000}
        assert await libro.numero_a_mano(db, EMPRESA, "M", d) == "M26122000002"
        j = await libro.diario(db, EMPRESA, d, d)
        assert j["total"] == 1 and j["items"][0]["total_debe"] == j["items"][0]["total_haber"] == 500000 and j["items"][0]["se_puede_reversar"]
        assert [x["concepto"] for x in await libro.comprobante(db, EMPRESA, j["items"][0]["clave"])] == ["Depósito", "Alquiler"]
        assert (await libro.diario(db, EMPRESA, d, d, "alquil"))["total"] == 1 and (await libro.diario(db, EMPRESA, d, d, "nada"))["total"] == 0
        assert (await libro.revertir_a_mano(db, EMPRESA, num, "error")).startswith("R")
        assert await saldos(db) == {}
        x = (await libro.diario(db, EMPRESA, d, d))["items"][0]
        assert x["reversado"] and not x["se_puede_reversar"]
        try:
            await libro.revertir_a_mano(db, EMPRESA, num, "otra vez")
            raise AssertionError("se reversó dos veces")
        except ValueError as e:
            assert "ya fue reversado" in str(e)

    correr(p)


def test_debe_sin_haber_se_rechaza_y_lo_de_un_documento_no_se_reversa_a_mano():
    async def p(db):
        try:
            await libro.asentar(db, EMPRESA, "manual", uuid.uuid4(), date(2026, 12, 20), "x", [("4101", "debe", 100)])
            raise AssertionError("grabó un debe sin haber")
        except ValueError as e:
            assert "desbalanceado" in str(e)
        assert await saldos(db) == {}
        await libro.asentar_venta(db, await venta(db))
        n = (await db.execute(text("SELECT numero_documento FROM general_ledger_entries LIMIT 1"))).scalar()
        try:
            await libro.revertir_a_mano(db, EMPRESA, n, "x")
            raise AssertionError("reversó un asiento de factura")
        except ValueError as e:
            assert "anulando el documento" in str(e)

    correr(p)


def test_cheque_a_plazo_pasa_al_dia_y_el_devuelto_sale_del_banco_elegido():
    """Legacy, cajas TRANSFERENCIA CHEQUE (1116 contra 1121) y CHEQUE DEVUELTO (1125 contra el banco)."""
    async def p(db):
        ch, pasa, vuelve, banco = nuevo(), nuevo(), nuevo(), nuevo()
        await _insert(db, "checks", id=ch, company_id=EMPRESA, numero="989161", monto=13088457, tipo="cheque", es_diferido=False)
        await _insert(db, "check_events", id=pasa, check_id=ch, estado_anterior="cartera", estado_nuevo="cartera", motivo=libro.TRANSFERIDO, created_at="2026-12-21")
        assert await libro.asentar_cheque_al_dia(db, pasa) is True
        assert await saldos(db) == {"1116": 13088457, "1121": -13088457}
        await _insert(db, "bank_accounts", id=banco, company_id=EMPRESA, account_code="11117")
        await _insert(db, "check_events", id=vuelve, check_id=ch, estado_anterior="acreditado", estado_nuevo="rechazado", created_at="2026-12-22")
        assert await libro.asentar_cheque_rechazado(db, vuelve) is False  # sin banco queda pendiente, a la vista
        assert await libro.asentar_cheque_rechazado(db, vuelve, banco) is True
        assert await saldos(db, "cheque_rechazado") == {"1125": 13088457, "11117": -13088457}
    correr(p)


def test_cheques_de_la_caja_se_asientan_una_vez_y_por_el_dia_de_la_caja():
    """05-24. Caja 272746: cheque del 14/11 que vence el 15/11, caja cerrada el 16/11: en Columbia es a plazo.
    El devuelto dentro de una caja va en el asiento de su cierre: el repaso de pendientes no lo asienta otra vez."""
    async def p(db):
        s, l, ch, ev = nuevo(), nuevo(), nuevo(), nuevo()
        await _insert(db, "route_sessions", id=s, company_id=EMPRESA, fecha="2026-11-14", closed_at="2026-11-16")
        await _insert(db, "route_liquidations", id=l, route_session_id=s, cheques_declarado=6002400, efectivo_declarado=0, efectivo_esperado=6002400)
        for tipo, monto, vence in (("cheque", 6002400, "2026-11-15"), ("cheque_devuelto", 900000, None), ("cobro_pagare", 900000, None)):
            await _insert(db, "route_liquidation_items", liquidation_id=l, tipo=tipo, monto=monto, vencimiento=vence)
        assert await libro.asentar_cierre_caja(db, l) is True
        assert await saldos(db) == {"1115": -6002400, "1121": 6002400, "1122": -900000, "1125": 900000}
        await _insert(db, "checks", id=ch, company_id=EMPRESA, numero="1", monto=900000, tipo="cheque", es_diferido=False)
        await _insert(db, "check_events", id=ev, check_id=ch, estado_anterior="cartera", estado_nuevo="rechazado", motivo=f"{libro.EN_CAJA} 14/11/2026", created_at="2026-11-16")
        assert await libro.asentar_cheque_rechazado(db, ev) is False
        assert await saldos(db, "cheque_rechazado") == {} and (await db.execute(text("SELECT count(*) FROM accounting_pending"))).scalar() == 0
    correr(p)


def test_cobro_con_retencion_lleva_lo_retenido_a_iva():
    """El legacy asienta en 1213 lo que el cliente le retiene a la empresa (837 lineas en 2026)."""
    async def p(db):
        pago = nuevo()
        await _insert(db, "receivable_payments", id=pago, company_id=EMPRESA, numero_recibo="R2", fecha="2026-12-21",
                      forma_pago="efectivo", monto_total=2109255, monto_retencion=57524)
        assert await libro.asentar_cobro(db, pago) is True
        assert await saldos(db) == {"1115": 2051731, "1213": 57524, "1124": -2109255}
    correr(p)


def test_regenerar_igual_no_toca_nada_y_distinto_deja_el_anterior_con_su_reverso():
    async def p(db):
        sid = await venta(db)
        await libro.asentar_venta(db, sid)
        antes = await saldos(db)
        lineas = "SELECT id, monto FROM general_ledger_entries ORDER BY id"
        filas = (await db.execute(text(lineas))).fetchall()
        assert (await libro.regenerar(db, EMPRESA, "venta", sid, "prueba"))["cambio"] is False
        assert (await db.execute(text(lineas))).fetchall() == filas

        await db.execute(text("UPDATE sale_items SET costo_unitario = 30000"))
        res = await libro.regenerar(db, EMPRESA, "venta", sid, "costo corregido")
        assert res["cambio"] is True and res["reverso"].startswith("R")
        ahora = await saldos(db)
        assert ahora["4233"] == 90000 and ahora["1212"] == -90000 and ahora["1115"] == antes["1115"]
        fechas = {str(f)[:10] for f in (await db.execute(text("SELECT DISTINCT fecha FROM general_ledger_entries"))).scalars()}
        assert fechas == {"2026-12-10"}  # el reverso va en la fecha del original: el mes queda bien
        assert (await libro.regenerar(db, EMPRESA, "venta", sid, "otra vez"))["cambio"] is False

    correr(p)


def test_regenerar_no_pierde_el_asiento_si_falla():
    import pytest

    async def p(db):
        sid = await venta(db)
        await libro.asentar_venta(db, sid)
        antes = await saldos(db)
        await db.execute(text("UPDATE accounting_role_mappings SET account_code = '0' WHERE role_key = 'costo_de_ventas_gravadas'"))
        with pytest.raises(ValueError, match="costo_de_ventas_gravadas"):
            await libro.regenerar(db, EMPRESA, "venta", sid, "x")
        assert await saldos(db) == antes
        with pytest.raises(ValueError, match="Columbia"):
            await libro.regenerar(db, EMPRESA, "venta", str(uuid.uuid5(uuid.NAMESPACE_DNS, "x")), "x")
        with pytest.raises(ValueError, match="reversándolo"):
            await libro.regenerar(db, EMPRESA, "manual", sid, "x")

    correr(p)


def test_controles_encuentra_descuadre_sin_cuenta_duplicado_y_documento_sin_asiento():
    async def p(db):
        async def linea(grupo, cuenta, tipo, monto, doc, fecha="2026-12-05"):
            await _insert(db, "general_ledger_entries", id=nuevo(), company_id=EMPRESA, account_id=cuenta and f"acc-{cuenta}", numero_documento=doc,
                          fecha=fecha, fecha_doc=fecha, concepto="Compra", monto=monto, tipo=tipo, origen_legacy="x", grupo_comprobante=grupo)
        for g in (1, 2):                                    # repetido de verdad
            await linea(g, "1212", "debe", 100, "77")
            await linea(g, "2116", "haber", 100, "77")
        for g, m in ((3, 50), (4, 50), (5, -50)):           # repetido y ya anulado en otro mes
            await linea(g, "1212", "debe", m, "88", "2026-12-05" if m > 0 else "2027-01-03")
            await linea(g, "2116", "haber", m, "88", "2026-12-05" if m > 0 else "2027-01-03")
        await linea(6, "1212", "debe", 900, "99")
        await linea(6, None, "haber", 500, "99")
        sid = await venta(db)
        r = await libro.controles(db, EMPRESA, date(2026, 12, 1), date(2026, 12, 31))
        assert [(d["numero"], d["repetido_en"]) for d in r["duplicados"]] == [("1", ["2"])]
        assert [(d["numero"], d["diferencia"]) for d in r["descuadrados"]] == [("6", 400)]
        assert [(d["numero"], d["monto"]) for d in r["sin_cuenta"]] == [("6", 500)]
        assert r["sin_asiento"] == [{"doc_tipo": "venta", "doc_id": sid}]

    correr(p)
