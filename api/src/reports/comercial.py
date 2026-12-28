"""Informes comerciales de distribuidora: descuentos dados (08-25), clientes sin compra y días de stock (08-26).

Todos devuelven la misma forma ({titulo, columnas, filas, totales}): una sola pantalla y un solo Excel los muestran."""
import io
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.common.ventas import VENTA_HECHA
from api.src.reports.export_service import _write_data, _write_title

HECHAS = ", ".join(f"'{e}'" for e in VENTA_HECHA)
NOTAS = "('notacredito', 'nota_credito')"
NOMBRE_EMPLEADO = "TRIM(e.nombre || CASE WHEN COALESCE(e.apellido, '') <> '' AND right(e.nombre, length(e.apellido)) <> e.apellido THEN ' ' || e.apellido ELSE '' END)"
RANGO = "s.fecha >= CAST(:d AS date)::timestamp AT TIME ZONE 'America/Asuncion' AND s.fecha < (CAST(:h AS date) + 1)::timestamp AT TIME ZONE 'America/Asuncion'"


def hoy_py() -> date:
    return datetime.now(ZoneInfo("America/Asuncion")).date()


def _informe(titulo: str, columnas: list[tuple], filas: list[dict]) -> dict:
    """columnas: (clave, título, tipo) con tipo texto | gs | numero | fecha. Suma los guaraníes y los `numero+`."""
    return {
        "titulo": titulo,
        "columnas": [{"clave": k, "titulo": t, "tipo": tipo.rstrip("+")} for k, t, tipo in columnas],
        "filas": filas,
        "totales": {k: sum(f[k] or 0 for f in filas) for k, _, tipo in columnas if tipo in ("gs", "numero+")},
    }


async def descuentos(db: AsyncSession, company_id, desde: date, hasta: date, por: str = "vendedor") -> dict:
    """Lo que se dejó de cobrar: descuento y mercadería gratis por actividad, más las notas de crédito por descuento."""
    p = {"c": str(company_id), "d": desde, "h": hasta}
    if por == "nota":
        filas = (await db.execute(text(f"""
            SELECT (s.fecha AT TIME ZONE 'America/Asuncion')::date::text AS fecha, COALESCE(s.factura_numero, s.numero) AS nota,
                   v.factura_numero AS factura, v.total::bigint AS venta, abs(s.total)::bigint AS notas,
                   concat_ws(' ', s.vendedor_codigo, {NOMBRE_EMPLEADO}) AS vendedor, concat_ws(' ', c.codigo_legacy, c.razon_social) AS cliente,
                   COALESCE(n.concepto, s.observaciones) AS motivo
            FROM sales s
            LEFT JOIN credit_notes n ON n.company_id = s.company_id AND s.numero = 'NC' || n.numero
            LEFT JOIN returns r ON r.id = s.id
            LEFT JOIN sales v ON v.id = COALESCE(n.sale_id, r.sale_id)
            LEFT JOIN customers c ON c.id = s.customer_id
            LEFT JOIN employees e ON e.company_id = s.company_id AND e.codigo = s.vendedor_codigo
            WHERE s.company_id = :c AND {RANGO} AND s.tipo_comprobante IN {NOTAS} AND s.es_descuento AND s.estado IN ({HECHAS})
            ORDER BY s.fecha, nota"""), p)).mappings().all()
        return _informe("Notas de crédito por descuento", [
            ("fecha", "Fecha", "fecha"), ("nota", "Nota", "texto"), ("factura", "Factura", "texto"), ("venta", "Total de la factura", "numero"),
            ("notas", "Descontado", "gs"), ("vendedor", "Vendedor", "texto"), ("cliente", "Cliente", "texto"), ("motivo", "Motivo", "texto")],
            [dict(f) for f in filas])
    clave, nombre, extra = {
        "vendedor": ("s.vendedor_codigo", NOMBRE_EMPLEADO, "LEFT JOIN employees e ON e.company_id = :c AND e.codigo = t.clave"),
        "cliente": ("s.customer_id::text", "c.codigo_legacy || ' ' || c.razon_social", "LEFT JOIN customers c ON c.id::text = t.clave"),
        "actividad": ("p.actividad_id::text", "a.ciclo || ' · ' || a.nombre", "LEFT JOIN actividades a ON a.id::text = t.clave"),
    }[por]
    notas = "" if por == "actividad" else f"""
            UNION ALL
            SELECT {clave}, NULL, 0, 0, abs(s.total) FROM sales s
            WHERE s.company_id = :c AND {RANGO} AND s.tipo_comprobante IN {NOTAS} AND s.es_descuento AND s.estado IN ({HECHAS})"""
    filas = (await db.execute(text(f"""
        SELECT {"t.clave || ' ' || " if por == "vendedor" else ""}COALESCE(max({nombre}), '(sin {por})') AS nombre, count(DISTINCT t.venta) AS facturas,
               sum(t.descuento)::bigint AS descuento, sum(t.gratis)::bigint AS gratis, sum(t.notas)::bigint AS notas,
               sum(t.descuento + t.gratis + t.notas)::bigint AS total
        FROM (
            SELECT {clave} AS clave, p.sale_id AS venta, CASE WHEN p.unidades_bonificadas > 0 THEN 0 ELSE p.valor END AS descuento,
                   CASE WHEN p.unidades_bonificadas > 0 THEN p.valor ELSE 0 END AS gratis, 0 AS notas
            FROM actividad_aplicaciones p JOIN sales s ON s.id = p.sale_id
            WHERE p.company_id = :c AND {RANGO} AND s.estado IN ({HECHAS}){notas}
        ) t {extra} GROUP BY t.clave ORDER BY total DESC"""), p)).mappings().all()
    columnas = [("nombre", por.capitalize(), "texto"), ("facturas", "Facturas", "numero"),
                ("descuento", "Descuento", "gs"), ("gratis", "Mercadería gratis", "gs"), ("notas", "Notas por descuento", "gs"), ("total", "Total", "gs")]
    if por == "actividad":
        columnas.pop(4)
    return _informe(f"Descuentos por {por}", columnas, [dict(f) for f in filas])


