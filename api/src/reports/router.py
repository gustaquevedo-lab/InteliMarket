"""Reports router — async endpoints for all report types

Fase 1 del overhaul de Reportes Financieros: el modulo entero no filtraba
por company_id (0 ocurrencias en 1.520 lineas) -- cada numero se calculaba
sobre TODA la base de datos, mezclando empresas distintas. Ahora company_id
se deriva del usuario autenticado (Depends(require_auth)), no de un query
param que cualquiera podria falsificar.
"""

import io
import uuid
from typing import Literal
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from datetime import date, timedelta
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.rbac.deps import require_permission
from api.src.sales_orders.permisos import CONTROL_ESTRICTO, regla_empresa
from api.src.reports import comercial, service, export_service, pdf_reports

from api.src.common.company import datos_empresa

router = APIRouter(prefix="/api/reports", tags=["reports"])


async def _get_company_info(db: AsyncSession, company_id: str) -> dict:
    return await datos_empresa(db, company_id)


async def _rango_fiscal(db: AsyncSession, company_id, desde: date | None, hasta: date | None) -> tuple[date | None, date | None]:
    """Los libros van factura por factura: sin fechas eran 20 años de ventas, más filas que las que admite Excel, y la API quedaba
    trabada minutos. Sin fechas, el mes en curso; como máximo un año."""
    if not await regla_empresa(db, company_id, CONTROL_ESTRICTO):
        return desde, hasta
    hasta = hasta or max(date.today(), desde or date.min)
    desde = desde or hasta.replace(day=1)
    if hasta - desde > timedelta(days=366):
        raise HTTPException(status_code=400, detail="Elegí un período de hasta un año.")
    return desde, hasta


def _pdf_response(pdf_bytes: bytes, filename: str) -> StreamingResponse:
    return StreamingResponse(
        iter([pdf_bytes]),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={filename}", "Content-Length": str(len(pdf_bytes))},
    )


def _excel_response(data: bytes, filename: str):
    headers = {"Content-Disposition": f"attachment; filename={filename}"}
    return StreamingResponse(io.BytesIO(data), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers=headers)


def _zip_response(data: bytes, filename: str):
    headers = {"Content-Disposition": f"attachment; filename={filename}", "Content-Length": str(len(data))}
    return StreamingResponse(io.BytesIO(data), media_type="application/zip", headers=headers)



@router.get("/sales/summary")
async def sales_summary(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), branch_id: str | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_sales_summary(db, user["company_id"], fecha_desde, fecha_hasta, branch_id)


@router.get("/sales/by-period")
async def sales_by_period(agrupar_por: str = Query("dia", pattern="^(hora|dia|semana|mes)$"), fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), branch_id: str | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_sales_by_period(db, user["company_id"], agrupar_por, fecha_desde, fecha_hasta, branch_id)

