"""Purchase schemas — suppliers, orders, receipts, requisitions, contracts, forecasting, suggestions, budgets"""

from pydantic import BaseModel, Field, field_validator, ConfigDict
from typing import Optional, List
from datetime import datetime, date
from uuid import UUID
from decimal import Decimal


# ── Supplier ──────────────────────────────────────────────────────────────────

class SupplierCreate(BaseModel):
    company_id: UUID
    tipo_persona: str = "juridica"
    ruc: Optional[str] = Field(default=None, max_length=30)
    ci: Optional[str] = Field(default=None, max_length=30)
    razon_social: str = Field(min_length=2, max_length=255)
    nombre_fantasia: Optional[str] = None
    contacto: Optional[str] = None
    tipo_provision: str = "bienes"  # bienes | servicios | mixto
    rubro: Optional[str] = None
    pais: str = "Paraguay"
    limite_credito: Decimal = Decimal("0")
    dia_visita: Optional[str] = None
    frecuencia_entrega: Optional[str] = None
    condicion_iva: Optional[str] = None
    direccion: Optional[str] = None
    ciudad: Optional[str] = None
    telefono: Optional[str] = None
    email: Optional[str] = None
    plazo_pago_dias: int = 0
    plazo_credito_factura_dias: Optional[int] = 0
    plazo_credito_cheque_dias: Optional[int] = 0
    formas_pago_acordadas: Optional[list[str]] = None
    acuerdo_pago_tipo: Optional[str] = "contado"
    acuerdo_pago_notas: Optional[str] = None
    tipo_proveedor: str = "nacional"
    grupo: Optional[str] = None
    categoria_ids: Optional[list[UUID]] = None
    moneda_default: str = "PYG"
    plazo_entrega_promedio: int = 0
    notas: Optional[str] = None
    contacto_nombre: Optional[str] = None
    contacto_telefono: Optional[str] = None
    contacto_email: Optional[str] = None
    banco: Optional[str] = None
    cuenta_bancaria: Optional[str] = None
    titular_cuenta_bancaria: Optional[str] = None
    tipo_cuenta_bancaria: Optional[str] = None
    identificacion_bancaria: Optional[str] = None
    tipo_contribuyente: Optional[str] = None
    retencion_irp: bool = False
    retencion_iva: bool = False
    porcentaje_retencion_iva: int = 30
    agente_retencion: bool = False


class SupplierUpdate(BaseModel):
    razon_social: Optional[str] = None
    nombre_fantasia: Optional[str] = None
    contacto: Optional[str] = None
    ruc: Optional[str] = None
    ci: Optional[str] = None
    tipo_persona: Optional[str] = None
    tipo_provision: Optional[str] = None  # bienes | servicios | mixto
    rubro: Optional[str] = None
    pais: Optional[str] = None
    limite_credito: Optional[Decimal] = None
    dia_visita: Optional[str] = None
    frecuencia_entrega: Optional[str] = None
    condicion_iva: Optional[str] = None
    direccion: Optional[str] = None
    ciudad: Optional[str] = None
    telefono: Optional[str] = None
    email: Optional[str] = None
    plazo_pago_dias: Optional[int] = None
    plazo_credito_factura_dias: Optional[int] = None
    plazo_credito_cheque_dias: Optional[int] = None
    formas_pago_acordadas: Optional[list[str]] = None
    acuerdo_pago_tipo: Optional[str] = None
    acuerdo_pago_notas: Optional[str] = None
    activo: Optional[bool] = None
    tipo_proveedor: Optional[str] = None
    grupo: Optional[str] = None
    categoria_ids: Optional[list[UUID]] = None
    moneda_default: Optional[str] = None
    plazo_entrega_promedio: Optional[int] = None
    notas: Optional[str] = None
    contacto_nombre: Optional[str] = None
    contacto_telefono: Optional[str] = None
    contacto_email: Optional[str] = None
    banco: Optional[str] = None
    cuenta_bancaria: Optional[str] = None
    titular_cuenta_bancaria: Optional[str] = None
    tipo_cuenta_bancaria: Optional[str] = None
    identificacion_bancaria: Optional[str] = None
    tipo_contribuyente: Optional[str] = None
    retencion_irp: Optional[bool] = None
    retencion_iva: Optional[bool] = None
    porcentaje_retencion_iva: Optional[int] = None
    agente_retencion: Optional[bool] = None


class SupplierResponse(BaseModel):
    id: UUID
    company_id: UUID
    tipo_persona: str
    ruc: Optional[str] = None
    ci: Optional[str] = None
    razon_social: str
    nombre_fantasia: Optional[str] = None
    contacto: Optional[str] = None
    tipo_provision: Optional[str] = "bienes"
    rubro: Optional[str] = None
    pais: Optional[str] = "Paraguay"
    limite_credito: Optional[Decimal] = Decimal("0")
    dia_visita: Optional[str] = None
    frecuencia_entrega: Optional[str] = None
    condicion_iva: Optional[str] = None
    direccion: Optional[str] = None
    ciudad: Optional[str] = None
    telefono: Optional[str] = None
    email: Optional[str] = None
    plazo_pago_dias: int = 0
    plazo_credito_factura_dias: Optional[int] = 0
    plazo_credito_cheque_dias: Optional[int] = 0
    formas_pago_acordadas: Optional[list[str]] = None
    acuerdo_pago_tipo: Optional[str] = "contado"
    acuerdo_pago_notas: Optional[str] = None
    activo: bool = True
    tipo_proveedor: str = "nacional"
    grupo: Optional[str] = None
    categoria_ids: Optional[list[UUID]] = None
    moneda_default: str = "PYG"
    plazo_entrega_promedio: int = 0
    rating: Optional[Decimal] = None
    notas: Optional[str] = None
    contacto_nombre: Optional[str] = None
    contacto_telefono: Optional[str] = None
    contacto_email: Optional[str] = None
    banco: Optional[str] = None
    cuenta_bancaria: Optional[str] = None
    titular_cuenta_bancaria: Optional[str] = None
    tipo_cuenta_bancaria: Optional[str] = None
    identificacion_bancaria: Optional[str] = None
    tipo_contribuyente: Optional[str] = None
    retencion_irp: bool = False
    retencion_iva: bool = False
    porcentaje_retencion_iva: int = 30
    agente_retencion: bool = False
    total_productos: Optional[int] = 0
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Purchase Order ────────────────────────────────────────────────────────────

