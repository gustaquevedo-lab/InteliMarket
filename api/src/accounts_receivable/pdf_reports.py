"""PDFs de Cuentas por Cobrar — Aging y Cobranzas del período. Reutiliza el
mismo encabezado/pie de pagina ya establecido en integrated_finance/pdf_reports.py
(logo, RUC, paginacion real, auditoria de quien/cuando se genero) en vez de
inventar un segundo estilo de reporte."""

import io
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Optional
from zoneinfo import ZoneInfo

from reportlab.lib.pagesizes import A5, portrait
from reportlab.lib.units import mm
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.enums import TA_RIGHT, TA_CENTER
from reportlab.platypus import Paragraph, Spacer, Table, TableStyle, HRFlowable, SimpleDocTemplate, PageBreak
from reportlab.lib.colors import HexColor
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing

from api.src.integrated_finance.pdf_reports import (
    _base_doc, _company_header, _logo_flowable, _build, _fmt_gs, _accent_bar,
    PRIMARY_COLOR, GRAY_LIGHT, GRAY_MEDIUM, GRAY_DARK, WHITE, RED, GREEN,
    FONT_REGULAR, FONT_BOLD, PY_TZ,
)


# Todas las celdas de datos se envuelven en Paragraph (nunca strings sueltos):
# un string suelto en una Table de reportlab no hace wrap si es mas ancho que
# su columna -- se dibuja igual y se solapa con la celda vecina. Un Paragraph
# SIEMPRE ajusta el texto dentro del ancho asignado, pasando a una segunda
# linea si hace falta -- por eso es la unica forma robusta de garantizar que
# un monto grande nunca invada la columna de al lado.
CELL_STYLE = ParagraphStyle("Cell", fontName=FONT_REGULAR, fontSize=7.5, leading=9, textColor=GRAY_DARK)
CELL_STYLE_BOLD = ParagraphStyle("CellBold", fontName=FONT_BOLD, fontSize=7.5, leading=9, textColor=GRAY_DARK)
NUM_STYLE = ParagraphStyle("Num", fontName=FONT_REGULAR, fontSize=7.5, leading=9, textColor=GRAY_DARK, alignment=TA_RIGHT)
NUM_STYLE_BOLD = ParagraphStyle("NumBold", fontName=FONT_BOLD, fontSize=7.5, leading=9, textColor=GRAY_DARK, alignment=TA_RIGHT)


def _cell(text, bold: bool = False) -> Paragraph:
    return Paragraph(str(text) if text is not None else "—", CELL_STYLE_BOLD if bold else CELL_STYLE)


def _num(text, bold: bool = False, color=None) -> Paragraph:
    style = NUM_STYLE_BOLD if bold else NUM_STYLE
    if color:
        style = ParagraphStyle("NumColor", parent=style, textColor=color)
    return Paragraph(str(text) if text is not None else "—", style)


def _periodo_str(fecha_desde: Optional[date], fecha_hasta: Optional[date]) -> str:
    if not fecha_desde and not fecha_hasta:
        return "Todos los períodos"
    d = fecha_desde.strftime("%d/%m/%Y") if fecha_desde else "Inicio"
    h = fecha_hasta.strftime("%d/%m/%Y") if fecha_hasta else "Actual"
    return f"Período: {d} — {h}"


def _table_style(n_cols: int, align_from: int = 1) -> TableStyle:
    return TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
        ("LINEABOVE", (0, -1), (-1, -1), 0.75, GRAY_DARK),
        ("ALIGN", (align_from, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, GRAY_LIGHT]),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("LINEBELOW", (0, 0), (-1, 0), 0.5, PRIMARY_COLOR),
    ])


def generate_aging_report_pdf(company: dict, aging: dict, fecha_desde: Optional[date], fecha_hasta: Optional[date], generated_by: str = "") -> bytes:
    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, "Antigüedad de Saldos", company, generated_by)
    elements = _company_header(company, styles, "Antigüedad de Saldos (Aging)", f"Antigüedad de Saldos — {_periodo_str(fecha_desde, fecha_hasta)}", generated_by)

    kpi_style = ParagraphStyle("KpiValue", fontName=FONT_BOLD, fontSize=16, textColor=PRIMARY_COLOR, leading=19)
    kpi_label = ParagraphStyle("KpiLabel", fontName=FONT_REGULAR, fontSize=8, textColor=GRAY_MEDIUM, leading=10)
    kpi_table = Table(
        [[
            [Paragraph("SALDO TOTAL PENDIENTE", kpi_label), Paragraph(_fmt_gs(aging.get("total_pendiente", 0)), kpi_style)],
            [Paragraph("DOCUMENTOS", kpi_label), Paragraph(str(aging.get("cantidad_documentos", 0)), kpi_style)],
            [Paragraph("CLIENTES CON SALDO", kpi_label), Paragraph(str(len(aging.get("por_clientes", []))), kpi_style)],
        ]],
        colWidths=[60 * mm, 60 * mm, 60 * mm],
    )
    kpi_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), GRAY_LIGHT),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (0, 0), 10),
        ("LINEAFTER", (0, 0), (-2, 0), 0.5, WHITE),
    ]))
    elements.append(kpi_table)
    elements.append(Spacer(1, 12))

    bucket_header = ["Al día", "1-30 días", "31-60 días", "61-90 días", "+90 días"]
    bucket_row = [
        _fmt_gs(aging.get("current", 0)), _fmt_gs(aging.get("days_1_30", 0)), _fmt_gs(aging.get("days_31_60", 0)),
        _fmt_gs(aging.get("days_61_90", 0)), _fmt_gs(aging.get("days_91_plus", 0)),
    ]
    bt = Table([bucket_header, bucket_row], colWidths=[36 * mm] * 5)
    bt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTNAME", (0, 1), (-1, 1), FONT_BOLD),
        ("TEXTCOLOR", (4, 1), (4, 1), RED if float(aging.get("days_91_plus", 0)) > 0 else GRAY_DARK),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("LINEBELOW", (0, 0), (-1, 0), 0.5, WHITE),
        ("ROWBACKGROUNDS", (0, 1), (-1, 1), [GRAY_LIGHT]),
    ]))
    elements.append(bt)
    elements.append(Spacer(1, 14))

    elements.append(Paragraph("Desglose por cliente", styles["SectionTitle"]))
    elements.append(Spacer(1, 2))
    header = ["Cliente", "Docs", "Al día", "1-30", "31-60", "61-90", "+90", "Saldo Total"]
    data = [header]
    sorted_clientes = sorted(
        aging.get("por_clientes", []),
        key=lambda c: (c.get("customer_name") or "").upper().strip(),
    )
    for c in sorted_clientes:
        data.append([
            _cell(c["customer_name"]), _num(c["total_documentos"]),
            _num(_fmt_gs(c["current"])), _num(_fmt_gs(c["days_1_30"])), _num(_fmt_gs(c["days_31_60"])),
            _num(_fmt_gs(c["days_61_90"])), _num(_fmt_gs(c["days_91_plus"])), _num(_fmt_gs(c["saldo_total"]), bold=True),
        ])
    data.append([
        _cell("TOTAL", bold=True), _num(aging.get("cantidad_documentos", 0), bold=True), _num(_fmt_gs(aging.get("current", 0)), bold=True),
        _num(_fmt_gs(aging.get("days_1_30", 0)), bold=True), _num(_fmt_gs(aging.get("days_31_60", 0)), bold=True), _num(_fmt_gs(aging.get("days_61_90", 0)), bold=True),
        _num(_fmt_gs(aging.get("days_91_plus", 0)), bold=True), _num(_fmt_gs(aging.get("total_pendiente", 0)), bold=True),
    ])

    t = Table(data, colWidths=[44 * mm, 10 * mm, 20 * mm, 20 * mm, 20 * mm, 20 * mm, 20 * mm, 26 * mm], repeatRows=1)
    t.setStyle(_table_style(8))
    elements.append(t)

    _build(doc, elements)
    return buffer.getvalue()


def generate_cobranzas_report_pdf(company: dict, payments: list[dict], fecha_desde: Optional[date], fecha_hasta: Optional[date], generated_by: str = "") -> bytes:
    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, "Cobranzas del período", company, generated_by)
    elements = _company_header(company, styles, "Cobranzas del Período", f"Cobranzas — {_periodo_str(fecha_desde, fecha_hasta)}", generated_by)

    total = sum((Decimal(str(p["monto_total"])) for p in payments), Decimal("0"))
    kpi_style = ParagraphStyle("KpiValue", fontName=FONT_BOLD, fontSize=16, textColor=PRIMARY_COLOR, leading=19)
    kpi_label = ParagraphStyle("KpiLabel", fontName=FONT_REGULAR, fontSize=8, textColor=GRAY_MEDIUM, leading=10)
    kpi_table = Table(
        [[
            [Paragraph("TOTAL COBRADO", kpi_label), Paragraph(_fmt_gs(total), kpi_style)],
            [Paragraph("PAGOS REGISTRADOS", kpi_label), Paragraph(str(len(payments)), kpi_style)],
        ]],
        colWidths=[90 * mm, 90 * mm],
    )
    kpi_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), GRAY_LIGHT),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (0, 0), 10),
        ("LINEAFTER", (0, 0), (-2, 0), 0.5, WHITE),
    ]))
    elements.append(kpi_table)
    elements.append(Spacer(1, 12))

    header = ["Fecha", "Cliente", "Forma de pago", "Referencia", "Facturas cubiertas", "Monto"]
    data = [header]
    for p in payments:
        fecha = p["fecha"].strftime("%d/%m/%Y") if hasattr(p["fecha"], "strftime") else str(p["fecha"])
        docs = ", ".join((a.get("numero_documento") or "") for a in p.get("allocations", []))
        data.append([
            _cell(fecha), _cell(p.get("customer_name") or "—"), _cell(p.get("forma_pago") or "—"),
            _cell(p.get("referencia") or "—"), _cell(docs or "—"), _num(_fmt_gs(p["monto_total"]), bold=True),
        ])
    data.append([_cell(""), _cell("TOTAL", bold=True), _cell(""), _cell(""), _cell(""), _num(_fmt_gs(total), bold=True)])

    t = Table(data, colWidths=[20 * mm, 34 * mm, 24 * mm, 28 * mm, 44 * mm, 30 * mm], repeatRows=1, splitInRow=1)  # un cobro global puede cubrir cientos de facturas: la fila se parte entre paginas
    t.setStyle(_table_style(5))
    elements.append(t)

    if not payments:
        elements.append(Spacer(1, 10))
        elements.append(Paragraph("Sin cobros registrados en este período.", styles["Small"]))

    _build(doc, elements)
    return buffer.getvalue()