@router.get("/sales/chart-comparison")
async def sales_chart_comparison(
    agrupar_por: str = Query("dia", pattern="^(hora|dia|semana|mes)$"),
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    return await service.get_chart_comparison(db, user["company_id"], agrupar_por, fecha_desde, fecha_hasta)


@router.get("/sales/executive-profitability")
async def sales_executive_profitability(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    branch_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    return await service.get_executive_sales_profitability(db, user["company_id"], fecha_desde, fecha_hasta, branch_id)


@router.get("/sales/by-category")
async def sales_by_category(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_sales_by_category(db, user["company_id"], fecha_desde, fecha_hasta)


@router.get("/sales/by-payment-method")
async def sales_by_payment_method(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_sales_by_payment_method(db, user["company_id"], fecha_desde, fecha_hasta)


@router.get("/expenses/by-category")
async def expenses_by_category(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_expenses_by_category(db, user["company_id"], fecha_desde, fecha_hasta)


@router.get("/sales/margin-summary")
async def sales_margin_summary(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_margin_summary(db, user["company_id"], fecha_desde, fecha_hasta)


@router.get("/sales/by-product")
async def sales_by_product(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), limit: int = Query(50, le=200), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_sales_by_product(db, user["company_id"], fecha_desde, fecha_hasta, limit)


@router.get("/sales/by-supplier")
async def sales_by_supplier(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    limit: int | None = Query(None),
    supplier_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    return await service.get_sales_by_supplier(db, user["company_id"], fecha_desde, fecha_hasta, limit, supplier_id)


@router.get("/sales/by-supplier/products")
async def sales_by_supplier_products(
    supplier_id: str = Query(...),
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    limit: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    return await service.get_sales_by_supplier_products(db, user["company_id"], supplier_id, fecha_desde, fecha_hasta, limit)


@router.get("/sales/by-client")
async def sales_by_client(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_sales_by_client(db, user["company_id"], fecha_desde, fecha_hasta)


@router.get("/inventory/summary")
async def inventory_summary(warehouse_id: int | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_inventory_summary(db, user["company_id"], warehouse_id)


@router.get("/inventory/detail")
async def inventory_detail(warehouse_id: int | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_inventory_detail(db, user["company_id"], warehouse_id)


@router.get("/inventory/rotation")
async def inventory_rotation(supplier_id: str | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_inventory_rotation(db, user["company_id"], supplier_id)


@router.get("/fiscal/book")
async def fiscal_book(tipo_libro: str = Query("ventas", pattern="^(ventas|compras)$"), fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth), _=Depends(require_permission("reports:fiscal"))):
    fecha_desde, fecha_hasta = await _rango_fiscal(db, user["company_id"], fecha_desde, fecha_hasta)
    return await service.get_fiscal_book(db, user["company_id"], tipo_libro, fecha_desde, fecha_hasta)


@router.get("/fiscal/summary")
async def fiscal_summary(tipo_libro: str = Query("ventas", pattern="^(ventas|compras)$"), fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth), _=Depends(require_permission("reports:fiscal"))):
    fecha_desde, fecha_hasta = await _rango_fiscal(db, user["company_id"], fecha_desde, fecha_hasta)
    return await service.get_fiscal_summary(db, user["company_id"], tipo_libro, fecha_desde, fecha_hasta)


@router.get("/fiscal/rg90/ventas")
async def fiscal_rg90_ventas(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    punto_emision: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    fecha_desde, fecha_hasta = await _rango_fiscal(db, user["company_id"], fecha_desde, fecha_hasta)
    return await service.get_fiscal_rg90_ventas(db, user["company_id"], fecha_desde, fecha_hasta, punto_emision)



@router.get("/financial/summary")
async def financial_summary(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_financial_summary(db, user["company_id"], fecha_desde, fecha_hasta)


@router.get("/financial/by-day")
async def financial_by_day(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_financial_by_day(db, user["company_id"], fecha_desde, fecha_hasta)


@router.get("/inventory/fifo")
async def inventory_fifo(product_id: str | None = Query(None), warehouse_id: str | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_fifo_costing(db, user["company_id"], product_id, warehouse_id)


@router.get("/inventory/lifo")
async def inventory_lifo(product_id: str | None = Query(None), warehouse_id: str | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_lifo_costing(db, user["company_id"], product_id, warehouse_id)


@router.get("/inventory/cost-comparison")
async def inventory_cost_comparison(product_id: str | None = Query(None), warehouse_id: str | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_cost_comparison(db, user["company_id"], product_id, warehouse_id)


async def _valorizado(db, company_id, warehouse_id, supplier_id, fecha_corte):
    try:
        return await service.get_inventory_valuation(db, company_id, warehouse_id, supplier_id, fecha_corte)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/inventory/valuation")
async def inventory_valuation(
    warehouse_id: str | None = Query(None),
    supplier_id: str | None = Query(None),
    fecha_corte: date | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    return await _valorizado(db, user["company_id"], warehouse_id, supplier_id, fecha_corte)


# ==================== EXPORT ENDPOINTS ====================

@router.get("/export/sales-summary")
async def export_sales_summary(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    summary = await service.get_sales_summary(db, user["company_id"], fecha_desde, fecha_hasta)
    data = export_service.export_sales_summary(summary, fecha_desde, fecha_hasta)
    return _excel_response(data, "resumen_ventas.xlsx")


@router.get("/export/sales-by-period")
async def export_sales_by_period(agrupar_por: str = Query("dia", pattern="^(hora|dia|semana|mes)$"), fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    data = await service.get_sales_by_period(db, user["company_id"], agrupar_por, fecha_desde, fecha_hasta)
    xlsx = export_service.export_sales_by_period(data, fecha_desde, fecha_hasta)
    return _excel_response(xlsx, "ventas_por_periodo.xlsx")


@router.get("/export/sales-by-category")
async def export_sales_by_category(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    data = await service.get_sales_by_category(db, user["company_id"], fecha_desde, fecha_hasta)
    xlsx = export_service.export_sales_by_category(data, fecha_desde, fecha_hasta)
    return _excel_response(xlsx, "ventas_por_categoria.xlsx")


@router.get("/export/sales-by-product")
async def export_sales_by_product(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), limit: int = Query(100, le=500), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    data = await service.get_sales_by_product(db, user["company_id"], fecha_desde, fecha_hasta, limit)
    xlsx = export_service.export_sales_by_product(data, fecha_desde, fecha_hasta)
    return _excel_response(xlsx, "top_productos.xlsx")


@router.get("/export/sales-by-supplier.xlsx")
async def export_sales_by_supplier_xlsx(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    limit: int | None = Query(None),
    supplier_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    company_id = user["company_id"]
    if supplier_id and supplier_id != "todos":
        sup_data = await service.get_sales_by_supplier(db, company_id, fecha_desde, fecha_hasta, limit=1, supplier_id=supplier_id)
        supplier_info = sup_data[0] if sup_data else {"proveedor": "Proveedor", "ruc": "—"}
        product_items = await service.get_sales_by_supplier_products(db, company_id, supplier_id, fecha_desde, fecha_hasta, limit=limit)
        xlsx = export_service.export_sales_by_supplier(sup_data, fecha_desde, fecha_hasta, supplier_info=supplier_info, product_items=product_items)
        safe_name = "".join(c for c in supplier_info.get("proveedor", "proveedor") if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_")
        filename = f"ventas_proveedor_{safe_name}_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.xlsx"
    else:
        data = await service.get_sales_by_supplier(db, company_id, fecha_desde, fecha_hasta, limit)
        xlsx = export_service.export_sales_by_supplier(data, fecha_desde, fecha_hasta)
        filename = f"ventas_por_proveedor_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.xlsx"

    return _excel_response(xlsx, filename)


@router.get("/export/sales-by-supplier.pdf")
async def export_sales_by_supplier_pdf(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    limit: int | None = Query(None),
    supplier_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    company_id = user["company_id"]
    company = await _get_company_info(db, company_id)
    generated_by = user.get("user_nombre") or user.get("user_email") or "Auditoría Interna"

    if supplier_id and supplier_id != "todos":
        sup_data = await service.get_sales_by_supplier(db, company_id, fecha_desde, fecha_hasta, limit=1, supplier_id=supplier_id)
        supplier_info = sup_data[0] if sup_data else {"proveedor": "Proveedor", "ruc": "—"}
        product_items = await service.get_sales_by_supplier_products(db, company_id, supplier_id, fecha_desde, fecha_hasta, limit=limit)
        pdf_bytes = pdf_reports.generate_sales_by_supplier_pdf(
            company, sup_data, fecha_desde, fecha_hasta, generated_by,
            supplier_info=supplier_info, product_items=product_items
        )
        safe_name = "".join(c for c in supplier_info.get("proveedor", "proveedor") if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_")
        filename = f"ventas_proveedor_{safe_name}_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.pdf"
    else:
        data = await service.get_sales_by_supplier(db, company_id, fecha_desde, fecha_hasta, limit)
        pdf_bytes = pdf_reports.generate_sales_by_supplier_pdf(company, data, fecha_desde, fecha_hasta, generated_by)
        filename = f"ventas_por_proveedor_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.pdf"

    return _pdf_response(pdf_bytes, filename)


@router.get("/export/sales-by-client")
async def export_sales_by_client(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    data = await service.get_sales_by_client(db, user["company_id"], fecha_desde, fecha_hasta)
    xlsx = export_service.export_sales_by_client(data, fecha_desde, fecha_hasta)
    return _excel_response(xlsx, "ventas_por_cliente.xlsx")


@router.get("/export/inventory")
async def export_inventory(warehouse_id: int | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    summary = await service.get_inventory_summary(db, user["company_id"], warehouse_id)
    detail = await service.get_inventory_detail(db, user["company_id"], warehouse_id)
    xlsx = export_service.export_inventory_summary(summary, detail)
    return _excel_response(xlsx, "inventario.xlsx")


@router.get("/export/inventory-rotation")
async def export_inventory_rotation(supplier_id: str | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    data = await service.get_inventory_rotation(db, user["company_id"], supplier_id)
    xlsx = export_service.export_inventory_rotation(data)
    return _excel_response(xlsx, "rotacion_inventario.xlsx")


@router.get("/export/inventory-valuation.pdf")
async def export_inventory_valuation_pdf(
    warehouse_id: str | None = Query(None),
    supplier_id: str | None = Query(None),
    fecha_corte: date | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    company_id = user["company_id"]
    data = await _valorizado(db, company_id, warehouse_id, supplier_id, fecha_corte)
    company = await _get_company_info(db, company_id)
    generated_by = user.get("user_nombre") or user.get("user_email") or "Auditoría de Stock"
    pdf_bytes = pdf_reports.generate_inventory_valuation_pdf(company, data, fecha_corte, generated_by)
    return _pdf_response(pdf_bytes, f"stock_valorizado_{fecha_corte or 'actual'}.pdf")


@router.get("/export/inventory-valuation.xlsx")
async def export_inventory_valuation_xlsx(
    warehouse_id: str | None = Query(None),
    supplier_id: str | None = Query(None),
    fecha_corte: date | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    company_id = user["company_id"]
    data = await _valorizado(db, company_id, warehouse_id, supplier_id, fecha_corte)
    xlsx_bytes = export_service.export_inventory_valuation_xlsx(data, fecha_corte)
    return _excel_response(xlsx_bytes, f"stock_valorizado_{fecha_corte or 'actual'}.xlsx")



@router.get("/export/fiscal-book")
async def export_fiscal_book(tipo_libro: str = Query("ventas", pattern="^(ventas|compras)$"), fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    fecha_desde, fecha_hasta = await _rango_fiscal(db, user["company_id"], fecha_desde, fecha_hasta)
    data = await service.get_fiscal_book(db, user["company_id"], tipo_libro, fecha_desde, fecha_hasta)
    xlsx = export_service.export_fiscal_book(data, tipo_libro, fecha_desde, fecha_hasta)
    return _excel_response(xlsx, f"libro_{tipo_libro}.xlsx")


@router.get("/export/rg90/ventas.xlsx")
async def export_rg90_ventas_xlsx(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    punto_emision: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    fecha_desde, fecha_hasta = await _rango_fiscal(db, user["company_id"], fecha_desde, fecha_hasta)
    data = await service.get_fiscal_rg90_ventas(db, user["company_id"], fecha_desde, fecha_hasta, punto_emision)
    data["company"] = await _get_company_info(db, user["company_id"])
    xlsx = export_service.export_fiscal_rg90_ventas_xlsx(data)
    desde_str = str(fecha_desde or "inicio")
    hasta_str = str(fecha_hasta or "hoy")
    filename = f"libro_ventas_rg90_{desde_str}_{hasta_str}.xlsx"
    return _excel_response(xlsx, filename)


@router.get("/export/rg90/ventas.zip")
async def export_rg90_ventas_zip(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    punto_emision: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    fecha_desde, fecha_hasta = await _rango_fiscal(db, user["company_id"], fecha_desde, fecha_hasta)
    data = await service.get_fiscal_rg90_ventas(db, user["company_id"], fecha_desde, fecha_hasta, punto_emision)
    data["company"] = await _get_company_info(db, user["company_id"])
    zip_bytes, zip_filename = export_service.export_fiscal_rg90_ventas_zip(data)
    return _zip_response(zip_bytes, zip_filename)



@router.get("/export/financial")
async def export_financial(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    summary = await service.get_financial_summary(db, user["company_id"], fecha_desde, fecha_hasta)
    by_day = await service.get_financial_by_day(db, user["company_id"], fecha_desde, fecha_hasta)
    xlsx = export_service.export_financial_summary(summary, by_day, fecha_desde, fecha_hasta)
    return _excel_response(xlsx, "resumen_financiero.xlsx")


@router.get("/export/fifo")
async def export_fifo(product_id: str | None = Query(None), warehouse_id: str | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    data = await service.get_fifo_costing(db, user["company_id"], product_id, warehouse_id)
    xlsx = export_service.export_fifo_costing(data)
    return _excel_response(xlsx, "costeo_fifo.xlsx")


@router.get("/export/lifo")
async def export_lifo(product_id: str | None = Query(None), warehouse_id: str | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    data = await service.get_lifo_costing(db, user["company_id"], product_id, warehouse_id)
    xlsx = export_service.export_lifo_costing(data)
    return _excel_response(xlsx, "costeo_lifo.xlsx")


@router.get("/export/cost-comparison")
async def export_cost_comparison(product_id: str | None = Query(None), warehouse_id: str | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    data = await service.get_cost_comparison(db, user["company_id"], product_id, warehouse_id)
    xlsx = export_service.export_cost_comparison(data)
    return _excel_response(xlsx, "comparacion_costos.xlsx")


# ==================== REPORTES FINANCIEROS IMPRIMIBLES (Fase 2) ====================
# Estado de Resultados reusa el motor de datos de Gerencial (ventas + costo +
# gastos reales de caja chica) y la plantilla PDF ya construida en
# Contabilidad Integrada -- no se reinventa un tercer calculo de P&L.
# Flujo de Caja reusa el motor real de proyeccion ya construido para
# Cuentas por Pagar (financial.service._compute_daily_cash_flow).

@router.get("/export/pnl.pdf")
async def export_pnl_pdf(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    from api.src.gerencial.service import get_pnl_data
    from api.src.integrated_finance.pdf_reports import generate_pnl_pdf

    company_id = user["company_id"]
    pnl = await get_pnl_data(db, company_id, fecha_desde, fecha_hasta)
    company = await _get_company_info(db, company_id)
    generated_by = user.get("user_nombre") or user.get("user_email") or "Sistema"
    pdf_bytes = generate_pnl_pdf(company, pnl, generated_by)
    return _pdf_response(pdf_bytes, "estado_de_resultados.pdf")


@router.get("/export/cash-flow.pdf")
async def export_cash_flow_pdf(dias: int = Query(30, ge=7, le=180), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    from api.src.financial.service import _compute_daily_cash_flow

    company_id = user["company_id"]
    dias_calc = await _compute_daily_cash_flow(db, company_id, dias)
    company = await _get_company_info(db, company_id)
    generated_by = user.get("user_nombre") or user.get("user_email") or "Sistema"
    pdf_bytes = pdf_reports.generate_cash_flow_pdf(company, dias_calc, dias, generated_by)
    return _pdf_response(pdf_bytes, "flujo_de_caja.pdf")


@router.get("/export/sales-executive.pdf")
async def export_sales_executive_pdf(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    branch_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    company_id = user["company_id"]
    data = await service.get_executive_sales_profitability(db, company_id, fecha_desde, fecha_hasta, branch_id)
    company = await _get_company_info(db, company_id)
    generated_by = user.get("user_nombre") or user.get("user_email") or "Auditoría Interna"
    pdf_bytes = pdf_reports.generate_sales_executive_pdf(company, data, fecha_desde, fecha_hasta, generated_by)
    return _pdf_response(pdf_bytes, f"informe_ventas_utilidad_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.pdf")


@router.get("/export/sales-executive.xlsx")
async def export_sales_executive_xlsx(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    branch_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    company_id = user["company_id"]
    data = await service.get_executive_sales_profitability(db, company_id, fecha_desde, fecha_hasta, branch_id)
    company = await _get_company_info(db, company_id)
    xlsx_bytes = export_service.export_sales_executive_xlsx(data, fecha_desde, fecha_hasta, company)
    return _excel_response(xlsx_bytes, f"informe_ventas_utilidad_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.xlsx")


@router.get("/sales/detailed-day")
async def sales_detailed_day(
    fecha: date = Query(...),
    categoria_id: str | None = Query(None),
    search: str | None = Query(None),
    branch_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_sales_detailed_day(
        db, user["company_id"], fecha, categoria_id, search, branch_id
    )


@router.get("/sales/daily-consolidation")
async def sales_daily_consolidation(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    branch_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_sales_daily_consolidation(
        db, user["company_id"], fecha_desde, fecha_hasta, branch_id
    )


@router.get("/export/sales-detailed-day.xlsx")
async def export_sales_detailed_day_xlsx(
    fecha: date = Query(...),
    categoria_id: str | None = Query(None),
    search: str | None = Query(None),
    branch_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    company_id = user["company_id"]
    data = await service.get_sales_detailed_day(db, company_id, fecha, categoria_id, search, branch_id)
    company = await _get_company_info(db, company_id)
    xlsx_bytes = export_service.export_sales_detailed_day(data, fecha, company)
    filename = f"ventas_detalladas_{fecha.strftime('%Y%m%d')}.xlsx"
    return _excel_response(xlsx_bytes, filename)


@router.get("/export/sales-detailed-day.pdf")
async def export_sales_detailed_day_pdf(
    fecha: date = Query(...),
    categoria_id: str | None = Query(None),
    search: str | None = Query(None),
    branch_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    company_id = user["company_id"]
    data = await service.get_sales_detailed_day(db, company_id, fecha, categoria_id, search, branch_id)
    company = await _get_company_info(db, company_id)
    generated_by = user.get("user_nombre") or user.get("user_email") or "Auditoría Interna"
    pdf_bytes = pdf_reports.generate_sales_detailed_day_pdf(company, data, fecha, generated_by)
    filename = f"ventas_detalladas_{fecha.strftime('%Y%m%d')}.pdf"
    return _pdf_response(pdf_bytes, filename)


@router.get("/export/sales-daily-consolidation.xlsx")
async def export_sales_daily_consolidation_xlsx(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    branch_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    company_id = user["company_id"]
    data = await service.get_sales_daily_consolidation(db, company_id, fecha_desde, fecha_hasta, branch_id)
    company = await _get_company_info(db, company_id)
    xlsx_bytes = export_service.export_sales_daily_consolidation(data, fecha_desde, fecha_hasta, company)
    filename = f"consolidado_diario_ventas_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.xlsx"
    return _excel_response(xlsx_bytes, filename)


@router.get("/export/sales-daily-consolidation.pdf")
async def export_sales_daily_consolidation_pdf(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    branch_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    company_id = user["company_id"]
    data = await service.get_sales_daily_consolidation(db, company_id, fecha_desde, fecha_hasta, branch_id)
    company = await _get_company_info(db, company_id)
    generated_by = user.get("user_nombre") or user.get("user_email") or "Auditoría Interna"
    pdf_bytes = pdf_reports.generate_sales_daily_consolidation_pdf(company, data, fecha_desde, fecha_hasta, generated_by)
    filename = f"consolidado_diario_ventas_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.pdf"
    return _pdf_response(pdf_bytes, filename)


@router.get("/comercial/{cual}")
async def informe_comercial(
    cual: Literal["descuentos", "sin_compra", "dias_stock", "stock_kardex", "sin_movimiento", "detalle"],
    fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None),
    por: Literal["vendedor", "cliente", "actividad", "nota"] = "vendedor", dias: int = Query(30, ge=1, le=3650),
    supplier_id: uuid.UUID | None = None, warehouse_id: uuid.UUID | None = None, fmt: Literal["json", "xlsx"] = "json",
    db: AsyncSession = Depends(get_db), user=Depends(require_permission("reports:view")),
):
    """Descuentos dados, clientes sin compra y días de stock (08-25, 08-26)."""
    if fecha_desde and fecha_hasta and not timedelta(0) <= fecha_hasta - fecha_desde <= timedelta(days=366):
        raise HTTPException(status_code=400, detail="Elegí un período de hasta un año.")
    if cual == "detalle" and fecha_desde and (fecha_hasta or comercial.hoy_py()) - fecha_desde > timedelta(days=31):
        raise HTTPException(status_code=400, detail="El detalle se pide de a un mes: son decenas de miles de renglones.")
    inf = await comercial.informe(db, user["company_id"], cual, fecha_desde, fecha_hasta, por, dias, supplier_id, warehouse_id, 300 if fmt == "json" else None)
    return inf if fmt == "json" else _excel_response(await run_in_threadpool(comercial.a_excel, inf), f"{cual}.xlsx")


@router.post("/comercial/sin_movimiento/inactivar")
async def inactivar_sin_movimiento(
    ids: list[uuid.UUID] = Body(min_length=1, max_length=5000, embed=True), dias: int = Body(300, ge=30, le=3650, embed=True),
    db: AsyncSession = Depends(get_db), user=Depends(require_permission("products:write")),
):
    """06-19: inactiva los productos elegidos del listado, salvo los que ya no cumplan la condición."""
    return {"inactivados": await comercial.inactivar(db, user["company_id"], ids, dias), "pedidos": len(ids)}
