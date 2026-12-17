"""Product schemas"""

from pydantic import BaseModel, Field, ConfigDict
from typing import Optional
from datetime import datetime
from uuid import UUID
from decimal import Decimal


class ProductSectionCreate(BaseModel):
    company_id: Optional[UUID] = None
    nombre: str = Field(min_length=1, max_length=100)
    orden: int = 0
    activo: bool = True


class ProductSectionUpdate(BaseModel):
    nombre: Optional[str] = Field(default=None, max_length=100)
    orden: Optional[int] = None
    activo: Optional[bool] = None


class ProductSectionResponse(BaseModel):
    id: UUID
    company_id: UUID
    nombre: str
    orden: int = 0
    activo: bool = True

    model_config = ConfigDict(from_attributes=True)


class RepresentativeCreate(BaseModel):
    company_id: Optional[UUID] = None
    nombre: str = Field(min_length=1, max_length=150)
    contacto: Optional[str] = Field(default=None, max_length=200)
    telefono: Optional[str] = Field(default=None, max_length=50)
    activo: bool = True
    supplier_ids: Optional[list[UUID]] = None


class RepresentativeUpdate(BaseModel):
    nombre: Optional[str] = Field(default=None, max_length=150)
    contacto: Optional[str] = Field(default=None, max_length=200)
    telefono: Optional[str] = Field(default=None, max_length=50)
    activo: Optional[bool] = None
    supplier_ids: Optional[list[UUID]] = None


class RepresentativeResponse(BaseModel):
    id: UUID
    company_id: UUID
    nombre: str
    contacto: Optional[str] = None
    telefono: Optional[str] = None
    activo: bool = True
    created_at: datetime
    supplier_ids: Optional[list[UUID]] = None

    model_config = ConfigDict(from_attributes=True)


class SupplierRepresentativesPayload(BaseModel):
    representative_ids: list[UUID] = Field(default_factory=list)


class ProductBrandCreate(BaseModel):
    company_id: Optional[UUID] = None
    nombre: str = Field(min_length=1, max_length=120)
    representative_id: Optional[UUID] = None
    activo: bool = True


class ProductBrandUpdate(BaseModel):
    nombre: Optional[str] = Field(default=None, max_length=120)
    representative_id: Optional[UUID] = None
    activo: Optional[bool] = None


class ProductBrandResponse(BaseModel):
    id: UUID
    company_id: UUID
    nombre: str
    representative_id: Optional[UUID] = None
    activo: bool = True
    representative: Optional[RepresentativeResponse] = None

    model_config = ConfigDict(from_attributes=True)


class CategoryCreate(BaseModel):
    company_id: UUID
    parent_id: Optional[UUID] = None
    section_id: Optional[UUID] = None
    nombre: str = Field(min_length=1, max_length=100)
    codigo: Optional[str] = Field(default=None, max_length=20)


class CategoryUpdate(BaseModel):
    nombre: Optional[str] = Field(default=None, min_length=1, max_length=100)
    codigo: Optional[str] = Field(default=None, max_length=20)
    parent_id: Optional[UUID] = None
    section_id: Optional[UUID] = None
    activo: Optional[bool] = None


class CategoryResponse(BaseModel):
    id: UUID
    company_id: UUID
    parent_id: Optional[UUID] = None
    section_id: Optional[UUID] = None
    nombre: str
    codigo: Optional[str] = None
    activo: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CategorySafeDeletePayload(BaseModel):
    reassign_to_id: Optional[UUID] = None


class ProductCreate(BaseModel):
    company_id: UUID
    categoria_id: Optional[UUID] = None
    supplier_id: Optional[UUID] = None
    representative_id: Optional[UUID] = None
    brand_id: Optional[UUID] = None
    tipo_variante: Optional[str] = None
    section_id: Optional[UUID] = None
    sku: Optional[str] = Field(default=None, max_length=50)
    codigo_barra: Optional[str] = Field(default=None, max_length=50)
    nombre: str = Field(min_length=1, max_length=200)
    descripcion: Optional[str] = None
    tipo: str = "producto"
    tipo_producto: str = "producto"  # producto | materia_prima | insumo | servicio
    modalidad_abastecimiento: str = "propio"  # propio | consignacion
    tipo_venta: str = "unidad"
    unidad_medida: str = "UN"
    iva_tasa: Decimal = Decimal("10")
    metodo_costeo: str = "promedio"
    tiene_lotes: bool = False
    tiene_vencimiento: bool = False
    tiene_serial: bool = False
    stock_minimo: int = 0
    stock_maximo: Optional[int] = None
    peso_kg: Optional[Decimal] = None
    plu_balanza: Optional[int] = None
    imagen_url: Optional[str] = None
    precio_venta: Decimal = Decimal("0")
    costo_promedio: Decimal = Decimal("0")
    ultimo_costo: Decimal = Decimal("0")
    costo_landed: Decimal = Decimal("0")