# ── Conversor de números a letras para Guaraníes ───────────────────────

def _numero_a_letras(n: int) -> str:
    """Convierte un entero a su representación literal en castellano,
    adecuado para cheques y recibos oficiales de dinero en Guaraníes."""
    if n <= 0:
        return "CERO"

    unidades = ["", "UN", "DOS", "TRES", "CUATRO", "CINCO", "SEIS", "SIETE", "OCHO", "NUEVE"]
    dieces = ["DIEZ", "ONCE", "DOCE", "TRECE", "CATORCE", "QUINCE", "DIECISÉIS", "DIECISIETE", "DIECIOCHO", "DIECINUEVE"]
    decenas = ["", "DIEZ", "VEINTE", "TREINTA", "CUARENTA", "CINCUENTA", "SESENTA", "SETENTA", "OCHENTA", "NOVENTA"]
    centenas = ["", "CIENTO", "DOSCIENTOS", "TRESCIENTOS", "CUATROCIENTOS", "QUINIENTOS", "SEISCIENTOS", "SETECIENTOS", "OCHOCIENTOS", "NOVECIENTOS"]

    def _seccion(num):
        if num == 100:
            return "CIEN"
        c = num // 100
        d = (num % 100) // 10
        u = num % 10
        res = []
        if c > 0:
            res.append(centenas[c])
        if d == 1:
            res.append(dieces[u])
        elif d == 2 and u > 0:
            res.append(f"VEINTI{unidades[u]}")
        elif d > 0:
            res.append(decenas[d])
            if u > 0:
                res.append(f"Y {unidades[u]}")
        elif u > 0:
            res.append(unidades[u])
        return " ".join(res)

    partes = []
    millones = n // 1000000
    resto = n % 1000000
    if millones == 1:
        partes.append("UN MILLÓN")
    elif millones > 1:
        partes.append(f"{_seccion(millones)} MILLONES")

    miles = resto // 1000
    resto = resto % 1000
    if miles == 1:
        partes.append("MIL")
    elif miles > 1:
        partes.append(f"{_seccion(miles)} MIL")

    if resto > 0:
        partes.append(_seccion(resto))

    return " ".join(partes).strip()


# ── Reporte Detallado de Deuda por Cliente en PDF ──────────────────────

def generate_deuda_detallada_pdf(
    company: dict,
    data: dict,
    filtro_empresa: Optional[str] = None,
    filtro_cliente: Optional[str] = None,
    generated_by: str = "",
) -> bytes:
    """Informe detallado de cuentas por cobrar en formato A4 con estética
    corporativa ejecutiva (idéntica a Arqueo/Bancos), con desglose por cliente,
    factura por factura, días de mora, empresa vinculada y subtotales."""
    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, "Reporte Detallado de Deuda por Cliente", company, generated_by)

    subtitulo = "Deuda Detallada de Cuentas por Cobrar — Extra Supermercado Mayorista"
    elements = _company_header(
        company, styles, "INFORME DETALLADO DE CUENTAS POR COBRAR", subtitulo, generated_by
    )
    elements.append(Spacer(1, 4))

    # Filtros aplicados
    filtro_emp_str = filtro_empresa if filtro_empresa else "Todas las Empresas Vinculadas"
    filtro_cli_str = filtro_cliente if filtro_cliente else "Todos los Clientes con Deuda"
    f_corte_str = (
        data.get("fecha_corte").strftime("%d/%m/%Y")
        if data.get("fecha_corte")
        else date.today().strftime("%d/%m/%Y")
    )

    filters_tbl = Table(
        [[
            Paragraph(f"<font size=6.5 color='#64748B'><b>EMPRESA VINCULADA:</b></font> <font size=7 color='#0F172A'><b>{filtro_emp_str}</b></font>", styles["Normal"]),
            Paragraph(f"<font size=6.5 color='#64748B'><b>CLIENTE:</b></font> <font size=7 color='#0F172A'><b>{filtro_cli_str}</b></font>", styles["Normal"]),
            Paragraph(f"<font size=6.5 color='#64748B'><b>FECHA CORTE:</b></font> <font size=7 color='#0F172A'><b>{f_corte_str}</b></font>", styles["Normal"]),
        ]],
        colWidths=[65 * mm, 75 * mm, 46 * mm],
    )
    filters_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F8FAFC")),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elements.append(filters_tbl)
    elements.append(Spacer(1, 6))

    # KPI Cards panorámicas (4 cards, 46.5mm c/u = 186mm)
    total_saldo = data.get("total_saldo_general") or Decimal("0")
    total_directo = data.get("total_pendiente_directo") or Decimal("0")
    total_remitido = data.get("total_remitido_empresa") or Decimal("0")
    f_directo = data.get("facturas_pendiente_directo") or 0
    f_remitido = data.get("facturas_remitido_empresa") or 0
    total_vencido = data.get("total_vencido") or Decimal("0")
    total_clientes = data.get("total_clientes") or 0
    total_facturas = data.get("total_facturas") or 0
    porc_vencido = (float(total_vencido) / float(total_saldo) * 100) if float(total_saldo) > 0 else 0

    kpis_data = [
        [
            Paragraph("<font size=6 color='#64748B'><b>TOTAL SALDO PENDIENTE</b></font><br/>"
                      f"<font size=10 color='#0F172A'><b>{_fmt_gs(total_saldo)}</b></font><br/>"
                      f"<font size=5.2 color='#64748B'>Directo: {_fmt_gs(total_directo)} · Remit.: {_fmt_gs(total_remitido)}</font>", styles["Normal"]),
            Paragraph("<font size=6 color='#64748B'><b>TOTAL EN MORA VENCIDA</b></font><br/>"
                      f"<font size=10 color='{'#DC2626' if total_vencido > 0 else '#059669'}'><b>{_fmt_gs(total_vencido)}</b></font><br/>"
                      f"<font size=5.5 color='{'#DC2626' if total_vencido > 0 else '#059669'}'><b>{porc_vencido:.1f}% de la cartera vencida</b></font>", styles["Normal"]),
            Paragraph("<font size=6 color='#64748B'><b>CLIENTES CON SALDO</b></font><br/>"
                      f"<font size=10 color='#1E40AF'><b>{total_clientes} Clientes</b></font><br/>"
                      "<font size=5.5 color='#94A3B8'>Con cuentas pendientes</font>", styles["Normal"]),
            Paragraph("<font size=6 color='#64748B'><b>TOTAL FACTURAS</b></font><br/>"
                      f"<font size=10 color='#0F172A'><b>{total_facturas} Facturas</b></font><br/>"
                      f"<font size=5.2 color='#64748B'>{f_directo} directas · {f_remitido} remitidas</font>", styles["Normal"]),
        ]
    ]
    t_kpis = Table(kpis_data, colWidths=[46.5 * mm, 46.5 * mm, 46.5 * mm, 46.5 * mm])
    t_kpis.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F8FAFC")),
        ("BOX", (0, 0), (0, 0), 0.5, HexColor("#CBD5E1")),
        ("BOX", (1, 0), (1, 0), 0.5, HexColor("#CBD5E1")),
        ("BOX", (2, 0), (2, 0), 0.5, HexColor("#CBD5E1")),
        ("BOX", (3, 0), (3, 0), 0.5, HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elements.append(t_kpis)
    elements.append(Spacer(1, 6))

    # Buckets Bar (37.2 mm c/u = 186 mm)
    b = data.get("buckets", {})
    bucket_header = ["Al día", "1-30 días", "31-60 días", "61-90 días", "+90 días"]
    bucket_row = [
        _fmt_gs(b.get("al_dia", 0)), _fmt_gs(b.get("dias_1_30", 0)),
        _fmt_gs(b.get("dias_31_60", 0)), _fmt_gs(b.get("dias_61_90", 0)),
        _fmt_gs(b.get("dias_91_plus", 0)),
    ]
    bt = Table(
        [
            [Paragraph(f"<b>{h}</b>", styles["Normal"]) for h in bucket_header],
            [Paragraph(v, styles["Normal"]) for v in bucket_row],
        ],
        colWidths=[37.2 * mm] * 5,
    )
    bt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTNAME", (0, 1), (-1, 1), FONT_BOLD),
        ("TEXTCOLOR", (4, 1), (4, 1), RED if float(b.get("dias_91_plus", 0)) > 0 else GRAY_DARK),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("LINEBELOW", (0, 0), (-1, 0), 0.5, WHITE),
        ("ROWBACKGROUNDS", (0, 1), (-1, 1), [GRAY_LIGHT]),
    ]))
    elements.append(bt)
    elements.append(Spacer(1, 8))

    # Detalle por Cliente
    clientes = sorted(
        data.get("clientes", []),
        key=lambda c: (c.get("customer_name") or "").upper().strip(),
    )
    if not clientes:
        elements.append(Paragraph("Sin cuentas ni facturas pendientes para el criterio de búsqueda seleccionado.", styles["Small"]))
        _build(doc, elements)
        return buffer.getvalue()

    for c in clientes:
        c_name = c.get("customer_name") or "Cliente"
        c_ruc = c.get("customer_ruc") or "—"
        c_tel = c.get("customer_telefono") or "—"
        c_emp = c.get("empresa_vinculada_nombre")
        emp_txt = f" &nbsp;·&nbsp; <font color='#1E40AF'><b>Empresa Vinc.:</b> {c_emp}</font>" if c_emp else ""
        c_limite = c.get("limite_credito") or 0
        c_saldo = c.get("saldo_total") or 0

        c_header_data = [
            [
                Paragraph(f"<font size=7.8 color='#0F172A'><b>{c_name}</b></font> &nbsp; <font size=6.8 color='#64748B'>RUC: <b>{c_ruc}</b> · Tel: {c_tel}{emp_txt}</font>", styles["Normal"]),
                Paragraph(f"<font size=6.8 color='#64748B'>Límite: <b>{_fmt_gs(c_limite)}</b></font> &nbsp;·&nbsp; <font size=7.8 color='#0F172A'><b>Saldo: {_fmt_gs(c_saldo)}</b></font>", ParagraphStyle("RightH", parent=styles["Normal"], alignment=TA_RIGHT)),
            ]
        ]
        t_cheader = Table(c_header_data, colWidths=[126 * mm, 60 * mm])
        t_cheader.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), HexColor("#E2E8F0")),
            ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#94A3B8")),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        elements.append(t_cheader)

        inv_head = ["N° Documento", "Emisión", "Vencimiento", "Mora", "Monto Original", "Saldo Pendiente"]
        inv_rows = [inv_head]
        custom_styles = []

        facturas = sorted(
            c.get("facturas", []),
            key=lambda f: (str(f.get("fecha_emision") or ""), str(f.get("numero_documento") or "")),
        )
        total_nc_cliente_count = 0

        for f in facturas:
            emision = f["fecha_emision"].strftime("%d/%m/%Y") if hasattr(f["fecha_emision"], "strftime") else str(f["fecha_emision"] or "—")
            vto = f["fecha_vencimiento"].strftime("%d/%m/%Y") if hasattr(f["fecha_vencimiento"], "strftime") else str(f["fecha_vencimiento"] or "—")
            dias = f["dias_mora"] or 0
            if dias <= 0:
                mora_p = Paragraph("<font color='#059669'><b>Al día</b></font>", NUM_STYLE)
            elif dias <= 30:
                mora_p = Paragraph(f"<font color='#D97706'><b>{dias}d mora</b></font>", NUM_STYLE)
            else:
                mora_p = Paragraph(f"<font color='#DC2626'><b>{dias}d mora</b></font>", NUM_STYLE)

            inv_rows.append([
                _cell(f["numero_documento"], bold=True),
                _cell(emision),
                _cell(vto),
                mora_p,
                _num(_fmt_gs(f["monto_original"])),
                _num(_fmt_gs(f["saldo_pendiente"]), bold=True),
            ])

            # Notas de Crédito asociadas a esta factura
            for nc in f.get("notas_credito", []):
                nc_row_idx = len(inv_rows)
                nc_num = nc.get("numero") or "S/N"
                nc_tot = Decimal(str(nc.get("total") or 0))
                total_nc_cliente_count += 1
                nc_dt = nc.get("created_at")
                if hasattr(nc_dt, "strftime"):
                    nc_fecha = nc_dt.strftime("%d/%m/%Y")
                elif isinstance(nc_dt, str) and nc_dt:
                    nc_fecha = nc_dt[:10]
                else:
                    nc_fecha = "—"

                inv_rows.append([
                    Paragraph(f"<font color='#B45309'>&nbsp;&nbsp;&nbsp;&nbsp;↳ <b>NC {nc_num}</b></font>", CELL_STYLE),
                    Paragraph(f"<font color='#B45309'>{nc_fecha}</font>", CELL_STYLE),
                    Paragraph("<font color='#94A3B8'>—</font>", CELL_STYLE),
                    Paragraph("<font color='#B45309'><b>Nota Crédito</b></font>", NUM_STYLE),
                    Paragraph(f"<font color='#DC2626'><b>-{_fmt_gs(nc_tot)}</b></font>", NUM_STYLE),
                    Paragraph("<font color='#94A3B8'>—</font>", NUM_STYLE),
                ])
                custom_styles.extend([
                    ("BACKGROUND", (0, nc_row_idx), (-1, nc_row_idx), HexColor("#FFFBEB")),
                    ("LINEBELOW", (0, nc_row_idx), (-1, nc_row_idx), 0.3, HexColor("#FDE68A")),
                    ("TOPPADDING", (0, nc_row_idx), (-1, nc_row_idx), 2),
                    ("BOTTOMPADDING", (0, nc_row_idx), (-1, nc_row_idx), 2),
                ])

            # Pagos parciales asociados a esta factura
            for p in f.get("pagos", []):
                p_row_idx = len(inv_rows)
                p_recibo = p.get("numero_recibo") or p.get("forma_pago") or "Recibo"
                p_monto = Decimal(str(p.get("monto") or 0))
                p_dt = p.get("fecha")
                p_fecha = p_dt.strftime("%d/%m/%Y") if hasattr(p_dt, "strftime") else (str(p_dt)[:10] if p_dt else "—")

                inv_rows.append([
                    Paragraph(f"<font color='#047857'>&nbsp;&nbsp;&nbsp;&nbsp;↳ <b>PAGO {p_recibo}</b></font>", CELL_STYLE),
                    Paragraph(f"<font color='#047857'>{p_fecha}</font>", CELL_STYLE),
                    Paragraph("<font color='#94A3B8'>—</font>", CELL_STYLE),
                    Paragraph("<font color='#047857'><b>Pago Aplicado</b></font>", NUM_STYLE),
                    Paragraph(f"<font color='#047857'><b>-{_fmt_gs(p_monto)}</b></font>", NUM_STYLE),
                    Paragraph("<font color='#94A3B8'>—</font>", NUM_STYLE),
                ])
                custom_styles.extend([
                    ("BACKGROUND", (0, p_row_idx), (-1, p_row_idx), HexColor("#F0FDF4")),
                    ("LINEBELOW", (0, p_row_idx), (-1, p_row_idx), 0.3, HexColor("#BBF7D0")),
                    ("TOPPADDING", (0, p_row_idx), (-1, p_row_idx), 2),
                    ("BOTTOMPADDING", (0, p_row_idx), (-1, p_row_idx), 2),
                ])

        # Fila de subtotal por cliente
        subtotal_label = f"Subtotal {c_name[:26]} ({len(facturas)} docs"
        if total_nc_cliente_count > 0:
            subtotal_label += f" · {total_nc_cliente_count} NCs"
        subtotal_label += ")"

        inv_rows.append([
            _cell(subtotal_label, bold=True),
            _cell(""), _cell(""), _cell(""),
            _num(_fmt_gs(c.get("monto_original_total", 0)), bold=True),
            _num(_fmt_gs(c_saldo), bold=True),
        ])

        base_styles = [
            ("BACKGROUND", (0, 0), (-1, 0), HexColor("#F1F5F9")),
            ("TEXTCOLOR", (0, 0), (-1, 0), HexColor("#334155")),
            ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, HexColor("#F8FAFC")]),
            ("LINEBELOW", (0, 0), (-1, 0), 0.5, HexColor("#CBD5E1")),
            ("LINEABOVE", (0, -1), (-1, -1), 0.75, HexColor("#0F172A")),
            ("BACKGROUND", (0, -1), (-1, -1), HexColor("#F1F5F9")),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ]
        t_inv = Table(inv_rows, colWidths=[36 * mm, 22 * mm, 22 * mm, 22 * mm, 40 * mm, 44 * mm], repeatRows=1)
        t_inv.setStyle(TableStyle(base_styles + custom_styles))
        elements.append(t_inv)
        elements.append(Spacer(1, 6))

    # Total General Banner
    tot_banner_data = [
        [
            Paragraph(f"<font size=8 color='#FFFFFF'><b>TOTAL GENERAL CONSOLIDADO CUENTAS POR COBRAR</b></font><br/>"
                      f"<font size=6.5 color='#94A3B8'>{total_facturas} facturas pendientes · {total_clientes} clientes con saldo</font>", styles["Normal"]),
            Paragraph(f"<font size=10.5 color='#FFFFFF'><b>{_fmt_gs(total_saldo)}</b></font>", ParagraphStyle("RightW", parent=styles["Normal"], alignment=TA_RIGHT)),
        ]
    ]
    t_tot = Table(tot_banner_data, colWidths=[130 * mm, 56 * mm])
    t_tot.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PRIMARY_COLOR),
        ("BOX", (0, 0), (-1, -1), 0.5, PRIMARY_COLOR),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elements.append(Spacer(1, 4))
    elements.append(t_tot)

    _build(doc, elements)
    return buffer.getvalue()