class POItemInput(BaseModel):
    product_id: UUID
    variant_id: Optional[UUID] = None
    descripcion: Optional[str] = None
    cantidad: Decimal = Field(ge=Decimal("0.001"))
    precio_unitario: Decimal = Field(ge=0)
    descuento_pct: Decimal = Field(default=0, ge=0, le=100)
    iva_tasa: Optional[Decimal] = None
    warehouse_id: Optional[UUID] = None
    fecha_entrega_esperada: Optional[date] = None


class POCreate(BaseModel):
    company_id: UUID
    supplier_id: UUID
    fecha_entrega_estimada: Optional[date] = None
    moneda: str = "PYG"
    tipo_cambio: Decimal = Decimal("1")
    items: list[POItemInput]
    observaciones: Optional[str] = None
    user_id: Optional[UUID] = None
    tipo_compra: str = "local"
    prioridad: str = "normal"
    condiciones_pago: Optional[str] = None
    dias_validez: int = 30
    shipping_cost: Decimal = Decimal("0")
    insurance_cost: Decimal = Decimal("0")
    customs_cost: Decimal = Decimal("0")
    otros_costos: Decimal = Decimal("0")
    created_by_name: Optional[str] = None
    seguimiento_numero: Optional[str] = None
    update_default_supplier: bool = False


class POUpdate(BaseModel):
    supplier_id: Optional[UUID] = None
    fecha_entrega_estimada: Optional[date] = None
    moneda: Optional[str] = None
    tipo_cambio: Optional[Decimal] = None
    items: Optional[list[POItemInput]] = None
    observaciones: Optional[str] = None
    tipo_compra: Optional[str] = None
    prioridad: Optional[str] = None
    estado: Optional[str] = None
    condiciones_pago: Optional[str] = None
    dias_validez: Optional[int] = None
    shipping_cost: Optional[Decimal] = None
    insurance_cost: Optional[Decimal] = None
    customs_cost: Optional[Decimal] = None
    otros_costos: Optional[Decimal] = None
    updated_by_name: Optional[str] = None
    update_default_supplier: bool = False


class POResponse(BaseModel):
    id: UUID
    company_id: UUID
    supplier_id: UUID
    numero: str
    fecha: datetime
    fecha_entrega_estimada: Optional[date] = None
    estado: str
    moneda: str
    tipo_cambio: Decimal
    subtotal: Optional[Decimal] = None
    descuento_total: Optional[Decimal] = None
    iva_10: Optional[Decimal] = None
    iva_5: Optional[Decimal] = None
    total: Optional[Decimal] = None
    observaciones: Optional[str] = None
    user_id: Optional[UUID] = None
    tipo_compra: Optional[str] = None
    prioridad: Optional[str] = None
    condiciones_pago: Optional[str] = None
    dias_validez: Optional[int] = None
    shipping_cost: Optional[Decimal] = None
    insurance_cost: Optional[Decimal] = None
    customs_cost: Optional[Decimal] = None
    otros_costos: Optional[Decimal] = None
    costo_landed_total: Optional[Decimal] = None
    fecha_envio: Optional[datetime] = None
    fecha_confirmacion_proveedor: Optional[datetime] = None
    aprobado_por: Optional[UUID] = None
    fecha_aprobacion: Optional[datetime] = None
    rechazado_motivo: Optional[str] = None
    sugerencia_id: Optional[UUID] = None
    seguimiento_numero: Optional[str] = None
    created_by_name: Optional[str] = None
    updated_by_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    supplier: Optional[SupplierResponse] = None

    model_config = ConfigDict(from_attributes=True)


class POWithItems(POResponse):
    items: list["POItemResponse"] = []


class POItemResponse(BaseModel):
    id: UUID
    purchase_order_id: UUID
    product_id: UUID
    variant_id: Optional[UUID] = None
    descripcion: Optional[str] = None
    cantidad: Decimal
    cantidad_recibida: Optional[Decimal] = None
    precio_unitario: Decimal
    descuento_pct: Optional[Decimal] = None
    iva_tasa: Optional[Decimal] = None
    total: Decimal
    costo_unitario_estimado: Optional[Decimal] = None
    fecha_entrega_esperada: Optional[date] = None
    fecha_entrega_real: Optional[date] = None
    warehouse_id: Optional[UUID] = None
    created_at: datetime
    sku: Optional[str] = None
    codigo_barra: Optional[str] = None
    unidad_medida: Optional[str] = "UN"
    precio_venta: Optional[Decimal] = None
    precio_regular: Optional[Decimal] = None
    costo_promedio: Optional[Decimal] = None
    ultimo_costo: Optional[Decimal] = None
    precio_mayorista: Optional[Decimal] = None
    precio_mayorista_min_qty: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)


class POCloseRequest(BaseModel):
    motivo: Optional[str] = None
    user_id: Optional[UUID] = None
    user_name: Optional[str] = None


class POHistoryResponse(BaseModel):
    id: UUID
    purchase_order_id: UUID
    estado_anterior: Optional[str] = None
    estado_nuevo: str
    cambiado_por: Optional[UUID] = None
    cambiado_por_nombre: Optional[str] = None
    observaciones: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Purchase Receipt ──────────────────────────────────────────────────────────

class ReceiptItemInput(BaseModel):
    product_id: UUID
    variant_id: Optional[UUID] = None
    cantidad_ordenada: Optional[Decimal] = None
    cantidad_recibida: Decimal = Field(default=Decimal("0"), ge=0)
    costo_unitario: Decimal = Field(default=Decimal("0"), ge=0)
    lote: Optional[str] = None
    fecha_vencimiento: Optional[datetime] = None
    cantidad_rechazada: Optional[Decimal] = None
    motivo_rechazo: Optional[str] = None
    batch_id: Optional[UUID] = None
    es_extraordinario: bool = False
    autorizado_por: Optional[UUID] = None
    autorizacion_motivo: Optional[str] = None

    @field_validator("fecha_vencimiento", mode="before")
    def _clean_empty_dt(cls, v):
        if v == "" or v is None:
            return None
        return v

    @field_validator("autorizado_por", "batch_id", "variant_id", mode="before")
    def _clean_empty_uuid(cls, v):
        if v == "" or v is None:
            return None
        if isinstance(v, UUID):
            return v
        try:
            return UUID(str(v).strip())
        except Exception:
            return None

    @field_validator("lote", "motivo_rechazo", "autorizacion_motivo", mode="before")
    def _clean_empty_str(cls, v):
        if v is None:
            return None
        s = str(v).strip()
        return s if s else None


