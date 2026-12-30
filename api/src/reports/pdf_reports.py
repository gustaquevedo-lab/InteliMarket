"""Reportes financieros imprimibles — Fase 2 del overhaul de Reportes.

El Estado de Resultados NO se reimplementa acá -- se reusa tal cual
integrated_finance.pdf_reports.generate_pnl_pdf, que ya existe y ya se usa
en Contabilidad Integrada, alimentado con el motor de datos de Gerencial
(gerencial.service.get_pnl_data), que es el que ya cubre ventas + costo +
gastos reales de caja chica. Construir un tercer calculo de P&L acá
hubiera repetido exactamente el problema de motores duplicados que se
encontro y documento en Contabilidad Integrada Fase 4.

Lo que sí es nuevo acá es el Flujo de Caja detallado dia a dia, que no
tenia ninguna version imprimible -- reusa _compute_daily_cash_flow
(financial/service.py, el mismo motor real que ya alimenta el Flujo de
Caja premium de Cuentas por Pagar) y los helpers visuales compartidos de
integrated_finance.pdf_reports para mantener el mismo estilo que el resto
de los PDF del sistema.

Balance General queda deliberadamente FUERA de este overhaul: Capital
Social y Resultados Acumulados nunca recibieron un asiento de apertura
real (0 movimientos, ver auditoria de Contabilidad Integrada) -- generar
un Balance General hoy produciria un documento con aspecto oficial pero
que no cuadra (Activo != Pasivo + Patrimonio), mas enganoso que utíl.
"""

import io
from datetime import date

from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
from reportlab.lib.colors import HexColor, Color

from api.src.integrated_finance.pdf_reports import (
    _base_doc, _company_header, _company_landscape_header, _fmt_gs, _build, _totals_table,
    RED, GRAY_LIGHT, PRIMARY_COLOR, WHITE, FONT_BOLD,
)


def generate_cash_flow_pdf(company: dict, dias_calc: list[dict], dias: int, generated_by: str = "") -> bytes:
    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, "Flujo de Caja Proyectado", company, generated_by)
    elements = _company_header(
        company, styles, "Flujo de Caja Proyectado",
        f"Proyección a {dias} días — desde {date.today().strftime('%d/%m/%Y')}",
        generated_by,
    )

    if not dias_calc:
        elements.append(Paragraph("Sin cuentas bancarias activas ni movimientos proyectables.", styles["Small"]))
        _build(doc, elements)
        return buffer.getvalue()

    saldo_inicial = dias_calc[0]["saldo_inicial"]
    saldo_final = dias_calc[-1]["saldo_final_proyectado"]
    total_ingresos = sum(d["ingresos_estimados"] for d in dias_calc)
    total_egresos = sum(d["egresos_estimados"] for d in dias_calc)

    resumen_rows = [
        ("Saldo bancario actual", _fmt_gs(saldo_inicial), False),
        ("Total ingresos proyectados (CxC)", _fmt_gs(total_ingresos), False),
        ("Total egresos proyectados (CxP)", _fmt_gs(total_egresos), False),
        (f"Saldo proyectado a {dias} días", _fmt_gs(saldo_final), True),
    ]
    elements.append(_totals_table(resumen_rows))
    elements.append(Spacer(1, 10))

    # Para no imprimir 90 filas sueltas, se muestra semana a semana salvo
    # que el rango sea corto (30 días o menos, ahi se muestra dia a dia).
    filas = dias_calc if dias <= 30 else [d for i, d in enumerate(dias_calc) if i % 7 == 0 or d is dias_calc[-1]]

    header = ["Fecha", "Saldo Inicial", "Ingresos Est.", "Egresos Est.", "Saldo Proyectado"]
    data = [header]
    for d in filas:
        data.append([
            d["fecha"].strftime("%d/%m/%Y"),
            _fmt_gs(d["saldo_inicial"]),
            _fmt_gs(d["ingresos_estimados"]),
            _fmt_gs(d["egresos_estimados"]),
            _fmt_gs(d["saldo_final_proyectado"]),
        ])

    t = Table(data, colWidths=[26 * mm, 36 * mm, 34 * mm, 34 * mm, 36 * mm], repeatRows=1)
    style_cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (1, 0), (4, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, GRAY_LIGHT]),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
    ]
    for i, d in enumerate(filas, start=1):
        if d["saldo_final_proyectado"] < 0:
            style_cmds.append(("TEXTCOLOR", (4, i), (4, i), RED))
    t.setStyle(TableStyle(style_cmds))
    elements.append(t)

    negativos = [d for d in dias_calc if d["saldo_final_proyectado"] < 0]
    elements.append(Spacer(1, 10))
    if negativos:
        primer_negativo = negativos[0]
        estilo_alerta = styles["Small"]
        elements.append(Paragraph(
            f"⚠ Proyección de saldo negativo a partir del {primer_negativo['fecha'].strftime('%d/%m/%Y')} "
            f"({_fmt_gs(primer_negativo['saldo_final_proyectado'])}).",
            estilo_alerta,
        ))
    elements.append(Paragraph(
        "Ingresos = cuentas por cobrar con vencimiento en la fecha. Egresos = cuentas por pagar con vencimiento "
        "en la fecha. Es una proyección sobre lo ya facturado, no incluye ventas o compras futuras aún no registradas.",
        styles["Small"],
    ))

    _build(doc, elements)
    return buffer.getvalue()


