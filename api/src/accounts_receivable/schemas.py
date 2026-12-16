from pydantic import BaseModel, Field, ConfigDict
from typing import Optional
from datetime import datetime, date
from uuid import UUID
from decimal import Decimal


class AccountsReceivableResponse(BaseModel):
    id: UUID
    company_id: UUID
    customer_id: UUID
    customer_name: Optional[str] = None
    customer_ruc: Optional[str] = None
    empresa_vinculada_nombre: Optional[str] = None
    sale_id: Optional[UUID] = None
    numero_documento: Optional[str] = None
    fecha_emision: datetime
    fecha_vencimiento: Optional[date] = None
    moneda: str
    monto_original: Decimal
    saldo_pendiente: Decimal
    tipo: str
    estado: str
    dias_mora: Optional[int] = None
    ultimo_pago: Optional[datetime] = None
    notas_cobranza: Optional[str] = None
    notas_credito: list[dict] = Field(default_factory=list)
    total_nc: Decimal = Decimal("0")
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AgingBucket(BaseModel):
    rango: str
    monto: Decimal
    cantidad: int
    porcentaje: Decimal


class CustomerAging(BaseModel):
    customer_id: UUID
    customer_name: str
    customer_ruc: Optional[str] = None
    customer_telefono: Optional[str] = None
    empresa_vinculada_nombre: Optional[str] = None
    saldo_total: Decimal
    current: Decimal
    days_1_30: Decimal
    days_31_60: Decimal
    days_61_90: Decimal
    days_91_plus: Decimal
    total_documentos: int


class PaymentAllocationInput(BaseModel):
    sale_id: UUID
    monto: Decimal = Field(gt=0)


class ReceivableAllocationInput(BaseModel):
    accounts_receivable_id: UUID
    monto: Decimal = Field(gt=0)


class ReceivablePaymentCreate(BaseModel):
    customer_id: UUID
    monto_total: Decimal = Field(gt=0)
    moneda: str = "PYG"
    forma_pago: Optional[str] = None
    referencia: Optional[str] = None
    fecha: Optional[date] = None
    observaciones: Optional[str] = None
    bank_account_id: Optional[UUID] = None
    destino_fondos: Optional[str] = None
    caja_session_id: Optional[UUID] = None
    cheque_numero: Optional[str] = None
    cheque_banco: Optional[str] = None
    cheque_librador: Optional[str] = None
    cheque_ruc: Optional[str] = None
    cheque_fecha_emision: Optional[date] = None
    cheque_fecha_cobro: Optional[date] = None
    aplica_retencion: Optional[bool] = False
    monto_retencion: Optional[Decimal] = Decimal("0")
    retencion_numero_comprobante: Optional[str] = None
    retencion_fecha: Optional[date] = None
    retencion_porcentaje: Optional[Decimal] = Decimal("30.00")
    monto_efectivo_recibido: Optional[Decimal] = None
    monto_pyg: Optional[Decimal] = None
    monto_brl: Optional[Decimal] = None
    monto_usd: Optional[Decimal] = None
    tasa_brl: Optional[Decimal] = None
    tasa_usd: Optional[Decimal] = None
    monto_facturas_canceladas: Optional[Decimal] = None
    diferencia_monto: Optional[Decimal] = Decimal("0")
    tipo_diferencia: Optional[str] = "exacto"
    fecha_transferencia: Optional[date] = None
    referencia_transferencia: Optional[str] = None
    monto_transferencia: Optional[Decimal] = Decimal("0")
    monto_cheque: Optional[Decimal] = Decimal("0")
    category_id: Optional[UUID] = None
    cost_center_id: Optional[UUID] = None
    requisicion_id: Optional[UUID] = None
    production_area: Optional[str] = None
    allocations: list[ReceivableAllocationInput] = Field(min_length=1)