class ReceiptCreate(BaseModel):
    company_id: Optional[UUID] = None
    purchase_order_id: Optional[UUID] = None
    supplier_id: Optional[UUID] = None
    warehouse_id: Optional[UUID] = None
    proveedor_ref: Optional[str] = None
    tipo_recepcion: str = "compra_directa"  # compra_directa | consignacion_remision
    numero_remision: Optional[str] = None
    total_brl: Optional[Decimal] = None
    tipo_cambio: Optional[Decimal] = None
    total_factura_impreso: Optional[Decimal] = None
    items: list[ReceiptItemInput]
    observaciones: Optional[str] = None
    user_id: Optional[UUID] = None
    cerrar_saldo_pendiente: bool = False

    @field_validator("company_id", "purchase_order_id", "supplier_id", "warehouse_id", "user_id", mode="before")
    def _clean_empty_uuids_create(cls, v):
        if v == "" or v is None:
            return None
        if isinstance(v, UUID):
            return v
        try:
            return UUID(str(v).strip())
        except Exception:
            return None


class ReceiptResponse(BaseModel):
    id: UUID
    company_id: UUID
    purchase_order_id: Optional[UUID] = None
    supplier_id: UUID
    warehouse_id: UUID
    numero: str
    fecha: datetime
    total: Decimal
    proveedor_ref: Optional[str] = None
    tipo_recepcion: str = "compra_directa"
    numero_remision: Optional[str] = None
    estado: str
    observaciones: Optional[str] = None
    user_id: Optional[UUID] = None
    user_name: Optional[str] = None
    requiere_revision: bool = False
    motivo_revision: Optional[str] = None
    created_at: datetime
    supplier: Optional[SupplierResponse] = None

    model_config = ConfigDict(from_attributes=True)


class ReceiptWithItems(ReceiptResponse):
    items: list["ReceiptItemResponse"] = []


class ReceiptItemResponse(BaseModel):
    id: UUID
    receipt_id: UUID
    product_id: UUID
    producto_nombre: Optional[str] = None
    producto_sku: Optional[str] = None
    variant_id: Optional[UUID] = None
    cantidad_ordenada: Optional[Decimal] = None
    cantidad_recibida: Decimal
    costo_unitario: Decimal
    batch_id: Optional[UUID] = None
    cantidad_rechazada: Optional[Decimal] = None
    motivo_rechazo: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Purchase Requisition ──────────────────────────────────────────────────────

class RequisitionItemInput(BaseModel):
    product_id: UUID
    variant_id: Optional[UUID] = None
    descripcion: Optional[str] = None
    cantidad_solicitada: Decimal = Field(ge=Decimal("0.001"))
    precio_estimado: Optional[Decimal] = None
    observaciones: Optional[str] = None


class RequisitionCreate(BaseModel):
    company_id: UUID
    fecha_necesidad: Optional[date] = None
    departamento: Optional[str] = None
    solicitante_id: Optional[UUID] = None
    solicitante_nombre: Optional[str] = None
    prioridad: str = "normal"
    moneda: str = "PYG"
    items: list[RequisitionItemInput]
    motivo: Optional[str] = None
    observaciones: Optional[str] = None
    user_id: Optional[UUID] = None


class RequisitionUpdate(BaseModel):
    fecha_necesidad: Optional[date] = None
    departamento: Optional[str] = None
    prioridad: Optional[str] = None
    items: Optional[list[RequisitionItemInput]] = None
    motivo: Optional[str] = None
    observaciones: Optional[str] = None
    rechazado_motivo: Optional[str] = None


class RequisitionResponse(BaseModel):
    id: UUID
    company_id: UUID
    numero: str
    fecha: datetime
    fecha_necesidad: Optional[date] = None
    departamento: Optional[str] = None
    solicitante_id: Optional[UUID] = None
    solicitante_nombre: Optional[str] = None
    estado: str
    prioridad: Optional[str] = None
    moneda: Optional[str] = None
    subtotal: Optional[Decimal] = None
    total: Optional[Decimal] = None
    motivo: Optional[str] = None
    observaciones: Optional[str] = None
    aprobado_por: Optional[UUID] = None
    fecha_aprobacion: Optional[datetime] = None
    rechazado_motivo: Optional[str] = None
    purchase_order_id: Optional[UUID] = None
    user_id: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RequisitionWithItems(RequisitionResponse):
    items: list["RequisitionItemResponse"] = []


class RequisitionItemResponse(BaseModel):
    id: UUID
    requisition_id: UUID
    product_id: UUID
    variant_id: Optional[UUID] = None
    descripcion: Optional[str] = None
    cantidad_solicitada: Decimal
    cantidad_aprobada: Optional[Decimal] = None
    precio_estimado: Optional[Decimal] = None
    total_estimado: Optional[Decimal] = None
    observaciones: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Supplier Contract ─────────────────────────────────────────────────────────

class ContractItemInput(BaseModel):
    product_id: UUID
    variant_id: Optional[UUID] = None
    precio_acordado: Decimal = Field(ge=0)
    moneda: str = "PYG"
    cantidad_minima: Optional[Decimal] = None
    descuento_pct: Decimal = Field(default=0, ge=0, le=100)


class ContractCreate(BaseModel):
    company_id: UUID
    supplier_id: UUID
    nombre: Optional[str] = None
    fecha_inicio: Optional[date] = None
    fecha_fin: Optional[date] = None
    moneda: str = "PYG"
    tipo_cambio_fijo: Optional[Decimal] = None
    condiciones_pago: Optional[str] = None
    plazo_entrega_dias: Optional[int] = None
    monto_minimo_mensual: Optional[Decimal] = None
    monto_maximo_mensual: Optional[Decimal] = None
    items: list[ContractItemInput]
    observaciones: Optional[str] = None
    user_id: Optional[UUID] = None


class ContractUpdate(BaseModel):
    nombre: Optional[str] = None
    fecha_inicio: Optional[date] = None
    fecha_fin: Optional[date] = None
    moneda: Optional[str] = None
    tipo_cambio_fijo: Optional[Decimal] = None
    condiciones_pago: Optional[str] = None
    plazo_entrega_dias: Optional[int] = None
    monto_minimo_mensual: Optional[Decimal] = None
    monto_maximo_mensual: Optional[Decimal] = None
    activo: Optional[bool] = None
    items: Optional[list[ContractItemInput]] = None
    observaciones: Optional[str] = None


