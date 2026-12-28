"""Inteliforce schemas"""

from pydantic import BaseModel, Field
from typing import Optional, Any
from decimal import Decimal
from datetime import date, datetime
import uuid


class AuthExchangeRequest(BaseModel):
    api_key: str
    cedula: str


class AuthExchangeResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    sales_rep_id: uuid.UUID
    nombre: str
    rol: str


class MeResponse(BaseModel):
    id: uuid.UUID
    nombre: str
    cedula: Optional[str] = None
    rama: Optional[str] = None
    rol: str
    supervisor_id: Optional[uuid.UUID] = None
    activo: bool


class RouteStopResponse(BaseModel):
    customer_id: uuid.UUID
    razon_social: str
    nombre_fantasia: Optional[str] = None
    ruc: Optional[str] = None
    ci: Optional[str] = None
    codigo_interno: Optional[str] = None
    direccion: Optional[str] = None
    telefono: Optional[str] = None
    orden_visita: int
    route_id: uuid.UUID
    route_nombre: str
    latitud: Optional[float] = None
    longitud: Optional[float] = None
    credito_limite: Optional[float] = 0.0
    credito_usado: Optional[float] = 0.0
    saldo_disponible: Optional[float] = 0.0
    dias_plazo: Optional[int] = 15
    documentos_vencidos: Optional[int] = 0
    deuda_pendiente: Optional[float] = 0.0


class UpdateCustomerLocationRequest(BaseModel):
    lat: float
    lng: float
    motivo: str  # "cambio_local" | "precision_gps" | "deposito_alternativo" | "otro"
    notas: Optional[str] = None
    accuracy: Optional[float] = None


class TopProduct(BaseModel):
    product_id: uuid.UUID
    nombre: str
    cantidad_total: float
    ultima_compra: Optional[date] = None


class PendingInvoice(BaseModel):
    id: Optional[str] = None
    numero: Optional[str] = None
    fecha_emision: Optional[str] = None
    fecha_vencimiento: Optional[str] = None
    monto_total: float = 0.0
    saldo_pendiente: float = 0.0
    dias_atraso: int = 0
    vencido: bool = False


class Customer360Response(BaseModel):
    customer_id: uuid.UUID
    razon_social: str
    nombre_fantasia: Optional[str] = None
    ruc: Optional[str] = None
    ci: Optional[str] = None
    codigo_interno: Optional[str] = None
    direccion: Optional[str] = None
    telefono: Optional[str] = None
    email: Optional[str] = None
    latitud: Optional[float] = None
    longitud: Optional[float] = None
    credito_limite: float
    credito_usado: float
    saldo_disponible: float
    dias_plazo: Optional[int] = None
    cuentas_por_cobrar_pendiente: float
    documentos_vencidos: int
    cheques_en_cartera: float
    cheques_rechazados: float = 0.0
    pagares: float = 0.0
    deuda_total_consolidada: float = 0.0
    estado_credito: str = "normal"  # normal | moroso | bloqueado
    facturas_pendientes: list[PendingInvoice] = []
    ultimas_compras: list[dict] = []
    top_productos: list[TopProduct] = []
    avisos: list[str] = []
    dias_sin_compra: Optional[int] = None


class AttendancePunchRequest(BaseModel):
    tipo: str  # entrada | salida | almuerzo_inicio | almuerzo_fin
    lat: Optional[float] = None
    lng: Optional[float] = None
    accuracy: Optional[float] = None
    foto_url: Optional[str] = None
    notas: Optional[str] = None
    battery_level: Optional[float] = None
    offline_at: Optional[datetime] = None
    client_op_id: Optional[str] = None


class AttendancePunchResponse(BaseModel):
    ok: bool
    punch_id: str
    tipo: str
    recorded_at: str
    estado_jornada: str
    mensaje: str


class AttendanceTodayResponse(BaseModel):
    estado_jornada: str  # sin_marcar | en_jornada | en_pausa | jornada_cerrada
    hora_entrada: Optional[str] = None
    hora_salida: Optional[str] = None
    minutos_trabajados: int = 0
    marcaciones: list[dict] = []
    colaborador: dict = {}
    metricas_empresa: dict = {}


class TeamAttendanceResponse(BaseModel):
    colaboradores: list[dict] = []
    metricas: dict = {}
    empresa: dict = {}


class MobileOrderItem(BaseModel):
    product_id: uuid.UUID
    cantidad: Decimal
    precio_unitario: Decimal
    descuento_pct: Decimal = Decimal("0")
    descuento_unitario: Decimal = Decimal("0")
    actividad_id: Optional[uuid.UUID] = None
    bonificada: bool = False
    iva_tasa: Decimal = Decimal("10")


