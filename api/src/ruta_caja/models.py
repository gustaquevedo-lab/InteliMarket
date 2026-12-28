from __future__ import annotations

from sqlalchemy import Boolean, Column, String, Date, DateTime, Integer, Numeric, Text, Index, ForeignKey
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func

from api.src.db import Base


class RouteSession(Base):
    __tablename__ = "route_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    company_id = Column(UUID(as_uuid=True), nullable=False)
    cobrador_id = Column(UUID(as_uuid=True), nullable=False)
    route_id = Column(UUID(as_uuid=True), nullable=True)
    fecha = Column(Date, nullable=False)
    estado = Column(String(20), nullable=False, default="abierta")
    fondo_inicial = Column(Numeric(18, 0), nullable=False, default=0)
    fondo_sobrante = Column(Numeric(18, 0), nullable=True)
    opened_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    closed_at = Column(DateTime(timezone=True), nullable=True)
    created_by = Column(UUID(as_uuid=True), nullable=False)
    # una sesion por caja/salida (no por cobrador+dia): caja del sistema viejo, viaje y quien la cerro
    legacy_caja_id = Column(Integer, nullable=True)
    trip_id = Column(UUID(as_uuid=True), nullable=True)
    monto_a_rendir = Column(Numeric(15, 0), nullable=False, default=0, server_default="0")
    observaciones = Column(Text, nullable=True)
    requiere_autorizacion = Column(Boolean, nullable=False, default=False, server_default="false")
    cierre_virtual_at = Column(DateTime(timezone=True), nullable=True)
    closed_by = Column(UUID(as_uuid=True), nullable=True)
    sucursal = Column(String(20), nullable=False, default="1", server_default="1")

    __table_args__ = (
        Index("ix_route_sessions_company_fecha", "company_id", "fecha"),
        Index("ix_route_sessions_cobrador_fecha", "company_id", "cobrador_id", "fecha"),
    )


class RouteLiquidation(Base):
    __tablename__ = "route_liquidations"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    route_session_id = Column(UUID(as_uuid=True), nullable=False)
    efectivo_declarado = Column(Numeric(18, 0), nullable=False, default=0)
    cheques_declarado = Column(Numeric(18, 0), nullable=False, default=0)
    pagares_declarado = Column(Numeric(18, 0), nullable=False, default=0)
    nc_aplicadas = Column(Numeric(18, 0), nullable=False, default=0)
    descuentos_autorizados = Column(Numeric(18, 0), nullable=False, default=0)
    efectivo_esperado = Column(Numeric(18, 0), nullable=False, default=0)
    total_cobrado_ar = Column(Numeric(18, 0), nullable=False, default=0)
    estado = Column(String(20), nullable=False, default="pendiente")
    supervisor_id = Column(UUID(as_uuid=True), nullable=True)
    diferencia_aprobada_por = Column(UUID(as_uuid=True), nullable=True)
    diferencia_aprobada_motivo = Column(Text, nullable=True)
    employee_account_entry_id = Column(UUID(as_uuid=True), nullable=True)
    observaciones = Column(Text, nullable=True)
    fecha_autorizacion = Column(DateTime(timezone=True), nullable=True)
    bank_deposit_id = Column(UUID(as_uuid=True), nullable=True)
    global_closing_id = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class RouteLiquidationItem(Base):
    __tablename__ = "route_liquidation_items"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    liquidation_id = Column(UUID(as_uuid=True), nullable=False)
    # cheque, pagare, cobro, otro_ingreso, deposito, gasto, devolucion, credito
    tipo = Column(String(30), nullable=False)
    account_code = Column(String(30), nullable=True)
    account_name = Column(String(150), nullable=True)
    concepto = Column(String(255), nullable=True)
    numero = Column(String(50), nullable=False)
    banco = Column(String(100), nullable=True)
    monto = Column(Numeric(18, 0), nullable=False)
    customer_id = Column(UUID(as_uuid=True), nullable=True)
    vencimiento = Column(Date, nullable=True)
    check_id = Column(UUID(as_uuid=True), nullable=True)  # cheque o pagaré que se cobra en esta línea
    supplier_invoice_id = Column(UUID(as_uuid=True), nullable=True)  # factura de proveedor que se paga en esta línea
    employee_codigo = Column(String(20), nullable=True)  # funcionario que recibe el anticipo; vencimiento = desde cuándo se le descuenta
    cuotas = Column(Integer, nullable=True)


