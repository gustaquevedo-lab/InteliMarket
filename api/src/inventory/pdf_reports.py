"""Reporte PDF del Kardex de Inventario (General y por Producto).
Sincronizado 1:1 con los filtros activos en pantalla, zona horaria America/Asuncion
(Regla 5), formato horizontal ejecutivo A4 Landscape, preservación de decimales en
pesables y cumplimiento estricto de moneda sin prefijo 'Gs.' (Regla 10).
"""
from __future__ import annotations

import io
from datetime import date, datetime, timezone
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.lib.colors import HexColor
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

from api.src.integrated_finance.pdf_reports import (
    _base_landscape_doc,
    _build,
    _company_landscape_header,
    _fmt_gs,
    _totals_table,
    FONT_BOLD,
    FONT_REGULAR,
    GRAY_LIGHT,
    GREEN,
    PRIMARY_COLOR,
    RED,
    WHITE,
)

PY_TZ = ZoneInfo("America/Asuncion")

TIPO_LABELS: dict[str, str] = {
    "entrada_compra": "Compra Recibida",
    "entrada_compra_legacy": "Compra Histórica",
    "recepcion_compra": "Recepción Compra",
    "cancelacion_recepcion": "Anul. Recepción",
    "devolucion_proveedor": "Dev. a Proveedor",
    "salida_venta": "Venta POS/Fact.",
    "salida_venta_legacy": "Venta Histórica",
    "salida_venta_kit": "Venta Kit/Combo",
    "entrada_cancelacion_venta": "Anul. Venta",
    "entrada_devolucion": "Dev. Cliente",
    "salida_picking": "Salida Picking",
    "saldo_inicial": "Saldo Inicial",
    "ajuste": "Ajuste Stock",
    "ajuste_positivo": "Ajuste (+)",
    "ajuste_negativo": "Ajuste (-)",
    "salida_ajuste": "Ajuste Salida",
    "ajuste_conteo": "Ajuste Toma Física",
    "inventario_fisico": "Toma Física",
    "correccion_sistema": "Corrección Sist.",
    "merma": "Merma / Baja",
    "transferencia_entrada": "Transf. Entrada",
    "transferencia_salida": "Transf. Salida",
    "fraccionamiento_entrada": "Fracc. Entrada",
    "fraccionamiento_salida": "Fracc. Salida",
    "entrada_produccion": "Prod. Entrada",
    "salida_produccion": "Prod. Salida",
    "entrada": "Entrada",
    "salida": "Salida",
}

TIPO_FILTER_NAMES: dict[str, str] = {
    "COMPRAS": "Compras y Recepciones",
    "VENTAS": "Ventas y Devoluciones POS",
    "ENTRADA": "Todas las Entradas (+)",
    "SALIDA": "Todas las Salidas (-)",
    "AJUSTE": "Ajustes y Tomas Físicas",
    "MERMA": "Bajas por Merma",
    "TRANSFERENCIA": "Transferencias y Fraccionamiento",
}


def _fmt_dt_py(val) -> str:
    if val is None:
        return "—"
    if isinstance(val, datetime):
        dt = val if val.tzinfo is not None else val.replace(tzinfo=timezone.utc)
        return dt.astimezone(PY_TZ).strftime("%d/%m/%Y %H:%M")
    return str(val)


def _fmt_qty(val, signed: bool = False) -> str:
    if val is None:
        return "—"
    num = round(float(val), 3)
    if abs(num) < 1e-9:
        return "0"
    sign = "+" if (signed and num > 0) else ("-" if num < 0 else "")
    abs_num = abs(num)
    if abs(abs_num - round(abs_num)) < 1e-6:
        int_part = f"{int(round(abs_num)):,}".replace(",", ".")
        return f"{sign}{int_part}"
    formatted = f"{abs_num:,.3f}".replace(",", "X").replace(".", ",").replace("X", ".")
    formatted = formatted.rstrip("0").rstrip(",")
    return f"{sign}{formatted}"


def _human_tipo(tipo: str | None) -> str:
    if not tipo:
        return "Movimiento"
    raw = tipo.strip()
    return TIPO_LABELS.get(raw.lower(), raw.replace("_", " ").title())


