"""Product and category models"""

from sqlalchemy import Column, String, Boolean, DateTime, Numeric, Integer, Text, ForeignKey, text, SmallInteger
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship

from api.src.db import Base
from api.src.purchases.models import Supplier


class ProductCategory(Base):
    __tablename__ = "product_categories"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    company_id = Column(UUID(as_uuid=True), nullable=False)
    parent_id = Column(UUID(as_uuid=True), ForeignKey("product_categories.id"))
    nombre = Column(String(100), nullable=False)
    codigo = Column(String(20), unique=True)
    activo = Column(Boolean, default=True)
    medida_volumen = Column(SmallInteger, nullable=True, comment="Medida de las metas: 0 toneladas, 1 cajas, 2 cajas unitarias")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    children = relationship("ProductCategory", backref="parent", remote_side=[id])


class Product(Base):
    __tablename__ = "products"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    company_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    categoria_id = Column(UUID(as_uuid=True), ForeignKey("product_categories.id"))  # nombre real de la columna en la tabla (antes mapeada como category_id, que no existe)
    supplier_id = Column(UUID(as_uuid=True), ForeignKey("suppliers.id"), nullable=True, index=True)
    sku = Column(String(50), nullable=False)
    codigo_barra = Column(String(50), index=True)
    nombre = Column(String(200), nullable=False)
    descripcion = Column(Text)
    tipo = Column(String(20), nullable=False, default="producto")
    tipo_producto = Column(String(20), nullable=False, default="producto", server_default="producto", comment="Clasificación de negocio: producto (final para venta), materia_prima, insumo (uso interno), servicio (mano de obra)")
    unidad_medida = Column(String(10), default="UN")
    iva_tasa = Column(Numeric(5, 2), default=10)
    metodo_costeo = Column(String(10), default="promedio", server_default="promedio")
    tipo_venta = Column(String(20), default="unidad", server_default="unidad")
    tiene_lotes = Column(Boolean, default=False, server_default=text("false"))
    tiene_vencimiento = Column(Boolean, default=False, server_default=text("false"))
    tiene_serial = Column(Boolean, default=False, server_default=text("false"))
    stock_minimo = Column(Integer, default=0, server_default=text("0"))
    stock_maximo = Column(Integer)
    costo_promedio = Column(Numeric(15, 2), default=0, server_default=text("0"), comment="Costo promedio ponderado (en moneda local)")
    ultimo_costo = Column(Numeric(15, 2), default=0, server_default=text("0"), comment="Último costo de compra/importación (en moneda local)")
    cuenta_servicio = Column(String(30), comment="Servicios: cuenta contable del gasto (CODCTASERVICIO del legacy)")
    costo_landed = Column(Numeric(15, 2), default=0, server_default=text("0"), comment="Costo landed total por unidad (importados)")
    precio_venta = Column(Numeric(15, 2), default=0, server_default=text("0"), comment="Precio de venta al público")
    precio_regular = Column(Numeric(15, 2), nullable=True, comment="Precio regular/base antes de aplicar promoción")
    peso_kg = Column(Numeric(10, 3))
    plu_balanza = Column(Integer, nullable=True, comment="Numero de PLU (7 digitos) ya cargado en la balanza Balmak Edge (software SDL) para este producto")
    imagen_url = Column(String(500), nullable=True)
    caja_unitaria_factor = Column(Numeric(10, 6), default=1.0, server_default=text("1.0"), comment="Factor de conversion a Cajas Unitarias (UC = 5.678 L)")
    segmento_paresa = Column(String(100), nullable=True, index=True, comment="Segmento de negocio PARESA (ssd_core_ms, hidra_core_dasani, etc.)")
    unidades_por_caja = Column(Numeric(10, 2), nullable=True, comment="Unidades por caja del producto (CANT_CAJA del legacy)")
    cajas_por_pallet = Column(Integer, nullable=True, comment="Cajas por pallet (CANT_PALETTE del legacy)")
    cajas_por_piso = Column(Integer, comment="Cajas por piso del pallet (CANT_PISO del legacy)")
    peso_bruto_kg = Column(Numeric(10, 3), comment="Peso con envase; peso_kg es el neto, que usa la carga del camión")
    comision = Column(Numeric(6, 2), comment="COMISION de la ficha del legacy")
    codisap = Column(String(40), comment="Código del producto en el sistema del proveedor (archivos PARESA)")
    referencia_proveedor = Column(String(255), comment="Código o nombre con que lo pide el proveedor (REFUNILEVER)")
    presentacion = Column(String(100))
    envase_retornable = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    division_id = Column(UUID(as_uuid=True), nullable=True, index=True, comment="División comercial del producto")
    activo = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    categoria = relationship("ProductCategory")
    supplier = relationship("Supplier", foreign_keys=[supplier_id], lazy="select")

    @property
    def categoria_nombre(self) -> str | None:
        return self.categoria.nombre if self.categoria else None

    @property
    def supplier_nombre(self) -> str | None:
        return self.supplier.razon_social if self.supplier else None


# Alias expected by some modules (customer360, etc.)
Category = ProductCategory
