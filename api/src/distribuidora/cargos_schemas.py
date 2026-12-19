"""Schemas Pydantic v2 para Cargos Logísticos y Administrativos de Columbia."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class CargoConfigOut(BaseModel):
    id: int
    activo: bool
    id_producto: int
    porcentaje_default: Decimal
    updated_at: datetime | None = None
    updated_by: str | None = None
    target_host: str
    target_port: int
    target_env: str


class CargoConfigUpdate(BaseModel):
    activo: bool
    porcentaje_default: Decimal = Field(ge=0, le=100)
    updated_by: str | None = None


class CargoReglaIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=120)
    prioridad: int = Field(default=100, ge=1, le=9999)
    id_cliente: str | None = Field(default=None, max_length=1000)
    clientes_ids: list[str] | None = None
    grupo_cliente: int | None = None
    id_tipo_venta: int | None = Field(default=None, ge=1, le=2)
    id_deposito: int | None = None
    canal: Literal["ALL", "PREVENTA", "SALON"] = "ALL"
    zona_ruta: str | None = Field(default=None, max_length=60)
    localidad: str | None = Field(default=None, max_length=120)
    monto_min: Decimal | None = Field(default=None, ge=0)
    monto_max: Decimal | None = Field(default=None, ge=0)
    porcentaje: Decimal = Field(ge=0, le=100)
    activo: bool = True


class CargoReglaOut(CargoReglaIn):
    id: int
    clientes_detalle: list[dict] | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CargoSimularIn(BaseModel):
    id_cliente: str | None = None
    grupo_cliente: int | None = None
    id_tipo_venta: int = 1
    id_deposito: int = 1
    canal: Literal["PREVENTA", "SALON"] = "PREVENTA"
    zona_ruta: str | None = None
    localidad: str | None = None
    monto_base: Decimal = Field(gt=0)


class CargoSimularOut(BaseModel):
    activo: bool
    regla_id: int | None = None
    regla_nombre: str | None = None
    porcentaje_aplicado: Decimal
    monto_base: int
    monto_cargo: int
    iva_10: float
    gravada_10: float
    total_final: int


class CargoLogOut(BaseModel):
    id: int
    canal: str
    id_pedido: int | None = None
    id_venta: int | None = None
    numfac: str | None = None
    id_cliente: str | None = None
    regla_id: int | None = None
    porcentaje_aplicado: Decimal
    base_calculo: Decimal
    monto_cargo: Decimal
    estado: str
    mensaje: str | None = None
    created_at: datetime


class AsientoLineaOut(BaseModel):
    codicuent: int
    concepto: str
    debe: int
    haber: int


class ResumenContableOut(BaseModel):
    desde: str
    hasta: str
    id_producto: int
    cuenta_destino: int
    facturas_count: int
    total_bruto: int
    neto_gravado_10: int
    iva_10: int
    asiento_reclasificacion: list[AsientoLineaOut]


class SimularEmisionItemIn(BaseModel):
    id_producto: str
    cantidad: float = Field(default=1, gt=0)
    precio_unitario: int | None = Field(default=None, ge=0)


class SimularEmisionIn(BaseModel):
    id_cliente: str = "1286"
    id_tipo_venta: int = 1
    id_deposito: int = 1
    monto_base: int = Field(default=1000000, gt=0)
    items: list[SimularEmisionItemIn] | None = None


class SimularEmisionOut(BaseModel):
    id_pedido: int
    id_facventas: int
    numfac: str
    cdc_simulado: str
    monto_base: int
    monto_cargo: int
    total_factura: int
    items: list[dict]
    asientos: list[AsientoLineaOut]
    txt_sicfe: str
