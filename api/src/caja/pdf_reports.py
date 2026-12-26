"""Reportes PDF de Caja/Bóveda — Fase 4 del overhaul. Reusa los helpers
visuales compartidos de integrated_finance.pdf_reports (mismo estilo que
Bancos, AP y AR) en vez de reimplementar estilos de tabla."""
from __future__ import annotations
import io
from decimal import Decimal
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

TZ_ASUNCION = ZoneInfo("America/Asuncion")

def _to_asuncion_tz(dt: datetime | str | None) -> datetime | None:
    if not dt:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except Exception:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TZ_ASUNCION)

from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, Spacer, Table, TableStyle, KeepTogether

from api.src.integrated_finance.pdf_reports import (
    _base_doc, _base_landscape_doc, _company_header, _company_landscape_header,
    _fmt_gs, _build, _totals_table,
    RED, GRAY_LIGHT, PRIMARY_COLOR, WHITE, FONT_BOLD, FONT_REGULAR,
    GRAY_DARK, GRAY_MEDIUM,
)


def _fmt_val(v, is_divisa=False) -> str:
    """Formatea valores monetarios tabulares sin símbolos repetitivos de moneda."""
    if v is None or float(v or 0) == 0:
        return "0,00" if is_divisa else "0"
    if is_divisa:
        return f"{float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{int(round(float(v))):,}".replace(",", ".")


def _fmt_dif(v) -> str:
    """Formatea diferencias con signo explícito y sin símbolos de moneda."""
    if v is None or round(float(v or 0)) == 0:
        return "0"
    n = int(round(float(v)))
    sign = "+" if n > 0 else ""
    return f"{sign}{n:,}".replace(",", ".")


def generate_arqueo_diario_pdf(company: dict, sessiones: list[dict], fecha_desde: date, fecha_hasta: date, generated_by: str = "") -> bytes:
    """Acta de Arqueo y Conciliación Consolidada de Cajas en formato HORIZONTAL (A4 Landscape, ancho útil 273mm).
    Diseñado específicamente para impresión profesional (ahorro de tóner, fondo claro, sin bloques negros pesados).
    Detalla por terminal y cajero todas las formas de pago desglosadas por canal operativo de tesorería:
    Fondo, Efectivo PYG, BRL, USD, Bancard POS, Dinelco POS, QR, PIX, Transferencias, Extra Club y Cheques,
    con horas de cierre simplificadas (HH:MM), números tabulares limpios y triple firma institucional."""
    buffer = io.BytesIO()
    doc, styles = _base_landscape_doc(buffer, "Acta Consolidada de Movimientos y Arqueo de Cajas", company, generated_by)
    
    USABLE_W = 273 * mm
    subtitulo = f"Período Auditado: Del {fecha_desde.strftime('%d/%m/%Y')} al {fecha_hasta.strftime('%d/%m/%Y')}"
    elements = _company_landscape_header(
        company, styles, "ACTA CONSOLIDADA DE MOVIMIENTOS Y ARQUEO DE CAJAS",
        subtitulo,
        generated_by,
    )

    if not sessiones:
        elements.append(Paragraph("Sin cierres de caja registrados en el período seleccionado.", styles["Small"]))
        _build(doc, elements)
        return buffer.getvalue()

    # ─────────────────────────────────────────────────────────────────────────
    # 0. CANALES OPERATIVOS ACTIVOS CON MOVIMIENTO (> 0) EN EL PERÍODO
    # ─────────────────────────────────────────────────────────────────────────
    CANDIDATE_CHANNELS = [
        ("monto_efectivo", "Efec. PYG", "PYG", False),
        ("monto_efectivo_brl", "Reales (R$)", "BRL", False),
        ("monto_efectivo_usd", "Dólares ($)", "USD", False),
        ("total_drops_gs", "(-) Retiros", "PYG", True),
        ("monto_bancard_debito", "Bancard Déb.", "PYG", False),
        ("monto_bancard_credito", "Bancard Créd.", "PYG", False),
        ("monto_bancard_qr", "Bancard QR", "PYG", False),
        ("monto_dinelco_debito", "Dinelco Déb.", "PYG", False),
        ("monto_dinelco_credito", "Dinelco Créd.", "PYG", False),
        ("monto_dinelco_qr", "Dinelco QR", "PYG", False),
        ("monto_plugpay_pix", "Plug Pay PIX", "PYG", False),
        ("monto_bancard_pix", "Bancard PIX", "PYG", False),
        ("monto_dinelco_pix", "Dinelco PIX", "PYG", False),
        ("monto_extra_club", "Extra Club", "PYG", False),
        ("monto_transferencia", "Transf. SIPAP", "PYG", False),
        ("monto_cheque", "Cheques", "PYG", False),
        ("monto_otro", "Otros Medios", "PYG", False),
        # Adelantos de efectivo ("Cobrá tu salario"): plata que salió de la gaveta contra el voucher de una tarjeta
        ("monto_adelanto_dinelco", "Adelanto Dinelco", "PYG", True),
        ("monto_adelanto_red_pagos", "Adelanto Red Pagos", "PYG", True),
    ]

    # Soporte de respaldo para registros legacy agrupados si no tienen desglose específico
    tot_b_deb = sum(s.get("monto_bancard_debito") or 0 for s in sessiones)
    tot_b_cred = sum(s.get("monto_bancard_credito") or 0 for s in sessiones)
    if tot_b_deb == 0 and tot_b_cred == 0 and sum(s.get("monto_bancard") or 0 for s in sessiones) > 0:
        CANDIDATE_CHANNELS.append(("monto_bancard", "Bancard POS", "PYG", False))

    tot_d_deb = sum(s.get("monto_dinelco_debito") or 0 for s in sessiones)
    tot_d_cred = sum(s.get("monto_dinelco_credito") or 0 for s in sessiones)
    if tot_d_deb == 0 and tot_d_cred == 0 and sum(s.get("monto_dinelco") or 0 for s in sessiones) > 0:
        CANDIDATE_CHANNELS.append(("monto_dinelco", "Dinelco POS", "PYG", False))

    tot_b_qr = sum(s.get("monto_bancard_qr") or 0 for s in sessiones)
    tot_d_qr = sum(s.get("monto_dinelco_qr") or 0 for s in sessiones)
    if tot_b_qr == 0 and tot_d_qr == 0 and sum(s.get("monto_qr") or 0 for s in sessiones) > 0:
        CANDIDATE_CHANNELS.append(("monto_qr", "Cobro QR", "PYG", False))

    tot_p_pix = sum(s.get("monto_plugpay_pix") or 0 for s in sessiones)
    tot_b_pix = sum(s.get("monto_bancard_pix") or 0 for s in sessiones)
    if tot_p_pix == 0 and tot_b_pix == 0 and sum(s.get("monto_pix") or 0 for s in sessiones) > 0:
        CANDIDATE_CHANNELS.append(("monto_pix", "Cobro PIX", "PYG", False))

    active_channels = []
    for field_key, label, curr, is_ded in CANDIDATE_CHANNELS:
        tot_val = sum(s.get(field_key) or 0 for s in sessiones)
        if tot_val > 0:
            active_channels.append({
                "field": field_key,
                "label": label,
                "currency": curr,
                "total": tot_val,
                "is_deduction": is_ded,
            })

    # Incluir columna de diferencia de comprobantes físicos (vouchers) si hubo faltantes/discrepancias
    tot_dif_vouchers = sum(s.get("diferencia_vouchers_gs") or 0 for s in sessiones)
    if any(abs(s.get("diferencia_vouchers_gs") or 0) > 0 for s in sessiones):
        active_channels.append({
            "field": "diferencia_vouchers_gs",
            "label": "Dif. Vouchers",
            "currency": "PYG",
            "total": tot_dif_vouchers,
            "is_deduction": False,
            "is_signed": True,
        })

    # Si por alguna razón no hubiera ningún medio (período vacío), al menos dejamos Efectivo PYG
    if not active_channels:
        active_channels.append({
            "field": "monto_efectivo",
            "label": "Efec. PYG",
            "currency": "PYG",
            "total": 0,
            "is_deduction": False,
        })

    # Totales acumulados
    total_facturado_periodo = sum(s.get("total_facturado_pyg") or 0 for s in sessiones)
    total_drops_periodo = sum(s.get("total_drops_gs") or 0 for s in sessiones)
    total_esperado = sum(s.get("monto_cierre_esperado") or 0 for s in sessiones)
    total_contado = sum((s.get("monto_total") if s.get("monto_total") is not None else s.get("monto_cierre")) or 0 for s in sessiones)
    total_diferencia = total_contado - total_esperado
    total_verificadas = sum(1 for s in sessiones if s.get("estado") == "verificada" or s.get("is_verificada"))
    total_pendientes = len(sessiones) - total_verificadas
    sum_electronico_total = sum(s.get("no_efectivo_pyg") or 0 for s in sessiones)

    # ─────────────────────────────────────────────────────────────────────────
    # 1. KPI CARDS PANORÁMICAS (Fondo claro para impresión, 54.6mm c/u = 273mm)
    # ─────────────────────────────────────────────────────────────────────────
    dif_color = "#059669" if abs(total_diferencia) < 30000 else ("#DC2626" if total_diferencia <= -30000 else "#D97706")
    dif_signo = "+" if total_diferencia > 0 else ""
    card_dif_text = f"{dif_signo}{_fmt_gs(total_diferencia)}"
    if abs(total_diferencia) < 30000:
        dictamen_global = "CONFORME (SIN DIFERENCIA SIGNIFICATIVA)" if abs(total_diferencia) > 0 else "CONFORME (EXACTO)"
    elif total_diferencia <= -30000:
        dictamen_global = "FALTANTE CONSOLIDADO"
    else:
        dictamen_global = "SOBRANTE CONSOLIDADO"

    kpi_data = [
        [
            Paragraph("<font size=6 color='#64748B'><b>1. TOTAL FACTURADO (VENTAS)</b></font><br/>"
                      f"<font size=10.5 color='#0F172A'><b>{_fmt_gs(total_facturado_periodo)}</b></font><br/>"
                      "<font size=5.8 color='#94A3B8'>Ventas brutas del período</font>", styles["Normal"]),
            Paragraph("<font size=6 color='#64748B'><b>2. (-) RETIROS / CASH DROPS</b></font><br/>"
                      f"<font size=10.5 color='{'#DC2626' if total_drops_periodo > 0 else '#0F172A'}'><b>{f'-{_fmt_gs(total_drops_periodo)}' if total_drops_periodo > 0 else '0 Gs.'}</b></font><br/>"
                      f"<font size=5.8 color='#94A3B8'>Sangrías remitidas a Bóveda</font>", styles["Normal"]),
            Paragraph("<font size=6 color='#64748B'><b>3. (=) TOTAL ESPERADO EN CIERRE</b></font><br/>"
                      f"<font size=10.5 color='#0F172A'><b>{_fmt_gs(total_esperado)}</b></font><br/>"
                      f"<font size=5.8 color='#94A3B8'>Efectivo gaveta + Comprobantes</font>", styles["Normal"]),
            Paragraph("<font size=6 color='#64748B'><b>4. TOTAL RENDIDO AUDITADO</b></font><br/>"
                      f"<font size=10.5 color='#0F172A'><b>{_fmt_gs(total_contado)}</b></font><br/>"
                      f"<font size=5.8 color='#94A3B8'>Efectivo físico + Comprobantes</font>", styles["Normal"]),
            Paragraph("<font size=6 color='#64748B'><b>5. DIFERENCIA NETA CONSOLIDADA</b></font><br/>"
                      f"<font size=10.5 color='{dif_color}'><b>{card_dif_text}</b></font><br/>"
                      f"<font size=5.8 color='{dif_color}'><b>{dictamen_global}</b></font>", styles["Normal"]),
        ]
    ]
    t_kpis = Table(kpi_data, colWidths=[54.6 * mm, 54.6 * mm, 54.6 * mm, 54.6 * mm, 54.6 * mm])
    t_kpis.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F8FAFC")),
        ("BOX", (0, 0), (0, 0), 0.5, HexColor("#CBD5E1")),
        ("BOX", (1, 0), (1, 0), 0.5, HexColor("#CBD5E1")),
        ("BOX", (2, 0), (2, 0), 0.5, HexColor("#CBD5E1")),
        ("BOX", (3, 0), (3, 0), 0.5, HexColor("#CBD5E1")),
        ("BOX", (4, 0), (4, 0), 0.5, HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elements.append(t_kpis)
    elements.append(Spacer(1, 4))

    # ─────────────────────────────────────────────────────────────────────────
    # 2. PANEL RESUMEN EXCLUSIVAMENTE CON CANALES ACTIVOS (273mm)
    # ─────────────────────────────────────────────────────────────────────────
    res_medios_cells = []
    for ch in active_channels:
        if ch["field"] == "monto_efectivo_brl":
            tot_brl = sum(s.get("monto_efectivo_brl") or 0 for s in sessiones)
            tot_brl_gs = sum(s.get("monto_efectivo_brl_gs") or 0 for s in sessiones)
            v_str = f"R$ {tot_brl:,.2f} (₲ {_fmt_val(tot_brl_gs)})"
        elif ch["field"] == "monto_efectivo_usd":
            tot_usd = sum(s.get("monto_efectivo_usd") or 0 for s in sessiones)
            tot_usd_gs = sum(s.get("monto_efectivo_usd_gs") or 0 for s in sessiones)
            v_str = f"US$ {tot_usd:,.2f} (₲ {_fmt_val(tot_usd_gs)})"
        elif ch.get("is_signed"):
            v_str = _fmt_dif(ch["total"])
            color_val = "#DC2626" if ch["total"] < 0 else ("#059669" if ch["total"] > 0 else "#0F172A")
            res_medios_cells.append(
                Paragraph(f"<font size=5.5 color='#64748B'>{ch['label']}:</font> "
                          f"<font size=6.2 color='{color_val}'><b>{v_str}</b></font>", styles["Normal"])
            )
            continue
        elif ch.get("is_deduction"):
            v_str = f"-{_fmt_gs(ch['total'])}"
        else:
            v_str = _fmt_gs(ch["total"])
        color_val = "#DC2626" if ch.get("is_deduction") else "#0F172A"
        res_medios_cells.append(
            Paragraph(f"<font size=5.5 color='#64748B'>{ch['label']}:</font> "
                      f"<font size=6.2 color='{color_val}'><b>{v_str}</b></font>", styles["Normal"])
        )

    w_cell = (273.0 / len(res_medios_cells)) * mm
    t_res_medios = Table([res_medios_cells], colWidths=[w_cell] * len(res_medios_cells))
    t_res_medios.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F1F5F9")),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, HexColor("#E2E8F0")),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elements.append(t_res_medios)
    elements.append(Spacer(1, 4))

    # ─────────────────────────────────────────────────────────────────────────
    # 3. GRILLA MATRICIAL PANORÁMICA CON COLUMNAS DINÁMICAS (273mm)
    # ─────────────────────────────────────────────────────────────────────────
    head_left = styles.get("CellHead", styles["Normal"])
    head_right = styles.get("CellHeadRight", styles["MetaRight"])
    head_center = styles.get("CellHeadCenter", styles["Normal"])
    cell_text = styles.get("CellText", styles["Normal"])
    cell_bold = styles.get("CellTextBold", styles["Normal"])

    num_ch = len(active_channels)
    if num_ch <= 6:
        font_sz = 6.2
        leading_sz = 7.8
        pad_lr = 1.6
    elif num_ch <= 8:
        font_sz = 5.8
        leading_sz = 7.2
        pad_lr = 1.2
    elif num_ch <= 10:
        font_sz = 5.4
        leading_sz = 6.8
        pad_lr = 1.0
    else:
        font_sz = 4.8
        leading_sz = 6.0
        pad_lr = 0.8

    t_cell_num = ParagraphStyle("TCellNum", fontName=FONT_REGULAR, fontSize=font_sz, leading=leading_sz, textColor=GRAY_DARK, alignment=TA_RIGHT)
    t_cell_num_bold = ParagraphStyle("TCellNumBold", fontName=FONT_BOLD, fontSize=font_sz, leading=leading_sz, textColor=GRAY_DARK, alignment=TA_RIGHT)
    t_cell_head_r = ParagraphStyle("TCellHeadR", fontName=FONT_BOLD, fontSize=font_sz, leading=leading_sz, textColor=HexColor("#0F172A"), alignment=TA_RIGHT)
    t_cell_center = ParagraphStyle("TCellCenter", fontName=FONT_REGULAR, fontSize=font_sz, leading=leading_sz, textColor=GRAY_DARK, alignment=TA_CENTER)

    # Columnas fijas iniciales y finales:
    # Caja (14mm), Cajero/a (38mm) = 52mm
    # Total Rend. (23mm), Esperado (23mm), Diferencia (22mm), Dictamen (18mm) = 86mm
    # Total fijo = 138mm. Ancho disponible para canales = 273 - 138 = 135mm
    each_ch_w = 135.0 / num_ch

    header_row = [
        Paragraph("<b>Caja</b>", head_left),
        Paragraph("<b>Cajero/a Responsable</b>", head_left),
    ]
    col_widths = [14 * mm, 38 * mm]

    for ch in active_channels:
        header_row.append(Paragraph(f"<b>{ch['label']}</b>", t_cell_head_r))
        col_widths.append(each_ch_w * mm)

    header_row.extend([
        Paragraph("<b>Total Rend.</b>", t_cell_head_r),
        Paragraph("<b>Esperado</b>", t_cell_head_r),
        Paragraph("<b>Diferencia</b>", t_cell_head_r),
        Paragraph("<b>Dictamen</b>", head_center),
    ])
    col_widths.extend([23 * mm, 23 * mm, 22 * mm, 18 * mm])

    table_rows = [header_row]

    style_cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), HexColor("#F1F5F9")),
        ("BOX", (0, 0), (-1, 0), 0.5, HexColor("#CBD5E1")),
        ("LINEBELOW", (0, 0), (-1, 0), 1.0, HexColor("#94A3B8")),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 3),
        ("TOPPADDING", (0, 0), (-1, 0), 3),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), pad_lr),
        ("RIGHTPADDING", (0, 0), (-1, -1), pad_lr),
    ]

    for idx, s in enumerate(sessiones, start=1):
        esp = s.get("monto_cierre_esperado") or 0
        cont = (s.get("monto_total") if s.get("monto_total") is not None else s.get("monto_cierre")) or 0
        dif = s.get("diferencia") if s.get("diferencia") is not None else (cont - esp)
        req_rev = bool(s.get("requiere_revision") or abs(dif) >= 30000)

        is_verificada = s.get("estado") == "verificada" or s.get("is_verificada")
        dif_txt = _fmt_dif(dif)
        if is_verificada:
            estado_badge = "✓ VERIFICADA" if not req_rev else "VERIF. C/DIF"
            badge_color = "#059669" if not req_rev else "#D97706"
        else:
            estado_badge = "REVISIÓN" if req_rev else "PENDIENTE"
            badge_color = "#DC2626" if req_rev else "#64748B"

        caja_cell = Paragraph(f"<b>{s.get('register_nombre') or 'Caja'}</b>", cell_bold)
        cajero_txt = f"{s.get('cajero_nombre') or '—'}" + (" <font color='#059669' size=5><b>✓VERIF</b></font>" if is_verificada else " <font color='#64748B' size=5>⏳PEND</font>")
        cajero_cell = Paragraph(cajero_txt, cell_text)

        row_cells = [caja_cell, cajero_cell]

        for ch in active_channels:
            f_key = ch["field"]
            is_deduction = ch.get("is_deduction", False)
            if f_key == "monto_efectivo_brl":
                val_brl = s.get("monto_efectivo_brl") or 0
                val_gs = s.get("monto_efectivo_brl_gs") or (val_brl * s.get("tasa_brl", 1130))
                if val_brl > 0:
                    c_p = Paragraph(f"<b>R$ {val_brl:,.2f}</b><br/><font size=4.8 color='#64748B'>(₲ {_fmt_val(val_gs)})</font>", t_cell_num)
                else:
                    c_p = Paragraph("—", t_cell_center)
            elif f_key == "monto_efectivo_usd":
                val_usd = s.get("monto_efectivo_usd") or 0
                val_gs = s.get("monto_efectivo_usd_gs") or (val_usd * s.get("tasa_usd", 5840))
                if val_usd > 0:
                    c_p = Paragraph(f"<b>US$ {val_usd:,.2f}</b><br/><font size=4.8 color='#64748B'>(₲ {_fmt_val(val_gs)})</font>", t_cell_num)
                else:
                    c_p = Paragraph("—", t_cell_center)
            elif ch.get("is_signed"):
                v = s.get(f_key) or 0
                if abs(v) > 0:
                    c_col = "#DC2626" if v < 0 else "#059669"
                    c_p = Paragraph(f"<font color='{c_col}'><b>{_fmt_dif(v)}</b></font>", t_cell_num)
                else:
                    c_p = Paragraph("—", t_cell_center)
            elif is_deduction:
                v = s.get(f_key) or 0
                if v > 0:
                    c_p = Paragraph(f"<font color='#DC2626'><b>-{_fmt_val(v)}</b></font>", t_cell_num)
                else:
                    c_p = Paragraph("—", t_cell_center)
            else:
                v = s.get(f_key) or 0
                if v > 0:
                    c_p = Paragraph(f"<b>{_fmt_val(v)}</b>", t_cell_num)
                else:
                    c_p = Paragraph("—", t_cell_center)
            row_cells.append(c_p)

        cont_cell = Paragraph(f"<b>{_fmt_val(cont)}</b>", t_cell_num_bold)
        esp_cell = Paragraph(_fmt_val(esp), t_cell_num)
        dif_cell = Paragraph(f"<font color='{badge_color}'><b>{dif_txt}</b></font>", t_cell_num_bold)
        dict_cell = Paragraph(f"<font size=5.5 color='{badge_color}'><b>{estado_badge}</b></font>", styles.get("CellHeadCenter", styles["Normal"]))

        row_cells.extend([cont_cell, esp_cell, dif_cell, dict_cell])
        table_rows.append(row_cells)

        bg_color = WHITE if idx % 2 != 0 else HexColor("#F8FAFC")
        style_cmds.extend([
            ("BACKGROUND", (0, idx), (-1, idx), bg_color),
            ("TOPPADDING", (0, idx), (-1, idx), 2.2),
            ("BOTTOMPADDING", (0, idx), (-1, idx), 2.2),
            ("LINEBELOW", (0, idx), (-1, idx), 0.25, HexColor("#E2E8F0")),
        ])

    # Fila de Totales Generales Finales con fondo claro de impresión
    tot_dif_txt = _fmt_dif(total_diferencia)
    tot_label = Paragraph("<b>TOTALES GENERALES CONSOLIDADOS</b>", head_left)

    tot_cells = [tot_label, ""]
    for ch in active_channels:
        f_key = ch["field"]
        is_deduction = ch.get("is_deduction", False)
        if f_key == "monto_efectivo_brl":
            tot_brl = sum(s.get("monto_efectivo_brl") or 0 for s in sessiones)
            tot_brl_gs = sum(s.get("monto_efectivo_brl_gs") or 0 for s in sessiones)
            p_tot = Paragraph(f"<b>R$ {tot_brl:,.2f}</b><br/><font size=4.8 color='#64748B'>(₲ {_fmt_val(tot_brl_gs)})</font>", t_cell_head_r)
        elif f_key == "monto_efectivo_usd":
            tot_usd = sum(s.get("monto_efectivo_usd") or 0 for s in sessiones)
            tot_usd_gs = sum(s.get("monto_efectivo_usd_gs") or 0 for s in sessiones)
            p_tot = Paragraph(f"<b>US$ {tot_usd:,.2f}</b><br/><font size=4.8 color='#64748B'>(₲ {_fmt_val(tot_usd_gs)})</font>", t_cell_head_r)
        elif ch.get("is_signed"):
            tot_val = sum(s.get(f_key) or 0 for s in sessiones)
            c_col = "#DC2626" if tot_val < 0 else ("#059669" if tot_val > 0 else "#0F172A")
            p_tot = Paragraph(f"<font color='{c_col}'><b>{_fmt_dif(tot_val)}</b></font>", t_cell_head_r)
        elif is_deduction:
            tot_drop = sum(s.get(f_key) or 0 for s in sessiones)
            p_tot = Paragraph(f"<font color='#DC2626'><b>-{_fmt_val(tot_drop)}</b></font>", t_cell_head_r) if tot_drop > 0 else Paragraph("0", t_cell_head_r)
        else:
            tot_val = sum(s.get(f_key) or 0 for s in sessiones)
            p_tot = Paragraph(f"<b>{_fmt_val(tot_val)}</b>", t_cell_head_r)
        tot_cells.append(p_tot)

    tot_cont = Paragraph(f"<b>{_fmt_val(total_contado)}</b>", t_cell_head_r)
    tot_esp = Paragraph(f"<b>{_fmt_val(total_esperado)}</b>", t_cell_head_r)
    tot_dif = Paragraph(f"<b>{tot_dif_txt}</b>", t_cell_head_r)
    tot_dict = Paragraph("<font size=5.5><b>TOTAL</b></font>", head_center)

    tot_cells.extend([tot_cont, tot_esp, tot_dif, tot_dict])

    tot_row_idx = len(table_rows)
    table_rows.append(tot_cells)

    style_cmds.extend([
        ("SPAN", (0, tot_row_idx), (1, tot_row_idx)),
        ("BACKGROUND", (0, tot_row_idx), (-1, tot_row_idx), HexColor("#F1F5F9")),
        ("LINEABOVE", (0, tot_row_idx), (-1, tot_row_idx), 1.0, HexColor("#0F172A")),
        ("LINEBELOW", (0, tot_row_idx), (-1, tot_row_idx), 1.5, HexColor("#0F172A")),
        ("TOPPADDING", (0, tot_row_idx), (-1, tot_row_idx), 3.5),
        ("BOTTOMPADDING", (0, tot_row_idx), (-1, tot_row_idx), 3.5),
        ("VALIGN", (0, tot_row_idx), (-1, tot_row_idx), "MIDDLE"),
    ])

    t_main = Table(table_rows, colWidths=col_widths, repeatRows=1)
    t_main.setStyle(TableStyle(style_cmds))
    elements.append(t_main)
    elements.append(Spacer(1, 6))

    # ─────────────────────────────────────────────────────────────────────────
    # 4. DECLARACIÓN LEGAL Y TRIPLES FIRMAS INSTITUCIONALES (SIN CAJERA)
    # ─────────────────────────────────────────────────────────────────────────
    aviso_leg = Paragraph(
        "<font size=6.5 color='#64748B'><i>El presente documento constituye el acta oficial de arqueo consolidado "
        "y auditoría general de valores físicos y electrónicos de la sucursal. Los importes reflejan fielmente las "
        "recaudaciones de caja y las diferencias determinadas quedan asentadas para su registro contable y control interno.</i></font>",
        styles["Normal"],
    )

    # 3 firmas institucionales en 273mm con separadores y líneas vectoriales continuas
    firmas_cells = [
        ["", "", ""],
        [
            Paragraph("<font size=7.5 color='#0F172A'><b>SUPERVISIÓN GENERAL DE CAJAS</b></font>", styles["Normal"]),
            Paragraph("<font size=7.5 color='#0F172A'><b>TESORERÍA / CUSTODIA DE FONDOS</b></font>", styles["Normal"]),
            Paragraph("<font size=7.5 color='#0F172A'><b>GERENCIA GENERAL / AUDITORÍA</b></font>", styles["Normal"]),
        ],
        [
            Paragraph("<font size=6.5 color='#64748B'>Verificación y Arqueo Físico de Cajas<br/>Fecha: ____/____/________   Hora: ____:____</font>", styles["Normal"]),
            Paragraph("<font size=6.5 color='#64748B'>Recepción y Certificación de Valores<br/>Fecha: ____/____/________   Hora: ____:____</font>", styles["Normal"]),
            Paragraph("<font size=6.5 color='#64748B'>Aprobación y Cierre Contable de Operaciones<br/>Fecha: ____/____/________   Hora: ____:____</font>", styles["Normal"]),
        ],
    ]
    # 3 bloques de 82mm con márgenes intermedios: 82 + 13.5 + 82 + 13.5 + 82 = 273mm
    t_firmas = Table(
        [
            [firmas_cells[0][0], "", firmas_cells[0][1], "", firmas_cells[0][2]],
            [firmas_cells[1][0], "", firmas_cells[1][1], "", firmas_cells[1][2]],
            [firmas_cells[2][0], "", firmas_cells[2][1], "", firmas_cells[2][2]],
        ],
        colWidths=[82 * mm, 13.5 * mm, 82 * mm, 13.5 * mm, 82 * mm],
        rowHeights=[14 * mm, None, None],
    )
    t_firmas.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEABOVE", (0, 1), (0, 1), 0.75, HexColor("#94A3B8")),
        ("LINEABOVE", (2, 1), (2, 1), 0.75, HexColor("#94A3B8")),
        ("LINEABOVE", (4, 1), (4, 1), 0.75, HexColor("#94A3B8")),
        ("TOPPADDING", (0, 1), (-1, 1), 3),
        ("BOTTOMPADDING", (0, 1), (-1, 1), 1),
        ("TOPPADDING", (0, 2), (-1, 2), 1),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
    ]))

    # KeepTogether asegura que las firmas institucionales no se dividan jamás
    elements.append(KeepTogether([
        aviso_leg,
        Spacer(1, 6),
        t_firmas,
    ]))

    _build(doc, elements)
    return buffer.getvalue()