def _period_label(fecha_desde: date | None, fecha_hasta: date | None) -> str:
    if fecha_desde and fecha_hasta:
        return f"Del {fecha_desde.strftime('%d/%m/%Y')} al {fecha_hasta.strftime('%d/%m/%Y')}"
    if fecha_desde:
        return f"Desde el {fecha_desde.strftime('%d/%m/%Y')} hasta la fecha"
    if fecha_hasta:
        return f"Historial hasta el {fecha_hasta.strftime('%d/%m/%Y')}"
    return "Historial completo acumulado"


def generate_kardex_pdf(
    company: dict,
    movements: list[dict],
    fecha_desde: date | None,
    fecha_hasta: date | None,
    generated_by: str = "",
    summary: dict | None = None,
    warehouse_nombre: str | None = None,
    tipo: str | None = None,
    search: str | None = None,
) -> bytes:
    buffer = io.BytesIO()
    summary = summary or {}
    modo = summary.get("modo") or "general"
    productos_detalle: list[dict] = summary.get("productos_detalle") or []

    periodo_str = _period_label(fecha_desde, fecha_hasta)
    filtros_extra: list[str] = []
    if warehouse_nombre:
        filtros_extra.append(f"Depósito: {warehouse_nombre}")
    else:
        filtros_extra.append("Depósito: Todos (Consolidado)")
    if tipo:
        filtros_extra.append(f"Tipo: {TIPO_FILTER_NAMES.get(tipo.upper(), _human_tipo(tipo))}")
    if search and search.strip():
        filtros_extra.append(f"Filtro texto: \"{search.strip()}\"")

    if modo == "producto" and len(productos_detalle) == 1:
        p = productos_detalle[0]
        doc_title = f"Kardex - {p['sku']} {p['nombre']}"
        report_title = f"Kardex de Producto · SKU {p['sku']} — {p['nombre']} ({p['unidad_medida']})"
    elif modo == "multi_producto" and productos_detalle:
        doc_title = f"Kardex Filtrado ({len(productos_detalle)} productos)"
        report_title = f"Kardex por Productos Seleccionados ({len(productos_detalle)} SKUs)"
    else:
        doc_title = "Libro Kardex General"
        report_title = "Libro Kardex General & Trazabilidad de Inventario"

    subtitle = f"{periodo_str}  ·  {'  |  '.join(filtros_extra)}"
    doc, styles = _base_landscape_doc(buffer, doc_title, company, generated_by)
    elements = _company_landscape_header(company, styles, report_title, subtitle, generated_by)

    total_movs = int(summary.get("total_movimientos") if summary else len(movements))
    total_entradas = float(summary.get("total_entradas") if summary else sum(float(m.get("cantidad") or 0) for m in movements if float(m.get("cantidad") or 0) > 0))
    total_salidas = float(summary.get("total_salidas") if summary else sum(float(m.get("cantidad") or 0) for m in movements if float(m.get("cantidad") or 0) < 0))
    neto_periodo = total_entradas + total_salidas

    if modo == "producto" and len(productos_detalle) == 1:
        p = productos_detalle[0]
        um = p.get("unidad_medida") or "UN"
        tiene_subfiltro = bool(summary.get("tiene_subfiltro"))
        resumen_rows = [
            ("Producto Auditado", f"[{p['sku']}] {p['nombre']}", False),
            ("Saldo Inicial al inicio del período", f"{_fmt_qty(p.get('saldo_inicial', 0))} {um}", False),
            (
                "(+) Entradas del período" + (" (según filtro)" if tiene_subfiltro else ""),
                f"{_fmt_qty(total_entradas, signed=True)} {um}  ({int(summary.get('movimientos_entrada') or 0)} mov.)",
                False,
            ),
            (
                "(-) Salidas del período" + (" (según filtro)" if tiene_subfiltro else ""),
                f"{_fmt_qty(total_salidas, signed=True)} {um}  ({int(summary.get('movimientos_salida') or 0)} mov.)",
                False,
            ),
            ("(=) Variación Neta del período", f"{_fmt_qty(neto_periodo, signed=True)} {um}", False),
            ("(=) Saldo Final al cierre del período", f"{_fmt_qty(p.get('saldo_final', 0))} {um}", True),
            ("Existencia física actual en sistema", f"{_fmt_qty(p.get('stock_actual', 0))} {um}", False),
        ]
    elif modo == "multi_producto" and productos_detalle:
        resumen_rows = [
            ("Productos seleccionados", str(len(productos_detalle)), False),
            ("Movimientos registrados en el período", f"{total_movs:,}".replace(",", "."), False),
            ("Saldo Inicial combinado", _fmt_qty(summary.get("saldo_inicial", 0)), False),
            ("(+) Entradas combinadas del período", _fmt_qty(total_entradas, signed=True), False),
            ("(-) Salidas combinadas del período", _fmt_qty(total_salidas, signed=True), False),
            ("(=) Variación Neta del período", _fmt_qty(neto_periodo, signed=True), False),
            ("(=) Saldo Final combinado", _fmt_qty(summary.get("saldo_final", 0)), True),
        ]
    else:
        productos_distintos = int(summary.get("productos_con_movimiento") if summary else len({m.get("product_id") for m in movements}))
        resumen_rows = [
            ("Movimientos en el período", f"{total_movs:,}".replace(",", "."), False),
            ("Productos distintos con movimiento", f"{productos_distintos:,}".replace(",", "."), False),
            ("(+) Total Entradas del período", _fmt_qty(total_entradas, signed=True), False),
            ("(-) Total Salidas del período", _fmt_qty(total_salidas, signed=True), False),
            ("(=) Variación Neta del período", _fmt_qty(neto_periodo, signed=True), True),
        ]

    elements.append(_totals_table(resumen_rows))
    elements.append(Spacer(1, 6))

    # Tabla resumen por producto cuando se seleccionan 2+ productos
    if modo == "multi_producto" and len(productos_detalle) > 1:
        elements.append(Paragraph("Resumen por Producto Seleccionado", styles["SectionTitle"]))
        p_rows = [[
            Paragraph("SKU", styles["CellHead"]),
            Paragraph("Producto", styles["CellHead"]),
            Paragraph("UM", styles["CellHeadCenter"]),
            Paragraph("Saldo Inicial", styles["CellHeadRight"]),
            Paragraph("Entradas (+)", styles["CellHeadRight"]),
            Paragraph("Salidas (-)", styles["CellHeadRight"]),
            Paragraph("Neto Período", styles["CellHeadRight"]),
            Paragraph("Saldo Final", styles["CellHeadRight"]),
            Paragraph("Stock Actual", styles["CellHeadRight"]),
        ]]
        for pd_item in productos_detalle:
            p_rows.append([
                Paragraph(escape(str(pd_item.get("sku") or "")), styles["CellText"]),
                Paragraph(escape(str(pd_item.get("nombre") or "")), styles["CellTextBold"]),
                Paragraph(escape(str(pd_item.get("unidad_medida") or "UN")), styles["CellText"]),
                Paragraph(_fmt_qty(pd_item.get("saldo_inicial", 0)), styles["CellNum"]),
                Paragraph(_fmt_qty(pd_item.get("entradas", 0), signed=True), styles["CellNum"]),
                Paragraph(_fmt_qty(pd_item.get("salidas", 0), signed=True), styles["CellNum"]),
                Paragraph(_fmt_qty(pd_item.get("neto", 0), signed=True), styles["CellNumBold"]),
                Paragraph(_fmt_qty(pd_item.get("saldo_final", 0)), styles["CellNumBold"]),
                Paragraph(_fmt_qty(pd_item.get("stock_actual", 0)), styles["CellNum"]),
            ])
        pt = Table(
            p_rows,
            colWidths=[24 * mm, 87 * mm, 14 * mm, 24 * mm, 25 * mm, 25 * mm, 24 * mm, 25 * mm, 25 * mm],
            repeatRows=1,
        )
        pt.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), HexColor("#E2E8F0")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, GRAY_LIGHT]),
            ("GRID", (0, 0), (-1, -1), 0.25, HexColor("#CBD5E1")),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        elements.append(pt)
        elements.append(Spacer(1, 8))

    if not movements:
        elements.append(Paragraph("Sin movimientos registrados para los filtros y período seleccionados.", styles["Small"]))
        _build(doc, elements)
        return buffer.getvalue()

    if total_movs > len(movements):
        elements.append(
            Paragraph(
                f"<i>Nota de auditoría: El reporte PDF detalla los {len(movements):,} movimientos más recientes de un total de "
                f"{total_movs:,} en el período (los totales superiores sí reflejan el 100% del período). "
                f"Para detalle masivo descargue en Excel o acote por producto/fechas.</i>".replace(",", "."),
                styles["Small"],
            )
        )
        elements.append(Spacer(1, 4))

    # Detalle de Movimientos (A4 Landscape: 273mm exactos)
    single_product = modo == "producto" and len(productos_detalle) == 1
    if single_product:
        header = ["Fecha / Hora", "Tipo Movimiento", "Depósito", "Entrada (+)", "Salida (-)", "Saldo Acum.", "Costo Unit.", "Usuario", "Motivo / Comprobante"]
        col_widths = [27 * mm, 32 * mm, 36 * mm, 22 * mm, 22 * mm, 24 * mm, 22 * mm, 26 * mm, 62 * mm]
        num_start_col, num_end_col = 3, 6
        ent_col, sal_col = 3, 4
    else:
        header = ["Fecha / Hora", "Tipo", "SKU", "Producto", "Depósito", "Entrada (+)", "Salida (-)", "Saldo", "Costo Unit.", "Usuario", "Motivo"]
        col_widths = [24 * mm, 26 * mm, 18 * mm, 52 * mm, 28 * mm, 19 * mm, 19 * mm, 19 * mm, 18 * mm, 18 * mm, 32 * mm]
        num_start_col, num_end_col = 5, 8
        ent_col, sal_col = 5, 6

    data = [header]
    for m in movements:
        cantidad = float(m.get("cantidad") or 0)
        entrada_str = _fmt_qty(cantidad, signed=True) if cantidad > 0 else "—"
        salida_str = _fmt_qty(cantidad, signed=True) if cantidad < 0 else "—"
        saldo_val = m.get("saldo_acumulado")
        saldo_str = _fmt_qty(saldo_val) if saldo_val is not None else "—"
        costo_str = _fmt_gs(m.get("costo_unitario") or 0)
        fecha_str = _fmt_dt_py(m.get("created_at"))
        tipo_str = _human_tipo(m.get("tipo"))
        wh_str = (m.get("warehouse_nombre") or "Depósito Central")[:24]
        user_str = (m.get("user_nombre") or "—")[:18]
        motivo_raw = m.get("motivo") or "Movimiento operativo"

        if single_product:
            data.append([
                fecha_str,
                tipo_str[:22],
                wh_str,
                entrada_str,
                salida_str,
                saldo_str,
                costo_str,
                user_str,
                motivo_raw[:48],
            ])
        else:
            data.append([
                fecha_str,
                tipo_str[:18],
                str(m.get("product_sku") or "")[:12],
                (m.get("product_nombre") or "Producto")[:34],
                wh_str[:18],
                entrada_str,
                salida_str,
                saldo_str,
                costo_str,
                user_str[:12],
                motivo_raw[:24],
            ])

    t = Table(data, colWidths=col_widths, repeatRows=1)
    style_cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTNAME", (0, 1), (-1, -1), FONT_REGULAR),
        ("FONTSIZE", (0, 0), (-1, -1), 6.5),
        ("ALIGN", (num_start_col, 0), (num_end_col, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, GRAY_LIGHT]),
        ("GRID", (0, 0), (-1, -1), 0.2, HexColor("#E2E8F0")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
    ]
    for i, m in enumerate(movements, start=1):
        cantidad = float(m.get("cantidad") or 0)
        if cantidad > 0:
            style_cmds.append(("TEXTCOLOR", (ent_col, i), (ent_col, i), GREEN))
            style_cmds.append(("FONTNAME", (ent_col, i), (ent_col, i), FONT_BOLD))
        elif cantidad < 0:
            style_cmds.append(("TEXTCOLOR", (sal_col, i), (sal_col, i), RED))
            style_cmds.append(("FONTNAME", (sal_col, i), (sal_col, i), FONT_BOLD))
        if m.get("saldo_acumulado") is not None:
            saldo_idx = sal_col + 1
            style_cmds.append(("FONTNAME", (saldo_idx, i), (saldo_idx, i), FONT_BOLD))

    t.setStyle(TableStyle(style_cmds))
    elements.append(t)

    _build(doc, elements)
    return buffer.getvalue()