async def clientes_sin_compra(db: AsyncSession, company_id, dias: int = 30, supplier_id: str | None = None) -> dict:
    """Clientes activos cuya última compra (del proveedor, si se elige) pasó los días pedidos. Mira dos años; antes de eso, sin compras."""
    hoy = hoy_py()
    filas = (await db.execute(text(f"""
        WITH ult AS (
            SELECT s.customer_id, max((s.fecha AT TIME ZONE 'America/Asuncion')::date) AS ultima
            FROM sales s
            WHERE s.company_id = :c AND s.fecha >= CAST(:piso AS date) AND s.tipo_comprobante NOT IN {NOTAS} AND s.estado IN ({HECHAS})
              {"AND EXISTS (SELECT 1 FROM sale_items i JOIN products p ON p.id = i.product_id WHERE i.sale_id = s.id AND p.supplier_id = CAST(:s AS uuid))" if supplier_id else ""}
            GROUP BY 1
        ), ruta AS (
            SELECT DISTINCT ON (rc.customer_id) rc.customer_id, r.nombre, r.funcionario_codigo
            FROM route_customers rc JOIN sales_routes r ON r.id = rc.route_id
            WHERE r.company_id = :c AND r.estado = 'activo' ORDER BY rc.customer_id, r.division_id DESC NULLS LAST, r.codigo_legacy
        ), frio AS (SELECT customer_id, count(*) AS n FROM customer_cold_equipment WHERE company_id = :c AND activo GROUP BY 1)
        SELECT c.codigo_legacy AS codigo, c.razon_social AS cliente, ult.ultima::text AS ultima, (CAST(:hoy AS date) - ult.ultima) AS dias,
               concat_ws(' ', ruta.funcionario_codigo, {NOMBRE_EMPLEADO}) AS vendedor, COALESCE(ruta.nombre, '') AS ruta,
               COALESCE(frio.n, 0) AS equipos, COALESCE(c.direccion, '') AS direccion, COALESCE(c.barrio, '') AS barrio
        FROM customers c
        LEFT JOIN ult ON ult.customer_id = c.id
        LEFT JOIN ruta ON ruta.customer_id = c.id
        LEFT JOIN employees e ON e.company_id = c.company_id AND e.codigo = ruta.funcionario_codigo
        LEFT JOIN frio ON frio.customer_id = c.id
        WHERE c.company_id = :c AND c.activo AND (ult.ultima IS NULL OR CAST(:hoy AS date) - ult.ultima > :dias)
        ORDER BY ult.ultima DESC NULLS LAST, c.razon_social"""),
        {"c": str(company_id), "hoy": hoy, "piso": hoy - timedelta(days=730), "dias": dias, **({"s": supplier_id} if supplier_id else {})})).mappings().all()
    return _informe(f"Clientes sin compra hace más de {dias} días", [
        ("codigo", "Código", "texto"), ("cliente", "Cliente", "texto"), ("ultima", "Última compra", "fecha"), ("dias", "Días", "numero"),
        ("vendedor", "Vendedor", "texto"), ("ruta", "Ruta", "texto"), ("equipos", "Equipos de frío", "numero+"),
        ("direccion", "Dirección", "texto"), ("barrio", "Barrio", "texto")], [dict(f) for f in filas])