# ── Recibo Oficial de Cobranza en A5 Vertical (Parado) con QR ──────────

def _fmt_fx_py(value) -> str:
    """Formatea divisas extranjeras con separador de miles '.' y decimales ',' (ej: 1.250,50)."""
    try:
        num = float(value or 0)
    except Exception:
        num = 0.0
    return f"{num:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _build_recibo_a5_elements(
    company: dict,
    receipt_data: dict,
    styles,
    verification_base_url: str = "https://intelimarket.superextra.com.py",
    avail_width: Optional[float] = None,
    avail_height: Optional[float] = None,
) -> list:
    """Construye los flowables de un Recibo Oficial de Cobranza en formato A5 Vertical (Parado, 148 x 210 mm),
    calculando dinámicamente el ajuste de filas y espaciado para ocupar exactamente 1 página sin desbordes."""
    page_w, page_h = portrait(A5)
    margin_lr = 7 * mm
    margin_tb = 7 * mm
    # SimpleDocTemplate resta 6pt por lado de padding interno del Frame (12pt horizontal y 12pt vertical)
    content_w = avail_width if avail_width is not None else (page_w - 2 * margin_lr - 12)
    usable_h = avail_height if avail_height is not None else (page_h - 2 * margin_tb - 14)

    st_base = ParagraphStyle(
        "RecA5Base", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=7, leading=9, textColor=HexColor("#0F172A")
    )
    st_right = ParagraphStyle("RecA5Right", parent=st_base, alignment=TA_RIGHT)
    st_center = ParagraphStyle("RecA5Center", parent=st_base, alignment=TA_CENTER)
    st_th_left = ParagraphStyle(
        "RecA5THL", parent=st_base, fontName=FONT_BOLD, fontSize=6.3, leading=8, textColor=WHITE
    )
    st_th_right = ParagraphStyle(
        "RecA5THR", parent=st_th_left, alignment=TA_RIGHT
    )
    st_td_left = ParagraphStyle(
        "RecA5TDL", parent=st_base, fontSize=6.3, leading=8, textColor=HexColor("#0F172A")
    )
    st_td_right = ParagraphStyle(
        "RecA5TDR", parent=st_td_left, alignment=TA_RIGHT
    )

    # Fecha / Hora convertida a America/Asuncion
    created_at = receipt_data.get("created_at")
    if isinstance(created_at, str) and created_at.strip():
        try:
            created_at = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        except Exception:
            created_at = None
    if created_at and hasattr(created_at, "astimezone"):
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=ZoneInfo("UTC"))
        fecha_hora_py = created_at.astimezone(PY_TZ).strftime("%d/%m/%Y %H:%M")
    else:
        f = receipt_data.get("fecha")
        if hasattr(f, "strftime"):
            fecha_hora_py = f.strftime("%d/%m/%Y")
        elif isinstance(f, str) and len(f) >= 10 and f[4] == "-":
            fecha_hora_py = f"{f[8:10]}/{f[5:7]}/{f[0:4]}"
        else:
            fecha_hora_py = str(f or datetime.now(PY_TZ).strftime("%d/%m/%Y"))

    # 1. HEADER CORPORATIVO (Logo + Datos Fiscales + Tarjeta N° Recibo)
    logo_flow = _logo_flowable(company, max_w=26 * mm, max_h=12 * mm)

    comp_razon = company.get("razon_social") or ""
    comp_ruc = company.get("ruc") or ""
    comp_fantasia = company.get("nombre_fantasia") or ""
    comp_timbrado = company.get("timbrado_numero") or company.get("timbrado") or ""
    comp_dir = company.get("direccion") or ""
    comp_ciudad = company.get("ciudad") or ""

    ruc_timb = " · ".join(
        p for p in [
            f"<b>RUC:</b> {comp_ruc}" if comp_ruc else "",
            f"<b>Timbrado:</b> {comp_timbrado}" if comp_timbrado else "",
        ] if p
    )
    dir_loc = " · ".join(p for p in [comp_dir, comp_ciudad] if p)

    fiscal_lines = f"<font size=7.8 color='#0F172A'><b>{comp_razon}</b></font>"
    if comp_fantasia:
        fiscal_lines += f"<br/><font size=6.6 color='#1E40AF'><b>{comp_fantasia}</b></font>"
    if ruc_timb:
        fiscal_lines += f"<br/><font size=6 color='#475569'>{ruc_timb}</font>"
    if dir_loc:
        fiscal_lines += f"<br/><font size=5.5 color='#64748B'>{dir_loc}</font>"

    recibo_num = receipt_data.get("numero_recibo", f"REC-{str(receipt_data.get('id', ''))[:8].upper()}")
    is_anulado = str(receipt_data.get("estado") or "").lower() == "anulado"
    anulado_tag = "<br/><font size=6 color='#DC2626'><b>[ANULADO]</b></font>" if is_anulado else ""
    recibo_box = (
        "<font size=5.6 color='#64748B'><b>RECIBO OFICIAL DE COBRANZA</b></font><br/>"
        f"<font size=8.6 color='#1E40AF'><b>{recibo_num}</b></font><br/>"
        f"<font size=5.8 color='#475569'>Emisión: {fecha_hora_py}</font>"
        f"{anulado_tag}"
    )

    col_logo = 27 * mm
    col_rec = 47 * mm
    col_fisc = content_w - col_logo - col_rec

    header_table = Table(
        [[
            logo_flow,
            Paragraph(fiscal_lines, ParagraphStyle("RecA5Fisc", parent=st_base, leading=8.8)),
            Paragraph(recibo_box, ParagraphStyle("RecA5Box", parent=st_right, leading=9.5)),
        ]],
        colWidths=[col_logo, col_fisc, col_rec],
    )
    header_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (1, 0), 0),
        ("RIGHTPADDING", (0, 0), (1, 0), 3),
        ("BACKGROUND", (2, 0), (2, 0), HexColor("#F8FAFC")),
        ("BOX", (2, 0), (2, 0), 0.6, HexColor("#CBD5E1")),
        ("LEFTPADDING", (2, 0), (2, 0), 5),
        ("RIGHTPADDING", (2, 0), (2, 0), 5),
        ("TOPPADDING", (2, 0), (2, 0), 4),
        ("BOTTOMPADDING", (2, 0), (2, 0), 4),
        ("TOPPADDING", (0, 0), (1, 0), 0),
        ("BOTTOMPADDING", (0, 0), (1, 0), 0),
    ]))
    header_rule = HRFlowable(width="100%", thickness=1.0, color=PRIMARY_COLOR, spaceBefore=2 * mm, spaceAfter=2 * mm)

    # 2. TARJETA DE CLIENTE Y MEDIOS DE PAGO PERCIBIDOS
    c_name = (receipt_data.get("customer_name") or receipt_data.get("nombre_fantasia") or "Cliente").strip()
    c_ruc = (receipt_data.get("customer_ruc") or "—").strip()
    c_tel = (receipt_data.get("customer_telefono") or "").strip()
    c_emp = (receipt_data.get("empresa_vinculada_nombre") or "").strip()

    norm_emp = re.sub(r"[^A-Z0-9]", "", c_emp.upper())
    norm_name = re.sub(r"[^A-Z0-9]", "", c_name.upper())
    show_emp = bool(norm_emp) and (norm_emp != norm_name)
    tel_part = f" &nbsp;·&nbsp; <font color='#64748B'>TEL:</font> <font color='#0F172A'>{c_tel}</font>" if c_tel and c_tel != "—" else ""
    emp_part = (
        f"<br/><font size=5.6 color='#64748B'><b>CONVENIO / EMPRESA:</b></font> "
        f"<font size=6.2 color='#1E40AF'><b>{c_emp}</b></font>"
    ) if show_emp else ""

    cli_html = (
        f"<font size=5.6 color='#64748B'><b>RECIBIMOS DE:</b></font> "
        f"<font size=7.2 color='#0F172A'><b>{c_name}</b></font><br/>"
        f"<font size=5.8 color='#64748B'>RUC / C.I.:</font> <font size=6.4 color='#0F172A'><b>{c_ruc}</b></font>"
        f"<font size=6>{tel_part}</font>"
        f"{emp_part}"
    )

    # Detalle de formas de pago percibidas (sin prefijo Gs. por regla canónica de moneda)
    formas_items = receipt_data.get("formas_pago_detalle", [])
    if formas_items:
        lineas_fp = []
        for fp in formas_items:
            t = fp.get("tipo")
            if t == "efectivo_pyg":
                lineas_fp.append(f"Efectivo: <b>{_fmt_gs(fp['monto_gs'])}</b>")
            elif t == "efectivo_brl":
                lineas_fp.append(
                    f"Efectivo R$: <b>{_fmt_fx_py(fp.get('monto', 0))}</b> "
                    f"<font size=5.5 color='#64748B'>(Cot. {_fmt_gs(fp.get('tasa', 1))} = {_fmt_gs(fp['monto_gs'])})</font>"
                )
            elif t == "efectivo_usd":
                lineas_fp.append(
                    f"Efectivo US$: <b>{_fmt_fx_py(fp.get('monto', 0))}</b> "
                    f"<font size=5.5 color='#64748B'>(Cot. {_fmt_gs(fp.get('tasa', 1))} = {_fmt_gs(fp['monto_gs'])})</font>"
                )
            elif t == "transferencia":
                det_banco = fp.get("banco") or "Banco"
                cta = f" · Cta {fp['cuenta']}" if fp.get("cuenta") else ""
                raw_f = str(fp.get("fecha") or "")[:10]
                if len(raw_f) == 10 and raw_f[4] == "-":
                    raw_f = f"{raw_f[8:10]}/{raw_f[5:7]}/{raw_f[0:4]}"
                f_op = f" · Op: {raw_f}" if raw_f else ""
                ref_tr = f" · Ref: {fp['referencia']}" if fp.get("referencia") else ""
                lineas_fp.append(
                    f"Transferencia: <b>{_fmt_gs(fp['monto_gs'])}</b> "
                    f"<font size=5.6 color='#475569'>[{det_banco}{cta}{f_op}{ref_tr}]</font>"
                )
            elif t == "cheque":
                chqs = fp.get("cheques") or []
                chq_det = ""
                if chqs:
                    chq_nums = ", ".join(f"N° {c.get('numero')} ({c.get('banco_emisor') or 'Banco'})" for c in chqs[:2])
                    chq_det = f" <font size=5.6 color='#475569'>[{chq_nums}]</font>"
                lineas_fp.append(f"Cheque: <b>{_fmt_gs(fp['monto_gs'])}</b>{chq_det}")
            elif t == "retencion_iva":
                lineas_fp.append(f"Retención IVA: <b>{_fmt_gs(fp['monto_gs'])}</b> <font size=5.5 color='#475569'>({fp.get('descripcion', '')})</font>")
            else:
                desc_clean = str(fp.get("descripcion") or "Pago").replace("Gs.", "").replace("Gs", "").strip()
                lineas_fp.append(f"{desc_clean}: <b>{_fmt_gs(fp['monto_gs'])}</b>")
        fp_text = "<br/>".join(lineas_fp[:4])
        if len(lineas_fp) > 4:
            fp_text += f"<br/><font size=5.5 color='#64748B'><i>(+ {len(lineas_fp) - 4} medios adicionales)</i></font>"
    else:
        forma = (receipt_data.get("forma_pago") or "Efectivo").replace("_", " ").upper()
        ref = receipt_data.get("referencia") or "—"
        fp_text = f"<b>{forma}</b> &nbsp;·&nbsp; Ref: {ref}"

    fp_html = (
        f"<font size=5.6 color='#64748B'><b>MEDIOS DE PAGO PERCIBIDOS:</b></font> &nbsp;"
        f"<font size=6.3 color='#0F172A'>{fp_text}</font>"
    )

    cli_table = Table(
        [
            [Paragraph(cli_html, ParagraphStyle("RecA5Cli", parent=st_base, leading=8.8))],
            [Paragraph(fp_html, ParagraphStyle("RecA5FP", parent=st_base, leading=8.4))],
        ],
        colWidths=[content_w],
    )
    cli_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F8FAFC")),
        ("BOX", (0, 0), (-1, -1), 0.6, HexColor("#CBD5E1")),
        ("LINEBELOW", (0, 0), (-1, 0), 0.4, HexColor("#E2E8F0")),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))

    # 4. BLOQUE DE TOTAL COBRADO, LIQUIDACIÓN Y MONTO EN LETRAS (se construye antes para medir espacio exacto)
    allocations = receipt_data.get("allocations", [])
    monto_total = Decimal(str(receipt_data.get("monto_total") or 0))
    aplica_ret = bool(receipt_data.get("aplica_retencion"))
    monto_ret = Decimal(str(receipt_data.get("monto_retencion") or 0))
    monto_neto = Decimal(str(receipt_data.get("monto_efectivo_recibido") or (monto_total - monto_ret)))
    monto_destacado = monto_neto if (aplica_ret and monto_ret > 0) else monto_total
    monto_letras = _numero_a_letras(int(round(float(monto_destacado))))
    ret_comp = (receipt_data.get("retencion_numero_comprobante") or "").strip()
    ret_fec = receipt_data.get("retencion_fecha")
    if hasattr(ret_fec, "strftime"):
        ret_fec_str = ret_fec.strftime("%d/%m/%Y")
    elif isinstance(ret_fec, str) and len(ret_fec) >= 10 and ret_fec[4] == "-":
        ret_fec_str = f"{ret_fec[8:10]}/{ret_fec[5:7]}/{ret_fec[0:4]}"
    else:
        ret_fec_str = str(ret_fec or "").strip()
    ret_meta = " · ".join(p for p in ["Tesakã", f"N° {ret_comp}" if ret_comp else "", ret_fec_str] if p)

    total_ncs = Decimal(str(receipt_data.get("total_notas_credito") or 0))
    total_facturas = Decimal(str(receipt_data.get("total_facturas_original") or (monto_total + total_ncs)))

    tot_col1 = (
        f"<font size=5.6 color='#64748B'><b>SON GUARANÍES:</b></font><br/>"
        f"<font size=6.8 color='#0F172A'><b>{monto_letras} GUARANÍES</b></font>"
    )
    if total_ncs > 0:
        ncs_resumen = ", ".join(
            f"{nc.get('numero')} (-{_fmt_gs(nc.get('total', 0))})"
            for nc in receipt_data.get("notas_credito", [])[:2]
        )
        tot_col1 += (
            f"<br/><font size=5.5 color='#1E40AF'><b>NOTAS DE CRÉDITO APLICADAS:</b> "
            f"-{_fmt_gs(total_ncs)}" + (f" [{ncs_resumen}]" if ncs_resumen else "") + "</font>"
        )
    if aplica_ret and monto_ret > 0:
        tot_col1 += (
            f"<br/><font size=5.5 color='#B45309'><b>RETENCIÓN IVA ({ret_meta}):</b> "
            f"-{_fmt_gs(monto_ret)}</font>"
        )

    if total_ncs > 0 or (aplica_ret and monto_ret > 0):
        tot_col2 = f"<font size=5.6 color='#64748B'>Total Comprobantes:</font> <b>{_fmt_gs(total_facturas)}</b><br/>"
        if total_ncs > 0:
            tot_col2 += f"<font size=5.6 color='#DC2626'>(-) Notas de Crédito:</font> <b>-{_fmt_gs(total_ncs)}</b><br/>"
        if aplica_ret and monto_ret > 0:
            tot_col2 += f"<font size=5.6 color='#B45309'>(-) Retención IVA:</font> <b>-{_fmt_gs(monto_ret)}</b><br/>"
        tot_col2 += (
            f"<font size=6 color='#64748B'><b>TOTAL PERCIBIDO:</b></font><br/>"
            f"<font size=10.5 color='#059669'><b>{_fmt_gs(monto_destacado)}</b></font>"
        )
    else:
        tot_col2 = (
            f"<font size=5.8 color='#64748B'><b>TOTAL COBRADO</b></font><br/>"
            f"<font size=11 color='#059669'><b>{_fmt_gs(monto_total)}</b></font>"
        )

    col_tot_left = content_w - (48 * mm)
    t_total = Table(
        [[
            Paragraph(tot_col1, ParagraphStyle("RecA5TotL", parent=st_base, leading=8.8)),
            Paragraph(tot_col2, ParagraphStyle("RecA5TotR", parent=st_right, leading=11.5)),
        ]],
        colWidths=[col_tot_left, 48 * mm],
    )
    t_total.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F1F5F9")),
        ("BOX", (0, 0), (-1, -1), 0.6, HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 4.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))

    # 5. FOOTER CON QR Y LÍNEAS DE FIRMA REALES (sin guiones bajos que se rompan en 2 líneas)
    qr_url = f"{verification_base_url.rstrip('/')}/verificar-recibo/{receipt_data.get('id')}"
    q = qr.QrCodeWidget(qr_url)
    b = q.getBounds()
    qw, qh = b[2] - b[0], b[3] - b[1]
    qr_size = 17 * mm
    d_qr = Drawing(qr_size, qr_size, transform=[qr_size / qw, 0, 0, qr_size / qh, 0, 0])
    d_qr.add(q)

    qr_expl = (
        "<font size=5.6 color='#0F172A'><b>VERIFICACIÓN OFICIAL</b></font><br/>"
        "<font size=5.2 color='#64748B'>Escaneá el QR para validar este recibo en línea.</font>"
    )
    firma_caja = (
        "<font size=5.8 color='#0F172A'><b>Caja / Recaudador</b></font><br/>"
        "<font size=5.2 color='#64748B'>Firma, Sello y Aclaración</font>"
    )
    firma_cliente = (
        "<font size=5.8 color='#0F172A'><b>Cliente / Pagador</b></font><br/>"
        "<font size=5.2 color='#64748B'>Conformidad de Pago</font>"
    )

    st_sig = ParagraphStyle("RecA5Sig", parent=st_center, leading=7.4)
    st_qr = ParagraphStyle("RecA5QR", parent=st_base, leading=7.2)

    w_qr = 18 * mm
    w_qr_txt = 28 * mm
    w_gap = 4 * mm
    w_sig = (content_w - w_qr - w_qr_txt - 2 * w_gap) / 2.0

    footer_table = Table(
        [
            [d_qr, Paragraph(qr_expl, st_qr), "", Paragraph("", st_sig), "", Paragraph("", st_sig)],
            ["", "", "", Paragraph(firma_caja, st_sig), "", Paragraph(firma_cliente, st_sig)],
        ],
        colWidths=[w_qr, w_qr_txt, w_gap, w_sig, w_gap, w_sig],
        rowHeights=[10 * mm, 8 * mm],
    )
    footer_table.setStyle(TableStyle([
        ("SPAN", (0, 0), (0, 1)),
        ("SPAN", (1, 0), (1, 1)),
        ("VALIGN", (0, 0), (1, 1), "MIDDLE"),
        ("VALIGN", (3, 1), (5, 1), "TOP"),
        ("LINEABOVE", (3, 1), (3, 1), 0.7, HexColor("#475569")),
        ("LINEABOVE", (5, 1), (5, 1), 0.7, HexColor("#475569")),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (1, 1), 0),
        ("BOTTOMPADDING", (0, 0), (1, 1), 0),
        ("TOPPADDING", (3, 1), (5, 1), 2),
    ]))

    # 3. TABLA DE FACTURAS / COMPROBANTES IMPUTADOS (con cálculo exacto de altura para 1 sola página A5)
    t_alloc_head = [
        Paragraph("Comprobante / Titular", st_th_left),
        Paragraph("Vencim.", st_th_left),
        Paragraph("Monto Orig.", st_th_right),
        Paragraph("NC Aplic.", st_th_right),
        Paragraph("Cobrado", st_th_right),
        Paragraph("Saldo", st_th_right),
    ]

    w_vto = 16.5 * mm
    w_orig = 19.5 * mm
    w_nc = 16 * mm
    w_cob = 19.5 * mm
    w_sal = 14.5 * mm
    w_doc = content_w - (w_vto + w_orig + w_nc + w_cob + w_sal)
    alloc_col_widths = [w_doc, w_vto, w_orig, w_nc, w_cob, w_sal]

    def _build_alloc_row(a: dict) -> list:
        doc_num = a.get("numero_documento") or "S/N"
        vto = a.get("fecha_vencimiento")
        if hasattr(vto, "strftime"):
            vto_str = vto.strftime("%d/%m/%Y")
        elif isinstance(vto, str) and len(vto) >= 10 and vto[4] == "-":
            vto_str = f"{vto[8:10]}/{vto[5:7]}/{vto[0:4]}"
        else:
            vto_str = str(vto or "—")

        m_orig = a.get("monto_original") or 0
        m_imp = a.get("monto") if a.get("monto") is not None else a.get("monto_aplicado", 0)
        s_rest = a.get("saldo_pendiente") if a.get("saldo_pendiente") is not None else a.get("nuevo_saldo", 0)

        ncs_doc = a.get("notas_credito", [])
        if ncs_doc:
            nc_total_doc = sum(nc.get("total", 0) for nc in ncs_doc)
            nc_nums_str = ", ".join(nc.get("numero", "") for nc in ncs_doc)
            nc_cell = Paragraph(
                f"<font size=6 color='#DC2626'><b>-{_fmt_gs(nc_total_doc)}</b></font><br/>"
                f"<font size=4.8 color='#64748B'>NC {nc_nums_str}</font>",
                ParagraphStyle("RecA5TDNC", parent=st_td_right, leading=6.8),
            )
        else:
            notas_cob = str(a.get("notas_cobranza") or "")
            if "NC" in notas_cob and "Devolución" in notas_cob:
                nc_cell = Paragraph("<font size=5.4 color='#DC2626'>NC en nota</font>", st_td_right)
            else:
                nc_cell = Paragraph("<font size=6 color='#94A3B8'>—</font>", st_td_right)

        titular_nom = (a.get("titular_nombre") or "").strip()
        rec_ind = (a.get("recibo_individual_numero") or "").strip()
        norm_tit = re.sub(r"[^A-Z0-9]", "", titular_nom.upper())
        if norm_tit and norm_tit != norm_name:
            tit_short = titular_nom[:34] + ("…" if len(titular_nom) > 34 else "")
            ind_badge = f" · <font color='#1E40AF'>{rec_ind}</font>" if rec_ind else ""
            doc_cell_html = (
                f"<font size=6.4 color='#0F172A'><b>{doc_num}</b></font><br/>"
                f"<font size=5.1 color='#475569'>{tit_short}{ind_badge}</font>"
            )
            doc_style = ParagraphStyle("RecA5DocSub", parent=st_td_left, leading=7.0)
        else:
            doc_cell_html = f"<font size=6.4 color='#0F172A'><b>{doc_num}</b></font>"
            doc_style = st_td_left

        return [
            Paragraph(doc_cell_html, doc_style),
            Paragraph(f"<font size=5.8 color='#475569'>{vto_str}</font>", st_td_left),
            Paragraph(f"<font size=6.1 color='#475569'>{_fmt_gs(m_orig)}</font>", st_td_right),
            nc_cell,
            Paragraph(f"<font size=6.2 color='#059669'><b>{_fmt_gs(m_imp)}</b></font>", st_td_right),
            Paragraph(f"<font size=6.1 color='#0F172A'>{_fmt_gs(s_rest)}</font>", st_td_right),
        ]

    def _make_alloc_table(n_rows: int) -> Table:
        rows_data = [t_alloc_head]
        if not allocations:
            rows_data.append([
                Paragraph("<font size=6 color='#64748B'><i>Pago / anticipo a cuenta sin factura específica</i></font>", st_td_left),
                Paragraph("—", st_td_left),
                Paragraph("—", st_td_right),
                Paragraph("—", st_td_right),
                Paragraph(f"<font size=6.2 color='#059669'><b>{_fmt_gs(monto_total)}</b></font>", st_td_right),
                Paragraph("—", st_td_right),
            ])
        else:
            for a in allocations[:n_rows]:
                rows_data.append(_build_alloc_row(a))
            if len(allocations) > n_rows:
                restantes = len(allocations) - n_rows
                tail = allocations[n_rows:]
                orig_otros = sum(Decimal(str(a.get("monto_original") or 0)) for a in tail)
                monto_otros = sum(Decimal(str(a.get("monto") if a.get("monto") is not None else a.get("monto_aplicado", 0))) for a in tail)
                nc_otros = sum(Decimal(str(a.get("total_nc") or 0)) for a in tail)
                sal_otros = sum(Decimal(str(a.get("saldo_pendiente") if a.get("saldo_pendiente") is not None else a.get("nuevo_saldo", 0))) for a in tail)
                nc_otros_cell = (
                    Paragraph(f"<font size=5.8 color='#DC2626'><b>-{_fmt_gs(nc_otros)}</b></font>", st_td_right)
                    if nc_otros > 0 else Paragraph("<font size=6 color='#94A3B8'>—</font>", st_td_right)
                )
                lbl_comp = "comprobante adicional imputado" if restantes == 1 else "comprobantes adicionales imputados"
                rows_data.append([
                    Paragraph(f"<font size=5.8 color='#475569'><i>(+ {restantes} {lbl_comp})</i></font>", st_td_left),
                    Paragraph("<font size=5.8 color='#94A3B8'>—</font>", st_td_left),
                    Paragraph(f"<font size=5.9 color='#475569'>{_fmt_gs(orig_otros)}</font>", st_td_right),
                    nc_otros_cell,
                    Paragraph(f"<font size=6.1 color='#059669'><b>{_fmt_gs(monto_otros)}</b></font>", st_td_right),
                    Paragraph(f"<font size=5.9 color='#0F172A'>{_fmt_gs(sal_otros)}</font>", st_td_right),
                ])

        tbl = Table(rows_data, colWidths=alloc_col_widths)
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, 0), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 3.5),
            ("TOPPADDING", (0, 1), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 1), (-1, -1), 2.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, HexColor("#F8FAFC")]),
            ("LINEBELOW", (0, 0), (-1, -1), 0.4, HexColor("#E2E8F0")),
            ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ]))
        return tbl

    # Medición exacta en puntos para garantizar 1 sola página A5 Vertical
    _, h_header = header_table.wrap(content_w, usable_h)
    _, h_rule = header_rule.wrap(content_w, usable_h)
    # HRFlowable suma spaceBefore + spaceAfter a su altura efectiva en el frame
    h_rule_eff = h_rule + header_rule.spaceBefore + header_rule.spaceAfter
    _, h_cli = cli_table.wrap(content_w, usable_h)
    _, h_tot = t_total.wrap(content_w, usable_h)
    _, h_foot = footer_table.wrap(content_w, usable_h)

    gap_after_cli = 2.5 * mm
    gap_after_tbl = 2.5 * mm
    min_gap_before_foot = 3.0 * mm

    fixed_h = h_header + h_rule_eff + h_cli + gap_after_cli + gap_after_tbl + h_tot + min_gap_before_foot + h_foot
    avail_table_h = max(22 * mm, usable_h - fixed_h)

    total_allocs = len(allocations)
    t_alloc = _make_alloc_table(total_allocs)
    _, h_tbl = t_alloc.wrap(content_w, usable_h)

    if total_allocs > 1 and h_tbl > avail_table_h:
        # Reducir filas mostradas hasta que quepa holgadamente en la única hoja A5 Vertical
        chosen_n = 1
        for candidate_n in range(min(total_allocs - 1, 18), 0, -1):
            cand_tbl = _make_alloc_table(candidate_n)
            _, cand_h = cand_tbl.wrap(content_w, usable_h)
            if cand_h <= avail_table_h:
                chosen_n = candidate_n
                t_alloc = cand_tbl
                h_tbl = cand_h
                break
        else:
            t_alloc = _make_alloc_table(1)
            _, h_tbl = t_alloc.wrap(content_w, usable_h)

    # Anclar el bloque de QR y firmas limpiamente al pie de la hoja A5 Vertical
    extra_footer_spacer = max(min_gap_before_foot, usable_h - (fixed_h - min_gap_before_foot + h_tbl))

    return [
        header_table,
        header_rule,
        cli_table,
        Spacer(1, gap_after_cli),
        t_alloc,
        Spacer(1, gap_after_tbl),
        t_total,
        Spacer(1, extra_footer_spacer),
        footer_table,
    ]