class ReceivableGlobalPaymentCreate(BaseModel):
    customer_id: UUID
    monto_total: Decimal = Field(gt=0)
    moneda: str = "PYG"
    forma_pago: Optional[str] = "efectivo"
    referencia: Optional[str] = None
    fecha: Optional[date] = None
    observaciones: Optional[str] = None
    bank_account_id: Optional[UUID] = None
    destino_fondos: Optional[str] = None
    caja_session_id: Optional[UUID] = None
    cheque_numero: Optional[str] = None
    cheque_banco: Optional[str] = None
    cheque_librador: Optional[str] = None
    cheque_ruc: Optional[str] = None
    cheque_fecha_emision: Optional[date] = None
    cheque_fecha_cobro: Optional[date] = None
    aplica_retencion: Optional[bool] = False
    monto_retencion: Optional[Decimal] = Decimal("0")
    retencion_numero_comprobante: Optional[str] = None
    retencion_fecha: Optional[date] = None
    retencion_porcentaje: Optional[Decimal] = Decimal("30.00")
    monto_efectivo_recibido: Optional[Decimal] = None
    monto_pyg: Optional[Decimal] = None
    monto_brl: Optional[Decimal] = None
    monto_usd: Optional[Decimal] = None
    tasa_brl: Optional[Decimal] = None
    tasa_usd: Optional[Decimal] = None
    monto_transferencia: Optional[Decimal] = Decimal("0")
    fecha_transferencia: Optional[date] = None
    referencia_transferencia: Optional[str] = None
    monto_deposito: Optional[Decimal] = Decimal("0")
    referencia_deposito: Optional[str] = None
    monto_tarjeta_debito: Optional[Decimal] = Decimal("0")
    voucher_tarjeta_debito: Optional[str] = None
    monto_tarjeta_credito: Optional[Decimal] = Decimal("0")
    voucher_tarjeta_credito: Optional[str] = None
    monto_qr: Optional[Decimal] = Decimal("0")
    referencia_qr: Optional[str] = None
    monto_pix: Optional[Decimal] = Decimal("0")
    referencia_pix: Optional[str] = None
    monto_cheque: Optional[Decimal] = Decimal("0")
    cheques: Optional[list[dict]] = None
    monto_facturas_canceladas: Optional[Decimal] = None
    diferencia_monto: Optional[Decimal] = Decimal("0")
    tipo_diferencia: Optional[str] = "exacto"
    retener_excedente_cheque: Optional[bool] = True
    usar_saldo_favor_monto: Optional[Decimal] = Decimal("0")
    category_id: Optional[UUID] = None
    cost_center_id: Optional[UUID] = None
    # Si viene None o vacío, se aplica en cascada FIFO a todas las facturas pendientes
    # Si viene con IDs, se aplica en cascada FIFO sólo a las facturas seleccionadas
    accounts_receivable_ids: Optional[list[UUID]] = None


class CompensateInternalConsumptionInput(BaseModel):
    customer_id: UUID
    accounts_receivable_ids: list[UUID] = Field(min_length=1)
    category_id: UUID
    cost_center_id: Optional[UUID] = None
    fecha: Optional[date] = None
    observaciones: Optional[str] = None


class CorporateRemissionCreate(BaseModel):
    empresa_vinculada_nombre: str
    periodo_mes: str
    fecha_corte: Optional[date] = None
    tipo_destino: Optional[str] = "personal"  # "personal", "empresa", "todos"
    accounts_receivable_ids: Optional[list[UUID]] = None
    notas: Optional[str] = None


class CorporateRemissionUpdate(BaseModel):
    periodo_mes: Optional[str] = None
    fecha_corte: Optional[date] = None
    notas: Optional[str] = None
    accounts_receivable_ids: Optional[list[UUID]] = None


