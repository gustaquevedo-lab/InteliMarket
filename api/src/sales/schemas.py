"""Sales schemas"""

from pydantic import BaseModel, Field, model_validator
from typing import Optional, Any
from datetime import date, datetime
from uuid import UUID
from decimal import Decimal


class SaleItemInput(BaseModel):
    product_id: Optional[UUID] = None
    variant_id: Optional[UUID] = None
    descripcion: Optional[str] = None
    cantidad: Decimal = Field(ge=Decimal("0.001"))
    precio_unitario: Decimal = Field(ge=0)
    descuento_pct: Decimal = Field(default=0, ge=0, le=100)
    descuento_unitario: Decimal = Field(default=Decimal(0), ge=0)
    actividad_id: Optional[UUID] = None
    iva_tasa: Decimal = Field(default=10)
    costo_unitario: Optional[Decimal] = None

    @model_validator(mode="after")
    def _validate_service_description(self):
        if self.product_id is None and not (self.descripcion or "").strip():
            raise ValueError("Los ítems de servicio sin producto requieren descripción")
        return self


class SalePaymentInput(BaseModel):
    forma_pago: str
    monto: Decimal = Field(gt=0)
    moneda: str = "PYG"


class SaleCreate(BaseModel):
    id: Optional[UUID] = None
    company_id: UUID
    branch_id: Optional[UUID] = None
    warehouse_id: Optional[UUID] = None  # sin valor: comportamiento anterior (primer depósito con stock)
    customer_id: Optional[UUID] = None
    emission_point_id: Optional[UUID] = None
    punto_emision: Optional[str] = None
    tipo_comprobante: str = "ticket"
    condicion: str = "contado"
    moneda: str = "PYG"
    tipo_cambio: Decimal = Decimal("1")
    items: list[SaleItemInput]
    payments: list[SalePaymentInput] = []
    observaciones: Optional[str] = None
    user_id: Optional[UUID] = None
    session_id: Optional[UUID] = None
    recibo_html: Optional[str] = None
    recibo_escpos_b64: Optional[str] = None
    admin_override_credito: bool = False
    override_gran_volumen: bool = False
    monto_donacion: Optional[Decimal] = Decimal("0")
    donacion_campana: Optional[str] = None
    donacion_ong: Optional[str] = None
    estado: Optional[str] = None
    retencion_motivo: Optional[str] = None
    retencion_detalle: Optional[Any] = None
    trip_id: Optional[UUID] = None
    route_session_id: Optional[UUID] = None
    fecha_vencimiento: Optional[date] = None
    vendedor_codigo: Optional[str] = None  # de ahí salen las metas y las comisiones
    skip_credit_check: bool = False


class SaleResponse(BaseModel):
    id: UUID
    company_id: UUID
    branch_id: Optional[UUID] = None
    customer_id: Optional[UUID] = None
    user_id: Optional[UUID] = None
    session_id: Optional[UUID] = None
    recibo_html: Optional[str] = None
    recibo_escpos_b64: Optional[str] = None
    numero: str
    numero_interno: Optional[str] = None
    factura_numero: Optional[str] = None  # numero fiscal de las migradas
    fecha: datetime
    fecha_vencimiento: Optional[date] = None
    tipo_comprobante: str
    condicion: str
    moneda: str
    tipo_cambio: Decimal
    estado: str
    subtotal: Decimal
    descuento_total: Decimal
    base_gravada_10: Decimal
    base_gravada_5: Decimal
    base_exenta: Decimal
    iva_10: Decimal
    iva_5: Decimal
    total: Decimal
    total_pagado: Optional[Decimal] = None
    saldo: Optional[Decimal] = None
    monto_donacion: Optional[Decimal] = Decimal("0")
    donacion_campana: Optional[str] = None
    donacion_ong: Optional[str] = None
    cdc: Optional[str] = None
    sifen_estado: Optional[str] = None
    observaciones: Optional[str] = None
    puntos_ganados: Optional[int] = None
    forma_pago: Optional[str] = None
    customer_nombre: Optional[str] = None
    customer_doc: Optional[str] = None
    customer_extra_club: Optional[str] = None
    cajero_nombre: Optional[str] = None
    caja_nombre: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class SaleWithItems(SaleResponse):
    items: list[dict] = []


class SaleUpdate(BaseModel):
    customer_id: Optional[UUID] = None
    observaciones: Optional[str] = None
    items: Optional[list[SaleItemInput]] = None


class SaleAddPayment(BaseModel):
    payment_method_id: UUID
    monto: Decimal = Field(gt=0)
    referencia: Optional[str] = None
    user_id: Optional[UUID] = None


class SaleLinkQuote(BaseModel):
    quote_id: UUID


class SaleLinkOrder(BaseModel):
    order_id: UUID


class SaleAttachTicket(BaseModel):
    recibo_escpos_b64: str


class SaleReopenCustomer(BaseModel):
    customer_id: Optional[UUID] = None
    autorizado_por_id: UUID
    autorizado_por_nombre: str


FORMAS_PAGO_VALIDAS = {
    "EFECTIVO", "TARJETA", "TARJETA_BANCARD", "TARJETA_DINELCO",
    "EXTRA_CLUB", "TRANSFERENCIA", "QR", "QR_ZIMPLE", "QR_PIX", "QR_DINELCO",
    "CREDITO", "CHEQUE", "MIXTO", "VALE_CONVENIO", "VALE",
}


class SaleReopenPayment(BaseModel):
    """Cambio de forma de pago en una venta ya cerrada.
    Requiere autorización de supervisor y motivo descriptivo.
    Solo aplicable a ventas del turno activo de caja.
    """
    forma_pago: str
    customer_id: Optional[UUID] = None
    motivo: str = Field(..., min_length=10, max_length=500,
                        description="Motivo descriptivo obligatorio (mín. 10 caracteres)")
    autorizado_por_id: UUID
    autorizado_por_nombre: str
    voucher: Optional[str] = None
    lote: Optional[str] = None
    tarjeta_marca: Optional[str] = None
    terminal_ip: Optional[str] = None
    moneda: Optional[str] = "PYG"
    monto_moneda: Optional[Decimal] = None