# Alias retrocompatible
_build_recibo_a6_elements = _build_recibo_a5_elements


def generate_recibo_a5_pdf(
    company: dict,
    receipt_data: dict,
    verification_base_url: str = "https://intelimarket.superextra.com.py",
) -> bytes:
    """Genera un Recibo Oficial de Cobranza profesional en formato A5 Vertical / Parado (148 x 210 mm),
    forzando siempre orientación portrait (mitad de A4 parado) y encajando estrictamente en 1 sola página
    con detalle de comprobantes, Notas de Crédito aplicadas, formas de pago multimoneda, retención IVA,
    firmas y código QR de verificación en línea."""
    buffer = io.BytesIO()
    page_w, page_h = portrait(A5)
    margin_lr = 7 * mm
    margin_tb = 7 * mm

    doc = SimpleDocTemplate(
        buffer,
        pagesize=(page_w, page_h),
        leftMargin=margin_lr,
        rightMargin=margin_lr,
        topMargin=margin_tb,
        bottomMargin=margin_tb,
        title=f"Recibo de Cobranza {receipt_data.get('numero_recibo', 'REC')}",
    )
    styles = getSampleStyleSheet()
    elements = _build_recibo_a5_elements(
        company,
        receipt_data,
        styles,
        verification_base_url=verification_base_url,
        avail_width=doc.width - 12,
        avail_height=doc.height - 14,
    )
    doc.build(elements)
    return buffer.getvalue()


