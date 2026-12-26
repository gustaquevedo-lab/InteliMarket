"""
Generador de PDF Premium para pedidos y presupuestos armados por el
Agente de IA Conversacional de Extra Supermercado (WhatsApp / IntelliZapp).
"""

import io
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Optional, List, Dict, Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
)
from reportlab.lib.colors import HexColor


PRIMARY_COLOR = HexColor("#0F766E")    # Verde Azulado corporativo
SECONDARY_COLOR = HexColor("#0D9488")
DARK_COLOR = HexColor("#0F172A")
GRAY_LIGHT = HexColor("#F8FAFC")
GRAY_BORDER = HexColor("#E2E8F0")
GRAY_TEXT = HexColor("#64748B")
WHITE = HexColor("#FFFFFF")
ACCENT_COLOR = HexColor("#EA580C")


def _fmt_gs(val: float) -> str:
    return f"{int(round(val)):,}".replace(",", ".")


def _fmt_brl(val: float) -> str:
    return f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def generate_whatsapp_order_pdf(
    order_code: str,
    customer_name: str,
    customer_phone: str,
    items: List[Dict[str, Any]],
    total_pyg: float,
    exchange_rate_brl: float = 0.0,
    created_at: Optional[datetime] = None,
    notes: str = "",
) -> bytes:
    """
    Genera un PDF premium con el detalle de los productos pedidos por el cliente.
    """
    buffer = io.BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=15 * mm,
        leftMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "OrderTitle",
        fontName="Helvetica-Bold",
        fontSize=15,
        textColor=PRIMARY_COLOR,
        alignment=TA_LEFT,
        spaceAfter=3,
    )

    subtitle_style = ParagraphStyle(
        "OrderSubtitle",
        fontName="Helvetica",
        fontSize=8,
        textColor=GRAY_TEXT,
        alignment=TA_LEFT,
        spaceAfter=6,
    )

    right_header_style = ParagraphStyle(
        "OrderHeaderRight",
        fontName="Helvetica-Bold",
        fontSize=11,
        textColor=DARK_COLOR,
        alignment=TA_RIGHT,
    )

    right_sub_style = ParagraphStyle(
        "OrderHeaderRightSub",
        fontName="Helvetica",
        fontSize=8,
        textColor=GRAY_TEXT,
        alignment=TA_RIGHT,
    )

    table_header_style = ParagraphStyle(
        "TableHeader",
        fontName="Helvetica-Bold",
        fontSize=8,
        textColor=WHITE,
        alignment=TA_CENTER,
    )

    cell_left = ParagraphStyle(
        "CellLeft",
        fontName="Helvetica",
        fontSize=8,
        textColor=DARK_COLOR,
        alignment=TA_LEFT,
    )

    cell_right = ParagraphStyle(
        "CellRight",
        fontName="Helvetica",
        fontSize=8,
        textColor=DARK_COLOR,
        alignment=TA_RIGHT,
    )

    cell_center = ParagraphStyle(
        "CellCenter",
        fontName="Helvetica",
        fontSize=8,
        textColor=DARK_COLOR,
        alignment=TA_CENTER,
    )

    tz_asuncion = ZoneInfo("America/Asuncion")
    fecha_emision = (created_at or datetime.now(tz_asuncion)).astimezone(tz_asuncion)
    fecha_str = fecha_emision.strftime("%d/%m/%Y %H:%M hs")

    elements = []

    # 1. ENCABEZADO
    header_data = [
        [
            Paragraph("<b>EXTRA SUPERMERCADO MAYORISTA</b>", title_style),
            Paragraph(f"<b>PEDIDO / COTIZACIÓN</b><br/><font color='#0F766E'>#{order_code}</font>", right_header_style),
        ],
        [
            Paragraph("GRUPO SANTA TERESA E.A.S. • RUC: 80150377-9<br/>Canal Oficial de WhatsApp • Atención al Cliente", subtitle_style),
            Paragraph(f"Fecha: {fecha_str}<br/>Moneda Base: Guaraníes (PYG)", right_sub_style),
        ]
    ]

    header_table = Table(header_data, colWidths=[110 * mm, 70 * mm])
    header_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ("TOPPADDING", (0, 0), (-1, -1), 1),
    ]))
    elements.append(header_table)
    elements.append(Spacer(1, 4 * mm))
    elements.append(HRFlowable(width="100%", thickness=1, color=PRIMARY_COLOR, spaceAfter=8))

    # 2. DATOS DEL CLIENTE
    client_box = [
        [
            Paragraph("<b>Cliente:</b>", cell_left),
            Paragraph(customer_name or "Cliente General", cell_left),
            Paragraph("<b>Teléfono / WhatsApp:</b>", cell_left),
            Paragraph(customer_phone, cell_left),
        ]
    ]
    t_client = Table(client_box, colWidths=[20 * mm, 70 * mm, 38 * mm, 52 * mm])
    t_client.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), GRAY_LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.5, GRAY_BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(t_client)
    elements.append(Spacer(1, 5 * mm))

    # 3. TABLA DE ÍTEMS
    headers = [
        Paragraph("#", table_header_style),
        Paragraph("Descripción del Producto", table_header_style),
        Paragraph("Cant.", table_header_style),
        Paragraph("P. Unit (Gs)", table_header_style),
        Paragraph("Subtotal (Gs)", table_header_style),
    ]
    if exchange_rate_brl > 0:
        headers.append(Paragraph("Subtotal (R$)", table_header_style))

    table_data = [headers]

    for idx, it in enumerate(items, start=1):
        cant = float(it.get("quantity", 1))
        precio = float(it.get("unit_price", 0))
        subtotal = cant * precio

        row = [
            Paragraph(str(idx), cell_center),
            Paragraph(str(it.get("product_name", "Producto")), cell_left),
            Paragraph(f"{cant:g}", cell_center),
            Paragraph(_fmt_gs(precio), cell_right),
            Paragraph(_fmt_gs(subtotal), cell_right),
        ]
        if exchange_rate_brl > 0:
            brl_sub = subtotal / exchange_rate_brl if exchange_rate_brl > 0 else 0
            row.append(Paragraph(f"R$ {_fmt_brl(brl_sub)}", cell_right))

        table_data.append(row)

    if exchange_rate_brl > 0:
        col_widths = [10 * mm, 70 * mm, 18 * mm, 26 * mm, 28 * mm, 28 * mm]
    else:
        col_widths = [10 * mm, 90 * mm, 20 * mm, 30 * mm, 30 * mm]

    items_table = Table(table_data, colWidths=col_widths, repeatRows=1)
    items_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.5, GRAY_BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, GRAY_LIGHT]),
    ]))
    elements.append(items_table)
    elements.append(Spacer(1, 4 * mm))

    # 4. RESUMEN DE TOTALES
    total_brl = (total_pyg / exchange_rate_brl) if exchange_rate_brl > 0 else 0.0

    totals_rows = [
        [
            Paragraph("<b>TOTAL EN GUARANÍES:</b>", ParagraphStyle("TLabel", fontName="Helvetica-Bold", fontSize=10, textColor=DARK_COLOR, alignment=TA_RIGHT)),
            Paragraph(f"<b>Gs. {_fmt_gs(total_pyg)}</b>", ParagraphStyle("TVal", fontName="Helvetica-Bold", fontSize=12, textColor=PRIMARY_COLOR, alignment=TA_RIGHT)),
        ]
    ]

    if exchange_rate_brl > 0:
        totals_rows.append([
            Paragraph(f"Equivalente en Reales (Cambio 1 R$ = Gs. {_fmt_gs(exchange_rate_brl)}):", ParagraphStyle("TSub", fontName="Helvetica", fontSize=8, textColor=GRAY_TEXT, alignment=TA_RIGHT)),
            Paragraph(f"<b>R$ {_fmt_brl(total_brl)}</b>", ParagraphStyle("TValBRL", fontName="Helvetica-Bold", fontSize=10, textColor=ACCENT_COLOR, alignment=TA_RIGHT)),
        ])

    totals_table = Table(totals_rows, colWidths=[120 * mm, 60 * mm])
    totals_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    elements.append(totals_table)

    # 5. NOTAS Y CONDICIONES
    elements.append(Spacer(1, 6 * mm))
    note_text = (
        "<b>Nota de Atención:</b> Este documento representa un presupuesto o pedido preliminar solicitado por WhatsApp. "
        "Los precios y disponibilidad quedan sujetos a confirmación de stock al momento del cierre en caja o confirmación del operador humano. "
        "¡Gracias por elegir <b>Extra Supermercado</b>!"
    )
    elements.append(Paragraph(note_text, ParagraphStyle("Notes", fontName="Helvetica", fontSize=7.5, textColor=GRAY_TEXT, alignment=TA_CENTER, leading=10)))

    doc.build(elements)
    return buffer.getvalue()


