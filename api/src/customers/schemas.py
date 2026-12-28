"""Customer schemas"""

from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime
from uuid import UUID
from decimal import Decimal


class FichaComercial(BaseModel):
    """Datos comerciales del cliente (11-01). El nombre del subramo y su ramo los pone el servidor."""
    barrio: Optional[str] = Field(default=None, max_length=60)
    zona: Optional[str] = Field(default=None, max_length=60)
    canal_venta: Optional[str] = Field(default=None, max_length=40)
    categoria_cliente: Optional[str] = Field(default=None, max_length=10)
    cod_subramo: Optional[str] = Field(default=None, max_length=20)
    cobrador_id: Optional[UUID] = None
    contribuyente: Optional[str] = Field(default=None, max_length=120)
    telefono2: Optional[str] = Field(default=None, max_length=25)
    observacion: Optional[str] = None
    latitud: Optional[float] = Field(default=None, ge=-90, le=90)
    longitud: Optional[float] = Field(default=None, ge=-180, le=180)


class CustomerCreate(FichaComercial):
    company_id: UUID
    tipo_persona: str = "juridica"
    tipo: Optional[str] = "cliente"
    ruc: Optional[str] = Field(default=None, max_length=20)
    extra_club_numero: Optional[str] = Field(default=None, max_length=40)
    empresa_vinculada_nombre: Optional[str] = Field(default=None, max_length=255)
    empresa_vinculada_ruc: Optional[str] = Field(default=None, max_length=20)
    ci: Optional[str] = Field(default=None, max_length=20)
    razon_social: str = Field(min_length=2, max_length=255)
    nombre_fantasia: Optional[str] = None
    condicion_iva: Optional[str] = None
    direccion: Optional[str] = None
    ciudad: Optional[str] = None
    departamento: Optional[str] = None
    telefono: Optional[str] = None
    email: Optional[str] = None
    contacto: Optional[str] = None
    price_list_id: Optional[UUID] = None
    precio_politica: int = 0
    credito_preventa_habilitado: bool = False
    credito_limite: Decimal = Decimal("0")
    limite_credito: Optional[Decimal] = Decimal("0")
    pago_default: str = "contado"
    es_agente_retencion: bool = False
    regimen_retencion: Optional[str] = "general"
    porcentaje_retencion_iva: Optional[Decimal] = Decimal("30.00")
    idioma: Optional[str] = "es"
    whatsapp_valido: Optional[bool] = True
    activo: bool = True


class CustomerUpdate(FichaComercial):
    razon_social: Optional[str] = None
    ruc: Optional[str] = None
    ci: Optional[str] = None
    tipo_persona: Optional[str] = None
    tipo: Optional[str] = None
    nombre_fantasia: Optional[str] = None
    condicion_iva: Optional[str] = None
    direccion: Optional[str] = None
    ciudad: Optional[str] = None
    departamento: Optional[str] = None
    telefono: Optional[str] = None
    email: Optional[str] = None
    contacto: Optional[str] = None
    price_list_id: Optional[UUID] = None
    precio_politica: Optional[int] = None
    credito_preventa_habilitado: Optional[bool] = None
    credito_limite: Optional[Decimal] = None
    limite_credito: Optional[Decimal] = None
    pago_default: Optional[str] = None
    es_agente_retencion: Optional[bool] = None
    regimen_retencion: Optional[str] = None
    porcentaje_retencion_iva: Optional[Decimal] = None
    idioma: Optional[str] = None
    whatsapp_valido: Optional[bool] = None
    arquetipo: Optional[str] = None
    tags: Optional[list[str]] = None
    ia_analisis: Optional[dict] = None
    activo: Optional[bool] = None
    extra_club_numero: Optional[str] = None
    empresa_vinculada_nombre: Optional[str] = None
    empresa_vinculada_ruc: Optional[str] = None


class CustomerResponse(BaseModel):
    id: UUID
    aviso: Optional[str] = None
    company_id: UUID
    tipo_persona: str
    tipo: Optional[str] = "cliente"
    ruc: Optional[str] = None
    extra_club_numero: Optional[str] = None
    empresa_vinculada_nombre: Optional[str] = None
    empresa_vinculada_ruc: Optional[str] = None
    ci: Optional[str] = None
    razon_social: str
    codigo_legacy: Optional[str] = None
    latitud: Optional[float] = None
    longitud: Optional[float] = None
    nombre_fantasia: Optional[str] = None
    condicion_iva: Optional[str] = None
    direccion: Optional[str] = None
    ciudad: Optional[str] = None
    departamento: Optional[str] = None
    telefono: Optional[str] = None
    email: Optional[str] = None
    contacto: Optional[str] = None
    price_list_id: Optional[UUID] = None
    precio_politica: int = 0
    credito_preventa_habilitado: bool = False
    credito_limite: float
    limite_credito: Optional[float] = 0.0
    credito_usado: float
    pago_default: Optional[str] = None
    es_agente_retencion: Optional[bool] = False
    regimen_retencion: Optional[str] = "general"
    porcentaje_retencion_iva: Optional[float] = 30.0
    idioma: Optional[str] = "es"
    whatsapp_valido: Optional[bool] = True
    arquetipo: Optional[str] = None
    tags: Optional[list[str]] = []
    ia_analisis: Optional[dict] = {}
    activo: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class CustomerDetalle(CustomerResponse, FichaComercial):
    """La ficha completa de un cliente. La lista no la trae: son más de diez mil."""
    subramo_nombre: Optional[str] = None
    cod_ramo: Optional[str] = None
    ramo_nombre: Optional[str] = None