# Alias retrocompatible para llamadas existentes
generate_recibo_a6_pdf = generate_recibo_a5_pdf


def generate_recibos_individuales_consolidados_pdf(
    company: dict,
    receipts_data: list[dict],
    verification_base_url: str = "https://intelimarket.superextra.com.py",
) -> bytes:
    """Genera un PDF multipágina en formato A5 Vertical / Parado (148 x 210 mm) conteniendo
    los recibos individuales (1 por página exacta) de cada funcionario titular de facturas
    a crédito de una remisión corporativa."""
    buffer = io.BytesIO()
    page_w, page_h = portrait(A5)
    margin_lr = 7 * mm
    margin_tb = 7 * mm

    doc = SimpleDocTemplate(
        buffer,
        pagesize=(page_w, page_h),
        leftMargin=margin_lr,
        rightMargin=margin_lr,
        topMargin=margin_tb,
        bottomMargin=margin_tb,
        title="Recibos Individuales de Finiquito",
    )
    styles = getSampleStyleSheet()
    elements: list = []
    for idx, rdata in enumerate(receipts_data):
        if idx > 0:
            elements.append(PageBreak())
        elements.extend(
            _build_recibo_a5_elements(
                company,
                rdata,
                styles,
                verification_base_url=verification_base_url,
                avail_width=doc.width - 12,
                avail_height=doc.height - 14,
            )
        )

    if not elements:
        elements.append(Paragraph("No hay recibos individuales generados para esta remisión.", styles["Normal"]))

    doc.build(elements)
    return buffer.getvalue()


