from pydantic import BaseModel, Field
from typing import Any, Optional
from datetime import datetime, date
from uuid import UUID
from decimal import Decimal


class OrderItemInput(BaseModel):
    product_id: UUID
    variant_id: Optional[UUID] = None
    descripcion: Optional[str] = None
    cantidad: Decimal = Field(ge=Decimal("0.001"))
    precio_unitario: Decimal = Field(default=Decimal("0"), ge=0)
    descuento_unitario: Decimal = Field(default=Decimal("0"), ge=0)
    descuento_pct: Decimal = Field(default=0, ge=0, le=100)
    actividad_id: Optional[UUID] = None
    costo_unitario: Optional[Decimal] = None
    iva_tasa: Decimal = Field(default=10)


class OrderItemProduct(BaseModel):
    id: UUID
    nombre: str
    sku: Optional[str] = None

    class Config:
        from_attributes = True


class OrderItemResponse(BaseModel):
    id: UUID
    order_id: UUID
    product_id: UUID
    product: Optional[OrderItemProduct] = None
    variant_id: Optional[UUID] = None
    descripcion: Optional[str] = None
    cantidad: Decimal
    cantidad_pendiente: Optional[Decimal] = None
    cantidad_facturada: Decimal
    cantidad_entregada: Decimal
    precio_unitario: Decimal
    descuento_unitario: Optional[Decimal] = Decimal("0")
    descuento_pct: Decimal
    actividad_id: Optional[UUID] = None
    costo_unitario: Optional[Decimal] = None
    iva_tasa: Decimal
    iva_monto: Decimal
    total: Decimal
    created_at: datetime

    class Config:
        from_attributes = True


class SalesOrderCreate(BaseModel):
    id: Optional[UUID] = None
    company_id: UUID
    branch_id: Optional[UUID] = None
    warehouse_id: Optional[UUID] = None
    customer_id: Optional[UUID] = None
    fecha_entrega_solicitada: Optional[date] = None
    prioridad: str = "normal"
    moneda: str = "PYG"
    tipo_cambio: Decimal = Decimal("1")
    condicion: str = "contado"
    plazo_dias: Optional[int] = None
    forma_pago: Optional[str] = None
    items: list[OrderItemInput] = Field(min_length=1)
    observaciones: Optional[str] = None
    direccion_entrega: Optional[str] = None
    vendedor_id: Optional[UUID] = None
    vendedor_codigo: Optional[str] = None
    origen: Optional[str] = "oficina"
    client_op_id: Optional[str] = None
    latitud: Optional[float] = None
    longitud: Optional[float] = None
    precision_gps: Optional[float] = None
    distancia_m: Optional[int] = None
    estado: Optional[str] = None
    retencion_motivo: Optional[str] = None
    retencion_detalle: Optional[Any] = None
    usar_precios_servidor: bool = True
    evaluar_credito: bool = True
    faltantes_a_pendientes: bool = False
    user_id: Optional[UUID] = None


class LineasPendientes(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=200)


class CotizacionPedido(BaseModel):
    company_id: UUID
    customer_id: UUID
    warehouse_id: Optional[UUID] = None
    items: list[OrderItemInput] = Field(min_length=1)


class SalesOrderUpdate(BaseModel):
    customer_id: Optional[UUID] = None
    fecha_entrega_solicitada: Optional[date] = None
    prioridad: Optional[str] = None
    plazo_dias: Optional[int] = None
    forma_pago: Optional[str] = None
    items: Optional[list[OrderItemInput]] = Field(None, min_length=1)
    observaciones: Optional[str] = None
    direccion_entrega: Optional[str] = None


class CustomerSummary(BaseModel):
    id: UUID
    razon_social: str
    ruc: Optional[str] = None
    ci: Optional[str] = None

    class Config:
        from_attributes = True


class SalesOrderResponse(BaseModel):
    id: UUID
    company_id: UUID
    branch_id: Optional[UUID] = None
    warehouse_id: Optional[UUID] = None
    customer_id: Optional[UUID] = None
    customer: Optional[CustomerSummary] = None
    numero: str
    fecha: datetime
    fecha_entrega_solicitada: Optional[date] = None
    fecha_entrega_estimada: Optional[date] = None
    estado: str
    prioridad: str
    moneda: str
    tipo_cambio: Decimal
    condicion: str
    plazo_dias: Optional[int] = None
    forma_pago: Optional[str] = None
    subtotal: Optional[Decimal] = None
    descuento_total: Optional[Decimal] = None
    total: Optional[Decimal] = None
    observaciones: Optional[str] = None
    direccion_entrega: Optional[str] = None
    vendedor_id: Optional[UUID] = None
    vendedor_codigo: Optional[str] = None
    origen: Optional[str] = None
    sale_id: Optional[UUID] = None
    retencion_motivo: Optional[str] = None
    retencion_detalle: Optional[Any] = None
    aprobado_por: Optional[UUID] = None
    user_id: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class SalesOrderWithItems(SalesOrderResponse):
    items: list[OrderItemResponse] = []
