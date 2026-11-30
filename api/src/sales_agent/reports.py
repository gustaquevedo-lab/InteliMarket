"""Reportes PDF y Excel para el Simulador de Margen y Lotes de Remarcación (Extra Supermercado)."""
from io import BytesIO
from datetime import datetime
from zoneinfo import ZoneInfo
from decimal import Decimal

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

from api.src.sales_agent.schemas import SimulationReportRequest, AppliedBatchReportRequest

PY_TZ = ZoneInfo("America/Asuncion")


def _fmt_pyg(val: float | Decimal | int) -> str:
    """Formatea PYG entero con separador de miles por punto, sin prefijo Gs. (regla canónica)."""
    n = int(round(float(val or 0)))
    return f"{n:,}".replace(",", ".")


def _now_py_str() -> str:
    return datetime.now(PY_TZ).strftime("%d/%m/%Y %H:%M")


def _pdf_table_style(header_bg: str = "#1e293b") -> TableStyle:
    return TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(header_bg)),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 8),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 6),
        ("TOPPADDING", (0, 0), (-1, 0), 6),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 1), (-1, -1), 7.5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ])


def build_simulation_preview_pdf(data: SimulationReportRequest) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm)
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("TitleEx", parent=styles["Heading1"], fontSize=14, textColor=colors.HexColor("#0f172a"), spaceAfter=2)
    sub_st = ParagraphStyle("SubEx", parent=styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#475569"), spaceAfter=8)
    cell_st = ParagraphStyle("CellEx", parent=styles["Normal"], fontSize=7.5, leading=9)

    elements = [
        Paragraph("EXTRA SUPERMERCADO MAYORISTA — BORRADOR DE REMARCACIÓN (PRE-APROBACIÓN)", title_st),
        Paragraph(f"Generado: {_now_py_str()} (America/Asuncion) | Análisis de Simulador de Margen & Precios Psicológicos", sub_st),
    ]

    kpi_rows = [
        ["Margen Actual", "Margen Simulado", "Meta Escenario", "Ganancia Base", "Ganancia Simulada", "Ganancia Adicional", "Gap Restante", "KVIs Protegidos"],
        [
            f"{data.margen_actual_pct}%",
            f"{data.margen_simulado_pct}%",
            f"{data.meta_objetivo_pct}%",
            _fmt_pyg(data.ganancia_base_gs),
            _fmt_pyg(data.ganancia_simulada_gs),
            _fmt_pyg(data.ganancia_adicional_gs),
            _fmt_pyg(data.gap_restante_gs),
            str(data.kvis_protegidos_count),
        ],
    ]
    kpi_tbl = Table(kpi_rows, colWidths=[31 * mm] * 8)
    kpi_tbl.setStyle(_pdf_table_style("#312e81"))
    elements.extend([kpi_tbl, Spacer(1, 6 * mm)])

    rows = [["Producto", "Categoría", "Costo", "Precio Actual", "Precio Sugerido", "Margen Act.", "Margen Nuevo", "Unid. Período", "Impacto Est."]]
    for it in data.items:
        rows.append([
            Paragraph(it.nombre[:55], cell_st),
            Paragraph(it.categoria[:24], cell_st),
            _fmt_pyg(it.costo_unitario),
            _fmt_pyg(it.precio_actual),
            _fmt_pyg(it.precio_sugerido),
            f"{it.margen_actual_pct}%",
            f"{it.margen_nuevo_pct}%",
            f"{float(it.unidades_periodo):.1f}".rstrip("0").rstrip("."),
            _fmt_pyg(it.impacto_ganancia_gs),
        ])

    tbl = Table(rows, colWidths=[72 * mm, 36 * mm, 23 * mm, 25 * mm, 27 * mm, 20 * mm, 22 * mm, 22 * mm, 26 * mm], repeatRows=1)
    st = _pdf_table_style("#0f172a")
    st.add("ALIGN", (2, 1), (-1, -1), "RIGHT")
    tbl.setStyle(st)
    elements.append(tbl)

    doc.build(elements)
    return buf.getvalue()


def build_simulation_preview_xlsx(data: SimulationReportRequest) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Borrador Remarcacion"

    ws["A1"] = "EXTRA SUPERMERCADO — BORRADOR DE REMARCACIÓN (PRE-APROBACIÓN)"
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = f"Generado: {_now_py_str()} (America/Asuncion) | KVIs Protegidos Omitidos: {data.kvis_protegidos_count}"
    ws["A2"].font = Font(italic=True, size=9, color="475569")

    summary_headers = ["Margen Actual %", "Margen Simulado %", "Meta %", "Ganancia Base", "Ganancia Simulada", "Ganancia Adicional", "Gap Actual", "Gap Restante"]
    summary_vals = [
        data.margen_actual_pct, data.margen_simulado_pct, data.meta_objetivo_pct,
        int(round(float(data.ganancia_base_gs))), int(round(float(data.ganancia_simulada_gs))),
        int(round(float(data.ganancia_adicional_gs))), int(round(float(data.gap_actual_gs))),
        int(round(float(data.gap_restante_gs))),
    ]
    for idx, (h, v) in enumerate(zip(summary_headers, summary_vals), start=1):
        c_h = ws.cell(row=4, column=idx, value=h)
        c_h.font = Font(bold=True, color="FFFFFF", size=9)
        c_h.fill = PatternFill("solid", fgColor="312E81")
        c_v = ws.cell(row=5, column=idx, value=v)
        c_v.font = Font(bold=True, size=10)
        if idx >= 4:
            c_v.number_format = "#,##0"

    headers = ["Código Barra", "Producto", "Categoría", "Costo Unitario", "Precio Actual", "Precio Sugerido", "Margen Actual %", "Margen Nuevo %", "Unidades Período", "Impacto Ganancia"]
    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=7, column=col_idx, value=h)
        cell.font = Font(bold=True, color="FFFFFF", size=10)
        cell.fill = PatternFill("solid", fgColor="0F172A")
        cell.alignment = Alignment(horizontal="center")

    for r_idx, it in enumerate(data.items, start=8):
        vals = [
            it.codigo_barra or "",
            it.nombre,
            it.categoria,
            int(round(float(it.costo_unitario))),
            int(round(float(it.precio_actual))),
            int(round(float(it.precio_sugerido))),
            it.margen_actual_pct,
            it.margen_nuevo_pct,
            float(it.unidades_periodo),
            int(round(float(it.impacto_ganancia_gs))),
        ]
        for c_idx, val in enumerate(vals, start=1):
            c = ws.cell(row=r_idx, column=c_idx, value=val)
            if c_idx in (4, 5, 6, 10):
                c.number_format = "#,##0"

    for col in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        ws.column_dimensions[col[0].column_letter].width = min(46, max(12, max_len + 3))

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_applied_batch_pdf(data: AppliedBatchReportRequest) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm)
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("TitleAp", parent=styles["Heading1"], fontSize=14, textColor=colors.HexColor("#065f46"), spaceAfter=2)
    sub_st = ParagraphStyle("SubAp", parent=styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#475569"), spaceAfter=8)
    cell_st = ParagraphStyle("CellAp", parent=styles["Normal"], fontSize=7.5, leading=9)

    elements = [
        Paragraph(f"EXTRA SUPERMERCADO MAYORISTA — COMPROBANTE DE REMARCACIÓN APLICADA (LOTE {data.batch_id})", title_st),
        Paragraph(f"Aplicado: {data.fecha_aplicacion} (America/Asuncion) | SKUs Actualizados: {len(data.items)} | Motivo: {data.motivo_general}", sub_st),
    ]

    rows = [["Producto", "Categoría", "Costo", "Precio Anterior", "Precio Nuevo", "Dif. Precio", "Margen Ant.", "Margen Nuevo"]]
    for it in data.items:
        diff = float(it.precio_nuevo) - float(it.precio_anterior)
        rows.append([
            Paragraph(it.nombre[:58], cell_st),
            Paragraph(it.categoria[:26], cell_st),
            _fmt_pyg(it.costo_unitario),
            _fmt_pyg(it.precio_anterior),
            _fmt_pyg(it.precio_nuevo),
            ("+" if diff > 0 else "") + _fmt_pyg(diff),
            f"{it.margen_anterior_pct}%",
            f"{it.margen_nuevo_pct}%",
        ])

    tbl = Table(rows, colWidths=[78 * mm, 38 * mm, 25 * mm, 28 * mm, 28 * mm, 26 * mm, 24 * mm, 26 * mm], repeatRows=1)
    st = _pdf_table_style("#065f46")
    st.add("ALIGN", (2, 1), (-1, -1), "RIGHT")
    tbl.setStyle(st)
    elements.append(tbl)

    doc.build(elements)
    return buf.getvalue()


def build_applied_batch_xlsx(data: AppliedBatchReportRequest) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f"Lote {data.batch_id}"

    ws["A1"] = f"EXTRA SUPERMERCADO — COMPROBANTE DE REMARCACIÓN APLICADA (LOTE {data.batch_id})"
    ws["A1"].font = Font(bold=True, size=13, color="065F46")
    ws["A2"] = f"Fecha: {data.fecha_aplicacion} (America/Asuncion) | Total SKUs: {len(data.items)} | Motivo: {data.motivo_general}"
    ws["A2"].font = Font(italic=True, size=9, color="475569")

    headers = ["Producto", "Categoría", "Costo Unitario", "Precio Anterior", "Precio Nuevo", "Diferencia Precio", "Margen Anterior %", "Margen Nuevo %"]
    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=4, column=col_idx, value=h)
        cell.font = Font(bold=True, color="FFFFFF", size=10)
        cell.fill = PatternFill("solid", fgColor="065F46")
        cell.alignment = Alignment(horizontal="center")

    for r_idx, it in enumerate(data.items, start=5):
        diff = int(round(float(it.precio_nuevo) - float(it.precio_anterior)))
        vals = [
            it.nombre,
            it.categoria,
            int(round(float(it.costo_unitario))),
            int(round(float(it.precio_anterior))),
            int(round(float(it.precio_nuevo))),
            diff,
            it.margen_anterior_pct,
            it.margen_nuevo_pct,
        ]
        for c_idx, val in enumerate(vals, start=1):
            c = ws.cell(row=r_idx, column=c_idx, value=val)
            if c_idx in (3, 4, 5, 6):
                c.number_format = "#,##0"

    for col in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        ws.column_dimensions[col[0].column_letter].width = min(48, max(12, max_len + 3))

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