def generate_sales_executive_pdf(company: dict, data: dict, fecha_desde: date | None = None, fecha_hasta: date | None = None, generated_by: str = "") -> bytes:
    """Genera el PDF institucional de 'Ventas con Utilidad' (7 líneas ejecutivas),
    desglose por medios de pago y desempeño por cajera."""
    from reportlab.lib.colors import HexColor
    from reportlab.lib.styles import ParagraphStyle
    from api.src.integrated_finance.pdf_reports import (
        _accent_bar, _fmt_gs, ACCENT_BLUE, GRAY_DARK, GRAY_LIGHT, GRAY_MEDIUM,
        GREEN, PRIMARY_COLOR, RED, WHITE, FONT_BOLD, FONT_REGULAR
    )

    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, "Informe Ejecutivo de Ventas y Rentabilidad", company, generated_by)

    # Subtítulo con período
    if fecha_desde and fecha_hasta:
        sub_text = f"Período auditado: {fecha_desde.strftime('%d/%m/%Y')} al {fecha_hasta.strftime('%d/%m/%Y')}"
    elif fecha_desde:
        sub_text = f"Desde {fecha_desde.strftime('%d/%m/%Y')} a la fecha"
    elif fecha_hasta:
        sub_text = f"Hasta {fecha_hasta.strftime('%d/%m/%Y')}"
    else:
        sub_text = "Ventas históricas consolidadas"

    elements = _company_header(company, styles, "Informe Ejecutivo de Ventas y Rentabilidad", sub_text, generated_by)
    elements.append(Spacer(1, 4 * mm))

    # 1. Franja ESTRUCTURA DE VENTAS Y UTILIDAD
    elements.append(_accent_bar("1. Estructura de Ventas y Rentabilidad Comercial (7 Líneas)"))
    elements.append(Spacer(1, 2 * mm))

    res = data.get("resumen", {})
    tot_vendido = res.get("total_vendido", 0)
    cmv = res.get("cmv", 0)
    utilidad_bruta = res.get("utilidad_bruta", 0)
    margen_pct = res.get("margen_bruto_pct", 0)
    descuentos = res.get("descuentos_pos", 0)
    devoluciones = res.get("devoluciones_nc", 0)
    neto = res.get("resultado_neto", 0)

    t1_data = [
        ["#", "Concepto Económico / Operativo", "Monto / %", "Naturaleza / Impacto"],
        ["1", "Facturación Bruta (Total Vendido)", _fmt_gs(tot_vendido), "Ventas brutas acumuladas en POS"],
        ["2", "Costo Mercadería Vendida (CMV)", _fmt_gs(cmv), "Costo promedio de reposición"],
        ["3", "Margen / Utilidad Comercial Bruta", _fmt_gs(utilidad_bruta), "Margen comercial bruto (L1 - L2)"],
        ["4", "% Margen Comercial Bruto", f"{margen_pct:.2f}%", "Rentabilidad bruta sobre ventas"],
        ["5", "Descuentos Otorgados en Cajas", _fmt_gs(descuentos), "Promociones y descuentos en POS"],
        ["6", "Devoluciones & Notas de Crédito", _fmt_gs(devoluciones), "Mercadería devuelta por clientes"],
        ["7", "RESULTADO COMERCIAL NETO", _fmt_gs(neto), "Utilidad neta comercial final (L3 - L6)"],
    ]

    t1 = Table(t1_data, colWidths=[10 * mm, 75 * mm, 45 * mm, 56 * mm])
    t1_style = [
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (2, 0), (2, -1), "RIGHT"),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, GRAY_LIGHT]),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
        # Fila 3: Margen Bruto
        ("FONTNAME", (0, 3), (-1, 3), FONT_BOLD),
        ("TEXTCOLOR", (2, 3), (2, 3), HexColor("#047857")),
        # Fila 7: Resultado Neto
        ("BACKGROUND", (0, 7), (-1, 7), HexColor("#DCFCE7")),
        ("FONTNAME", (0, 7), (-1, 7), FONT_BOLD),
        ("TEXTCOLOR", (0, 7), (-1, 7), HexColor("#14532D")),
        ("TEXTCOLOR", (2, 7), (2, 7), HexColor("#15803D")),
    ]
    if neto < 0:
        t1_style.append(("TEXTCOLOR", (2, 7), (2, 7), RED))
    t1.setStyle(TableStyle(t1_style))
    elements.append(t1)
    elements.append(Spacer(1, 5 * mm))

    # 2. Franja DESGLOSE POR MEDIOS DE PAGO
    elements.append(_accent_bar("2. Desglose por Medios de Pago y Cobranzas en Gaveta"))
    elements.append(Spacer(1, 2 * mm))

    medios = data.get("medios_pago", [])
    t2_data = [["Medio de Pago / Canal", "Moneda", "Operaciones", "Total Recaudado", "% Part."]]
    tot_ops = 0
    tot_monto_medios = 0.0

    for m in medios:
        tot_ops += m.get("cantidad", 0)
        tot_monto_medios += m.get("monto", 0.0)
        t2_data.append([
            m.get("etiqueta", m.get("forma_pago_raw", "")),
            m.get("moneda", "PYG"),
            str(m.get("cantidad", 0)),
            _fmt_gs(m.get("monto", 0)),
            f"{m.get('porcentaje', 0):.1f}%",
        ])

    t2_data.append([
        "TOTAL RECAUDADO",
        "—",
        str(tot_ops),
        _fmt_gs(tot_monto_medios),
        "100.0%",
    ])

    t2 = Table(t2_data, colWidths=[75 * mm, 20 * mm, 25 * mm, 45 * mm, 21 * mm])
    t2_style = [
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (2, 0), (4, -1), "RIGHT"),
        ("ALIGN", (1, 0), (1, -1), "CENTER"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, GRAY_LIGHT]),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
        # Fila Total
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#F1F5F9")),
        ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
    ]
    t2.setStyle(TableStyle(t2_style))
    elements.append(t2)
    elements.append(Spacer(1, 5 * mm))

    # 3. Franja DESEMPEÑO POR CAJERA / TURNO
    elements.append(_accent_bar("3. Rendimiento y Productividad por Cajera / Turno"))
    elements.append(Spacer(1, 2 * mm))

    cajeras = data.get("cajeras", [])
    t3_data = [["Cajera / Operador", "Turnos", "Tickets", "Total Ventas", "Descuentos", "Ticket Medio"]]
    tot_tix = 0
    tot_caj_sales = 0.0
    tot_desc = 0.0

    for c in cajeras:
        tot_tix += c.get("tickets", 0)
        tot_caj_sales += c.get("total_ventas", 0.0)
        tot_desc += c.get("descuentos", 0.0)
        t3_data.append([
            c.get("cajera", "Cajera"),
            str(c.get("turnos", 1)),
            str(c.get("tickets", 0)),
            _fmt_gs(c.get("total_ventas", 0)),
            _fmt_gs(c.get("descuentos", 0)),
            _fmt_gs(c.get("ticket_promedio", 0)),
        ])

    ticket_promedio_gen = round(tot_caj_sales / max(tot_tix, 1), 0)
    t3_data.append([
        "TOTAL LINEA DE CAJAS",
        "—",
        str(tot_tix),
        _fmt_gs(tot_caj_sales),
        _fmt_gs(tot_desc),
        _fmt_gs(ticket_promedio_gen),
    ])

    t3 = Table(t3_data, colWidths=[60 * mm, 18 * mm, 20 * mm, 38 * mm, 25 * mm, 25 * mm])
    t3_style = [
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, GRAY_LIGHT]),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
        # Fila Total
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#F1F5F9")),
        ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
    ]
    t3.setStyle(TableStyle(t3_style))
    elements.append(t3)
    elements.append(Spacer(1, 4 * mm))

    # Nota legal institucional
    elements.append(Paragraph(
        "<b>Nota de Auditoría:</b> Informe generado para GRUPO SANTA TERESA E.A.S. (Extra Supermercado Mayorista - RUC 80150377-9). "
        "Las ventas operan 100% en Guaraníes (PYG). Los valores registrados en monedas extranjeras (Reales R$ y Dólares US$) corresponden "
        "estrictamente a divisas recibidas como medio de cobro en gaveta conforme a la política fiscal vigente.",
        styles["Small"],
    ))

    _build(doc, elements)
    return buffer.getvalue()