# ── EXTRACTOS MASIVOS POR FUNCIONARIO (CONVENIOS / EMPRESAS VINCULADAS) ─────────

def generate_extractos_empresa_pdf(
    company: dict,
    empresa_nombre: str,
    periodo: str,
    funcionarios_data: list[dict],
    generated_by: str = "",
) -> bytes:
    """Genera el cuadernillo masivo de extractos de compra a crédito para RRHH de la
    empresa vinculada. Cada funcionario inicia en una PÁGINA NUEVA (PageBreak),
    con el detalle de sus vales/facturas y el Talón Legal de Autorización de
    Descuento de Nómina con espacio para firma y aclaración."""
    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, f"Extractos_{empresa_nombre}_{periodo}", company, generated_by)
    elements = []

    now_py = datetime.now(PY_TZ).strftime("%d/%m/%Y %H:%M")
    logo = _logo_flowable(company, max_w=38 * mm, max_h=13 * mm)
    razon_social = company.get("razon_social") or "GRUPO SANTA TERESA E.A.S."
    nombre_fantasia = company.get("nombre_fantasia") or "Extra Supermercado Mayorista"
    ruc_empresa = company.get("ruc") or "80150377-9"
    direccion = company.get("direccion") or "Alejo Garcia esq. Carlos Antonio López"
    ciudad = company.get("ciudad") or "Pedro Juan Caballero"

    sorted_funcs = sorted(
        funcionarios_data,
        key=lambda fn: (fn.get("customer_name") or fn.get("customer_nombre") or "").upper().strip(),
    )

    for idx, func in enumerate(sorted_funcs):
        if idx > 0:
            elements.append(PageBreak())

        # 1. ENCABEZADO INSTITUCIONAL
        empresa_text = (
            f"<font size=10 color='#002B49'><b>{nombre_fantasia}</b></font><br/>"
            f"<font size=7.5 color='#475569'>{razon_social} • RUC: <b>{ruc_empresa}</b></font><br/>"
            f"<font size=7 color='#64748B'>{direccion} — {ciudad}</font>"
        )
        sub_text = (
            f"<font size=7 color='#64748B'>CONVENIO CORPORATIVO</font><br/>"
            f"<font size=9 color='#002B49'><b>EXTRACTO MENSUAL DE CRÉDITO</b></font><br/>"
            f"<font size=7.5 color='#059669'><b>Período: {periodo}</b></font>"
        )

        header_table = Table(
            [[
                logo or Paragraph(f"<b>{nombre_fantasia}</b>", styles["Normal"]),
                Paragraph(empresa_text, styles["Normal"]),
                Paragraph(sub_text, ParagraphStyle("SubHdr", parent=styles["Normal"], alignment=TA_RIGHT)),
            ]],
            colWidths=[40 * mm, 85 * mm, 65 * mm],
        )
        header_table.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        elements.append(header_table)
        elements.append(_accent_bar(f"CONVENIO CORPORATIVO: {empresa_nombre.upper()}"))
        elements.append(Spacer(1, 8))

        # 2. CAJA DE DATOS DEL FUNCIONARIO Y EMPRESA EMPLEADORA
        f_nom = func.get("customer_name") or "Funcionario"
        f_ci = func.get("ci_numero") or func.get("customer_ruc") or "—"
        f_tel = func.get("customer_telefono") or "—"
        f_lim = _fmt_gs(func.get("limite_credito", 0))

        box_data = [
            [
                Paragraph("<font size=7 color='#64748B'><b>EMPRESA EMPLEADORA:</b></font><br/>"
                          f"<font size=8.5 color='#002B49'><b>{empresa_nombre}</b></font>", styles["Normal"]),
                Paragraph("<font size=7 color='#64748B'><b>FUNCIONARIO / BENEFICIARIO:</b></font><br/>"
                          f"<font size=8.5 color='#002B49'><b>{f_nom}</b></font>", styles["Normal"]),
                Paragraph("<font size=7 color='#64748B'><b>C.I. N° / RUC:</b></font><br/>"
                          f"<font size=8.5 color='#002B49'><b>{f_ci}</b></font>", styles["Normal"]),
                Paragraph("<font size=7 color='#64748B'><b>LÍNEA AUTORIZADA:</b></font><br/>"
                          f"<font size=8.5 color='#059669'><b>{f_lim}</b></font>", ParagraphStyle("FLim", parent=styles["Normal"], alignment=TA_RIGHT)),
            ]
        ]
        box_table = Table(box_data, colWidths=[55 * mm, 65 * mm, 35 * mm, 35 * mm])
        box_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F8FAFC")),
            ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ]))
        elements.append(box_table)
        elements.append(Spacer(1, 10))

        # 3. TABLA DE FACTURAS Y VALES DEL PERÍODO
        docs = sorted(
            func.get("documentos", []),
            key=lambda d: (str(d.get("fecha_emision") or ""), str(d.get("numero_documento") or "")),
        )
        t_rows = [[
            Paragraph("<font size=7.5 color='white'><b>FECHA</b></font>", styles["Normal"]),
            Paragraph("<font size=7.5 color='white'><b>COMPROBANTE / TICKET</b></font>", styles["Normal"]),
            Paragraph("<font size=7.5 color='white'><b>CONCEPTO / TIPO</b></font>", styles["Normal"]),
            Paragraph("<font size=7.5 color='white'><b>IMPORTE ORIGINAL (₲)</b></font>", ParagraphStyle("TH1", parent=styles["Normal"], alignment=TA_RIGHT)),
            Paragraph("<font size=7.5 color='white'><b>A DESCONTAR (₲)</b></font>", ParagraphStyle("TH2", parent=styles["Normal"], alignment=TA_RIGHT)),
        ]]

        total_desc = Decimal("0")
        for d in docs:
            f_em = d.get("fecha_emision")
            f_em_str = f_em.strftime("%d/%m/%Y") if hasattr(f_em, "strftime") else str(f_em)[:10] if f_em else "—"
            num_doc = d.get("numero_documento") or "S/N"
            tipo_doc = str(d.get("tipo") or "Compra Crédito Extra").upper()
            m_orig = Decimal(str(d.get("monto_original") or 0))
            s_pend = Decimal(str(d.get("saldo_pendiente") or 0))
            total_desc += s_pend

            t_rows.append([
                Paragraph(f"<font size=7 color='#475569'>{f_em_str}</font>", styles["Normal"]),
                Paragraph(f"<font size=7 color='#0F172A'><b>{num_doc}</b></font>", styles["Normal"]),
                Paragraph(f"<font size=7 color='#64748B'>{tipo_doc}</font>", styles["Normal"]),
                Paragraph(f"<font size=7 color='#64748B'>{_fmt_gs(m_orig)}</font>", ParagraphStyle("TR1", parent=styles["Normal"], alignment=TA_RIGHT)),
                Paragraph(f"<font size=7.5 color='#002B49'><b>{_fmt_gs(s_pend)}</b></font>", ParagraphStyle("TR2", parent=styles["Normal"], alignment=TA_RIGHT)),
            ])

        if not docs:
            t_rows.append([
                Paragraph("<font size=7 color='#64748B'><i>Sin consumos registrados en este corte</i></font>", styles["Normal"]),
                Paragraph("", styles["Normal"]), Paragraph("", styles["Normal"]), Paragraph("", styles["Normal"]), Paragraph("₲ 0", styles["Normal"]),
            ])

        # Fila Total
        t_rows.append([
            Paragraph("<font size=8 color='#002B49'><b>TOTAL A DESCONTAR DEL SALARIO:</b></font>", styles["Normal"]),
            Paragraph("", styles["Normal"]),
            Paragraph(f"<font size=7 color='#64748B'>({len(docs)} comprobantes)</font>", styles["Normal"]),
            Paragraph("", styles["Normal"]),
            Paragraph(f"<font size=9.5 color='#002B49'><b>{_fmt_gs(total_desc)}</b></font>", ParagraphStyle("TRT", parent=styles["Normal"], alignment=TA_RIGHT)),
        ])

        t_docs = Table(t_rows, colWidths=[25 * mm, 50 * mm, 45 * mm, 35 * mm, 35 * mm])
        t_docs.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, HexColor("#F8FAFC")]),
            ("LINEBELOW", (0, 0), (-1, -2), 0.5, HexColor("#E2E8F0")),
            ("BACKGROUND", (0, -1), (-1, -1), HexColor("#E2E8F0")),
            ("LINEABOVE", (0, -1), (-1, -1), 1, PRIMARY_COLOR),
            ("SPAN", (0, -1), (1, -1)),
        ]))
        elements.append(t_docs)
        elements.append(Spacer(1, 6))

        # Total en letras
        letras = _numero_a_letras(int(total_desc))
        p_letras = Paragraph(
            f"<font size=7 color='#64748B'><b>IMPORTE EN LETRAS:</b></font> "
            f"<font size=7.5 color='#0F172A'><b>{letras} GUARANÍES</b></font>",
            styles["Normal"]
        )
        elements.append(p_letras)
        elements.append(Spacer(1, 14))

        # 4. TALÓN FORMAL DE AUTORIZACIÓN DE DESCUENTO POR NÓMINA
        talon_intro = (
            f"<b>AUTORIZACIÓN DE DESCUENTO EN NÓMINA SALARIAL (CCT / LEY LABORAL N° 213/93)</b><br/>"
            f"Yo, <b>{f_nom}</b>, con documento de identidad N° <b>{f_ci}</b>, en mi carácter de funcionario dependiente de la firma "
            f"<b>{empresa_nombre}</b>, autorizo de manera libre, expresa e irrevocable a mi empleador a deducir de mis haberes y beneficios "
            f"correspondientes al período <b>{periodo}</b> la suma de <b>₲ {_fmt_gs(total_desc)}</b> ({letras} GUARANÍES), "
            f"en concepto de cancelación de compras a crédito realizadas por mi persona en <b>{nombre_fantasia}</b>, "
            f"conforme a los vales y comprobantes detallados precedentemente."
        )

        talon_box = [
            [Paragraph(f"<font size=7 color='#334155'>{talon_intro}</font>", styles["Normal"])],
            [Spacer(1, 16)],
            [
                Table(
                    [[
                        Paragraph("<br/><br/>____________________________________________<br/>"
                                  f"<font size=7 color='#475569'><b>Firma del Funcionario</b><br/>{f_nom} — C.I.: {f_ci}</font>", ParagraphStyle("TF1", parent=styles["Normal"], alignment=TA_CENTER)),
                        Paragraph("<br/><br/>____________________________________________<br/>"
                                  "<font size=7 color='#475569'><b>Recepción RRHH / Liquidación</b><br/>Firma y Sello de la Empresa</font>", ParagraphStyle("TF2", parent=styles["Normal"], alignment=TA_CENTER)),
                    ]],
                    colWidths=[90 * mm, 90 * mm],
                )
            ]
        ]
        t_talon = Table(talon_box, colWidths=[190 * mm])
        t_talon.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F1F5F9")),
            ("BOX", (0, 0), (-1, -1), 0.75, HexColor("#94A3B8")),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ]))
        elements.append(t_talon)

    doc.build(elements)
    return buffer.getvalue()