async def dias_de_stock(db: AsyncSession, company_id, supplier_id: str | None = None, warehouse_id: str | None = None) -> dict:
    """Para cuántos días alcanza lo que hay, por depósito, a la venta de los últimos 30 días (restando devoluciones)."""
    filas = (await db.execute(text(f"""
        WITH vta AS (
            SELECT i.product_id, s.warehouse_id, sum(CASE WHEN i.total < 0 OR s.tipo_comprobante IN {NOTAS} THEN -i.cantidad ELSE i.cantidad END) AS n
            FROM sales s JOIN sale_items i ON i.sale_id = s.id
            WHERE s.company_id = :c AND s.fecha >= (CAST(:hoy AS date) - 30)::timestamp AT TIME ZONE 'America/Asuncion'
              AND NOT COALESCE(s.es_descuento, false) AND s.estado IN ({HECHAS})
            GROUP BY 1, 2
        ), hay AS (SELECT product_id, warehouse_id, sum(cantidad) AS n FROM stock GROUP BY 1, 2)
        SELECT w.nombre AS deposito, u.razon_social AS proveedor, COALESCE(pc.nombre, '') AS categoria, p.sku AS codigo, p.nombre AS producto,
               COALESCE(hay.n, 0)::float AS stock, COALESCE(vta.n, 0)::float AS vendido,
               CASE WHEN vta.n > 0 THEN round(GREATEST(COALESCE(hay.n, 0), 0) * 30.0 / vta.n, 1)::float END AS dias,
               round(COALESCE(hay.n, 0) * COALESCE(p.costo_promedio, 0))::bigint AS valor
        FROM hay FULL JOIN vta USING (product_id, warehouse_id)
        JOIN products p ON p.id = product_id JOIN warehouses w ON w.id = warehouse_id
        LEFT JOIN suppliers u ON u.id = p.supplier_id
        LEFT JOIN product_categories pc ON pc.id = COALESCE(p.category_id, p.categoria_id)
        WHERE p.company_id = :c AND p.activo AND COALESCE(p.tipo, 'producto') <> 'servicio' AND (COALESCE(hay.n, 0) <> 0 OR vta.n > 0)
          AND (CAST(:s AS uuid) IS NULL OR p.supplier_id = CAST(:s AS uuid)) AND (CAST(:w AS uuid) IS NULL OR warehouse_id = CAST(:w AS uuid))
        ORDER BY dias DESC NULLS FIRST, valor DESC"""),
        {"c": str(company_id), "hoy": hoy_py(), "s": supplier_id or None, "w": warehouse_id or None})).mappings().all()
    return _informe("Días de stock", [
        ("deposito", "Depósito", "texto"), ("proveedor", "Proveedor", "texto"), ("categoria", "Categoría", "texto"), ("codigo", "Código", "texto"),
        ("producto", "Producto", "texto"), ("stock", "Stock", "numero"), ("vendido", "Vendido en 30 días", "numero"),
        ("dias", "Alcanza para (días)", "numero"), ("valor", "Valor al costo", "gs")], [dict(f) for f in filas])