def generate_boveda_movimientos_pdf(company: dict, entries: list[dict], fecha_desde: date, fecha_hasta: date, generated_by: str = "") -> bytes:
    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, "Movimientos de Bóveda", company, generated_by)
    elements = _company_header(
        company, styles, "Movimientos de Bóveda",
        f"Del {fecha_desde.strftime('%d/%m/%Y')} al {fecha_hasta.strftime('%d/%m/%Y')}",
        generated_by,
    )

    if not entries:
        elements.append(Paragraph("Sin movimientos de bóveda en el período seleccionado.", styles["Small"]))
        _build(doc, elements)
        return buffer.getvalue()

    en_boveda = [e for e in entries if e["estado"] == "en_boveda"]
    depositado = [e for e in entries if e["estado"] == "depositado"]
    resumen_rows = [
        ("Entradas en el período", str(len(entries)), False),
        ("Aún en bóveda", f"{len(en_boveda)} — {_fmt_gs(sum(e['monto_pyg'] for e in en_boveda))}", False),
        ("Ya depositadas", f"{len(depositado)} — {_fmt_gs(sum(e['monto_pyg'] for e in depositado))}", True),
    ]
    elements.append(_totals_table(resumen_rows))
    elements.append(Spacer(1, 10))

    header = ["Origen", "Fecha", "Monto PYG", "Estado", "Fecha depósito"]
    data = [header]
    for e in entries:
        e_created = _to_asuncion_tz(e.get("created_at"))
        data.append([
            e["origen"].replace("_", " ").title(),
            e_created.strftime("%d/%m/%Y %H:%M") if e_created else "—",
            _fmt_gs(e["monto_pyg"]),
            "En bóveda" if e["estado"] == "en_boveda" else "Depositado",
            e["fecha_deposito"].strftime("%d/%m/%Y") if e.get("fecha_deposito") else "—",
        ])

    t = Table(data, colWidths=[40 * mm, 36 * mm, 36 * mm, 34 * mm, 40 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (2, 0), (2, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, GRAY_LIGHT]),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(t)

    _build(doc, elements)
    return buffer.getvalue()


def generate_cierre_sesion_individual_pdf(
    company: dict,
    session_data: dict,
    payments_breakdown: dict,
    cash_drops: list[dict],
    generated_by: str = "",
) -> bytes:
    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, "Informe de Cierre de Caja", company, generated_by)
    s = session_data
    apertura_dt = s.get("fecha_apertura")
    cierre_dt = s.get("fecha_cierre")
    subtitulo = f"Caja: {s.get('register_nombre') or '—'}  |  Turno: {s.get('id', '')[:8].upper()}"
    
    elements = _company_header(
        company, styles, "Informe de Cierre de Caja / Arqueo Individual",
        subtitulo,
        generated_by,
    )

    # 1. METADATOS DE LA SESIÓN
    ap_local = _to_asuncion_tz(apertura_dt)
    ci_local = _to_asuncion_tz(cierre_dt)
    apertura_str = ap_local.strftime("%d/%m/%Y %H:%M:%S") if ap_local else "—"
    cierre_str = ci_local.strftime("%d/%m/%Y %H:%M:%S") if ci_local else "—"
    
    recon = s.get("recon")
    tot_facturado_gs = recon.get("total_cobrado_gs", 0) if recon else (s.get("efectivo_cobrado_pyg", 0) or 0)
    cant_tickets = recon.get("total_ventas_count", 0) if recon else 0

    meta_data = [
        ["Cajero/a:", Paragraph(f"<b>{s.get('cajero_nombre') or '—'}</b>", styles["Normal"]), "Caja / Terminal:", Paragraph(f"<b>{s.get('register_nombre') or '—'}</b>", styles["Normal"])],
        ["Fecha Apertura:", apertura_str, "Fecha Cierre:", cierre_str],
        ["Estado Sesión:", s.get("estado", "cerrada").upper(), "ID Sesión:", str(s.get("id", "—"))[:8].upper()],
        ["TOTAL FACTURADO:", Paragraph(f"<font color='#047857' size=8.5><b>{_fmt_gs(tot_facturado_gs)}</b></font> <font color='#475569'>({cant_tickets} tickets)</font>", styles["Normal"]), "Régimen Fiscal:", Paragraph("<b>Extra Supermercado (PYG)</b>", styles["Normal"])],
    ]
    t_meta = Table(meta_data, colWidths=[28 * mm, 64 * mm, 30 * mm, 64 * mm])
    t_meta.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), FONT_BOLD),
        ("FONTNAME", (2, 0), (2, -1), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
    ]))
    elements.append(t_meta)
    elements.append(Spacer(1, 8))

    # 2. RESUMEN FINANCIERO Y ARQUEO DE EFECTIVO
    elements.append(Paragraph("<b>1. ARQUEO Y CONCILIACIÓN DE EFECTIVO</b>", styles["Normal"]))
    elements.append(Spacer(1, 4))

    if recon:
        f_pyg = recon.get("fondo_pyg", 0)
        f_brl = recon.get("fondo_brl", 0)
        f_usd = recon.get("fondo_usd", 0)
        tot_facturado = recon.get("total_cobrado_gs", 0)
        tot_no_ef = recon.get("total_no_efectivo_gs", 0)
        ventas_ef_total = recon.get("ventas_ef_total_gs", max(0, tot_facturado - tot_no_ef))
        drops_pyg = recon.get("drops_pyg", 0)
        drops_total = recon.get("total_drops_gs", drops_pyg)
        esp_total = recon.get("esperado_total_gs", max(0, ventas_ef_total - drops_total))

        handoff = s.get("handoff") or recon.get("handoff") or {}
        if handoff.get("monto_confirmado_pyg") is not None:
            c_pyg = float(handoff.get("monto_confirmado_pyg") or 0)
            c_brl = float(handoff.get("monto_confirmado_brl") or 0)
            c_usd = float(handoff.get("monto_confirmado_usd") or 0)
        elif handoff.get("monto_declarado_pyg") is not None:
            c_pyg = float(handoff.get("monto_declarado_pyg") or 0)
            c_brl = float(handoff.get("monto_declarado_brl") or 0)
            c_usd = float(handoff.get("monto_declarado_usd") or 0)
        else:
            c_pyg = float(recon.get("contado_pyg", 0))
            c_brl = float(recon.get("contado_brl", 0))
            c_usd = float(recon.get("contado_usd", 0))

        tasa_brl = float(recon.get("tasa_brl", 1130))
        tasa_usd = float(recon.get("tasa_usd", 5840.1))
        c_brl_gs = float(recon.get("contado_brl_gs") if (handoff.get("monto_confirmado_pyg") is None and handoff.get("monto_declarado_pyg") is None) else (c_brl * tasa_brl))
        c_usd_gs = float(recon.get("contado_usd_gs") if (handoff.get("monto_confirmado_pyg") is None and handoff.get("monto_declarado_pyg") is None) else (c_usd * tasa_usd))
        c_total = float(c_pyg + c_brl_gs + c_usd_gs)

        dif_consolidada = float(c_total - float(esp_total))

        # ── Auditoría de comprobantes (se calcula aquí para poder usarla en la tabla principal) ──
        va = recon.get("vouchers_audit") or {}
        tiene_auditoria_vouchers = bool(va.get("auditado"))
        dif_vouch = float(va.get("diferencia_vouchers_gs", 0)) if tiene_auditoria_vouchers else 0.0
        sign_v = "+" if dif_vouch > 0 else ""
        dif_global = float(dif_consolidada + dif_vouch) if tiene_auditoria_vouchers else float(dif_consolidada)
        sign_g = "+" if dif_global > 0 else ""

        turno_cuadra_global = abs(dif_global) < 30000
        has_faltante_global_real = dif_global <= -30000
        cruce_medios_global = turno_cuadra_global and (abs(dif_consolidada) > 5000 or abs(dif_vouch) > 0)

        if turno_cuadra_global:
            color_g = "#065F46"
            estado_global = "CONFORME (CUADRADO CON CRUCE DE MEDIOS)" if cruce_medios_global else "CONFORME (CUADRADO)"
            color_g_hex = "#059669"
        elif has_faltante_global_real:
            color_g = "#991B1B"
            estado_global = "FALTANTE"
            color_g_hex = "#DC2626"
        else:
            color_g = "#92400E"
            estado_global = "SOBRANTE"
            color_g_hex = "#D97706"

        estado_cuadre = "CONFORME (CUADRADO)" if abs(dif_consolidada) < 30000 else ("COMPENSADO POR VOUCHERS" if (cruce_medios_global and dif_consolidada < 0) else ("SOBRANTE" if dif_consolidada > 0 else "FALTANTE"))
        signo_cons = "+" if dif_consolidada >= 0 else ""
        dif_color_hex = "#059669" if abs(dif_consolidada) < 30000 else ("#D97706" if (cruce_medios_global and dif_consolidada < 0) else ("#D97706" if dif_consolidada > 0 else "#DC2626"))

        style_th = ParagraphStyle("TH", parent=styles["Normal"], fontName=FONT_BOLD, fontSize=7.5, leading=9, textColor=HexColor("#0F172A"))
        style_tl = ParagraphStyle("TL", parent=styles["Normal"], fontSize=7, leading=8.5, textColor=HexColor("#334155"))
        style_tr = ParagraphStyle("TR", parent=styles["Normal"], fontSize=7, leading=8.5, alignment=TA_RIGHT, fontName=FONT_BOLD, textColor=HexColor("#0F172A"))
        style_tr_num = ParagraphStyle("TRN", parent=styles["Normal"], fontSize=7, leading=8.5, alignment=TA_RIGHT, textColor=HexColor("#0F172A"))

        # Tabla Izquierda: Conciliación Efectivo Esperado (100% en Guaraníes)
        cant_tickets = recon.get("total_ventas_count", 0)
        drops_p_str = f"-{_fmt_gs(drops_total)}" if drops_total > 0 else "0 Gs."
        tot_ajustes = float(recon.get("total_ajustes_reclasificados_gs") or 0)
        tot_no_ef_pos = max(0.0, float(tot_no_ef) - tot_ajustes) if tot_ajustes > 0 else float(tot_no_ef)

        esp_rows = [
            [Paragraph("<b>1.A CONCILIACIÓN EFECTIVO ESPERADO (₲)</b>", style_th), ""],
            [Paragraph(f"Total Ventas Facturadas ({cant_tickets} tickets):", style_tl), Paragraph(f"{_fmt_gs(tot_facturado)}", style_tr_num)],
        ]
        if tot_ajustes > 0:
            esp_rows.append([
                Paragraph("(-) Medios No Efectivo POS:", style_tl),
                Paragraph(f"-{_fmt_gs(tot_no_ef_pos)}", style_tr_num)
            ])
            esp_rows.append([
                Paragraph("(-) Reclasif. Efectivo a Comprobantes:", style_tl),
                Paragraph(f"-{_fmt_gs(tot_ajustes)}", style_tr_num)
            ])
        else:
            esp_rows.append([
                Paragraph("(-) Medios No Efectivo (Tarjetas, QR, PIX):", style_tl),
                Paragraph(f"-{_fmt_gs(tot_no_ef)}", style_tr_num)
            ])
        esp_rows.extend([
            [Paragraph("(=) Efectivo Total por Ventas:", style_tl), Paragraph(f"{_fmt_gs(ventas_ef_total)}", style_tr_num)],
            [Paragraph("(-) Retiros / Cash Drops Confirmados:", style_tl), Paragraph(drops_p_str, style_tr_num)],
            [Paragraph("<b>(=) TOTAL ESPERADO A RENDIR:</b>", style_th), Paragraph(f"<b>{_fmt_gs(esp_total)}</b>", style_tr)],
        ])
        t_esp = Table(esp_rows, colWidths=[58 * mm, 33 * mm])
        t_esp.setStyle(TableStyle([
            ("SPAN", (0, 0), (1, 0)),
            ("BACKGROUND", (0, 0), (1, 0), HexColor("#F1F5F9")),
            ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
            ("LINEBELOW", (0, 0), (-1, 0), 1.0, HexColor("#94A3B8")),
            ("LINEABOVE", (0, -1), (-1, -1), 0.75, HexColor("#94A3B8")),
            ("BACKGROUND", (0, -1), (-1, -1), HexColor("#F8FAFC")),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
        ]))

        # Tabla Derecha: Desglose Efectivo Físico Rendido a Tesorería
        brl_entregado_str = f"R$ {_fmt_val(c_brl, is_divisa=True)}"
        usd_entregado_str = f"US$ {_fmt_val(c_usd, is_divisa=True)}"
        ren_rows = [
            [Paragraph("<b>1.B DESGLOSE EFECTIVO RENDIDO A TESORERÍA</b>", style_th), ""],
            [Paragraph("Efectivo Físico Guaraníes (PYG):", style_tl), Paragraph(f"{_fmt_gs(c_pyg)}", style_tr_num)],
            [Paragraph(f"Efectivo Reales ({brl_entregado_str} x {_fmt_gs(tasa_brl)}):", style_tl), Paragraph(f"{_fmt_gs(c_brl_gs)}", style_tr_num)],
            [Paragraph(f"Efectivo Dólares ({usd_entregado_str} x {_fmt_gs(tasa_usd)}):", style_tl), Paragraph(f"{_fmt_gs(c_usd_gs)}", style_tr_num)],
            [Paragraph("<b>TOTAL RENDIDO A TESORERÍA:</b>", style_th), Paragraph(f"<b>{_fmt_gs(c_total)}</b>", style_tr)],
            [Paragraph("<b>DIFERENCIA EFECTIVO (Rendido - Esperado):</b>", style_th), Paragraph(f"<font color='{dif_color_hex}'><b>{signo_cons}{_fmt_gs(dif_consolidada)} ({estado_cuadre})</b></font>", style_tr)],
        ]
        if tot_ajustes > 0:
            ren_rows.append([
                Paragraph("<i>(+) Vouchers en sobre reclasificados:</i>", ParagraphStyle("TDE_ADJ", parent=style_tl, fontName="Helvetica-Oblique", fontSize=6.0, textColor=HexColor("#0284C7"))),
                Paragraph(f"<font color='#0284C7'><i>+{_fmt_gs(tot_ajustes)}</i></font>", ParagraphStyle("TDEV_ADJ", parent=style_tr_num, fontName="Helvetica-Oblique", fontSize=6.0)),
            ])
            ren_rows.append([
                Paragraph("<i>Entrega vs Declarado Cajera:</i>", ParagraphStyle("TDE", parent=style_tl, fontName="Helvetica-Oblique", fontSize=6.0)),
                Paragraph("<font color='#059669'><i>Conforme (Compensado)</i></font>", ParagraphStyle("TDEV", parent=style_tr, fontName="Helvetica-Oblique", fontSize=6.0)),
            ])
        if tiene_auditoria_vouchers:
            color_v_hex = "#059669" if abs(dif_vouch) < 30000 else ("#D97706" if dif_vouch > 0 else "#DC2626")
            estado_v = "CONFORME" if abs(dif_vouch) < 30000 else ("SOBRANTE" if dif_vouch > 0 else "FALTANTE")
            ren_rows.extend([
                [Paragraph("Dif. Comprobantes No Efectivo (Vouchers):", style_tl), Paragraph(f"<font color='{color_v_hex}'><b>{sign_v}{_fmt_gs(dif_vouch)} ({estado_v})</b></font>", style_tr_num)],
                [Paragraph("<b>DIF. GLOBAL TURNO (Efectivo + Vouchers):</b>", style_th), Paragraph(f"<font color='{color_g_hex}'><b>{sign_g}{_fmt_gs(dif_global)} ({estado_global})</b></font>", style_tr)],
            ])
        t_ren = Table(ren_rows, colWidths=[61 * mm, 33 * mm])
        ren_style = [
            ("SPAN", (0, 0), (1, 0)),
            ("BACKGROUND", (0, 0), (1, 0), HexColor("#F1F5F9")),
            ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
            ("LINEBELOW", (0, 0), (-1, 0), 1.0, HexColor("#94A3B8")),
            ("LINEABOVE", (0, 4), (-1, 4), 0.75, HexColor("#94A3B8")),
            ("BACKGROUND", (0, 4), (-1, -1), HexColor("#F8FAFC")),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
        ]
        if tiene_auditoria_vouchers:
            ren_style.append(("LINEABOVE", (0, -1), (-1, -1), 0.5, HexColor("#CBD5E1")))
        t_ren.setStyle(TableStyle(ren_style))

        t_master = Table([[t_esp, t_ren]], colWidths=[92 * mm, 94 * mm])
        t_master.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ]))
        elements.append(t_master)
        elements.append(Spacer(1, 4))

        # Certificación de Fondo de Apertura en Gaveta (Custodia Permanente)
        f_cert_p = _fmt_gs(f_pyg)
        f_cert_b = f"R$ {_fmt_val(f_brl, is_divisa=True)}"
        f_cert_u = f"US$ {_fmt_val(f_usd, is_divisa=True)}"
        style_cert = ParagraphStyle("CertBox", parent=styles["Normal"], fontSize=7, leading=9.5, textColor=HexColor("#1E293B"))
        cert_content = [
            [
                Paragraph(
                    "<b>🛡️ CERTIFICACIÓN DE FONDO DE APERTURA EN GAVETA (CUSTODIA PERMANENTE)</b><br/>"
                    f"<b>Fondo Certificado:</b> {f_cert_p} &nbsp;|&nbsp; {f_cert_b} &nbsp;|&nbsp; {f_cert_u}<br/>"
                    "<font color='#475569'><i>Verificado físicamente por Supervisora en gaveta. Este fondo NO ingresa a Tesorería; permanece bajo custodia permanente de la cajera para el inicio de la siguiente sesión.</i></font>",
                    style_cert,
                )
            ]
        ]
        t_cert = Table(cert_content, colWidths=[186 * mm])
        t_cert.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F1F5F9")),
            ("BOX", (0, 0), (-1, -1), 0.75, HexColor("#94A3B8")),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ]))
        elements.append(t_cert)
        elements.append(Spacer(1, 5))

        # 1.C Cotejo y Auditoría de Comprobantes No Efectivo (si fue auditada en Tesorería)
        # (va, tiene_auditoria_vouchers, dif_vouch, dif_global y demás ya calculados arriba)

        if tiene_auditoria_vouchers:
            c_conf = va.get("count_conformes", 0)
            c_falt = va.get("count_faltantes", 0)
            c_disc = va.get("count_discrepantes", 0)
            sign_v = "+" if dif_vouch > 0 else ""
            color_v = "#059669" if dif_vouch == 0 else "#DC2626"
            estado_v = va.get("estado_dictamen", "CONFORME")

            vouch_content = [
                [
                    Paragraph(
                        "<b>📋 AUDITORÍA Y COTEJO DE COMPROBANTES NO EFECTIVO (TESORERÍA)</b><br/>"
                        f"<b>Sistema:</b> {_fmt_gs(va.get('total_vouchers_sistema_gs', 0))} &nbsp;|&nbsp; "
                        f"<b>Físico en Sobre:</b> {_fmt_gs(va.get('total_vouchers_fisico_gs', 0))} &nbsp;|&nbsp; "
                        f"<b>Conformes:</b> {c_conf} &nbsp;|&nbsp; <b>Faltantes:</b> {c_falt} &nbsp;|&nbsp; <b>Con Discrepancia:</b> {c_disc}<br/>"
                        f"<b>Diferencia Comprobantes:</b> <font color='{color_v}'><b>{sign_v}{_fmt_gs(dif_vouch)} ({estado_v})</b></font> &nbsp;|&nbsp; "
                        f"<b>DIFERENCIA GLOBAL TURNO (Efectivo + Comprobantes):</b> <font color='{color_g}'><b>{sign_g}{_fmt_gs(dif_global)} ({estado_global})</b></font>",
                        style_cert,
                    )
                ]
            ]
            t_vouch_box = Table(vouch_content, colWidths=[186 * mm])
            t_vouch_box.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F8FAFC")),
                ("BOX", (0, 0), (-1, -1), 0.75, HexColor("#0284C7") if dif_vouch == 0 else HexColor("#DC2626")),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]))
            elements.append(t_vouch_box)
            elements.append(Spacer(1, 5))

        # Banner de Conciliación Consolidada
        final_box_estado = estado_global if (tiene_auditoria_vouchers or cruce_medios_global) else ("CONFORME" if abs(dif_consolidada) < 30000 else estado_cuadre)
        bg_color = HexColor("#ECFDF5") if ("CONFORME" in final_box_estado or final_box_estado == "CUADRADO") else (HexColor("#FEF3C7") if "SOBRANTE" in final_box_estado else HexColor("#FEE2E2"))
        txt_color = HexColor("#065F46") if ("CONFORME" in final_box_estado or final_box_estado == "CUADRADO") else (HexColor("#92400E") if "SOBRANTE" in final_box_estado else HexColor("#991B1B"))
        txt_color_hex = "#065F46" if ("CONFORME" in final_box_estado or final_box_estado == "CUADRADO") else ("#92400E" if "SOBRANTE" in final_box_estado else "#991B1B")

        style_box_cell = ParagraphStyle("BoxCell", parent=styles["Normal"], alignment=TA_CENTER, leading=10)
        
        if tiene_auditoria_vouchers and dif_vouch != 0:
            dif_label_p = f"<font size=5 color='{txt_color_hex}'><b>DIF. GLOBAL TURNO</b></font><br/><font size=8.5 color='{txt_color_hex}'><b>{sign_g}{_fmt_gs(dif_global)}</b></font><br/><font size=5 color='#475569'>Ef: {signo_cons}{_fmt_gs(dif_consolidada)} | Vouch: {sign_v}{_fmt_gs(dif_vouch)}</font>"
        else:
            dif_label_p = f"<font size=5.5 color='{txt_color_hex}'><b>DIFERENCIA EFECTIVO</b></font><br/><font size=8.5 color='{txt_color_hex}'><b>{signo_cons}{_fmt_gs(dif_consolidada)}</b></font>"

        resumen_box = [
            [
                Paragraph(f"<font size=5.5 color='{txt_color_hex}'><b>TOTAL FACTURADO</b></font><br/><font size=8.5 color='{txt_color_hex}'><b>{_fmt_gs(tot_facturado)}</b></font>", style_box_cell),
                Paragraph(f"<font size=5.5 color='{txt_color_hex}'><b>TOTAL ESPERADO A RENDIR</b></font><br/><font size=8.5 color='{txt_color_hex}'><b>{_fmt_gs(esp_total)}</b></font>", style_box_cell),
                Paragraph(f"<font size=5.5 color='{txt_color_hex}'><b>TOTAL RENDIDO A TESORERÍA</b></font><br/><font size=8.5 color='{txt_color_hex}'><b>{_fmt_gs(c_total)}</b></font>", style_box_cell),
                Paragraph(dif_label_p, style_box_cell),
                Paragraph(f"<font size=5.5 color='{txt_color_hex}'><b>DICTAMEN DE ARQUEO</b></font><br/><font size=8.5 color='{txt_color_hex}'><b>{final_box_estado}</b></font>", style_box_cell),
            ]
        ]
        t_box = Table(resumen_box, colWidths=[37.2 * mm, 37.2 * mm, 37.2 * mm, 37.2 * mm, 37.2 * mm])
        t_box.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), bg_color),
            ("BOX", (0, 0), (-1, -1), 1.0, txt_color),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        elements.append(t_box)
        elements.append(Spacer(1, 8))
    else:
        monto_apertura = s.get("monto_apertura") or 0
        monto_cierre_esperado = s.get("monto_cierre_esperado") or 0
        monto_cierre = s.get("monto_cierre") or 0
        diferencia = s.get("diferencia") or 0
        diferencia_usd = s.get("diferencia_usd") or 0
        diferencia_brl = s.get("diferencia_brl") or 0
        contado_usd = s.get("monto_efectivo_usd") or 0
        contado_brl = s.get("monto_efectivo_brl") or 0

        arqueo_header = ["Moneda", "Ventas Efectivo", "(-) Retiros / Drops", "(=) Esperado a Rendir", "Contado Rendido", "Diferencia", "Auditoría"]
        arqueo_rows = [arqueo_header]

        dif_pyg_str = f"{'+' if diferencia >= 0 else ''}{_fmt_gs(diferencia)}"
        auditoria_pyg = "REVISIÓN" if s.get("requiere_revision") else "EXACTO" if diferencia == 0 else "DESCUADRE"
        ventas_pyg_est = s.get("efectivo_cobrado_pyg") or monto_cierre_esperado
        arqueo_rows.append([
            "PYG (Gs.)",
            _fmt_gs(ventas_pyg_est),
            "0 Gs.",
            _fmt_gs(monto_cierre_esperado),
            _fmt_gs(monto_cierre),
            dif_pyg_str,
            auditoria_pyg,
        ])

        monto_apertura_usd = s.get("monto_apertura_usd") or 0
        monto_apertura_brl = s.get("monto_apertura_brl") or 0
        monto_cierre_esperado_usd = s.get("monto_cierre_esperado_usd") or 0
        monto_cierre_esperado_brl = s.get("monto_cierre_esperado_brl") or 0

        if contado_usd > 0 or s.get("efectivo_usd_esperado") or diferencia_usd != 0:
            dif_usd_str = f"{'+' if diferencia_usd >= 0 else ''}{diferencia_usd:.2f}"
            arqueo_rows.append([
                "USD (US$)",
                f"{s.get('efectivo_usd_esperado', 0):.2f}",
                "0.00",
                f"{monto_cierre_esperado_usd:.2f}",
                f"{contado_usd:.2f}",
                dif_usd_str,
                "EXACTO" if diferencia_usd == 0 else "DESCUADRE",
            ])

        if contado_brl > 0 or s.get("efectivo_brl_esperado") or diferencia_brl != 0:
            dif_brl_str = f"{'+' if diferencia_brl >= 0 else ''}{diferencia_brl:.2f}"
            arqueo_rows.append([
                "BRL (R$)",
                f"{s.get('efectivo_brl_esperado', 0):.2f}",
                "0.00",
                f"{monto_cierre_esperado_brl:.2f}",
                f"{contado_brl:.2f}",
                dif_brl_str,
                "EXACTO" if diferencia_brl == 0 else "DESCUADRE",
            ])

        t_arq = Table(arqueo_rows, colWidths=[26 * mm, 28 * mm, 28 * mm, 28 * mm, 26 * mm, 26 * mm, 24 * mm])
        style_arq = [
            ("BACKGROUND", (0, 0), (-1, 0), HexColor("#F1F5F9")),
            ("TEXTCOLOR", (0, 0), (-1, 0), HexColor("#0F172A")),
            ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
            ("FONTSIZE", (0, 0), (-1, -1), 7.5),
            ("ALIGN", (1, 0), (5, -1), "RIGHT"),
            ("ALIGN", (6, 0), (6, -1), "CENTER"),
            ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
            ("LINEBELOW", (0, 0), (-1, 0), 1.0, HexColor("#94A3B8")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, HexColor("#F8FAFC")]),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
        ]
        if s.get("requiere_revision") or diferencia != 0:
            style_arq.append(("TEXTCOLOR", (5, 1), (6, 1), RED))
        t_arq.setStyle(TableStyle(style_arq))
        elements.append(t_arq)
        elements.append(Spacer(1, 10))

    # 3. DESGLOSE DE VENTAS POR MEDIO DE PAGO
    elements.append(Paragraph("<b>2. DESGLOSE DE VENTAS POR MEDIOS DE PAGO DEL TURNO (100% EN GUARANÍES)</b>", styles["Normal"]))
    elements.append(Spacer(1, 4))

    if recon and recon.get("medios_pago_detallados"):
        tot_cobrado = float(recon.get("total_cobrado_gs") or 0)
        pay_data = [["Medio de Pago / Canal", "Moneda", "Detalle Moneda Original", "Total Recaudado (₲)", "% Participación"]]
        for m in recon["medios_pago_detallados"]:
            m_gs = float(m.get("monto_gs") or 0)
            pct = (m_gs / tot_cobrado * 100) if tot_cobrado > 0 else 0
            mon_txt = "BRL" if "BRL" in m.get("clave", "") else ("USD" if "USD" in m.get("clave", "") else "PYG")
            cant = m.get("cantidad", 0)
            cant_str = f" ({cant})" if cant > 0 else ""
            canal_label = f"{m.get('label', '—')}{cant_str}"
            pay_data.append([
                Paragraph(canal_label, styles["Small"]),
                mon_txt,
                m.get("monto_formateado", "—"),
                _fmt_gs(m_gs),
                f"{pct:.1f}%",
            ])
        pay_data.append([
            "TOTAL FACTURADO EN TICKETS (PYG)",
            "PYG",
            f"{recon.get('total_ventas_count', 0)} tickets emitidos",
            _fmt_gs(tot_cobrado),
            "100.0%",
        ])
        t_pay = Table(pay_data, colWidths=[58 * mm, 18 * mm, 45 * mm, 38 * mm, 27 * mm])
    else:
        pyg_payments = payments_breakdown.get("pyg", [])
        otras_payments = payments_breakdown.get("otras_monedas", [])

        pay_data = [["Medio de Pago", "Moneda", "Cant. Operaciones", "Total Recaudado", "% Participación"]]
        total_recaudado_pyg = sum(p.get("monto", 0) for p in pyg_payments)
        total_ops = sum(p.get("cantidad", 0) for p in pyg_payments)

        for p in pyg_payments:
            pay_data.append([
                p.get("forma_pago", "—"),
                "PYG",
                str(p.get("cantidad", 0)),
                _fmt_gs(p.get("monto", 0)),
                f"{p.get('porcentaje', 0):.1f}%",
            ])

        for p in otras_payments:
            pay_data.append([
                p.get("forma_pago", "—"),
                p.get("moneda", "—"),
                str(p.get("cantidad", 0)),
                f"{p.get('monto', 0):.2f}",
                "—",
            ])

        # Fila de Totales
        pay_data.append([
            "TOTAL VENTAS TURNO (PYG)",
            "PYG",
            str(total_ops),
            _fmt_gs(total_recaudado_pyg),
            "100.0%",
        ])
        t_pay = Table(pay_data, colWidths=[60 * mm, 20 * mm, 30 * mm, 46 * mm, 30 * mm])

    t_pay.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), HexColor("#F1F5F9")),
        ("TEXTCOLOR", (0, 0), (-1, 0), HexColor("#0F172A")),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("ALIGN", (2, 0), (4, -1), "RIGHT"),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("LINEBELOW", (0, 0), (-1, 0), 1.0, HexColor("#94A3B8")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, HexColor("#F8FAFC")]),
        ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#F1F5F9")),
        ("LINEABOVE", (0, -1), (-1, -1), 1.0, HexColor("#0F172A")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
    ]))
    elements.append(t_pay)
    elements.append(Spacer(1, 10))

    # Adelantos de efectivo contra tarjeta ("Cobrá tu salario"): no son ventas, pero bajan el efectivo esperado
    if recon and recon.get("adelantos_detalle"):
        elements.append(Paragraph("<b>2B. ADELANTOS DE EFECTIVO CONTRA TARJETA (COBRÁ TU SALARIO)</b>", styles["Normal"]))
        elements.append(Spacer(1, 4))
        adv_data = [["Tipo de adelanto", "Cant.", "Efectivo entregado (₲)", "Comisión al cliente (₲)", "Comisión al comercio (₲)"]]
        for d in recon["adelantos_detalle"]:
            adv_data.append([d.get("label", "—"), str(d.get("cantidad", 0)), _fmt_gs(d.get("monto_gs", 0)),
                             _fmt_gs(d.get("cargo_cliente_gs", 0)), _fmt_gs(d.get("comision_gs", 0))])
        adv_data.append(["TOTAL", str(recon.get("adelantos_cantidad", 0)), _fmt_gs(recon.get("adelantos_gs", 0)),
                         _fmt_gs(recon.get("adelantos_cargo_cliente_gs", 0)), _fmt_gs(recon.get("adelantos_comision_gs", 0))])
        t_adv = Table(adv_data, colWidths=[55 * mm, 15 * mm, 40 * mm, 40 * mm, 36 * mm])
        t_adv.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), HexColor("#F1F5F9")),
            ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
            ("FONTSIZE", (0, 0), (-1, -1), 7.5),
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
            ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
            ("BACKGROUND", (0, -1), (-1, -1), HexColor("#F1F5F9")),
            ("LINEABOVE", (0, -1), (-1, -1), 1.0, HexColor("#0F172A")),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
        ]))
        elements.append(t_adv)
        elements.append(Spacer(1, 10))

    # 4. HISTORIAL DE RETIROS PARCIALES (CASH DROPS)
    elements.append(Paragraph("<b>3. REGISTRO DE RETIROS PARCIALES (CASH DROPS / SANGRÍAS)</b>", styles["Normal"]))
    elements.append(Spacer(1, 4))

    if not cash_drops:
        elements.append(Paragraph("No se registraron retiros parciales de efectivo durante este turno.", styles["Small"]))
    else:
        cd_data = [["Hora Solicitud", "Solicitado Por", "Monto Retirado", "Confirmado Por", "Estado Bóveda"]]
        for cd in cash_drops:
            dt_str = cd.get("created_at")
            if hasattr(dt_str, "strftime"):
                dt_loc = _to_asuncion_tz(dt_str)
                dt_fmt = dt_loc.strftime("%H:%M:%S") if dt_loc else "—"
            else:
                dt_fmt = str(dt_str)[11:19] if dt_str else "—"
            
            m_str = _fmt_gs(cd.get("monto_confirmado_pyg") or cd.get("monto_pyg") or 0)
            if cd.get("monto_usd"):
                m_str += f" + US${cd['monto_usd']:.2f}"
            if cd.get("monto_brl"):
                m_str += f" + R${cd['monto_brl']:.2f}"

            cd_data.append([
                dt_fmt,
                cd.get("solicitado_por_nombre") or "Cajero",
                m_str,
                cd.get("confirmado_por_nombre") or "—",
                (cd.get("estado") or "pendiente").upper(),
            ])
        t_cd = Table(cd_data, colWidths=[26 * mm, 45 * mm, 45 * mm, 45 * mm, 25 * mm])
        t_cd.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), HexColor("#F1F5F9")),
            ("TEXTCOLOR", (0, 0), (-1, 0), HexColor("#0F172A")),
            ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
            ("FONTSIZE", (0, 0), (-1, -1), 7.5),
            ("ALIGN", (2, 0), (2, -1), "RIGHT"),
            ("ALIGN", (4, 0), (4, -1), "CENTER"),
            ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
            ("LINEBELOW", (0, 0), (-1, 0), 1.0, HexColor("#94A3B8")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, HexColor("#F8FAFC")]),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
        ]))
        elements.append(t_cd)

    # 4. RECLASIFICACIONES Y AJUSTES FORMALES DE TESORERÍA (si hubiere)
    ajustes_lista = recon.get("ajustes_comprobantes") or []
    if tot_ajustes > 0 or ajustes_lista:
        elements.append(Paragraph("<b>4. RECLASIFICACIONES Y AJUSTES FORMALES DE TESORERÍA</b>", styles["Normal"]))
        elements.append(Spacer(1, 3))
        adj_headers = ["Destino Comprobante", "Origen Anterior", "Nro. Comprobante / Detalle", "Monto Reclasificado"]
        adj_rows = [adj_headers]
        for a in ajustes_lista:
            dest = a.get("destino_canal_label") or a.get("destino_canal_key") or "Comprobante"
            orig = a.get("origen_forma_pago") or "Efectivo"
            nro = a.get("nro_comprobante") or "—"
            mot = a.get("motivo") or "Reclasificación formal"
            m_a = float(a.get("monto_gs") or 0)
            adj_rows.append([
                Paragraph(f"<b>{dest}</b>", styles["Small"]),
                Paragraph(orig, styles["Small"]),
                Paragraph(f"Comp: {nro} · {mot}", styles["Small"]),
                Paragraph(f"<b>Gs. {_fmt_val(m_a)}</b>", ParagraphStyle("ADJR", parent=styles["Small"], alignment=TA_RIGHT)),
            ])
        t_adj = Table(adj_rows, colWidths=[55 * mm, 35 * mm, 60 * mm, 36 * mm])
        t_adj.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), HexColor("#F1F5F9")),
            ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#0284C7")),
            ("LINEBELOW", (0, 0), (-1, 0), 1.0, HexColor("#0284C7")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, HexColor("#F0F9FF")]),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("ALIGN", (3, 0), (3, -1), "RIGHT"),
        ]))
        elements.append(t_adj)
        elements.append(Spacer(1, 8))

    # 5. OBSERVACIONES Y DOBLE FIRMA DE CUSTODIA
    if s.get("observaciones"):
        obs_raw = s["observaciones"]
        import re
        raw_blocks = re.findall(r"\[.*?\](?:\: [^\[]*)?", obs_raw, flags=re.DOTALL)
        if not raw_blocks:
            raw_blocks = [l.strip() for l in obs_raw.split("\n") if l.strip()]

        unique_blocks = []
        for b in raw_blocks:
            b_clean = " ".join(b.split()).strip()
            if not b_clean:
                continue
            if tot_ajustes > 0 and "FALTANTE EN ENTREGA" in b_clean:
                b_clean = re.sub(
                    r"Dictamen Custodia:\s*FALTANTE EN ENTREGA [^\]\.]*",
                    f"Dictamen Custodia: CONFORME (Compensado por voucher en sobre reclasificado: +{tot_ajustes:,.0f} Gs.)",
                    b_clean
                )
            if b_clean not in unique_blocks:
                unique_blocks.append(b_clean)

        obs_clean = "<br/>".join(unique_blocks)
        elements.append(Paragraph(f"<b>Historial y Observaciones de Auditoría:</b><br/>{obs_clean}", styles["Small"]))
        elements.append(Spacer(1, 10))

    firmas_data = [
        ["_________________________________________", "_________________________________________"],
        ["FIRMA Y ACLARACIÓN DEL CAJERO/A", "FIRMA Y ACLARACIÓN DE LA SUPERVISORA"],
        [f"Cajero/a: {s.get('cajero_nombre') or '—'}", "Recepción y Verificación en Bóveda"],
        ["Fecha: ____/____/________   Hora: ____:____", "Fecha: ____/____/________   Hora: ____:____"],
    ]
    t_firmas = Table(firmas_data, colWidths=[93 * mm, 93 * mm])
    t_firmas.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("FONTNAME", (0, 1), (-1, 1), FONT_BOLD),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
    ]))
    elements.append(t_firmas)

    _build(doc, elements)
    return buffer.getvalue()


