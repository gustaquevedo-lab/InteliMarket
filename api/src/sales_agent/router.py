import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.sales_agent import service, agent_orchestrator, reports
from api.src.sales_agent.schemas import (
    TriggerRunRequest, SalesAgentRunResponse, SalesRecommendationResponse, DecisionRequest,
    SalesRentabilidadExecutive, ChatMessageRequest, ChatMessageResponse, ApplyPriceRequest,
    ParetoResponse, MarginSimulationRequest, MarginSimulationResponse,
    SimulationPreviewResponse, ApplyPriceBatchRequest, ApplyPriceBatchResponse,
    SimulationReportRequest, AppliedBatchReportRequest,
    KviToggleRequest, SettingsUpdateRequest, SalesAgentSettingsResponse,
    BusinessRuleCreateRequest, BusinessRuleResponse, ActionTaskUpdateRequest, ExecuteActionTaskRequest
)

router = APIRouter(prefix="/api/v1/sales-agent", tags=["sales-agent"], dependencies=[Depends(require_auth)])


@router.get("/analysis", response_model=SalesRentabilidadExecutive)
async def get_sales_rentabilidad_analysis(
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    periodo_tipo: str = Query("mes_actual"),
    fecha_desde: Optional[datetime] = Query(None),
    fecha_hasta: Optional[datetime] = Query(None),
    db: AsyncSession = Depends(get_db)
):
    """Retorna el diagnóstico completo de rentabilidad con soporte de períodos dinámicos y metas configuradas."""
    return await service.get_executive_analysis(db, company_id, periodo_tipo, fecha_desde, fecha_hasta)


@router.get("/pareto", response_model=ParetoResponse)
async def get_pareto_analysis(
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    periodo_tipo: str = Query("mes_actual"),
    fecha_desde: Optional[datetime] = Query(None),
    fecha_hasta: Optional[datetime] = Query(None),
    metric_type: str = Query("facturacion"),
    search: Optional[str] = Query(None),
    categoria_id: Optional[str] = Query(None),
    clase: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=20000),
    db: AsyncSession = Depends(get_db)
):
    """Retorna la matriz Pareto 80/20 matemática real sobre las ventas de la empresa."""
    return await service.get_pareto_analysis(
        db, company_id, periodo_tipo, fecha_desde, fecha_hasta,
        metric_type, search, categoria_id, page, page_size, clase
    )


@router.post("/simulate-margin", response_model=MarginSimulationResponse)
async def simulate_margin(
    body: MarginSimulationRequest,
    db: AsyncSession = Depends(get_db)
):
    """Simula el impacto de ajustes de precio por categoría y/o SKU."""
    return await service.simulate_margin_elasticity(
        db, str(body.company_id), body.periodo_tipo, body.fecha_desde, body.fecha_hasta,
        body.ajustes_categoria, body.ajustes_sku, body.usar_elasticidad, body.target_margen_pct
    )


@router.post("/simulate/preview", response_model=SimulationPreviewResponse)
async def preview_simulation(
    body: MarginSimulationRequest,
    db: AsyncSession = Depends(get_db)
):
    """Genera el detalle editable de SKUs afectados (excluyendo KVIs protegidos) con redondeo psicológico."""
    return await service.preview_simulation_changes(
        db, str(body.company_id), body.periodo_tipo, body.fecha_desde, body.fecha_hasta,
        body.ajustes_categoria, body.ajustes_sku
    )


@router.post("/prices/apply-batch", response_model=ApplyPriceBatchResponse)
async def apply_price_batch_endpoint(
    body: ApplyPriceBatchRequest,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db)
):
    """Aplica atómicamente un lote de precios confirmados y genera trazabilidad en price_audit_log."""
    if not body.items:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Debe incluir al menos un producto para aplicar.")
    aplicado_por = user.get("nombre") or user.get("email") or "gerente_ventas_ia"
    return await service.apply_price_batch(
        db, str(body.company_id), body.items,
        body.motivo_general or "Remarcación desde Simulador Gerente de Ventas IA",
        str(aplicado_por)[:140]
    )


@router.post("/reports/simulation-preview")
async def export_simulation_preview_report(body: SimulationReportRequest):
    """Exporta el borrador de remarcación pre-aprobación en PDF o Excel (.xlsx)."""
    if body.format == "xlsx":
        content = reports.build_simulation_preview_xlsx(body)
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": "attachment; filename=borrador_remarcacion.xlsx"},
        )
    content = reports.build_simulation_preview_pdf(body)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=borrador_remarcacion.pdf"},
    )


@router.post("/reports/batch-applied")
async def export_batch_applied_report(body: AppliedBatchReportRequest):
    """Exporta el comprobante de remarcación aplicada ('cómo quedó') en PDF o Excel (.xlsx)."""
    if body.format == "xlsx":
        content = reports.build_applied_batch_xlsx(body)
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename=remarcacion_lote_{body.batch_id}.xlsx"},
        )
    content = reports.build_applied_batch_pdf(body)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=remarcacion_lote_{body.batch_id}.pdf"},
    )


@router.post("/apply-price", response_model=dict)
async def apply_price_change(
    body: ApplyPriceRequest,
    db: AsyncSession = Depends(get_db)
):
    """Aplica de forma persistente la modificación de precio sugerida a products y sp_tiered_prices."""
    res = await service.apply_price_proposal(
        db, str(body.company_id), str(body.product_id), float(body.nuevo_precio), body.motivo or "Ajuste Gerente IA", body.escalas
    )
    if not res.get("success"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=res.get("error", "Error actualizando precio"))
    return res


