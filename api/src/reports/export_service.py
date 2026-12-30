"""Export service — generates Excel (XLSX) files for reports"""

import io
import csv
import zipfile
import re
from datetime import date
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side, numbers


HEADER_FONT = Font(name="Inter", bold=True, size=11, color="FFFFFF")
HEADER_FILL = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")
TITLE_FONT = Font(name="Inter", bold=True, size=14, color="1E40AF")
SUBTITLE_FONT = Font(name="Inter", size=10, color="6B7280")
DATA_FONT = Font(name="Inter", size=10)
BOLD_FONT = Font(name="Inter", bold=True, size=10)
CURRENCY_FMT = '#,##0'
DATE_FMT = "DD/MM/YYYY"
THIN_BORDER = Border(
    bottom=Side(style="thin", color="E5E7EB"),
)


def _style_header(ws, cols):
    for col_idx in range(1, cols + 1):
        cell = ws.cell(row=3, column=col_idx)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = THIN_BORDER


def _write_title(ws, titulo, fecha_desde, fecha_hasta):
    ws.cell(row=1, column=1, value=titulo).font = TITLE_FONT
    ws.cell(row=2, column=1).font = SUBTITLE_FONT
    periodo = f"Período: {fecha_desde or 'Inicio'} — {fecha_hasta or 'Actual'}" if fecha_desde or fecha_hasta else "Todos los períodos"
    ws.cell(row=2, column=1, value=periodo)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=10)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=10)


def _write_data(ws, headers, rows, start_row=3):
    for col_idx, header in enumerate(headers, 1):
        ws.cell(row=start_row, column=col_idx, value=header)
    _style_header(ws, len(headers))
    for row_idx, row_data in enumerate(rows, start_row + 1):
        for col_idx, val in enumerate(row_data, 1):
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            cell.font = DATA_FONT
            cell.border = THIN_BORDER
            if isinstance(val, (int, float)) and col_idx > 2:
                cell.number_format = CURRENCY_FMT


def _auto_width(ws):
    from openpyxl.utils import get_column_letter
    widths = {}
    for row in ws.iter_rows():
        for cell in row:
            if cell.value is None:
                continue
            idx = getattr(cell, "column", None)
            if not idx:  # celdas combinadas sin índice → saltar
                continue
            widths[idx] = max(widths.get(idx, 0), len(str(cell.value)))
    for idx, w in widths.items():
        ws.column_dimensions[get_column_letter(idx)].width = min(w + 4, 35)


