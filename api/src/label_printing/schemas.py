from pydantic import BaseModel, Field
from typing import Optional
from uuid import UUID
from datetime import date, datetime
from decimal import Decimal


# ── Config de impresoras ──────────────────────────────────────────────────

class LabelPrinterConfigUpsert(BaseModel):
    nombre: str
    conexion: Optional[str] = None  # solo zebra: qz_tray, red_tcp
    qz_printer_name: Optional[str] = None
    host: Optional[str] = None
    puerto_tcp: Optional[int] = None
    ancho_mm: Decimal
    alto_mm: Decimal
    columnas: int = 1
    gap_horizontal_mm: Decimal = Decimal("0")
    gap_vertical_mm: Decimal = Decimal("0")
    margen_izquierdo_mm: Decimal = Decimal("0")
    dpmm_x: Decimal = Decimal("8")
    dpmm_y: Decimal = Decimal("8")
    offsets_columnas_mm: Optional[str] = None
    offset_vertical_mm: Decimal = Decimal("0")
    activa: bool = True


class LabelPrinterConfigResponse(LabelPrinterConfigUpsert):
    id: UUID
    company_id: UUID
    tipo: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# ── Plantillas ─────────────────────────────────────────────────────────────

class LabelTemplateFields(BaseModel):
    mostrar_nombre: bool = True
    mostrar_precio: bool = True
    mostrar_escalas: bool = True
    jerarquia_precio: str = "minorista_gigante"  # minorista_gigante | mayorista_gigante | doble_destacado
    mostrar_costo: bool = False
    mostrar_barcode: bool = True
    mostrar_sku: bool = False
    mostrar_proveedor: bool = False
    mostrar_fecha: bool = False
    mostrar_encabezado: bool = True
    texto_encabezado: str = ""  # vacio = nombre de la empresa
    fuente_tamano_nombre: int = 8
    fuente_tamano_precio: int = 14
    fuente_tamano_escala: int = 8


class LabelTemplateCreate(BaseModel):
    tipo_impresora: str
    nombre: str
    es_default: bool = False
    # dict libre a proposito: cada impresora tiene su propio conjunto de
    # parametros de diseno y siguen evolucionando. Con un schema rigido
    # (LabelTemplateFields) Pydantic descartaba EN SILENCIO todo lo que no
    # reconocia, asi que aprobar un diseno de gondola guardaba solo los campos
    # viejos de la Pantum y al recargar volvia a los valores por defecto.
    campos: dict = Field(default_factory=dict)


class LabelTemplateResponse(BaseModel):
    id: UUID
    company_id: UUID
    tipo_impresora: str
    nombre: str
    es_default: bool
    campos: dict
    aprobada: bool = False
    aprobada_en: Optional[datetime] = None
    aprobada_por: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# ── Resolución de origen (productos sueltos / proveedor / recepción / categoría) ──

class LabelSourceItem(BaseModel):
    product_id: UUID
    cantidad: int = Field(ge=1)


class LabelSourceFilter(BaseModel):
    producto_ids: Optional[list[LabelSourceItem]] = None
    proveedor_id: Optional[UUID] = None
    receipt_id: Optional[UUID] = None
    categoria_id: Optional[UUID] = None
    purchase_order_id: Optional[UUID] = None  # factura de compra
    precios_desde: Optional[date] = None  # productos cuyo precio cambió desde ese día
    cantidad_default: int = 1


class PriceScaleTierItem(BaseModel):
    min_qty: int
    precio_unitario: Decimal


class ResolvedLabelItem(BaseModel):
    product_id: UUID
    nombre: str
    sku: Optional[str] = None
    codigo_barra: Optional[str] = None
    precio_venta: Decimal
    costo_unitario: Optional[Decimal] = None
    proveedor_nombre: Optional[str] = None
    fecha: Optional[str] = None
    cantidad: int
    categoria_nombre: Optional[str] = None
    escalas: list[PriceScaleTierItem] = Field(default_factory=list)
    # precio_venta de arriba es SIEMPRE el estandar. Estos dos existen solo
    # para poder avisar en pantalla que el producto esta en oferta hoy y que
    # el cartel, a proposito, no la refleja.
    en_promocion: bool = False
    precio_promocional: Optional[Decimal] = None


# ── Impresión Zebra ────────────────────────────────────────────────────────

class PrintZebraRequest(BaseModel):
    items: list[ResolvedLabelItem]
    template_id: Optional[UUID] = None
    campos: dict = Field(default_factory=dict)


class PrintZebraResponse(BaseModel):
    zpl: str
    enviado_por_red: bool


# ── Identidad digital para QZ Tray (impresión silenciosa) ──────────────────

class QzCertificateResponse(BaseModel):
    certificate: str


class QzSignRequest(BaseModel):
    request: str


class QzSignResponse(BaseModel):
    signature: str


class PrintPantumRequest(BaseModel):
    items: list[ResolvedLabelItem]
    campos: dict = Field(default_factory=dict)


class PrintPantumResponse(BaseModel):
    tspl: str
    etiquetas: int
