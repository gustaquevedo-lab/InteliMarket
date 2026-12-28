"""Checks/pagares schemas"""

from pydantic import BaseModel
from typing import Optional
from datetime import datetime, date
from decimal import Decimal
import uuid


class CheckCreate(BaseModel):
    company_id: uuid.UUID
    customer_id: uuid.UUID
    customer_name: Optional[str] = None
    customer_ruc: Optional[str] = None
    tipo: str = "cheque"
    numero: str
    banco: Optional[str] = None
    titular: Optional[str] = None
    monto: Decimal
    moneda: str = "PYG"
    fecha_emision: Optional[date] = None
    fecha_vencimiento: date
    payment_id: Optional[uuid.UUID] = None
    accounts_receivable_id: Optional[uuid.UUID] = None
    observaciones: Optional[str] = None
    excepcion_motivo: Optional[str] = None


class CheckResponse(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    customer_id: uuid.UUID
    customer_name: Optional[str] = None
    customer_ruc: Optional[str] = None
    tipo: str
    numero: str
    banco: Optional[str] = None
    titular: Optional[str] = None
    monto: Decimal
    moneda: str
    fecha_emision: Optional[date] = None
    fecha_vencimiento: date
    estado: str
    es_diferido: Optional[bool] = True
    plaza: Optional[str] = None
    cobrador_id: Optional[uuid.UUID] = None
    route_session_id: Optional[uuid.UUID] = None
    receivable_payment_id: Optional[uuid.UUID] = None
    bank_deposit_id: Optional[uuid.UUID] = None
    monto_cobrado: Optional[Decimal] = Decimal("0")
    payment_id: Optional[uuid.UUID] = None
    accounts_receivable_id: Optional[uuid.UUID] = None
    reemplaza_check_id: Optional[uuid.UUID] = None
    observaciones: Optional[str] = None
    dias_vencido: int = 0
    dias_para_cobro: int = 0
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class TransferMaturedChecksRequest(BaseModel):
    check_ids: list[uuid.UUID]
    route_session_id: Optional[uuid.UUID] = None


class UpdateCheckDueDateRequest(BaseModel):
    fecha_vencimiento: date
    motivo: str


class CollectCheckRequest(BaseModel):
    monto: Decimal
    forma_pago: str = "efectivo"
    route_session_id: Optional[uuid.UUID] = None
    observaciones: Optional[str] = None


class CheckChangeStatus(BaseModel):
    estado: str  # depositado | acreditado | rechazado
    motivo: Optional[str] = None
    user_id: Optional[uuid.UUID] = None


class CheckReplace(BaseModel):
    numero: str
    banco: Optional[str] = None
    titular: Optional[str] = None
    fecha_vencimiento: date
    user_id: Optional[uuid.UUID] = None


class CheckEventResponse(BaseModel):
    id: uuid.UUID
    check_id: uuid.UUID
    estado_anterior: Optional[str] = None
    estado_nuevo: str
    motivo: Optional[str] = None
    user_id: Optional[uuid.UUID] = None
    created_at: datetime

    class Config:
        from_attributes = True


class ChequeAuthorizationCreate(BaseModel):
    customer_id: uuid.UUID
    numero: str
    monto: Decimal
    banco: Optional[str] = None
    fecha_cheque: Optional[date] = None
    fecha_vencimiento: Optional[date] = None
    observaciones: Optional[str] = None


class ChequeAuthorizationResponse(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    customer_id: uuid.UUID
    customer_name: Optional[str] = None
    numero: str
    banco: Optional[str] = None
    monto: Decimal
    fecha_cheque: Optional[date] = None
    fecha_vencimiento: Optional[date] = None
    estado: str
    check_id: Optional[uuid.UUID] = None
    autorizado_por: uuid.UUID
    observaciones: Optional[str] = None
    created_at: datetime
    used_at: Optional[datetime] = None

    class Config:
        from_attributes = True
