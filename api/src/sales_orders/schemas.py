from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime, date
from uuid import UUID
from decimal import Decimal


class OrderItemInput(BaseModel):
    product_id: UUID
    variant_id: Optional[UUID] = None
    descripcion: Optional[str] = None
    cantidad: Decimal = Field(ge=Decimal("0.001"))
    precio_unitario: Decimal = Field(ge=0)
    descuento_pct: Decimal = Field(default=0, ge=0, le=100)
    iva_tasa: Decimal = Field(default=10)


class OrderItemResponse(BaseModel):
    id: UUID
    order_id: UUID
    product_id: UUID
    variant_id: Optional[UUID] = None
    descripcion: Optional[str] = None
    cantidad: Decimal
    cantidad_pendiente: Optional[Decimal] = None
    cantidad_facturada: Decimal
    cantidad_entregada: Decimal
    precio_unitario: Decimal
    descuento_pct: Decimal
    iva_tasa: Decimal
    iva_monto: Decimal
    total: Decimal
    created_at: datetime

    class Config:
        from_attributes = True


class SalesOrderCreate(BaseModel):
    company_id: UUID
    branch_id: Optional[UUID] = None
    customer_id: Optional[UUID] = None
    fecha_entrega_solicitada: Optional[date] = None
    prioridad: str = "normal"
    moneda: str = "PYG"
    tipo_cambio: Decimal = Decimal("1")
    condicion: str = "contado"
    items: list[OrderItemInput]
    observaciones: Optional[str] = None
    direccion_entrega: Optional[str] = None
    vendedor_id: Optional[UUID] = None
    user_id: Optional[UUID] = None


class SalesOrderUpdate(BaseModel):
    customer_id: Optional[UUID] = None
    fecha_entrega_solicitada: Optional[date] = None
    prioridad: Optional[str] = None
    items: Optional[list[OrderItemInput]] = None
    observaciones: Optional[str] = None
    direccion_entrega: Optional[str] = None


class SalesOrderResponse(BaseModel):
    id: UUID
    company_id: UUID
    branch_id: Optional[UUID] = None
    customer_id: Optional[UUID] = None
    numero: str
    fecha: datetime
    fecha_entrega_solicitada: Optional[date] = None
    fecha_entrega_estimada: Optional[date] = None
    estado: str
    prioridad: str
    moneda: str
    tipo_cambio: Decimal
    condicion: str
    subtotal: Optional[Decimal] = None
    descuento_total: Optional[Decimal] = None
    total: Optional[Decimal] = None
    observaciones: Optional[str] = None
    direccion_entrega: Optional[str] = None
    vendedor_id: Optional[UUID] = None
    aprobado_por: Optional[UUID] = None
    user_id: Optional[UUID] = None
    canal_origen: Optional[str] = None
    modalidad_entrega: Optional[str] = None
    costo_delivery: Optional[Decimal] = Decimal("0")
    payment_status: Optional[str] = None
    payment_method: Optional[str] = None
    payment_ref: Optional[str] = None
    payment_ticket: Optional[str] = None
    billing_mode: Optional[str] = None
    billing_ruc: Optional[str] = None
    billing_razon_social: Optional[str] = None
    sale_id: Optional[UUID] = None
    factura_numero: Optional[str] = None
    return_id: Optional[UUID] = None
    nota_credito_numero: Optional[str] = None
    pickup_pin: Optional[str] = None
    pickup_token: Optional[str] = None
    entregado_at: Optional[datetime] = None
    entregado_por_nombre: Optional[str] = None
    customer_nombre: Optional[str] = None
    customer_doc: Optional[str] = None
    customer_telefono: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class SalesOrderWithItems(SalesOrderResponse):
    items: list[OrderItemResponse] = []