def _numero_a_letras_py(monto: int) -> str:
    """Convierte entero PYG a letras en español legal Paraguay (DNIT)."""
    unidades = ["", "UN", "DOS", "TRES", "CUATRO", "CINCO", "SEIS", "SIETE", "OCHO", "NUEVE"]
    diez_19 = ["DIEZ", "ONCE", "DOCE", "TRECE", "CATORCE", "QUINCE", "DIECISEIS", "DIECISIETE", "DIECIOCHO", "DIECINUEVE"]
    veintis = ["VEINTE", "VEINTIUN", "VEINTIDOS", "VEINTITRES", "VEINTICUATRO", "VEINTICINCO", "VEINTISEIS", "VEINTISIETE", "VEINTIOCHO", "VEINTINUEVE"]
    decenas = ["", "DIEZ", "VEINTE", "TREINTA", "CUARENTA", "CINCUENTA", "SESENTA", "SETENTA", "OCHENTA", "NOVENTA"]
    centenas = ["", "CIENTO", "DOSCIENTOS", "TRESCIENTOS", "CUATROCIENTOS", "QUINIENTOS", "SEISCIENTOS", "SETECIENTOS", "OCHOCIENTOS", "NOVECIENTOS"]

    def _c(n: int) -> str:
        if n == 0:
            return ""
        if n == 100:
            return "CIEN"
        c, rem = divmod(n, 100)
        d, u = divmod(rem, 10)
        parts = []
        if c:
            parts.append(centenas[c])
        if 10 <= rem <= 19:
            parts.append(diez_19[rem - 10])
        elif 20 <= rem <= 29:
            parts.append(veintis[rem - 20])
        elif rem >= 30:
            parts.append(decenas[d] + (f" Y {unidades[u]}" if u else ""))
        elif u:
            parts.append(unidades[u])
        return " ".join(parts).strip()

    n = max(0, int(round(monto)))
    if n == 0:
        return "CERO"
    millones, rem_m = divmod(n, 1_000_000)
    miles, resto = divmod(rem_m, 1_000)
    out = []
    if millones == 1:
        out.append("UN MILLON")
    elif millones > 1:
        out.append(f"{_c(millones)} MILLONES")
    if miles == 1:
        out.append("MIL")
    elif miles > 1:
        out.append(f"{_c(miles)} MIL")
    if resto > 0:
        out.append(_c(resto))
    return " ".join(out).strip()


