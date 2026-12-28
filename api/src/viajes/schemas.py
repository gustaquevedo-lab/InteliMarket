from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, List, Optional
from uuid import UUID
from pydantic import BaseModel, BeforeValidator, Field


# La base devuelve UUID; las respuestas lo entregan como texto.
IdStr = Annotated[str, BeforeValidator(lambda v: str(v) if isinstance(v, UUID) else v)]


class TripVehicleCreate(BaseModel):
    company_id: str
    patente: str
    descripcion: Optional[str] = None
    max_weight_kg: Decimal


class TripVehicleResponse(BaseModel):
    id: IdStr
    company_id: IdStr
    patente: str
    descripcion: Optional[str] = None
    max_weight_kg: Decimal
    activo: bool

    class Config:
        from_attributes = True


class TripCreate(BaseModel):
    company_id: str
    cobrador_id: str
    patente: str
    fecha: date
    despachante_id: str
    chofer_id: Optional[str] = None
    chofer_nombre: Optional[str] = None
    ayudante_id: Optional[str] = None
    ayudante_nombre: Optional[str] = None
    warehouse_id: Optional[str] = None
    punto_emision: Optional[str] = None
    observaciones: Optional[str] = None


class ImpresionInput(BaseModel):
    sale_ids: list[UUID] = Field(min_length=1, max_length=500)
    copias: int = Field(default=1, ge=1, le=5)


class BatchInvoiceRequest(BaseModel):
    punto_emision: Optional[str] = None
    emitir_sifen: bool = True
    abrir_caja: bool = True


class TripStopAssign(BaseModel):
    sales_order_id: str
    customer_id: str
    orden_visita: int


class TripStopsUpdate(BaseModel):
    stops: List[TripStopAssign]


class TripStopItemConfirm(BaseModel):
    stop_item_id: str
    cantidad_entregada: Decimal
    cantidad_rechazada: Decimal
    cantidad_faltante: Decimal


class StopConfirmInput(BaseModel):
    items: List[TripStopItemConfirm]
    firmado: bool
    observaciones: Optional[str] = None


class KmSalidaInput(BaseModel):
    km_salida: int


class KmLlegadaInput(BaseModel):
    km_llegada: int


class TripStopItemResponse(BaseModel):
    id: IdStr
    stop_id: IdStr
    sales_order_item_id: IdStr
    product_id: IdStr
    cantidad_asignada: Decimal
    cantidad_entregada: Decimal
    cantidad_rechazada: Decimal
    cantidad_faltante: Decimal
    nc_id: Optional[IdStr] = None
    producto: Optional[str] = None
    sku: Optional[str] = None

    class Config:
        from_attributes = True


class TripStopResponse(BaseModel):
    id: IdStr
    trip_id: IdStr
    sales_order_id: IdStr
    customer_id: IdStr
    orden_visita: int
    estado: str
    firmado: bool
    observaciones: Optional[str] = None
    visited_at: Optional[datetime] = None
    cliente: Optional[str] = None
    direccion: Optional[str] = None
    telefono: Optional[str] = None
    pedido: Optional[str] = None
    factura: Optional[str] = None
    condicion: Optional[str] = None
    total: Optional[int] = None
    items: Optional[List[TripStopItemResponse]] = None

    class Config:
        from_attributes = True


class TripResponse(BaseModel):
    id: IdStr
    company_id: IdStr
    cobrador_id: IdStr
    chofer_id: Optional[IdStr] = None
    chofer_nombre: Optional[str] = None
    ayudante_id: Optional[IdStr] = None
    ayudante_nombre: Optional[str] = None
    warehouse_id: Optional[IdStr] = None
    punto_emision: Optional[str] = None
    patente: str
    fecha: date
    estado: str
    km_salida: Optional[int] = None
    km_llegada: Optional[int] = None
    peso_total_kg: Optional[Decimal] = None
    total_monto: Optional[Decimal] = None
    orden_carga_impresa: bool = False
    facturado_at: Optional[datetime] = None
    observaciones: Optional[str] = None
    route_session_id: Optional[IdStr] = None
    despachante_id: IdStr
    created_at: datetime
    stops: Optional[List[TripStopResponse]] = None

    class Config:
        from_attributes = True


class PendingOrderForDispatch(BaseModel):
    id: str
    customer_id: str
    customer_name: str
    numero: str
    total: Decimal
    peso_kg: Decimal
    trip_id: Optional[str] = None
    zona: Optional[str] = None
    condicion: Optional[str] = None
    vendedor_codigo: Optional[str] = None
    warehouse_id: Optional[str] = None