async def stock_kardex(db: AsyncSession, company_id, warehouse_id: str | None = None) -> dict:
    """06-18: la última foto de fin de mes más los movimientos posteriores tiene que dar la existencia de hoy. Lista solo lo que no cierra.
    Los depósitos que no salieron en esa foto quedan afuera: no se sabe con cuánto arrancaron."""
    p = {"c": str(company_id), "w": warehouse_id or None}
    foto = (await db.execute(text("""SELECT max(fecha) FROM stock_fotos WHERE company_id = :c AND fecha < CAST(:lim AS date)
        AND fecha = (date_trunc('month', fecha) + interval '1 month - 1 day')::date"""), {"c": p["c"], "lim": hoy_py() - timedelta(days=5)})).scalar()
    filas = [] if not foto else (await db.execute(text("""
        WITH f AS (SELECT warehouse_id, product_id, sum(cantidad) AS n FROM stock_fotos WHERE company_id = :c AND fecha = :foto GROUP BY 1, 2),
        m AS (SELECT warehouse_id, product_id, sum(cantidad) AS n FROM inventory_movements
              WHERE company_id = :c AND created_at >= (CAST(:foto AS date) + 1)::timestamp AT TIME ZONE 'America/Asuncion' GROUP BY 1, 2),
        h AS (SELECT s.warehouse_id, s.product_id, sum(s.cantidad) AS n FROM stock s JOIN warehouses w ON w.id = s.warehouse_id
              WHERE w.company_id = :c GROUP BY 1, 2)
        SELECT w.nombre AS deposito, p.sku AS codigo, p.nombre AS producto, COALESCE(f.n, 0)::float AS foto, COALESCE(m.n, 0)::float AS movimientos,
               (COALESCE(f.n, 0) + COALESCE(m.n, 0))::float AS esperado, COALESCE(h.n, 0)::float AS stock,
               (COALESCE(h.n, 0) - COALESCE(f.n, 0) - COALESCE(m.n, 0))::float AS diferencia,
               ceil((COALESCE(h.n, 0) - COALESCE(f.n, 0) - COALESCE(m.n, 0)) * COALESCE(p.costo_promedio, 0))::bigint AS valor
        FROM f FULL JOIN m USING (warehouse_id, product_id) FULL JOIN h USING (warehouse_id, product_id)
        JOIN products p ON p.id = product_id JOIN warehouses w ON w.id = warehouse_id
        WHERE p.activo AND COALESCE(p.tipo, 'producto') <> 'servicio' AND (CAST(:w AS uuid) IS NULL OR warehouse_id = CAST(:w AS uuid))
          AND COALESCE(h.n, 0) <> COALESCE(f.n, 0) + COALESCE(m.n, 0)
          AND warehouse_id IN (SELECT warehouse_id FROM stock_fotos WHERE company_id = :c AND fecha = :foto)
        ORDER BY abs((COALESCE(h.n, 0) - COALESCE(f.n, 0) - COALESCE(m.n, 0)) * COALESCE(p.costo_promedio, 0)) DESC"""), p | {"foto": foto})).mappings().all()
    return _informe(f"Existencia contra movimientos desde el {foto:%d/%m/%Y}" if foto else "Falta una foto de fin de mes para comparar", [
        ("deposito", "Depósito", "texto"), ("codigo", "Código", "texto"), ("producto", "Producto", "texto"), ("foto", "En la foto", "numero"),
        ("movimientos", "Movimientos", "numero"), ("esperado", "Debería haber", "numero"), ("stock", "Hay", "numero"),
        ("diferencia", "Diferencia", "numero"), ("valor", "Valor al costo", "gs")], [dict(f) for f in filas])