class ProductUpdate(BaseModel):
    sku: Optional[str] = None
    categoria_id: Optional[UUID] = None
    supplier_id: Optional[UUID] = None
    representative_id: Optional[UUID] = None
    brand_id: Optional[UUID] = None
    tipo_variante: Optional[str] = None
    section_id: Optional[UUID] = None
    codigo_barra: Optional[str] = None
    nombre: Optional[str] = None
    descripcion: Optional[str] = None
    tipo: Optional[str] = None
    tipo_producto: Optional[str] = None  # producto | materia_prima | insumo | servicio
    modalidad_abastecimiento: Optional[str] = None  # propio | consignacion
    tipo_venta: Optional[str] = None
    unidad_medida: Optional[str] = None
    iva_tasa: Optional[Decimal] = None
    metodo_costeo: Optional[str] = None
    tiene_lotes: Optional[bool] = None
    tiene_vencimiento: Optional[bool] = None
    tiene_serial: Optional[bool] = None
    stock_minimo: Optional[int] = None
    stock_maximo: Optional[int] = None
    peso_kg: Optional[Decimal] = None
    plu_balanza: Optional[int] = None
    imagen_url: Optional[str] = None
    activo: Optional[bool] = None
    precio_venta: Optional[Decimal] = None
    costo_promedio: Optional[Decimal] = None
    ultimo_costo: Optional[Decimal] = None
    costo_landed: Optional[Decimal] = None


class ProductResponse(BaseModel):
    id: UUID
    company_id: UUID
    categoria_id: Optional[UUID] = None
    supplier_id: Optional[UUID] = None
    representative_id: Optional[UUID] = None
    brand_id: Optional[UUID] = None
    tipo_variante: Optional[str] = None
    section_id: Optional[UUID] = None
    supplier_nombre: Optional[str] = None
    representative_nombre: Optional[str] = None
    brand_nombre: Optional[str] = None
    proveedor_oficial_id: Optional[UUID] = None
    proveedor_oficial_nombre: Optional[str] = None
    ultimo_proveedor_id: Optional[UUID] = None
    ultimo_proveedor_nombre: Optional[str] = None
    fecha_ultima_compra: Optional[datetime] = None
    sku: str
    codigo_barra: Optional[str] = None
    nombre: str
    descripcion: Optional[str] = None
    tipo: str
    tipo_producto: str = "producto"  # producto | materia_prima | insumo | servicio
    modalidad_abastecimiento: str = "propio"  # propio | consignacion
    tipo_venta: str = "unidad"
    unidad_medida: str
    iva_tasa: Decimal
    metodo_costeo: str
    tiene_lotes: bool
    tiene_vencimiento: bool
    tiene_serial: bool
    stock_minimo: int
    stock_maximo: Optional[int] = None
    stock_actual: Optional[Decimal] = Decimal("0")
    stock_disponible: Optional[Decimal] = Decimal("0")
    peso_kg: Optional[Decimal] = None
    plu_balanza: Optional[int] = None
    imagen_url: Optional[str] = None
    precio_venta: Decimal = Decimal("0")
    costo_promedio: Decimal = Decimal("0")
    ultimo_costo: Decimal = Decimal("0")
    costo_landed: Decimal = Decimal("0")
    activo: bool
    created_at: datetime
    updated_at: datetime
    categoria: Optional[CategoryResponse] = None
    representative: Optional[RepresentativeResponse] = None
    brand: Optional[ProductBrandResponse] = None
    # Campos de promoción vigente (si aplica hoy)
    precio_regular: Optional[Decimal] = None
    precio_promo: Optional[Decimal] = None
    en_promocion: bool = False
    promocion_id: Optional[str] = None
    promocion_nombre: Optional[str] = None
    promo_dias_semana: Optional[list[int]] = None
    promo_valido_desde: Optional[str] = None
    promo_valido_hasta: Optional[str] = None
    promo_horario_desde: Optional[str] = None
    promo_horario_hasta: Optional[str] = None
    promo_es_hora_loca: bool = False
    promo_excluir_fechas: Optional[list[str]] = None
    promo_cantidad_minima: Optional[int] = None
    # Escala mayorista preferencial / primer escalón (sp_tiered_prices)
    precio_mayorista: Optional[Decimal] = None
    precio_mayorista_min_qty: Optional[int] = None
    # Precio de venta promedio histórico ponderado real (en caja)
    precio_promedio_real: Optional[Decimal] = None

    model_config = ConfigDict(from_attributes=True)


class PaginatedProductResponse(BaseModel):
    items: list[ProductResponse]
    total: int
    limit: int
    offset: int
    page: int
    total_pages: int


class AssignSupplierRequest(BaseModel):
    product_id: UUID
    supplier_id: Optional[UUID] = None


class AssignSupplierBatchRequest(BaseModel):
    assignments: list[AssignSupplierRequest]


class ToggleProductActiveRequest(BaseModel):
    product_id: UUID
    activo: Optional[bool] = None