def generate_autoimpresor_invoice_pdf(
    factura_numero: str,
    order_numero: str,
    customer_name: str,
    customer_doc: str,
    customer_address: str,
    items: List[Dict[str, Any]],
    total_pyg: int,
    iva_10: int,
    iva_5: int,
    payment_label: str,
    pickup_pin: Optional[str] = None,
    timbrado_numero: str = "18545636",
    timbrado_vigencia: str = "01/01/2026 al 31/01/2027",
    fecha_emision_utc: Optional[datetime] = None,
) -> bytes:
    """
    Genera el PDF Oficial de Factura Autoimpresor (Punto 001-020 — Canal Digital WhatsApp)
    para Extra Supermercado Mayorista (GRUPO SANTA TERESA E.A.S., RUC 80150377-9).
    Cumple estrictamente zona horaria America/Asuncion y regla canónica PYG sin 'Gs.'.
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=12 * mm,
        leftMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
    )

    navy = HexColor("#001654")
    orange = HexColor("#EE7B1D")
    tz_py = ZoneInfo("America/Asuncion")
    dt_local = (fecha_emision_utc or datetime.now(tz_py)).astimezone(tz_py)
    fecha_str = dt_local.strftime("%d/%m/%Y %H:%M")

    st_company = ParagraphStyle("InvComp", fontName="Helvetica-Bold", fontSize=13, textColor=navy, leading=16)
    st_sub = ParagraphStyle("InvSub", fontName="Helvetica", fontSize=8, textColor=DARK_COLOR, leading=11)
    st_box_center = ParagraphStyle("InvBoxC", fontName="Helvetica-Bold", fontSize=9, textColor=navy, alignment=TA_CENTER, leading=12)
    st_fac_num = ParagraphStyle("InvNum", fontName="Helvetica-Bold", fontSize=12, textColor=orange, alignment=TA_CENTER, leading=15)
    st_lbl = ParagraphStyle("InvLbl", fontName="Helvetica", fontSize=8.5, textColor=DARK_COLOR, leading=12)
    st_th = ParagraphStyle("InvTH", fontName="Helvetica-Bold", fontSize=8, textColor=WHITE, alignment=TA_CENTER)
    st_td_l = ParagraphStyle("InvTDL", fontName="Helvetica", fontSize=8, textColor=DARK_COLOR, alignment=TA_LEFT)
    st_td_c = ParagraphStyle("InvTDC", fontName="Helvetica", fontSize=8, textColor=DARK_COLOR, alignment=TA_CENTER)
    st_td_r = ParagraphStyle("InvTDR", fontName="Helvetica", fontSize=8, textColor=DARK_COLOR, alignment=TA_RIGHT)
    st_td_rb = ParagraphStyle("InvTDRB", fontName="Helvetica-Bold", fontSize=8.5, textColor=DARK_COLOR, alignment=TA_RIGHT)

    elements = []

    # 1. CABECERA FISCAL AUTOIMPRESOR (DNIT PARAGUAY)
    left_block = [
        Paragraph("<b>EXTRA SUPERMERCADO MAYORISTA</b>", st_company),
        Paragraph(
            "<b>GRUPO SANTA TERESA E.A.S.</b><br/>"
            "Comercio al por mayor y menor de productos de supermercado<br/>"
            "Calle Carlos Antonio López c/ Alejo García — Barrio General Díaz<br/>"
            "Pedro Juan Caballero · Amambay · Paraguay · Tel.: +595 985 656668",
            st_sub,
        ),
    ]
    right_block = [
        Paragraph(
            f"<b>TIMBRADO Nº {timbrado_numero}</b><br/>"
            f"<font size='7.5'>Vigencia: {timbrado_vigencia}</font><br/>"
            f"<b>RUC: 80150377-9</b><br/>"
            f"<font size='8'>AUTOIMPRESOR · CONDICIÓN: CONTADO</font>",
            st_box_center,
        ),
        Paragraph(f"<b>FACTURA</b><br/>{factura_numero}", st_fac_num),
    ]

    hdr_tbl = Table([[left_block, right_block]], colWidths=[116 * mm, 70 * mm])
    hdr_tbl.setStyle(TableStyle([
        ("BOX", (0, 0), (0, 0), 0.8, GRAY_BORDER),
        ("BOX", (1, 0), (1, 0), 1.2, navy),
        ("BACKGROUND", (1, 0), (1, 0), GRAY_LIGHT),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    elements.append(hdr_tbl)
    elements.append(Spacer(1, 3 * mm))

    # 2. DATOS DEL RECEPTOR / PAGO
    pin_str = f" &nbsp;|&nbsp; <b>PIN de Retiro:</b> {pickup_pin}" if pickup_pin else ""
    cust_rows = [
        [
            Paragraph(f"<b>Fecha y Hora de Emisión:</b> {fecha_str}", st_lbl),
            Paragraph("<b>Condición de Venta:</b> CONTADO", st_lbl),
        ],
        [
            Paragraph(f"<b>Nombre o Razón Social:</b> {(customer_name or 'CONSUMIDOR FINAL').upper()}", st_lbl),
            Paragraph(f"<b>RUC / C.I. Nº:</b> {customer_doc or '44444401-7'}", st_lbl),
        ],
        [
            Paragraph(f"<b>Dirección:</b> {customer_address or 'PEDRO JUAN CABALLERO'}", st_lbl),
            Paragraph(f"<b>Medio de Pago:</b> {payment_label}", st_lbl),
        ],
        [
            Paragraph(f"<b>Pedido Origen:</b> {order_numero} (Canal Oficial WhatsApp){pin_str}", st_lbl),
            Paragraph("<b>Moneda:</b> Guaraníes (PYG)", st_lbl),
        ],
    ]
    cust_tbl = Table(cust_rows, colWidths=[116 * mm, 70 * mm])
    cust_tbl.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.8, GRAY_BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, GRAY_BORDER),
        ("BACKGROUND", (0, 0), (-1, -1), WHITE),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    elements.append(cust_tbl)
    elements.append(Spacer(1, 3 * mm))

    # 3. DETALLE DE MERCADERÍAS (COLUMNAS REGLAMENTARIAS: EXENTAS | 5% | 10%, SIN PREFIJO Gs.)
    t_rows = [[
        Paragraph("Cant.", st_th),
        Paragraph("Descripción", st_th),
        Paragraph("Precio Unit.", st_th),
        Paragraph("Exentas", st_th),
        Paragraph("Gravadas 5%", st_th),
        Paragraph("Gravadas 10%", st_th),
    ]]
    sum_ex = 0
    sum_g5 = 0
    sum_g10 = 0
    for it in items:
        qty = float(it.get("cantidad") or 1)
        qty_s = str(int(qty)) if qty == int(qty) else f"{qty:.3f}"
        pu = int(round(float(it.get("precio_unitario") or 0)))
        sub = int(round(float(it.get("total") or (qty * pu))))
        tasa = int(round(float(it.get("iva_tasa") if it.get("iva_tasa") is not None else 10)))
        c_ex = _fmt_gs(sub) if tasa == 0 else "0"
        c_5 = _fmt_gs(sub) if tasa == 5 else "0"
        c_10 = _fmt_gs(sub) if tasa == 10 else "0"
        if tasa == 0:
            sum_ex += sub
        elif tasa == 5:
            sum_g5 += sub
        else:
            sum_g10 += sub
        t_rows.append([
            Paragraph(qty_s, st_td_c),
            Paragraph(str(it.get("descripcion") or "Producto")[:95], st_td_l),
            Paragraph(_fmt_gs(pu), st_td_r),
            Paragraph(c_ex, st_td_r),
            Paragraph(c_5, st_td_r),
            Paragraph(c_10, st_td_r),
        ])

    t_rows.append([
        Paragraph("", st_td_c),
        Paragraph("<b>SUBTOTALES</b>", st_td_rb),
        Paragraph("", st_td_r),
        Paragraph(f"<b>{_fmt_gs(sum_ex)}</b>", st_td_rb),
        Paragraph(f"<b>{_fmt_gs(sum_g5)}</b>", st_td_rb),
        Paragraph(f"<b>{_fmt_gs(sum_g10)}</b>", st_td_rb),
    ])

    det_tbl = Table(
        t_rows,
        colWidths=[16 * mm, 76 * mm, 24 * mm, 22 * mm, 24 * mm, 24 * mm],
        repeatRows=1,
    )
    det_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), navy),
        ("GRID", (0, 0), (-1, -1), 0.5, GRAY_BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, GRAY_LIGHT]),
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#F1F5F9")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(det_tbl)
    elements.append(Spacer(1, 2.5 * mm))

    # 4. TOTAL A PAGAR EN LETRAS Y LIQUIDACIÓN LEGAL DEL IVA
    tot_int = int(round(total_pyg))
    iva5_int = int(round(iva_5))
    iva10_int = int(round(iva_10))
    iva_tot_int = iva5_int + iva10_int
    letras = _numero_a_letras_py(tot_int)

    foot_rows = [
        [
            Paragraph(f"<b>TOTAL A PAGAR (GUARANÍES):</b> SON GUARANÍES {letras}.-", st_lbl),
            Paragraph(f"<b>₲\u00A0{_fmt_gs(tot_int)}</b>", ParagraphStyle("TotBig", fontName="Helvetica-Bold", fontSize=12, textColor=navy, alignment=TA_RIGHT)),
        ],
        [
            Paragraph(
                f"<b>LIQUIDACIÓN DEL IVA:</b> &nbsp;&nbsp; (5%): <b>{_fmt_gs(iva5_int)}</b> &nbsp;&nbsp;|&nbsp;&nbsp; "
                f"(10%): <b>{_fmt_gs(iva10_int)}</b> &nbsp;&nbsp;|&nbsp;&nbsp; "
                f"<b>TOTAL IVA: {_fmt_gs(iva_tot_int)}</b>",
                st_lbl,
            ),
            Paragraph("<font size='7.5' color='#64748B'>Original: Cliente · Duplicado: Archivo Tributario</font>", ParagraphStyle("Orig", fontName="Helvetica", fontSize=7.5, alignment=TA_RIGHT)),
        ],
    ]
    foot_tbl = Table(foot_rows, colWidths=[140 * mm, 46 * mm])
    foot_tbl.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 1.0, navy),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, GRAY_BORDER),
        ("BACKGROUND", (0, 0), (-1, 0), HexColor("#FFF7ED")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(foot_tbl)

    doc.build(elements)
    return buffer.getvalue()
