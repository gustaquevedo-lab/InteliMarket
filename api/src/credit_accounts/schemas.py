"""Credit account schemas"""

from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime, date
import uuid


class CreditAccountCreate(BaseModel):
    company_id: uuid.UUID
    customer_id: uuid.UUID
    customer_name: Optional[str] = None
    customer_ruc: Optional[str] = None
    limite_credito: float = 0
    dias_plazo: int = Field(default=30, ge=1, le=365)
    tipo_credito: str = "N"
    facturas_permitidas: int = 0


class CreditAccountUpdate(BaseModel):
    limite_credito: Optional[float] = None
    dias_plazo: Optional[int] = Field(default=None, ge=1, le=365)
    dias_tolerancia: Optional[int] = Field(default=None, ge=0, le=365)
    tipo_credito: Optional[str] = None
    facturas_permitidas: Optional[int] = Field(default=None, ge=0, le=999)
    activo: Optional[bool] = None
    motivo: Optional[str] = None


class CreditAccountHistoryResponse(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    credit_account_id: uuid.UUID
    customer_id: uuid.UUID
    campo: str
    valor_anterior: Optional[str] = None
    valor_nuevo: Optional[str] = None
    motivo: Optional[str] = None
    changed_by: Optional[uuid.UUID] = None
    changed_by_nombre: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class ApprovalTiersConfig(BaseModel):
    encargado_max: float = 5_000_000
    gerente_max: float = 20_000_000


class BulkSuspendCreditRequest(BaseModel):
    motivo: str
    incluir_tipos: list[str] = ["L", "S", "D"]


class CreditAccountResponse(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    customer_id: uuid.UUID
    customer_nombre: Optional[str] = None
    customer_ruc: Optional[str] = None
    empresa_vinculada_nombre: Optional[str] = None
    limite_credito: float
    saldo_disponible: float
    pedidos_abiertos: float = 0
    saldo_utilizado: float
    dias_plazo: int
    dias_tolerancia: Optional[int] = None
    tipo_credito: str = "N"
    facturas_permitidas: int = 0
    activo: bool
    dias_mora_max: Optional[int] = None
    en_mora: Optional[bool] = None
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


class AuthorizeExcessRequest(BaseModel):
    monto: float
    motivo: str


class AuthorizeExcessResponse(BaseModel):
    authorization_id: uuid.UUID
    credit_account_id: uuid.UUID
    monto: float
    autorizado_por: uuid.UUID


class CreditPayment(BaseModel):
    monto: float
    referencia: Optional[str] = None
    observaciones: Optional[str] = None


class CustomerAdvanceCreate(BaseModel):
    customer_id: uuid.UUID
    monto: float
    forma_pago: Optional[str] = None
    referencia: Optional[str] = None
    observaciones: Optional[str] = None


class CustomerAdvanceResponse(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    customer_id: uuid.UUID
    customer_nombre: Optional[str] = None
    monto_total: float
    monto_disponible: float
    moneda: str
    forma_pago: Optional[str] = None
    referencia: Optional[str] = None
    fecha: date
    observaciones: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class ApplyAdvanceRequest(BaseModel):
    accounts_receivable_id: uuid.UUID
    monto: float


class DunningConfig(BaseModel):
    activo: bool = False
    buckets_dias: list[int] = [3, 7, 15, 30]
    mensaje_template: str = "Hola {cliente}, te escribimos de {empresa} para recordarte que tenés un saldo pendiente de {monto} con {dias_mora} días de atraso. Por favor contactanos para regularizar tu situación. ¡Gracias!"


class DunningPreviewItem(BaseModel):
    customer_id: uuid.UUID
    customer_nombre: Optional[str] = None
    empresa_vinculada_nombre: Optional[str] = None
    telefono: Optional[str] = None
    monto_total: float
    dias_mora: int
    bucket_dias: int
    documentos_count: int


class DunningPreviewResponse(BaseModel):
    config: DunningConfig
    items: list[DunningPreviewItem]


class WriteoffRequestCreate(BaseModel):
    accounts_receivable_id: uuid.UUID
    motivo: str
    monto_estimado: Optional[float] = None


class WriteoffRequestResponse(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    customer_id: uuid.UUID
    customer_nombre: Optional[str] = None
    accounts_receivable_id: uuid.UUID
    numero_documento: Optional[str] = None
    monto_estimado: float
    motivo: str
    estado: str
    aprobado_por: Optional[uuid.UUID] = None
    motivo_rechazo: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


class MoraConfig(BaseModel):
    activo: bool = False
    porcentaje_mensual: float = 2.0
    dias_gracia: int = 0


class MoraPreviewItem(BaseModel):
    credit_account_id: uuid.UUID
    customer_id: uuid.UUID
    customer_nombre: Optional[str] = None
    empresa_vinculada_nombre: Optional[str] = None
    documentos_afectados: int
    recargo_total: float


class MoraPreviewResponse(BaseModel):
    config: MoraConfig
    items: list[MoraPreviewItem]
    total_recargo: float


class CreditMovementResponse(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    credit_account_id: uuid.UUID
    customer_id: uuid.UUID
    tipo: str
    monto: float
    saldo_anterior: float
    saldo_nuevo: float
    referencia_type: Optional[str]
    referencia_id: Optional[uuid.UUID]
    observaciones: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True