def generate_inventory_valuation_pdf(company: dict, data: dict, fecha_corte: date | None = None, generated_by: str = "") -> bytes:
    """Genera el PDF institucional de Inventario Valorizado con desglose por
    proveedor, depósito y detalle de artículos a fecha de corte."""
    from reportlab.lib.colors import HexColor
    from api.src.integrated_finance.pdf_reports import (
        _accent_bar, _fmt_gs, ACCENT_BLUE, GRAY_DARK, GRAY_LIGHT, GRAY_MEDIUM,
        GREEN, PRIMARY_COLOR, RED, WHITE, FONT_BOLD, FONT_REGULAR
    )

    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, "Informe de Inventario Valorizado", company, generated_by)

    if fecha_corte:
        sub_text = f"Fecha de Corte: {fecha_corte.strftime('%d/%m/%Y')} — Reconstrucción histórica por Kardex"
    else:
        sub_text = f"Inventario Físico al Día — {date.today().strftime('%d/%m/%Y')}"

    elements = _company_header(company, styles, "Informe de Inventario Valorizado", sub_text, generated_by)
    elements.append(Spacer(1, 4 * mm))

    # 1. Resumen de Capital Inmovilizado
    elements.append(_accent_bar("1. Resumen Ejecutivo de Capital Inmovilizado en Stock"))
    elements.append(Spacer(1, 2 * mm))

    tot_val = data.get("total_value", 0)
    tot_skus = data.get("total_products", 0)
    tot_units = data.get("total_units", 0)

    t1_data = [
        ["Capital Total en Inventario", "Total SKUs Activos", "Total Unidades Físicas"],
        [_fmt_gs(tot_val), f"{tot_skus:,}".replace(",", "."), f"{int(tot_units):,}".replace(",", ".")],
    ]
    t1 = Table(t1_data, colWidths=[70 * mm, 58 * mm, 58 * mm])
    t1.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [HexColor("#F8FAFC")]),
        ("FONTNAME", (0, 1), (-1, 1), FONT_BOLD),
        ("TEXTCOLOR", (0, 1), (0, 1), HexColor("#047857")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
    ]))
    elements.append(t1)
    elements.append(Spacer(1, 5 * mm))

    # 2. Concentración por Proveedor
    elements.append(_accent_bar("2. Distribución de Capital Inmovilizado por Proveedor"))
    elements.append(Spacer(1, 2 * mm))

    suppliers = data.get("by_supplier", [])[:15]  # Top 15 proveedores
    t2_data = [["Proveedor", "SKUs", "Unidades", "Capital Valorizado", "% Stock"]]
    for s in suppliers:
        t2_data.append([
            s.get("supplier_name", "Sin Proveedor")[:35],
            str(s.get("total_products", 0)),
            f"{int(s.get('total_units', 0)):,}".replace(",", "."),
            _fmt_gs(s.get("total_value", 0)),
            f"{s.get('percentage', 0):.1f}%",
        ])

    t2 = Table(t2_data, colWidths=[75 * mm, 20 * mm, 25 * mm, 45 * mm, 21 * mm])
    t2.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (1, 0), (4, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, GRAY_LIGHT]),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
    ]))
    elements.append(t2)
    elements.append(Spacer(1, 5 * mm))

    # 2b. Concentración por Sección
    sections = data.get("by_section", [])
    if sections:
        elements.append(_accent_bar("2b. Distribución de Capital Inmovilizado por Sección"))
        elements.append(Spacer(1, 2 * mm))

        t2b_data = [["Sección", "SKUs", "Unidades", "Capital Valorizado", "% Stock"]]
        for sec in sections:
            t2b_data.append([
                sec.get("section_name", "Sin Sección")[:35],
                str(sec.get("total_products", 0)),
                f"{int(sec.get('total_units', 0)):,}".replace(",", "."),
                _fmt_gs(sec.get("total_value", 0)),
                f"{sec.get('percentage', 0):.1f}%",
            ])

        t2b = Table(t2b_data, colWidths=[75 * mm, 20 * mm, 25 * mm, 45 * mm, 21 * mm])
        t2b.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
            ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
            ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("ALIGN", (1, 0), (4, -1), "RIGHT"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, GRAY_LIGHT]),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
            ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
        ]))
        elements.append(t2b)
        elements.append(Spacer(1, 5 * mm))

    # 3. Muestra Detallada de Artículos
    elements.append(_accent_bar("3. Detalle de Artículos en Inventario (Top Valuados)"))
    elements.append(Spacer(1, 2 * mm))

    items = data.get("items", [])[:50]
    t3_data = [["SKU", "Descripción Producto", "Depósito", "Stock", "Costo Unit.", "Valor Total"]]
    for it in items:
        t3_data.append([
            it.get("sku", "")[:12],
            it.get("producto", "")[:35],
            it.get("warehouse_name", "")[:15],
            f"{it.get('stock', 0):g} {it.get('unidad_medida', 'UN')}",
            _fmt_gs(it.get("costo_unitario", 0)),
            _fmt_gs(it.get("valor_total", 0)),
        ])

    t3 = Table(t3_data, colWidths=[22 * mm, 62 * mm, 30 * mm, 24 * mm, 24 * mm, 24 * mm])
    t3.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("ALIGN", (3, 0), (5, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, GRAY_LIGHT]),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
    ]))
    elements.append(t3)
    elements.append(Spacer(1, 4 * mm))

    elements.append(Paragraph(
        "<b>Nota Fiscal:</b> Inventario valorizado a costo promedio ponderado de adquisición, conforme a la Ley 6380/19 "
        "y reglamentaciones de la DNIT para el ejercicio fiscal de Extra Supermercado Mayorista.",
        styles["Small"],
    ))

    _build(doc, elements)
    return buffer.getvalue()