class MobileOrderCreate(BaseModel):
    customer_id: uuid.UUID
    condicion: str = "contado"
    plazo_dias: Optional[int] = None  # vacío = el registrado del cliente; uno mayor queda pendiente de aprobación
    forma_pago: Optional[str] = None  # efectivo | cheque_dia | factura_firmada | cheque_plazo
    items: list[MobileOrderItem] = Field(min_length=1)
    observaciones: Optional[str] = None
    credit_authorization_id: Optional[uuid.UUID] = None
    client_op_id: Optional[str] = None  # generado una vez en el celular; reenvíos devuelven la misma venta
    lat: Optional[float] = Field(default=None, ge=-90, le=90)  # vacío = sin GPS: el pedido entra igual
    lng: Optional[float] = Field(default=None, ge=-180, le=180)
    accuracy: Optional[float] = Field(default=None, ge=0, lt=1_000_000)


class ProductSearchResult(BaseModel):
    id: uuid.UUID
    sku: str
    nombre: str
    precio_venta: float
    stock: float
    unidad_medida: str
    linea_nombre: Optional[str] = None


class TargetLineBreakdown(BaseModel):
    product_line_id: Optional[uuid.UUID] = None
    nombre: str
    meta_gs: float
    venta_gs: float
    pct_gs: float
    meta_unidades: float
    unidades: float
    pct_unidades: float
    cumplido: bool


class SyncRecord(BaseModel):
    record_type: str  # tracking_log | visit | attendance
    convex_id: str
    employee_convex_id: Optional[str] = None
    recorded_at: Optional[datetime] = None
    payload: dict[str, Any]


class SyncRequest(BaseModel):
    records: list[SyncRecord]


class SyncResponse(BaseModel):
    received: int
    upserted: int


# ── Auth directa (sin SueldOK) ────────────────────────────────────────────────

class DirectLoginRequest(BaseModel):
    cedula: str
    pin: str
    company_id: uuid.UUID


class SetPinRequest(BaseModel):
    cedula: str
    api_key: str  # usa la service key como autorización de bootstrap
    pin: str


# ── Dispositivo FCM ───────────────────────────────────────────────────────────

class RegisterDeviceRequest(BaseModel):
    fcm_token: str
    platform: str = "android"
    app_version: Optional[str] = None


# ── Visitas ───────────────────────────────────────────────────────────────────

class CheckInRequest(BaseModel):
    customer_id: uuid.UUID
    lat: Optional[float] = None  # sin GPS viene vacio y queda anotado
    lng: Optional[float] = None
    accuracy: Optional[float] = None  # metros — se usa para validar rango ajustado
    offline_at: Optional[datetime] = None  # timestamp real si vino offline
    client_op_id: Optional[str] = None  # código que le puso el celular; los reenvíos devuelven la misma visita
    fuera_de_rango: bool = False  # el vendedor confirma que está en el local: se registra con la nota


class CheckOutRequest(BaseModel):
    lat: Optional[float] = None
    lng: Optional[float] = None
    notas: Optional[str] = None
    estado: str = "cerrada"  # cerrada | sin_pedido
    motivo_codigo: Optional[int] = None
    offline_at: Optional[datetime] = None


class VisitResponse(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    estado: str
    checkin_at: datetime
    checkout_at: Optional[datetime] = None
    notas: Optional[str] = None
    sale_id: Optional[uuid.UUID] = None


# ── Incidencias ───────────────────────────────────────────────────────────────

class IncidentCreate(BaseModel):
    tipo: str  # quiebre | producto_danado | falta_espacio | competencia | otro
    descripcion: str
    urgencia: str = "normal"
    producto_id: Optional[uuid.UUID] = None


class IncidentResponse(BaseModel):
    id: uuid.UUID
    tipo: str
    descripcion: str
    urgencia: str
    created_at: datetime


# ── Lotes y vencimientos ──────────────────────────────────────────────────────

class LotExpiryUpsert(BaseModel):
    product_id: uuid.UUID
    lote: Optional[str] = None
    fecha_vencimiento: date
    cantidad_unidades: Optional[int] = None


class LotExpiryResponse(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    product_nombre: Optional[str] = None
    lote: Optional[str] = None
    fecha_vencimiento: date
    cantidad_unidades: Optional[int] = None
    dias_para_vencer: int
    updated_at: datetime


# ── Media ─────────────────────────────────────────────────────────────────────

class MediaResponse(BaseModel):
    id: uuid.UUID
    tipo: str
    url: str
    filename: Optional[str] = None
    size_bytes: Optional[int] = None
    created_at: datetime
