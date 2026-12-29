"""Product schemas"""

from pydantic import BaseModel, Field, model_validator
from typing import Optional
from datetime import datetime
from uuid import UUID
from decimal import Decimal


class CategoryCreate(BaseModel):
    company_id: UUID
    parent_id: Optional[UUID] = None
    nombre: str = Field(min_length=1, max_length=100)
    codigo: Optional[str] = Field(default=None, max_length=20)


class CategoryResponse(BaseModel):
    id: UUID
    company_id: UUID
    parent_id: Optional[UUID] = None
    nombre: str
    codigo: Optional[str] = None
    activo: bool
    created_at: datetime

    class Config:
        from_attributes = True


class FichaEmpaque(BaseModel):
    """Empaque y códigos del proveedor (11-05)."""
    cajas_por_piso: Optional[int] = Field(default=None, ge=0)
    cajas_por_pallet: Optional[int] = Field(default=None, ge=0)
    peso_bruto_kg: Optional[Decimal] = Field(default=None, ge=0)
    comision: Optional[Decimal] = Field(default=None, ge=0, le=100)
    codisap: Optional[str] = Field(default=None, max_length=40)
    referencia_proveedor: Optional[str] = Field(default=None, max_length=255)
    presentacion: Optional[str] = Field(default=None, max_length=100)
    envase_retornable: bool = False


class ProductCreate(FichaEmpaque):
    company_id: UUID
    categoria_id: Optional[UUID] = None
    supplier_id: Optional[UUID] = None
    sku: Optional[str] = Field(default=None, max_length=50)
    codigo_barra: Optional[str] = Field(default=None, max_length=50)
    nombre: str = Field(min_length=1, max_length=200)
    descripcion: Optional[str] = None
    tipo: str = "producto"
    tipo_producto: str = "producto"  # producto | materia_prima | insumo | servicio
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
    unidades_por_caja: Optional[Decimal] = None
    caja_unitaria_factor: Optional[Decimal] = None
    plu_balanza: Optional[int] = None
    imagen_url: Optional[str] = None
    precio_venta: Decimal = Decimal("0")
    costo_promedio: Decimal = Decimal("0")
    ultimo_costo: Decimal = Decimal("0")
    costo_landed: Decimal = Decimal("0")

    @model_validator(mode="after")
    def validate_unidades_por_caja(self):
        es_servicio = (self.tipo or "").lower() == "servicio" or (self.tipo_producto or "").lower() == "servicio"
        if not es_servicio:
            if self.unidades_por_caja is None or self.unidades_por_caja < 1 or self.unidades_por_caja > 9999:
                raise ValueError("unidades_por_caja debe estar entre 1 y 9999 para productos físicos")
        return self


class ProductUpdate(FichaEmpaque):
    sku: Optional[str] = None
    categoria_id: Optional[UUID] = None
    supplier_id: Optional[UUID] = None
    codigo_barra: Optional[str] = None
    nombre: Optional[str] = None
    descripcion: Optional[str] = None
    tipo: Optional[str] = None
    tipo_producto: Optional[str] = None  # producto | materia_prima | insumo | servicio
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
    unidades_por_caja: Optional[Decimal] = None
    caja_unitaria_factor: Optional[Decimal] = None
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
    supplier_nombre: Optional[str] = None
    sku: str = ""
    codigo_barra: Optional[str] = None
    nombre: str = ""
    descripcion: Optional[str] = None
    tipo: str = "producto"
    tipo_producto: str = "producto"  # producto | materia_prima | insumo | servicio
    tipo_venta: str = "unidad"
    unidad_medida: Optional[str] = "UN"
    iva_tasa: Optional[Decimal] = Decimal("10")
    metodo_costeo: Optional[str] = "promedio"
    tiene_lotes: Optional[bool] = False
    tiene_vencimiento: Optional[bool] = False
    tiene_serial: Optional[bool] = False
    stock_minimo: Optional[int] = 0
    stock_maximo: Optional[int] = None
    stock_actual: Optional[int | float] = 0
    stock_disponible: Optional[int | float] = 0
    peso_kg: Optional[Decimal] = None
    unidades_por_caja: Optional[Decimal] = None
    caja_unitaria_factor: Optional[Decimal] = None
    plu_balanza: Optional[int] = None
    imagen_url: Optional[str] = None
    precio_venta: Optional[Decimal] = Decimal("0")
    costo_promedio: Optional[Decimal] = Decimal("0")
    ultimo_costo: Optional[Decimal] = Decimal("0")
    costo_landed: Optional[Decimal] = Decimal("0")
    activo: Optional[bool] = True
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    categoria: Optional[CategoryResponse] = None
    # Campos de promoción vigente (si aplica hoy)
    precio_regular: Optional[Decimal] = None
    precio_promo: Optional[Decimal] = None
    en_promocion: bool = False
    promocion_id: Optional[str] = None
    promocion_nombre: Optional[str] = None
    promo_dias_semana: Optional[list[int]] = None
    # Escala mayorista preferencial / primer escalón (sp_tiered_prices)
    precio_mayorista: Optional[Decimal] = None
    precio_mayorista_min_qty: Optional[int] = None
    # Precio de venta promedio histórico ponderado real (en caja)
    precio_promedio_real: Optional[Decimal] = None

    class Config:
        from_attributes = True


class ProductDetalle(ProductResponse, FichaEmpaque):
    """La ficha completa de un producto; la lista no trae estos datos."""