async def detalle_ventas(db: AsyncSession, company_id, desde: date, hasta: date, supplier_id: str | None = None, limite: int | None = None) -> dict:
    """08-28: el detalle plano de Consparesa, renglón por renglón, para armar tablas propias en Excel. Las notas de crédito van en negativo.
    La pantalla pide las primeras filas y los totales de todo; el Excel, todas."""
    p = {"c": str(company_id), "d": desde, "h": hasta, "s": supplier_id or None, "n": limite}
    base = f"""
        SELECT to_char(s.fecha AT TIME ZONE 'America/Asuncion', 'YYYY-MM') AS mes, (s.fecha AT TIME ZONE 'America/Asuncion')::date::text AS fecha,
               CASE WHEN s.tipo_comprobante IN {NOTAS} THEN CASE WHEN s.es_descuento THEN 'Nota por descuento' ELSE 'Devolución' END ELSE 'Venta' END AS tipo,
               COALESCE(s.factura_numero, s.numero) AS factura, w.nombre AS deposito, u.razon_social AS proveedor, s.vendedor_codigo AS cod_vendedor, {NOMBRE_EMPLEADO} AS vendedor,
               c.codigo_legacy AS cod_cliente, c.razon_social AS cliente, c.ciudad, c.barrio, c.subramo_nombre AS subramo, c.canal_venta AS canal,
               pc.nombre AS categoria, l.nombre AS linea, p.sku AS codigo, COALESCE(p.nombre, i.descripcion) AS producto, p.codisap,
               (x.signo * i.cantidad)::float AS cantidad, round(x.signo * i.cantidad / NULLIF(p.unidades_por_caja, 0), 4)::float AS cajas,
               round(x.signo * i.cantidad * COALESCE(p.peso_bruto_kg, p.peso_kg), 3)::float AS kilos,
               i.precio_unitario::bigint AS precio, COALESCE(i.descuento_pct, 0)::float AS dto,
               i.total::bigint AS total, COALESCE(i.iva_monto, 0)::bigint AS iva, (i.total - COALESCE(i.iva_monto, 0))::bigint AS neto,
               ceil(x.signo * i.cantidad * COALESCE(i.costo_unitario, 0))::bigint AS costo
        FROM sales s JOIN sale_items i ON i.sale_id = s.id
        CROSS JOIN LATERAL (SELECT CASE WHEN i.total < 0 OR s.tipo_comprobante IN {NOTAS} THEN -1 ELSE 1 END AS signo) x
        LEFT JOIN products p ON p.id = i.product_id LEFT JOIN suppliers u ON u.id = p.supplier_id
        LEFT JOIN product_categories pc ON pc.id = COALESCE(p.category_id, p.categoria_id) LEFT JOIN product_lines l ON l.id = p.linea_id
        LEFT JOIN warehouses w ON w.id = s.warehouse_id LEFT JOIN customers c ON c.id = s.customer_id
        LEFT JOIN employees e ON e.company_id = s.company_id AND e.codigo = s.vendedor_codigo
        WHERE s.company_id = :c AND {RANGO} AND s.estado IN ({HECHAS}) AND (CAST(:s AS uuid) IS NULL OR p.supplier_id = CAST(:s AS uuid))"""
    filas = [dict(f) for f in (await db.execute(text(base + " ORDER BY s.fecha, factura, producto LIMIT CAST(:n AS bigint)"), p)).mappings()]
    inf = _informe("Detalle de ventas", [
        ("mes", "Mes", "texto"), ("fecha", "Fecha", "fecha"), ("tipo", "Tipo", "texto"), ("factura", "Factura", "texto"), ("deposito", "Depósito", "texto"),
        ("proveedor", "Proveedor", "texto"), ("cod_vendedor", "Cód. vendedor", "texto"), ("vendedor", "Vendedor", "texto"), ("cod_cliente", "Cód. cliente", "texto"),
        ("cliente", "Cliente", "texto"), ("ciudad", "Ciudad", "texto"), ("barrio", "Barrio", "texto"), ("subramo", "Subramo", "texto"), ("canal", "Canal", "texto"),
        ("categoria", "Categoría", "texto"), ("linea", "Línea", "texto"), ("codigo", "Código", "texto"), ("producto", "Producto", "texto"), ("codisap", "Código SAP", "texto"),
        ("cantidad", "Cantidad", "numero+"), ("cajas", "Cajas", "numero+"), ("kilos", "Kilos", "numero+"), ("precio", "Precio", "numero"), ("dto", "Dto. %", "numero"),
        ("total", "Total", "gs"), ("iva", "IVA", "gs"), ("neto", "Sin IVA", "gs"), ("costo", "Costo", "gs")], filas)
    if limite:
        t = (await db.execute(text(f"SELECT count(*) AS n, {', '.join(f'COALESCE(sum({k}), 0) AS {k}' for k in inf['totales'])} FROM ({base}) z"), p)).mappings().one()
        inf["totales"], inf["cantidad"] = {k: float(t[k]) for k in inf["totales"]}, t["n"]
    return inf


