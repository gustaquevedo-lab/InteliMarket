"""Schemas del Gerente de Marketing IA (CMO Virtual) -- inteligencia híbrida y sincronización tripartita."""

from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field


class ActionOutcome(BaseModel):
    tipo: str  # pos_promotion, kiosk_banner, whatsapp_blast, memory_rule, directive_ack
    titulo: str
    descripcion: str
    data: Optional[Dict[str, Any]] = None
    ejecutable: bool = False


class CustomerSegment(BaseModel):
    id: str
    nombre: str
    cantidad: int
    criterio: str
    ticket_promedio_gs: float = 0.0
    gasto_total_gs: float = 0.0


class TopProductHabit(BaseModel):
    producto_nombre: str
    compras_count: int
    total_gastado_gs: float


class CustomerProfileDetail(BaseModel):
    id: str
    nombre: str
    documento: str
    telefono: Optional[str] = None
    barrio: Optional[str] = None
    ciudad: str = "Pedro Juan Caballero"
    ticket_promedio_gs: float = 0.0
    total_gastado_gs: float = 0.0
    cantidad_compras: int = 0
    dias_inactivo: Optional[int] = None
    segmento: str = "General"
    segmentos_tags: List[str] = Field(default_factory=list)
    productos_favoritos: List[TopProductHabit] = Field(default_factory=list)
    accion_sugerida_ia: Optional[str] = None
    whatsapp_mensaje_sugerido: Optional[str] = None


class PromotionPulseItem(BaseModel):
    id: str
    nombre: str
    tipo: str
    descuento_pct: Optional[float] = None
    codigo_cupon: Optional[str] = None
    activo: bool = True
    fecha_inicio: Optional[str] = None
    fecha_fin: Optional[str] = None
    dias_restantes: Optional[int] = None
    productos_count: int = 0
    productos_nombres: List[str] = Field(default_factory=list)
    total_usos: int = 0
    monto_facturado_gs: float = 0.0
    descuento_total_gs: float = 0.0
    pulso_nivel: str = "estable"  # alta_traccion, estable, bajo_impacto
    pulso_label: str = "Pulso Estable"
    diagnostico_ia: str = ""
    recomendacion_ia: str = ""


class CampaignSuggestion(BaseModel):
    id: str
    titulo: str
    segmento: str
    cantidad_clientes: int
    motivo: str
    descripcion: Optional[str] = None  # Alias para compatibilidad con interfaces web
    producto_destacado: Optional[str] = None
    producto_ids: List[str] = Field(default_factory=list)
    descuento_sugerido_pct: Optional[float] = None
    origen_directiva: Optional[str] = None  # ej. DIR-CFO-01
    estado: str = "propuesta"  # propuesta, activa, pausada


class DirectiveItem(BaseModel):
    id: str
    codigo: str
    emisor: str
    receptor: str
    titulo: str
    mensaje: str
    accion_sugerida: Optional[str] = None
    prioridad: str  # critica, alta, media, baja
    estado: str  # emitida, en_progreso, completada, rechazada
    impacto_estimado_gs: float = 0.0
    created_at: Optional[str] = None
    payload: Optional[Dict[str, Any]] = None


class TripartiteSyncResponse(BaseModel):
    estado_general: str  # sincronizado, advertencia, desalineado
    cfo_margen_actual_pct: float
    cfo_margen_piso_pct: float
    cfo_sobrestock_valor_gs: float
    cmo_promociones_activas: int
    cmo_clientes_fidelizados_impactados: int
    cso_meta_cumplimiento_pct: float
    cso_ticket_promedio_gs: float
    # Indicadores completos y reales del Gerente de Ventas (CSO)
    cso_margen_actual_pct: Optional[float] = None
    cso_margen_piso_pct: Optional[float] = None
    cso_margen_ideal_pct: Optional[float] = None
    cso_tickets_mes: Optional[int] = None
    cso_facturacion_mes_gs: Optional[float] = None
    cso_gap_meta_gs: Optional[float] = None
    cso_proyeccion_cierre_gs: Optional[float] = None
    directivas_activas: List[DirectiveItem] = Field(default_factory=list)
    alertas_alineacion: List[str] = Field(default_factory=list)


class MarketingDashboard(BaseModel):
    total_clientes_fidelizados: int
    segmentos: List[CustomerSegment]
    campanas_sugeridas: List[CampaignSuggestion] = Field(default_factory=list)
    campañas_sugeridas: List[CampaignSuggestion] = Field(default_factory=list)
    resumen_ejecutivo: str
    sync_tripartito: TripartiteSyncResponse
    reglas_aprendidas_count: int = 0


class ChatMessageRequest(BaseModel):
    company_id: str
    message: str
    conversation_history: Optional[List[Dict[str, Any]]] = None
    attachment_name: Optional[str] = None
    attachment_type: Optional[str] = None
    attachment_data: Optional[str] = None


class ChatMessageResponse(BaseModel):
    reply: str
    action_outcome: Optional[ActionOutcome] = None
    customers_list: Optional[List[Dict[str, Any]]] = None
    suggested_prompts: List[str] = Field(default_factory=list)


class SendCouponRequest(BaseModel):
    company_id: Optional[str] = None
    phone: Optional[str] = None
    customer_name: Optional[str] = None
    message: str
    cupon: Optional[str] = None
    descuento_pct: float = 15.0
    producto_ids: Optional[List[str]] = None
    dias_vigencia: int = 7
    enviar_whatsapp: bool = True


class LaunchCampaignRequest(BaseModel):
    company_id: str
    campaign_id: str
    segmento: str
    message: Optional[str] = None
    crear_en_pos: bool = True
    tipo_accion: Optional[str] = "porcentaje"  # porcentaje | monto_fijo | dos_por_uno | cupon_whatsapp | cupon_monto_fijo
    descuento_pct: Optional[float] = None
    descuento_gs: Optional[float] = None
    valor_maximo: Optional[float] = None
    monto_minimo_compra: Optional[float] = None
    excluir_categoria_ids: Optional[List[str]] = None
    codigo_cupon: Optional[str] = None
    producto_ids: Optional[List[str]] = None
    dias_vigencia: int = 7


class TicketProductSuggestion(BaseModel):
    product_id: str
    nombre: str
    precio_venta_gs: float
    categoria: Optional[str] = None
    margen_pct: Optional[float] = None
    stock_actual: float = 0.0
    motivo: str


class ApproveDirectiveRequest(BaseModel):
    directive_id: str
    accion: str  # aprobar_y_ejecutar | rechazar
    comentarios: Optional[str] = None


class LearnedRuleItem(BaseModel):
    id: str
    regla: str
    categoria: str
    origen: str
    activa: bool
    confianza: float
    created_at: Optional[str] = None