class ContractItemResponse(BaseModel):
    id: UUID
    contract_id: UUID
    product_id: UUID
    variant_id: Optional[UUID] = None
    precio_acordado: Decimal
    moneda: Optional[str] = None
    cantidad_minima: Optional[Decimal] = None
    descuento_pct: Optional[Decimal] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ContractResponse(BaseModel):
    id: UUID
    company_id: UUID
    supplier_id: UUID
    numero: str
    nombre: Optional[str] = None
    fecha_inicio: Optional[date] = None
    fecha_fin: Optional[date] = None
    moneda: Optional[str] = None
    tipo_cambio_fijo: Optional[Decimal] = None
    condiciones_pago: Optional[str] = None
    plazo_entrega_dias: Optional[int] = None
    monto_minimo_mensual: Optional[Decimal] = None
    monto_maximo_mensual: Optional[Decimal] = None
    activo: bool
    observaciones: Optional[str] = None
    user_id: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime
    items: list[ContractItemResponse] = []

    model_config = ConfigDict(from_attributes=True)


# ── Supplier Evaluation ───────────────────────────────────────────────────────

class EvaluationCreate(BaseModel):
    company_id: UUID
    supplier_id: UUID
    periodo: Optional[str] = None
    puntaje_calidad: Optional[Decimal] = Field(default=None, ge=0, le=10)
    puntaje_entrega: Optional[Decimal] = Field(default=None, ge=0, le=10)
    puntaje_precio: Optional[Decimal] = Field(default=None, ge=0, le=10)
    puntaje_atencion: Optional[Decimal] = Field(default=None, ge=0, le=10)
    ordenes_completadas: Optional[int] = 0
    ordenes_totales: Optional[int] = 0
    entregas_a_tiempo: Optional[int] = 0
    entregas_totales: Optional[int] = 0
    comentarios: Optional[str] = None
    user_id: Optional[UUID] = None


class EvaluationResponse(BaseModel):
    id: UUID
    company_id: UUID
    supplier_id: UUID
    fecha: datetime
    periodo: Optional[str] = None
    puntaje_calidad: Optional[Decimal] = None
    puntaje_entrega: Optional[Decimal] = None
    puntaje_precio: Optional[Decimal] = None
    puntaje_atencion: Optional[Decimal] = None
    puntaje_total: Optional[Decimal] = None
    ordenes_completadas: Optional[int] = None
    ordenes_totales: Optional[int] = None
    entregas_a_tiempo: Optional[int] = None
    entregas_totales: Optional[int] = None
    comentarios: Optional[str] = None
    user_id: Optional[UUID] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SupplierPerformanceResponse(BaseModel):
    supplier_id: UUID
    razon_social: str
    total_orders: int
    total_spent: Decimal
    on_time_rate: Optional[Decimal] = None
    avg_quality_score: Optional[Decimal] = None
    avg_price_score: Optional[Decimal] = None
    avg_delivery_score: Optional[Decimal] = None
    avg_attention_score: Optional[Decimal] = None
    overall_rating: Optional[Decimal] = None
    last_evaluation_date: Optional[datetime] = None


# ── Supplier Price History ────────────────────────────────────────────────────

class PriceHistoryResponse(BaseModel):
    id: UUID
    supplier_id: UUID
    product_id: UUID
    precio: Decimal
    moneda: Optional[str] = None
    fecha: datetime
    purchase_order_id: Optional[UUID] = None
    notas: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# ── Forecasting ───────────────────────────────────────────────────────────────

class ForecastRuleCreate(BaseModel):
    company_id: UUID
    nombre: str = Field(min_length=2, max_length=100)
    tipo: str = Field(min_length=2, max_length=30)
    product_id: Optional[UUID] = None
    categoria_id: Optional[UUID] = None
    metodo: str = "promedio_movil"
    dias_historial: int = 90
    dias_proyeccion: int = 30
    nivel_servicio: Decimal = Decimal("95")
    lead_time_dias: int = 7
    lead_time_variacion: int = 2
    stock_seguridad_dias: int = 7
    multiplo_pedido: Decimal = Decimal("1")
    minimo_pedido: Optional[Decimal] = None
    maximo_pedido: Optional[Decimal] = None
    stock_maximo: Optional[Decimal] = None
    stock_minimo: Optional[Decimal] = None
    proveedor_preferido_id: Optional[UUID] = None


class ForecastRuleUpdate(BaseModel):
    nombre: Optional[str] = None
    activo: Optional[bool] = None
    tipo: Optional[str] = None
    product_id: Optional[UUID] = None
    categoria_id: Optional[UUID] = None
    metodo: Optional[str] = None
    dias_historial: Optional[int] = None
    dias_proyeccion: Optional[int] = None
    nivel_servicio: Optional[Decimal] = None
    lead_time_dias: Optional[int] = None
    lead_time_variacion: Optional[int] = None
    stock_seguridad_dias: Optional[int] = None
    multiplo_pedido: Optional[Decimal] = None
    minimo_pedido: Optional[Decimal] = None
    maximo_pedido: Optional[Decimal] = None
    stock_maximo: Optional[Decimal] = None
    stock_minimo: Optional[Decimal] = None
    proveedor_preferido_id: Optional[UUID] = None


class ForecastRuleResponse(BaseModel):
    id: UUID
    company_id: UUID
    nombre: str
    activo: bool
    tipo: str
    product_id: Optional[UUID] = None
    categoria_id: Optional[UUID] = None
    metodo: Optional[str] = None
    dias_historial: Optional[int] = None
    dias_proyeccion: Optional[int] = None
    nivel_servicio: Optional[Decimal] = None
    lead_time_dias: Optional[int] = None
    lead_time_variacion: Optional[int] = None
    stock_seguridad_dias: Optional[int] = None
    multiplo_pedido: Optional[Decimal] = None
    minimo_pedido: Optional[Decimal] = None
    maximo_pedido: Optional[Decimal] = None
    stock_maximo: Optional[Decimal] = None
    stock_minimo: Optional[Decimal] = None
    proveedor_preferido_id: Optional[UUID] = None
    ultima_ejecucion: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ForecastProjectionResponse(BaseModel):
    id: UUID
    rule_id: Optional[UUID] = None
    product_id: UUID
    fecha_proyeccion: date
    demanda_pronosticada: Optional[Decimal] = None
    demanda_real: Optional[Decimal] = None
    confianza: Optional[Decimal] = None

    model_config = ConfigDict(from_attributes=True)


# ── Purchase Suggestions ──────────────────────────────────────────────────────