def generate_sales_by_supplier_pdf(
    company: dict,
    items: list[dict],
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    generated_by: str = "",
    supplier_info: dict | None = None,
    product_items: list[dict] | None = None,
    payment_info: dict | None = None,
) -> bytes:
    from reportlab.lib.colors import HexColor
    buffer = io.BytesIO()
    periodo_str = f"{fecha_desde.strftime('%d/%m/%Y') if fecha_desde else 'Inicio'} al {fecha_hasta.strftime('%d/%m/%Y') if fecha_hasta else 'Hoy'}"

    # Caso 1: Reporte filtrado por un proveedor específico (con detalle de productos, precios y márgenes)
    if supplier_info and product_items is not None:
        prov_nombre = supplier_info.get("proveedor", "Proveedor")
        prov_ruc = supplier_info.get("ruc", "—")
        doc, styles = _base_doc_landscape(buffer, f"Ventas - {prov_nombre}", company, generated_by)
        elements = _company_landscape_header(
            company, styles, "AUDITORÍA DE VENTAS Y PRECIOS POR PROVEEDOR",
            f"Período evaluado: {periodo_str}",
            generated_by,
        )

        # Recuadro destacado del Proveedor horizontal (273 mm útiles)
        prov_box_data = [
            [
                Paragraph(f"<b>PROVEEDOR:</b> <font color='#047857' size=10><b>{prov_nombre.upper()}</b></font>", styles["Normal"]),
                Paragraph(f"<b>RUC:</b> <font size=10><b>{prov_ruc}</b></font>", styles["Normal"]),
            ],
            [
                Paragraph(f"<b>Período de Ventas:</b> {periodo_str}", styles["Small"]),
                Paragraph(f"<b>Total Artículos Registrados:</b> {len(product_items):,} SKUs", styles["Small"]),
            ]
        ]
        prov_box = Table(prov_box_data, colWidths=[185 * mm, 88 * mm])
        prov_box.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F0FDF4")),
            ("BOX", (0, 0), (-1, -1), 1, HexColor("#86EFAC")),
            ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#BBF7D0")),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ]))
        elements.append(prov_box)
        elements.append(Spacer(1, 3 * mm))

        if not product_items:
            elements.append(Paragraph(f"Sin ventas registradas para el proveedor <b>{prov_nombre}</b> (RUC: {prov_ruc}) en el período seleccionado.", styles["Small"]))
            _build(doc, elements)
            return buffer.getvalue()

        total_ventas = sum(it.get("total_ventas", 0) for it in product_items)
        total_costo = sum(it.get("costo_total", 0) for it in product_items)
        total_margen = total_ventas - total_costo
        total_unidades = sum(it.get("unidades_vendidas", 0) for it in product_items)
        margen_global_pct = round((total_margen / max(total_ventas, 1)) * 100, 1)

        monto_pagado_mes = payment_info.get("monto_pagado_mes", 0.0) if payment_info else 0.0
        monto_pagado_hist = payment_info.get("monto_pagado_historico", 0.0) if payment_info else 0.0
        cobertura_cmv = monto_pagado_mes - total_costo
        cobertura_lbl = f"+{_fmt_gs(cobertura_cmv)} (Al día)" if cobertura_cmv >= 0 else f"{_fmt_gs(cobertura_cmv)} (Pendiente)"

        elements.append(Paragraph("<b>1. Resumen Consolidado del Proveedor</b>", styles["SectionTitle"]))
        resumen_data = [
            ("Proveedor Auditado", f"{prov_nombre} (RUC: {prov_ruc})", False),
            ("Ventas Totales Registradas", _fmt_gs(total_ventas), False),
            ("Costo de Mercadería Vendida (CMV)", _fmt_gs(total_costo), False),
            ("Margen Bruto Comercial", f"{_fmt_gs(total_margen)} ({margen_global_pct}%)", True),
            ("Monto Pagado en el Mes (Tesorería)", _fmt_gs(monto_pagado_mes), False),
            ("Monto Pagado Acumulado Histórico", _fmt_gs(monto_pagado_hist), False),
            ("Liquidación vs. CMV del Período", cobertura_lbl, False),
            ("Total Artículos / SKUs Vendidos", str(len(product_items)), False),
            ("Total Unidades Despachadas", f"{total_unidades:,.0f}", False),
        ]
        # Totals table adaptada a 273mm
        t_res_data = [[label, valor] for label, valor, _ in resumen_data]
        t_res = Table(t_res_data, colWidths=[185 * mm, 88 * mm])
        t_res_style = [
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("ALIGN", (1, 0), (1, -1), "RIGHT"),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("ROWBACKGROUNDS", (0, 0), (-1, -1), [WHITE, GRAY_LIGHT]),
        ]
        for i, (_, _, es_total) in enumerate(resumen_data):
            if es_total:
                t_res_style.append(("FONTNAME", (0, i), (-1, i), FONT_BOLD))
                t_res_style.append(("LINEABOVE", (0, i), (-1, i), 0.75, HexColor("#0F172A")))
        t_res.setStyle(TableStyle(t_res_style))
        elements.append(t_res)
        elements.append(Spacer(1, 4 * mm))

        elements.append(Paragraph(f"<b>2. Detalle Completo de Artículos Vendidos, Precios y Márgenes ({len(product_items)} SKUs)</b>", styles["SectionTitle"]))
        t_data = [["#", "SKU", "Código Barra", "Descripción del Producto", "Unid.", "Costo Un.", "PVP Minorista", "Mg. Min.", "PV Mayorista", "Mg. May.", "Venta Total"]]
        for idx, it in enumerate(product_items, 1):
            p_may = it.get("precio_mayorista")
            p_may_str = _fmt_gs(p_may) if p_may else "—"
            may_qty = it.get("mayorista_min_qty")
            if p_may and may_qty:
                p_may_str += f" (≥{may_qty})"

            mg_min = it.get("margen_minorista_pct")
            mg_min_str = f"{mg_min:.1f}%" if mg_min is not None else f"{it.get('margen_pct', 0):.1f}%"

            mg_may = it.get("margen_mayorista_pct")
            mg_may_str = f"{mg_may:.1f}%" if mg_may is not None else "—"

            t_data.append([
                str(idx),
                str(it.get("sku", "—"))[:12],
                str(it.get("codigo_barra", "—"))[:14],
                Paragraph(it.get("producto", "")[:45], styles["Small"]),
                f"{it.get('unidades_vendidas', 0):,.0f}",
                _fmt_gs(it.get("costo_unitario", 0)),
                _fmt_gs(it.get("precio_minorista", 0)),
                mg_min_str,
                p_may_str,
                mg_may_str,
                _fmt_gs(it.get("total_ventas", 0)),
            ])

        # Anchos de columna calibrados a los 273mm útiles de Landscape:
        # 7 + 16 + 24 + 60 + 14 + 23 + 25 + 17 + 28 + 17 + 27 = 268 mm (deja 5mm de holgura exacta)
        col_widths = [7 * mm, 16 * mm, 24 * mm, 60 * mm, 15 * mm, 23 * mm, 25 * mm, 17 * mm, 30 * mm, 17 * mm, 29 * mm]
        t = Table(t_data, colWidths=col_widths, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
            ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
            ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
            ("FONTSIZE", (0, 0), (-1, -1), 6.5),
            ("ALIGN", (0, 0), (2, -1), "CENTER"),
            ("ALIGN", (4, 0), (-1, -1), "RIGHT"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, GRAY_LIGHT]),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 2.5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2.5),
            ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
            ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
        ]))
        elements.append(t)
        elements.append(Spacer(1, 4 * mm))

        elements.append(Paragraph(
            "<b>Nota:</b> Información generada en base a las ventas efectivas registradas en el POS de Extra Supermercado. "
            "Precios y márgenes sobre costo de reposición. Horario oficial de Paraguay (America/Asuncion).",
            styles["Small"],
        ))

        _build(doc, elements)
        return buffer.getvalue()

    # Caso 2: Reporte general de todos los proveedores (Ranking)
    doc, styles = _base_doc(buffer, "Ventas por Proveedor", company, generated_by)
    elements = _company_header(
        company, styles, "Informe de Ventas por Proveedor",
        f"Período evaluado: {periodo_str}",
        generated_by,
    )

    if not items:
        elements.append(Paragraph("Sin ventas registradas para el período seleccionado.", styles["Small"]))
        _build(doc, elements)
        return buffer.getvalue()

    total_ventas = sum(it.get("total_ventas", 0) for it in items)
    total_costo = sum(it.get("costo_total", 0) for it in items)
    total_margen = total_ventas - total_costo
    margen_global_pct = round((total_margen / max(total_ventas, 1)) * 100, 1)

    elements.append(Paragraph("<b>1. Resumen Ejecutivo Consolidado</b>", styles["SectionTitle"]))
    resumen_data = [
        ("Ventas Totales Registradas", _fmt_gs(total_ventas), False),
        ("Costo de Mercadería Vendida (CMV)", _fmt_gs(total_costo), False),
        ("Margen Bruto Total", f"{_fmt_gs(total_margen)} ({margen_global_pct}%)", True),
        ("Total Proveedores Activos con Venta", str(len(items)), False),
    ]
    elements.append(_totals_table(resumen_data))
    elements.append(Spacer(1, 4 * mm))

    elements.append(Paragraph("<b>2. Ranking de Proveedores por Volumen de Venta</b>", styles["SectionTitle"]))
    t_data = [["#", "Proveedor", "RUC", "SKUs", "Unidades", "Venta Total", "Margen", "Margen %", "Part."]]
    for idx, it in enumerate(items[:60], 1):
        t_data.append([
            str(idx),
            it.get("proveedor", "")[:28],
            it.get("ruc", "—")[:12],
            str(it.get("skus_vendidos", 0)),
            f"{it.get('unidades_vendidas', 0):,.0f}",
            _fmt_gs(it.get("total_ventas", 0)),
            _fmt_gs(it.get("utilidad_bruta", 0)),
            f"{it.get('margen_pct', 0):.1f}%",
            f"{it.get('participacion_pct', 0):.1f}%",
        ])

    col_widths = [8 * mm, 46 * mm, 20 * mm, 12 * mm, 18 * mm, 28 * mm, 26 * mm, 16 * mm, 12 * mm]
    t = Table(t_data, colWidths=col_widths)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, GRAY_LIGHT]),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
    ]))
    elements.append(t)
    elements.append(Spacer(1, 4 * mm))

    elements.append(Paragraph(
        "<b>Nota:</b> Información generada en base a las ventas efectivas registradas en el POS de Extra Supermercado "
        "y asociadas al proveedor habitual de cada producto. Horario oficial de Paraguay (America/Asuncion).",
        styles["Small"],
    ))

    _build(doc, elements)
    return buffer.getvalue()


