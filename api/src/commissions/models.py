from sqlalchemy import Column, String, Boolean, DateTime, Numeric, Text, Date, ForeignKey, JSON, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID, ARRAY, JSONB
from sqlalchemy.sql import func
from api.src.db import Base


DEFAULT_SECTION_SCALES = [
    {"min_cumplimiento_pct": 80, "porcentaje_comision": 0.5},
    {"min_cumplimiento_pct": 100, "porcentaje_comision": 1.0},
    {"min_cumplimiento_pct": 120, "porcentaje_comision": 1.5},
]


class CommissionRule(Base):
    __tablename__ = "commission_rules"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    company_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    nombre = Column(String(100), nullable=False)
    tipo = Column(String(30), nullable=False)  # porcentaje | monto_fijo_producto
    vendedor_id = Column(UUID(as_uuid=True))
    porcentaje = Column(Numeric(5, 2), nullable=False, server_default="0")
    monto_fijo = Column(Numeric(15, 0), nullable=True)  # Monto fijo PYG por unidad vendida (ej. Telebingo)
    aplica_a = Column(String(20), server_default="total")
    categoria_ids = Column(ARRAY(UUID))
    producto_ids = Column(ARRAY(UUID))
    monto_minimo = Column(Numeric(15, 0))
    monto_maximo = Column(Numeric(15, 0))
    valido_desde = Column(Date)
    valido_hasta = Column(Date)
    activo = Column(Boolean, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class SalesCommission(Base):
    __tablename__ = "sales_commissions"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    company_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    rule_id = Column(UUID(as_uuid=True))
    sale_id = Column(UUID(as_uuid=True), index=True)
    vendedor_id = Column(UUID(as_uuid=True), index=True)
    tipo_origen = Column(String(60), server_default="venta")  # venta | seccion | producto_caja
    section_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    product_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    periodo = Column(String(20), nullable=True, index=True)  # YYYY-MM
    cantidad = Column(Numeric(12, 3), nullable=True)
    base_calculo = Column(Numeric(15, 0), nullable=False)
    porcentaje = Column(Numeric(5, 2), nullable=False)
    monto_comision = Column(Numeric(15, 0), nullable=False)
    moneda = Column(String(3), server_default="PYG")
    estado = Column(String(20), server_default="calculada")  # calculada | pendiente | pagada | anulada | enviada_sueldok
    fecha_pago = Column(Date)
    notas = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class SectionCommissionConfig(Base):
    __tablename__ = "section_commission_configs"
    __table_args__ = (UniqueConstraint("company_id", "section_id", name="uq_section_commission_config"),)

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    company_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    section_id = Column(UUID(as_uuid=True), ForeignKey("product_sections.id", ondelete="CASCADE"), nullable=False, index=True)
    meta_venta = Column(Numeric(15, 0), nullable=False, server_default="0")
    meta_rentabilidad_pct = Column(Numeric(5, 2), nullable=False, server_default="0")
    escalas = Column(JSON().with_variant(JSONB, "postgresql"), nullable=False, default=lambda: list(DEFAULT_SECTION_SCALES))
    activo = Column(Boolean, nullable=False, server_default="true")
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SectionCommissionMember(Base):
    __tablename__ = "section_commission_members"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    config_id = Column(UUID(as_uuid=True), ForeignKey("section_commission_configs.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    rol_en_seccion = Column(String(60), nullable=False, server_default="Responsable")
    porcentaje_reparto = Column(Numeric(5, 2), nullable=False)
