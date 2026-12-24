"""Excel export del Kardex (General y por Producto).
Sincronizado 1:1 con los filtros de pantalla, zona horaria America/Asuncion (Regla 5),
preservación de decimales en productos pesables y moneda sin prefijo 'Gs.' (Regla 10).
"""
from __future__ import annotations

import io
from datetime import date, datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from api.src.inventory.pdf_reports import TIPO_FILTER_NAMES, _human_tipo, _period_label

PY_TZ = ZoneInfo("America/Asuncion")

HEADER_FONT = Font(name="Inter", bold=True, size=10, color="FFFFFF")
HEADER_FILL = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
SUMMARY_FILL = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
TITLE_FONT = Font(name="Inter", bold=True, size=13, color="0F172A")
SUBTITLE_FONT = Font(name="Inter", size=10, color="475569")
DATA_FONT = Font(name="Inter", size=10)
BOLD_FONT = Font(name="Inter", bold=True, size=10)
THIN_BORDER = Border(bottom=Side(style="thin", color="E2E8F0"))
POSITIVE_FONT = Font(name="Inter", bold=True, size=10, color="059669")
NEGATIVE_FONT = Font(name="Inter", bold=True, size=10, color="DC2626")


def _fmt_dt_py(val) -> str:
    if val is None:
        return "—"
    if isinstance(val, datetime):
        dt = val if val.tzinfo is not None else val.replace(tzinfo=timezone.utc)
        return dt.astimezone(PY_TZ).strftime("%d/%m/%Y %H:%M")
    return str(val)


def export_kardex_excel(
    movements: list[dict],
    fecha_desde: Optional[date],
    fecha_hasta: Optional[date],
    summary: Optional[dict] = None,
    warehouse_nombre: Optional[str] = None,
    tipo: Optional[str] = None,
    search: Optional[str] = None,
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Kardex"

    summary = summary or {}
    modo = summary.get("modo") or "general"
    productos_detalle: list[dict] = summary.get("productos_detalle") or []

    ncols = 11
    if modo == "producto" and len(productos_detalle) == 1:
        p = productos_detalle[0]
        title = f"Kardex de Producto: [{p['sku']}] {p['nombre']} ({p['unidad_medida']})"
    elif modo == "multi_producto" and productos_detalle:
        title = f"Kardex por Productos Seleccionados ({len(productos_detalle)} SKUs)"
    else:
        title = "Libro Kardex General & Trazabilidad de Inventario"

    filtros = [_period_label(fecha_desde, fecha_hasta)]
    filtros.append(f"Depósito: {warehouse_nombre or 'Todos (Consolidado)'}")
    if tipo:
        filtros.append(f"Tipo: {TIPO_FILTER_NAMES.get(tipo.upper(), _human_tipo(tipo))}")
    if search and search.strip():
        filtros.append(f"Filtro: \"{search.strip()}\"")

    ws.cell(row=1, column=1, value=title).font = TITLE_FONT
    ws.cell(row=2, column=1, value="  ·  ".join(filtros)).font = SUBTITLE_FONT
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncols)

    total_movs = int(summary.get("total_movimientos") if summary else len(movements))
    total_entradas = float(
        summary.get("total_entradas")
        if summary
        else sum(float(m.get("cantidad") or 0) for m in movements if float(m.get("cantidad") or 0) > 0)
    )
    total_salidas = float(
        summary.get("total_salidas")
        if summary
        else sum(float(m.get("cantidad") or 0) for m in movements if float(m.get("cantidad") or 0) < 0)
    )
    neto_periodo = total_entradas + total_salidas

    # Bloque de totales ejecutivos del período
    cur_row = 4
    if modo in ("producto", "multi_producto") and productos_detalle:
        kpi_pairs = [
            ("Movimientos Período", total_movs),
            ("Saldo Inicial", float(summary.get("saldo_inicial") or 0)),
            ("Entradas (+)", total_entradas),
            ("Salidas (-)", total_salidas),
            ("Neto Período", neto_periodo),
            ("Saldo Final", float(summary.get("saldo_final") or 0)),
            ("Stock Actual", float(summary.get("stock_actual") or 0)),
        ]
    else:
        kpi_pairs = [
            ("Movimientos Período", total_movs),
            ("Productos Distintos", int(summary.get("productos_con_movimiento") or len({m.get("product_id") for m in movements}))),
            ("Entradas (+)", total_entradas),
            ("Salidas (-)", total_salidas),
            ("Neto Período", neto_periodo),
        ]

    for idx, (label, val) in enumerate(kpi_pairs, start=1):
        c_lbl = ws.cell(row=cur_row, column=idx, value=label)
        c_lbl.font = BOLD_FONT
        c_lbl.fill = SUMMARY_FILL
        c_val = ws.cell(row=cur_row + 1, column=idx, value=val)
        c_val.font = BOLD_FONT
        c_val.fill = SUMMARY_FILL
        if isinstance(val, float):
            c_val.number_format = "#,##0.###"
        else:
            c_val.number_format = "#,##0"

    start_row = cur_row + 3
    headers = [
        "Fecha & Hora (PYT)",
        "Tipo Movimiento",
        "SKU",
        "Producto",
        "UM",
        "Depósito",
        "Entrada (+)",
        "Salida (-)",
        "Saldo Acumulado",
        "Costo Unit.",
        "Usuario / Motivo",
    ]
    for col_idx, header in enumerate(headers, 1):
        cell = ws.cell(row=start_row, column=col_idx, value=header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = THIN_BORDER

    for row_idx, m in enumerate(movements, start_row + 1):
        cantidad = round(float(m.get("cantidad") or 0), 3)
        saldo_val = m.get("saldo_acumulado")
        user_str = m.get("user_nombre") or ""
        motivo_str = m.get("motivo") or "Movimiento operativo"
        user_motivo = f"{user_str} · {motivo_str}" if user_str else motivo_str

        vals = [
            _fmt_dt_py(m.get("created_at")),
            _human_tipo(m.get("tipo")),
            m.get("product_sku") or "",
            m.get("product_nombre") or "Producto",
            m.get("product_unidad") or "UN",
            m.get("warehouse_nombre") or "Depósito Central",
            cantidad if cantidad > 0 else None,
            cantidad if cantidad < 0 else None,
            round(float(saldo_val), 3) if saldo_val is not None else "—",
            int(round(float(m.get("costo_unitario") or 0))),
            user_motivo,
        ]
        for col_idx, val in enumerate(vals, 1):
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            cell.border = THIN_BORDER
            if col_idx == 7 and val is not None:
                cell.font = POSITIVE_FONT
                cell.number_format = "+#,##0.###"
            elif col_idx == 8 and val is not None:
                cell.font = NEGATIVE_FONT
                cell.number_format = "#,##0.###"
            elif col_idx == 9:
                cell.font = BOLD_FONT if isinstance(val, (int, float)) else DATA_FONT
                if isinstance(val, (int, float)):
                    cell.number_format = "#,##0.###"
                else:
                    cell.alignment = Alignment(horizontal="right")
            elif col_idx == 10:
                cell.font = DATA_FONT
                cell.number_format = "#,##0"
            else:
                cell.font = DATA_FONT

    widths: dict[int, int] = {}
    for row in ws.iter_rows(min_row=cur_row):
        for cell in row:
            if cell.value is None:
                continue
            widths[cell.column] = max(widths.get(cell.column, 0), len(str(cell.value)))
    for idx, w in widths.items():
        ws.column_dimensions[get_column_letter(idx)].width = min(max(w + 4, 12), 46)

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