def generate_treasury_remittance_pdf(
    company: dict,
    remittance: dict,
    items: list[dict],
    generated_by: str = "",
) -> bytes:
    """Genera el remito oficial de entrega de valores de Supervisión a Tesorería."""
    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, f"Remito de Valores #{remittance.get('numero', '')}", company, generated_by)
    
    fecha_envio_str = ""
    if remittance.get("fecha_envio"):
        fe = remittance["fecha_envio"]
        fe_loc = _to_asuncion_tz(fe) if hasattr(fe, "strftime") else None
        fecha_envio_str = fe_loc.strftime("%d/%m/%Y %H:%M") if fe_loc else str(fe)[:16]

    elements = _company_header(
        company,
        styles,
        f"REMITO DE ENTREGA DE VALORES #{remittance.get('numero', '')}",
        f"Fecha y Hora de Envío: {fecha_envio_str} | Estado: {(remittance.get('estado') or '').upper()}",
        generated_by,
    )

    # 1. METADATOS DEL REMITO
    info_data = [
        [
            Paragraph(f"<b>Supervisora Responsable:</b> {remittance.get('supervisor_nombre') or '—'}", styles["Small"]),
            Paragraph(f"<b>Receptor Tesorería:</b> {remittance.get('tesorero_nombre') or 'Pendiente de Recepción'}", styles["Small"]),
        ],
        [
            Paragraph(f"<b>Total Sobres Rendidos:</b> {remittance.get('total_sobres') or len(items)} sobres", styles["Small"]),
            Paragraph(f"<b>Estado Actual:</b> {(remittance.get('estado') or 'en_transito').upper()}", styles["Small"]),
        ],
    ]
    t_info = Table(info_data, colWidths=[93 * mm, 93 * mm])
    t_info.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), GRAY_LIGHT),
        ("PADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(t_info)
    elements.append(Spacer(1, 8))

    # 2. TOTALES RESUMEN
    resumen_rows = [
        ("Total Sobres Declarados", str(len(items)), False),
        ("Total Efectivo Guaraníes (PYG)", _fmt_gs(remittance.get("total_pyg") or 0), True),
    ]
    if remittance.get("total_usd") and float(remittance["total_usd"]) > 0:
        resumen_rows.append(("Total Efectivo Dólares (USD)", f"US$ {float(remittance['total_usd']):.2f}", False))
    if remittance.get("total_brl") and float(remittance["total_brl"]) > 0:
        resumen_rows.append(("Total Efectivo Reales (BRL)", f"R$ {float(remittance['total_brl']):.2f}", False))
    
    elements.append(_totals_table(resumen_rows))
    elements.append(Spacer(1, 10))

    # 3. DETALLE SOBRE POR SOBRE (CAJAS RENDIDAS)
    elements.append(Paragraph("<b>DETALLE DE SOBRES Y CAJAS RENDIDAS</b>", styles["Normal"]))
    elements.append(Spacer(1, 4))

    table_data = [["Nº", "Caja", "Cajero/a Emisor/a", "Tipo Sobre", "Guaraníes (PYG)", "USD / BRL", "Revisión Tesorería"]]
    for i, it in enumerate(items, start=1):
        tipo_lbl = "SANGRÍA (DROP)" if it.get("tipo_sobre") == "sangria" else "CIERRE DE TURNO"
        m_pyg = _fmt_gs(it.get("monto_pyg") or 0)
        
        divisas = []
        if it.get("monto_usd") and float(it["monto_usd"]) > 0:
            divisas.append(f"US$ {float(it['monto_usd']):.2f}")
        if it.get("monto_brl") and float(it["monto_brl"]) > 0:
            divisas.append(f"R$ {float(it['monto_brl']):.2f}")
        divisas_str = " + ".join(divisas) if divisas else "—"

        verif_str = "[ CONFORME ]" if it.get("verificado_tesoreria") else "[ PENDIENTE ]"

        table_data.append([
            str(i),
            it.get("caja_nombre") or it.get("caja_codigo") or "Caja",
            it.get("cajero_nombre") or "—",
            tipo_lbl,
            m_pyg,
            divisas_str,
            verif_str,
        ])

    t_items = Table(table_data, colWidths=[8 * mm, 34 * mm, 42 * mm, 30 * mm, 28 * mm, 24 * mm, 20 * mm], repeatRows=1)
    t_items.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (4, 0), (5, -1), "RIGHT"),
        ("ALIGN", (6, 0), (6, -1), "CENTER"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, GRAY_LIGHT]),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
    ]))
    elements.append(t_items)
    elements.append(Spacer(1, 14))

    # 4. OBSERVACIONES
    if remittance.get("observaciones"):
        elements.append(Paragraph(f"<b>Observaciones:</b> {remittance['observaciones']}", styles["Small"]))
        elements.append(Spacer(1, 12))

    # 5. DOBLE FIRMA DE CUSTODIA Y RECEPCIÓN
    firmas_data = [
        ["_________________________________________", "_________________________________________"],
        ["ENTREGADO POR (SUPERVISIÓN)", "RECIBIDO Y CONSOLIDADO EN BÓVEDA"],
        [f"Supervisora: {remittance.get('supervisor_nombre') or '—'}", f"Tesorería: {remittance.get('tesorero_nombre') or '____________________'}"],
        ["Fecha: ____/____/________   Hora: ____:____", "Fecha: ____/____/________   Hora: ____:____"],
    ]
    t_firmas = Table(firmas_data, colWidths=[93 * mm, 93 * mm])
    t_firmas.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("FONTNAME", (0, 1), (-1, 1), FONT_BOLD),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
    ]))
    elements.append(t_firmas)

    _build(doc, elements)
    return buffer.getvalue()


