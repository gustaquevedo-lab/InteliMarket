"""Sales schemas"""

from pydantic import BaseModel, Field, field_validator, ConfigDict
from typing import Optional
from datetime import datetime
from uuid import UUID
from decimal import Decimal


class SaleItemInput(BaseModel):
    product_id: Optional[UUID] = None
    variant_id: Optional[UUID] = None
    descripcion: Optional[str] = None
    cantidad: Decimal = Field(ge=Decimal("0.001"))
    precio_unitario: Decimal = Field(ge=0)
    descuento_pct: Decimal = Field(default=0, ge=0, le=100)
    iva_tasa: Decimal = Field(default=10)
    costo_unitario: Optional[Decimal] = None
    promocion_id: Optional[UUID] = None
    precio_regular: Optional[Decimal] = None

    @field_validator("promocion_id", mode="before")
    @classmethod
    def _promo_id_tolerante(cls, v):
        if v is None or isinstance(v, UUID):
            return v
        try:
            return UUID(str(v).strip())
        except (ValueError, TypeError, AttributeError):
            return None

    @field_validator("precio_regular", mode="before")
    @classmethod
    def _precio_reg_tolerante(cls, v):
        if v is None or isinstance(v, bool):
            return None
        try:
            d = Decimal(str(v).strip())
        except (ArithmeticError, ValueError, TypeError):
            return None
        return d if d.is_finite() else None


class SalePaymentInput(BaseModel):
    forma_pago: str
    monto: Decimal = Field(gt=0)
    moneda: str = "PYG"
    proveedor: Optional[str] = None
    terminal_transaction_id: Optional[UUID] = None
    referencia: Optional[str] = None
    cuotas: Optional[int] = None
    monto_pyg: Optional[Decimal] = None

    # Campos del pago mixto: tolerantes. Un valor invalido se descarta (None)
    # en vez de responder 422: las ventas offline se reenvian tal cual y un
    # rechazo por estos campos las dejaria trabadas en la cola.
    @field_validator("terminal_transaction_id", mode="before")
    @classmethod
    def _tid_tolerante(cls, v):
        if v is None or isinstance(v, UUID):
            return v
        try:
            return UUID(str(v).strip())
        except (ValueError, TypeError, AttributeError):
            return None

    @field_validator("cuotas", mode="before")
    @classmethod
    def _cuotas_tolerante(cls, v):
        if v is None or isinstance(v, bool):
            return None
        try:
            return int(str(v).strip())
        except (ValueError, TypeError):
            return None

    @field_validator("monto_pyg", mode="before")
    @classmethod
    def _monto_pyg_tolerante(cls, v):
        if v is None or isinstance(v, bool):
            return None
        try:
            d = Decimal(str(v).strip())
        except (ArithmeticError, ValueError, TypeError):
            return None
        return d if d.is_finite() else None

    @field_validator("proveedor", "referencia", mode="before")
    @classmethod
    def _texto_tolerante(cls, v):
        if isinstance(v, (str, int, float)) and not isinstance(v, bool):
            s = str(v).strip()
            return s or None
        return None


class SaleCreate(BaseModel):
    id: Optional[UUID] = None
    company_id: UUID
    branch_id: Optional[UUID] = None
    customer_id: Optional[UUID] = None
    emission_point_id: Optional[UUID] = None
    punto_emision: Optional[str] = None
    numero: Optional[str] = None
    numero_interno: Optional[str] = None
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
    es_administrativa: Optional[bool] = False
    destino_pago: Optional[str] = "boveda"  # boveda | deposito | transferencia | otro
    destino_referencia: Optional[str] = None
    customer_nombre: Optional[str] = None
    customer_doc: Optional[str] = None
    customer_direccion: Optional[str] = None
    customer_telefono: Optional[str] = None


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
    numero_factura: Optional[str] = None
    numero_interno: Optional[str] = None
    fecha: datetime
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
    timbrado_numero: Optional[str] = None
    factura_modificada: Optional[str] = None
    return_id: Optional[str] = None
    return_numero: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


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
    "EFECTIVO", "EFECTIVO_BRL", "EFECTIVO_USD", "TARJETA", "TARJETA_BANCARD", "TARJETA_DINELCO",
    "EXTRA_CLUB", "TRANSFERENCIA", "QR", "QR_ZIMPLE", "QR_PIX", "QR_DINELCO",
    "CREDITO", "CHEQUE", "MIXTO", "VALE_CONVENIO", "VALE",
}


class SaleReopenPaymentItem(BaseModel):
    forma_pago: str
    monto: Decimal = Field(gt=0)
    moneda: str = "PYG"
    voucher: Optional[str] = None
    lote: Optional[str] = None
    tarjeta_marca: Optional[str] = None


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
    payments: Optional[list[SaleReopenPaymentItem]] = None