class CorporateRemissionPayInput(BaseModel):
    monto: Optional[Decimal] = Decimal("0")
    forma_pago: str = "transferencia"
    bank_account_id: Optional[UUID] = None
    destino_fondos: Optional[str] = None
    referencia: Optional[str] = None
    fecha_pago: Optional[date] = None
    notas: Optional[str] = None
    # Datos de cheque (al día o diferido)
    numero_cheque: Optional[str] = None
    banco_cheque: Optional[str] = None
    es_cheque_diferido: Optional[bool] = False
    fecha_cheque_emision: Optional[date] = None
    fecha_cheque_cobro: Optional[date] = None
    titular_cheque: Optional[str] = None
    # Desglose de cobro combinado / mixto
    monto_pyg: Optional[Decimal] = Decimal("0")
    monto_brl: Optional[Decimal] = Decimal("0")
    monto_usd: Optional[Decimal] = Decimal("0")
    tasa_brl: Optional[Decimal] = Decimal("1450")
    tasa_usd: Optional[Decimal] = Decimal("7800")
    monto_transferencia: Optional[Decimal] = Decimal("0")
    fecha_transferencia: Optional[date] = None
    referencia_transferencia: Optional[str] = None
    monto_deposito: Optional[Decimal] = Decimal("0")
    referencia_deposito: Optional[str] = None
    monto_cheque: Optional[Decimal] = Decimal("0")
    cheques: Optional[list[dict]] = None
    monto_tarjeta_debito: Optional[Decimal] = Decimal("0")
    voucher_tarjeta_debito: Optional[str] = None
    monto_tarjeta_credito: Optional[Decimal] = Decimal("0")
    voucher_tarjeta_credito: Optional[str] = None
    monto_qr: Optional[Decimal] = Decimal("0")
    referencia_qr: Optional[str] = None
    monto_pix: Optional[Decimal] = Decimal("0")
    referencia_pix: Optional[str] = None
    aplica_retencion: Optional[bool] = False
    monto_retencion: Optional[Decimal] = Decimal("0")
    retencion_numero_comprobante: Optional[str] = None
    retencion_fecha: Optional[date] = None
    retencion_porcentaje: Optional[Decimal] = Decimal("30.00")


class CorporateRemissionRevertInput(BaseModel):
    motivo: Optional[str] = "Reversión efectuada por operador"




class ReceivablePaymentResponse(BaseModel):
    id: UUID
    company_id: UUID
    customer_id: UUID
    monto_total: Decimal
    moneda: str
    forma_pago: Optional[str] = None
    referencia: Optional[str] = None
    fecha: date
    observaciones: Optional[str] = None
    registrado_por: Optional[UUID] = None
    created_at: datetime
    numero_recibo: Optional[str] = None
    aplica_retencion: Optional[bool] = False
    monto_retencion: Optional[Decimal] = Decimal("0")
    retencion_numero_comprobante: Optional[str] = None
    retencion_fecha: Optional[date] = None
    retencion_porcentaje: Optional[Decimal] = Decimal("30.00")
    monto_efectivo_recibido: Optional[Decimal] = None
    bank_account_id: Optional[UUID] = None
    fecha_transferencia: Optional[date] = None
    referencia_transferencia: Optional[str] = None
    monto_transferencia: Optional[Decimal] = None
    monto_cheque: Optional[Decimal] = None
    allocations: list[dict] = []

    model_config = ConfigDict(from_attributes=True)


class ReceiptVerificationResponse(BaseModel):
    valido: bool = True
    payment_id: UUID
    numero_recibo: str
    fecha: date
    fecha_hora_emision: datetime
    monto_total: Decimal
    moneda: str
    forma_pago: Optional[str] = None
    referencia: Optional[str] = None
    observaciones: Optional[str] = None
    cliente: dict
    empresa: dict
    allocations: list[dict]


class CreditBlockingPolicy(BaseModel):
    bloqueo_mora_activo: bool = False
    dias_mora_limite: int = Field(default=60, ge=1, le=365)


class ReceivablePaymentRectify(BaseModel):
    forma_pago: str
    bank_account_id: Optional[UUID] = None
    referencia: Optional[str] = None
    fecha_transferencia: Optional[date] = None
    motivo: str = Field(min_length=3, description="Motivo obligatorio de la rectificación")