# ── Reporte PDF: Ventas por Cajero ─────────────────────────────────────

def generate_ventas_por_cajero_pdf(
    company: dict,
    report_data: dict,
    fecha_desde: date | str,
    fecha_hasta: date | str,
    generated_by: str = "",
) -> bytes:
    """Genera el reporte institucional en PDF (A4 Portrait) de ventas agrupadas por cajero/usuario."""
    from decimal import Decimal
    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, "Reporte de Ventas por Cajero", company, generated_by)

    f_desde_str = fecha_desde.strftime("%d/%m/%Y") if isinstance(fecha_desde, (date, datetime)) else str(fecha_desde)
    f_hasta_str = fecha_hasta.strftime("%d/%m/%Y") if isinstance(fecha_hasta, (date, datetime)) else str(fecha_hasta)
    subtitulo = f"Período Auditado: Del {f_desde_str} al {f_hasta_str}"
    if report_data.get("cajero_filtro"):
        subtitulo += f" | Cajero Filtrado: {report_data['cajero_filtro']}"

    elements = _company_header(
        company, styles, "REPORTE CONSOLIDADO DE VENTAS POR CAJERO",
        subtitulo, generated_by,
    )

    totales = report_data.get("totales", {})
    cajeros = report_data.get("cajeros", [])

    # 1. KPI CARDS
    tot_ventas = Decimal(str(totales.get("total_ventas") or 0))
    tot_tickets = totales.get("total_tickets") or 0
    tix_prom = Decimal(str(totales.get("ticket_promedio_general") or 0))
    cajeros_activos = totales.get("total_cajeros_activos") or len(cajeros)

    kpi_style_val = ParagraphStyle("KVal", fontName=FONT_BOLD, fontSize=11, textColor=PRIMARY_COLOR, alignment=1)
    kpi_style_sub = ParagraphStyle("KSub", fontName="Helvetica", fontSize=7, textColor=GRAY_MEDIUM, alignment=1)

    kpi_data = [
        [
            [Paragraph("TOTAL VENTAS BRUTAS", kpi_style_sub), Paragraph(_fmt_gs(tot_ventas), kpi_style_val)],
            [Paragraph("CANTIDAD DE TICKETS", kpi_style_sub), Paragraph(f"{tot_tickets:,}".replace(",", "."), kpi_style_val)],
            [Paragraph("TICKET PROMEDIO", kpi_style_sub), Paragraph(_fmt_gs(tix_prom), kpi_style_val)],
            [Paragraph("CAJEROS ACTIVOS", kpi_style_sub), Paragraph(str(cajeros_activos), kpi_style_val)],
        ]
    ]
    t_kpi = Table(kpi_data, colWidths=[46.5 * mm, 46.5 * mm, 46.5 * mm, 46.5 * mm])
    t_kpi.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F1F5F9")),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("LINEAFTER", (0, 0), (-2, 0), 0.5, HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elements.append(t_kpi)
    elements.append(Spacer(1, 12))

    # 2. TABLA DE CAJEROS
    table_data = [[
        Paragraph("<font size=7.5 color='white'><b>#</b></font>", styles["Normal"]),
        Paragraph("<font size=7.5 color='white'><b>NOMBRE DEL CAJERO / USUARIO</b></font>", styles["Normal"]),
        Paragraph("<font size=7.5 color='white'><b>TURNOS</b></font>", ParagraphStyle("ThC", parent=styles["Normal"], alignment=1)),
        Paragraph("<font size=7.5 color='white'><b>TICKETS</b></font>", ParagraphStyle("ThR", parent=styles["Normal"], alignment=2)),
        Paragraph("<font size=7.5 color='white'><b>TICKET PROM. (₲)</b></font>", ParagraphStyle("ThR2", parent=styles["Normal"], alignment=2)),
        Paragraph("<font size=7.5 color='white'><b>TOTAL FACTURADO (₲)</b></font>", ParagraphStyle("ThR3", parent=styles["Normal"], alignment=2)),
        Paragraph("<font size=7.5 color='white'><b>% PART.</b></font>", ParagraphStyle("ThR4", parent=styles["Normal"], alignment=2)),
    ]]

    for i, c in enumerate(cajeros, start=1):
        c_monto = Decimal(str(c.get("total_ventas") or 0))
        pct = (c_monto / tot_ventas * 100) if tot_ventas > 0 else Decimal("0")
        table_data.append([
            str(i),
            c.get("cajero_nombre") or "Cajero",
            str(c.get("cantidad_turnos") or 1),
            f"{c.get('cantidad_tickets', 0):,}".replace(",", "."),
            _fmt_val(c.get("ticket_promedio")),
            _fmt_val(c_monto),
            f"{float(pct):.1f}%",
        ])

    # Fila de Totales
    table_data.append([
        "",
        "TOTALES GENERALES",
        "",
        f"{tot_tickets:,}".replace(",", "."),
        _fmt_val(tix_prom),
        _fmt_val(tot_ventas),
        "100.0%",
    ])

    t_cajeros = Table(table_data, colWidths=[8 * mm, 60 * mm, 16 * mm, 22 * mm, 30 * mm, 34 * mm, 16 * mm], repeatRows=1)
    t_cajeros.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (2, 0), (2, -1), "CENTER"),
        ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, GRAY_LIGHT]),
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#E2E8F0")),
        ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
        ("LINEABOVE", (0, -1), (-1, -1), 1, PRIMARY_COLOR),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(t_cajeros)
    elements.append(Spacer(1, 16))

    # 3. FIRMAS
    firmas = [
        ["_________________________________________", "_________________________________________"],
        ["RESPONSABLE DE AUDITORÍA / CAJAS", "GERENCIA DE ADMINISTRACIÓN Y FINANZAS"],
        ["Extra Supermercado Mayorista", "GRUPO SANTA TERESA E.A.S."],
    ]
    t_firmas = Table(firmas, colWidths=[93 * mm, 93 * mm])
    t_firmas.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("FONTNAME", (0, 1), (-1, 1), FONT_BOLD),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    elements.append(KeepTogether([t_firmas]))

    _build(doc, elements)
    return buffer.getvalue()