def _base_doc_landscape(buffer, title: str, company: dict, generated_by: str = "") -> tuple:
    from reportlab.lib.pagesizes import landscape, A4
    from reportlab.platypus import SimpleDocTemplate
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums import TA_RIGHT, TA_LEFT
    from api.src.integrated_finance.pdf_reports import (
        _AuditedCanvas, MARGIN, FONT_REGULAR, FONT_BOLD, GRAY_DARK, GRAY_MEDIUM, WHITE,
    )
    footer_left = "Intelimarket — ERP Hecho para crecer"

    def _canvasmaker(*args, **kwargs):
        return _AuditedCanvas(*args, footer_left=footer_left, footer_right="", **kwargs)

    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(A4),
        rightMargin=MARGIN, leftMargin=MARGIN, topMargin=10 * mm, bottomMargin=16 * mm,
        title=title,
    )
    doc._audited_canvasmaker = _canvasmaker
    styles = getSampleStyleSheet()
    styles["Normal"].fontName = FONT_REGULAR
    styles["Normal"].fontSize = 7.5
    styles["Normal"].leading = 10
    styles.add(ParagraphStyle("Header", fontName=FONT_BOLD, fontSize=12, leading=14, textColor=GRAY_DARK, spaceAfter=1))
    styles.add(ParagraphStyle("Sub", fontName=FONT_REGULAR, fontSize=7.5, leading=9.5, textColor=GRAY_MEDIUM))
    styles.add(ParagraphStyle("SectionTitle", fontName=FONT_BOLD, fontSize=9.5, leading=12, textColor=GRAY_DARK, spaceBefore=4, spaceAfter=2))
    styles.add(ParagraphStyle("Small", fontName=FONT_REGULAR, fontSize=7, leading=9, textColor=GRAY_MEDIUM))
    styles.add(ParagraphStyle("MetaRight", fontName=FONT_REGULAR, fontSize=7.5, leading=10, textColor=GRAY_MEDIUM, alignment=TA_RIGHT))
    styles.add(ParagraphStyle("Eyebrow", fontName=FONT_BOLD, fontSize=8, leading=10, textColor=WHITE, alignment=TA_LEFT))
    return doc, styles


def generate_sales_detailed_day_pdf(
    company: dict,
    data: dict,
    fecha: date,
    generated_by: str = "",
) -> bytes:
    """Genera informe ejecutivo y auditoría detallada de ventas en PDF Premium (formato A4 apaisado),
    con PVP, PPP, Costos, Márgenes y participación de productos.
    """
    from reportlab.lib.colors import HexColor
    buffer = io.BytesIO()
    fecha_fmt = fecha.strftime("%d/%m/%Y")
    doc, styles = _base_doc_landscape(buffer, f"Ventas Detalladas - {fecha_fmt}", company, generated_by)

    elements = _company_header(
        company, styles, "AUDITORÍA DETALLADA DE VENTAS, COSTOS Y RENTABILIDAD",
        f"Día evaluado: {fecha_fmt} (Hora oficial America/Asuncion)",
        generated_by,
    )

    resumen = data.get("resumen", {})
    t_tickets = resumen.get("total_tickets", 0)
    t_skus = resumen.get("total_skus", 0)
    t_unidades = resumen.get("total_unidades", 0)
    t_venta = resumen.get("total_venta", 0)
    t_costo = resumen.get("total_costo", 0)
    t_margen_gs = resumen.get("margen_bruto_gs", 0)
    t_margen_pct = resumen.get("margen_bruto_pct", 0)
    t_prom = resumen.get("ticket_promedio", 0)
    ppp_glob = resumen.get("ppp_global", 0)

    # Bloque de KPIs Ejecutivos del Día
    kpi_data = [
        [
            Paragraph(f"<b>TICKETS EMITIDOS:</b><br/><font size=11 color='#0F172A'><b>{t_tickets:,}</b></font>", styles["Normal"]),
            Paragraph(f"<b>SKUs VENDIDOS:</b><br/><font size=11 color='#0F172A'><b>{t_skus:,}</b></font>", styles["Normal"]),
            Paragraph(f"<b>UNIDADES / KG:</b><br/><font size=11 color='#0F172A'><b>{t_unidades:,.2f}</b></font>", styles["Normal"]),
            Paragraph(f"<b>VENTA TOTAL:</b><br/><font size=11 color='#047857'><b>{_fmt_gs(t_venta)}</b></font>", styles["Normal"]),
            Paragraph(f"<b>COSTO MERCADERÍA:</b><br/><font size=11 color='#1E40AF'><b>{_fmt_gs(t_costo)}</b></font>", styles["Normal"]),
            Paragraph(f"<b>MARGEN BRUTO:</b><br/><font size=11 color='#B45309'><b>{_fmt_gs(t_margen_gs)} ({t_margen_pct:.1f}%)</b></font>", styles["Normal"]),
        ]
    ]
    kpi_table = Table(kpi_data, colWidths=[40 * mm, 38 * mm, 40 * mm, 50 * mm, 49 * mm, 50 * mm])
    kpi_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F8FAFC")),
        ("BOX", (0, 0), (-1, -1), 1, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(kpi_table)
    elements.append(Spacer(1, 3 * mm))

    items = data.get("items", [])
    if not items:
        elements.append(Paragraph("Sin ventas registradas en el día seleccionado.", styles["Small"]))
        _build(doc, elements)
        return buffer.getvalue()

    # Tabla Detallada
    headers = [
        "#",
        "SKU",
        "Cód. Barra",
        "Descripción Producto",
        "Categoría",
        "U.M.",
        "Cant.",
        "PVP",
        "PPP",
        "Últ. Costo",
        "Costo Prom.",
        "Total Venta",
        "Margen",
        "% Mg.",
    ]
    t_data = [headers]

    for idx, it in enumerate(items, 1):
        cant = it.get("cantidad", 0)
        cant_str = f"{cant:.3f}" if (cant % 1 != 0) else f"{int(cant)}"
        prod_nombre = it.get("producto", "")[:32]
        cat_nombre = it.get("categoria", "")[:15]

        t_data.append([
            str(idx),
            str(it.get("sku", "—"))[:10],
            str(it.get("codigo_barra", "—"))[:13],
            prod_nombre,
            cat_nombre,
            it.get("unidad_medida", "UN")[:3],
            cant_str,
            _fmt_gs(it.get("pvp", 0)),
            _fmt_gs(it.get("ppp", 0)),
            _fmt_gs(it.get("ultimo_costo", 0)),
            _fmt_gs(it.get("costo_promedio", 0)),
            _fmt_gs(it.get("total_venta", 0)),
            _fmt_gs(it.get("margen_gs", 0)),
            f"{it.get('margen_ppp_pct', 0):.1f}%",
        ])

    # Fila de Totales
    t_data.append([
        "",
        "",
        "",
        "TOTALES GENERALES DEL DÍA",
        "",
        "",
        f"{t_unidades:,.2f}",
        "",
        _fmt_gs(ppp_glob),
        "",
        "",
        _fmt_gs(t_venta),
        _fmt_gs(t_margen_gs),
        f"{t_margen_pct:.1f}%",
    ])

    col_widths = [7 * mm, 16 * mm, 22 * mm, 52 * mm, 24 * mm, 10 * mm, 14 * mm, 18 * mm, 18 * mm, 18 * mm, 18 * mm, 22 * mm, 18 * mm, 10 * mm]
    t = Table(t_data, colWidths=col_widths, repeatRows=1)

    style_cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 6.5),
        ("ALIGN", (0, 0), (2, -1), "CENTER"),
        ("ALIGN", (3, 0), (4, -1), "LEFT"),
        ("ALIGN", (5, 0), (5, -1), "CENTER"),
        ("ALIGN", (6, 0), (-1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, GRAY_LIGHT]),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
        # Estilo para la fila final de totales
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#E2E8F0")),
        ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
        ("FONTSIZE", (0, -1), (-1, -1), 7),
    ]
    t.setStyle(TableStyle(style_cmds))
    elements.append(t)
    elements.append(Spacer(1, 3 * mm))

    elements.append(Paragraph(
        "<b>Nota:</b> PVP = Precio de venta al público en catálogo; PPP = Precio Promedio Ponderado efectivamente cobrado en caja (Venta Neta / Cantidad). "
        "Costo valorizado con el método promedio ponderado de inventario. Extra Supermercado (Grupo Santa Teresa E.A.S. - RUC 80150377-9).",
        styles["Small"],
    ))

    _build(doc, elements)
    return buffer.getvalue()


