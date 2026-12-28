"""Avance del mes con PARESA (08-24): ventas, devoluciones y compras en cajas unitarias, por día y por línea contra la meta.

Son los dos informes que la gerencia abría en la web de Columbia (RESUMEN_DE_VENTAS_Y_COMPRAS_POR_DIA_PARESA y
RESUMEN_VTAS_COMPRAS_METAS_LINEA_PARESA). Mismas reglas: sin servicios, sin notas por descuento y la compra por la
fecha de la factura del proveedor, no por la de carga.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.paresa.service import PROVEEDOR_PARESA

ASUNCION = ZoneInfo("America/Asuncion")
DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
_NOTA = "LOWER(COALESCE(s.tipo_comprobante, '')) IN ('notacredito', 'nota_credito')"
_UC = "si.cantidad * COALESCE(p.caja_unitaria_factor, 0)"

# Primero las líneas del mes y después el proveedor: al revés, la base recorre toda la historia de cada producto (20 s contra 1).
VENTAS = text(f"""
    WITH si AS MATERIALIZED (
        SELECT (s.fecha AT TIME ZONE 'America/Asuncion')::date AS dia, {_NOTA} AS nota, i.product_id, i.cantidad
        FROM sales s
        JOIN sale_items i ON i.sale_id = s.id
        WHERE s.company_id = :cid AND s.fecha >= :desde AND s.fecha < :hasta
          AND s.estado NOT IN ('anulado', 'cancelado')
          AND NOT ({_NOTA} AND COALESCE(s.es_descuento, false))
          AND (CAST(:vendedor AS text) IS NULL OR s.vendedor_codigo = :vendedor)
    )
    SELECT si.dia, p.linea_id,
           SUM(CASE WHEN si.nota THEN 0 ELSE {_UC} END) AS ventas,
           SUM(CASE WHEN si.nota THEN {_UC} ELSE 0 END) AS devoluciones
    FROM si
    JOIN products p ON p.id = si.product_id
    JOIN suppliers sup ON sup.id = p.supplier_id
    WHERE COALESCE(p.tipo, 'producto') <> 'servicio' AND {PROVEEDOR_PARESA}
    GROUP BY 1, 2""")

COMPRAS = text(f"""
    SELECT COALESCE(o.fecha_documento, (o.fecha AT TIME ZONE 'America/Asuncion')::date) AS dia, p.linea_id,
           SUM({_UC}) AS compras
    FROM purchase_orders o
    JOIN purchase_order_items si ON si.purchase_order_id = o.id
    JOIN products p ON p.id = si.product_id
    JOIN suppliers sup ON sup.id = p.supplier_id
    WHERE o.company_id = :cid AND o.estado = 'recibido'
      AND COALESCE(o.fecha_documento, (o.fecha AT TIME ZONE 'America/Asuncion')::date) >= :d
      AND COALESCE(o.fecha_documento, (o.fecha AT TIME ZONE 'America/Asuncion')::date) < :h
      AND COALESCE(p.tipo, 'producto') <> 'servicio' AND {PROVEEDOR_PARESA}
    GROUP BY 1, 2""")

STOCK = text(f"""
    SELECT p.linea_id, SUM({_UC}) AS stock
    FROM stock si
    JOIN products p ON p.id = si.product_id
    JOIN suppliers sup ON sup.id = p.supplier_id
    WHERE p.company_id = :cid AND p.activo AND COALESCE(p.tipo, 'producto') <> 'servicio' AND {PROVEEDOR_PARESA}
    GROUP BY 1""")

# Las metas son las de cada vendedor por línea; la de la empresa es su suma. Si el mes trae las cargadas en Columbia, mandan esas.
METAS = text(f"""
    SELECT t.product_line_id AS linea_id, t.origen, SUM(t.cantidad_unidades) AS meta
    FROM sales_targets t
    JOIN sales_reps r ON r.id = t.sales_rep_id
    WHERE t.company_id = :cid AND t.periodo_tipo = 'mensual' AND t.periodo_inicio = :d AND t.product_line_id IS NOT NULL
      AND EXISTS (SELECT 1 FROM products p JOIN suppliers sup ON sup.id = p.supplier_id
                  WHERE p.linea_id = t.product_line_id AND {PROVEEDOR_PARESA})
      AND (CAST(:vendedor AS text) IS NULL OR r.funcionario_codigo = :vendedor)
    GROUP BY 1, 2""")


def _uc(valor) -> float:
    return float(Decimal(str(valor or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _logro(neto, meta) -> float | None:
    return round(float(neto) / float(meta) * 100, 1) if meta else None


def armar(ventas, compras, stock, metas, nombres: dict, por_vendedor: bool) -> dict:
    """Junta las cuatro consultas. Suma sin redondear y redondea solo lo que se muestra."""
    cero = Decimal(0)
    dias: dict[date, list] = {}
    lineas: dict[str | None, dict] = {}

    def linea(linea_id):
        return lineas.setdefault(str(linea_id) if linea_id else None,
                                 {"meta": cero, "ventas": cero, "devoluciones": cero, "compras": cero, "stock": cero})

    for r in ventas:
        d = dias.setdefault(r.dia, [cero, cero, cero])
        d[0] += r.ventas or 0
        d[1] += r.devoluciones or 0
        fila = linea(r.linea_id)
        fila["ventas"] += r.ventas or 0
        fila["devoluciones"] += r.devoluciones or 0
    for r in compras:
        dias.setdefault(r.dia, [cero, cero, cero])[2] += r.compras or 0
        linea(r.linea_id)["compras"] += r.compras or 0
    for r in stock:
        linea(r.linea_id)["stock"] += r.stock or 0
    cargadas = {r.origen for r in metas}
    for r in metas:
        if "metasvendedores" not in cargadas or r.origen == "metasvendedores":
            linea(r.linea_id)["meta"] += r.meta or 0

    def fila_linea(nombre, f):
        neto = f["ventas"] - f["devoluciones"]
        salida = {"linea": nombre, "meta": _uc(f["meta"]), "ventas": _uc(f["ventas"]), "devoluciones": _uc(f["devoluciones"]),
                  "neto": _uc(neto), "logro_pct": _logro(neto, f["meta"]), "falta": _uc(max(f["meta"] - neto, cero))}
        if not por_vendedor:
            salida |= {"compras": _uc(f["compras"]), "stock": _uc(f["stock"])}
        return salida

    total = {k: sum((f[k] for f in lineas.values()), cero) for k in ("meta", "ventas", "devoluciones", "compras", "stock")}
    con_datos = [(nombres.get(k) or "Sin línea", f) for k, f in lineas.items() if any(f.values())]
    return {
        "dias": [{"fecha": d.isoformat(), "dia": DIAS[d.weekday()], "ventas": _uc(v), "devoluciones": _uc(n), "neto": _uc(v - n),
                  **({} if por_vendedor else {"compras": _uc(c)})}
                 for d, (v, n, c) in sorted(dias.items())],
        "lineas": [fila_linea(n, f) for n, f in sorted(con_datos, key=lambda x: x[0].upper())],
        "total": fila_linea("Total", total),
    }


async def avance_del_mes(db: AsyncSession, company_id: str, mes: date, vendedor: str | None = None) -> dict:
    desde = mes.replace(day=1)
    hasta = date(desde.year + desde.month // 12, desde.month % 12 + 1, 1)
    p = {"cid": company_id, "vendedor": vendedor or None}
    ventas = (await db.execute(VENTAS, p | {
        "desde": datetime(desde.year, desde.month, 1, tzinfo=ASUNCION), "hasta": datetime(hasta.year, hasta.month, 1, tzinfo=ASUNCION),
    })).fetchall()
    metas = (await db.execute(METAS, p | {"d": desde})).fetchall()
    # lo comprado y lo que hay en el depósito no son de un vendedor
    compras = [] if vendedor else (await db.execute(COMPRAS, {"cid": company_id, "d": desde, "h": hasta})).fetchall()
    stock = [] if vendedor else (await db.execute(STOCK, {"cid": company_id})).fetchall()
    nombres = {str(r.id): r.nombre for r in (await db.execute(
        text("SELECT id, nombre FROM product_lines WHERE company_id = :cid"), {"cid": company_id})).fetchall()}
    return {"mes": desde.strftime("%Y-%m"), "vendedor": vendedor or None,
            **armar(ventas, compras, stock, metas, nombres, bool(vendedor))}