# ── Reporte PDF: Ventas por Medio de Pago ─────────────────────────────

def generate_ventas_por_medio_pago_pdf(
    company: dict,
    report_data: dict,
    fecha_desde: date | str,
    fecha_hasta: date | str,
    generated_by: str = "",
) -> bytes:
    """Genera el reporte institucional en PDF (A4 Portrait) de recaudación agrupada por medios de pago."""
    from decimal import Decimal
    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, "Reporte de Recaudación por Medios de Pago", company, generated_by)

    f_desde_str = fecha_desde.strftime("%d/%m/%Y") if isinstance(fecha_desde, (date, datetime)) else str(fecha_desde)
    f_hasta_str = fecha_hasta.strftime("%d/%m/%Y") if isinstance(fecha_hasta, (date, datetime)) else str(fecha_hasta)
    subtitulo = f"Período Auditado: Del {f_desde_str} al {f_hasta_str}"

    elements = _company_header(
        company, styles, "REPORTE DE RECAUDACIÓN POR MEDIOS DE PAGO",
        subtitulo, generated_by,
    )

    tot_recaudado = Decimal(str(report_data.get("total_recaudado_pyg") or 0))
    tot_ops = report_data.get("total_operaciones") or 0
    brl_monto = Decimal(str(report_data.get("efectivo_brl_recaudado") or 0))
    usd_monto = Decimal(str(report_data.get("efectivo_usd_recaudado") or 0))
    medios = report_data.get("medios_pago", [])

    kpi_style_val = ParagraphStyle("KValMP", fontName=FONT_BOLD, fontSize=11, textColor=PRIMARY_COLOR, alignment=1)
    kpi_style_sub = ParagraphStyle("KSubMP", fontName="Helvetica", fontSize=7, textColor=GRAY_MEDIUM, alignment=1)

    kpi_data = [
        [
            [Paragraph("TOTAL RECAUDADO (PYG)", kpi_style_sub), Paragraph(_fmt_gs(tot_recaudado), kpi_style_val)],
            [Paragraph("TOTAL OPERACIONES", kpi_style_sub), Paragraph(f"{tot_ops:,}".replace(",", "."), kpi_style_val)],
            [Paragraph("REALES EN GAVETA (R$)", kpi_style_sub), Paragraph(f"R$ {_fmt_val(brl_monto, is_divisa=True)}", kpi_style_val)],
            [Paragraph("DÓLARES EN GAVETA (US$)", kpi_style_sub), Paragraph(f"US$ {_fmt_val(usd_monto, is_divisa=True)}", kpi_style_val)],
        ]
    ]
    t_kpi = Table(kpi_data, colWidths=[46.5 * mm, 46.5 * mm, 46.5 * mm, 46.5 * mm])
    t_kpi.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F1F5F9")),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("LINEAFTER", (0, 0), (-2, 0), 0.5, HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elements.append(t_kpi)
    elements.append(Spacer(1, 12))

    table_data = [[
        Paragraph("<font size=7.5 color='white'><b>#</b></font>", styles["Normal"]),
        Paragraph("<font size=7.5 color='white'><b>CANAL / MEDIO DE COBRO</b></font>", styles["Normal"]),
        Paragraph("<font size=7.5 color='white'><b>MONEDA</b></font>", ParagraphStyle("ThCM", parent=styles["Normal"], alignment=1)),
        Paragraph("<font size=7.5 color='white'><b>TRANSACCIONES</b></font>", ParagraphStyle("ThRM", parent=styles["Normal"], alignment=2)),
        Paragraph("<font size=7.5 color='white'><b>MONTO TOTAL RECAUDADO</b></font>", ParagraphStyle("ThRM2", parent=styles["Normal"], alignment=2)),
        Paragraph("<font size=7.5 color='white'><b>% DEL TOTAL (PYG)</b></font>", ParagraphStyle("ThRM3", parent=styles["Normal"], alignment=2)),
    ]]

    for i, m in enumerate(medios, start=1):
        mon = m.get("moneda", "PYG")
        m_val = m.get("monto", 0)
        if mon == "BRL":
            m_str = f"R$ {_fmt_val(m_val, is_divisa=True)}"
            pct_str = "Divisa"
        elif mon == "USD":
            m_str = f"US$ {_fmt_val(m_val, is_divisa=True)}"
            pct_str = "Divisa"
        else:
            m_str = f"₲ {_fmt_val(m_val)}"
            pct_str = f"{m.get('porcentaje', 0):.1f}%"

        table_data.append([
            str(i),
            Paragraph(m.get("label", "Medio de Pago"), styles["Small"]),
            mon,
            f"{m.get('operaciones', 0):,}".replace(",", "."),
            m_str,
            pct_str,
        ])

    # Fila de Totales
    table_data.append([
        "",
        Paragraph("<b>TOTAL COBRADO EN GUARANÍES</b>", styles["Small"]),
        "PYG",
        f"{tot_ops:,}".replace(",", "."),
        f"₲ {_fmt_val(tot_recaudado)}",
        "100.0%",
    ])

    t_medios = Table(table_data, colWidths=[8 * mm, 68 * mm, 18 * mm, 28 * mm, 38 * mm, 26 * mm], repeatRows=1)
    t_medios.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (2, 0), (2, -1), "CENTER"),
        ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, GRAY_LIGHT]),
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#E2E8F0")),
        ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
        ("LINEABOVE", (0, -1), (-1, -1), 1, PRIMARY_COLOR),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(t_medios)
    elements.append(Spacer(1, 16))

    firmas = [
        ["_________________________________________", "_________________________________________"],
        ["RESPONSABLE DE TESORERÍA / BÓVEDA", "GERENCIA DE ADMINISTRACIÓN Y FINANZAS"],
        ["Extra Supermercado Mayorista", "GRUPO SANTA TERESA E.A.S."],
    ]
    t_firmas = Table(firmas, colWidths=[93 * mm, 93 * mm])
    t_firmas.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("FONTNAME", (0, 1), (-1, 1), FONT_BOLD),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    elements.append(KeepTogether([t_firmas]))

    _build(doc, elements)
    return buffer.getvalue()