# ── RESUMEN CONSOLIDADO DE REMISIÓN A EMPRESA (ACTA DE CORTE Y ENTREGA) ─────────

def generate_remision_consolidada_pdf(
    company: dict,
    remission: dict,
    generated_by: str = "",
) -> bytes:
    """Genera el documento ejecutivo de Remisión Consolidada de Convenio Empresarial en A4.
    Incluye cuadro resumen de KPIs corporativos, nómina detallada de empleados con montos
    a retener, y el Acta Formal de Recepción y Conformidad con firma de RRHH, sello y fecha."""
    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, f"Remision_{remission.get('numero_remision')}", company, generated_by)
    elements = []

    logo = _logo_flowable(company, max_w=42 * mm, max_h=14 * mm)
    razon_social = company.get("razon_social") or "GRUPO SANTA TERESA E.A.S."
    nombre_fantasia = company.get("nombre_fantasia") or "Extra Supermercado Mayorista"
    ruc_empresa = company.get("ruc") or "80150377-9"
    direccion = company.get("direccion") or "Alejo Garcia esq. Carlos Antonio López"
    ciudad = company.get("ciudad") or "Pedro Juan Caballero"

    # 1. ENCABEZADO OFICIAL
    empresa_text = (
        f"<font size=10.5 color='#002B49'><b>{nombre_fantasia}</b></font><br/>"
        f"<font size=8 color='#475569'>{razon_social} • RUC: <b>{ruc_empresa}</b></font><br/>"
        f"<font size=7 color='#64748B'>{direccion} — {ciudad}</font>"
    )
    num_rem = remission.get("numero_remision") or "REM-S/N"
    periodo = remission.get("periodo_mes") or "—"
    f_rem = remission.get("fecha_remision")
    f_rem_str = f_rem.strftime("%d/%m/%Y") if hasattr(f_rem, "strftime") else str(f_rem or "—")

    sub_text = (
        f"<font size=7.5 color='#64748B'>DOCUMENTO FISCAL INTERNO</font><br/>"
        f"<font size=11 color='#002B49'><b>REMISIÓN CONSOLIDADA</b></font><br/>"
        f"<font size=9 color='#059669'><b>N° {num_rem}</b></font><br/>"
        f"<font size=7 color='#475569'>Emisión: {f_rem_str}</font>"
    )

    header_table = Table(
        [[
            logo or Paragraph(f"<b>{nombre_fantasia}</b>", styles["Normal"]),
            Paragraph(empresa_text, styles["Normal"]),
            Paragraph(sub_text, ParagraphStyle("SubHdr2", parent=styles["Normal"], alignment=TA_RIGHT)),
        ]],
        colWidths=[42 * mm, 83 * mm, 65 * mm],
    )
    header_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(header_table)
    elements.append(_accent_bar(f"ACTA DE REMISIÓN CONSOLIDADA — LOTE {remission.get('numero_remision')}"))
    elements.append(Spacer(1, 8))

    # 2. CAJA DESTINATARIA (EMPRESA VINCULADA)
    emp_nom = remission.get("empresa_vinculada_nombre") or "Empresa Vinculada"
    emp_ruc = remission.get("empresa_vinculada_ruc") or "—"
    estado_rem = remission.get("estado") or "REMITIDO"

    dest_data = [
        [
            Paragraph("<font size=7 color='#64748B'><b>EMPRESA DESTINATARIA (CONVENIO):</b></font><br/>"
                      f"<font size=9.5 color='#002B49'><b>{emp_nom}</b></font>", styles["Normal"]),
            Paragraph("<font size=7 color='#64748B'><b>RUC DE LA EMPRESA:</b></font><br/>"
                      f"<font size=9 color='#002B49'><b>{emp_ruc}</b></font>", styles["Normal"]),
            Paragraph("<font size=7 color='#64748B'><b>PERÍODO DE CORTE:</b></font><br/>"
                      f"<font size=9 color='#002B49'><b>{periodo}</b></font>", styles["Normal"]),
            Paragraph("<font size=7 color='#64748B'><b>ESTADO:</b></font><br/>"
                      f"<font size=9 color='#059669'><b>{estado_rem}</b></font>", ParagraphStyle("EstR", parent=styles["Normal"], alignment=TA_RIGHT)),
        ]
    ]
    dest_table = Table(dest_data, colWidths=[65 * mm, 45 * mm, 40 * mm, 40 * mm])
    dest_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F8FAFC")),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    elements.append(dest_table)
    elements.append(Spacer(1, 10))

    # 3. 4 KPI CARDS CORPORATIVAS
    monto_total = Decimal(str(remission.get("monto_total") or 0))
    saldo_pend = Decimal(str(remission.get("saldo_pendiente") or 0))
    cant_func = remission.get("cantidad_funcionarios") or 0
    cant_docs = remission.get("cantidad_documentos") or 0

    kpi_val = ParagraphStyle("KpiV", fontName=FONT_BOLD, fontSize=13, textColor=PRIMARY_COLOR, leading=16, alignment=TA_CENTER)
    kpi_sub = ParagraphStyle("KpiS", fontName=FONT_REGULAR, fontSize=7, textColor=GRAY_MEDIUM, leading=9, alignment=TA_CENTER)

    kpis_table = Table(
        [[
            [Paragraph("MONTO TOTAL REMISIÓN", kpi_sub), Paragraph(_fmt_gs(monto_total), kpi_val)],
            [Paragraph("SALDO A COBRAR", kpi_sub), Paragraph(_fmt_gs(saldo_pend), ParagraphStyle("KV2", parent=kpi_val, textColor=HexColor("#059669")))],
            [Paragraph("TOTAL FUNCIONARIOS", kpi_sub), Paragraph(str(cant_func), kpi_val)],
            [Paragraph("COMPROBANTES", kpi_sub), Paragraph(str(cant_docs), kpi_val)],
        ]],
        colWidths=[47.5 * mm, 47.5 * mm, 47.5 * mm, 47.5 * mm],
    )
    kpis_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F1F5F9")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("LINEAFTER", (0, 0), (-2, 0), 0.5, HexColor("#CBD5E1")),
    ]))
    elements.append(kpis_table)
    elements.append(Spacer(1, 10))

    # 4. TABLA DETALLADA DE NÓMINA (FUNCIONARIOS Y MONTOS)
    funcionarios = sorted(
        remission.get("funcionarios", []),
        key=lambda fn: (fn.get("customer_name") or "").upper().strip(),
    )
    nom_rows = [[
        Paragraph("<font size=7.5 color='white'><b>#</b></font>", styles["Normal"]),
        Paragraph("<font size=7.5 color='white'><b>C.I. / RUC</b></font>", styles["Normal"]),
        Paragraph("<font size=7.5 color='white'><b>APELLIDOS Y NOMBRES DEL FUNCIONARIO</b></font>", styles["Normal"]),
        Paragraph("<font size=7.5 color='white'><b>VALES / FACTURAS</b></font>", ParagraphStyle("NTH1", parent=styles["Normal"], alignment=TA_CENTER)),
        Paragraph("<font size=7.5 color='white'><b>IMPORTE A DESCONTAR (₲)</b></font>", ParagraphStyle("NTH2", parent=styles["Normal"], alignment=TA_RIGHT)),
    ]]

    tot_calc = Decimal("0")
    for i, fn in enumerate(funcionarios, start=1):
        ci = fn.get("ci_numero") or fn.get("customer_ruc") or "—"
        nom = fn.get("customer_name") or "Funcionario"
        c_docs = fn.get("cantidad_documentos") or len(fn.get("documentos", [])) or 1
        m_fn = Decimal(str(fn.get("monto_total") or fn.get("saldo_total") or 0))
        tot_calc += m_fn

        nom_rows.append([
            Paragraph(f"<font size=7 color='#64748B'>{i}</font>", styles["Normal"]),
            Paragraph(f"<font size=7 color='#0F172A'><b>{ci}</b></font>", styles["Normal"]),
            Paragraph(f"<font size=7 color='#0F172A'><b>{nom}</b></font>", styles["Normal"]),
            Paragraph(f"<font size=7 color='#475569'>{c_docs} comprobante(s)</font>", ParagraphStyle("NCR", parent=styles["Normal"], alignment=TA_CENTER)),
            Paragraph(f"<font size=7.5 color='#002B49'><b>{_fmt_gs(m_fn)}</b></font>", ParagraphStyle("NVR", parent=styles["Normal"], alignment=TA_RIGHT)),
        ])

    # Fila Total
    nom_rows.append([
        Paragraph("<font size=8 color='#002B49'><b>TOTAL CONSOLIDADO A LIQUIDAR:</b></font>", styles["Normal"]),
        Paragraph("", styles["Normal"]),
        Paragraph(f"<font size=7.5 color='#64748B'>{cant_func} funcionarios</font>", styles["Normal"]),
        Paragraph(f"<font size=7 color='#64748B'>{cant_docs} docs</font>", ParagraphStyle("NTD", parent=styles["Normal"], alignment=TA_CENTER)),
        Paragraph(f"<font size=9.5 color='#002B49'><b>{_fmt_gs(monto_total or tot_calc)}</b></font>", ParagraphStyle("NTT", parent=styles["Normal"], alignment=TA_RIGHT)),
    ])

    t_nom = Table(nom_rows, colWidths=[10 * mm, 30 * mm, 80 * mm, 35 * mm, 35 * mm])
    t_nom.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, HexColor("#F8FAFC")]),
        ("LINEBELOW", (0, 0), (-1, -2), 0.5, HexColor("#E2E8F0")),
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#E2E8F0")),
        ("LINEABOVE", (0, -1), (-1, -1), 1, PRIMARY_COLOR),
        ("SPAN", (0, -1), (1, -1)),
    ]))
    elements.append(t_nom)
    elements.append(Spacer(1, 6))

    # Total en letras
    letras = _numero_a_letras(int(monto_total or tot_calc))
    elements.append(Paragraph(
        f"<font size=7 color='#64748B'><b>SON GUARANÍES:</b></font> "
        f"<font size=7.5 color='#0F172A'><b>{letras} GUARANÍES</b></font>",
        styles["Normal"]
    ))
    elements.append(Spacer(1, 14))

    # 5. ACTA FORMAL DE RECEPCIÓN Y CONFORMIDAD LEGAL (RRHH / FINANZAS)
    acta_txt = (
        f"<b>ACTA DE RECEPCIÓN Y COMPROMISO DE PAGO CORPORATIVO</b><br/>"
        f"Por medio de la presente, la firma <b>{emp_nom}</b> (RUC <b>{emp_ruc}</b>) acusa recibo formal del lote consolidado "
        f"de extractos individuales y nómina de retención salarial bajo el N° de Remisión <b>{num_rem}</b>, "
        f"correspondiente al período <b>{periodo}</b>, por un importe total de <b>₲ {_fmt_gs(monto_total or tot_calc)}</b>. "
        f"La empresa empleadora asume la responsabilidad de procesar las deducciones en los salarios de los colaboradores "
        f"conforme a las autorizaciones individuales firmadas, y efectuar la transferencia bancaria correspondiente a la cuenta "
        f"de <b>{razon_social}</b> dentro del plazo acordado."
    )

    acta_box = [
        [Paragraph(f"<font size=7 color='#334155'>{acta_txt}</font>", styles["Normal"])],
        [Spacer(1, 18)],
        [
            Table(
                [[
                    Paragraph("<br/><br/>____________________________________________<br/>"
                              f"<font size=7 color='#475569'><b>Por Extra Supermercado Mayorista</b><br/>Entregado por: {generated_by or 'Administración'}</font>", ParagraphStyle("AF1", parent=styles["Normal"], alignment=TA_CENTER)),
                    Paragraph("<br/><br/>____________________________________________<br/>"
                              f"<font size=7 color='#475569'><b>Por {emp_nom}</b><br/>Firma Responsable RRHH / Administración</font>", ParagraphStyle("AF2", parent=styles["Normal"], alignment=TA_CENTER)),
                    Paragraph("<br/><br/>____________________________________________<br/>"
                              "<font size=7 color='#475569'><b>Sello de la Empresa y Fecha</b><br/>Recepción y Conformidad</font>", ParagraphStyle("AF3", parent=styles["Normal"], alignment=TA_CENTER)),
                ]],
                colWidths=[63 * mm, 63 * mm, 64 * mm],
            )
        ]
    ]
    t_acta = Table(acta_box, colWidths=[190 * mm])
    t_acta.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F1F5F9")),
        ("BOX", (0, 0), (-1, -1), 0.75, HexColor("#94A3B8")),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    elements.append(t_acta)

    doc.build(elements)
    return buffer.getvalue()