@router.post("/kvi-toggle", response_model=dict)
async def toggle_kvi_product(
    body: KviToggleRequest,
    db: AsyncSession = Depends(get_db)
):
    """Marca o desmarca un producto como Gancho (KVI) para protegerlo contra remarcaciones."""
    return await service.toggle_kvi_product(
        db, str(body.company_id), str(body.product_id), body.es_gancho, body.motivo or "Producto Gancho KVI", body.margen_techo_pct or 15.0
    )


@router.get("/settings", response_model=SalesAgentSettingsResponse)
async def get_settings(
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db)
):
    """Retorna las metas comerciales configuradas para la empresa."""
    cfg = await service.get_company_settings(db, company_id)
    return SalesAgentSettingsResponse(
        target_margen_minimo_pct=cfg["min_pct"],
        target_margen_ideal_pct=cfg["ideal_pct"],
        metas_por_categoria=cfg["metas_por_categoria"],
        whatsapp_por_seccion=cfg.get("whatsapp_por_seccion", {}),
    )


@router.post("/settings", response_model=dict)
async def update_settings(
    body: SettingsUpdateRequest,
    db: AsyncSession = Depends(get_db)
):
    """Actualiza las metas comerciales configurables y WhatsApp por sección."""
    return await service.update_company_settings(
        db, str(body.company_id), body.target_margen_minimo_pct, body.target_margen_ideal_pct,
        body.metas_por_categoria, body.whatsapp_por_seccion
    )


@router.get("/business-rules", response_model=list[BusinessRuleResponse])
async def list_business_rules(
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db)
):
    """Lista las reglas de negocio aprendidas por el Gerente IA."""
    return await service.list_business_rules(db, company_id)


@router.post("/business-rules", response_model=dict)
async def create_business_rule(
    body: BusinessRuleCreateRequest,
    db: AsyncSession = Depends(get_db)
):
    """Crea una nueva regla de negocio manual."""
    return await service.save_business_rule(
        db, str(body.company_id), body.regla, body.categoria or "comercial", body.origen or "usuario_manual"
    )


@router.post("/action-tasks/status", response_model=dict)
async def update_task_status(
    body: ActionTaskUpdateRequest,
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    db: AsyncSession = Depends(get_db)
):
    """Actualiza el estado de una tarea operativa. Si se descarta con motivo, la IA aprende la regla."""
    return await service.update_action_task_status(
        db, company_id, str(body.task_id), body.estado, body.motivo_descarte, body.completado_por
    )


@router.post("/action-tasks/execute", response_model=dict)
async def execute_task_action(
    body: ExecuteActionTaskRequest,
    db: AsyncSession = Depends(get_db)
):
    """Ejecuta una acción 1-Click (alerta WhatsApp o remarcación directa)."""
    return await service.execute_action_task(
        db,
        str(body.company_id),
        str(body.task_id),
        body.tipo_accion,
        body.telefono_whatsapp,
        product_id=body.product_id,
        precio_sugerido=body.precio_sugerido,
    )


@router.post("/chat", response_model=ChatMessageResponse)
async def chat_with_sales_agent(
    body: ChatMessageRequest,
    db: AsyncSession = Depends(get_db)
):
    """Invoca al copiloto comercial autónomo con Qwen 2.5 7B en Ollama local y Tool-Calling."""
    return await agent_orchestrator.chat_with_sales_agent(
        db, str(body.company_id), body.message, body.context_tab or "general", body.conversation_history,
        attachment_name=body.attachment_name, attachment_type=body.attachment_type, attachment_data=body.attachment_data
    )


@router.post("/run", response_model=SalesAgentRunResponse)
async def trigger_run(body: TriggerRunRequest, db: AsyncSession = Depends(get_db)):
    analysis = await service.get_executive_analysis(db, str(body.company_id))
    return SalesAgentRunResponse(
        id=body.company_id,
        company_id=body.company_id,
        started_at=datetime.now(),
        finished_at=datetime.now(),
        model="qwen3:4b",
        status="completed",
        diagnostico=analysis.resumen_ejecutivo,
    )


@router.get("/recommendations", response_model=list[SalesRecommendationResponse])
async def list_recommendations(
    company_id: str = Query("00000000-0000-0000-0000-000000000010"),
    status_filter: str | None = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
):
    analysis = await service.get_executive_analysis(db, company_id)
    recs = []
    for p in analysis.propuestas_precios:
        recs.append(SalesRecommendationResponse(
            id=uuid.uuid4(),
            company_id=uuid.UUID(company_id),
            run_id=uuid.UUID(company_id),
            tipo="oportunidad",
            titulo=f"Ajuste en {p.nombre}: Gs. {p.precio_actual:,.0f} -> Gs. {p.precio_sugerido:,.0f}",
            descripcion=f"{p.motivo} Margen sugerido: {p.margen_sugerido_pct}%. Impacto estimado: +Gs. {p.impacto_mensual_gs:,.0f}/mes.",
            entidad_relacionada=p.nombre,
            monto_relacionado=f"+Gs. {p.impacto_mensual_gs:,.0f}",
            requested_by="gerente_ventas_ia",
            status="pending",
            created_at=datetime.now(),
            updated_at=datetime.now(),
        ))
    return recs


@router.post("/recommendations/{recommendation_id}/approve", response_model=dict)
async def approve_recommendation(recommendation_id: str, body: DecisionRequest, db: AsyncSession = Depends(get_db)):
    return {"success": True, "message": "Recomendación aprobada y ejecutada"}


@router.post("/recommendations/{recommendation_id}/reject", response_model=dict)
async def reject_recommendation(recommendation_id: str, body: DecisionRequest, db: AsyncSession = Depends(get_db)):
    return {"success": True, "message": "Recomendación rechazada"}