def generate_sales_daily_consolidation_pdf(
    company: dict,
    data: dict,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    generated_by: str = "",
) -> bytes:
    """Genera informe consolidado cronológico día a día en PDF Premium (A4 apaisado)."""
    from reportlab.lib.colors import HexColor
    buffer = io.BytesIO()
    f_desde_fmt = fecha_desde.strftime("%d/%m/%Y") if fecha_desde else "Inicio"
    f_hasta_fmt = fecha_hasta.strftime("%d/%m/%Y") if fecha_hasta else "Hoy"
    periodo_str = f"{f_desde_fmt} al {f_hasta_fmt}"

    doc, styles = _base_doc_landscape(buffer, f"Consolidado Diario - {periodo_str}", company, generated_by)

    elements = _company_header(
        company, styles, "CONSOLIDADO DIARIO DE FACTURACIÓN, COSTOS Y RENTABILIDAD",
        f"Período evaluado: {periodo_str} (Hora oficial America/Asuncion)",
        generated_by,
    )

    resumen = data.get("resumen", {})
    tot_dias = resumen.get("total_dias", 0)
    tot_tickets = resumen.get("total_tickets", 0)
    tot_unidades = resumen.get("total_unidades", 0)
    tot_venta = resumen.get("total_venta", 0)
    tot_costo = resumen.get("total_costo", 0)
    tot_margen = resumen.get("margen_bruto_gs", 0)
    tot_margen_pct = resumen.get("margen_bruto_pct", 0)
    t_prom_global = resumen.get("ticket_promedio", 0)
    prom_diario = resumen.get("promedio_venta_diaria", 0)

    # Bloque de KPIs
    kpi_data = [
        [
            Paragraph(f"<b>DÍAS EVALUADOS:</b><br/><font size=11 color='#0F172A'><b>{tot_dias}</b></font>", styles["Normal"]),
            Paragraph(f"<b>TOTAL TICKETS:</b><br/><font size=11 color='#0F172A'><b>{tot_tickets:,}</b></font>", styles["Normal"]),
            Paragraph(f"<b>FACTURACIÓN PERÍODO:</b><br/><font size=11 color='#047857'><b>{_fmt_gs(tot_venta)}</b></font>", styles["Normal"]),
            Paragraph(f"<b>COSTO MERCADERÍA:</b><br/><font size=11 color='#1E40AF'><b>{_fmt_gs(tot_costo)}</b></font>", styles["Normal"]),
            Paragraph(f"<b>MARGEN BRUTO:</b><br/><font size=11 color='#B45309'><b>{_fmt_gs(tot_margen)} ({tot_margen_pct:.1f}%)</b></font>", styles["Normal"]),
            Paragraph(f"<b>PROMEDIO DIARIO:</b><br/><font size=11 color='#0F172A'><b>{_fmt_gs(prom_diario)}</b></font>", styles["Normal"]),
        ]
    ]
    kpi_table = Table(kpi_data, colWidths=[36 * mm, 40 * mm, 50 * mm, 48 * mm, 50 * mm, 43 * mm])
    kpi_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F8FAFC")),
        ("BOX", (0, 0), (-1, -1), 1, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(kpi_table)
    elements.append(Spacer(1, 3 * mm))

    dias = data.get("dias", [])
    if not dias:
        elements.append(Paragraph("Sin ventas registradas en el período seleccionado.", styles["Small"]))
        _build(doc, elements)
        return buffer.getvalue()

    headers = [
        "Fecha",
        "Día de la Semana",
        "Tickets",
        "SKUs",
        "Unidades / KG",
        "Total Ventas",
        "Costo Mercadería",
        "Margen Bruto",
        "Margen (%)",
        "Ticket Prom.",
        "PPP Prom.",
    ]
    t_data = [headers]

    for d in dias:
        dia_partes = d.get("dia_nombre", d.get("dia", "")).split(", ")
        nombre_semana = dia_partes[0] if len(dia_partes) > 1 else ""
        fecha_str = dia_partes[1] if len(dia_partes) > 1 else d.get("dia", "")

        t_data.append([
            fecha_str,
            nombre_semana,
            f"{d.get('tickets', 0):,}",
            f"{d.get('total_skus', 0):,}",
            f"{d.get('unidades_vendidas', 0):,.2f}",
            _fmt_gs(d.get("total_venta", 0)),
            _fmt_gs(d.get("total_costo", 0)),
            _fmt_gs(d.get("margen_bruto_gs", 0)),
            f"{d.get('margen_bruto_pct', 0):.1f}%",
            _fmt_gs(d.get("ticket_promedio", 0)),
            _fmt_gs(d.get("ppp_promedio", 0)),
        ])

    # Fila de Totales
    t_data.append([
        "TOTALES / PROMEDIO",
        f"{tot_dias} días",
        f"{tot_tickets:,}",
        "",
        f"{tot_unidades:,.2f}",
        _fmt_gs(tot_venta),
        _fmt_gs(tot_costo),
        _fmt_gs(tot_margen),
        f"{tot_margen_pct:.1f}%",
        _fmt_gs(t_prom_global),
        "",
    ])

    col_widths = [22 * mm, 26 * mm, 18 * mm, 16 * mm, 22 * mm, 32 * mm, 32 * mm, 32 * mm, 20 * mm, 24 * mm, 23 * mm]
    t = Table(t_data, colWidths=col_widths, repeatRows=1)

    style_cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (1, 0), (1, -1), "LEFT"),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, GRAY_LIGHT]),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#E2E8F0")),
        ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
        ("FONTSIZE", (0, -1), (-1, -1), 7.5),
    ]
    t.setStyle(TableStyle(style_cmds))
    elements.append(t)
    elements.append(Spacer(1, 3 * mm))

    elements.append(Paragraph(
        "<b>Nota de Auditoría:</b> Informe generado en base a los tickets emitidos en cajas registradoras autorizadas. "
        "Grupo Santa Teresa E.A.S. - RUC 80150377-9 - Extra Supermercado Mayorista.",
        styles["Small"],
    ))

    _build(doc, elements)
    return buffer.getvalue()


