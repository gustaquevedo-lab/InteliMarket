from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field


class LiquidationItemCreate(BaseModel):
    tipo: str  # cheque, pagare_entregado, cheque_devuelto, cobro, cobro_cheque_plazo, cobro_cheque_devuelto, cobro_pagare, otro_ingreso, deposito, gasto, pago_proveedor, anticipo, devolucion, credito
    numero: str = ""
    concepto: Optional[str] = Field(default=None, max_length=255)
    banco: Optional[str] = None
    monto: Decimal
    customer_id: Optional[UUID] = None
    vencimiento: Optional[date] = None
    account_code: Optional[str] = None
    account_name: Optional[str] = None
    check_id: Optional[UUID] = None
    supplier_invoice_id: Optional[UUID] = None
    employee_codigo: Optional[str] = Field(default=None, max_length=20)
    cuotas: Optional[int] = Field(default=None, ge=1, le=24)


class RouteSessionCreate(BaseModel):
    company_id: str
    cobrador_id: str
    route_id: Optional[str] = None
    fecha: date
    fondo_inicial: Decimal = Decimal(0)
    created_by: str


class LiquidationItemResponse(BaseModel):
    id: UUID
    liquidation_id: UUID
    tipo: str
    numero: str
    concepto: Optional[str] = None
    banco: Optional[str] = None
    monto: Decimal
    customer_id: Optional[UUID] = None
    vencimiento: Optional[date] = None
    account_code: Optional[str] = None
    account_name: Optional[str] = None
    check_id: Optional[UUID] = None
    supplier_invoice_id: Optional[UUID] = None
    employee_codigo: Optional[str] = None
    cuotas: Optional[int] = None

    class Config:
        from_attributes = True


class RouteLiquidationResponse(BaseModel):
    id: UUID
    route_session_id: UUID
    efectivo_declarado: Decimal
    cheques_declarado: Decimal
    pagares_declarado: Decimal
    nc_aplicadas: Decimal
    descuentos_autorizados: Decimal
    efectivo_esperado: Decimal
    total_cobrado_ar: Decimal
    diferencia: Decimal
    estado: str
    supervisor_id: Optional[UUID] = None
    diferencia_aprobada_por: Optional[UUID] = None
    diferencia_aprobada_motivo: Optional[str] = None
    employee_account_entry_id: Optional[UUID] = None
    observaciones: Optional[str] = None
    fecha_autorizacion: Optional[datetime] = None
    created_at: datetime
    items: Optional[list[LiquidationItemResponse]] = None

    class Config:
        from_attributes = True


class RouteSessionResponse(BaseModel):
    id: UUID
    company_id: UUID
    cobrador_id: UUID
    cobrador_nombre: Optional[str] = None
    route_id: Optional[UUID] = None
    fecha: date
    estado: str
    fondo_inicial: Decimal
    fondo_sobrante: Optional[Decimal] = None
    opened_at: datetime
    closed_at: Optional[datetime] = None
    created_by: UUID
    patente: Optional[str] = None
    chofer_nombre: Optional[str] = None
    legacy_caja_id: Optional[int] = None
    sucursal: str = "1"
    trip_id: Optional[UUID] = None
    requiere_autorizacion: bool = False
    cierre_virtual_at: Optional[datetime] = None
    liquidation: Optional[RouteLiquidationResponse] = None

    class Config:
        from_attributes = True


class RouteSessionDetailResponse(RouteSessionResponse):
    ar_summary: Optional[dict] = None
    rendicion: Optional[dict] = None  # componentes de la formula + total (calcular_rendicion)


class CloseSessionRequest(BaseModel):
    efectivo_declarado: Decimal
    cheques_declarado: Decimal = Decimal(0)
    pagares_declarado: Decimal = Decimal(0)
    nc_aplicadas: Decimal = Decimal(0)
    descuentos_autorizados: Decimal = Decimal(0)
    diferencia_aprobada_motivo: Optional[str] = None
    items: list[LiquidationItemCreate] = []


class PreCloseAuthRequest(BaseModel):
    anticipos: Decimal = Decimal(0)
    pagares: Decimal = Decimal(0)
    gastos: Decimal = Decimal(0)
    otros_ingresos: Decimal = Decimal(0)
    pagos_proveedores: Decimal = Decimal(0)
    descuentos: Decimal = Decimal(0)
    efectivo_negativo: Decimal = Decimal(0)
    observaciones: Optional[str] = None


class PreCloseAuthResponse(BaseModel):
    id: UUID
    company_id: UUID
    route_session_id: UUID
    snapshot_hash: str
    snapshot_montos: dict
    estado: str
    solicitado_por: UUID
    autorizado_por: Optional[UUID] = None
    autorizado_at: Optional[datetime] = None
    observaciones: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class ObserveRequest(BaseModel):
    observaciones: str


class BankDepositCreate(BaseModel):
    company_id: str
    fecha: date
    bank_account_id: Optional[str] = None
    bank_name: str
    account_number: str
    monto_efectivo: Decimal = Decimal(0)
    monto_menudo: Decimal = Decimal(0)
    monto_cheques: Decimal = Decimal(0)
    referencia: Optional[str] = None
    route_liquidation_ids: list[str] = []
    cash_session_ids: list[str] = []
    check_ids: list[str] = []
    sucursal: str = "1"
    observaciones: Optional[str] = None
    created_by: str


class BankDepositResponse(BaseModel):
    id: UUID
    company_id: UUID
    fecha: date
    bank_account_id: Optional[UUID] = None
    bank_name: str
    account_number: str
    monto_efectivo: Decimal
    monto_menudo: Decimal = Decimal(0)
    monto_cheques: Decimal
    referencia: Optional[str] = None
    route_liquidation_ids: list
    cash_session_ids: list
    check_ids: list = []
    global_closing_id: Optional[UUID] = None
    journal_entry_id: Optional[UUID] = None
    observaciones: Optional[str] = None
    created_by: UUID
    created_at: datetime

    class Config:
        from_attributes = True


class GlobalCloseRequest(BaseModel):
    fecha: date
    sucursal: str = "1"
    route_liquidation_ids: Optional[list[str]] = None


class SucursalRequest(BaseModel):
    sucursal: str


class RevertGlobalCloseRequest(BaseModel):
    motivo: str


class ServiceInvoiceItemInput(BaseModel):
    descripcion: str
    cantidad: Decimal = Decimal("1")
    precio_unitario: Decimal
    iva_tasa: Decimal = Decimal("10")


class ServiceInvoiceRequest(BaseModel):
    customer_id: UUID
    condicion: str = "contado"
    punto_emision: str = "001"
    items: list[ServiceInvoiceItemInput]
    observaciones: Optional[str] = None


class TreasuryDailySummaryResponse(BaseModel):
    fecha: date
    rutas: list[dict]
    retail: dict
    totales: dict
    pending_checks_al_dia: list[dict] = []
    open_sessions_blocking: int = 0
    abiertas_por_sucursal: dict[str, int] = {}
    bank_accounts: list[dict] = []
    deposits: list[dict] = []