class RouteSessionAuthorization(Base):
    """Autorización previa de gastos/anticipos/descuentos antes del cierre de caja (04-09, 02-16)."""
    __tablename__ = "route_session_authorizations"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    company_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    route_session_id = Column(UUID(as_uuid=True), ForeignKey("route_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    snapshot_hash = Column(String(64), nullable=False)
    snapshot_montos = Column(JSONB, nullable=False)
    estado = Column(String(20), nullable=False, default="pendiente")  # pendiente | autorizada | invalidada
    solicitado_por = Column(UUID(as_uuid=True), nullable=False)
    autorizado_por = Column(UUID(as_uuid=True), nullable=True)
    autorizado_at = Column(DateTime(timezone=True), nullable=True)
    observaciones = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class EmployeeAccountMovement(Base):
    """Cuenta corriente del personal (04-12, 3.1, 3.2): faltantes, sobrantes, anticipos, consumos, cuotas."""
    __tablename__ = "employee_account_movements"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    company_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    employee_user_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    cedula = Column(String(30), nullable=True)
    tipo = Column(String(30), nullable=False)  # faltante | sobrante | anticipo | consumo | cuota | tercero | descuento_sueldo
    signo = Column(String(10), nullable=False)  # debito | credito
    monto = Column(Numeric(15, 0), nullable=False)
    route_session_id = Column(UUID(as_uuid=True), nullable=True)
    liquidation_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    concepto = Column(Text, nullable=True)
    referencia = Column(String(100), nullable=True)
    tercero_nombre = Column(String(150), nullable=True)
    sueldok_synced = Column(Boolean, nullable=False, default=False, server_default="false")
    created_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class BankDeposit(Base):
    __tablename__ = "bank_deposits"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    company_id = Column(UUID(as_uuid=True), nullable=False)
    fecha = Column(Date, nullable=False)
    bank_account_id = Column(UUID(as_uuid=True), nullable=True)
    bank_name = Column(String(150), nullable=False)
    account_number = Column(String(50), nullable=False)
    monto_efectivo = Column(Numeric(18, 0), nullable=False, default=0)
    monto_menudo = Column(Numeric(18, 0), nullable=False, default=0, server_default="0")
    monto_cheques = Column(Numeric(18, 0), nullable=False, default=0)
    referencia = Column(String(100), nullable=True)
    route_liquidation_ids = Column(JSONB, nullable=False, server_default="[]")
    cash_session_ids = Column(JSONB, nullable=False, server_default="[]")
    check_ids = Column(JSONB, nullable=False, server_default="[]")
    global_closing_id = Column(UUID(as_uuid=True), nullable=True)
    journal_entry_id = Column(UUID(as_uuid=True), nullable=True)
    observaciones = Column(Text, nullable=True)
    sucursal = Column(String(20), nullable=False, default="1", server_default="1")
    anulado_at = Column(DateTime(timezone=True), nullable=True)
    anulado_motivo = Column(Text, nullable=True)
    created_by = Column(UUID(as_uuid=True), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        Index("ix_bank_deposits_company_fecha", "company_id", "fecha"),
    )


class TreasuryGlobalClosing(Base):
    """Cierre global de tesorería por sucursal y grupo correlativo (04-15, 04-17, 05-22)."""
    __tablename__ = "treasury_global_closings"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    company_id = Column(UUID(as_uuid=True), nullable=False)
    grupo_numero = Column(Integer, nullable=False)
    sucursal = Column(String(20), nullable=False, default="1", server_default="1")
    fecha = Column(Date, nullable=False)
    total_efectivo = Column(Numeric(18, 0), nullable=False, default=0)
    total_cheques = Column(Numeric(18, 0), nullable=False, default=0)
    total_depositado = Column(Numeric(18, 0), nullable=False, default=0)
    route_liquidation_ids = Column(JSONB, nullable=False, server_default="[]")
    bank_deposit_ids = Column(JSONB, nullable=False, server_default="[]")
    journal_entry_id = Column(UUID(as_uuid=True), nullable=True)
    estado = Column(String(20), nullable=False, default="cerrado")
    cerrado_por = Column(UUID(as_uuid=True), nullable=False)
    revertido_por = Column(UUID(as_uuid=True), nullable=True)
    revertido_motivo = Column(Text, nullable=True)
    revertido_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
