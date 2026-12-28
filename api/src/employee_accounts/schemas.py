"""Schemas Pydantic para cuenta corriente del personal (Etapa 3.1)."""
from __future__ import annotations

from datetime import date
from typing import Optional
from uuid import UUID
from pydantic import BaseModel, Field


TIPOS_VALIDOS = (
    "anticipo",
    "consumo",
    "tercero",
    "faltante",
    "sobrante",
    "saldo_negativo_anterior",
    "sueldo",
    "bonificacion",
    "ips",
    "saldo_cobrar",
    "descuento_sueldo",
)


class MovementCreate(BaseModel):
    employee_user_id: Optional[str] = None
    employee_codigo: Optional[str] = None
    employee_nombre: Optional[str] = None
    cedula: Optional[str] = None
    tipo: str = Field(..., description="anticipo | consumo | tercero | faltante | sobrante | saldo_negativo_anterior")
    signo: Optional[str] = Field(None, description="debito | credito (se infiere segun tipo si se omite)")
    monto: int = Field(..., gt=0)
    cuotas: int = Field(1, ge=1, le=24)
    fecha: Optional[date] = None
    fecha_vencimiento: Optional[date] = None
    route_session_id: Optional[str] = None
    concepto: str = Field(..., min_length=2, max_length=300)
    referencia: Optional[str] = None
    tercero_nombre: Optional[str] = None


class EmployeeDatos(BaseModel):
    cedula: Optional[str] = Field(None, max_length=30)
    cargo: Optional[str] = Field(None, max_length=60)
    sucursal: Optional[str] = Field(None, max_length=60)
    warehouse_id: Optional[UUID] = None
    vinculo: Optional[str] = Field(None, max_length=30)
    telefono: Optional[str] = Field(None, max_length=25)
    fecha_ingreso: Optional[date] = None


class EmployeeCreate(EmployeeDatos):
    codigo: str = Field(..., pattern=r"^\s*\w{1,20}\s*$")
    nombre: str = Field(..., min_length=3, max_length=150)


class EmployeeUpdate(EmployeeDatos):
    nombre: str = Field(None, min_length=3, max_length=150)
    activo: bool = None


class BatchMovementCreate(BaseModel):
    items: list[MovementCreate] = Field(..., min_length=1, max_length=500)


class CancelMovementRequest(BaseModel):
    motivo: str = Field(..., min_length=3, max_length=300)