def generate_purchases_vs_sales_pdf(
    company: dict,
    report_data: dict,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    generated_by: str = "",
) -> bytes:
    """Informe Oficial de Control Presupuestario de Compras vs. Ventas (Open to Buy - OTB).
    Generado con membrete fiscal para Extra Supermercado (Grupo Santa Teresa E.A.S.).
    """
    buffer = io.BytesIO()
    rango_str = f"Período: {fecha_desde.strftime('%d/%m/%Y') if fecha_desde else 'Inicio'} al {fecha_hasta.strftime('%d/%m/%Y') if fecha_hasta else 'Hoy'}"
    doc, styles = _base_doc_landscape(buffer, "Control Presupuestario: Compras vs. Ventas (OTB)", company, generated_by)

    tipo_prov_lbl = {
        "mercaderias": "Solo Mercaderías para la Venta (Bienes + Mixtos)",
        "todos": "Todos los Proveedores (Bienes, Mixtos y Servicios)",
        "bienes": "Solo Proveedores de Bienes",
        "mixto": "Solo Proveedores Mixtos",
        "servicios": "Solo Proveedores de Servicios/Insumos",
    }.get(report_data.get("tipo_provision", "mercaderias"), "Mercaderías para la Venta")

    elements = _company_header(
        company, styles,
        "Control Presupuestario: Compras vs. Ventas (Open to Buy)",
        f"{rango_str} — Ratio Tope: {report_data.get('target_ratio_pct', 70.0)}% — Filtro: {tipo_prov_lbl}",
        generated_by,
    )

    resumen = report_data.get("resumen", {})
    t_ventas = resumen.get("total_ventas", 0.0)
    t_compras = resumen.get("total_compras", 0.0)
    presupuesto = resumen.get("presupuesto_maximo_compras", 0.0)
    saldo_otb = resumen.get("saldo_otb_disponible", 0.0)
    ratio_real = resumen.get("ratio_real_pct", 0.0)
    target_ratio = report_data.get("target_ratio_pct", 70.0)

    # 1. Tabla de KPIs Resumen
    estado_lbl = "🟢 EN PRESUPUESTO (COMPRAS SALUDABLES)" if saldo_otb >= 0 else "🔴 SOBRECOMPRADO (EXCESO PRESUPUESTARIO)"
    kpi_data = [
        ["Total Ventas (POS Facturado)", "Total Compras Recibidas", f"Ratio Real C/V (Tope {target_ratio}%)", "Presupuesto OTB Disponible", "Diagnóstico Financiero"],
        [_fmt_gs(t_ventas), _fmt_gs(t_compras), f"{ratio_real:.2f}%", _fmt_gs(saldo_otb), estado_lbl]
    ]
    t_kpi = Table(kpi_data, colWidths=[52 * mm, 52 * mm, 52 * mm, 52 * mm, 62 * mm])
    t_kpi.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, 0), 8),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BACKGROUND", (0, 1), (-1, 1), HexColor("#F8FAFC")),
        ("FONTNAME", (0, 1), (-1, 1), FONT_BOLD),
        ("FONTSIZE", (0, 1), (-1, 1), 8.5),
        ("BOX", (0, 0), (-1, -1), 1, PRIMARY_COLOR),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(t_kpi)
    elements.append(Spacer(1, 4 * mm))

    # 2. Desglose por Proveedor
    provs = report_data.get("proveedores", [])
    t_rows = [["#", "Proveedor / Razón Social", "RUC", "Ventas Actual", "Año Anterior", "Proyección Mes", "Compras", "Ratio C/V", "Estado"]]
    for idx, p in enumerate(provs[:50], 1):
        est_color = "🟢 Normal" if p.get("estado") == "normal" else "🔴 Excedido"
        var_str = f" ({p.get('var_interanual_pct'):+.1f}%)" if p.get("var_interanual_pct") is not None else ""
        t_rows.append([
            str(idx),
            Paragraph(p.get("proveedor", "—")[:32], styles["Small"]),
            p.get("ruc", "—"),
            _fmt_gs(p.get("ventas", 0)),
            f"{_fmt_gs(p.get('ventas_ly', 0))}{var_str}",
            _fmt_gs(p.get("ventas_proyeccion", 0)),
            _fmt_gs(p.get("compras", 0)),
            f"{p.get('ratio_pct', 0):.1f}%",
            est_color,
        ])

    # Totales finales
    tot_proy = resumen.get("total_ventas_proyeccion", 0.0)
    tot_ly = resumen.get("total_ventas_ly", 0.0)
    var_tot_str = f" ({resumen.get('var_interanual_pct'):+.1f}%)" if resumen.get("var_interanual_pct") is not None else ""
    t_rows.append([
        "TOTAL", "CONSOLIDADO DEL PERÍODO", "",
        _fmt_gs(t_ventas),
        f"{_fmt_gs(tot_ly)}{var_tot_str}",
        _fmt_gs(tot_proy),
        _fmt_gs(t_compras),
        f"{ratio_real:.1f}%",
        "SALUDABLE" if saldo_otb >= 0 else "EXCESO",
    ])

    # Ancho útil Landscape: 273mm exactos: 8 + 60 + 20 + 33 + 37 + 35 + 33 + 22 + 25 = 273 mm
    col_widths = [8 * mm, 60 * mm, 20 * mm, 33 * mm, 37 * mm, 35 * mm, 33 * mm, 22 * mm, 25 * mm]
    t_detail = Table(t_rows, colWidths=col_widths, repeatRows=1)
    t_detail.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (2, 0), (2, -1), "CENTER"),
        ("ALIGN", (3, 0), (5, -1), "RIGHT"),
        ("ALIGN", (6, 0), (-1, -1), "CENTER"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, GRAY_LIGHT]),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#E2E8F0")),
        ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
        ("FONTSIZE", (0, -1), (-1, -1), 7.5),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    elements.append(t_detail)
    elements.append(Spacer(1, 3 * mm))

    elements.append(Paragraph(
        "<b>Regla de Control OTB:</b> El límite presupuestario de compras se calcula sobre la venta efectiva multiplicada por el ratio objetivo. "
        "Las órdenes de compra que superen dicho cupo comprometen el capital de trabajo de Extra Supermercado.",
        styles["Small"],
    ))

    _build(doc, elements)
    return buffer.getvalue()