class PurchaseSuggestionResponse(BaseModel):
    id: UUID
    company_id: UUID
    product_id: UUID
    variant_id: Optional[UUID] = None
    supplier_id: Optional[UUID] = None
    cantidad_sugerida: Decimal
    precio_estimado: Optional[Decimal] = None
    total_estimado: Optional[Decimal] = None
    moneda: Optional[str] = None
    motivo: str
    detalle: Optional[str] = None
    urgencia: Optional[str] = None
    confianza: Optional[Decimal] = None
    stock_actual: Optional[Decimal] = None
    stock_seguridad: Optional[Decimal] = None
    demanda_diaria_promedio: Optional[Decimal] = None
    dias_cobertura: Optional[int] = None
    lead_time_dias: Optional[int] = None
    estado: Optional[str] = None
    purchase_order_id: Optional[UUID] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Purchase Budgets ──────────────────────────────────────────────────────────

class BudgetCreate(BaseModel):
    company_id: UUID
    nombre: str = Field(min_length=2, max_length=100)
    anio: int = Field(ge=2020, le=2100)
    mes: Optional[int] = Field(default=None, ge=1, le=12)
    tipo: str = "mensual"
    moneda: str = "PYG"
    monto_presupuestado: Decimal = Field(ge=0)
    categoria_id: Optional[UUID] = None
    departamento: Optional[str] = None
    observaciones: Optional[str] = None
    user_id: Optional[UUID] = None


class BudgetUpdate(BaseModel):
    nombre: Optional[str] = None
    monto_presupuestado: Optional[Decimal] = None
    activo: Optional[bool] = None
    observaciones: Optional[str] = None


class BudgetResponse(BaseModel):
    id: UUID
    company_id: UUID
    nombre: str
    anio: int
    mes: Optional[int] = None
    tipo: Optional[str] = None
    moneda: Optional[str] = None
    monto_presupuestado: Decimal
    monto_ejecutado: Optional[Decimal] = None
    monto_disponible: Optional[Decimal] = None
    categoria_id: Optional[UUID] = None
    departamento: Optional[str] = None
    activo: bool
    observaciones: Optional[str] = None
    user_id: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BudgetConsumptionResponse(BaseModel):
    budget_id: UUID
    nombre: str
    anio: int
    mes: Optional[int] = None
    monto_presupuestado: Decimal
    monto_ejecutado: Decimal
    monto_disponible: Decimal
    porcentaje_ejecutado: Decimal  # 0-100


# ── Reports ───────────────────────────────────────────────────────────────────

class SpendBySupplierResponse(BaseModel):
    supplier_id: UUID
    razon_social: str
    cantidad_ordenes: int
    total_gastado: Decimal
    moneda: str


class SpendByCategoryResponse(BaseModel):
    category_id: Optional[UUID] = None
    categoria_nombre: str
    cantidad_productos: int
    total_gastado: Decimal


class PriceVarianceResponse(BaseModel):
    product_id: UUID
    nombre: str
    average_price: Decimal
    min_price: Decimal
    max_price: Decimal
    variance_pct: Decimal  # ((max - min) / min) * 100
    last_purchase_date: Optional[datetime] = None
    last_supplier: Optional[str] = None


class PurchaseKPIsResponse(BaseModel):
    total_pos: int
    total_gastado: Decimal
    total_iva: Decimal
    prom_pedido: Decimal
    proveedores_activos: int
    ordenes_pendientes: int
    ordenes_atrasadas: int
    ahorro_estimado: Decimal
    cumplimiento_rate: Optional[Decimal] = None


# ── RFQ / Cotizacion comparativa ────────────────────────────────────────────────

class RfqItemInput(BaseModel):
    product_id: UUID
    variant_id: Optional[UUID] = None
    descripcion: Optional[str] = None
    cantidad_solicitada: Decimal


class RfqCreate(BaseModel):
    company_id: UUID
    requisition_id: Optional[UUID] = None
    fecha_limite: Optional[date] = None
    motivo: Optional[str] = None
    observaciones: Optional[str] = None
    items: Optional[list[RfqItemInput]] = None  # si no se manda, se toman de la requisicion
    supplier_ids: list[UUID] = Field(min_length=2)
    user_id: Optional[UUID] = None


class RfqItemResponse(BaseModel):
    id: UUID
    rfq_id: UUID
    product_id: UUID
    variant_id: Optional[UUID] = None
    descripcion: Optional[str] = None
    cantidad_solicitada: Decimal
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RfqResponseItemInput(BaseModel):
    product_id: UUID
    precio_unitario: Decimal = Field(ge=0)
    plazo_entrega_dias: Optional[int] = None


class RfqResponseSubmit(BaseModel):
    plazo_entrega_dias: Optional[int] = None
    observaciones: Optional[str] = None
    items: list[RfqResponseItemInput]


class RfqResponseItemResponse(BaseModel):
    id: UUID
    response_id: UUID
    rfq_item_id: UUID
    product_id: UUID
    precio_unitario: Decimal
    plazo_entrega_dias: Optional[int] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RfqResponseResponse(BaseModel):
    id: UUID
    rfq_id: UUID
    supplier_id: UUID
    estado: str
    fecha_respuesta: Optional[datetime] = None
    plazo_entrega_dias: Optional[int] = None
    observaciones: Optional[str] = None
    supplier: Optional[SupplierResponse] = None
    items: list[RfqResponseItemResponse] = []
    total_cotizado: Optional[Decimal] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RfqResponse(BaseModel):
    id: UUID
    company_id: UUID
    requisition_id: Optional[UUID] = None
    numero: str
    fecha: datetime
    fecha_limite: Optional[date] = None
    estado: str
    motivo: Optional[str] = None
    observaciones: Optional[str] = None
    ganador_supplier_id: Optional[UUID] = None
    purchase_order_id: Optional[UUID] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RfqWithDetail(RfqResponse):
    items: list[RfqItemResponse] = []
    responses: list[RfqResponseResponse] = []


class RfqAwardRequest(BaseModel):
    supplier_id: UUID
    user_id: Optional[UUID] = None
    user_name: Optional[str] = None


# ── Smart Replenishment & Demand Forecast (AI) ────────────────────────────────

class SmartReplenishmentRequest(BaseModel):
    company_id: UUID
    supplier_id: Optional[UUID] = None
    categoria_id: Optional[UUID] = None
    dias_cobertura: int = 30
    lead_time_dias: int = 3
    dias_historial_ventas: int = 30
    factor_fin_semana: bool = False
    factor_fin_mes: bool = False
    factor_clima: str = "normal"  # normal, calor, frio, lluvia
    factor_evento: str = "normal"  # normal, feriado, semana_santa, fin_de_ano
    solo_quiebre_o_bajo: bool = False
    search: Optional[str] = None
    limit: Optional[int] = 20000