SIN_MOVIMIENTO = """
    SELECT p.id::text AS id, u.razon_social AS proveedor, p.sku AS codigo, p.nombre AS producto, c.ultima::text AS ultima, CAST(:hoy AS date) - c.ultima AS dias
    FROM products p JOIN LATERAL (
        SELECT max((o.fecha AT TIME ZONE 'America/Asuncion')::date) AS ultima FROM purchase_order_items i JOIN purchase_orders o ON o.id = i.purchase_order_id
        WHERE i.product_id = p.id AND o.estado NOT IN ('cancelado', 'rechazado', 'borrador')) c ON true
    LEFT JOIN suppliers u ON u.id = p.supplier_id
    WHERE p.company_id = :c AND p.activo AND COALESCE(p.tipo, 'producto') <> 'servicio' AND CAST(:hoy AS date) - c.ultima > :dias
      AND NOT EXISTS (SELECT 1 FROM stock s WHERE s.product_id = p.id AND s.cantidad <> 0)"""


async def sin_movimiento(db: AsyncSession, company_id, dias: int = 300, supplier_id: str | None = None) -> dict:
    """06-19: sin existencia en ningún depósito y sin compras hace más de `dias`. Los que nunca se compraron no entran, igual que en el legacy."""
    filas = (await db.execute(text(SIN_MOVIMIENTO + " AND (CAST(:s AS uuid) IS NULL OR p.supplier_id = CAST(:s AS uuid)) ORDER BY dias DESC, codigo"),
                              {"c": str(company_id), "hoy": hoy_py(), "dias": dias, "s": supplier_id or None})).mappings().all()
    return _informe("Productos sin existencia ni compras", [
        ("proveedor", "Proveedor", "texto"), ("codigo", "Código", "texto"), ("producto", "Producto", "texto"),
        ("ultima", "Última compra", "fecha"), ("dias", "Días", "numero")], [dict(f) for f in filas])


async def inactivar(db: AsyncSession, company_id, ids: list[uuid.UUID], dias: int = 300) -> int:
    """Inactiva solo los que siguen cumpliendo la condición: entre que se listaron y se confirmó pudo entrar mercadería."""
    r = await db.execute(text(f"UPDATE products SET activo = false, updated_at = now() WHERE id IN (SELECT CAST(id AS uuid) FROM ({SIN_MOVIMIENTO}) x) AND id = ANY(CAST(:ids AS uuid[]))"),
                         {"c": str(company_id), "hoy": hoy_py(), "dias": dias, "ids": [str(i) for i in ids]})
    await db.commit()
    return r.rowcount


async def informe(db: AsyncSession, company_id, cual: str, desde: date | None, hasta: date | None, por: str, dias: int,
                  supplier_id: uuid.UUID | None, warehouse_id: uuid.UUID | None, limite: int | None = None) -> dict:
    s, w = (str(x) if x else None for x in (supplier_id, warehouse_id))
    if cual == "sin_compra":
        return await clientes_sin_compra(db, company_id, dias, s)
    if cual == "dias_stock":
        return await dias_de_stock(db, company_id, s, w)
    if cual == "stock_kardex":
        return await stock_kardex(db, company_id, w)
    if cual == "sin_movimiento":
        return await sin_movimiento(db, company_id, dias, s)
    hasta = hasta or hoy_py()
    if cual == "detalle":
        return await detalle_ventas(db, company_id, desde or hasta.replace(day=1), hasta, s, limite)
    return await descuentos(db, company_id, desde or hasta.replace(day=1), hasta, por)


def a_excel(inf: dict) -> bytes:
    if len(inf["filas"]) > 5000:  # decenas de miles de renglones: sin adornos y sin cargarlo entero en memoria
        wb = Workbook(write_only=True)
        ws = wb.create_sheet("Informe")
        ws.append([c["titulo"] for c in inf["columnas"]])
        claves = [c["clave"] for c in inf["columnas"]]
        for f in inf["filas"]:
            ws.append([f[k] for k in claves])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
    wb = Workbook()
    ws = wb.active
    ws.title = "Informe"
    _write_title(ws, inf["titulo"], None, None)
    cols = inf["columnas"]
    _write_data(ws, [c["titulo"] for c in cols], [[f[c["clave"]] for c in cols] for f in inf["filas"]])
    for i, c in enumerate(cols, 1):
        ws.column_dimensions[get_column_letter(i)].width = 32 if c["tipo"] == "texto" and c["clave"] not in ("codigo", "nota", "factura") else 18
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