def generate_punteo_vouchers_pdf(
    company: dict,
    session_data: dict,
    summary_by_method: dict,
    vouchers: list[dict],
    generated_by: str = "",
    punteo_audit: dict | None = None,
) -> bytes:
    """Planilla Oficial de Punteo de Arqueo y Control Cruzado de Comprobantes.
    Permite cotejo físico individual con casillas [ ] de verificación,
    desglose bimonetario inmutable y triple firma de responsabilidad."""
    if punteo_audit is None:
        punteo_audit = session_data.get("punteo_audit")

    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, "Planilla de Punteo de Arqueo", company, generated_by)
    s = session_data
    apertura_dt = s.get("fecha_apertura")
    cierre_dt = s.get("fecha_cierre")
    subtitulo = f"Caja: {s.get('register_nombre') or '—'}  |  Cajero/a: {s.get('cajero_nombre') or '—'}"

    elements = _company_header(
        company, styles, "Planilla Oficial de Punteo de Arqueo y Control de Vouchers",
        subtitulo,
        generated_by,
    )

    # 1. Metadatos de la sesión
    ap_local = _to_asuncion_tz(apertura_dt)
    ci_local = _to_asuncion_tz(cierre_dt)
    apertura_str = ap_local.strftime("%d/%m/%Y %H:%M:%S") if ap_local else "—"
    cierre_str = ci_local.strftime("%d/%m/%Y %H:%M:%S") if ci_local else "En curso"

    meta_data = [
        ["Cajero/a:", Paragraph(f"<b>{s.get('cajero_nombre') or '—'}</b>", styles["Normal"]), "Terminal / Caja:", Paragraph(f"<b>{s.get('register_nombre') or '—'}</b>", styles["Normal"])],
        ["Fecha Apertura:", apertura_str, "Fecha Cierre:", cierre_str],
        ["ID Sesión:", str(s.get("id", "—"))[:8].upper(), "Estado:", str(s.get("estado", "cerrada")).upper()],
    ]
    t_meta = Table(meta_data, colWidths=[28 * mm, 65 * mm, 28 * mm, 65 * mm])
    t_meta.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), FONT_BOLD),
        ("FONTNAME", (2, 0), (2, -1), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
    ]))
    elements.append(t_meta)
    elements.append(Spacer(1, 8))

    # 2. Resumen por instrumento
    elements.append(Paragraph("<b>1. RESUMEN DE COMPROBANTES ESPERADOS POR INSTRUMENTO</b>", styles["Normal"]))
    elements.append(Spacer(1, 3))

    res_headers = ["Instrumento de Pago", "Cant. Comprobantes", "Monto Esperado (Gs.)"]
    res_rows = [res_headers]
    total_cant = 0
    total_monto_no_ef = Decimal("0")

    for k, v in summary_by_method.items():
        cant = v.get("cantidad", 0)
        monto = Decimal(str(v.get("monto_gs", 0)))
        if cant > 0 or monto > 0:
            total_cant += cant
            total_monto_no_ef += monto
            res_rows.append([Paragraph(v.get("label", k), styles["Small"]), str(cant), _fmt_gs(monto)])

    res_rows.append([Paragraph("<b>TOTAL MEDIOS NO EFECTIVO</b>", styles["Small"]), str(total_cant), _fmt_gs(total_monto_no_ef)])

    t_res = Table(res_rows, colWidths=[96 * mm, 35 * mm, 55 * mm])
    t_res.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("ALIGN", (1, 0), (1, -1), "CENTER"),
        ("ALIGN", (2, 0), (2, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, GRAY_LIGHT]),
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#E2E8F0")),
        ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
        ("LINEABOVE", (0, -1), (-1, -1), 1, PRIMARY_COLOR),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    elements.append(t_res)
    elements.append(Spacer(1, 8))

    # 3. Lista detallada voucher por voucher para punteo físico
    elements.append(Paragraph("<b>2. LISTA DETALLADA DE TRANSACCIONES / VOUCHERS PARA PUNTEO FÍSICO Y PERTINENCIA</b>", styles["Normal"]))
    elements.append(Paragraph("<font color='#64748B' size=6.5>Coteje cada comprobante físico contra el reporte: verifique número de ticket, código de autorización del POS y monto exacto.</font>", styles["Small"]))
    elements.append(Spacer(1, 4))

    style_v_cell = ParagraphStyle("VCell", parent=styles["Normal"], fontSize=6, leading=7.5)
    style_v_center = ParagraphStyle("VCellC", parent=style_v_cell, alignment=TA_CENTER)
    style_v_right = ParagraphStyle("VCellR", parent=style_v_cell, alignment=TA_RIGHT)

    v_headers = ["[  ]", "Hora", "Ticket / Factura", "Medio / Tarjeta", "Boleta / Aut. / NSU", "Moneda", "Monto Orig.", "Monto Gs.", "Dictamen"]
    v_rows = [v_headers]

    has_audit = (punteo_audit and punteo_audit.get("auditado")) or any(v.get("audit_estado") in ("conforme", "faltante", "discrepante") for v in vouchers)
    tot_sistema_gs_calc = Decimal("0")
    tot_fisico_gs_calc = Decimal("0")

    for v in vouchers:
        dt = v.get("fecha")
        local_dt = _to_asuncion_tz(dt) if dt else None
        hora_str = local_dt.strftime("%H:%M:%S") if local_dt else "—"
        
        tarjeta_info = str(v.get("medio_pago") or v.get("forma_pago") or "—")
        if v.get("tarjeta_marca") and v.get("tarjeta_marca") != "—":
            tarjeta_info += f" ({v['tarjeta_marca']})"

        aut_parts = []
        if v.get("nro_boleta") and v.get("nro_boleta") != "—":
            aut_parts.append(f"Bol: {v['nro_boleta']}")
        if v.get("codigo_autorizacion") and v.get("codigo_autorizacion") != "—":
            aut_parts.append(f"Aut: {v['codigo_autorizacion']}")
        if v.get("nsu") and v.get("nsu") != "—":
            aut_parts.append(f"NSU: {v['nsu']}")
        aut_info = "<br/>".join(aut_parts) if aut_parts else "—"

        m_sis = Decimal(str(v.get("monto_gs") or v.get("monto", 0)))
        tot_sistema_gs_calc += m_sis
        st = v.get("audit_estado")

        if st == "faltante":
            m_fis = Decimal("0")
            dif_v = -m_sis
            tot_fisico_gs_calc += m_fis
            chk_cell = Paragraph("<font color='#DC2626'><b>✕</b></font>", style_v_center)
            monto_cell = Paragraph(f"<font color='#64748B'>Sis: {_fmt_gs(m_sis)}</font><br/><font color='#DC2626'><b>Fís: ₲ 0</b></font>", style_v_right)
            dictamen_cell = Paragraph(f"<font size=5.5 color='#DC2626'><b>✕ FALTANTE<br/>(-₲ {_fmt_val(m_sis)})</b></font>", style_v_center)
        elif st == "discrepante":
            m_fis = Decimal(str(v.get("monto_fisico") if v.get("monto_fisico") is not None else m_sis))
            dif_v = m_fis - m_sis
            tot_fisico_gs_calc += m_fis
            chk_cell = Paragraph("<font color='#D97706'><b>≠</b></font>", style_v_center)
            monto_cell = Paragraph(f"<font color='#64748B'>Sis: {_fmt_gs(m_sis)}</font><br/><font color='#D97706'><b>Fís: {_fmt_gs(m_fis)}</b></font>", style_v_right)
            sign_d = "+" if dif_v > 0 else ""
            color_d = "#D97706" if dif_v > 0 else "#DC2626"
            dictamen_cell = Paragraph(f"<font size=5 color='{color_d}'><b>≠ DISCREPANCIA<br/>Dif: {sign_d}₲ {_fmt_val(abs(dif_v))}</b></font>", style_v_center)
        elif st == "conforme" or (has_audit and st is None):
            tot_fisico_gs_calc += m_sis
            chk_cell = Paragraph("<font color='#059669'><b>✓</b></font>", style_v_center)
            monto_cell = Paragraph(f"<b>{_fmt_gs(m_sis)}</b>", style_v_right)
            dictamen_cell = Paragraph("<font size=5.5 color='#059669'><b>✓ CONFORME</b></font>", style_v_center)
        else:
            tot_fisico_gs_calc += m_sis
            chk_cell = "[   ]"
            monto_cell = Paragraph(_fmt_gs(m_sis), style_v_right)
            dictamen_cell = Paragraph("<font size=5 color='#334155'><b>CONF [ ]<br/>FALT [ ]</b></font>", style_v_center)

        v_rows.append([
            chk_cell,
            hora_str,
            Paragraph(str(v.get("numero_ticket") or v.get("numero_venta") or "—"), style_v_center),
            Paragraph(tarjeta_info, style_v_cell),
            Paragraph(aut_info, style_v_center),
            str(v.get("moneda") or "PYG"),
            _fmt_val(v.get("monto_original", v.get("monto", 0)), is_divisa=v.get("moneda") != "PYG"),
            monto_cell,
            dictamen_cell,
        ])

    if len(vouchers) == 0:
        v_rows.append(["—", "—", "Sin comprobantes registrados", "—", "—", "—", "—", "—", "—"])

    # Anchos milimétricos exactos: 8+14+24+34+36+12+18+20+20 = 186mm
    t_v = Table(v_rows, colWidths=[8 * mm, 14 * mm, 24 * mm, 34 * mm, 36 * mm, 12 * mm, 18 * mm, 20 * mm, 20 * mm], repeatRows=1)
    t_v.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), HexColor("#334155")),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 6.5),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (1, 0), (1, -1), "CENTER"),
        ("ALIGN", (5, 0), (5, -1), "CENTER"),
        ("ALIGN", (6, 0), (7, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, GRAY_LIGHT]),
        ("GRID", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elements.append(t_v)
    elements.append(Spacer(1, 10))

    # 4. Cuadro de Arqueo y Control de Diferencias de Comprobantes
    tot_vouchers_count = len(vouchers)
    if has_audit:
        tot_v_sis = punteo_audit.get("total_sistema_gs", float(tot_sistema_gs_calc)) if punteo_audit else float(tot_sistema_gs_calc)
        tot_v_fis = punteo_audit.get("total_fisico_gs", float(tot_fisico_gs_calc)) if punteo_audit else float(tot_fisico_gs_calc)
        dif_v = punteo_audit.get("diferencia_vouchers_gs", tot_v_fis - tot_v_sis) if punteo_audit else (tot_v_fis - tot_v_sis)
        estado_d = punteo_audit.get("estado_dictamen", "CONFORME" if dif_v == 0 else "OBSERVADO") if punteo_audit else ("CONFORME" if dif_v == 0 else "OBSERVADO")
        color_d = "#059669" if estado_d == "CONFORME" else "#DC2626"
        sign_d = "+" if dif_v > 0 else ""

        resumen_control = [
            ["CONTROL DE COMPROBANTES FÍSICOS", "TOTAL EN SISTEMA", "TOTAL RENDIDO EN SOBRE", "DIFERENCIA (FALTANTE / SOBRANTE)"],
            [
                Paragraph(f"<b>Vouchers Auditados ({tot_vouchers_count} operaciones)</b>", styles["Normal"]),
                _fmt_gs(tot_v_sis),
                Paragraph(f"<b>{_fmt_gs(tot_v_fis)}</b>", styles["Normal"]),
                Paragraph(f"<font color='{color_d}'><b>{sign_d}{_fmt_gs(dif_v)} ({estado_d})</b></font>", styles["Normal"]),
            ]
        ]
    else:
        tot_vouchers_gs = sum(v.get("monto_gs", v.get("monto", 0)) for v in vouchers)
        resumen_control = [
            ["CONTROL DE COMPROBANTES FÍSICOS", "TOTAL EN SISTEMA", "TOTAL RENDIDO EN SOBRE", "DIFERENCIA (FALTANTE / SOBRANTE)"],
            [
                f"Vouchers y Comprobantes Auditados ({tot_vouchers_count} operaciones)",
                _fmt_gs(tot_vouchers_gs),
                "Gs. ________________________",
                "Gs. ________________________ [  ] CONFORME   [  ] DESCUADRE",
            ]
        ]
    t_ctrl = Table(resumen_control, colWidths=[60 * mm, 34 * mm, 44 * mm, 48 * mm])
    t_ctrl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), HexColor("#F1F5F9")),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#94A3B8")),
        ("GRID", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    elements.append(KeepTogether([
        Paragraph("<b>3. DICTAMEN DE ARQUEO Y CONTROL DE DIFERENCIAS</b>", styles["Normal"]),
        Spacer(1, 3),
        t_ctrl,
        Spacer(1, 10),
    ]))

    # 5. Firmas institucionales
    firmas = [
        ["_________________________________________", "_________________________________________", "_________________________________________"],
        ["FIRMA CAJERO/A", "FIRMA SUPERVISOR DE CAJA", "FIRMA AUDITORÍA / TESORERÍA"],
        [s.get("cajero_nombre") or "Cajero/a", "Supervisor de Turno", "GRUPO SANTA TERESA E.A.S."],
    ]
    t_firmas = Table(firmas, colWidths=[62 * mm, 62 * mm, 62 * mm])
    t_firmas.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("FONTNAME", (0, 1), (-1, 1), FONT_BOLD),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    elements.append(KeepTogether([t_firmas]))

    _build(doc, elements)
    return buffer.getvalue()


def generate_session_sales_pdf(
    company: dict,
    sales_detail: dict,
    generated_by: str = "",
) -> bytes:
    """Informe Detallado de Ventas de la Sesión en formato A4 Portrait.
    Incluye membrete fiscal institucional de Extra Supermercado, métricas
    clave, desglose consolidado por medios de pago y el listado comprobante
    por comprobante con hora paraguaya, cliente, RUC y montos."""
    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, "Informe Detallado de Ventas", company, generated_by)

    sess = sales_detail.get("session", {})
    tot = sales_detail.get("totales", {})
    desglose = sales_detail.get("desglose_medios", [])
    sales = sales_detail.get("sales", [])

    subtitulo = f"Caja: {sess.get('register_nombre') or 'Caja'}  |  Cajero/a: {sess.get('cajero_nombre') or '—'}"
    elements = _company_header(
        company, styles, "INFORME DETALLADO DE VENTAS DE CAJA",
        subtitulo,
        generated_by,
    )

    # 1. Metadatos de la sesión
    meta_data = [
        ["Caja / Terminal:", Paragraph(f"<b>{sess.get('register_nombre') or '—'}</b>", styles["Normal"]), "Cajero/a:", Paragraph(f"<b>{sess.get('cajero_nombre') or '—'}</b>", styles["Normal"])],
        ["Fecha Apertura:", sess.get("fecha_apertura_local") or "—", "Fecha Cierre:", sess.get("fecha_cierre_local") or "—"],
        ["Estado Sesión:", (sess.get("estado") or "cerrada").upper(), "ID Turno:", str(sess.get("id", "—"))[:8].upper()],
    ]
    t_meta = Table(meta_data, colWidths=[30 * mm, 63 * mm, 30 * mm, 63 * mm])
    t_meta.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), FONT_BOLD),
        ("FONTNAME", (2, 0), (2, -1), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
    ]))
    elements.append(t_meta)
    elements.append(Spacer(1, 8))

    # 2. Resumen Financiero (KPIs)
    elements.append(Paragraph("<b>1. RESUMEN FINANCIERO Y RENDIMIENTO DEL TURNO</b>", styles["Normal"]))
    elements.append(Spacer(1, 4))

    style_kpi_cell = ParagraphStyle(
        "KpiSalesCell",
        parent=styles["Normal"],
        alignment=TA_CENTER,
        leading=11,
    )
    kpis_table = [
        [
            Paragraph(f"<font size=5.8 color='#64748B'><b>TOTAL FACTURADO</b></font><br/><font size=9.5 color='#0F172A'><b>{_fmt_gs(tot.get('total_ventas_gs', 0))}</b></font>", style_kpi_cell),
            Paragraph(f"<font size=5.8 color='#64748B'><b>TICKETS EMITIDOS</b></font><br/><font size=9.5 color='#0F172A'><b>{tot.get('cantidad_ventas', 0)}</b></font>", style_kpi_cell),
            Paragraph(f"<font size=5.8 color='#64748B'><b>TICKET PROMEDIO</b></font><br/><font size=9.5 color='#0F172A'><b>{_fmt_gs(tot.get('ticket_promedio_gs', 0))}</b></font>", style_kpi_cell),
            Paragraph(f"<font size=5.8 color='#64748B'><b>VENTAS EFECTIVO</b></font><br/><font size=9.5 color='#059669'><b>{_fmt_gs(tot.get('ventas_efectivo_gs', 0))}</b></font>", style_kpi_cell),
            Paragraph(f"<font size=5.8 color='#64748B'><b>VENTAS NO EFECTIVO</b></font><br/><font size=9.5 color='#1E40AF'><b>{_fmt_gs(tot.get('ventas_no_efectivo_gs', 0))}</b></font>", style_kpi_cell),
        ]
    ]
    t_kpis = Table(kpis_table, colWidths=[37.2 * mm, 37.2 * mm, 37.2 * mm, 37.2 * mm, 37.2 * mm])
    t_kpis.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F8FAFC")),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elements.append(t_kpis)
    elements.append(Spacer(1, 8))

    # 3. Desglose Consolidado por Medios de Pago
    if desglose:
        elements.append(Paragraph("<b>2. DESGLOSE CONSOLIDADO POR MEDIOS DE PAGO (100% EN GUARANÍES)</b>", styles["Normal"]))
        elements.append(Spacer(1, 4))

        tot_v = float(tot.get("total_ventas_gs") or 1)
        medios_rows = [["Medio de Pago", "Detalle Moneda Original", "Total Recaudado (₲)", "% Facturación"]]
        for m in desglose:
            m_gs = float(m.get("monto_gs") or 0)
            pct = (m_gs / tot_v * 100) if tot_v > 0 else 0
            cant = m.get("cantidad")
            cant_str = f" ({cant})" if cant else ""
            label_text = f"{m.get('label', '—')}{cant_str}"
            medios_rows.append([
                Paragraph(label_text, styles["Small"]),
                m.get("monto_formateado", "—"),
                _fmt_gs(m_gs),
                f"{pct:.1f}%",
            ])
        medios_rows.append([
            Paragraph("<b>TOTAL FACTURADO EN TICKETS</b>", styles["Small"]),
            "—",
            _fmt_gs(tot.get("total_ventas_gs", 0)),
            "100.0%",
        ])
        t_med = Table(medios_rows, colWidths=[62 * mm, 48 * mm, 46 * mm, 30 * mm])
        t_med.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), HexColor("#F1F5F9")),
            ("TEXTCOLOR", (0, 0), (-1, 0), HexColor("#0F172A")),
            ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
            ("FONTSIZE", (0, 0), (-1, -1), 7.5),
            ("ALIGN", (2, 0), (3, -1), "RIGHT"),
            ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
            ("LINEBELOW", (0, 0), (-1, 0), 1.0, HexColor("#94A3B8")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, HexColor("#F8FAFC")]),
            ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
            ("BACKGROUND", (0, -1), (-1, -1), HexColor("#F1F5F9")),
            ("LINEABOVE", (0, -1), (-1, -1), 1.0, HexColor("#0F172A")),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
        ]))
        elements.append(t_med)
        elements.append(Spacer(1, 10))

    # 4. Listado Detallado de Ventas / Tickets
    elements.append(Paragraph(f"<b>3. COMPROBANTES Y TICKETS EMITIDOS ({len(sales)} OPERACIONES)</b>", styles["Normal"]))
    elements.append(Spacer(1, 4))

    sales_header = ["N° Comprobante", "Hora", "Cliente / Razón Social", "RUC / C.I.", "Forma de Pago", "Total (₲)"]
    sales_rows = [sales_header]

    for s_item in sales:
        sales_rows.append([
            s_item.get("numero_interno") or s_item.get("numero") or "—",
            s_item.get("hora_local") or "—",
            (s_item.get("cliente_nombre") or "Consumidor Final")[:28],
            s_item.get("cliente_ruc") or "X",
            (s_item.get("forma_pago_resumen") or "Efectivo")[:20],
            _fmt_gs(s_item.get("total", 0)),
        ])

    # Fila de Total
    sales_rows.append([
        "TOTAL GENERAL COMPROBANTES",
        "",
        "",
        "",
        f"{len(sales)} tickets",
        _fmt_gs(tot.get("total_ventas_gs", 0)),
    ])

    t_sales = Table(sales_rows, colWidths=[30 * mm, 16 * mm, 54 * mm, 24 * mm, 38 * mm, 24 * mm])
    t_sales.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), HexColor("#F1F5F9")),
        ("TEXTCOLOR", (0, 0), (-1, 0), HexColor("#0F172A")),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("ALIGN", (1, 0), (1, -1), "CENTER"),
        ("ALIGN", (5, 0), (5, -1), "RIGHT"),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("LINEBELOW", (0, 0), (-1, 0), 1.0, HexColor("#94A3B8")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, HexColor("#F8FAFC")]),
        ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#F1F5F9")),
        ("LINEABOVE", (0, -1), (-1, -1), 1.0, HexColor("#0F172A")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    elements.append(t_sales)
    elements.append(Spacer(1, 14))

    # 5. Firmas de Cierre
    firmas_data = [
        ["_________________________________________", "_________________________________________"],
        ["FIRMA DEL CAJERO/A", "SUPERVISIÓN / AUDITORÍA DE CAJA"],
        [f"Cajero/a: {sess.get('cajero_nombre') or '—'}", "Revisión y Control de Comprobantes"],
        ["Fecha: ____/____/________", "Fecha: ____/____/________"],
    ]
    t_firmas = Table(firmas_data, colWidths=[93 * mm, 93 * mm])
    t_firmas.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("FONTNAME", (0, 1), (-1, 1), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
    ]))
    elements.append(KeepTogether([t_firmas]))

    _build(doc, elements)
    return buffer.getvalue()


