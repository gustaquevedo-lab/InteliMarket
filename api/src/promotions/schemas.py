from pydantic import BaseModel, ConfigDict, Field, model_validator, computed_field, field_validator
from typing import Optional, List, Any
from datetime import date, time, datetime
from decimal import Decimal


class PromotionCreate(BaseModel):
    nombre: str
    descripcion: Optional[str] = None
    # Ver tipos_validos en validar_consistencia() para la lista completa y
    # calcular_precio_promocional() en service.py para la logica de cada uno.
    tipo: str = "precio_fijo_oferta"
    valor: Optional[Decimal] = None
    precio_fijo_promocional: Optional[Decimal] = None
    valor_maximo: Optional[Decimal] = None
    # venta | costo -- solo aplica a tipo=porcentaje
    base_calculo_pct: Optional[str] = "venta"
    # 0-999: fuerza los ultimos digitos del precio final calculado, ej. 950 -> Gs. 12.950, 77 -> Gs. 12.977
    terminacion_psicologica: Optional[int] = None
    precios_por_producto: Optional[dict[str, Any]] = None

    # producto | categoria | carrito | marca
    aplica_a: str = "producto"
    producto_ids: Optional[list[str]] = None
    categoria_ids: Optional[list[str]] = None
    excluir_categoria_ids: Optional[list[str]] = None
    excluir_producto_ids: Optional[list[str]] = None
    excluir_en_promocion: Optional[bool] = True
    es_hora_loca: Optional[bool] = False

    # Trade Marketing
    origen: Optional[str] = "iniciativa_propia"  # corto_vencimiento | accion_proveedor | iniciativa_propia
    financiamiento: Optional[str] = "propio_supermercado"  # proveedor_sell_out | proveedor_sell_in | propio_supermercado | co_financiado
    supplier_id: Optional[str] = None
    purchases_invoices_ids: Optional[list[str]] = None
    porcentaje_aporte_proveedor: Optional[Decimal] = Decimal("0")
    porcentaje_aporte_tienda: Optional[Decimal] = Decimal("0")
    monto_aporte_proveedor_pyg: Optional[Decimal] = Decimal("0")
    monto_aporte_tienda_pyg: Optional[Decimal] = Decimal("0")

    # Costo, Margen y Compromiso de NC
    costo_unitario_referencia: Optional[Decimal] = Decimal("0")
    porcentaje_nc_costo: Optional[Decimal] = Decimal("0")  # % de NC acordado sobre el costo (ej: 40%)
    monto_total_nc_comprometido: Optional[Decimal] = Decimal("0")  # Obligación en firme generada
    fecha_vencimiento_lote: Optional[date] = None  # Fecha real de vencimiento del lote
    vende_bajo_costo: Optional[bool] = False

    # Restricciones de Compra & Stock Límite
    limite_por_compra: Optional[int] = None
    limitar_unidades: Optional[bool] = False
    stock_limite_unidades: Optional[Decimal] = None

    # Condiciones
    monto_minimo_compra: Optional[Decimal] = None
    cantidad_minima: Optional[int] = None
    cantidad_maxima_items: Optional[int] = None
    aplicaciones_por_cliente: Optional[int] = None
    combinable: bool = False

    # Vigencia & Días
    valido_desde: date
    valido_hasta: date
    horario_desde: Optional[time] = None
    horario_hasta: Optional[time] = None
    dias_semana: Optional[list[int]] = None  # 0=Dom, 1=Lun ... 6=Sab
    excluir_fechas: Optional[list[date]] = None

    # Cupón
    codigo_cupon: Optional[str] = None
    requiere_cupon: bool = False
    usos_maximos: Optional[int] = None
    activo: bool = True
    estado: Optional[str] = "activa"
    usuario_registro: Optional[str] = None

    @model_validator(mode="after")
    def validar_consistencia(self):
        tipos_validos = (
            "precio_fijo_oferta", "porcentaje", "monto_fijo",
            "dos_por_uno", "tres_por_dos", "nxm", "cantidad_lleva",
            "segunda_unidad_pct", "combo_pack", "combo_precio"
        )
        if self.tipo not in tipos_validos:
            raise ValueError(f"Tipo de promoción '{self.tipo}' no válido. Tipos soportados: {', '.join(tipos_validos)}.")
        if self.valido_hasta < self.valido_desde:
            raise ValueError("La fecha de fin de vigencia no puede ser anterior a la de inicio.")
        if self.tipo in ("porcentaje", "segunda_unidad_pct") and self.valor is not None:
            if self.valor <= 0 or self.valor > 100:
                raise ValueError("El porcentaje de descuento debe estar entre 0 y 100.")
        if self.aplica_a == "producto" and not self.producto_ids:
            raise ValueError("Debe seleccionar al menos un producto para esta promoción.")
        if self.aplica_a == "categoria" and not self.categoria_ids:
            raise ValueError("Debe seleccionar al menos una categoría para esta promoción.")
        if self.base_calculo_pct and self.base_calculo_pct not in ("venta", "costo"):
            raise ValueError("base_calculo_pct debe ser 'venta' o 'costo'.")
        if self.tipo == "porcentaje" and self.base_calculo_pct == "costo":
            if not self.costo_unitario_referencia or self.costo_unitario_referencia <= 0:
                raise ValueError("Para calcular el % sobre el costo, debe indicar el costo unitario de referencia.")
        if self.terminacion_psicologica is not None and not (0 <= self.terminacion_psicologica <= 99):
            raise ValueError("La terminación psicológica de precio debe estar entre 0 y 99.")
        return self