class SmartReplenishmentItem(BaseModel):
    product_id: UUID
    nombre: str
    sku: Optional[str] = None
    codigo_barra: Optional[str] = None
    unidad_medida: str = "UN"
    categoria_id: Optional[UUID] = None
    categoria_nombre: Optional[str] = None
    stock_actual: float
    stock_deficit: Optional[float] = 0.0
    stock_en_transito: float = 0.0
    ventas_periodo: float
    ventas_mes_actual: float = 0.0
    ventas_mes_1: float = 0.0
    ventas_mes_2: float = 0.0
    ventas_mes_3: float = 0.0
    ventas_mes_4: float = 0.0
    costo_promedio: float = 0.0
    ultimo_costo: float = 0.0
    precio_venta: Optional[float] = 0.0
    precio_mayorista: Optional[float] = None
    precio_mayorista_min_qty: Optional[int] = None
    variacion_costo_pct: Optional[float] = 0.0
    pulso_tendencia: Optional[str] = "estable"  # "acelerando", "estable", "desacelerando"
    tiene_promocion_detectada: bool = False
    promocion_info: Optional[str] = None
    proveedor_oficial_id: Optional[UUID] = None
    proveedor_oficial_nombre: Optional[str] = None
    ultimo_proveedor_id: Optional[UUID] = None
    ultimo_proveedor_nombre: Optional[str] = None
    demanda_diaria_base: float
    multiplicador_estacional: float
    demanda_diaria_ajustada: float
    dias_stock_restantes: float
    autonomia_estado: str  # critico, bajo, optimo, sobrestock
    stock_seguridad: Optional[float] = None
    punto_reorden: Optional[float] = None
    target_stock: Optional[float] = None
    cantidad_sugerida: float
    costo_unitario_estimado: float
    subtotal_estimado: float
    iva_tasa: float
    explicacion_ia: str
    generada_automaticamente: Optional[bool] = True
    activo: bool = True


class SmartReplenishmentResponse(BaseModel):
    total_evaluados: int
    total_quiebres: int
    total_bajos: int
    total_sugeridos: int
    monto_total_estimado: float
    meses_labels: list[str] = []
    mes_actual_label: Optional[str] = None
    items: list[SmartReplenishmentItem]


class CreatePOFromReplenishmentRequest(BaseModel):
    company_id: UUID
    supplier_id: UUID
    fecha_entrega_estimada: Optional[date] = None
    moneda: str = "PYG"
    prioridad: str = "normal"
    condiciones_pago: Optional[str] = None
    observaciones: Optional[str] = None
    user_id: Optional[UUID] = None
    user_name: Optional[str] = None
    items: list[POItemInput]


class GenerateMultiPOItem(BaseModel):
    product_id: UUID
    variant_id: Optional[UUID] = None
    descripcion: Optional[str] = None
    cantidad: float
    precio_unitario: float
    descuento_pct: Optional[float] = 0.0
    iva_tasa: Optional[float] = 10.0


class MultiPOGroup(BaseModel):
    supplier_id: UUID
    fecha_entrega_estimada: Optional[date] = None
    moneda: str = "PYG"
    prioridad: str = "normal"
    condiciones_pago: Optional[str] = None
    observaciones: Optional[str] = None
    items: list[GenerateMultiPOItem]


class GenerateMultiPORequest(BaseModel):
    company_id: UUID
    user_id: Optional[UUID] = None
    user_name: Optional[str] = None
    orders: list[MultiPOGroup]


class GenerateMultiPOResponse(BaseModel):
    total_created: int
    orders: list[POResponse]

class LostDemandCreate(BaseModel):
    company_id: UUID
    producto_nombre: str
    categoria: Optional[str] = None
    marca: Optional[str] = None
    notas: Optional[str] = None
    cliente_nombre: Optional[str] = None
    cliente_contacto: Optional[str] = None
    customer_id: Optional[UUID] = None
    urgencia: str = "normal"
    cajero_id: Optional[UUID] = None
    cajero_nombre: Optional[str] = None
    caja_id: Optional[str] = None


class LostDemandUpdate(BaseModel):
    estado: Optional[str] = None
    notas: Optional[str] = None
    orden_compra_id: Optional[UUID] = None


class LostDemandResponse(BaseModel):
    id: UUID
    company_id: UUID
    producto_nombre: str
    categoria: Optional[str] = None
    marca: Optional[str] = None
    notas: Optional[str] = None
    cliente_nombre: Optional[str] = None
    cliente_contacto: Optional[str] = None
    customer_id: Optional[UUID] = None
    urgencia: str = "normal"
    cajero_id: Optional[UUID] = None
    cajero_nombre: Optional[str] = None
    caja_id: Optional[str] = None
    estado: str
    orden_compra_id: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── INBOX IMAP Y FACTURAS SIFEN ───────────────────────────────────────────────

class PurchaseInboxConfigCreate(BaseModel):
    company_id: UUID
    imap_host: str
    imap_port: int = 993
    imap_user: str
    imap_password: str
    imap_ssl: bool = True
    imap_folder: str = "INBOX"
    activo: bool = True


class PurchaseInboxConfigUpdate(BaseModel):
    imap_host: Optional[str] = None
    imap_port: Optional[int] = None
    imap_user: Optional[str] = None
    imap_password: Optional[str] = None
    imap_ssl: Optional[bool] = None
    imap_folder: Optional[str] = None
    activo: Optional[bool] = None


class PurchaseInboxConfigResponse(BaseModel):
    id: UUID
    company_id: UUID
    imap_host: str
    imap_port: int
    imap_user: str
    imap_ssl: bool
    imap_folder: str
    activo: bool
    ultimo_sync: Optional[datetime] = None
    ultimo_error: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SyncInboxResponse(BaseModel):
    success: bool
    emails_procesados: int = 0
    facturas_nuevas: int = 0
    facturas_existentes: int = 0
    errores: list[str] = []
    facturas: list[dict] = []
    error: Optional[str] = None


class UploadXmlResponse(BaseModel):
    success: bool
    factura_id: Optional[str] = None
    numero_factura: Optional[str] = None
    timbrado: Optional[str] = None
    cdc: Optional[str] = None
    supplier_id: Optional[str] = None
    supplier_nombre: Optional[str] = None
    total: Optional[float] = None
    items_count: int = 0
    items_mapeados: int = 0
    purchase_order_id: Optional[str] = None
    purchase_order_numero: Optional[str] = None
    mensaje: Optional[str] = None
    matching: Optional[dict] = None
    error: Optional[str] = None