def generate_acta_verificacion_tesoreria_pdf(
    company: dict,
    session_data: dict,
    recon: dict,
    punteo_data: dict,
    auditor_nombre: str = "",
) -> bytes:
    """Acta Oficial de Verificación, Recepción y Conformidad de Tesorería.
    Emitida en 1 sola página cuando la Tesorera coteja los comprobantes, cuenta el efectivo
    físico y asume formalmente la custodia y responsabilidad patrimonial en Bóveda Central."""
    buffer = io.BytesIO()
    doc, styles = _base_doc(buffer, "Acta de Verificación y Recepción de Tesorería", company, auditor_nombre)
    s = session_data
    apertura_dt = s.get("fecha_apertura")
    cierre_dt = s.get("fecha_cierre")
    turno_id = str(s.get("id", ""))[:8].upper()
    caja_nombre = s.get("register_nombre") or "Caja"
    cajero_nombre = s.get("cajero_nombre") or "—"
    
    subtitulo = f"Caja: {caja_nombre}  |  Turno: {turno_id}  |  CONFORMIDAD Y ASUNCIÓN EN BÓVEDA"
    elements = _company_header(
        company, styles, "ACTA DE VERIFICACIÓN Y RECEPCIÓN DE TESORERÍA",
        subtitulo,
        auditor_nombre or "Tesorería Central",
    )

    ap_local = _to_asuncion_tz(apertura_dt)
    ci_local = _to_asuncion_tz(cierre_dt)
    apertura_str = ap_local.strftime("%d/%m/%Y %H:%M") if ap_local else "—"
    cierre_str = ci_local.strftime("%d/%m/%Y %H:%M") if ci_local else "—"
    
    handoff = punteo_data.get("handoff") or {}
    fecha_verif_str = handoff.get("fecha_confirmacion") or datetime.now(TZ_ASUNCION).strftime("%d/%m/%Y %H:%M")
    tesorera_nombre = handoff.get("recibido_por_nombre") or auditor_nombre or "Tesorería Bóveda Central"

    tot_facturado = recon.get("total_cobrado_gs", 0)
    cant_tickets = recon.get("total_ventas_count", 0)

    # Usar auditoría canónica de vouchers desde recon (misma fuente que pantalla y Acta Consolidada)
    va_prec = recon.get("vouchers_audit") or {}
    grupos_v = punteo_data.get("grupos_comprobantes") or []
    if va_prec.get("auditado"):
        tot_vouchers_esp_prec = float(va_prec.get("total_vouchers_sistema_gs") or 0)
        tot_vouchers_fisico_prec = float(va_prec.get("total_vouchers_fisico_gs") or 0)
        dif_tot_vouch_prec = float(va_prec.get("diferencia_vouchers_gs") or 0)
    else:
        tot_vouchers_fisico_prec = 0.0
        tot_vouchers_esp_prec = 0.0
        for g in grupos_v:
            v_list = g.get("vouchers") or []
            tot_g = float(sum(float(v.get("monto_gs") or 0) for v in v_list)) if v_list else float(g.get("total_esperado_gs") or g.get("monto_gs") or 0)
            tot_fis = float(sum(float(v.get("monto_fisico") if v.get("monto_fisico") is not None else (v.get("monto_gs") or 0)) for v in v_list)) if v_list else float(g.get("monto_fisico_gs") if g.get("monto_fisico_gs") is not None else tot_g)
            tot_vouchers_fisico_prec += tot_fis
            tot_vouchers_esp_prec += tot_g
        dif_tot_vouch_prec = tot_vouchers_fisico_prec - tot_vouchers_esp_prec

    # Pre-cálculo de efectivo para evaluación global
    t_no_ef_prec = recon.get("total_no_efectivo_gs", 0)
    v_ef_prec = recon.get("ventas_ef_total_gs", max(0, tot_facturado - t_no_ef_prec))
    dr_prec = recon.get("total_drops_gs", 0)
    esp_ef_prec = recon.get("esperado_total_gs", max(0, v_ef_prec - dr_prec))

    t_brl_prec = recon.get("tasa_brl", 1130)
    t_usd_prec = recon.get("tasa_usd", 5840.1)
    if handoff.get("monto_confirmado_pyg") is not None:
        c_pyg_p = float(handoff.get("monto_confirmado_pyg") or 0)
        c_brl_p = float(handoff.get("monto_confirmado_brl") or 0)
        c_usd_p = float(handoff.get("monto_confirmado_usd") or 0)
    else:
        c_pyg_p = float(recon.get("contado_pyg", 0))
        c_brl_p = float(recon.get("contado_brl", 0))
        c_usd_p = float(recon.get("contado_usd", 0))
    c_tot_ef_prec = round(c_pyg_p + (c_brl_p * t_brl_prec) + (c_usd_p * t_usd_prec))
    dif_ef_prec = c_tot_ef_prec - esp_ef_prec

    dif_neto_prec = dif_ef_prec + dif_tot_vouch_prec
    turno_cuadra_neto_prec = abs(dif_neto_prec) < 30000
    has_faltante_real_prec = dif_neto_prec <= -30000
    cruce_medios_prec = turno_cuadra_neto_prec and (abs(dif_ef_prec) > 5000 or abs(dif_tot_vouch_prec) > 0)

    if has_faltante_real_prec:
        estado_hdr_str = "<font color='#DC2626'><b>⚠ VERIFICADA CON FALTANTE</b></font>"
    elif cruce_medios_prec:
        estado_hdr_str = "<font color='#047857'><b>✓ VERIFICADA EN BÓVEDA (CUADRADA)</b></font>"
    else:
        estado_hdr_str = "<font color='#047857'><b>✓ VERIFICADA EN BÓVEDA</b></font>"

    # 1. METADATOS DE VERIFICACIÓN
    meta_data = [
        ["Cajero/a:", Paragraph(f"<b>{cajero_nombre}</b>", styles["Normal"]), "Caja / Terminal:", Paragraph(f"<b>{caja_nombre}</b>", styles["Normal"])],
        ["Turno / ID:", Paragraph(f"<b>{turno_id}</b>", styles["Normal"]), "Estado:", Paragraph(estado_hdr_str, styles["Normal"])],
        ["Apertura / Cierre:", f"{apertura_str} a {cierre_str}", "Fecha Verificación:", f"{fecha_verif_str} (PYT)"],
        ["Tesorera Actuante:", Paragraph(f"<b>{tesorera_nombre}</b>", styles["Normal"]), "Régimen:", Paragraph("<b>Extra Supermercado (PYG)</b>", styles["Normal"])],
    ]
    t_meta = Table(meta_data, colWidths=[28 * mm, 64 * mm, 30 * mm, 64 * mm])
    t_meta.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), FONT_BOLD),
        ("FONTNAME", (2, 0), (2, -1), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 7.8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5),
    ]))
    elements.append(t_meta)
    elements.append(Spacer(1, 5))

    # 2. DECLARACIÓN DE ASUNCIÓN DE CUSTODIA (BÓVEDA)
    if has_faltante_real_prec:
        clausula_texto = (
            f"<b>DECLARACIÓN DE RECEPCIÓN Y CUSTODIA EN BÓVEDA (CON FALTANTE OBSERVADO):</b> Por la presente, el Departamento de Tesorería de "
            f"<b>{company.get('nombre_fantasia', 'Extra Supermercado')}</b> certifica haber realizado el recuento físico "
            f"de los fondos y el cotejo de comprobantes. Tesorería asume formalmente la custodia patrimonial de los valores efectivamente ingresados, "
            f"<b>dejando constancia formal de un FALTANTE NETO de Gs. {_fmt_val(abs(dif_neto_prec))}</b> pendiente de descargo o retención administrativa."
        )
    else:
        clausula_texto = (
            f"<b>DECLARACIÓN DE RECEPCIÓN Y CUSTODIA EN BÓVEDA:</b> Por la presente, el Departamento de Tesorería de "
            f"<b>{company.get('nombre_fantasia', 'Extra Supermercado')}</b> certifica haber realizado el recuento físico "
            f"de los fondos rendidos y el cotejo del 100% de los comprobantes de pago no efectivo correspondientes a este turno. "
            f"Con la firma de este documento, Tesorería <b>asume formalmente la custodia y responsabilidad patrimonial</b> "
            f"de los valores detallados a continuación, deslindando al cajero/a de los fondos entregados conforme."
        )
    t_clausula = Table([[Paragraph(clausula_texto, ParagraphStyle("Clausula", parent=styles["Normal"], fontSize=6.8, leading=8.5, textColor=HexColor("#065F46")))]], colWidths=[186 * mm])
    t_clausula.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#ECFDF5")),
        ("BOX", (0, 0), (-1, -1), 0.75, HexColor("#A7F3D0")),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(t_clausula)
    elements.append(Spacer(1, 6))

    # 3. CONCILIACIÓN DE EFECTIVO RENDIDO Y ASUMIDO EN BÓVEDA
    elements.append(Paragraph("<b>1. CONCILIACIÓN Y RECEPCIÓN FÍSICA DE EFECTIVO EN BÓVEDA</b>", styles["Normal"]))
    elements.append(Spacer(1, 3))

    tot_no_ef = recon.get("total_no_efectivo_gs", 0)
    ventas_ef_total = recon.get("ventas_ef_total_gs", max(0, tot_facturado - tot_no_ef))
    drops_total = recon.get("total_drops_gs", 0)
    esp_total = recon.get("esperado_total_gs", max(0, ventas_ef_total - drops_total))

    # Priorizar montos físicamente contados y confirmados por Tesorería en Bóveda
    handoff = punteo_data.get("handoff") or {}
    tasa_brl = recon.get("tasa_brl", 1130)
    tasa_usd = recon.get("tasa_usd", 5840.1)

    tiene_confirmacion_tesoreria = handoff.get("monto_confirmado_pyg") is not None
    if tiene_confirmacion_tesoreria:
        c_pyg = float(handoff.get("monto_confirmado_pyg") or 0)
        c_brl = float(handoff.get("monto_confirmado_brl") or 0)
        c_usd = float(handoff.get("monto_confirmado_usd") or 0)
    else:
        c_pyg = float(recon.get("contado_pyg", 0))
        c_brl = float(recon.get("contado_brl", 0))
        c_usd = float(recon.get("contado_usd", 0))

    c_decl_pyg = float(handoff.get("monto_declarado_pyg") if handoff.get("monto_declarado_pyg") is not None else (recon.get("contado_pyg") or 0))
    c_decl_brl = float(handoff.get("monto_declarado_brl") if handoff.get("monto_declarado_brl") is not None else (recon.get("contado_brl") or 0))
    c_decl_usd = float(handoff.get("monto_declarado_usd") if handoff.get("monto_declarado_usd") is not None else (recon.get("contado_usd") or 0))

    c_brl_gs = round(c_brl * tasa_brl)
    c_usd_gs = round(c_usd * tasa_usd)
    c_total = round(c_pyg + c_brl_gs + c_usd_gs)

    adjustments = punteo_data.get("adjustments") or []
    tot_adj_efectivo_a_voucher = sum(
        float(a.get("monto_gs") or 0)
        for a in adjustments
        if (a.get("origen_forma_pago") or "EFECTIVO").upper() in ["EFECTIVO", "EFECTIVO_PYG"]
        and a.get("destino_canal_key") not in ["EFECTIVO", "EFECTIVO_PYG"]
    )

    c_decl_total = round(c_decl_pyg + (c_decl_brl * tasa_brl) + (c_decl_usd * tasa_usd))
    c_entrega_total_con_vouchers = c_total + tot_adj_efectivo_a_voucher
    dif_entrega_gs = c_entrega_total_con_vouchers - c_decl_total

    dif_efectivo = c_total - esp_total
    estado_cuadre_ef = "CUADRADO" if abs(dif_efectivo) < 5000 else ("SOBRANTE" if dif_efectivo > 0 else "FALTANTE")
    signo_ef = "+" if dif_efectivo >= 0 else ""
    dif_color_ef = "#059669" if abs(dif_efectivo) < 5000 else ("#D97706" if dif_efectivo > 0 else "#DC2626")
    etiqueta_ef_cruce = " (CRUCE CON VOUCHERS)" if cruce_medios_prec else f" ({estado_cuadre_ef})"
    color_ef_final = "#D97706" if cruce_medios_prec else dif_color_ef

    style_th = ParagraphStyle("TH_V", parent=styles["Normal"], fontName=FONT_BOLD, fontSize=7.2, leading=8.5, textColor=HexColor("#0F172A"))
    style_td_lbl = ParagraphStyle("TDL_V", parent=styles["Normal"], fontSize=6.8, leading=8.0, textColor=HexColor("#334155"))
    style_td_val = ParagraphStyle("TDV_V", parent=styles["Normal"], fontName=FONT_BOLD, fontSize=6.8, leading=8.0, alignment=TA_RIGHT, textColor=HexColor("#0F172A"))

    t_esp_data = [
        [Paragraph("<b>1.A CONCILIACIÓN EFECTIVO ESPERADO (₲)</b>", style_th), ""],
        [Paragraph(f"Total Ventas Facturadas ({cant_tickets} tickets):", style_td_lbl), Paragraph(f"Gs. {_fmt_val(tot_facturado)}", style_td_val)],
        [Paragraph("(-) Medios No Efectivo (Tarjetas, QR, PIX):", style_td_lbl), Paragraph(f"-Gs. {_fmt_val(tot_no_ef)}", ParagraphStyle("RedV", parent=style_td_val, textColor=HexColor("#DC2626")))],
        [Paragraph("(=) Efectivo Total por Ventas:", ParagraphStyle("B1_V", parent=style_td_lbl, fontName=FONT_BOLD)), Paragraph(f"Gs. {_fmt_val(ventas_ef_total)}", style_td_val)],
        [Paragraph("(-) Retiros / Cash Drops Confirmados:", style_td_lbl), Paragraph(f"-Gs. {_fmt_val(drops_total)}" if drops_total > 0 else "0 Gs.", style_td_val)],
        [Paragraph("<b>(=) TOTAL ESPERADO A RENDIR:</b>", ParagraphStyle("B2_V", parent=style_td_lbl, fontName=FONT_BOLD, textColor=HexColor("#0369A1"))),
         Paragraph(f"<font color='#0369A1'><b>Gs. {_fmt_val(esp_total)}</b></font>", style_td_val)],
    ]
    t_esp = Table(t_esp_data, colWidths=[60 * mm, 31 * mm])
    t_esp.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), HexColor("#F1F5F9")),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, HexColor("#E2E8F0")),
        ("TOPPADDING", (0, 0), (-1, -1), 1.8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.8),
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#E0F2FE")),
    ]))

    t_rec_data = [
        [Paragraph("<b>1.B EFECTIVO FÍSICO ASUMIDO EN BÓVEDA</b>", style_th), ""],
        [Paragraph("Efectivo Guaraníes (PYG):", style_td_lbl), Paragraph(f"Gs. {_fmt_val(c_pyg)}", style_td_val)],
        [Paragraph(f"Efectivo Reales (R$ {_fmt_val(c_brl, is_divisa=True)} x {_fmt_val(tasa_brl)}):", style_td_lbl), Paragraph(f"Gs. {_fmt_val(c_brl_gs)}", style_td_val)],
        [Paragraph(f"Efectivo Dólares (US$ {_fmt_val(c_usd, is_divisa=True)} x {_fmt_val(tasa_usd)}):", style_td_lbl), Paragraph(f"Gs. {_fmt_val(c_usd_gs)}", style_td_val)],
        [Paragraph("<b>TOTAL RECIBIDO EN BÓVEDA:</b>", ParagraphStyle("B3_V", parent=style_td_lbl, fontName=FONT_BOLD, textColor=HexColor("#047857"))),
         Paragraph(f"<font color='#047857'><b>Gs. {_fmt_val(c_total)}</b></font>", style_td_val)],
        [Paragraph("<b>DIFERENCIA EFECTIVO EN GAVETA:</b>", ParagraphStyle("B4_V", parent=style_td_lbl, fontName=FONT_BOLD, textColor=HexColor(color_ef_final))),
         Paragraph(f"<font color='{color_ef_final}'><b>{signo_ef}Gs. {_fmt_val(dif_efectivo)}{etiqueta_ef_cruce}</b></font>", style_td_val)],
    ]
    if tot_adj_efectivo_a_voucher > 0:
        t_rec_data.append([
            Paragraph("<i>(+) Vouchers en sobre reclasificados:</i>", ParagraphStyle("TDE_ADJ", parent=style_td_lbl, fontName="Helvetica-Oblique", fontSize=6.0, textColor=HexColor("#0284C7"))),
            Paragraph(f"<font color='#0284C7'><i>+Gs. {_fmt_val(tot_adj_efectivo_a_voucher)}</i></font>", ParagraphStyle("TDEV_ADJ", parent=style_td_val, fontName="Helvetica-Oblique", fontSize=6.0)),
        ])
    if abs(dif_entrega_gs) > 5000:
        signo_ent = "+" if dif_entrega_gs > 0 else ""
        col_ent = "#059669" if dif_entrega_gs > 0 else "#DC2626"
        t_rec_data.append([
            Paragraph("<i>Dif. Entrega vs Declarado Cajera:</i>", ParagraphStyle("TDE", parent=style_td_lbl, fontName="Helvetica-Oblique", fontSize=6.0)),
            Paragraph(f"<font color='{col_ent}'><i>{signo_ent}Gs. {_fmt_val(dif_entrega_gs)}</i></font>", ParagraphStyle("TDEV", parent=style_td_val, fontName="Helvetica-Oblique", fontSize=6.0)),
        ])
    elif tot_adj_efectivo_a_voucher > 0:
        t_rec_data.append([
            Paragraph("<i>Dif. Entrega vs Declarado Cajera:</i>", ParagraphStyle("TDE", parent=style_td_lbl, fontName="Helvetica-Oblique", fontSize=6.0)),
            Paragraph("<font color='#059669'><i>Conforme (Compensado)</i></font>", ParagraphStyle("TDEV", parent=style_td_val, fontName="Helvetica-Oblique", fontSize=6.0)),
        ])

    if cruce_medios_prec:
        signo_n_p = "+" if dif_neto_prec >= 0 else ""
        t_rec_data.append([
            Paragraph("<b>CONSOLIDADO TURNO (Efec. + Vouchers):</b>", ParagraphStyle("B5_V", parent=style_td_lbl, fontName=FONT_BOLD, textColor=HexColor("#047857"))),
            Paragraph(f"<font color='#047857'><b>{signo_n_p}Gs. {_fmt_val(dif_neto_prec)} (CUADRADO)</b></font>", style_td_val),
        ])
    t_rec = Table(t_rec_data, colWidths=[58 * mm, 33 * mm])
    t_rec.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), HexColor("#F1F5F9")),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, HexColor("#E2E8F0")),
        ("TOPPADDING", (0, 0), (-1, -1), 1.8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.8),
        ("BACKGROUND", (0, 4), (-1, 4), HexColor("#DCFCE7")),
        ("BACKGROUND", (0, 5), (-1, 5), HexColor("#FEF3C7" if cruce_medios_prec else ("#FEF2F2" if dif_efectivo < 0 else "#F0FDF4"))),
    ]))

    t_bloque_ef = Table([[t_esp, t_rec]], colWidths=[92 * mm, 92 * mm])
    t_bloque_ef.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    elements.append(t_bloque_ef)
    elements.append(Spacer(1, 4))

    # Recuadro Fondo Fijo en Gaveta
    f_pyg = recon.get("fondo_pyg", 0)
    f_brl = recon.get("fondo_brl", 0)
    f_usd = recon.get("fondo_usd", 0)
    txt_fondo = (
        f"<b>CUSTODIA PERMANENTE DE FONDO EN GAVETA:</b> Fondo Fijo Certificado: <b>Gs. {_fmt_val(f_pyg)}</b> | "
        f"<b>R$ {_fmt_val(f_brl, is_divisa=True)}</b> | <b>US$ {_fmt_val(f_usd, is_divisa=True)}</b>. "
        f"Verificado físicamente en gaveta por Supervisora. Este fondo <b>NO ingresó a Tesorería</b>; "
        f"permanece bajo custodia permanente de la cajera para la apertura del siguiente turno."
    )
    t_fondo = Table([[Paragraph(txt_fondo, ParagraphStyle("FondoV", parent=styles["Normal"], fontSize=6.5, leading=8.0, textColor=HexColor("#475569")))]], colWidths=[186 * mm])
    t_fondo.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F8FAFC")),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(t_fondo)
    elements.append(Spacer(1, 6))

    # 4. COTEJO FÍSICO DE COMPROBANTES NO EFECTIVO
    elements.append(Paragraph("<b>2. COTEJO FÍSICO DE COMPROBANTES DE PAGO NO EFECTIVO (VOUCHERS ARCHIVADOS EN TESORERÍA)</b>", styles["Normal"]))
    elements.append(Spacer(1, 3))

    grupos = punteo_data.get("grupos_comprobantes") or []
    t_vouch_rows = [
        [
            Paragraph("<b>Medio de Pago / Canal Operativo</b>", style_th),
            Paragraph("<b>Tipo Instrumento</b>", style_th),
            Paragraph("<b>Vouchers Cotejados</b>", ParagraphStyle("TH_C", parent=style_th, alignment=TA_CENTER)),
            Paragraph("<b>Total Comprobantes (₲)</b>", ParagraphStyle("TH_R", parent=style_th, alignment=TA_RIGHT)),
            Paragraph("<b>Dictamen Cotejo</b>", ParagraphStyle("TH_C2", parent=style_th, alignment=TA_CENTER)),
        ]
    ]

    total_cant_vouchers = 0
    total_monto_vouchers = 0
    total_monto_esperado_vouchers = 0

    for g in grupos:
        v_list = g.get("vouchers") or []
        cant = len(v_list) if v_list else int(g.get("cantidad_esperada") or g.get("cantidad") or 0)
        tot_g = float(sum(float(v.get("monto_gs") or 0) for v in v_list)) if v_list else float(g.get("total_esperado_gs") or g.get("monto_gs") or 0)
        tot_fis = float(sum(float(v.get("monto_fisico") if v.get("monto_fisico") is not None else (v.get("monto_gs") or 0)) for v in v_list)) if v_list else float(g.get("monto_fisico_gs") if g.get("monto_fisico_gs") is not None else tot_g)
        dif_g = float(tot_fis - tot_g)
        cant_falt = sum(1 for v in v_list if v.get("audit_estado") == "faltante") if v_list else g.get("cant_faltantes", 0)
        cant_disc = sum(1 for v in v_list if v.get("audit_estado") == "discrepante") if v_list else g.get("cant_discrepantes", 0)

        total_cant_vouchers += cant
        total_monto_vouchers += tot_fis
        total_monto_esperado_vouchers += tot_g

        canal_lbl = g.get("canal_label") or g.get("label") or "Comprobante"
        tipo_label = g.get("tipo_instrumento_label") or ("Tarjeta POS" if "TARJETA" in g.get("canal_key", "") or "BANCARD" in g.get("canal_key", "") else ("Billetera / QR" if "QR" in g.get("canal_key", "") else ("PIX Brasil" if "PIX" in g.get("canal_key", "") else "Crédito")))

        if dif_g != 0 or cant_falt > 0 or cant_disc > 0:
            sign = "+" if dif_g > 0 else ""
            dictamen_cell = Paragraph(f"<font color='#DC2626'><b>OBSERVADO ({sign}{_fmt_val(dif_g)})</b></font>", ParagraphStyle("TCD_OBS", parent=style_td_lbl, alignment=TA_CENTER))
            monto_cell = Paragraph(f"Gs. {_fmt_val(tot_fis)}<br/><font size=5 color='#64748B'>(Sis: {_fmt_val(tot_g)})</font>", style_td_val)
        else:
            dictamen_cell = Paragraph("<font color='#059669'><b>✓ CONFORME</b></font>", ParagraphStyle("TCD", parent=style_td_lbl, alignment=TA_CENTER))
            monto_cell = Paragraph(f"Gs. {_fmt_val(tot_fis)}", style_td_val)

        t_vouch_rows.append([
            Paragraph(f"<b>{canal_lbl}</b>", style_td_lbl),
            Paragraph(tipo_label, style_td_lbl),
            Paragraph(f"{cant} comprobantes", ParagraphStyle("TC", parent=style_td_lbl, alignment=TA_CENTER)),
            monto_cell,
            dictamen_cell,
        ])

    if adjustments:
        for a in adjustments:
            dest_lbl = a.get("destino_canal_label") or a.get("destino_canal_key") or "Comprobante"
            m_adj = float(a.get("monto_gs") or 0)
            orig_lbl = a.get("origen_forma_pago") or "Efectivo"
            motivo = a.get("motivo") or "Reclasificación en Tesorería"
            nro_c = a.get("nro_comprobante") or "—"
            t_vouch_rows.append([
                Paragraph(f"<b>{dest_lbl} (Reclasificado)</b><br/><font size=5 color='#64748B'>Orig: {orig_lbl} · Comp: {nro_c} · {motivo}</font>", style_td_lbl),
                Paragraph("Reclasificación", style_td_lbl),
                Paragraph("1 comprobante", ParagraphStyle("TC_ADJ", parent=style_td_lbl, alignment=TA_CENTER)),
                Paragraph(f"Gs. {_fmt_val(m_adj)}", style_td_val),
                Paragraph("<font color='#0284C7'><b>✓ RECLASIF.</b></font>", ParagraphStyle("TCD_ADJ", parent=style_td_lbl, alignment=TA_CENTER)),
            ])

    if not grupos and not adjustments:
        t_vouch_rows.append([
            Paragraph("No se registraron ventas no efectivo en esta sesión.", style_td_lbl),
            "", "", "", ""
        ])

    # Fila total consistente
    dif_tot_vouch = total_monto_vouchers - total_monto_esperado_vouchers
    dictamen_tot = "<font color='#059669'><b>✓ AUDITADO (CONFORME)</b></font>" if dif_tot_vouch == 0 else f"<font color='#DC2626'><b>OBSERVADO ({'+' if dif_tot_vouch > 0 else ''}{_fmt_val(dif_tot_vouch)})</b></font>"

    t_vouch_rows.append([
        Paragraph("<b>TOTAL COMPROBANTES RECEPCIONADOS Y ARCHIVADOS EN TESORERÍA</b>", ParagraphStyle("BTV", parent=style_td_lbl, fontName=FONT_BOLD)),
        "",
        Paragraph(f"<b>{total_cant_vouchers} vouchers</b>", ParagraphStyle("TCB", parent=style_td_lbl, fontName=FONT_BOLD, alignment=TA_CENTER)),
        Paragraph(f"<b>Gs. {_fmt_val(total_monto_vouchers)}</b>", ParagraphStyle("TVB", parent=style_td_val, fontName=FONT_BOLD, textColor=HexColor("#1E40AF"))),
        Paragraph(dictamen_tot, ParagraphStyle("TCD2", parent=style_td_lbl, fontName=FONT_BOLD, alignment=TA_CENTER)),
    ])

    t_vouchers = Table(t_vouch_rows, colWidths=[65 * mm, 30 * mm, 30 * mm, 35 * mm, 26 * mm])
    t_vouchers.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), HexColor("#F1F5F9")),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, HexColor("#E2E8F0")),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("BACKGROUND", (0, -1), (-1, -1), HexColor("#F8FAFC")),
        ("LINEABOVE", (0, -1), (-1, -1), 0.8, HexColor("#94A3B8")),
    ]))
    elements.append(t_vouchers)
    elements.append(Spacer(1, 6))

    # 5. DICTAMEN AUDITORÍA Y NOTAS DE TESORERÍA
    obs_dictamen = handoff.get("observaciones") or ""
    dif_neto_turno = dif_efectivo + dif_tot_vouch
    signo_neto = "+" if dif_neto_turno >= 0 else ""

    turno_cuadra_neto = abs(dif_neto_turno) < 30000
    has_faltante_neto_real = dif_neto_turno <= -30000
    has_sobrante_neto_real = dif_neto_turno >= 30000
    cruce_medios_compensado = turno_cuadra_neto and (abs(dif_efectivo) > 5000 or abs(dif_tot_vouch) > 0)

    if turno_cuadra_neto:
        if cruce_medios_compensado:
            estado_neto = "CONFORME (TURNO CUADRADO CON CRUCE DE MEDIOS)"
            color_neto = "#059669"
            nota_cruce = (
                f"<br/><font color='#D97706'><b>OBSERVACIÓN DE AUDITORÍA:</b></font> "
                f"El turno cuadra en su totalidad patrimonial ({signo_neto}Gs. {_fmt_val(dif_neto_turno)}). "
                f"La diferencia en gaveta ({signo_ef}Gs. {_fmt_val(dif_efectivo)}) queda compensada "
                f"por comprobantes en POS ({'+' if dif_tot_vouch > 0 else ''}Gs. {_fmt_val(dif_tot_vouch)}). "
                f"Sin perjuicio económico patrimonial."
            )
        else:
            estado_neto = "CONFORME (TURNO CUADRADO)"
            color_neto = "#059669"
            nota_cruce = ""
    elif has_faltante_neto_real:
        estado_neto = f"OBSERVADO (FALTANTE REAL EN TURNO: {signo_neto}Gs. {_fmt_val(dif_neto_turno)})"
        color_neto = "#DC2626"
        nota_cruce = (
            f"<br/><font color='#DC2626'><b>FALTANTE NO RESUELTO:</b></font> "
            f"El turno presenta un descuadre neto no compensado de Gs. {_fmt_val(abs(dif_neto_turno))}, "
            f"quedando pendiente de descargo administrativo por el cajero/a."
        )
    else:
        estado_neto = f"SOBRANTE EN TURNO ({signo_neto}Gs. {_fmt_val(dif_neto_turno)})"
        color_neto = "#0284C7"
        nota_cruce = ""

    txt_dictamen = (
        f"<b>DICTAMEN DE CONFORMIDAD Y AUDITORÍA DE TESORERÍA:</b> "
        f"Valores recepcionados conforme a planilla de recuento físico. "
        f"Efectivo asumido en Bóveda: <b>Gs. {_fmt_val(c_total)}</b> (Dif. Gaveta: {signo_ef}Gs. {_fmt_val(dif_efectivo)}). "
        f"Comprobantes archivados: <b>{total_cant_vouchers} vouchers (Gs. {_fmt_val(total_monto_vouchers)})</b> (Dif. Vouchers: {'+' if dif_tot_vouch > 0 else ''}Gs. {_fmt_val(dif_tot_vouch)}). "
        f"<br/><b>CONCILIACIÓN NETA DEL TURNO (Efectivo + Comprobantes):</b> "
        f"<font color='{color_neto}'><b>{signo_neto}Gs. {_fmt_val(dif_neto_turno)} — {estado_neto}</b></font>."
        f"{nota_cruce}"
    )
    if adjustments:
        tot_adj_all = sum(float(a.get("monto_gs") or 0) for a in adjustments)
        txt_dictamen += f"<br/><font color='#0284C7'><b>RECLASIFICACIONES EN TESORERÍA:</b></font> Se registraron {len(adjustments)} reclasificación(es) por Gs. {_fmt_val(tot_adj_all)} actuadas formalmente en Bóveda."
    if obs_dictamen:
        txt_dictamen += f"<br/><i>Observaciones de Tesorería: {obs_dictamen.strip()}</i>"

    t_dictamen = Table([[Paragraph(txt_dictamen, ParagraphStyle("DictV", parent=styles["Normal"], fontSize=6.5, leading=8.2, textColor=HexColor("#1E293B")))]], colWidths=[186 * mm])
    t_dictamen.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor("#F8FAFC")),
        ("BOX", (0, 0), (-1, -1), 0.5, HexColor("#94A3B8")),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(t_dictamen)
    elements.append(Spacer(1, 10))

    # 6. FIRMAS DE RESPONSABILIDAD
    firmas_data = [
        ["_________________________________________", "_________________________________________"],
        ["ENTREGA CONFORME (CAJERO/A)", "RECEPCIÓN Y ASUNCIÓN EN BÓVEDA (TESORERÍA)"],
        [f"Cajero/a: {cajero_nombre}", f"Tesorera / Custodio Bóveda: {tesorera_nombre}"],
        ["Entregué efectivo y comprobantes según detalle", "Recibí y asumí formalmente la custodia de los valores"],
        ["Fecha: ____/____/________   Hora: ____:____", f"Fecha Verificación: {fecha_verif_str}"],
    ]
    t_firmas = Table(firmas_data, colWidths=[93 * mm, 93 * mm])
    t_firmas.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("FONTNAME", (0, 1), (-1, 1), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 7.0),
        ("TEXTCOLOR", (0, 1), (-1, 1), HexColor("#0F172A")),
        ("TEXTCOLOR", (0, 3), (-1, 3), HexColor("#64748B")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2),
        ("TOPPADDING", (0, 0), (-1, -1), 1.2),
    ]))
    elements.append(KeepTogether([t_firmas]))

    _build(doc, elements)
    return buffer.getvalue()




