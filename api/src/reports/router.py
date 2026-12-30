"""Reports router — async endpoints for all report types

Fase 1 del overhaul de Reportes Financieros: el modulo entero no filtraba
por company_id (0 ocurrencias en 1.520 lineas) -- cada numero se calculaba
sobre TODA la base de datos, mezclando empresas distintas. Ahora company_id
se deriva del usuario autenticado (Depends(require_auth)), no de un query
param que cualquiera podria falsificar.
"""

import io
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from datetime import date
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.rbac.deps import require_permission
from api.src.reports import service, export_service, pdf_reports

router = APIRouter(prefix="/api/reports", tags=["reports"])


async def _get_company_info(db: AsyncSession, company_id: str) -> dict:
    from api.src.companies.service import get_canonical_company_info
    return await get_canonical_company_info(db, company_id)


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


@router.get("/sales/by-section")
async def sales_by_section(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_sales_by_section(db, user["company_id"], fecha_desde, fecha_hasta)


@router.get("/sales/by-section/{section_key}/categories")
async def sales_by_section_categories(section_key: str, fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_sales_by_section_categories(db, user["company_id"], section_key, fecha_desde, fecha_hasta)


@router.get("/sales/by-category-detail/{category_key}/products")
async def sales_by_category_products(category_key: str, fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_sales_by_category_products(db, user["company_id"], category_key, fecha_desde, fecha_hasta)


@router.get("/sales/by-payment-method")
async def sales_by_payment_method(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_sales_by_payment_method(db, user["company_id"], fecha_desde, fecha_hasta)


@router.get("/expenses/by-category")
async def expenses_by_category(fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    return await service.get_expenses_by_category(db, user["company_id"], fecha_desde, fecha_hasta)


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


@router.get("/sales/by-supplier/payments-summary")
async def sales_by_supplier_payments_summary(
    supplier_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    return await service.get_supplier_payments_summary(db, user["company_id"], supplier_id)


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
    return await service.get_fiscal_book(db, user["company_id"], tipo_libro, fecha_desde, fecha_hasta)


@router.get("/fiscal/summary")
async def fiscal_summary(tipo_libro: str = Query("ventas", pattern="^(ventas|compras)$"), fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth), _=Depends(require_permission("reports:fiscal"))):
    return await service.get_fiscal_summary(db, user["company_id"], tipo_libro, fecha_desde, fecha_hasta)


@router.get("/fiscal/rg90/ventas")
async def fiscal_rg90_ventas(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    punto_emision: str | None = Query(None),
    exclude_affected_br: bool = Query(False),
    exclude_out_of_range: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_fiscal_rg90_ventas(
        db,
        user["company_id"],
        fecha_desde,
        fecha_hasta,
        punto_emision,
        exclude_affected_br=exclude_affected_br,
        exclude_out_of_range=exclude_out_of_range,
    )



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


@router.get("/inventory/valuation")
async def inventory_valuation(
    warehouse_id: str | None = Query(None),
    supplier_id: str | None = Query(None),
    fecha_corte: date | None = Query(None),
    section_id: str | None = Query(None),
    category_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    return await service.get_inventory_valuation(
        db, user["company_id"], warehouse_id, supplier_id, fecha_corte, section_id, category_id
    )


@router.get("/inventory/supplier-analysis")
async def inventory_supplier_analysis(
    supplier_id: str | None = Query(None),
    warehouse_id: str | None = Query(None),
    fecha_corte: date | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Análisis objetivo por proveedor: productos con 0 ventas en últimos 30 días y productos con stock negativo."""
    return await service.get_inventory_supplier_analysis(
        db, user["company_id"], supplier_id, warehouse_id, fecha_corte
    )


@router.get("/purchases-vs-sales")
async def purchases_vs_sales(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    target_ratio_pct: float = Query(70.0, ge=1.0, le=200.0),
    tipo_provision: str = Query("mercaderias", pattern="^(mercaderias|todos|bienes|mixto|servicios)$"),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    return await service.get_purchases_vs_sales_report(
        db, user["company_id"], fecha_desde, fecha_hasta, target_ratio_pct, tipo_provision
    )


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


@router.get("/export/sales-br-suppliers.xlsx")
async def export_sales_br_suppliers_xlsx(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    company_id = user["company_id"]
    f_desde = fecha_desde or date(2026, 8, 1)
    f_hasta = fecha_hasta or date(2026, 9, 30)
    data = await service.get_sales_by_br_suppliers(db, company_id, f_desde, f_hasta)
    xlsx = export_service.export_sales_by_br_suppliers(data, f_desde, f_hasta)
    filename = f"ventas_proveedores_br_{f_desde}_{f_hasta}.xlsx"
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
        payment_info = await service.get_supplier_payments_summary(db, company_id, supplier_id)
        pdf_bytes = pdf_reports.generate_sales_by_supplier_pdf(
            company, sup_data, fecha_desde, fecha_hasta, generated_by,
            supplier_info=supplier_info, product_items=product_items, payment_info=payment_info
        )
        safe_name = "".join(c for c in supplier_info.get("proveedor", "proveedor") if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_")
        filename = f"ventas_proveedor_{safe_name}_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.pdf"
    else:
        data = await service.get_sales_by_supplier(db, company_id, fecha_desde, fecha_hasta, limit)
        pdf_bytes = pdf_reports.generate_sales_by_supplier_pdf(company, data, fecha_desde, fecha_hasta, generated_by)
        filename = f"ventas_por_proveedor_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.pdf"

    return _pdf_response(pdf_bytes, filename)


@router.get("/export/purchases-vs-sales.xlsx")
async def export_purchases_vs_sales_xlsx(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    target_ratio_pct: float = Query(70.0, ge=1.0, le=200.0),
    tipo_provision: str = Query("mercaderias", pattern="^(mercaderias|todos|bienes|mixto|servicios)$"),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    report_data = await service.get_purchases_vs_sales_report(
        db, user["company_id"], fecha_desde, fecha_hasta, target_ratio_pct, tipo_provision
    )
    xlsx = export_service.export_purchases_vs_sales(report_data, fecha_desde, fecha_hasta)
    filename = f"compras_vs_ventas_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.xlsx"
    return _excel_response(xlsx, filename)


@router.get("/export/purchases-vs-sales.pdf")
async def export_purchases_vs_sales_pdf(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    target_ratio_pct: float = Query(70.0, ge=1.0, le=200.0),
    tipo_provision: str = Query("mercaderias", pattern="^(mercaderias|todos|bienes|mixto|servicios)$"),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    company_id = user["company_id"]
    company = await _get_company_info(db, company_id)
    generated_by = user.get("user_nombre") or user.get("user_email") or "Auditoría Interna"
    report_data = await service.get_purchases_vs_sales_report(
        db, company_id, fecha_desde, fecha_hasta, target_ratio_pct, tipo_provision
    )
    pdf_bytes = pdf_reports.generate_purchases_vs_sales_pdf(
        company, report_data, fecha_desde, fecha_hasta, generated_by
    )
    filename = f"compras_vs_ventas_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.pdf"
    return _pdf_response(pdf_bytes, filename)


def _parse_uuid_csv(raw: str | None) -> list[str]:
    if not raw:
        return []
    import uuid as _uuid
    out: list[str] = []
    for part in raw.split(","):
        val = part.strip()
        if not val:
            continue
        try:
            _uuid.UUID(val)
            out.append(val)
        except ValueError:
            continue
    return out


@router.get("/purchases-vs-sales/by-category")
async def purchases_vs_sales_by_category(
    category_ids: str | None = Query(None, description="UUIDs de categorías separados por coma"),
    include_uncategorized: bool = Query(False),
    search: str | None = Query(None),
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_purchases_vs_sales_by_category(
        db,
        user["company_id"],
        category_ids=_parse_uuid_csv(category_ids),
        include_uncategorized=include_uncategorized,
        search=search,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
    )


@router.get("/export/purchases-vs-sales-by-category.xlsx")
async def export_purchases_vs_sales_by_category_xlsx(
    category_ids: str | None = Query(None),
    include_uncategorized: bool = Query(False),
    search: str | None = Query(None),
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    report_data = await service.get_purchases_vs_sales_by_category(
        db,
        user["company_id"],
        category_ids=_parse_uuid_csv(category_ids),
        include_uncategorized=include_uncategorized,
        search=search,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
    )
    xlsx = export_service.export_purchases_vs_sales_by_category(report_data, fecha_desde, fecha_hasta)
    filename = f"compras_vs_ventas_categoria_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.xlsx"
    return _excel_response(xlsx, filename)


@router.get("/export/purchases-vs-sales-by-category.pdf")
async def export_purchases_vs_sales_by_category_pdf(
    category_ids: str | None = Query(None),
    include_uncategorized: bool = Query(False),
    search: str | None = Query(None),
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    company_id = user["company_id"]
    company = await _get_company_info(db, company_id)
    generated_by = user.get("user_nombre") or user.get("user_email") or "Auditoría Interna"
    report_data = await service.get_purchases_vs_sales_by_category(
        db,
        company_id,
        category_ids=_parse_uuid_csv(category_ids),
        include_uncategorized=include_uncategorized,
        search=search,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
    )
    pdf_bytes = pdf_reports.generate_purchases_vs_sales_by_category_pdf(
        company, report_data, fecha_desde, fecha_hasta, generated_by
    )
    filename = f"compras_vs_ventas_categoria_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.pdf"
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
    section_id: str | None = Query(None),
    category_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    company_id = user["company_id"]
    data = await service.get_inventory_valuation(
        db, company_id, warehouse_id, supplier_id, fecha_corte, section_id, category_id
    )
    company = await _get_company_info(db, company_id)
    generated_by = user.get("user_nombre") or user.get("user_email") or "Auditoría de Stock"
    pdf_bytes = pdf_reports.generate_inventory_valuation_pdf(company, data, fecha_corte, generated_by)
    return _pdf_response(pdf_bytes, f"stock_valorizado_{fecha_corte or 'actual'}.pdf")


@router.get("/export/inventory-valuation.xlsx")
async def export_inventory_valuation_xlsx(
    warehouse_id: str | None = Query(None),
    supplier_id: str | None = Query(None),
    fecha_corte: date | None = Query(None),
    section_id: str | None = Query(None),
    category_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth)
):
    company_id = user["company_id"]
    data = await service.get_inventory_valuation(
        db, company_id, warehouse_id, supplier_id, fecha_corte, section_id, category_id
    )
    xlsx_bytes = export_service.export_inventory_valuation_xlsx(data, fecha_corte)
    return _excel_response(xlsx_bytes, f"stock_valorizado_{fecha_corte or 'actual'}.xlsx")



@router.get("/export/fiscal-book")
async def export_fiscal_book(tipo_libro: str = Query("ventas", pattern="^(ventas|compras)$"), fecha_desde: date | None = Query(None), fecha_hasta: date | None = Query(None), db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    data = await service.get_fiscal_book(db, user["company_id"], tipo_libro, fecha_desde, fecha_hasta)
    xlsx = export_service.export_fiscal_book(data, tipo_libro, fecha_desde, fecha_hasta)
    return _excel_response(xlsx, f"libro_{tipo_libro}.xlsx")


@router.get("/export/rg90/ventas.xlsx")
async def export_rg90_ventas_xlsx(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    punto_emision: str | None = Query(None),
    exclude_affected_br: bool = Query(False),
    exclude_out_of_range: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    data = await service.get_fiscal_rg90_ventas(
        db,
        user["company_id"],
        fecha_desde,
        fecha_hasta,
        punto_emision,
        exclude_affected_br=exclude_affected_br,
        exclude_out_of_range=exclude_out_of_range,
    )
    xlsx = export_service.export_fiscal_rg90_ventas_xlsx(data)
    desde_str = str(fecha_desde or "inicio")
    hasta_str = str(fecha_hasta or "hoy")
    suffix = "_depurado" if exclude_affected_br else ""
    filename = f"libro_ventas_rg90_{desde_str}_{hasta_str}{suffix}.xlsx"
    return _excel_response(xlsx, filename)


@router.get("/export/rg90/ventas.zip")
async def export_rg90_ventas_zip(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    punto_emision: str | None = Query(None),
    exclude_affected_br: bool = Query(False),
    exclude_out_of_range: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    data = await service.get_fiscal_rg90_ventas(
        db,
        user["company_id"],
        fecha_desde,
        fecha_hasta,
        punto_emision,
        exclude_affected_br=exclude_affected_br,
        exclude_out_of_range=exclude_out_of_range,
    )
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
    xlsx_bytes = export_service.export_sales_executive_xlsx(data, fecha_desde, fecha_hasta)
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


@router.get("/sales/by-card-issuer")
async def sales_by_card_issuer(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    modalidad: str | None = Query(None),
    branch_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_card_sales_by_issuer(db, user["company_id"], fecha_desde, fecha_hasta, modalidad, branch_id)


@router.get("/export/sales-by-card-issuer.xlsx")
async def export_sales_by_card_issuer_xlsx(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    modalidad: str | None = Query(None),
    branch_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    company_id = user["company_id"]
    data = await service.get_card_sales_by_issuer(db, company_id, fecha_desde, fecha_hasta, modalidad, branch_id)
    company = await _get_company_info(db, company_id)
    xlsx_bytes = export_service.export_card_sales_by_issuer(data, fecha_desde, fecha_hasta, company)
    filename = f"ventas_tarjetas_por_emisor_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.xlsx"
    return _excel_response(xlsx_bytes, filename)


@router.get("/export/sales-by-card-issuer.pdf")
async def export_sales_by_card_issuer_pdf(
    fecha_desde: date | None = Query(None),
    fecha_hasta: date | None = Query(None),
    modalidad: str | None = Query(None),
    branch_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    company_id = user["company_id"]
    data = await service.get_card_sales_by_issuer(db, company_id, fecha_desde, fecha_hasta, modalidad, branch_id)
    company = await _get_company_info(db, company_id)
    generated_by = user.get("user_nombre") or user.get("user_email") or "Auditoría Interna"
    pdf_bytes = pdf_reports.generate_card_sales_by_issuer_pdf(company, data, fecha_desde, fecha_hasta, generated_by)
    filename = f"ventas_tarjetas_por_emisor_{fecha_desde or 'inicio'}_{fecha_hasta or 'hoy'}.pdf"
    return _pdf_response(pdf_bytes, filename)


from pydantic import BaseModel


class InventoryAuditChatRequest(BaseModel):
    question: str
    history: list[dict] = []
    decision_state: dict = {}
    monthly_summary: list[dict] = []


@router.post("/inventory-audit-chat")
async def inventory_audit_chat(
    body: InventoryAuditChatRequest,
    user=Depends(require_auth),
):
    """Agente Gemini para responder consultas de Dirección sobre la auditoría de stock Ene-Ago 2026."""
    answer = await service.ask_inventory_audit_gemini(
        question=body.question,
        history=body.history,
        decision_state=body.decision_state,
        monthly_summary=body.monthly_summary,
    )
    return {"answer": answer}