# ── 3-WAY MATCH Y DISCREPANCIAS ───────────────────────────────────────────────

class Perform3WayMatchRequest(BaseModel):
    invoice_id: UUID
    user_id: Optional[UUID] = None


class AssociatePurchaseOrderRequest(BaseModel):
    purchase_order_id: UUID
    user_id: Optional[UUID] = None


class AssociateReceiptRequest(BaseModel):
    receipt_id: UUID
    user_id: Optional[UUID] = None


class ApproveMatchingRequest(BaseModel):
    motivo_aprobacion: str
    user_id: Optional[UUID] = None


class MatchItemLine(BaseModel):
    product_id: Optional[str] = None
    descripcion: str
    codigo_proveedor: Optional[str] = None
    cantidad_ordenada: Optional[float] = None
    cantidad_recibida: float
    cantidad_rechazada: float = 0
    cantidad_facturada: float
    precio_orden: Optional[float] = None
    precio_facturado: float
    diferencia_cantidad: float
    diferencia_precio: float
    diferencia_monto: float
    estado: str
    motivos: str


class AdjustInvoiceTotalRequest(BaseModel):
    total_factura_impreso: Decimal
    motivo: Optional[str] = None
    user_id: Optional[str] = None


class Perform3WayMatchResponse(BaseModel):
    invoice_id: str
    numero_factura: str
    timbrado: Optional[str] = None
    cdc: Optional[str] = None
    comprobante_url: Optional[str] = None
    xml_sifen_url: Optional[str] = None
    purchase_order_id: Optional[str] = None
    purchase_order_numero: Optional[str] = None
    purchase_order_total: Optional[float] = None
    diferencia_pedido_monto: Optional[float] = None
    receipt_id: Optional[str] = None
    receipt_numero: Optional[str] = None
    estado_match: str  # conciliado_100, discrepancia_detectada, conforme_pendiente_recepcion, sin_orden_ni_recepcion
    estado_matching: Optional[str] = None
    match_pedido_exacto: Optional[bool] = None
    mensaje: Optional[str] = None
    bloqueada_para_pago: bool
    motivo_bloqueo: Optional[str] = None
    total_facturado: float
    total_factura: Optional[float] = None
    total_recibido_val: float
    total_calculado_recepcion: Optional[float] = None
    total_discrepancia_monto: float
    diferencia_total: Optional[float] = None
    monto_neto_a_pagar: float
    solicitud_nc: Optional[dict] = None
    nc_request_generada: Optional[dict] = None
    items: list[dict]
    discrepancias: Optional[list[dict]] = None
    items_faltantes_po: Optional[list[dict]] = None


# ── SOLICITUDES Y RESOLUCIÓN DE NOTAS DE CRÉDITO ──────────────────────────────

class SupplierNcRequestResponse(BaseModel):
    id: UUID
    company_id: UUID
    supplier_id: UUID
    invoice_id: UUID
    receipt_id: Optional[UUID] = None
    purchase_order_id: Optional[UUID] = None
    numero_solicitud: str
    tipo_motivo: str
    monto_reclamado: Decimal
    estado: str  # pendiente_entrega, entregada_parcial, resuelta, rechazada
    nc_recibida_numero: Optional[str] = None
    nc_recibida_timbrado: Optional[str] = None
    nc_recibida_cdc: Optional[str] = None
    nc_recibida_monto: Optional[Decimal] = None
    nc_recibida_fecha: Optional[date] = None
    observaciones: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    resolved_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class SupplierNcItemInput(BaseModel):
    numero: str
    timbrado: str
    monto: Decimal
    fecha: Optional[date] = None
    cdc: Optional[str] = None


class ResolveSupplierNcRequest(BaseModel):
    nc_recibida_numero: Optional[str] = None
    nc_recibida_timbrado: Optional[str] = None
    nc_recibida_monto: Optional[Decimal] = None
    nc_recibida_fecha: Optional[date] = None
    nc_recibida_cdc: Optional[str] = None
    notas_credito: Optional[list[SupplierNcItemInput]] = None
    observaciones: Optional[str] = None
    user_id: Optional[UUID] = None


# ── Devoluciones a Proveedor en Compras ────────────────────────────────────────

class SupplierProductItemResponse(BaseModel):
    id: str
    nombre: str
    sku: Optional[str] = None
    codigo_barra: Optional[str] = None
    costo_promedio: float = 0.0
    unidad_medida: str = "UN"


class ProductInvoiceOptionResponse(BaseModel):
    invoice_id: str
    numero_factura: str
    timbrado: Optional[str] = None
    fecha_emision: Optional[str] = None
    cantidad_comprada: float = 0.0
    precio_unitario: float = 0.0
    item_total: float = 0.0
    saldo_pendiente_factura: float = 0.0


class SupplierReturnItemInput(BaseModel):
    producto_id: UUID
    factura_id: Optional[UUID] = None
    factura_numero: Optional[str] = None
    cantidad: Decimal = Field(..., gt=0)
    valor_unitario: Decimal = Field(..., ge=0)
    motivo: str = "vencido"  # vencido, danado, sobrestock, acuerdo_comercial, orden_incorrecta, calidad_insuficiente, otro
    lote: Optional[str] = None
    fecha_vencimiento: Optional[date] = None
    detalle: Optional[str] = None


class SupplierReturnCreateInput(BaseModel):
    proveedor_id: UUID
    warehouse_id: Optional[UUID] = None
    tipo: str = "devolucion"  # devolucion, recall
    fecha_estimada_retiro: Optional[date] = None
    observaciones: Optional[str] = None
    items: List[SupplierReturnItemInput]


class SupplierReturnRejectInput(BaseModel):
    motivo_rechazo: str


class SupplierReturnUpdateInput(BaseModel):
    proveedor_id: Optional[UUID] = None
    warehouse_id: Optional[UUID] = None
    tipo: Optional[str] = "devolucion"
    fecha_estimada_retiro: Optional[date] = None
    observaciones: Optional[str] = None
    items: List[SupplierReturnItemInput]


class SupplierReturnNCItem(BaseModel):
    numero: str
    timbrado: Optional[str] = None
    fecha: Optional[date] = None
    monto: Decimal
    factura_id: Optional[UUID] = None
    factura_numero: Optional[str] = None
    motivo: Optional[str] = None
    observaciones: Optional[str] = None
    ya_reconocida: Optional[bool] = False  # True si ya fue recibida por acciones/previo (no duplicar en monedero)


