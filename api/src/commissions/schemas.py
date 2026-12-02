from pydantic import BaseModel, Field, model_validator
from typing import Optional
from datetime import datetime, date
from uuid import UUID
from decimal import Decimal


class CommissionRuleCreate(BaseModel):
    company_id: UUID
    nombre: str
    tipo: str = "porcentaje"  # porcentaje | monto_fijo_producto
    vendedor_id: Optional[UUID] = None
    porcentaje: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    monto_fijo: Optional[Decimal] = Field(default=None, ge=0)
    aplica_a: str = "total"
    categoria_ids: Optional[list[UUID]] = None
    producto_ids: Optional[list[UUID]] = None
    monto_minimo: Optional[Decimal] = None
    monto_maximo: Optional[Decimal] = None
    valido_desde: Optional[date] = None
    valido_hasta: Optional[date] = None


class CommissionRuleUpdate(BaseModel):
    nombre: Optional[str] = None
    tipo: Optional[str] = None
    porcentaje: Optional[Decimal] = Field(default=None, ge=0, le=100)
    monto_fijo: Optional[Decimal] = Field(default=None, ge=0)
    aplica_a: Optional[str] = None
    vendedor_id: Optional[UUID] = None
    categoria_ids: Optional[list[UUID]] = None
    producto_ids: Optional[list[UUID]] = None
    monto_minimo: Optional[Decimal] = None
    monto_maximo: Optional[Decimal] = None
    valido_desde: Optional[date] = None
    valido_hasta: Optional[date] = None
    activo: Optional[bool] = None


class CommissionRuleResponse(BaseModel):
    id: UUID
    company_id: UUID
    nombre: str
    tipo: str
    vendedor_id: Optional[UUID] = None
    vendedor_nombre: Optional[str] = None
    porcentaje: Decimal
    monto_fijo: Optional[Decimal] = None
    aplica_a: str
    categoria_ids: Optional[list[UUID]] = None
    producto_ids: Optional[list[UUID]] = None
    monto_minimo: Optional[Decimal] = None
    monto_maximo: Optional[Decimal] = None
    valido_desde: Optional[date] = None
    valido_hasta: Optional[date] = None
    activo: bool
    created_at: datetime

    class Config:
        from_attributes = True


class SalesCommissionResponse(BaseModel):
    id: UUID
    company_id: UUID
    rule_id: Optional[UUID] = None
    rule_nombre: Optional[str] = None
    sale_id: Optional[UUID] = None
    sale_numero: Optional[str] = None
    vendedor_id: Optional[UUID] = None
    vendedor_nombre: Optional[str] = None
    sector: Optional[str] = None
    tipo_origen: Optional[str] = "venta"
    section_id: Optional[UUID] = None
    section_nombre: Optional[str] = None
    product_id: Optional[UUID] = None
    product_nombre: Optional[str] = None
    periodo: Optional[str] = None
    cantidad: Optional[Decimal] = None
    base_calculo: Decimal
    porcentaje: Decimal
    monto_comision: Decimal
    moneda: str
    estado: str
    fecha_pago: Optional[date] = None
    notas: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class CommissionSummary(BaseModel):
    vendedor_id: Optional[str] = None
    vendedor_nombre: Optional[str] = None
    sector: Optional[str] = None
    total_ventas: Decimal
    total_comisiones: Decimal
    cantidad_operaciones: int
    pendiente_pago: Decimal


class CommissionBatchPayRequest(BaseModel):
    sector: Optional[str] = None
    vendedor_id: Optional[UUID] = None
    commission_ids: Optional[list[UUID]] = None
    fecha_pago: Optional[date] = None


class SectionScaleItem(BaseModel):
    min_cumplimiento_pct: Decimal = Field(ge=0)
    porcentaje_comision: Decimal = Field(ge=0, le=100)


class SectionMemberInput(BaseModel):
    user_id: UUID
    rol_en_seccion: str = "Responsable"
    porcentaje_reparto: Decimal = Field(gt=0, le=100)


class SectionConfigUpsert(BaseModel):
    meta_venta: Decimal = Field(default=Decimal("0"), ge=0)
    meta_rentabilidad_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    escalas: list[SectionScaleItem] = Field(default_factory=list)
    activo: bool = True
    members: list[SectionMemberInput] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_members_split(self):
        total = sum(m.porcentaje_reparto for m in self.members)
        if total > Decimal("100"):
            raise ValueError("La suma de porcentajes de reparto no puede superar 100%")
        return self


class SectionCalculateRequest(BaseModel):
    periodo: str = Field(pattern=r"^\d{4}-\d{2}$")
    section_id: Optional[UUID] = None


class CommissionExportSueldokRequest(BaseModel):
    periodo: str = Field(pattern=r"^\d{4}-\d{2}$")
    commission_ids: Optional[list[UUID]] = None
