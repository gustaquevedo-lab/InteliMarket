"""03-07 y 11-19 contra la copia del legacy, en una base desechable.   fiscal.sh
timbrado y vigencia, datos de la empresa, proximo numero = ultimo usado + 1, reserva en enero de 2027 y al vencer,
y el numero que sale impreso contra el CDC de las facturas ya aprobadas por la DNIT"""
import asyncio, datetime, os, subprocess, sys
import pymysql
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from api.src.fiscal import service as f
CID = "00000000-0000-0000-0000-000000000010"
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True, cursorclass=pymysql.cursors.DictCursor); c = my.cursor()
mal = 0


def igual(que, a, b):
    global mal
    mal += a != b; print("OK   " if a == b else "DIFER", que, a if a == b else f"InteliMarket {str(a)[:500]} legacy/esperado {str(b)[:500]}", flush=True)


def leg(sql): c.execute(sql); return c.fetchall()


def en(fecha):
    class D(datetime.date):
        @classmethod
        def today(cls): return fecha
    f.date = D


async def main():
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]), expire_on_commit=False)() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID) | p)
        t = {(r["TIPOCOMPROBANTE"].upper(), str(r["TIMBRADO"]), r["INICIO"], r["FINAL"]) for r in leg("SELECT * FROM timbrados WHERE FINAL>='2026-12-28' AND ULTGEN>0")}
        im = {({"factura": "FACTURA", "nota_credito": "CREDITO"}[r[0]], r[1], r[2], r[3]) for r in await q("SELECT tipo_comprobante, numero, fecha_inicio, fecha_fin FROM sifen_timbrados WHERE company_id=:c AND activo")}
        igual("timbrados y vigencia", sorted(map(str, im)), sorted(map(str, t)))
        k = leg("SELECT * FROM config LIMIT 1")[0]; e = (await q("SELECT razon_social, ruc, timbrado_numero, telefono, email, timbrado_vigencia_desde::date, timbrado_vigencia_hasta::date FROM companies WHERE id=:c")).one()
        igual("empresa", tuple(map(str, e[:3])), (k["EMPRESAFE"], f"{k['RUCEMPRESA']}-{k['DVEMPRESA']}", str(k["TIMBRADO"])))   # telefono y correo se cargaron despues de esta copia; igual("vigencia en la empresa", tuple(map(str, e[5:])), ("2024-03-13", "2028-12-31"))

        await q("UPDATE punto_emision_secuencias SET numero_actual=1 WHERE company_id=:c"); await db.commit()
        p = subprocess.run([sys.executable, "../sync_desde_copia.py", "--base=" + os.environ["DATABASE_URL"].rsplit("/", 1)[1], "--once=puntos_emision"], capture_output=True, text=True); print("      ", [x for x in (p.stdout + p.stderr).splitlines() if "puntos_emision:" in x or "Error" in x])
        ult = {}
        for tipo, tabla, col in (("factura", "fac_ventas", "NUMFAC"), ("nota_credito", "notacredito", "NUMNOTACRED")): ult[tipo] = int(leg(f"SELECT MAX({col}) m FROM {tabla} WHERE {col} BETWEEN 200010010000001 AND 200010019999999")[0]["m"]) % 10 ** 7
        igual("proximo numero", {r[0]: int(r[1]) for r in await q("SELECT tipo_documento, numero_actual FROM punto_emision_secuencias WHERE company_id=:c AND activo")}, {t: n + 1 for t, n in ult.items()})
        for fecha in (datetime.date(2027, 1, 2), datetime.date(2028, 12, 31)):
            en(fecha)
            for t in ult: ult[t] += 1; igual(f"reserva del {fecha}, {t}", await f.reserve_fiscal_invoice_number(db, CID, "001", t), f"001-001-{ult[t]:07d}")
        en(datetime.date(2029, 1, 1))
        try: r = await f.reserve_fiscal_invoice_number(db, CID, "001", "factura")
        except f.TimbradoVencidoError as x: r = "vencido"
        igual("al dia siguiente de vencer", r, "vencido"); await db.rollback()
        from api.src.common.company import datos_empresa
        d = await datos_empresa(db, CID); igual("lo que imprime la factura", (d["ruc"], d["timbrado"], d["timbrado_desde"], d["timbrado_hasta"]), ("80005427-0", "17090459", "13/03/2024", "31/12/2028"))
        # CDC: tipo(2) ruc(8) dv(1) establecimiento(3) punto(3) numero(7) ...
        cdc = [r for r in await q("SELECT factura_numero, cdc FROM sales WHERE company_id=:c AND cdc ~ '^[0-9]{44}$' AND fecha>='2026-12-01'")]
        igual(f"empresa y punto dentro del CDC de {len(cdc)} documentos de diciembre: distintos", sum(x[2:17] != "800054270001001" for _, x in cdc), 0)
        fac = [r for r in cdc if r[1][:2] == "01"]; raros = [(n, x[17:24]) for n, x in fac if x[17:24] != str(n)[-7:]]
        print(f"       facturas {len(fac)}, con otro numero en la DNIT {len(raros)} {raros[:3]}; notas {len(cdc) - len(fac)}, con otro numero {sum(x[17:24] != str(n)[-7:] for n, x in cdc if x[:2] == '05')} (asi las emitio el legacy)")
        # la DNIT puede ir adelante del numero interno del legacy: el proximo no repite uno ya aprobado
        await q("UPDATE punto_emision_secuencias SET numero_actual=1 WHERE company_id=:c")
        await q("UPDATE sales SET fecha=now(), cdc='05800054270001001'||'0053999'||'22026122810081465573' WHERE id=(SELECT id FROM sales WHERE company_id=:c AND cdc LIKE '05%' ORDER BY fecha DESC LIMIT 1)"); await db.commit()
        subprocess.run([sys.executable, "../sync_desde_copia.py", "--base=" + os.environ["DATABASE_URL"].rsplit("/", 1)[1], "--once=puntos_emision"], capture_output=True)
        igual("con la DNIT adelantada en notas", (await q("SELECT numero_actual FROM punto_emision_secuencias WHERE company_id=:c AND tipo_documento='nota_credito'")).scalar(), 54000)
        # 11-19: factura de prueba completa, credito y contado
        import api.src.main  # registra todas las tablas
        from api.src.sales.schemas import SaleCreate
        from api.src.sales.service import create_sale
        en(datetime.date(2027, 1, 2))
        cli, dep, usr, prod = (await q("SELECT (SELECT id FROM customers WHERE company_id=:c AND activo LIMIT 1), (SELECT id FROM warehouses WHERE codigo='D1' AND company_id=:c), (SELECT id FROM users LIMIT 1), (SELECT s.product_id FROM stock s JOIN products p ON p.id=s.product_id JOIN warehouses w ON w.id=s.warehouse_id WHERE p.company_id=:c AND w.codigo='D1' AND p.activo AND p.iva_tasa=10 AND s.cantidad>50 LIMIT 1)")).one()
        n = (await q("SELECT numero_actual FROM punto_emision_secuencias WHERE company_id=:c AND tipo_documento='factura'")).scalar()
        for k in (0, 1):
            v = await create_sale(db, SaleCreate(company_id=CID, customer_id=cli, warehouse_id=dep, user_id=usr, tipo_comprobante="factura", skip_credit_check=True, items=[dict(product_id=prod, cantidad=1 + k, precio_unitario=11000, iva_tasa=10)])); await db.commit()
            r = (await q("SELECT numero, factura_numero, timbrado, tipo_comprobante FROM sales WHERE id=:v", v=v.id)).one(); print("      ", tuple(r)); igual("factura de prueba", r[0], f"001-001-{n + k:07d}")
    print("CON DIFERENCIAS" if mal else "COMPLETO")
asyncio.run(main())