class SupplierReturnCompleteInput(BaseModel):
    nota_credito_numero: Optional[str] = None
    notas_credito: Optional[List[SupplierReturnNCItem]] = None
    enviar_a_perdida: Optional[bool] = False
    monto_perdida: Optional[Decimal] = None
    motivo_perdida: Optional[str] = None


class SupplierReturnAddNCInput(BaseModel):
    notas_credito: List[SupplierReturnNCItem]
    enviar_a_perdida: Optional[bool] = False
    monto_perdida: Optional[Decimal] = None
    motivo_perdida: Optional[str] = None


SupplierReturnItemInput.model_rebuild()
SupplierReturnCreateInput.model_rebuild()
SupplierReturnUpdateInput.model_rebuild()
SupplierReturnRejectInput.model_rebuild()
SupplierReturnCompleteInput.model_rebuild()
SupplierReturnNCItem.model_rebuild()
SupplierReturnAddNCInput.model_rebuild()


class SupplierPriceComparisonItem(BaseModel):
    supplier_id: UUID
    razon_social: str
    nombre_fantasia: Optional[str] = None
    ruc: Optional[str] = None
    telefono: Optional[str] = None
    es_habitual: bool = False
    ultimo_precio: Decimal
    mejor_precio: Decimal
    moneda: str = "PYG"
    fecha_ultima_compra: Optional[datetime] = None
    origen: str = "orden_compra"  # "orden_compra", "factura", "contrato", "catalogo"
    referencia_doc: Optional[str] = None
    es_mas_barato: bool = False
    ahorro_vs_habitual: Optional[Decimal] = None
    ahorro_pct: Optional[Decimal] = None


class ProductSupplierComparisonResponse(BaseModel):
    product_id: UUID
    nombre: str
    sku: Optional[str] = None
    codigo_barra: Optional[str] = None
    costo_unitario_actual: Decimal
    ultimo_costo: Decimal
    habitual_supplier_id: Optional[UUID] = None
    habitual_supplier_nombre: Optional[str] = None
    mejor_precio: Optional[Decimal] = None
    mejor_supplier_id: Optional[UUID] = None
    mejor_supplier_nombre: Optional[str] = None
    ahorro_maximo_gs: Decimal = Decimal("0")
    ahorro_maximo_pct: Decimal = Decimal("0")
    proveedores: list[SupplierPriceComparisonItem]


# ── Mercaderías en Consignación (Scan-Based Trading / VMI) ────────────────────

class ConsignmentSettlementItemPreview(BaseModel):
    product_id: UUID
    product_sku: str
    product_nombre: str
    stock_actual: Decimal = Decimal("0")
    entradas_remision: Decimal = Decimal("0")
    ventas_pos: Decimal = Decimal("0")
    devoluciones_rtv: Decimal = Decimal("0")
    unidades_a_liquidar: Decimal = Decimal("0")
    costo_unitario: Decimal = Decimal("0")
    precio_venta: Decimal = Decimal("0")
    total_costo: Decimal = Decimal("0")
    total_venta: Decimal = Decimal("0")
    margen_ganancia: Decimal = Decimal("0")


class ConsignmentSettlementPreview(BaseModel):
    supplier_id: UUID
    supplier_nombre: str
    supplier_ruc: Optional[str] = None
    fecha_desde: date
    fecha_hasta: date
    items: list[ConsignmentSettlementItemPreview] = []
    total_unidades_recibidas: Decimal = Decimal("0")
    total_unidades_vendidas: Decimal = Decimal("0")
    total_unidades_devueltas: Decimal = Decimal("0")
    total_unidades_liquidadas: Decimal = Decimal("0")
    total_costo_liquidado: Decimal = Decimal("0")
    total_recaudado_pos: Decimal = Decimal("0")
    margen_ganancia: Decimal = Decimal("0")


class ConsignmentSettlementItemCreate(BaseModel):
    product_id: UUID
    stock_inicial: Optional[Decimal] = Decimal("0")
    cantidad_recibida: Optional[Decimal] = Decimal("0")
    cantidad_vendida: Optional[Decimal] = Decimal("0")
    cantidad_devuelta: Optional[Decimal] = Decimal("0")
    stock_final_teorico: Optional[Decimal] = Decimal("0")
    stock_fisico_remanente: Optional[Decimal] = Decimal("0")
    diferencia_merma: Optional[Decimal] = Decimal("0")
    unidades_a_liquidar: Decimal
    costo_unitario: Decimal
    precio_venta_promedio: Optional[Decimal] = Decimal("0")
    total_costo: Decimal
    total_venta: Optional[Decimal] = Decimal("0")
    margen_ganancia: Optional[Decimal] = Decimal("0")


class ConsignmentSettlementCreate(BaseModel):
    company_id: UUID
    supplier_id: UUID
    fecha_desde: date
    fecha_hasta: date
    numero_factura_proveedor: Optional[str] = None
    timbrado_factura: Optional[str] = None
    fecha_vencimiento_factura: Optional[date] = None
    observaciones: Optional[str] = None
    user_id: Optional[UUID] = None
    items: Optional[list[ConsignmentSettlementItemCreate]] = None


class ConsignmentSettlementItemResponse(BaseModel):
    id: UUID
    product_id: UUID
    product_nombre: Optional[str] = None
    product_sku: Optional[str] = None
    stock_inicial: Decimal
    cantidad_recibida: Decimal
    cantidad_vendida: Decimal
    cantidad_devuelta: Decimal
    stock_final_teorico: Decimal
    stock_fisico_remanente: Decimal
    diferencia_merma: Decimal
    unidades_a_liquidar: Decimal
    costo_unitario: Decimal
    precio_venta_promedio: Decimal
    total_costo: Decimal
    total_venta: Decimal
    margen_ganancia: Decimal
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ConsignmentSettlementResponse(BaseModel):
    id: UUID
    company_id: UUID
    supplier_id: UUID
    supplier_nombre: Optional[str] = None
    numero: str
    fecha_desde: date
    fecha_hasta: date
    estado: str
    total_unidades_recibidas: Decimal
    total_unidades_vendidas: Decimal
    total_unidades_devueltas: Decimal
    total_unidades_liquidadas: Decimal
    total_costo_liquidado: Decimal
    total_recaudado_pos: Decimal
    margen_ganancia: Decimal
    supplier_invoice_id: Optional[UUID] = None
    numero_factura_proveedor: Optional[str] = None
    observaciones: Optional[str] = None
    liquidado_por: Optional[UUID] = None
    fecha_liquidacion: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    items: list[ConsignmentSettlementItemResponse] = []

    model_config = ConfigDict(from_attributes=True)