class PromotionUpdate(BaseModel):
    nombre: Optional[str] = None
    descripcion: Optional[str] = None
    tipo: Optional[str] = None
    valor: Optional[Decimal] = None
    precio_fijo_promocional: Optional[Decimal] = None
    valor_maximo: Optional[Decimal] = None
    base_calculo_pct: Optional[str] = None
    terminacion_psicologica: Optional[int] = None
    precios_por_producto: Optional[dict[str, Any]] = None
    aplica_a: Optional[str] = None
    producto_ids: Optional[list[str]] = None
    categoria_ids: Optional[list[str]] = None
    excluir_categoria_ids: Optional[list[str]] = None
    excluir_producto_ids: Optional[list[str]] = None
    excluir_en_promocion: Optional[bool] = None
    es_hora_loca: Optional[bool] = None
    
    origen: Optional[str] = None
    financiamiento: Optional[str] = None
    supplier_id: Optional[str] = None
    purchases_invoices_ids: Optional[list[str]] = None
    porcentaje_aporte_proveedor: Optional[Decimal] = None
    porcentaje_aporte_tienda: Optional[Decimal] = None
    monto_aporte_proveedor_pyg: Optional[Decimal] = None
    monto_aporte_tienda_pyg: Optional[Decimal] = None
    
    costo_unitario_referencia: Optional[Decimal] = None
    vende_bajo_costo: Optional[bool] = None
    estado: Optional[str] = None
    
    limite_por_compra: Optional[int] = None
    limitar_unidades: Optional[bool] = None
    stock_limite_unidades: Optional[Decimal] = None
    
    monto_minimo_compra: Optional[Decimal] = None
    cantidad_minima: Optional[int] = None
    cantidad_maxima_items: Optional[int] = None
    aplicaciones_por_cliente: Optional[int] = None
    combinable: Optional[bool] = None
    valido_desde: Optional[date] = None
    valido_hasta: Optional[date] = None
    horario_desde: Optional[time] = None
    horario_hasta: Optional[time] = None
    dias_semana: Optional[list[int]] = None
    excluir_fechas: Optional[list[date]] = None
    codigo_cupon: Optional[str] = None
    requiere_cupon: Optional[bool] = None
    usos_maximos: Optional[int] = None
    activo: Optional[bool] = None
    usuario_registro: Optional[str] = None
    
    # Campos adicionales para corto vencimiento y sell-out (editables post-creación)
    porcentaje_nc_costo: Optional[Decimal] = None
    monto_total_nc_comprometido: Optional[Decimal] = None
    fecha_vencimiento_lote: Optional[date] = None
    nc_estado: Optional[str] = None


class PromotionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: Any
    company_id: Optional[Any] = None
    numero: Optional[int] = None
    nombre: str
    descripcion: Optional[str] = None
    tipo: str
    valor: Optional[float] = None
    precio_fijo_promocional: Optional[float] = None
    valor_maximo: Optional[float] = None
    base_calculo_pct: Optional[str] = "venta"
    terminacion_psicologica: Optional[int] = None
    precios_por_producto: Optional[Any] = None
    aplica_a: str
    producto_ids: Optional[Any] = None
    categoria_ids: Optional[Any] = None
    excluir_categoria_ids: Optional[Any] = None
    excluir_producto_ids: Optional[Any] = None
    excluir_en_promocion: Optional[bool] = True
    es_hora_loca: Optional[bool] = False
    
    origen: Optional[str] = "iniciativa_propia"
    financiamiento: Optional[str] = "propio_supermercado"
    supplier_id: Optional[Any] = None
    purchases_invoices_ids: Optional[Any] = None
    porcentaje_aporte_proveedor: Optional[float] = 0
    porcentaje_aporte_tienda: Optional[float] = 0
    monto_aporte_proveedor_pyg: Optional[float] = 0
    monto_aporte_tienda_pyg: Optional[float] = 0
    
    costo_unitario_referencia: Optional[float] = 0
    vende_bajo_costo: bool = False
    estado: str = "activa"
    aprobado_por: Optional[Any] = None
    fecha_aprobacion: Optional[datetime] = None
    usuario_registro: Optional[str] = None

    limite_por_compra: Optional[int] = None
    limitar_unidades: bool = False
    stock_limite_unidades: Optional[float] = None
    unidades_vendidas_promo: float = 0
    unidades_disponibles_promo: Optional[float] = None

    monto_minimo_compra: Optional[float] = None
    cantidad_minima: Optional[int] = None
    cantidad_maxima_items: Optional[int] = None
    aplicaciones_por_cliente: Optional[int] = None
    combinable: bool = False
    valido_desde: Optional[date] = None
    valido_hasta: Optional[date] = None
    horario_desde: Optional[str] = None
    horario_hasta: Optional[str] = None

    @field_validator("horario_desde", "horario_hasta", mode="before")
    @classmethod
    def _serialize_time_str(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        if isinstance(v, time):
            return v.strftime("%H:%M")
        return str(v)
    dias_semana: Optional[list[int]] = None
    excluir_fechas: Optional[list[date]] = None
    codigo_cupon: Optional[str] = None
    requiere_cupon: bool = False
    
    nc_estado: Optional[str] = "pendiente_liquidacion"
    porcentaje_nc_costo: Optional[float] = 0
    monto_total_nc_comprometido: Optional[float] = 0
    fecha_vencimiento_lote: Optional[date] = None
    ar_receivable_id: Optional[Any] = None
    nc_numero_proveedor: Optional[str] = None
    nc_timbrado_proveedor: Optional[str] = None
    nc_monto_total: Optional[float] = 0
    
    origen_fuente: Optional[str] = "intelimarket"
    legacy_id: Optional[int] = None

    usos_maximos: Optional[int] = None
    usos_actuales: int = 0
    activo: bool = True
    created_at: Optional[datetime] = None
    productos_detalle: Optional[list[dict]] = None

    @computed_field
    @property
    def codigo(self) -> Optional[str]:
        if self.numero is not None:
            return f"PRM-{self.numero:04d}"
        return None


class ExpiringPromotionAlert(BaseModel):
    promotion_id: Any
    promotion_nombre: str
    product_id: Optional[Any] = None
    product_nombre: str
    fecha_vencimiento: date
    dias_restantes: int
    nivel_alerta: str  # "vencido" (0 o menos), "urgente_5_dias", "alerta_10_dias", "aviso_15_dias"
    stock_limite_inicial: float = 0
    unidades_vendidas: float = 0
    unidades_restantes: float = 0
    monto_nc_comprometido: float = 0
    supplier_nombre: Optional[str] = None
    mensaje_accion: str


class ProductDualPriceResponse(BaseModel):
    en_promocion: bool = False
    precio_regular: float
    precio_promocional: float
    ahorro_unitario: float = 0
    ahorro_porcentaje: float = 0
    promocion_id: Optional[str] = None
    promocion_nombre: Optional[str] = None
    badge: Optional[str] = None
    limite_por_compra: Optional[int] = None
    valido_hasta: Optional[date] = None
    dias_semana_activos: Optional[list[int]] = None
    es_activo_hoy: bool = True
    mensaje_dias: Optional[str] = None

    # Tolerancia de Promoción Relámpago (Grace Period <= 60 min post-cierre)
    es_relampago_expirada_en_tolerancia: bool = False
    minutos_retraso_relampago: int = 0
    requiere_autorizacion_supervisor: bool = False
    mensaje_tolerancia: Optional[str] = None


class AuthorizeFlashGraceInput(BaseModel):
    promotion_id: str
    product_id: str
    sale_id: Optional[str] = None
    supervisor_id: Optional[str] = None
    supervisor_pin: Optional[str] = None
    cajero_id: Optional[str] = None
    caja_numero: Optional[str] = "012"
    precio_regular: Decimal
    precio_autorizado: Decimal
    minutos_retraso: int
    motivo: Optional[str] = "Demora en fila de cajas / cliente retiró de góndola en horario"


class AuthorizeFlashGraceResponse(BaseModel):
    autorizado: bool
    audit_event_id: str
    descuento_aplicado: float
    precio_final_unitario: float
    mensaje: str



class ReactivatePromoInput(BaseModel):
    valido_desde: date
    valido_hasta: date
    limite_por_compra: Optional[int] = None
    stock_limite_unidades: Optional[Decimal] = None


class ApproveLossPromoInput(BaseModel):
    pin_aprobacion: Optional[str] = None
    motivo: Optional[str] = None
    justificacion: Optional[str] = None


class RecordVendorCreditNoteInput(BaseModel):
    nc_numero_proveedor: Optional[str] = ""
    nc_timbrado_proveedor: Optional[str] = ""
    nc_monto_total: Optional[Decimal] = Decimal(0)
    observaciones: Optional[str] = None

    # Compatibilidad con frontend legado y nombres alternativos
    nc_numero: Optional[str] = None
    nc_timbrado: Optional[str] = None
    monto_nc: Optional[Decimal] = None

    @model_validator(mode="before")
    @classmethod
    def reconcile_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if not data.get("nc_numero_proveedor") and data.get("nc_numero"):
                data["nc_numero_proveedor"] = str(data["nc_numero"])
            if not data.get("nc_timbrado_proveedor") and data.get("nc_timbrado"):
                data["nc_timbrado_proveedor"] = str(data["nc_timbrado"])
            if (data.get("nc_monto_total") is None) and data.get("monto_nc") is not None:
                data["nc_monto_total"] = data["monto_nc"]
        return data


class VendorClaimResponse(BaseModel):
    promotion_id: str
    promotion_nombre: str
    financiamiento: Optional[str] = "proveedor_sell_out"
    porcentaje_aporte_proveedor: Optional[float] = 100
    porcentaje_aporte_tienda: Optional[float] = 0
    supplier_id: Optional[str] = None
    supplier_nombre: Optional[str] = None
    supplier_ruc: Optional[str] = None
    supplier_email: Optional[str] = None
    supplier_telefono: Optional[str] = None
    unidades_vendidas: float
    total_descuento_general: float = 0
    total_rebate_reclamar: float
    total_aporte_tienda: float = 0
    facturas_compra_referencia: list[dict] = []
    fecha_corte: datetime = Field(default_factory=datetime.utcnow)


class ValidateCartInput(BaseModel):
    """Input for POS to check applicable promotions"""
    items: list["CartItemInput"]
    customer_id: Optional[str] = None
    branch_id: Optional[str] = None
    codigo_cupon: Optional[str] = None


class CartItemInput(BaseModel):
    producto_id: str
    categoria_id: Optional[str] = None
    cantidad: float
    precio_unitario: Decimal


class ValidatedPromotion(BaseModel):
    promotion_id: str
    nombre: str
    tipo: str
    descuento: float
    descuento_maximo: Optional[float] = None
    items_aplicados: list[str]  # producto_ids
    descripcion: Optional[str] = None


class CalculatePromoResponse(BaseModel):
    applicable_promotions: list[ValidatedPromotion]
    total_descuento_promociones: float
    total_descuento_mayorista: float
    total_descuento_general: float
    total_final: float
    ahorro_total_compra: float
    recuadro_ticket_texto: str


# ── SCHEMAS SUITE 360° & REPORTE EJECUTIVO DE PROMOCIÓN ────────────────────

class DailyPerformancePoint(BaseModel):
    fecha: str
    dia_semana: str
    total_ventas_pyg: float = 0
    total_regular_pyg: float = 0
    descuento_otorgado_pyg: float = 0
    unidades_vendidas: float = 0
    tickets_count: int = 0


class ProductPerformancePoint(BaseModel):
    producto_id: str
    nombre: str
    codigo_barra: Optional[str] = None
    costo_promedio: float = 0
    precio_regular: float = 0
    precio_promocional: float = 0
    unidades_vendidas: float = 0
    total_ventas_pyg: float = 0
    descuento_total_pyg: float = 0
    margen_bruto_pyg: float = 0
    margen_pct: float = 0
    es_bajo_costo: bool = False


class CustomerBuyerPoint(BaseModel):
    cliente_id: Optional[str] = None
    nombre: str
    ruc: Optional[str] = None
    telefono: Optional[str] = None
    cantidad_tickets: int = 0
    unidades_compradas: float = 0
    total_gastado_pyg: float = 0
    descuento_obtenido_pyg: float = 0
    ultimo_ticket_fecha: Optional[str] = None


class PromotionAIInsight(BaseModel):
    calificacion_general: str  # "excelente", "muy_buena", "regular", "deficitaria"
    score_eficiencia: int  # 0 a 100
    resumen_ejecutivo: str
    analisis_elasticidad: str
    analisis_margen: str
    recomendacion_proveedor: str
    puntos_clave: list[str] = []


class PromotionAnalytics360Response(BaseModel):
    promotion_id: str
    numero: Optional[int] = None
    codigo: Optional[str] = None
    nombre: str
    tipo: str
    origen: str
    financiamiento: str
    estado: str
    activo: bool
    valido_desde: date
    valido_hasta: date
    supplier_nombre: Optional[str] = None
    supplier_ruc: Optional[str] = None
    usuario_registro: Optional[str] = None

    # Métricas Financieras Globales
    total_ventas_promo_pyg: float = 0
    total_ventas_regular_pyg: float = 0
    total_descuento_cedido_pyg: float = 0
    total_costo_mercaderia_pyg: float = 0
    total_nc_scanback_pyg: float = 0
    total_aporte_tienda_pyg: float = 0
    margen_bruto_real_pyg: float = 0
    margen_bruto_real_pct: float = 0
    unidades_totales_vendidas: float = 0
    tickets_totales_count: int = 0
    ticket_promedio_promo_pyg: float = 0
    uplift_rotacion_pct: float = 0  # Crecimiento % vs período previo

    # Series y Tablas Detalladas
    evolucion_diaria: list[DailyPerformancePoint] = []
    ranking_productos: list[ProductPerformancePoint] = []
    top_clientes: list[CustomerBuyerPoint] = []
    desglose_medios_pago: list[dict] = []

    # Inteligencia de Trade Marketing
    trade_intelligence: PromotionAIInsight


class HoraLocaPeriodMetrics(BaseModel):
    ventas_total_pyg: float = 0
    tickets_count: int = 0
    ticket_promedio_pyg: float = 0
    unidades_totales: float = 0
    items_por_ticket: float = 0
    descuento_total_pyg: float = 0
    costo_total_pyg: float = 0
    margen_bruto_pyg: float = 0
    margen_bruto_pct: float = 0
    ventas_con_hora_loca_pyg: float = 0
    ventas_halo_sin_descuento_pyg: float = 0
    dias_operativos: int = 0


class HoraLocaDailyPoint(BaseModel):
    fecha: str
    dia_semana: str
    en_hora_loca: bool
    ventas_pyg: float = 0
    tickets: int = 0
    descuento_pyg: float = 0
    ticket_promedio_pyg: float = 0


class HoraLocaHourlyPoint(BaseModel):
    hora: str
    ventas_actual_pyg: float = 0
    tickets_actual: int = 0
    ventas_baseline_pyg: float = 0
    tickets_baseline: int = 0


class HoraLocaTopItem(BaseModel):
    id: str
    nombre: str
    unidades: float = 0
    ventas_pyg: float = 0
    descuento_pyg: float = 0


class HoraLocaAnalyticsResponse(BaseModel):
    promotion_id: str
    nombre: str
    porcentaje_descuento: float = 0
    horario_desde: str
    horario_hasta: str
    dias_semana: list[int] = []
    valido_desde: date
    valido_hasta: date
    baseline_desde: date
    baseline_hasta: date
    periodo_actual: HoraLocaPeriodMetrics
    periodo_baseline: HoraLocaPeriodMetrics
    lift_ventas_pct: float = 0
    lift_tickets_pct: float = 0
    lift_ticket_promedio_pct: float = 0
    productos_elegibles_count: int = 0
    productos_excluidos_categoria_count: int = 0
    productos_excluidos_promo_count: int = 0
    productos_excluidos_puntual_count: int = 0
    items_hora_loca_count: int = 0
    items_escala_ganadora_count: int = 0
    serie_diaria: list[HoraLocaDailyPoint] = []
    serie_horaria: list[HoraLocaHourlyPoint] = []
    top_productos: list[HoraLocaTopItem] = []
    top_categorias: list[HoraLocaTopItem] = []

