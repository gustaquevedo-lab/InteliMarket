"""Customer model"""

from sqlalchemy import Column, String, Boolean, DateTime, Numeric, SmallInteger, Text, text
from sqlalchemy.dialects.postgresql import UUID, ARRAY, JSONB
from sqlalchemy.sql import func

from api.src.db import Base


class Customer(Base):
    __tablename__ = "customers"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    company_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    tipo_persona = Column(String(20), nullable=False, default="juridica")
    tipo = Column(String(50), default="cliente")
    ruc = Column(String(20), index=True)
    extra_club_numero = Column(String(40), index=True)
    empresa_vinculada_nombre = Column(String(255))
    empresa_vinculada_ruc = Column(String(20))
    ci = Column(String(20))
    razon_social = Column(String(255), nullable=False)
    nombre_fantasia = Column(String(255))
    codigo_legacy = Column(String(20))  # número de cliente que usa el personal
    condicion_iva = Column(String(50))
    direccion = Column(Text)
    ciudad = Column(String(100))
    departamento = Column(String(100))
    telefono = Column(String(25))
    email = Column(String(255))
    contacto = Column(String(200))
    price_list_id = Column(UUID(as_uuid=True))
    precio_politica = Column(SmallInteger, nullable=False, default=0, server_default=text("0"))
    credito_preventa_habilitado = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    cobrador_id = Column(UUID(as_uuid=True))  # employees.user_id de quien le cobra; lo heredan sus documentos
    barrio = Column(String(60))
    zona = Column(String(60))
    canal_venta = Column(String(40))
    categoria_cliente = Column(String(10))  # prioridad comercial (CATEGPRIO del legacy)
    cod_ramo = Column(String(20))
    ramo_nombre = Column(String(120))
    cod_subramo = Column(String(20))
    subramo_nombre = Column(String(120))
    contribuyente = Column(String(120))  # nombre que figura en el RUC, si no es la razón social
    telefono2 = Column(String(25))
    observacion = Column(Text)
    credito_limite = Column(Numeric(15, 0), default=0)
    limite_credito = Column(Numeric(15, 0), default=0)
    credito_usado = Column(Numeric(15, 0), default=0, server_default=text("0"))
    pago_default = Column(String(20))
    es_agente_retencion = Column(Boolean, default=False, server_default=text("false"))
    regimen_retencion = Column(String(30), default="general", server_default=text("'general'"))
    porcentaje_retencion_iva = Column(Numeric(5, 2), default=30.00, server_default=text("30.00"))
    idioma = Column(String(10), default="es", server_default=text("'es'"))
    whatsapp_valido = Column(Boolean, default=True, server_default=text("true"))
    arquetipo = Column(String(100))
    tags = Column(ARRAY(String), default=list, server_default=text("'{}'::text[]"))
    ia_analisis = Column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    lat = Column(Numeric(10, 8), nullable=True)
    lng = Column(Numeric(11, 8), nullable=True)
    # Ubicación del local: la que se usa en rutas y reparto (la app y la ficha la escriben; lat/lng es la del legacy)
    latitud = Column(Numeric(10, 7))
    longitud = Column(Numeric(10, 7))
    geocoded_at = Column(DateTime(timezone=True), nullable=True)
    activo = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


# Alias expected by some modules (comerciales, credit_scoring, customer360, etc.)
Partner = Customer
