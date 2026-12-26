"""Modelos ORM de periodos de nomina (Etapa 3.1/3.2)."""
from __future__ import annotations

from sqlalchemy import Column, Date, DateTime, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.sql import func

from api.src.db import Base


class PayrollPeriod(Base):
    __tablename__ = "payroll_periods"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    company_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    periodo_ym = Column(String(7), nullable=False)
    legacy_periodo_id = Column(Integer, nullable=True)
    nombre = Column(String(60), nullable=True)
    fecha_inicio = Column(Date, nullable=False)
    fecha_fin = Column(Date, nullable=False)
    estado = Column(String(20), nullable=False, default="abierto", server_default="abierto")
    sueldok_batch_id = Column(String(100), nullable=True)
    sueldok_sent_at = Column(DateTime(timezone=True), nullable=True)
    sueldok_response = Column(JSONB, nullable=True)
    journal_entry_id = Column(UUID(as_uuid=True), nullable=True)
    cerrado_por = Column(UUID(as_uuid=True), nullable=True)
    cerrado_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("company_id", "periodo_ym", name="uq_payroll_periods_company_ym"),
    )