def generate_purchases_vs_sales_by_category_pdf(
    company: dict,
    report_data: dict,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    generated_by: str = "",
) -> bytes:
    """Informe Oficial de Compras vs. Ventas por Categoría / Línea de Producto."""
    buffer = io.BytesIO()
    rango_str = f"Período: {fecha_desde.strftime('%d/%m/%Y') if fecha_desde else 'Inicio'} al {fecha_hasta.strftime('%d/%m/%Y') if fecha_hasta else 'Hoy'}"
    doc, styles = _base_doc_landscape(buffer, "Compras vs. Ventas por Categoría", company, generated_by)

    cats_list = [c.get("categoria", "") for c in report_data.get("categorias", [])]
    cats_label = ", ".join(cats_list[:6]) + (f" (+{len(cats_list) - 6})" if len(cats_list) > 6 else "")
    if not cats_label:
        cats_label = "Todas las categorías"

    elements = _company_header(
        company, styles,
        "Informe Comparativo: Compras vs. Ventas por Categoría / Línea",
        f"{rango_str} — Líneas: {cats_label}",
        generated_by,
    )

    resumen = report_data.get("resumen", {})
    kpi_data = [
        ["SKUs", "Cant. Comprada", "Total Compras", "Cant. Vendida", "Total Ventas", "Utilidad Bruta", "Margen %", "Stock Actual"],
        [
            str(resumen.get("total_skus", 0)),
            f"{resumen.get('total_qty_comprada', 0):,.2f}".replace(",", "."),
            _fmt_gs(resumen.get("total_compras", 0)),
            f"{resumen.get('total_qty_vendida', 0):,.2f}".replace(",", "."),
            _fmt_gs(resumen.get("total_ventas", 0)),
            _fmt_gs(resumen.get("utilidad_bruta", 0)),
            f"{resumen.get('margen_pct', 0):.1f}%",
            f"{resumen.get('stock_actual_total', 0):,.2f}".replace(",", "."),
        ],
    ]
    t_kpi = Table(kpi_data, colWidths=[20 * mm, 30 * mm, 40 * mm, 30 * mm, 40 * mm, 38 * mm, 24 * mm, 30 * mm])
    t_kpi.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, 0), 8),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BACKGROUND", (0, 1), (-1, 1), HexColor("#F8FAFC")),
        ("FONTNAME", (0, 1), (-1, 1), FONT_BOLD),
        ("FONTSIZE", (0, 1), (-1, 1), 8),
        ("BOX", (0, 0), (-1, -1), 1, PRIMARY_COLOR),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(t_kpi)
    elements.append(Spacer(1, 4 * mm))

    categorias = report_data.get("categorias", [])
    if categorias:
        c_rows = [["Categoría", "SKUs", "Cant. Comprada", "Monto Comprado", "Cant. Vendida", "Monto Vendido", "Margen %", "Stock Actual"]]
        for c in categorias[:25]:
            c_rows.append([
                Paragraph(c.get("categoria", "SIN CATEGORÍA")[:35], styles["Small"]),
                str(c.get("skus", 0)),
                f"{c.get('qty_comprada', 0):,.2f}",
                _fmt_gs(c.get("monto_comprado", 0)),
                f"{c.get('qty_vendida', 0):,.2f}",
                _fmt_gs(c.get("monto_vendido", 0)),
                f"{c.get('margen_pct', 0):.1f}%",
                f"{c.get('stock_actual', 0):,.2f}",
            ])
        t_cat = Table(c_rows, colWidths=[66 * mm, 16 * mm, 28 * mm, 38 * mm, 28 * mm, 38 * mm, 20 * mm, 28 * mm])
        t_cat.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), HexColor("#1E293B")),
            ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
            ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("ALIGN", (1, 0), (1, -1), "CENTER"),
            ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, GRAY_LIGHT]),
            ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
            ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ]))
        elements.append(t_cat)
        elements.append(Spacer(1, 4 * mm))

    productos = report_data.get("productos", [])
    p_rows = [["#", "SKU", "Producto", "Categoría", "Cant. Comp.", "Monto Comprado", "Cant. Vend.", "Monto Vendido", "Margen", "Stock"]]
    for idx, p in enumerate(productos[:120], 1):
        p_rows.append([
            str(idx),
            str(p.get("sku", "—")),
            Paragraph(p.get("nombre", "—")[:38], styles["Small"]),
            Paragraph(p.get("categoria", "—")[:18], styles["Small"]),
            f"{p.get('qty_comprada', 0):,.2f}",
            _fmt_gs(p.get("monto_comprado", 0)),
            f"{p.get('qty_vendida', 0):,.2f}",
            _fmt_gs(p.get("monto_vendido", 0)),
            f"{p.get('margen_pct', 0):.1f}%",
            f"{p.get('stock_actual', 0):,.2f}",
        ])
    p_rows.append([
        "", "", Paragraph("<b>TOTALES CONSOLIDADOS</b>", styles["Small"]), "",
        f"{resumen.get('total_qty_comprada', 0):,.2f}",
        _fmt_gs(resumen.get("total_compras", 0)),
        f"{resumen.get('total_qty_vendida', 0):,.2f}",
        _fmt_gs(resumen.get("total_ventas", 0)),
        f"{resumen.get('margen_pct', 0):.1f}%",
        f"{resumen.get('stock_actual_total', 0):,.2f}",
    ])

    t_prod = Table(p_rows, colWidths=[10 * mm, 18 * mm, 66 * mm, 32 * mm, 22 * mm, 30 * mm, 22 * mm, 30 * mm, 14 * mm, 18 * mm], repeatRows=1)
    t_prod.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 6.8),
        ("ALIGN", (0, 0), (1, -1), "CENTER"),
        ("ALIGN", (4, 0), (-1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, GRAY_LIGHT]),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#E2E8F0")),
        ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    elements.append(t_prod)

    _build(doc, elements)
    return buffer.getvalue()


def generate_card_sales_by_issuer_pdf(
    company: dict,
    data: dict,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    generated_by: str = "",
) -> bytes:
    """Genera reporte PDF de ventas con Tarjetas y QR agrupado por Banco / Emisor."""
    buffer = io.BytesIO()
    f_desde = fecha_desde.strftime("%d/%m/%Y") if fecha_desde else "Inicio"
    f_hasta = fecha_hasta.strftime("%d/%m/%Y") if fecha_hasta else "Hoy"
    periodo_str = f"{f_desde} al {f_hasta}"
    fmt_num = lambda v: f"{float(v or 0):,.0f}".replace(",", ".")

    doc, styles = _base_doc_landscape(buffer, f"Tarjetas por Emisor - {periodo_str}", company, generated_by)
    elements = _company_header(
        company, styles, "VENTAS CON TARJETAS Y QR POR BANCO / ENTIDAD EMISORA",
        f"Período: {periodo_str} (Hora oficial America/Asuncion)",
        generated_by,
    )

    res = data.get("resumen", {})
    kpi_data = [[
        Paragraph(f"<b>TOTAL TARJETAS & QR:</b><br/><font size=11 color='#0F172A'><b>{fmt_num(res.get('total_monto'))}</b></font>", styles["Normal"]),
        Paragraph(f"<b>OPERACIONES:</b><br/><font size=11 color='#0F172A'><b>{res.get('total_operaciones', 0):,}</b></font>", styles["Normal"]),
        Paragraph(f"<b>TARJETA CRÉDITO:</b><br/><font size=11 color='#1E40AF'><b>{fmt_num(res.get('total_credito'))}</b></font>", styles["Normal"]),
        Paragraph(f"<b>TARJETA DÉBITO:</b><br/><font size=11 color='#047857'><b>{fmt_num(res.get('total_debito'))}</b></font>", styles["Normal"]),
        Paragraph(f"<b>PAGOS QR:</b><br/><font size=11 color='#7C3AED'><b>{fmt_num(res.get('total_qr'))}</b></font>", styles["Normal"]),
    ]]
    kpi_table = Table(kpi_data, colWidths=[56 * mm, 40 * mm, 57 * mm, 57 * mm, 57 * mm])
    kpi_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F8FAFC")),
        ("BOX", (0, 0), (-1, -1), 1, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(kpi_table)
    elements.append(Spacer(1, 4 * mm))

    rows = [["#", "Banco / Entidad Emisora", "Ops.", "Crédito", "Débito", "QR", "Total", "% Part."]]
    for idx, em in enumerate(data.get("emisores", []), 1):
        rows.append([
            str(idx),
            Paragraph(f"<b>{em['banco_emisor']}</b>", styles["Small"]),
            f"{em['operaciones']:,}",
            fmt_num(em["monto_credito"]),
            fmt_num(em["monto_debito"]),
            fmt_num(em["monto_qr"]),
            fmt_num(em["total"]),
            f"{em['participacion_pct']:.1f}%",
        ])
    rows.append([
        "", Paragraph("<b>TOTAL GENERAL</b>", styles["Small"]),
        f"{res.get('total_operaciones', 0):,}",
        fmt_num(res.get("total_credito")),
        fmt_num(res.get("total_debito")),
        fmt_num(res.get("total_qr")),
        fmt_num(res.get("total_monto")),
        "100.0%",
    ])

    t = Table(rows, colWidths=[10 * mm, 75 * mm, 22 * mm, 36 * mm, 36 * mm, 36 * mm, 38 * mm, 18 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, GRAY_LIGHT]),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, HexColor("#E2E8F0")),
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#E2E8F0")),
        ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    elements.append(t)

    _build(doc, elements)
    return buffer.getvalue()