def export_sales_summary(data: dict, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen Ventas"

    _write_title(ws, "Resumen de Ventas", fecha_desde, fecha_hasta)

    headers = ["Indicador", "Valor"]
    rows = [
        ("Total de ventas", data.get("total_ventas", 0)),
        ("Monto total", data.get("monto_total", 0)),
        ("Monto IVA 10%", data.get("monto_iva_10", 0)),
        ("Monto IVA 5%", data.get("monto_iva_5", 0)),
        ("Monto exento", data.get("monto_exento", 0)),
        ("Ticket promedio", data.get("ticket_promedio", 0)),
        ("Total items vendidos", data.get("total_items", 0)),
    ]
    _write_data(ws, headers, rows)

    for r in range(4, 4 + len(rows)):
        ws.cell(row=r, column=1).font = BOLD_FONT
        ws.cell(row=r, column=2).number_format = CURRENCY_FMT

    _auto_width(ws)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_sales_by_period(data: list, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Ventas por Período"

    _write_title(ws, "Ventas por Período", fecha_desde, fecha_hasta)

    headers = ["Período", "Cantidad", "Monto Total", "IVA 10%", "Items"]
    rows = [(r["periodo"], r["cantidad"], r["monto"], r["iva_10"], r["items"]) for r in data]
    _write_data(ws, headers, rows)

    ws.cell(row=4, column=1).font = BOLD_FONT

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_sales_by_category(data: list, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Ventas por Categoría"

    _write_title(ws, "Ventas por Categoría", fecha_desde, fecha_hasta)

    headers = ["Categoría", "Cantidad", "Monto Total", "% Participación"]
    rows = [(r["categoria"], r["cantidad"], r["monto"], f"{r['porcentaje']}%") for r in data]
    _write_data(ws, headers, rows)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_sales_by_product(data: list, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Top Productos"

    _write_title(ws, "Top Productos Vendidos", fecha_desde, fecha_hasta)

    headers = ["Producto", "SKU", "Cantidad", "Monto Total", "Costo", "Margen %"]
    rows = [(r["producto"], r["sku"], r["cantidad"], r["monto"], r["costo"], f"{r['margen']}%") for r in data]
    _write_data(ws, headers, rows)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_sales_by_client(data: list, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Ventas por Cliente"

    _write_title(ws, "Ventas por Cliente", fecha_desde, fecha_hasta)

    headers = ["Cliente", "RUC", "Cant. Compras", "Monto Total", "Última Compra"]
    rows = [(r["cliente"], r["ruc"], r["cantidad_compras"], r["monto_total"], r["ultima_compra"]) for r in data]
    _write_data(ws, headers, rows)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_inventory_summary(summary: dict, detail: list, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> bytes:
    wb = Workbook()

    ws1 = wb.active
    ws1.title = "Resumen"

    _write_title(ws1, "Resumen de Inventario", fecha_desde, fecha_hasta)

    headers = ["Indicador", "Valor"]
    rows = [
        ("Total productos", summary.get("total_productos", 0)),
        ("Total unidades", summary.get("total_unidades", 0)),
        ("Valor total", summary.get("valor_total", 0)),
        ("Bajo stock", summary.get("bajo_stock", 0)),
        ("Sin stock", summary.get("sin_stock", 0)),
    ]
    _write_data(ws1, headers, rows)

    for r in range(4, 4 + len(rows)):
        ws1.cell(row=r, column=1).font = BOLD_FONT
        ws1.cell(row=r, column=2).number_format = CURRENCY_FMT

    ws2 = wb.create_sheet("Detalle")
    _write_title(ws2, "Detalle de Inventario", fecha_desde, fecha_hasta)

    detail_headers = ["Producto", "SKU", "Categoría", "Depósito", "Cantidad", "Reservada", "Disponible", "Costo Unit.", "Valor Total"]
    detail_rows = [
        (d["producto"], d["sku"], d["categoria"], d["warehouse"], d["cantidad"], d["reservada"], d["disponible"], d["costo_unitario"], d["valor_total"])
        for d in detail
    ]
    _write_data(ws2, detail_headers, detail_rows)

    _auto_width(ws1)
    _auto_width(ws2)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_inventory_rotation(data: list) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Rotación"

    _write_title(ws, "Rotación de Inventario", None, None)

    headers = ["Producto", "SKU", "Ventas 30d", "Stock Actual", "Días Inventario", "Clasificación"]
    rows = [(r["producto"], r["sku"], r["ventas_30d"], r["stock_actual"], r["dias_inventario"], r["clasificacion"]) for r in data]
    _write_data(ws, headers, rows)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_fiscal_book(data: list, tipo_libro: str, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = f"Libro {tipo_libro.title()}"

    titulo = f"Libro de {tipo_libro.title()}"
    _write_title(ws, titulo, fecha_desde, fecha_hasta)

    headers = ["Fecha", "Nro Comprobante", "RUC Emisor", "RUC Receptor", "Razón Social", "Cond. IVA", "Base 5%", "Base 10%", "Exento", "IVA 5%", "IVA 10%", "Total"]
    rows = [
        (r["fecha"], r["nro_comprobante"], r["ruc_emisor"], r["ruc_receptor"], r["razon_social"], r["condicion_iva"],
         r["monto_5"], r["monto_10"], r["monto_exento"], r["iva_5"], r["iva_10"], r["total"])
        for r in data
    ]
    _write_data(ws, headers, rows)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_financial_summary(data: dict, by_day: list, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> bytes:
    wb = Workbook()

    ws1 = wb.active
    ws1.title = "Resumen"

    _write_title(ws1, "Resumen Financiero", fecha_desde, fecha_hasta)

    headers = ["Indicador", "Valor"]
    rows = [
        ("Ingresos", data.get("ingresos", 0)),
        ("Egresos", data.get("egresos", 0)),
        ("Saldo", data.get("saldo", 0)),
        ("Cuentas por cobrar", data.get("cuentas_por_cobrar", 0)),
        ("Cuentas por pagar", data.get("cuentas_por_pagar", 0)),
        ("Flujo de caja", data.get("flujo_caja", 0)),
    ]
    _write_data(ws1, headers, rows)

    for r in range(4, 4 + len(rows)):
        ws1.cell(row=r, column=1).font = BOLD_FONT
        ws1.cell(row=r, column=2).number_format = CURRENCY_FMT

    ws2 = wb.create_sheet("Diario")
    _write_title(ws2, "Movimiento Diario", fecha_desde, fecha_hasta)

    day_headers = ["Fecha", "Ingresos", "Egresos", "Saldo"]
    day_rows = [(r["fecha"], r["ingresos"], r["egresos"], r["saldo"]) for r in by_day]
    _write_data(ws2, day_headers, day_rows)

    _auto_width(ws1)
    _auto_width(ws2)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_fifo_costing(data: list) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "FIFO"

    _write_title(ws, "Costeo FIFO (Primero en Entrar, Primero en Salir)", None, None)

    headers = ["Producto", "SKU", "Categoría", "Depósito", "Stock Total", "Costo FIFO Unit.", "Valor Total", "Lotes"]
    rows = []
    for item in data:
        lotes_info = "; ".join(
            f"{l['cantidad']}u x Gs.{l['costo_unitario']:,.0f}" for l in item["lotes"][:3]
        )
        if len(item["lotes"]) > 3:
            lotes_info += f" (+{len(item['lotes']) - 3} más)"
        rows.append((
            item["producto"],
            item["sku"],
            item["categoria"],
            item["warehouse"],
            item["total_stock"],
            item["fifo_costo_unitario"],
            item["total_costo"],
            lotes_info,
        ))
    _write_data(ws, headers, rows)

    _auto_width(ws)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_lifo_costing(data: list) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "LIFO"

    _write_title(ws, "Costeo LIFO (Último en Entrar, Primero en Salir)", None, None)

    headers = ["Producto", "SKU", "Categoría", "Depósito", "Stock Total", "Costo LIFO Unit.", "Valor Total", "Lotes"]
    rows = []
    for item in data:
        lotes_info = "; ".join(
            f"{l['cantidad']}u x Gs.{l['costo_unitario']:,.0f}" for l in item["lotes"][:3]
        )
        if len(item["lotes"]) > 3:
            lotes_info += f" (+{len(item['lotes']) - 3} más)"
        rows.append((
            item["producto"],
            item["sku"],
            item["categoria"],
            item["warehouse"],
            item["total_stock"],
            item["lifo_costo_unitario"],
            item["total_costo"],
            lotes_info,
        ))
    _write_data(ws, headers, rows)

    _auto_width(ws)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_cost_comparison(data: list) -> bytes:
    wb = Workbook()

    ws1 = wb.active
    ws1.title = "Comparación"

    _write_title(ws1, "Comparación FIFO vs LIFO vs Promedio Ponderado", None, None)

    headers = ["Producto", "SKU", "Stock", "FIFO", "LIFO", "Prom. Ponderado", "Diferencia", "Dif. %"]
    rows = [
        (
            item["producto"], item["sku"], item["total_stock"],
            item["fifo_costo"], item["lifo_costo"], item["weighted_avg_costo"],
            item["diferencia_fifo_lifo"], f"{item['diferencia_pct']}%",
        )
        for item in data
    ]
    _write_data(ws1, headers, rows)

    ws2 = wb.create_sheet("Detalle FIFO")
    _write_title(ws2, "Detalle de Lotes FIFO", None, None)

    fifo_headers = ["Producto", "Lote", "Cantidad", "Costo Unit.", "Costo Total", "Fecha Ingreso", "Referencia"]
    fifo_rows = []
    for item in data:
        for lote in item.get("lotes_fifo", []):
            fifo_rows.append((
                item["producto"],
                lote.get("lot_id", "")[:8],
                lote["cantidad"],
                lote["costo_unitario"],
                lote["costo_total"],
                lote["fecha_ingreso"],
                lote.get("referencia", ""),
            ))
    _write_data(ws2, fifo_headers, fifo_rows)

    _auto_width(ws1)
    _auto_width(ws2)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_sales_executive_xlsx(data: dict, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None) -> bytes:
    """Genera archivo Excel (.xlsx) multihistorial con las 7 líneas ejecutivas,
    medios de pago y productividad por cajera."""
    wb = Workbook()

    # Hoja 1: 7 Líneas Ejecutivas
    ws1 = wb.active
    ws1.title = "Ventas y Rentabilidad"
    _write_title(ws1, "Informe Ejecutivo de Ventas y Margen Comercial — Extra Supermercado", fecha_desde, fecha_hasta)

    h1 = ["Línea", "Concepto Económico", "Monto (Gs.)", "Descripción Operativa"]
    res = data.get("resumen", {})
    r1 = [
        (1, "Facturación Bruta (Total Vendido)", res.get("total_vendido", 0), "Ventas brutas registradas en cajas POS"),
        (2, "Costo Mercadería Vendida (CMV)", res.get("cmv", 0), "Costo promedio ponderado de reposición"),
        (3, "Margen / Utilidad Comercial Bruta", res.get("utilidad_bruta", 0), "Margen comercial antes de devoluciones (L1 - L2)"),
        (4, "% Margen Comercial Bruto", f"{res.get('margen_bruto_pct', 0):.2f}%", "Porcentaje de utilidad bruta sobre ventas"),
        (5, "Descuentos Otorgados en Cajas", res.get("descuentos_pos", 0), "Promociones y descuentos directos aplicados"),
        (6, "Devoluciones & Notas de Crédito", res.get("devoluciones_nc", 0), "Mercadería devuelta y compensaciones"),
        (7, "Resultado Comercial Neto", res.get("resultado_neto", 0), "Utilidad neta comercial final (L3 - L6)"),
    ]
    _write_data(ws1, h1, r1)

    # Indicadores auxiliares
    next_row = len(r1) + 6
    ws1.cell(row=next_row, column=1, value="Tickets Procesados:").font = BOLD_FONT
    ws1.cell(row=next_row, column=2, value=res.get("total_tickets", 0)).font = DATA_FONT
    ws1.cell(row=next_row + 1, column=1, value="Ticket Promedio (Gs.):").font = BOLD_FONT
    t_cell = ws1.cell(row=next_row + 1, column=2, value=res.get("ticket_promedio", 0))
    t_cell.font = DATA_FONT
    t_cell.number_format = CURRENCY_FMT

    # Hoja 2: Medios de Pago
    ws2 = wb.create_sheet("Medios de Pago")
    _write_title(ws2, "Recaudación por Medios de Pago — Extra Supermercado", fecha_desde, fecha_hasta)
    h2 = ["Medio de Pago / Canal", "Moneda", "Operaciones", "Monto Recaudado (Gs.)", "% Participación"]
    r2 = []
    for m in data.get("medios_pago", []):
        r2.append((
            m.get("etiqueta", m.get("forma_pago_raw", "")),
            m.get("moneda", "PYG"),
            m.get("cantidad", 0),
            m.get("monto", 0),
            f"{m.get('porcentaje', 0):.2f}%",
        ))
    _write_data(ws2, h2, r2)

    # Hoja 3: Rendimiento por Cajera
    ws3 = wb.create_sheet("Desempeño Cajeras")
    _write_title(ws3, "Rendimiento y Productividad por Cajera — Extra Supermercado", fecha_desde, fecha_hasta)
    h3 = ["Cajera / Operador", "Turnos de Caja", "Tickets", "Total Ventas (Gs.)", "Descuentos (Gs.)", "Ticket Medio (Gs.)", "% Total"]
    r3 = []
    for c in data.get("cajeras", []):
        r3.append((
            c.get("cajera", ""),
            c.get("turnos", 1),
            c.get("tickets", 0),
            c.get("total_ventas", 0),
            c.get("descuentos", 0),
            c.get("ticket_promedio", 0),
            f"{c.get('porcentaje_ventas', 0):.2f}%",
        ))
    _write_data(ws3, h3, r3)

    # Hoja 4: Resumen por Sección
    ws4 = wb.create_sheet("Por Sección")
    _write_title(ws4, "Distribución de Capital Inmovilizado por Sección", None, None)
    h4 = ["Sección", "SKUs Activos", "Unidades en Stock", "Capital Valorizado", "% del Inventario"]
    r4 = []
    for sec in data.get("by_section", []):
        r4.append((
            sec.get("section_name", "Sin Sección"),
            sec.get("total_products", 0),
            sec.get("total_units", 0),
            sec.get("total_value", 0),
            f"{sec.get('percentage', 0):.2f}%",
        ))
    _write_data(ws4, h4, r4)

    _auto_width(ws1)
    _auto_width(ws2)
    _auto_width(ws3)
    _auto_width(ws4)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_inventory_valuation_xlsx(data: dict, fecha_corte: Optional[date] = None) -> bytes:
    """Genera archivo Excel (.xlsx) con inventario valorizado por producto,
    depósito y proveedor a fecha de corte."""
    wb = Workbook()

    # Hoja 1: Detalle de Productos
    ws1 = wb.active
    ws1.title = "Stock Valorizado"
    periodo_str = f"A fecha de corte: {fecha_corte.strftime('%d/%m/%Y')}" if fecha_corte else "Stock Físico al Día"
    _write_title(ws1, f"Informe de Inventario Valorizado — {periodo_str}", None, None)

    h1 = ["SKU", "Producto", "Sección", "Categoría", "Unidad", "Proveedor", "Depósito", "Stock", "Costo Unit.", "Valor Total"]
    r1 = []
    for it in data.get("items", []):
        r1.append((
            it.get("sku", ""),
            it.get("producto", ""),
            it.get("section_name", "Sin Sección"),
            it.get("categoria", "") or "Sin Categoría",
            it.get("unidad_medida", "UN"),
            it.get("supplier_name", "Sin Proveedor"),
            it.get("warehouse_name", ""),
            it.get("stock", 0),
            it.get("costo_unitario", 0),
            it.get("valor_total", 0),
        ))
    _write_data(ws1, h1, r1)

    # Hoja 2: Resumen por Proveedor
    ws2 = wb.create_sheet("Por Proveedor")
    _write_title(ws2, "Distribución de Capital Inmovilizado por Proveedor", None, None)
    h2 = ["Proveedor", "SKUs Activos", "Unidades en Stock", "Capital Valorizado (Gs.)", "% del Inventario"]
    r2 = []
    for s in data.get("by_supplier", []):
        r2.append((
            s.get("supplier_name", "Sin Proveedor"),
            s.get("total_products", 0),
            s.get("total_units", 0),
            s.get("total_value", 0),
            f"{s.get('percentage', 0):.2f}%",
        ))
    _write_data(ws2, h2, r2)

    # Hoja 3: Resumen por Depósito
    ws3 = wb.create_sheet("Por Depósito")
    _write_title(ws3, "Distribución de Stock por Depósito / Salón", None, None)
    h3 = ["Depósito", "SKUs", "Unidades", "Capital Valorizado (Gs.)", "% Participación"]
    r3 = []
    for w in data.get("by_warehouse", []):
        r3.append((
            w.get("warehouse_name", ""),
            w.get("total_products", 0),
            w.get("total_units", 0),
            w.get("total_value", 0),
            f"{w.get('percentage', 0):.2f}%",
        ))
    _write_data(ws3, h3, r3)

    # Hoja 4: Resumen por Sección
    ws4 = wb.create_sheet("Por Sección")
    _write_title(ws4, "Distribución de Capital Inmovilizado por Sección", None, None)
    h4 = ["Sección", "SKUs Activos", "Unidades en Stock", "Capital Valorizado", "% del Inventario"]
    r4 = []
    for sec in data.get("by_section", []):
        r4.append((
            sec.get("section_name", "Sin Sección"),
            sec.get("total_products", 0),
            sec.get("total_units", 0),
            sec.get("total_value", 0),
            f"{sec.get('percentage', 0):.2f}%",
        ))
    _write_data(ws4, h4, r4)

    _auto_width(ws1)
    _auto_width(ws2)
    _auto_width(ws3)
    _auto_width(ws4)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_sales_by_supplier(
    data: list,
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
    supplier_info: Optional[dict] = None,
    product_items: Optional[list] = None,
) -> bytes:
    wb = Workbook()
    ws = wb.active

    if supplier_info and product_items is not None:
        ws.title = "Artículos Proveedor"
        prov_nombre = supplier_info.get("proveedor", "Proveedor")
        prov_ruc = supplier_info.get("ruc", "—")
        _write_title(ws, f"Auditoría de Ventas — Proveedor: {prov_nombre} (RUC: {prov_ruc})", fecha_desde, fecha_hasta)

        headers = [
            "#",
            "SKU",
            "Código de Barras",
            "Descripción del Producto",
            "Unidades Vendidas",
            "Ventas Totales (Gs.)",
            "Costo Total (Gs.)",
            "Margen Bruto (Gs.)",
            "Margen (%)",
            "Participación (%)",
        ]
        rows = []
        for idx, item in enumerate(product_items, 1):
            rows.append((
                idx,
                item.get("sku", "—"),
                item.get("codigo_barra", "—"),
                item.get("producto", ""),
                round(item.get("unidades_vendidas", 0), 2),
                item.get("total_ventas", 0),
                item.get("costo_total", 0),
                item.get("utilidad_bruta", 0),
                f"{item.get('margen_pct', 0):.1f}%",
                f"{item.get('participacion_pct', 0):.1f}%",
            ))

        _write_data(ws, headers, rows)

        # Fila de Totales Generales del Proveedor
        tot_unidades = sum(it.get("unidades_vendidas", 0) for it in product_items)
        tot_ventas = sum(it.get("total_ventas", 0) for it in product_items)
        tot_costo = sum(it.get("costo_total", 0) for it in product_items)
        tot_margen = tot_ventas - tot_costo
        tot_margen_pct = round((tot_margen / max(tot_ventas, 1)) * 100, 1)

        tot_row = 4 + len(rows)
        ws.cell(row=tot_row, column=4, value="TOTAL GENERAL PROVEEDOR").font = BOLD_FONT
        ws.cell(row=tot_row, column=5, value=tot_unidades).font = BOLD_FONT
        ws.cell(row=tot_row, column=6, value=tot_ventas).font = BOLD_FONT
        ws.cell(row=tot_row, column=6).number_format = CURRENCY_FMT
        ws.cell(row=tot_row, column=7, value=tot_costo).font = BOLD_FONT
        ws.cell(row=tot_row, column=7).number_format = CURRENCY_FMT
        ws.cell(row=tot_row, column=8, value=tot_margen).font = BOLD_FONT
        ws.cell(row=tot_row, column=8).number_format = CURRENCY_FMT
        ws.cell(row=tot_row, column=9, value=f"{tot_margen_pct}%").font = BOLD_FONT
        ws.cell(row=tot_row, column=10, value="100.0%").font = BOLD_FONT
    else:
        ws.title = "Ventas por Proveedor"
        _write_title(ws, "Informe General de Ventas y Margen por Proveedor", fecha_desde, fecha_hasta)

        headers = [
            "Ranking",
            "Proveedor",
            "RUC",
            "SKUs Vendidos",
            "Unidades Vendidas",
            "Ventas Totales (Gs.)",
            "Costo de Venta (Gs.)",
            "Margen Bruto (Gs.)",
            "Margen (%)",
            "Participación (%)",
        ]
        rows = []
        for idx, item in enumerate(data, 1):
            rows.append((
                idx,
                item.get("proveedor", ""),
                item.get("ruc", "—"),
                item.get("skus_vendidos", 0),
                round(item.get("unidades_vendidas", 0), 2),
                item.get("total_ventas", 0),
                item.get("costo_total", 0),
                item.get("utilidad_bruta", 0),
                f"{item.get('margen_pct', 0):.1f}%",
                f"{item.get('participacion_pct', 0):.1f}%",
            ))

        _write_data(ws, headers, rows)

    _auto_width(ws)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_sales_detailed_day(data: dict, fecha: date, company_info: Optional[dict] = None) -> bytes:
    """Genera archivo Excel (.xlsx) con la planilla de detalle producto por producto
    del día seleccionado, con formato moneda PYG, porcentajes y totales.
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Detalle Ventas Día"

    razon_social = company_info.get("razon_social", "Extra Supermercado Mayorista") if company_info else "Extra Supermercado Mayorista"
    ruc = company_info.get("ruc", "80150377-9") if company_info else "80150377-9"

    fecha_fmt = fecha.strftime("%d/%m/%Y")
    ws.cell(row=1, column=1, value=f"{razon_social} · RUC {ruc}").font = SUBTITLE_FONT
    ws.cell(row=2, column=1, value=f"PLANILLA DETALLADA DE VENTAS, COSTOS Y RENTABILIDAD — DÍA {fecha_fmt}").font = TITLE_FONT
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=17)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=17)

    resumen = data.get("resumen", {})
    ws.cell(row=3, column=1, value=f"Tickets: {resumen.get('total_tickets', 0):,}  |  SKUs: {resumen.get('total_skus', 0):,}  |  Unidades/KG: {resumen.get('total_unidades', 0):,.2f}  |  Ventas: Gs. {resumen.get('total_venta', 0):,.0f}  |  CMV: Gs. {resumen.get('total_costo', 0):,.0f}  |  Margen: Gs. {resumen.get('margen_bruto_gs', 0):,.0f} ({resumen.get('margen_bruto_pct', 0):.1f}%)").font = BOLD_FONT
    ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=17)

    headers = [
        "#",
        "SKU",
        "Código de Barras",
        "Descripción del Producto",
        "Categoría",
        "U.M.",
        "Cantidad Vendida",
        "PVP Catálogo (Gs.)",
        "PPP Venta Real (Gs.)",
        "Último Costo (Gs.)",
        "Costo Promedio (Gs.)",
        "Total Ventas (Gs.)",
        "Total Costo (Gs.)",
        "Margen Bruto (Gs.)",
        "Margen s/ PVP (%)",
        "Margen Real s/ PPP (%)",
        "Participación (%)",
    ]

    start_row = 5
    for col_idx, header in enumerate(headers, 1):
        cell = ws.cell(row=start_row, column=col_idx, value=header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER

    items = data.get("items", [])
    for idx, it in enumerate(items, 1):
        curr_row = start_row + idx
        row_vals = [
            idx,
            it.get("sku", "—"),
            it.get("codigo_barra", "—"),
            it.get("producto", ""),
            it.get("categoria", "Sin Categoría"),
            it.get("unidad_medida", "UN"),
            round(it.get("cantidad", 0), 3),
            it.get("pvp", 0),
            it.get("ppp", 0),
            it.get("ultimo_costo", 0),
            it.get("costo_promedio", 0),
            it.get("total_venta", 0),
            it.get("total_costo", 0),
            it.get("margen_gs", 0),
            f"{it.get('margen_pvp_pct', 0):.1f}%",
            f"{it.get('margen_ppp_pct', 0):.1f}%",
            f"{it.get('participacion_pct', 0):.1f}%",
        ]

        for col_idx, val in enumerate(row_vals, 1):
            cell = ws.cell(row=curr_row, column=col_idx, value=val)
            cell.font = DATA_FONT
            cell.border = THIN_BORDER
            # Formatos numéricos
            if col_idx in (8, 9, 10, 11, 12, 13, 14):
                cell.number_format = CURRENCY_FMT
                cell.alignment = Alignment(horizontal="right")
            elif col_idx == 7:
                cell.number_format = '#,##0.00'
                cell.alignment = Alignment(horizontal="right")
            elif col_idx in (15, 16, 17):
                cell.alignment = Alignment(horizontal="right")
            elif col_idx in (1, 2, 3, 6):
                cell.alignment = Alignment(horizontal="center")

    # Fila de Totales
    tot_row = start_row + len(items) + 1
    ws.cell(row=tot_row, column=4, value="TOTALES DEL DÍA").font = BOLD_FONT
    ws.cell(row=tot_row, column=7, value=round(resumen.get("total_unidades", 0), 3)).font = BOLD_FONT
    ws.cell(row=tot_row, column=7).number_format = '#,##0.00'

    ws.cell(row=tot_row, column=12, value=resumen.get("total_venta", 0)).font = BOLD_FONT
    ws.cell(row=tot_row, column=12).number_format = CURRENCY_FMT

    ws.cell(row=tot_row, column=13, value=resumen.get("total_costo", 0)).font = BOLD_FONT
    ws.cell(row=tot_row, column=13).number_format = CURRENCY_FMT

    ws.cell(row=tot_row, column=14, value=resumen.get("margen_bruto_gs", 0)).font = BOLD_FONT
    ws.cell(row=tot_row, column=14).number_format = CURRENCY_FMT

    ws.cell(row=tot_row, column=16, value=f"{resumen.get('margen_bruto_pct', 0):.1f}%").font = BOLD_FONT
    ws.cell(row=tot_row, column=17, value="100.0%").font = BOLD_FONT

    _auto_width(ws)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_sales_daily_consolidation(data: dict, fecha_desde: Optional[date] = None, fecha_hasta: Optional[date] = None, company_info: Optional[dict] = None) -> bytes:
    """Genera archivo Excel (.xlsx) con el listado consolidado por día
    con tickets, ventas, costos CMV, margen bruto, margen % y ticket promedio.
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Consolidado Diario"

    razon_social = company_info.get("razon_social", "Extra Supermercado Mayorista") if company_info else "Extra Supermercado Mayorista"
    ruc = company_info.get("ruc", "80150377-9") if company_info else "80150377-9"

    f_desde_fmt = fecha_desde.strftime("%d/%m/%Y") if fecha_desde else "Inicio"
    f_hasta_fmt = fecha_hasta.strftime("%d/%m/%Y") if fecha_hasta else "Hoy"

    ws.cell(row=1, column=1, value=f"{razon_social} · RUC {ruc}").font = SUBTITLE_FONT
    ws.cell(row=2, column=1, value=f"CONSOLIDADO DIARIO DE VENTAS, COSTOS Y RENTABILIDAD ({f_desde_fmt} al {f_hasta_fmt})").font = TITLE_FONT
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=12)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=12)

    resumen = data.get("resumen", {})
    ws.cell(row=3, column=1, value=f"Días evaluados: {resumen.get('total_dias', 0)}  |  Total Tickets: {resumen.get('total_tickets', 0):,}  |  Total Ventas: Gs. {resumen.get('total_venta', 0):,.0f}  |  CMV: Gs. {resumen.get('total_costo', 0):,.0f}  |  Margen Bruto: Gs. {resumen.get('margen_bruto_gs', 0):,.0f} ({resumen.get('margen_bruto_pct', 0):.1f}%)").font = BOLD_FONT
    ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=12)

    headers = [
        "Fecha",
        "Día de la Semana",
        "Tickets Emitidos",
        "SKUs Vendidos",
        "Unidades / KG",
        "Total Ventas (Gs.)",
        "Costo Mercadería (Gs.)",
        "Margen Bruto (Gs.)",
        "Margen Comercial (%)",
        "Ticket Promedio (Gs.)",
        "PPP Promedio (Gs.)",
        "Descuentos POS (Gs.)",
    ]

    start_row = 5
    for col_idx, header in enumerate(headers, 1):
        cell = ws.cell(row=start_row, column=col_idx, value=header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER

    dias = data.get("dias", [])
    for idx, d in enumerate(dias, 1):
        curr_row = start_row + idx
        dia_partes = d.get("dia_nombre", d.get("dia", "")).split(", ")
        nombre_semana = dia_partes[0] if len(dia_partes) > 1 else ""
        fecha_str = dia_partes[1] if len(dia_partes) > 1 else d.get("dia", "")

        row_vals = [
            fecha_str,
            nombre_semana,
            d.get("tickets", 0),
            d.get("total_skus", 0),
            round(d.get("unidades_vendidas", 0), 2),
            d.get("total_venta", 0),
            d.get("total_costo", 0),
            d.get("margen_bruto_gs", 0),
            f"{d.get('margen_bruto_pct', 0):.1f}%",
            d.get("ticket_promedio", 0),
            d.get("ppp_promedio", 0),
            d.get("total_descuento", 0),
        ]

        for col_idx, val in enumerate(row_vals, 1):
            cell = ws.cell(row=curr_row, column=col_idx, value=val)
            cell.font = DATA_FONT
            cell.border = THIN_BORDER
            if col_idx in (6, 7, 8, 10, 11, 12):
                cell.number_format = CURRENCY_FMT
                cell.alignment = Alignment(horizontal="right")
            elif col_idx in (3, 4):
                cell.number_format = '#,##0'
                cell.alignment = Alignment(horizontal="right")
            elif col_idx == 5:
                cell.number_format = '#,##0.00'
                cell.alignment = Alignment(horizontal="right")
            elif col_idx == 9:
                cell.alignment = Alignment(horizontal="right")
            elif col_idx in (1, 2):
                cell.alignment = Alignment(horizontal="center")

    # Fila de Totales
    tot_row = start_row + len(dias) + 1
    ws.cell(row=tot_row, column=1, value="TOTALES / PROMEDIOS").font = BOLD_FONT
    ws.cell(row=tot_row, column=3, value=resumen.get("total_tickets", 0)).font = BOLD_FONT
    ws.cell(row=tot_row, column=3).number_format = '#,##0'

    ws.cell(row=tot_row, column=5, value=round(resumen.get("total_unidades", 0), 2)).font = BOLD_FONT
    ws.cell(row=tot_row, column=5).number_format = '#,##0.00'

    ws.cell(row=tot_row, column=6, value=resumen.get("total_venta", 0)).font = BOLD_FONT
    ws.cell(row=tot_row, column=6).number_format = CURRENCY_FMT

    ws.cell(row=tot_row, column=7, value=resumen.get("total_costo", 0)).font = BOLD_FONT
    ws.cell(row=tot_row, column=7).number_format = CURRENCY_FMT

    ws.cell(row=tot_row, column=8, value=resumen.get("margen_bruto_gs", 0)).font = BOLD_FONT
    ws.cell(row=tot_row, column=8).number_format = CURRENCY_FMT

    ws.cell(row=tot_row, column=9, value=f"{resumen.get('margen_bruto_pct', 0):.1f}%").font = BOLD_FONT
    ws.cell(row=tot_row, column=10, value=resumen.get("ticket_promedio", 0)).font = BOLD_FONT
    ws.cell(row=tot_row, column=10).number_format = CURRENCY_FMT

    ws.cell(row=tot_row, column=11, value=resumen.get("ppp_global", 0)).font = BOLD_FONT
    ws.cell(row=tot_row, column=11).number_format = CURRENCY_FMT

    ws.cell(row=tot_row, column=12, value=resumen.get("total_descuento", 0)).font = BOLD_FONT
    ws.cell(row=tot_row, column=12).number_format = CURRENCY_FMT

    _auto_width(ws)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_fiscal_rg90_ventas_xlsx(data: dict) -> bytes:
    """Genera la planilla Excel oficial para auditoría de Libro de Ventas RG 90 (DNIT)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Libro Ventas RG90"

    company = data.get("company", {})
    periodo = data.get("periodo", {})
    totales = data.get("totales", {})
    registros = data.get("registros", [])

    razon_social = company.get("razon_social", "GRUPO SANTA TERESA E.A.S.")
    ruc = company.get("ruc", "80150377-9")
    timbrado = company.get("timbrado", "18545636")
    desde = periodo.get("fecha_desde") or "Inicio"
    hasta = periodo.get("fecha_hasta") or "Actual"
    boca = periodo.get("punto_emision") or "Todos"

    ws.cell(row=1, column=1, value=f"EXTRA SUPERMERCADO MAYORISTA — {razon_social}").font = TITLE_FONT
    ws.cell(row=2, column=1, value=f"RUC: {ruc}  |  TIMBRADO OFICIAL Nº: {timbrado}").font = Font(name="Inter", bold=True, size=11, color="1E3A8A")
    ws.cell(row=3, column=1, value="LIBRO DE VENTAS — REGISTRO DE COMPROBANTES (RESOLUCIÓN GENERAL Nº 90/2021 DNIT)").font = Font(name="Inter", bold=True, size=11, color="047857")
    ws.cell(row=4, column=1, value=f"Período Evaluado: {desde} al {hasta}  |  Boca / Caja: {boca}  |  Zona Horaria Oficial: America/Asuncion (Paraguay)").font = SUBTITLE_FONT

    for r in range(1, 5):
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=20)

    headers = [
        "1. Tipo Reg.",
        "2. Tipo Ident.",
        "3. Nº Identificación",
        "4. Nombre / Razón Social",
        "5. Tipo Comp.",
        "6. Fecha Emisión",
        "7. Timbrado",
        "8. Nº Comprobante",
        "9. Gravado 10% (IVA Inc.)",
        "10. Gravado 5% (IVA Inc.)",
        "11. Exento",
        "12. Total Comprobante",
        "13. Condición",
        "14. Moneda Ext.",
        "15. Imputa IVA",
        "16. Imputa IRE",
        "17. Imputa IRP-RSP",
        "18. Comp. Asoc. Nº",
        "19. Comp. Asoc. Timbrado",
    ]

    start_row = 6
    for col_idx, h in enumerate(headers, 1):
        cell = ws.cell(row=start_row, column=col_idx, value=h)
        cell.font = HEADER_FONT
        cell.fill = PatternFill(start_color="065F46", end_color="065F46", fill_type="solid")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER

    data_start = start_row + 1
    for idx, reg in enumerate(registros):
        r_idx = data_start + idx
        g10 = int(round(float(reg.get("monto_gravado_10", reg.get("gravada_10", 0)) or 0)))
        g5 = int(round(float(reg.get("monto_gravado_5", reg.get("gravada_5", 0)) or 0)))
        gex = int(round(float(reg.get("monto_exento", reg.get("exenta", 0)) or 0)))
        tot = int(round(float(reg.get("monto_total", reg.get("total", g10 + g5 + gex)) or 0)))

        row_values = [
            reg.get("tipo_registro", 1),
            reg.get("tipo_identificacion", 15),
            reg.get("numero_identificacion", "44444401"),
            reg.get("nombre_comprador", ""),
            reg.get("tipo_comprobante", 109),
            reg.get("fecha_emision", ""),
            reg.get("timbrado", timbrado),
            reg.get("numero_comprobante", ""),
            g10,
            g5,
            gex,
            tot,
            reg.get("condicion", 1),
            reg.get("moneda_extranjera", "N"),
            reg.get("imputa_iva", "S"),
            reg.get("imputa_ire", "S"),
            reg.get("imputa_irp", "N"),
            reg.get("comprobante_asociado_numero", ""),
            reg.get("comprobante_asociado_timbrado", ""),
        ]

        for col_idx, val in enumerate(row_values, 1):
            cell = ws.cell(row=r_idx, column=col_idx, value=val)
            cell.font = DATA_FONT
            cell.border = THIN_BORDER
            if col_idx in (9, 10, 11, 12):
                cell.number_format = CURRENCY_FMT
                cell.alignment = Alignment(horizontal="right")
            elif col_idx in (1, 2, 3, 5, 6, 7, 8, 13, 14, 15, 16, 17, 18, 19):
                cell.alignment = Alignment(horizontal="center")

    last_data_row = data_start + len(registros) - 1 if registros else data_start
    tot_row = last_data_row + 1

    ws.cell(row=tot_row, column=8, value="TOTALES GENERALES").font = BOLD_FONT
    ws.cell(row=tot_row, column=8).alignment = Alignment(horizontal="right")

    for c_idx in range(9, 13):
        col_letter = ws.cell(row=tot_row, column=c_idx).column_letter
        tot_cell = ws.cell(row=tot_row, column=c_idx)
        if registros:
            tot_cell.value = f"=SUM({col_letter}{data_start}:{col_letter}{last_data_row})"
        else:
            tot_cell.value = 0
        tot_cell.font = BOLD_FONT
        tot_cell.number_format = CURRENCY_FMT
        tot_cell.fill = PatternFill(start_color="ECFDF5", end_color="ECFDF5", fill_type="solid")
        tot_cell.border = Border(top=Side(style="thin", color="065F46"), bottom=Side(style="double", color="065F46"))

    _auto_width(ws)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_fiscal_rg90_ventas_zip(data: dict) -> tuple[bytes, str]:
    """Genera el paquete ZIP con los archivos oficiales reglamentarios para Marangatú (RG 90 / DNIT).
    Estándar oficial DNIT (Junio 2021):
    - 19 campos delimitados por punto y coma (;)
    - Codificación UTF-8 sin cabecera
    - Máximo 5.000 registros por lote
    - Estructura: <RUC>_REG_<MMAAAA>_<XXXXX>.zip conteniendo <RUC>_REG_<MMAAAA>_<XXXXX>.csv
    """
    company = data.get("company", {})
    periodo = data.get("periodo", {})
    registros = data.get("registros", [])

    ruc_raw = company.get("ruc", "80150377-9")
    ruc_sin_dv = re.sub(r"\D", "", ruc_raw.split("-")[0].strip()) if "-" in ruc_raw else re.sub(r"\D", "", ruc_raw.strip())

    desde = periodo.get("fecha_desde")
    hasta = periodo.get("fecha_hasta")
    target_date = desde or hasta
    if target_date:
        parts = str(target_date).split("-")
        mmaaaa = f"{parts[1]}{parts[0]}" if len(parts) >= 2 else "082026"
    else:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        now_py = datetime.now(ZoneInfo("America/Asuncion"))
        mmaaaa = now_py.strftime("%m%Y")

    if not registros:
        registros = []

    BATCH_SIZE = 5000
    batches = [registros[i:i + BATCH_SIZE] for i in range(0, max(1, len(registros)), BATCH_SIZE)]

    lot_zips = []
    for b_idx, batch in enumerate(batches, 1):
        lot_id = f"V{b_idx:04d}"
        base_name = f"{ruc_sin_dv}_REG_{mmaaaa}_{lot_id}"
        csv_filename = f"{base_name}.csv"
        zip_filename = f"{base_name}.zip"

        csv_lines = []
        for reg in batch:
            g10 = int(round(float(reg.get("monto_gravado_10", reg.get("gravada_10", 0)) or 0)))
            g5 = int(round(float(reg.get("monto_gravado_5", reg.get("gravada_5", 0)) or 0)))
            gex = int(round(float(reg.get("monto_exento", reg.get("exenta", 0)) or 0)))
            tot = int(round(float(reg.get("monto_total", reg.get("total", g10 + g5 + gex)) or 0)))

            fields = [
                str(reg.get("tipo_registro", 1)),
                str(reg.get("tipo_identificacion", 15)),
                str(reg.get("numero_identificacion", "44444401")),
                str(reg.get("nombre_comprador", "") or ""),
                str(reg.get("tipo_comprobante", 109)),
                str(reg.get("fecha_emision", "")),
                str(reg.get("timbrado", "18545636")),
                str(reg.get("numero_comprobante", "")),
                str(g10),
                str(g5),
                str(gex),
                str(tot),
                str(reg.get("condicion", 1)),
                str(reg.get("moneda_extranjera", "N")),
                str(reg.get("imputa_iva", "S")),
                str(reg.get("imputa_ire", "S")),
                str(reg.get("imputa_irp", "N")),
                str(reg.get("comprobante_asociado_numero", "") or ""),
                str(reg.get("comprobante_asociado_timbrado", "") or ""),
            ]
            csv_lines.append(";".join(fields))

        csv_content = "\r\n".join(csv_lines) + ("\r\n" if csv_lines else "")
        csv_bytes = csv_content.encode("utf-8")

        lot_zip_buf = io.BytesIO()
        with zipfile.ZipFile(lot_zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(csv_filename, csv_bytes)

        lot_zips.append((zip_filename, lot_zip_buf.getvalue(), csv_filename, csv_bytes))

    if len(lot_zips) == 1:
        return lot_zips[0][1], lot_zips[0][0]

    master_zip_buf = io.BytesIO()
    master_zip_name = f"{ruc_sin_dv}_REG_{mmaaaa}_LOTES_RG90.zip"
    with zipfile.ZipFile(master_zip_buf, "w", zipfile.ZIP_DEFLATED) as master_zf:
        for z_name, z_bytes, c_name, c_bytes in lot_zips:
            master_zf.writestr(z_name, z_bytes)
            master_zf.writestr(f"archivos_csv/{c_name}", c_bytes)

    return master_zip_buf.getvalue(), master_zip_name


def _write_sales_detail_sheet(ws, titulo: str, fecha_desde: Optional[date], fecha_hasta: Optional[date], items: list[dict]):
    _write_title(ws, titulo, fecha_desde, fecha_hasta)
    headers = [
        "#",
        "Fecha y Hora",
        "Ticket / Comprobante",
        "Proveedor",
        "Origen / País",
        "RUC / Doc Proveedor",
        "SKU",
        "Código de Barras",
        "Descripción del Producto",
        "Cantidad",
        "Precio Unitario (Gs.)",
        "Total Venta (Gs.)",
        "Cliente",
        "RUC / CI Cliente",
        "Medio(s) de Pago",
    ]

    for col_idx, h in enumerate(headers, 1):
        cell = ws.cell(row=3, column=col_idx, value=h)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = THIN_BORDER

    tot_unidades = 0.0
    tot_ventas = 0.0

    for idx, r in enumerate(items, 1):
        row_num = 3 + idx
        cant = float(r.get("cantidad") or 0)
        p_unit = float(r.get("precio_unitario") or 0)
        total_it = float(r.get("total_item") or 0)
        tot_unidades += cant
        tot_ventas += total_it

        pais = r.get("proveedor_pais") or "Paraguay"
        if r.get("tipo_proveedor") == "nacional_sin_ruc":
            pais_label = "Paraguay (Sin RUC)"
        elif pais.lower() == "brasil" or r.get("tipo_proveedor") == "brasilero":
            pais_label = "Brasil"
        else:
            pais_label = pais

        row_vals = [
            idx,
            r.get("fecha_hora") or "—",
            r.get("comprobante") or "—",
            r.get("proveedor_nombre") or "—",
            pais_label,
            r.get("proveedor_ruc") or "SIN RUC",
            r.get("sku") or "—",
            r.get("codigo_barra") or "—",
            r.get("producto_descripcion") or "—",
            cant,
            p_unit,
            total_it,
            r.get("cliente_nombre") or "CONSUMIDOR FINAL",
            r.get("cliente_documento") or "—",
            r.get("medios_pago") or "EFECTIVO",
        ]

        for col_idx, val in enumerate(row_vals, 1):
            cell = ws.cell(row=row_num, column=col_idx, value=val)
            cell.font = DATA_FONT
            cell.border = THIN_BORDER
            if col_idx == 10:  # Cantidad
                cell.number_format = '#,##0.00'
                cell.alignment = Alignment(horizontal="right")
            elif col_idx in (11, 12):  # Precios / Totales Gs.
                cell.number_format = CURRENCY_FMT
                cell.alignment = Alignment(horizontal="right")
            elif col_idx in (1, 2, 5, 6, 7, 8, 14):
                cell.alignment = Alignment(horizontal="center")

    if items:
        tot_row = 4 + len(items)
        ws.cell(row=tot_row, column=9, value="TOTAL GENERAL").font = BOLD_FONT
        ws.cell(row=tot_row, column=9).alignment = Alignment(horizontal="right")

        c_cant = ws.cell(row=tot_row, column=10, value=tot_unidades)
        c_cant.font = BOLD_FONT
        c_cant.number_format = '#,##0.00'
        c_cant.alignment = Alignment(horizontal="right")

        c_total = ws.cell(row=tot_row, column=12, value=tot_ventas)
        c_total.font = BOLD_FONT
        c_total.number_format = CURRENCY_FMT
        c_total.alignment = Alignment(horizontal="right")

    _auto_width(ws)
    return tot_unidades, tot_ventas


def export_sales_by_br_suppliers(
    data: list[dict],
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
    split_by_month: bool = True,
    es_consumidor_final: bool = True,
) -> bytes:
    """Genera archivo Excel (.xlsx) premium con pestañas divididas:
    1. Hoja 1: Ventas Agosto 2026 (Consumidor Final)
    2. Hoja 2: Ventas Setiembre 2026 (Consumidor Final)
    3. Hoja 3: Resumen acumulado por Proveedor
    4. Hoja 4: Resumen y participación por Medio de Pago
    """
    wb = Workbook()

    def _get_mes(r: dict) -> int:
        fe = r.get("fecha_emision")
        if hasattr(fe, "month"):
            return fe.month
        fh = str(r.get("fecha_hora") or "")
        parts = fh.split(" ")[0].split("/")
        if len(parts) >= 2 and parts[1].isdigit():
            return int(parts[1])
        return 8

    tag = "Consumidor Final" if es_consumidor_final else "Todos los Clientes"

    tot_unidades_global = sum(float(r.get("cantidad") or 0) for r in data)
    tot_ventas_global = sum(float(r.get("total_item") or 0) for r in data)

    if split_by_month:
        data_agosto = [r for r in data if _get_mes(r) == 8]
        data_setiembre = [r for r in data if _get_mes(r) == 9]

        # ── Hoja 1: Agosto 2026 ───────────────────────────────────────────
        ws1 = wb.active
        ws1.title = "Agosto 2026"
        _write_sales_detail_sheet(
            ws1,
            f"Ventas Proveedores BR y Locales Sin RUC — {tag} (Agosto 2026)",
            date(2026, 8, 1),
            date(2026, 8, 31),
            data_agosto,
        )

        # ── Hoja 2: Setiembre 2026 ────────────────────────────────────────
        ws2 = wb.create_sheet(title="Setiembre 2026")
        _write_sales_detail_sheet(
            ws2,
            f"Ventas Proveedores BR y Locales Sin RUC — {tag} (Setiembre 2026)",
            date(2026, 9, 1),
            date(2026, 9, 30),
            data_setiembre,
        )
    else:
        ws1 = wb.active
        ws1.title = "Detalle Ventas"
        _write_sales_detail_sheet(
            ws1,
            f"Ventas Proveedores BR y Locales Sin RUC — {tag}",
            fecha_desde,
            fecha_hasta,
            data,
        )

    # ── Hoja 3: Resumen por Proveedor ──────────────────────────────────
    ws_prov = wb.create_sheet(title="Resumen por Proveedor")
    _write_title(ws_prov, f"Resumen Consolidado por Proveedor — {tag}", fecha_desde, fecha_hasta)
    headers2 = ["#", "Proveedor", "Origen / País", "RUC / Doc", "Unidades Vendidas", "Ventas Totales (Gs.)", "% Participación"]
    for col_idx, h in enumerate(headers2, 1):
        cell = ws_prov.cell(row=3, column=col_idx, value=h)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = THIN_BORDER

    sup_groups = {}
    for r in data:
        pais = r.get("proveedor_pais") or "Paraguay"
        if r.get("tipo_proveedor") == "nacional_sin_ruc":
            pais_label = "Paraguay (Sin RUC)"
        elif pais.lower() == "brasil" or r.get("tipo_proveedor") == "brasilero":
            pais_label = "Brasil"
        else:
            pais_label = pais

        s_key = (r.get("proveedor_nombre") or "Sin Proveedor", pais_label, r.get("proveedor_ruc") or "SIN RUC")
        if s_key not in sup_groups:
            sup_groups[s_key] = {"unidades": 0.0, "total": 0.0}
        sup_groups[s_key]["unidades"] += float(r.get("cantidad") or 0)
        sup_groups[s_key]["total"] += float(r.get("total_item") or 0)

    sorted_sups = sorted(sup_groups.items(), key=lambda x: x[1]["total"], reverse=True)
    for idx, (s_key, s_val) in enumerate(sorted_sups, 1):
        row_num = 3 + idx
        pct = (s_val["total"] / max(tot_ventas_global, 1.0)) * 100
        vals = [idx, s_key[0], s_key[1], s_key[2], s_val["unidades"], s_val["total"], f"{pct:.1f}%"]
        for col_idx, val in enumerate(vals, 1):
            cell = ws_prov.cell(row=row_num, column=col_idx, value=val)
            cell.font = DATA_FONT
            cell.border = THIN_BORDER
            if col_idx == 5:
                cell.number_format = '#,##0.00'
                cell.alignment = Alignment(horizontal="right")
            elif col_idx == 6:
                cell.number_format = CURRENCY_FMT
                cell.alignment = Alignment(horizontal="right")
            elif col_idx in (1, 3, 4, 7):
                cell.alignment = Alignment(horizontal="center")

    if sorted_sups:
        tot_row2 = 4 + len(sorted_sups)
        ws_prov.cell(row=tot_row2, column=2, value="TOTAL CONSOLIDADO").font = BOLD_FONT
        c_u = ws_prov.cell(row=tot_row2, column=5, value=tot_unidades_global)
        c_u.font = BOLD_FONT
        c_u.number_format = '#,##0.00'
        c_t = ws_prov.cell(row=tot_row2, column=6, value=tot_ventas_global)
        c_t.font = BOLD_FONT
        c_t.number_format = CURRENCY_FMT
        ws_prov.cell(row=tot_row2, column=7, value="100.0%").font = BOLD_FONT
        ws_prov.cell(row=tot_row2, column=7).alignment = Alignment(horizontal="center")

    _auto_width(ws_prov)

    # ── Hoja 4: Resumen por Medio de Pago ─────────────────────────────────
    ws_pay = wb.create_sheet(title="Resumen Medios de Pago")
    _write_title(ws_pay, f"Participación por Medio de Pago — {tag}", fecha_desde, fecha_hasta)
    headers3 = ["#", "Medio(s) de Pago", "Cant. Líneas", "Total Ventas (Gs.)", "% Participación"]
    for col_idx, h in enumerate(headers3, 1):
        cell = ws_pay.cell(row=3, column=col_idx, value=h)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = THIN_BORDER

    pay_groups = {}
    for r in data:
        p_key = r.get("medios_pago") or "EFECTIVO"
        if p_key not in pay_groups:
            pay_groups[p_key] = {"count": 0, "total": 0.0}
        pay_groups[p_key]["count"] += 1
        pay_groups[p_key]["total"] += float(r.get("total_item") or 0)

    sorted_pays = sorted(pay_groups.items(), key=lambda x: x[1]["total"], reverse=True)
    for idx, (p_key, p_val) in enumerate(sorted_pays, 1):
        row_num = 3 + idx
        pct = (p_val["total"] / max(tot_ventas_global, 1.0)) * 100
        vals = [idx, p_key, p_val["count"], p_val["total"], f"{pct:.1f}%"]
        for col_idx, val in enumerate(vals, 1):
            cell = ws_pay.cell(row=row_num, column=col_idx, value=val)
            cell.font = DATA_FONT
            cell.border = THIN_BORDER
            if col_idx == 3:
                cell.number_format = '#,##0'
                cell.alignment = Alignment(horizontal="right")
            elif col_idx == 4:
                cell.number_format = CURRENCY_FMT
                cell.alignment = Alignment(horizontal="right")
            elif col_idx in (1, 5):
                cell.alignment = Alignment(horizontal="center")

    if sorted_pays:
        tot_row3 = 4 + len(sorted_pays)
        ws_pay.cell(row=tot_row3, column=2, value="TOTAL").font = BOLD_FONT
        c_lines = ws_pay.cell(row=tot_row3, column=3, value=len(data))
        c_lines.font = BOLD_FONT
        c_lines.number_format = '#,##0'
        c_tot = ws_pay.cell(row=tot_row3, column=4, value=tot_ventas_global)
        c_tot.font = BOLD_FONT
        c_tot.number_format = CURRENCY_FMT
        ws_pay.cell(row=tot_row3, column=5, value="100.0%").font = BOLD_FONT
        ws_pay.cell(row=tot_row3, column=5).alignment = Alignment(horizontal="center")

    _auto_width(ws_pay)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_purchases_vs_sales(
    report_data: dict,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
) -> bytes:
    """Exporta el reporte de Compras vs. Ventas (Open to Buy) a formato Excel."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Compras vs Ventas (OTB)"

    _write_title(ws, "Control Presupuestario: Compras vs. Ventas (Open to Buy)", fecha_desde, fecha_hasta)

    resumen = report_data.get("resumen", {})
    t_ventas = resumen.get("total_ventas", 0.0)
    t_compras = resumen.get("total_compras", 0.0)
    presupuesto = resumen.get("presupuesto_maximo_compras", 0.0)
    saldo_otb = resumen.get("saldo_otb_disponible", 0.0)
    ratio_real = resumen.get("ratio_real_pct", 0.0)
    target_ratio = report_data.get("target_ratio_pct", 70.0)

    # Bloque de KPIs
    ws.cell(row=4, column=1, value="METRICAS GENERALES DEL PRESUPUESTO").font = BOLD_FONT
    kpi_headers = ["Total Ventas Actual", "Ventas Año Anterior", "Proyección Cierre Mes", "Total Compras", f"Ratio C/V Real (Tope {target_ratio}%)", "Presupuesto Compra", "Saldo OTB Disponible", "Diagnóstico"]
    for col_idx, h in enumerate(kpi_headers, 1):
        cell = ws.cell(row=5, column=col_idx, value=h)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center")

    tot_ly = resumen.get("total_ventas_ly", 0.0)
    tot_proy = resumen.get("total_ventas_proyeccion", 0.0)
    diag_text = "EN PRESUPUESTO" if saldo_otb >= 0 else "SOBRECOMPRADO"
    kpi_vals = [t_ventas, tot_ly, tot_proy, t_compras, f"{ratio_real:.2f}%", presupuesto, saldo_otb, diag_text]
    for col_idx, val in enumerate(kpi_vals, 1):
        cell = ws.cell(row=6, column=col_idx, value=val)
        cell.font = BOLD_FONT
        cell.border = THIN_BORDER
        if col_idx in (1, 2, 3, 4, 6, 7):
            cell.number_format = CURRENCY_FMT
            cell.alignment = Alignment(horizontal="right")
        else:
            cell.alignment = Alignment(horizontal="center")

    # Tabla de Proveedores
    ws.cell(row=8, column=1, value="DESGLOSE COMPARATIVO POR PROVEEDOR").font = BOLD_FONT
    headers = ["#", "Proveedor / Razón Social", "RUC", "Ventas Actual", "Año Anterior", "Proyección Mes", "Compras Recibidas", "Facturas", "Ratio C/V (%)", "Estado"]
    for col_idx, h in enumerate(headers, 1):
        cell = ws.cell(row=9, column=col_idx, value=h)
        cell.font = HEADER_FONT
        cell.fill = PatternFill(start_color="334155", end_color="334155", fill_type="solid")
        cell.alignment = Alignment(horizontal="center")

    provs = report_data.get("proveedores", [])
    for idx, p in enumerate(provs, 1):
        row_num = 9 + idx
        var_str = f" ({p.get('var_interanual_pct'):+.1f}%)" if p.get("var_interanual_pct") is not None else ""
        vals = [
            idx,
            p.get("proveedor", "—"),
            p.get("ruc", "—"),
            p.get("ventas", 0),
            p.get("ventas_ly", 0),
            p.get("ventas_proyeccion", 0),
            p.get("compras", 0),
            p.get("facturas", 0),
            f"{p.get('ratio_pct', 0):.1f}%",
            "Normal" if p.get("estado") == "normal" else "Excedido",
        ]
        for col_idx, val in enumerate(vals, 1):
            cell = ws.cell(row=row_num, column=col_idx, value=val)
            cell.font = DATA_FONT
            cell.border = THIN_BORDER
            if col_idx in (4, 5, 6, 7):
                cell.number_format = CURRENCY_FMT
                cell.alignment = Alignment(horizontal="right")
            elif col_idx == 8:
                cell.number_format = '#,##0'
                cell.alignment = Alignment(horizontal="right")
            elif col_idx in (1, 3, 9, 10):
                cell.alignment = Alignment(horizontal="center")

    # Fila de Totales
    if provs:
        tot_row = 10 + len(provs)
        ws.cell(row=tot_row, column=2, value="TOTALES GENERALES").font = BOLD_FONT
        c_v = ws.cell(row=tot_row, column=4, value=t_ventas)
        c_v.font = BOLD_FONT
        c_v.number_format = CURRENCY_FMT
        c_c = ws.cell(row=tot_row, column=5, value=t_compras)
        c_c.font = BOLD_FONT
        c_c.number_format = CURRENCY_FMT
        c_fac = ws.cell(row=tot_row, column=6, value=resumen.get("total_facturas_compras", 0))
        c_fac.font = BOLD_FONT
        c_fac.number_format = '#,##0'
    _auto_width(ws)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_purchases_vs_sales_by_category(
    report_data: dict,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
) -> bytes:
    """Exporta el reporte de Compras vs. Ventas por Categoría / Línea a formato Excel."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Detalle por Producto"

    _write_title(ws, "Compras vs. Ventas por Categoría / Línea de Producto", fecha_desde, fecha_hasta)

    resumen = report_data.get("resumen", {})
    kpi_headers = [
        "SKUs Analizados",
        "Cant. Comprada",
        "Monto Comprado",
        "Cant. Vendida",
        "Monto Vendido",
        "Utilidad Bruta",
        "Margen %",
        "Ratio C/V %",
        "Stock Actual",
    ]
    ws.cell(row=4, column=1, value="RESUMEN CONSOLIDADO").font = BOLD_FONT
    for col_idx, h in enumerate(kpi_headers, 1):
        cell = ws.cell(row=5, column=col_idx, value=h)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center")

    kpi_vals = [
        resumen.get("total_skus", 0),
        resumen.get("total_qty_comprada", 0),
        resumen.get("total_compras", 0),
        resumen.get("total_qty_vendida", 0),
        resumen.get("total_ventas", 0),
        resumen.get("utilidad_bruta", 0),
        f"{resumen.get('margen_pct', 0):.1f}%",
        f"{resumen.get('ratio_compras_ventas_pct', 0):.1f}%",
        resumen.get("stock_actual_total", 0),
    ]
    for col_idx, val in enumerate(kpi_vals, 1):
        cell = ws.cell(row=6, column=col_idx, value=val)
        cell.font = BOLD_FONT
        cell.border = THIN_BORDER
        if col_idx in (3, 5, 6):
            cell.number_format = CURRENCY_FMT
            cell.alignment = Alignment(horizontal="right")
        elif col_idx in (2, 4, 9):
            cell.number_format = "#,##0.00"
            cell.alignment = Alignment(horizontal="right")
        else:
            cell.alignment = Alignment(horizontal="center")

    ws.cell(row=8, column=1, value="DETALLE POR PRODUCTO").font = BOLD_FONT
    headers = [
        "#", "SKU", "Producto", "Categoría", "Unidad",
        "Cant. Comprada", "Monto Comprado", "Cant. Vendida", "Monto Vendido",
        "Utilidad Bruta", "Margen %", "Stock Actual",
    ]
    for col_idx, h in enumerate(headers, 1):
        cell = ws.cell(row=9, column=col_idx, value=h)
        cell.font = HEADER_FONT
        cell.fill = PatternFill(start_color="334155", end_color="334155", fill_type="solid")
        cell.alignment = Alignment(horizontal="center")

    productos = report_data.get("productos", [])
    for idx, p in enumerate(productos, 1):
        row_num = 9 + idx
        vals = [
            idx,
            p.get("sku", "—"),
            p.get("nombre", "—"),
            p.get("categoria", "SIN CATEGORÍA"),
            p.get("unidad_medida", "UN"),
            p.get("qty_comprada", 0),
            p.get("monto_comprado", 0),
            p.get("qty_vendida", 0),
            p.get("monto_vendido", 0),
            p.get("utilidad_bruta", 0),
            f"{p.get('margen_pct', 0):.1f}%",
            p.get("stock_actual", 0),
        ]
        for col_idx, val in enumerate(vals, 1):
            cell = ws.cell(row=row_num, column=col_idx, value=val)
            cell.font = DATA_FONT
            cell.border = THIN_BORDER
            if col_idx in (7, 9, 10):
                cell.number_format = CURRENCY_FMT
                cell.alignment = Alignment(horizontal="right")
            elif col_idx in (6, 8, 12):
                cell.number_format = "#,##0.00"
                cell.alignment = Alignment(horizontal="right")
            elif col_idx in (1, 2, 5, 11):
                cell.alignment = Alignment(horizontal="center")

    if productos:
        tot_row = 10 + len(productos)
        ws.cell(row=tot_row, column=3, value="TOTALES CONSOLIDADOS").font = BOLD_FONT
        for col_idx, val, fmt in [
            (6, resumen.get("total_qty_comprada", 0), "#,##0.00"),
            (7, resumen.get("total_compras", 0), CURRENCY_FMT),
            (8, resumen.get("total_qty_vendida", 0), "#,##0.00"),
            (9, resumen.get("total_ventas", 0), CURRENCY_FMT),
            (10, resumen.get("utilidad_bruta", 0), CURRENCY_FMT),
            (12, resumen.get("stock_actual_total", 0), "#,##0.00"),
        ]:
            c = ws.cell(row=tot_row, column=col_idx, value=val)
            c.font = BOLD_FONT
            c.number_format = fmt
            c.alignment = Alignment(horizontal="right")

    _auto_width(ws)

    ws_cat = wb.create_sheet(title="Resumen por Categoría")
    _write_title(ws_cat, "Desglose por Categoría Incluida", fecha_desde, fecha_hasta)
    cat_headers = ["#", "Categoría", "SKUs", "Cant. Comprada", "Monto Comprado", "Cant. Vendida", "Monto Vendido", "Utilidad Bruta", "Margen %", "Ratio C/V %", "Stock Actual"]
    for col_idx, h in enumerate(cat_headers, 1):
        cell = ws_cat.cell(row=4, column=col_idx, value=h)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center")

    for idx, c in enumerate(report_data.get("categorias", []), 1):
        row_num = 4 + idx
        vals = [
            idx,
            c.get("categoria", "SIN CATEGORÍA"),
            c.get("skus", 0),
            c.get("qty_comprada", 0),
            c.get("monto_comprado", 0),
            c.get("qty_vendida", 0),
            c.get("monto_vendido", 0),
            c.get("utilidad_bruta", 0),
            f"{c.get('margen_pct', 0):.1f}%",
            f"{c.get('ratio_cv_pct', 0):.1f}%",
            c.get("stock_actual", 0),
        ]
        for col_idx, val in enumerate(vals, 1):
            cell = ws_cat.cell(row=row_num, column=col_idx, value=val)
            cell.font = DATA_FONT
            cell.border = THIN_BORDER
            if col_idx in (5, 7, 8):
                cell.number_format = CURRENCY_FMT
                cell.alignment = Alignment(horizontal="right")
            elif col_idx in (4, 6, 11):
                cell.number_format = "#,##0.00"
                cell.alignment = Alignment(horizontal="right")
            elif col_idx in (1, 3, 9, 10):
                cell.alignment = Alignment(horizontal="center")

    _auto_width(ws_cat)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_card_sales_by_issuer(
    data: dict,
    fecha_desde: Optional[date] = None,
    fecha_hasta: Optional[date] = None,
    company_info: Optional[dict] = None,
) -> bytes:
    """Exporta ventas con Tarjetas y QR por Banco / Entidad Emisora a Excel (.xlsx)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen por Emisor"

    razon_social = company_info.get("razon_social", "Extra Supermercado Mayorista") if company_info else "Extra Supermercado Mayorista"
    ruc = company_info.get("ruc", "80150377-9") if company_info else "80150377-9"
    f_desde = fecha_desde.strftime("%d/%m/%Y") if fecha_desde else "Inicio"
    f_hasta = fecha_hasta.strftime("%d/%m/%Y") if fecha_hasta else "Hoy"

    ws.cell(row=1, column=1, value=f"{razon_social} · RUC {ruc}").font = SUBTITLE_FONT
    ws.cell(row=2, column=1, value=f"VENTAS CON TARJETAS Y QR POR BANCO / EMISOR ({f_desde} al {f_hasta})").font = TITLE_FONT
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=8)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=8)

    res = data.get("resumen", {})
    ws.cell(
        row=3,
        column=1,
        value=f"Total Cobrado: {res.get('total_monto', 0):,.0f}  |  Operaciones: {res.get('total_operaciones', 0):,}  |  Crédito: {res.get('total_credito', 0):,.0f}  |  Débito: {res.get('total_debito', 0):,.0f}  |  QR: {res.get('total_qr', 0):,.0f}".replace(",", "."),
    ).font = BOLD_FONT
    ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=8)

    headers = ["#", "Banco / Entidad Emisora", "Operaciones", "Tarjeta Crédito", "Tarjeta Débito", "QR", "Total Cobrado", "Participación %"]
    start_row = 5
    for col_idx, h in enumerate(headers, 1):
        c = ws.cell(row=start_row, column=col_idx, value=h)
        c.font = HEADER_FONT
        c.fill = HEADER_FILL
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = THIN_BORDER

    emisores = data.get("emisores", [])
    for idx, em in enumerate(emisores, 1):
        r = start_row + idx
        vals = [
            idx,
            em["banco_emisor"],
            em["operaciones"],
            em["monto_credito"],
            em["monto_debito"],
            em["monto_qr"],
            em["total"],
            f"{em['participacion_pct']:.1f}%",
        ]
        for col_idx, val in enumerate(vals, 1):
            c = ws.cell(row=r, column=col_idx, value=val)
            c.font = DATA_FONT
            c.border = THIN_BORDER
            if col_idx in (4, 5, 6, 7):
                c.number_format = CURRENCY_FMT
                c.alignment = Alignment(horizontal="right")
            elif col_idx in (1, 3, 8):
                c.alignment = Alignment(horizontal="center")

    tot_row = start_row + len(emisores) + 1
    tot_vals = ["", "TOTALES", res.get("total_operaciones", 0), res.get("total_credito", 0), res.get("total_debito", 0), res.get("total_qr", 0), res.get("total_monto", 0), "100.0%"]
    for col_idx, val in enumerate(tot_vals, 1):
        c = ws.cell(row=tot_row, column=col_idx, value=val)
        c.font = BOLD_FONT
        c.border = THIN_BORDER
        if col_idx in (4, 5, 6, 7):
            c.number_format = CURRENCY_FMT
            c.alignment = Alignment(horizontal="right")
        elif col_idx in (3, 8):
            c.alignment = Alignment(horizontal="center")
    _auto_width(ws)

    # Hoja 2: Detalle por Producto de Tarjeta
    ws_det = wb.create_sheet("Detalle por Tarjeta")
    ws_det.cell(row=1, column=1, value=f"DETALLE POR PRODUCTO DE TARJETA / QR ({f_desde} al {f_hasta})").font = TITLE_FONT
    ws_det.merge_cells(start_row=1, start_column=1, end_row=1, end_column=7)
    det_headers = ["Banco / Emisor", "Tarjeta / Producto (POS)", "Modalidad", "Procesadora", "Operaciones", "Total Cobrado", "% dentro del Banco"]
    for col_idx, h in enumerate(det_headers, 1):
        c = ws_det.cell(row=3, column=col_idx, value=h)
        c.font = HEADER_FONT
        c.fill = HEADER_FILL
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = THIN_BORDER

    row_cursor = 4
    for em in emisores:
        for p in em.get("productos", []):
            vals = [
                em["banco_emisor"],
                p["nombre_tarjeta"],
                p["modalidad"].upper(),
                p["proveedor"].upper(),
                p["operaciones"],
                p["total"],
                f"{p['participacion_pct']:.1f}%",
            ]
            for col_idx, val in enumerate(vals, 1):
                c = ws_det.cell(row=row_cursor, column=col_idx, value=val)
                c.font = DATA_FONT
                c.border = THIN_BORDER
                if col_idx == 6:
                    c.number_format = CURRENCY_FMT
                    c.alignment = Alignment(horizontal="right")
                elif col_idx in (3, 4, 5, 7):
                    c.alignment = Alignment(horizontal="center")
            row_cursor += 1
    _auto_width(ws_det)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


