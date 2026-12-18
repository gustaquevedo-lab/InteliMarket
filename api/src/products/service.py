"""Product and category service with rich 360 view, stats and full data integration"""

import logging
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID

from sqlalchemy import select, func, text, and_, or_, delete, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from fastapi import HTTPException, status

from api.src.products.models import (
    Product,
    ProductCategory,
    Representative,
    SupplierRepresentative,
    ProductSection,
    ProductBrand,
)
from api.src.products.schemas import (
    ProductCreate,
    ProductUpdate,
    CategoryCreate,
    CategoryUpdate,
    RepresentativeCreate,
    RepresentativeUpdate,
    ProductSectionCreate,
    ProductSectionUpdate,
    ProductBrandCreate,
    ProductBrandUpdate,
)
from api.src.inventory.models import Stock, Warehouse, InventoryMovement
from api.src.purchases.models import PurchaseOrder, PurchaseOrderItem, Supplier, SupplierPriceHistory
from api.src.promotions.models import Promotion
from api.src.sales.models import Sale, SaleItem
from api.src.customers.models import Customer
from api.src.pack_barcodes.models import ProductPackBarcode

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════
#  CATEGORIAS
# ═══════════════════════════════════════════════════════════════

async def create_category(db: AsyncSession, data: CategoryCreate) -> ProductCategory:
    cat = ProductCategory(
        company_id=data.company_id,
        parent_id=data.parent_id,
        section_id=data.section_id,
        nombre=data.nombre.strip(),
        codigo=data.codigo,
        activo=True,
    )
    db.add(cat)
    await db.flush()
    await db.refresh(cat)
    return cat


async def update_category(
    db: AsyncSession,
    category_id: UUID | str,
    company_id: UUID | str,
    data: CategoryUpdate,
) -> ProductCategory:
    cid = _ensure_uuid(category_id)
    comp_id = _ensure_uuid(company_id)
    res = await db.execute(
        select(ProductCategory).where(
            ProductCategory.id == cid,
            ProductCategory.company_id == comp_id,
        )
    )
    cat = res.scalar_one_or_none()
    if not cat:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Categoría no encontrada",
        )
    if data.nombre is not None:
        cat.nombre = data.nombre.strip()
    if "codigo" in data.model_fields_set:
        cat.codigo = data.codigo
    if "parent_id" in data.model_fields_set:
        cat.parent_id = data.parent_id
    if "section_id" in data.model_fields_set:
        cat.section_id = data.section_id
    if data.activo is not None:
        cat.activo = data.activo
    await db.flush()
    await db.refresh(cat)
    return cat


async def list_categories(db: AsyncSession, company_id: str) -> list[ProductCategory]:
    try:
        c_uuid = UUID(company_id)
    except ValueError:
        c_uuid = UUID("00000000-0000-0000-0000-000000000010")

    result = await db.execute(
        select(ProductCategory)
        .where(ProductCategory.company_id == c_uuid)
        .order_by(ProductCategory.nombre.asc())
    )
    return result.scalars().all()


async def get_category(db: AsyncSession, category_id: str) -> ProductCategory | None:
    try:
        cat_uuid = UUID(category_id)
    except ValueError:
        return None
    result = await db.execute(select(ProductCategory).where(ProductCategory.id == cat_uuid))
    return result.scalar_one_or_none()


def _ensure_uuid(val: UUID | str) -> UUID:
    return val if isinstance(val, UUID) else UUID(str(val))


def _ensure_opt_uuid(val: Optional[UUID | str]) -> Optional[UUID]:
    if val is None:
        return None
    return val if isinstance(val, UUID) else UUID(str(val))


async def count_category_products(db: AsyncSession, category_id: UUID | str, company_id: Optional[UUID | str] = None) -> int:
    cid = _ensure_uuid(category_id)
    stmt = select(func.count(Product.id)).where(Product.categoria_id == cid)
    if company_id is not None:
        stmt = stmt.where(Product.company_id == _ensure_uuid(company_id))
    res = await db.execute(stmt)
    return res.scalar() or 0


async def safe_delete_category(
    db: AsyncSession,
    category_id: UUID | str,
    company_id: UUID | str,
    reassign_to_id: Optional[UUID | str] = None,
) -> dict:
    cat_id = _ensure_uuid(category_id)
    comp_id = _ensure_uuid(company_id)
    target_id = _ensure_opt_uuid(reassign_to_id)

    # 1. Fetch category, ensure exists and matches company_id
    res = await db.execute(
        select(ProductCategory).where(
            ProductCategory.id == cat_id,
            ProductCategory.company_id == comp_id,
        )
    )
    cat = res.scalar_one_or_none()
    if not cat:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category not found",
        )

    # 2. Count products currently assigned
    prod_count = await count_category_products(db, cat_id, company_id=comp_id)

    # 3. If count == 0
    if prod_count == 0:
        if target_id is not None:
            if target_id == cat_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot reassign to the same category",
                )
            target_res = await db.execute(
                select(ProductCategory).where(
                    ProductCategory.id == target_id,
                    ProductCategory.company_id == comp_id,
                )
            )
            target = target_res.scalar_one_or_none()
            if not target:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Target category for reassignment not found",
                )
            await db.execute(
                update(ProductCategory)
                .where(ProductCategory.parent_id == cat_id, ProductCategory.id != target_id)
                .values(parent_id=target_id)
            )
            if target.parent_id == cat_id:
                target.parent_id = cat.parent_id
        else:
            await db.execute(
                update(ProductCategory)
                .where(ProductCategory.parent_id == cat_id)
                .values(parent_id=None)
            )

        await db.delete(cat)
        await db.flush()
        return {"deleted_id": str(cat_id), "reassigned_products": 0}

    # 4. If count > 0 and not reassign_to_id
    if not target_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": f"Category has {prod_count} products assigned. Reassignment required.",
                "product_count": prod_count,
            },
        )

    # 5. If count > 0 and reassign_to_id
    if target_id == cat_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot reassign to the same category",
        )

    target_res = await db.execute(
        select(ProductCategory).where(
            ProductCategory.id == target_id,
            ProductCategory.company_id == comp_id,
        )
    )
    target = target_res.scalar_one_or_none()
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Target category for reassignment not found",
        )

    # Execute atomically:
    # - UPDATE products SET categoria_id = reassign_to_id WHERE categoria_id = category_id AND company_id = comp_id
    await db.execute(
        update(Product)
        .where(Product.categoria_id == cat_id, Product.company_id == comp_id)
        .values(categoria_id=target_id, updated_at=func.now())
    )
    # - If any child categories (parent_id == category_id), promote them to cat.parent_id
    await db.execute(
        update(ProductCategory)
        .where(ProductCategory.parent_id == cat_id)
        .values(parent_id=cat.parent_id)
    )
    if target.parent_id == cat_id:
        target.parent_id = cat.parent_id

    # - Delete category
    await db.delete(cat)
    await db.flush()

    return {
        "deleted_id": str(cat_id),
        "reassigned_to_id": str(target_id),
        "reassigned_products": prod_count,
    }


delete_category_safe = safe_delete_category


# ═══════════════════════════════════════════════════════════════
#  REPRESENTANTES (MATRICES / FABRICANTES OFICIALES)
# ═══════════════════════════════════════════════════════════════

async def get_representatives(
    db: AsyncSession,
    company_id: UUID | str,
    supplier_id: Optional[UUID | str] = None,
) -> list[Representative]:
    cid = _ensure_uuid(company_id)
    sid = _ensure_opt_uuid(supplier_id)
    query = (
        select(Representative)
        .options(selectinload(Representative.suppliers))
        .where(Representative.company_id == cid)
    )
    if sid:
        query = query.join(
            SupplierRepresentative,
            SupplierRepresentative.representative_id == Representative.id,
        ).where(SupplierRepresentative.supplier_id == sid)
    query = query.order_by(Representative.nombre.asc())
    result = await db.execute(query)
    return list(result.scalars().all())


async def create_representative(
    db: AsyncSession,
    company_id: UUID | str,
    data: RepresentativeCreate,
) -> Representative:
    cid = data.company_id or _ensure_uuid(company_id)
    rep = Representative(
        company_id=cid,
        nombre=data.nombre.strip(),
        contacto=data.contacto,
        telefono=data.telefono,
        activo=data.activo if data.activo is not None else True,
    )
    db.add(rep)
    await db.flush()

    if data.supplier_ids:
        for s_id in dict.fromkeys(data.supplier_ids):
            db.add(SupplierRepresentative(supplier_id=_ensure_uuid(s_id), representative_id=rep.id))
        await db.flush()

    res = await db.execute(
        select(Representative)
        .options(selectinload(Representative.suppliers))
        .where(Representative.id == rep.id)
    )
    return res.scalar_one()


async def update_representative(
    db: AsyncSession,
    rep_id: UUID | str,
    company_id: UUID | str,
    data: RepresentativeUpdate,
) -> Representative:
    rid = _ensure_uuid(rep_id)
    cid = _ensure_uuid(company_id)
    result = await db.execute(
        select(Representative)
        .options(selectinload(Representative.suppliers))
        .where(Representative.id == rid, Representative.company_id == cid)
    )
    rep = result.scalar_one_or_none()
    if not rep:
        raise HTTPException(status_code=404, detail="Representante no encontrado")

    if data.nombre is not None:
        rep.nombre = data.nombre.strip()
    if data.contacto is not None:
        rep.contacto = data.contacto
    if data.telefono is not None:
        rep.telefono = data.telefono
    if data.activo is not None:
        rep.activo = data.activo

    if data.supplier_ids is not None:
        await db.execute(
            delete(SupplierRepresentative).where(SupplierRepresentative.representative_id == rid)
        )
        for s_id in dict.fromkeys(data.supplier_ids):
            db.add(SupplierRepresentative(supplier_id=_ensure_uuid(s_id), representative_id=rid))

    await db.flush()
    res = await db.execute(
        select(Representative)
        .options(selectinload(Representative.suppliers))
        .where(Representative.id == rid)
    )
    return res.scalar_one()


async def delete_representative(
    db: AsyncSession,
    rep_id: UUID | str,
    company_id: UUID | str,
) -> bool:
    rid = _ensure_uuid(rep_id)
    cid = _ensure_uuid(company_id)
    result = await db.execute(
        select(Representative).where(Representative.id == rid, Representative.company_id == cid)
    )
    rep = result.scalar_one_or_none()
    if not rep:
        raise HTTPException(status_code=404, detail="Representante no encontrado")
    await db.delete(rep)
    await db.flush()
    return True


# ═══════════════════════════════════════════════════════════════
#  ASOCIACIONES PROVEEDOR - REPRESENTANTE
# ═══════════════════════════════════════════════════════════════

async def assign_supplier_representatives(
    db: AsyncSession,
    supplier_id: UUID | str,
    representative_ids: list[UUID | str],
) -> list[Representative]:
    sid = _ensure_uuid(supplier_id)
    await db.execute(
        delete(SupplierRepresentative).where(SupplierRepresentative.supplier_id == sid)
    )
    for rep_id in dict.fromkeys(representative_ids):
        db.add(SupplierRepresentative(supplier_id=sid, representative_id=_ensure_uuid(rep_id)))
    await db.flush()
    return await get_supplier_representatives(db, sid)


async def get_supplier_representatives(
    db: AsyncSession,
    supplier_id: UUID | str,
) -> list[Representative]:
    sid = _ensure_uuid(supplier_id)
    query = (
        select(Representative)
        .join(SupplierRepresentative, SupplierRepresentative.representative_id == Representative.id)
        .options(selectinload(Representative.suppliers))
        .where(SupplierRepresentative.supplier_id == sid)
        .order_by(Representative.nombre.asc())
    )
    result = await db.execute(query)
    return list(result.scalars().all())


async def remove_supplier_representative(
    db: AsyncSession,
    supplier_id: UUID | str,
    representative_id: UUID | str,
) -> bool:
    sid = _ensure_uuid(supplier_id)
    rid = _ensure_uuid(representative_id)
    await db.execute(
        delete(SupplierRepresentative).where(
            SupplierRepresentative.supplier_id == sid,
            SupplierRepresentative.representative_id == rid,
        )
    )
    await db.flush()
    return True


# ═══════════════════════════════════════════════════════════════
#  SECCIONES DE PRODUCTO (TAXONOMÍA COMERCIAL)
# ═══════════════════════════════════════════════════════════════

async def get_sections(
    db: AsyncSession,
    company_id: UUID | str,
) -> list[ProductSection]:
    cid = _ensure_uuid(company_id)
    result = await db.execute(
        select(ProductSection)
        .where(ProductSection.company_id == cid)
        .order_by(ProductSection.orden.asc(), ProductSection.nombre.asc())
    )
    return list(result.scalars().all())


async def create_section(
    db: AsyncSession,
    company_id: UUID | str,
    data: ProductSectionCreate,
) -> ProductSection:
    cid = data.company_id or _ensure_uuid(company_id)
    sec = ProductSection(
        company_id=cid,
        nombre=data.nombre.strip(),
        orden=data.orden,
        activo=data.activo if data.activo is not None else True,
    )
    db.add(sec)
    await db.flush()
    await db.refresh(sec)
    return sec


async def update_section(
    db: AsyncSession,
    section_id: UUID | str,
    company_id: UUID | str,
    data: ProductSectionUpdate,
) -> ProductSection:
    sid = _ensure_uuid(section_id)
    cid = _ensure_uuid(company_id)
    result = await db.execute(
        select(ProductSection).where(
            ProductSection.id == sid,
            ProductSection.company_id == cid,
        )
    )
    sec = result.scalar_one_or_none()
    if not sec:
        raise HTTPException(status_code=404, detail="Sección de producto no encontrada")
    if data.nombre is not None:
        sec.nombre = data.nombre.strip()
    if data.orden is not None:
        sec.orden = data.orden
    if data.activo is not None:
        sec.activo = data.activo
    await db.flush()
    await db.refresh(sec)
    return sec


async def delete_section(
    db: AsyncSession,
    section_id: UUID | str,
    company_id: UUID | str,
) -> bool:
    sid = _ensure_uuid(section_id)
    cid = _ensure_uuid(company_id)
    result = await db.execute(
        select(ProductSection).where(
            ProductSection.id == sid,
            ProductSection.company_id == cid,
        )
    )
    sec = result.scalar_one_or_none()
    if not sec:
        raise HTTPException(status_code=404, detail="Sección de producto no encontrada")
    await db.delete(sec)
    await db.flush()
    return True


# ═══════════════════════════════════════════════════════════════
#  MARCAS DE PRODUCTO
# ═══════════════════════════════════════════════════════════════

async def get_brands(
    db: AsyncSession,
    company_id: UUID | str,
    representative_id: Optional[UUID | str] = None,
) -> list[ProductBrand]:
    cid = _ensure_uuid(company_id)
    rid = _ensure_opt_uuid(representative_id)
    query = (
        select(ProductBrand)
        .options(
            selectinload(ProductBrand.representative).selectinload(Representative.suppliers)
        )
        .where(ProductBrand.company_id == cid)
    )
    if rid:
        query = query.where(ProductBrand.representative_id == rid)
    query = query.order_by(ProductBrand.nombre.asc())
    result = await db.execute(query)
    return list(result.scalars().all())


async def create_brand(
    db: AsyncSession,
    company_id: UUID | str,
    data: ProductBrandCreate,
) -> ProductBrand:
    cid = data.company_id or _ensure_uuid(company_id)
    brand = ProductBrand(
        company_id=cid,
        nombre=data.nombre.strip(),
        representative_id=data.representative_id,
        activo=data.activo if data.activo is not None else True,
    )
    db.add(brand)
    await db.flush()
    res = await db.execute(
        select(ProductBrand)
        .options(
            selectinload(ProductBrand.representative).selectinload(Representative.suppliers)
        )
        .where(ProductBrand.id == brand.id)
    )
    return res.scalar_one()


async def update_brand(
    db: AsyncSession,
    brand_id: UUID | str,
    company_id: UUID | str,
    data: ProductBrandUpdate,
) -> ProductBrand:
    bid = _ensure_uuid(brand_id)
    cid = _ensure_uuid(company_id)
    result = await db.execute(
        select(ProductBrand)
        .options(
            selectinload(ProductBrand.representative).selectinload(Representative.suppliers)
        )
        .where(
            ProductBrand.id == bid,
            ProductBrand.company_id == cid,
        )
    )
    brand = result.scalar_one_or_none()
    if not brand:
        raise HTTPException(status_code=404, detail="Marca no encontrada")
    if data.nombre is not None:
        brand.nombre = data.nombre.strip()
    if "representative_id" in data.model_fields_set:
        brand.representative_id = data.representative_id
    if data.activo is not None:
        brand.activo = data.activo
    await db.flush()
    res = await db.execute(
        select(ProductBrand)
        .options(
            selectinload(ProductBrand.representative).selectinload(Representative.suppliers)
        )
        .where(ProductBrand.id == brand.id)
    )
    return res.scalar_one()


async def delete_brand(
    db: AsyncSession,
    brand_id: UUID | str,
    company_id: UUID | str,
) -> bool:
    bid = _ensure_uuid(brand_id)
    cid = _ensure_uuid(company_id)
    result = await db.execute(
        select(ProductBrand).where(
            ProductBrand.id == bid,
            ProductBrand.company_id == cid,
        )
    )
    brand = result.scalar_one_or_none()
    if not brand:
        raise HTTPException(status_code=404, detail="Marca no encontrada")
    await db.delete(brand)
    await db.flush()
    return True


# Backward-compatibility aliases
list_representatives = get_representatives
list_supplier_representatives = get_supplier_representatives
set_supplier_representatives = assign_supplier_representatives
list_product_sections = get_sections
create_product_section = create_section
list_product_brands = get_brands
create_product_brand = create_brand


# ═══════════════════════════════════════════════════════════════
#  PRODUCTOS
# ═══════════════════════════════════════════════════════════════

async def get_next_sku(db: AsyncSession, company_id: str) -> str:
    """Calcula el próximo SKU numérico correlativo asegurando la secuencia de Ñemuha (mínimo 126595)."""
    result = await db.execute(
        text("""
            SELECT COALESCE(MAX(CAST(sku AS BIGINT)), 126594)
            FROM products
            WHERE company_id = :company_id AND sku ~ '^[0-9]+$'
        """),
        {"company_id": company_id}
    )
    max_val = result.scalar() or 126594
    if max_val < 126594:
        max_val = 126594
    return str(max_val + 1)


async def create_product(db: AsyncSession, data: ProductCreate) -> Product:
    dump = data.model_dump()
    dump.pop("section_id", None)
    if not dump.get("sku") or str(dump.get("sku")).strip().upper() in ("", "AUTO"):
        dump["sku"] = await get_next_sku(db, str(data.company_id))

    for f in ("precio_venta", "costo_promedio", "ultimo_costo"):
        if dump.get(f) is not None:
            dump[f] = round(Decimal(str(dump[f])))

    product = Product(**dump)
    db.add(product)
    await db.flush()

    # Inicializar fila de stock en 0 en depósito principal para habilitar seguimiento de inventario desde el minuto 0
    wh_res = await db.execute(
        select(Warehouse.id).where(Warehouse.company_id == product.company_id, Warehouse.tipo == "principal").limit(1)
    )
    wh_id = wh_res.scalar_one_or_none()
    if not wh_id:
        wh_any = await db.execute(
            select(Warehouse.id).where(Warehouse.company_id == product.company_id, Warehouse.activo == True).limit(1)
        )
        wh_id = wh_any.scalar_one_or_none()
    if wh_id:
        db.add(Stock(
            warehouse_id=wh_id,
            product_id=product.id,
            cantidad=Decimal("0"),
            costo_unitario=product.costo_promedio or Decimal("0"),
        ))
        await db.flush()

    res = await db.execute(
        select(Product)
        .options(
            selectinload(Product.categoria),
            selectinload(Product.supplier),
            selectinload(Product.representative),
            selectinload(Product.brand),
        )
        .where(Product.id == product.id)
    )
    return res.scalar_one()


async def get_product(db: AsyncSession, product_id: str) -> Product | None:
    try:
        p_uuid = UUID(product_id)
    except ValueError:
        return None
    result = await db.execute(
        select(Product)
        .options(
            selectinload(Product.categoria),
            selectinload(Product.supplier),
            selectinload(Product.representative),
            selectinload(Product.brand),
        )
        .where(Product.id == p_uuid)
    )
    return result.scalar_one_or_none()


async def update_product(db: AsyncSession, product_id: str, data: ProductUpdate) -> Product | None:
    try:
        p_uuid = UUID(product_id)
    except ValueError:
        return None

    result = await db.execute(
        select(Product)
        .options(
            selectinload(Product.categoria),
            selectinload(Product.supplier),
            selectinload(Product.representative),
            selectinload(Product.brand),
        )
        .where(Product.id == p_uuid)
    )
    product = result.scalar_one_or_none()
    if not product:
        return None

    update_dict = data.model_dump(exclude_unset=True)
    update_dict.pop("section_id", None)

    # Validar que si el SKU cambia, no choque con otro de la misma empresa
    new_sku = update_dict.get("sku")
    if new_sku and str(new_sku).strip() and str(new_sku).strip() != product.sku:
        clean_sku = str(new_sku).strip()
        existing = await get_product_by_sku(db, str(product.company_id), clean_sku)
        if existing and existing.id != product.id:
            raise HTTPException(status_code=400, detail="Ya existe otro producto con ese SKU")
        update_dict["sku"] = clean_sku

    # Normalizar y validar código de barras si viene en el payload
    if "codigo_barra" in update_dict:
        cb = update_dict["codigo_barra"]
        clean_cb = cb.strip() if isinstance(cb, str) and cb.strip() else None
        update_dict["codigo_barra"] = clean_cb
        if clean_cb and clean_cb != product.codigo_barra:
            existing_cb = await get_product_by_barcode(db, str(product.company_id), clean_cb)
            if existing_cb and existing_cb.id != product.id:
                if existing_cb.activo:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Ya existe otro producto con el código de barras '{clean_cb}': SKU {existing_cb.sku} - \"{existing_cb.nombre}\" (Activo). No está permitido duplicar códigos de barra."
                    )
                else:
                    logger.info(
                        "Liberando código '%s' del producto inactivo '%s' (SKU %s) para actualizar producto activo '%s' (SKU %s).",
                        clean_cb, existing_cb.nombre, existing_cb.sku, product.nombre, product.sku
                    )
                    await db.execute(
                        update(Product)
                        .where(Product.id == existing_cb.id)
                        .values(codigo_barra=None, updated_at=func.now())
                    )

    for f in ("precio_venta", "costo_promedio", "ultimo_costo"):
        if f in update_dict and update_dict[f] is not None:
            update_dict[f] = round(Decimal(str(update_dict[f])))

    for field, value in update_dict.items():
        if hasattr(product, field):
            setattr(product, field, value)

    product.updated_at = func.now()
    await db.flush()
    res = await db.execute(
        select(Product)
        .options(
            selectinload(Product.categoria),
            selectinload(Product.supplier),
            selectinload(Product.representative),
            selectinload(Product.brand),
        )
        .where(Product.id == product.id)
    )
    return res.scalar_one()


async def delete_product(db: AsyncSession, product_id: str) -> bool:
    try:
        p_uuid = UUID(product_id)
    except ValueError:
        return False

    result = await db.execute(select(Product).where(Product.id == p_uuid))
    product = result.scalar_one_or_none()
    if not product:
        return False

    product.activo = False
    product.updated_at = func.now()
    await db.flush()
    return True


async def get_product_by_sku(db: AsyncSession, company_id: str, sku: str) -> Product | None:
    try:
        c_uuid = UUID(company_id)
    except ValueError:
        return None
    result = await db.execute(
        select(Product).where(Product.company_id == c_uuid, Product.sku == sku).order_by(Product.activo.desc())
    )
    return result.scalars().first()


async def get_product_by_barcode(db: AsyncSession, company_id: str, barcode: str) -> Product | None:
    try:
        c_uuid = UUID(company_id)
    except ValueError:
        return None

    clean_bc = barcode.strip() if barcode else ""
    if not clean_bc:
        return None

    # 1. Búsqueda directa por código de barras principal
    result = await db.execute(
        select(Product)
        .options(selectinload(Product.categoria))
        .where(Product.company_id == c_uuid, Product.codigo_barra == clean_bc)
        .order_by(Product.activo.desc())
    )
    prod = result.scalars().first()
    if prod:
        return prod

    # 2. Búsqueda por código alternativo EAN / Pack registrado
    pack_res = await db.execute(
        select(ProductPackBarcode).where(
            ProductPackBarcode.company_id == c_uuid,
            ProductPackBarcode.codigo_barra == clean_bc,
            ProductPackBarcode.activo == True
        )
    )
    pack = pack_res.scalars().first()
    if pack:
        prod_res = await db.execute(
            select(Product).options(selectinload(Product.categoria)).where(Product.id == pack.product_id)
        )
        matched = prod_res.scalar_one_or_none()
        if matched:
            return matched

    # 3. Tolerancia EAN-13 <-> UPC-A (variantes con y sin cero inicial)
    norm_bc = clean_bc.lstrip("0")
    if norm_bc:
        var_res = await db.execute(
            select(Product)
            .options(selectinload(Product.categoria))
            .where(
                Product.company_id == c_uuid,
                or_(
                    Product.codigo_barra == norm_bc,
                    Product.codigo_barra == "0" + norm_bc,
                )
            )
            .order_by(Product.activo.desc())
        )
        alt_prod = var_res.scalars().first()
        if alt_prod:
            return alt_prod

    # 4. Resolución de etiquetas de balanza pesable (EAN-13 balanza con prefijo 2/20)
    from api.src.products.scale_parser import parse_scale_barcode
    scale_match = parse_scale_barcode(clean_bc)
    if scale_match:
        scale_conds = []
        if scale_match.base_barcode:
            scale_conds.append(Product.codigo_barra == scale_match.base_barcode)
        if scale_match.plu is not None:
            scale_conds.append(Product.plu_balanza == scale_match.plu)
            scale_conds.append(Product.codigo_barra == f"2000{scale_match.plu:03d}")

        if scale_conds:
            scale_res = await db.execute(
                select(Product)
                .options(selectinload(Product.categoria))
                .where(
                    Product.company_id == c_uuid,
                    or_(*scale_conds),
                )
                .order_by(Product.activo.desc())
            )
            scale_prod = scale_res.scalars().first()
            if scale_prod:
                return scale_prod

    return None


async def _enrich_products_details(db: AsyncSession, c_uuid: UUID, products: list[Product]) -> list[Product]:
    """Enriquece en lote los productos con stock real en depósitos, último proveedor, escalas mayoristas y precio promedio real de venta."""
    if not products:
        return products

    p_ids = [p.id for p in products]

    # 1. Asociar Stock Físico Real y Disponible en lote
    stock_map_res = await db.execute(
        text("""
            SELECT product_id,
                   coalesce(sum(cantidad), 0) as stock_total,
                   coalesce(sum(cantidad - coalesce(cantidad_reservada, 0)), 0) as stock_disponible
            FROM stock
            WHERE product_id = ANY(:p_ids)
            GROUP BY product_id
        """),
        {"p_ids": p_ids}
    )
    stock_map = {
        r.product_id: (
            Decimal(str(r.stock_total or 0)),
            Decimal(str(r.stock_disponible or 0)),
        )
        for r in stock_map_res
    }
    for p in products:
        st, sd = stock_map.get(p.id, (Decimal("0"), Decimal("0")))
        p.__dict__["stock_actual"] = st
        p.__dict__["stock_disponible"] = sd

    # 2. Asociar Proveedor (Último proveedor de compra registrado con fallback a products.supplier_id)
    last_sup_rows = await db.execute(
        text("""
            SELECT DISTINCT ON (ap.product_id)
                ap.product_id,
                ap.supplier_id,
                s.razon_social as supplier_nombre,
                ap.fecha as last_purchase_date
            FROM (
                SELECT pri.product_id, pr.supplier_id, pr.fecha
                FROM purchase_receipt_items pri
                JOIN purchase_receipts pr ON pr.id = pri.receipt_id
                WHERE pr.company_id = :c_uuid AND pr.estado != 'cancelado' AND pr.supplier_id IS NOT NULL
                  AND pri.product_id = ANY(:p_ids)

                UNION ALL

                SELECT poi.product_id, po.supplier_id, po.fecha
                FROM purchase_order_items poi
                JOIN purchase_orders po ON po.id = poi.purchase_order_id
                WHERE po.company_id = :c_uuid AND po.estado != 'cancelado' AND po.supplier_id IS NOT NULL
                  AND poi.product_id = ANY(:p_ids)

                UNION ALL

                SELECT sii.product_id, si.supplier_id, COALESCE(si.fecha_emision::timestamptz, si.created_at) as fecha
                FROM supplier_invoice_items sii
                JOIN supplier_invoices si ON si.id = sii.invoice_id
                WHERE si.company_id = :c_uuid AND si.supplier_id IS NOT NULL AND sii.product_id IS NOT NULL
                  AND sii.product_id = ANY(:p_ids)
            ) ap
            JOIN suppliers s ON s.id = ap.supplier_id
            ORDER BY ap.product_id, ap.fecha DESC NULLS LAST
        """),
        {"c_uuid": c_uuid, "p_ids": p_ids}
    )
    all_official_supp_ids = [p.supplier_id for p in products if getattr(p, "supplier_id", None)]
    suppliers_by_id = {}
    if all_official_supp_ids:
        supp_rows = await db.execute(
            text("SELECT id, razon_social FROM suppliers WHERE id = ANY(:s_ids)"),
            {"s_ids": list(set(all_official_supp_ids))}
        )
        suppliers_by_id = {r.id: r.razon_social for r in supp_rows}

    last_sup_map = {
        r.product_id: (r.supplier_id, r.supplier_nombre, r.last_purchase_date)
        for r in last_sup_rows
    }

    for p in products:
        oficial_id = getattr(p, "supplier_id", None)
        oficial_nombre = suppliers_by_id.get(oficial_id) if oficial_id else None

        ultimo_id = last_sup_map[p.id][0] if p.id in last_sup_map else oficial_id
        ultimo_nombre = last_sup_map[p.id][1] if p.id in last_sup_map else oficial_nombre
        fecha_ult = last_sup_map[p.id][2] if p.id in last_sup_map else None

        p.__dict__["proveedor_oficial_id"] = oficial_id
        p.__dict__["proveedor_oficial_nombre"] = oficial_nombre
        p.__dict__["ultimo_proveedor_id"] = ultimo_id
        p.__dict__["ultimo_proveedor_nombre"] = ultimo_nombre
        p.__dict__["fecha_ultima_compra"] = fecha_ult

        p.__dict__["supplier_nombre"] = ultimo_nombre or oficial_nombre
        p.__dict__["supplier_id"] = oficial_id

    # 3. Asociar Escala Mayorista preferencial (sp_tiered_prices)
    tier_res = await db.execute(
        text("""
            SELECT DISTINCT ON (product_id)
                product_id, min_qty, precio_unitario
            FROM sp_tiered_prices
            WHERE product_id = ANY(:p_ids) AND activo = true
            ORDER BY product_id, min_qty ASC
        """),
        {"p_ids": p_ids}
    )
    tier_map = {r.product_id: (int(r.min_qty), float(r.precio_unitario)) for r in tier_res}
    for p in products:
        if p.id in tier_map:
            p.__dict__["precio_mayorista"] = tier_map[p.id][1]
            p.__dict__["precio_mayorista_min_qty"] = tier_map[p.id][0]
        else:
            p.__dict__["precio_mayorista"] = None
            p.__dict__["precio_mayorista_min_qty"] = None

    # 4. Asociar Precio de Venta Promedio Ponderado Real (PVPromedio de la lista vigente / últimos 30 días)
    sales_agg_res = await db.execute(
        text("""
            WITH latest_changes AS (
                SELECT product_id, MAX(created_at) as last_changed_at
                FROM price_variation_logs
                WHERE product_id = ANY(:p_ids)
                GROUP BY product_id
            )
            SELECT si.product_id,
                   COALESCE(SUM(si.total), 0) as total_monto,
                   COALESCE(SUM(si.cantidad), 0) as total_qty
            FROM sale_items si
            JOIN sales sa ON sa.id = si.sale_id
            LEFT JOIN latest_changes lc ON lc.product_id = si.product_id
            WHERE si.product_id = ANY(:p_ids)
              AND sa.estado <> 'cancelado'
              AND sa.fecha >= COALESCE(
                  CASE WHEN lc.last_changed_at >= (NOW() - INTERVAL '30 days') THEN lc.last_changed_at ELSE NULL END,
                  (NOW() - INTERVAL '30 days')
              )
            GROUP BY si.product_id
        """),
        {"p_ids": p_ids}
    )
    sales_agg_map = {
        r.product_id: (float(r.total_monto) / float(r.total_qty)) if float(r.total_qty) > 0 else None
        for r in sales_agg_res
    }
    for p in products:
        pvp_real = sales_agg_map.get(p.id)
        if pvp_real is not None:
            p.__dict__["precio_promedio_real"] = Decimal(str(round(pvp_real, 0)))
        else:
            p.__dict__["precio_promedio_real"] = None

    return products


def _build_products_where_clause(
    c_uuid: UUID,
    categoria_id: Optional[str] = None,
    search: Optional[str] = None,
    activo: Optional[bool] = None,
    supplier_id: Optional[str] = None,
    tipo_producto: Optional[str] = None,
    include_inactive: bool = False,
    updated_since: Optional[datetime] = None,
    solo_promociones: bool = False,
) -> list:
    conds = []

    if supplier_id:
        try:
            supp_uuid = UUID(supplier_id)
            last_sup_subquery = (
                select(text("p_sub.id"))
                .select_from(
                    text("""
                        products p_sub
                        LEFT JOIN (
                            SELECT DISTINCT ON (ap.product_id)
                                ap.product_id,
                                ap.supplier_id as last_sup_id
                            FROM (
                                SELECT pri.product_id, pr.supplier_id, pr.fecha
                                FROM purchase_receipt_items pri
                                JOIN purchase_receipts pr ON pr.id = pri.receipt_id
                                WHERE pr.company_id = :c_uuid AND pr.estado != 'cancelado' AND pr.supplier_id IS NOT NULL

                                UNION ALL

                                SELECT poi.product_id, po.supplier_id, po.fecha
                                FROM purchase_order_items poi
                                JOIN purchase_orders po ON po.id = poi.purchase_order_id
                                WHERE po.company_id = :c_uuid AND po.estado != 'cancelado' AND po.supplier_id IS NOT NULL

                                UNION ALL

                                SELECT sii.product_id, si.supplier_id, COALESCE(si.fecha_emision::timestamptz, si.created_at) as fecha
                                FROM supplier_invoice_items sii
                                JOIN supplier_invoices si ON si.id = sii.invoice_id
                                WHERE si.company_id = :c_uuid AND si.supplier_id IS NOT NULL AND sii.product_id IS NOT NULL
                            ) ap
                            ORDER BY ap.product_id, ap.fecha DESC NULLS LAST
                        ) ls ON ls.product_id = p_sub.id
                    """)
                )
                .where(
                    text("p_sub.company_id = :c_uuid AND COALESCE(ls.last_sup_id, p_sub.supplier_id) = :supp_uuid")
                )
                .params(c_uuid=c_uuid, supp_uuid=supp_uuid)
            )
            conds.append(Product.id.in_(last_sup_subquery))
        except ValueError:
            pass

    if categoria_id:
        try:
            cat_uuid = UUID(categoria_id)
            conds.append(Product.categoria_id == cat_uuid)
        except ValueError:
            pass

    if activo is not None:
        conds.append(Product.activo == activo)
    elif not include_inactive:
        conds.append(Product.activo == True)

    if tipo_producto and tipo_producto.strip():
        conds.append(Product.tipo_producto == tipo_producto.strip())

    if search and search.strip():
        tokens = [t.strip() for t in search.split() if t.strip()]
        if len(tokens) > 1:
            token_conds = []
            for t in tokens:
                token_conds.append(
                    or_(
                        Product.nombre.ilike(f"%{t}%"),
                        Product.sku.ilike(f"%{t}%"),
                        Product.codigo_barra.ilike(f"%{t}%"),
                        Product.id.in_(
                            select(ProductPackBarcode.product_id).where(
                                ProductPackBarcode.company_id == c_uuid,
                                ProductPackBarcode.activo == True,
                                ProductPackBarcode.codigo_barra.ilike(f"%{t}%"),
                            )
                        ),
                    )
                )
            conds.append(and_(*token_conds))
        elif len(tokens) == 1:
            t = tokens[0]
            single_conds = [
                Product.nombre.ilike(f"%{t}%"),
                Product.sku.ilike(f"%{t}%"),
                Product.codigo_barra.ilike(f"%{t}%"),
                Product.id.in_(
                    select(ProductPackBarcode.product_id).where(
                        ProductPackBarcode.company_id == c_uuid,
                        ProductPackBarcode.activo == True,
                        ProductPackBarcode.codigo_barra.ilike(f"%{t}%"),
                    )
                ),
            ]
            from api.src.products.scale_parser import parse_scale_barcode
            scale_match = parse_scale_barcode(t)
            if scale_match:
                if scale_match.base_barcode:
                    single_conds.append(Product.codigo_barra == scale_match.base_barcode)
                if scale_match.plu is not None:
                    single_conds.append(Product.plu_balanza == scale_match.plu)
                    single_conds.append(Product.codigo_barra == f"2000{scale_match.plu:03d}")
            conds.append(or_(*single_conds))

    if updated_since is not None:
        conds.append(Product.updated_at >= updated_since)

    if solo_promociones:
        promo_subquery = (
            select(text("pid"))
            .select_from(
                text("""
                    (
                        SELECT unnest(producto_ids)::uuid as pid
                        FROM promotions
                        WHERE company_id = :c_uuid AND estado = 'activa'
                          AND (valido_desde IS NULL OR valido_desde::date <= CURRENT_DATE)
                          AND (valido_hasta IS NULL OR valido_hasta::date >= CURRENT_DATE)
                          AND producto_ids IS NOT NULL
                        UNION
                        SELECT jsonb_object_keys(precios_por_producto)::uuid as pid
                        FROM promotions
                        WHERE company_id = :c_uuid AND estado = 'activa'
                          AND (valido_desde IS NULL OR valido_desde::date <= CURRENT_DATE)
                          AND (valido_hasta IS NULL OR valido_hasta::date >= CURRENT_DATE)
                          AND precios_por_producto IS NOT NULL
                    ) pids_sub
                """)
            )
            .params(c_uuid=c_uuid)
        )
        conds.append(
            or_(
                Product.id.in_(promo_subquery),
                and_(Product.precio_regular.isnot(None), Product.precio_regular > Product.precio_venta),
            )
        )

    return conds


async def list_products(
    db: AsyncSession,
    company_id: str,
    categoria_id: Optional[str] = None,
    search: Optional[str] = None,
    activo: Optional[bool] = None,
    limit: Optional[int] = None,
    offset: int = 0,
    supplier_id: Optional[str] = None,
    tipo_producto: Optional[str] = None,
    include_inactive: bool = False,
    updated_since: Optional[datetime] = None,
    solo_promociones: bool = False,
) -> list[Product]:
    try:
        c_uuid = UUID(company_id)
    except ValueError:
        c_uuid = UUID("00000000-0000-0000-0000-000000000010")

    conds = _build_products_where_clause(
        c_uuid=c_uuid,
        categoria_id=categoria_id,
        search=search,
        activo=activo,
        supplier_id=supplier_id,
        tipo_producto=tipo_producto,
        include_inactive=include_inactive,
        updated_since=updated_since,
        solo_promociones=solo_promociones,
    )

    query = (
        select(Product)
        .options(
            selectinload(Product.categoria),
            selectinload(Product.supplier),
            selectinload(Product.representative),
            selectinload(Product.brand),
        )
        .where(Product.company_id == c_uuid, *conds)
    )

    if updated_since is not None:
        query = query.order_by(Product.updated_at.asc())
    else:
        query = query.order_by(Product.activo.desc(), Product.nombre.asc())

    if limit is not None and limit > 0:
        query = query.limit(limit).offset(offset)
    elif offset > 0:
        query = query.offset(offset)

    result = await db.execute(query)
    products = list(result.scalars().all())

    return await _enrich_products_details(db, c_uuid, products)


async def list_products_paginated(
    db: AsyncSession,
    company_id: str,
    categoria_id: Optional[str] = None,
    search: Optional[str] = None,
    activo: Optional[bool] = None,
    limit: int = 50,
    offset: int = 0,
    supplier_id: Optional[str] = None,
    tipo_producto: Optional[str] = None,
    include_inactive: bool = False,
    updated_since: Optional[datetime] = None,
    solo_promociones: bool = False,
) -> dict:
    try:
        c_uuid = UUID(company_id)
    except ValueError:
        c_uuid = UUID("00000000-0000-0000-0000-000000000010")

    conds = _build_products_where_clause(
        c_uuid=c_uuid,
        categoria_id=categoria_id,
        search=search,
        activo=activo,
        supplier_id=supplier_id,
        tipo_producto=tipo_producto,
        include_inactive=include_inactive,
        updated_since=updated_since,
        solo_promociones=solo_promociones,
    )

    # 1. Total matching count
    count_query = select(func.count(Product.id)).where(Product.company_id == c_uuid, *conds)
    count_res = await db.execute(count_query)
    total = count_res.scalar() or 0

    # 2. Paginated items
    query = (
        select(Product)
        .options(
            selectinload(Product.categoria),
            selectinload(Product.supplier),
            selectinload(Product.representative),
            selectinload(Product.brand),
        )
        .where(Product.company_id == c_uuid, *conds)
    )

    if updated_since is not None:
        query = query.order_by(Product.updated_at.asc())
    else:
        query = query.order_by(Product.activo.desc(), Product.nombre.asc())

    effective_limit = limit if limit and limit > 0 else 50
    effective_offset = offset if offset and offset >= 0 else 0
    query = query.limit(effective_limit).offset(effective_offset)

    result = await db.execute(query)
    products = list(result.scalars().all())

    enriched_products = await _enrich_products_details(db, c_uuid, products)

    page = (effective_offset // effective_limit) + 1
    total_pages = max(1, (total + effective_limit - 1) // effective_limit)

    return {
        "items": enriched_products,
        "total": total,
        "limit": effective_limit,
        "offset": effective_offset,
        "page": page,
        "total_pages": total_pages,
    }



async def annotate_products_with_promos(db: AsyncSession, company_id: str, products: list) -> None:
    """Anota en lote los productos con la promo vigente HOY (si la hay).
    Muta los objetos directamente -- Pydantic los lee via getattr (from_attributes=True).
    Soporta precio_fijo_oferta, porcentaje, monto_fijo, combos y promociones por categoría
    utilizando el motor unificado de cálculo (calcular_precio_promocional).
    """
    if not products:
        return
    if products and hasattr(products[0], "company_id") and products[0].company_id:
        c_uuid = products[0].company_id
    else:
        try:
            c_uuid = UUID(str(company_id))
        except (ValueError, TypeError):
            c_uuid = UUID("00000000-0000-0000-0000-000000000010")

    try:
        from zoneinfo import ZoneInfo
        asuncion_tz = ZoneInfo("America/Asuncion")
    except Exception:
        asuncion_tz = None

    if asuncion_tz:
        now_dt = datetime.now(asuncion_tz)
        today = now_dt.date()
        now_time = now_dt.time()
    else:
        today = date.today()
        now_time = datetime.now().time()
    # Python weekday(): 0=Lun..6=Dom -> convertir a 0=Dom..6=Sab del legacy
    sunday_dow = (today.weekday() + 1) % 7

    from api.src.promotions.service import calcular_precio_promocional

    promo_rows = await db.execute(
        select(Promotion).where(
            Promotion.company_id == c_uuid,
            Promotion.activo == True,
            Promotion.estado == "activa",
            Promotion.valido_desde <= today,
            Promotion.valido_hasta >= today,
        ).order_by(Promotion.created_at.desc())
    )
    all_promos = promo_rows.scalars().all()

    # Filtrar promociones que cumplan restricciones de tiempo, cupo y usos
    active_promos = []
    for pr in all_promos:
        excluir_fechas = getattr(pr, "excluir_fechas", None) or []
        if excluir_fechas and today in excluir_fechas:
            continue
        # Para campañas Hora Loca (es_hora_loca=True), el POS ya valida
        # promo_dias_semana y promo_horario_desde/hasta contra su reloj local.
        # Si la filtráramos aquí por now_time, un sync hecho antes de las 19:00
        # no llevaría la regla al caché offline del POS.
        if not getattr(pr, "es_hora_loca", False):
            dias = pr.dias_semana or []
            if dias and sunday_dow not in dias:
                continue
            if pr.horario_desde and pr.horario_hasta:
                if not (pr.horario_desde <= now_time <= pr.horario_hasta):
                    continue
        if pr.limitar_unidades and pr.stock_limite_unidades:
            if (pr.unidades_vendidas_promo or Decimal("0")) >= pr.stock_limite_unidades:
                continue
        if pr.usos_maximos and (pr.usos_actuales or 0) >= pr.usos_maximos:
            continue
        active_promos.append(pr)

    from collections import defaultdict
    promo_by_pid = defaultdict(list)
    promo_by_cat = defaultdict(list)
    cart_promos = []

    for pr in active_promos:
        if pr.aplica_a == "producto" and pr.producto_ids:
            for pid in pr.producto_ids:
                promo_by_pid[pid].append(pr)
        elif pr.aplica_a == "categoria" and pr.categoria_ids:
            for cat_id in pr.categoria_ids:
                promo_by_cat[cat_id].append(pr)
        elif pr.aplica_a == "carrito":
            cart_promos.append(pr)

    for p in products:
        p_cat_id = getattr(p, "categoria_id", None)
        specific_candidates = promo_by_pid.get(p.id, [])
        if p_cat_id and p_cat_id in promo_by_cat:
            specific_candidates = specific_candidates + promo_by_cat[p_cat_id]

        eligible_cart_promos = []
        for cp in cart_promos:
            excluir_cats = getattr(cp, "excluir_categoria_ids", None) or []
            if excluir_cats and p_cat_id and p_cat_id in excluir_cats:
                continue
            excluir_prods = getattr(cp, "excluir_producto_ids", None) or []
            if excluir_prods and p.id in excluir_prods:
                continue
            eligible_cart_promos.append(cp)

        candidates = specific_candidates + eligible_cart_promos

        if not candidates:
            p.__dict__["precio_promo"] = None
            p.__dict__["en_promocion"] = False
            p.__dict__["promocion_id"] = None
            p.__dict__["promocion_nombre"] = None
            p.__dict__["promo_dias_semana"] = None
            p.__dict__["promo_valido_desde"] = None
            p.__dict__["promo_valido_hasta"] = None
            p.__dict__["promo_horario_desde"] = None
            p.__dict__["promo_horario_hasta"] = None
            p.__dict__["promo_es_hora_loca"] = False
            p.__dict__["promo_excluir_fechas"] = None
            p.__dict__["promo_cantidad_minima"] = None
            continue

        pv = Decimal(str(p.precio_venta)) if (p.precio_venta and p.precio_venta > 0) else Decimal("0")
        pr_val = Decimal(str(p.precio_regular)) if (getattr(p, "precio_regular", None) is not None and p.precio_regular > 0) else pv

        if pv <= 0 and pr_val <= 0:
            p.__dict__["precio_promo"] = None
            p.__dict__["en_promocion"] = False
            p.__dict__["promocion_id"] = None
            p.__dict__["promocion_nombre"] = None
            p.__dict__["promo_dias_semana"] = None
            p.__dict__["promo_valido_desde"] = None
            p.__dict__["promo_valido_hasta"] = None
            p.__dict__["promo_horario_desde"] = None
            p.__dict__["promo_horario_hasta"] = None
            p.__dict__["promo_es_hora_loca"] = False
            p.__dict__["promo_excluir_fechas"] = None
            p.__dict__["promo_cantidad_minima"] = None
            continue

        best_promo = None
        best_price = None
        best_regular_base = None
        has_specific_promo = False

        volume_types = ("dos_por_uno", "tres_por_dos", "nxm", "cantidad_lleva", "segunda_unidad_pct")

        # Evaluar primero promos específicas (producto / categoría) y luego promos globales de carrito
        ordered_candidates = sorted(candidates, key=lambda pr: 1 if pr.aplica_a == "carrito" else 0)

        for pr in ordered_candidates:
            # Si es promo de carrito con excluir_en_promocion=True y el producto ya tiene
            # una promo específica activa (o precio_regular > pv de catálogo), no aplicar
            if pr.aplica_a == "carrito" and getattr(pr, "excluir_en_promocion", True):
                if has_specific_promo or (pr_val > pv):
                    continue

            # Para mecánicas de volumen (2x1, 3x2, etc.), la base de cálculo de la unidad equivalente
            # es siempre el precio de venta en góndola (pv). Para precio_fijo_oferta / % sincronizado,
            # pr_val es el precio regular histórico.
            calc_base = pv if pr.tipo in volume_types else pr_val

            prod_cost = getattr(p, "costo_promedio", None) or getattr(p, "ultimo_costo", None) or pr.costo_unitario_referencia
            precio_especifico = None
            if getattr(pr, "precios_por_producto", None) and isinstance(pr.precios_por_producto, dict):
                p_val = pr.precios_por_producto.get(str(p.id))
                if p_val is not None:
                    precio_especifico = Decimal(str(p_val))

            calc_p = calcular_precio_promocional(
                tipo=pr.tipo,
                precio_regular=calc_base,
                valor=pr.valor,
                precio_fijo_promocional=pr.precio_fijo_promocional,
                costo_unitario_referencia=prod_cost,
                base_calculo_pct=pr.base_calculo_pct or "venta",
                terminacion_psicologica=pr.terminacion_psicologica,
                precio_producto_especifico=precio_especifico,
            )

            # Regla de oro comercial:
            # 1. El precio promocional no puede ser superior al precio de venta actual en góndola (pv).
            #    (Evita que ofertas desfasadas del ERP inflen el precio del producto).
            # 2. Debe representar un descuento real frente al precio regular de referencia (calc_base).
            if calc_p > pv:
                continue
            if calc_p < calc_base:
                if pr.aplica_a != "carrito":
                    has_specific_promo = True
                if best_price is None or calc_p < best_price:
                    best_price = calc_p
                    best_promo = pr
                    best_regular_base = calc_base

        if best_promo and best_price is not None:
            p.__dict__["precio_promo"] = Decimal(str(best_price))
            p.__dict__["en_promocion"] = True
            p.__dict__["promocion_id"] = str(best_promo.id)
            p.__dict__["promocion_nombre"] = best_promo.nombre
            p.__dict__["promo_dias_semana"] = best_promo.dias_semana
            p.__dict__["promo_valido_desde"] = best_promo.valido_desde.isoformat() if best_promo.valido_desde else None
            p.__dict__["promo_valido_hasta"] = best_promo.valido_hasta.isoformat() if best_promo.valido_hasta else None
            p.__dict__["promo_horario_desde"] = best_promo.horario_desde.strftime("%H:%M") if best_promo.horario_desde else None
            p.__dict__["promo_horario_hasta"] = best_promo.horario_hasta.strftime("%H:%M") if best_promo.horario_hasta else None
            p.__dict__["promo_es_hora_loca"] = bool(getattr(best_promo, "es_hora_loca", False))
            ex_f = getattr(best_promo, "excluir_fechas", None) or []
            p.__dict__["promo_excluir_fechas"] = [d.isoformat() for d in ex_f] if ex_f else None
            p.__dict__["promo_cantidad_minima"] = int(best_promo.cantidad_minima) if getattr(best_promo, "cantidad_minima", None) and best_promo.cantidad_minima > 1 else None
            p.__dict__["precio_regular"] = best_regular_base or pv
        else:
            p.__dict__["precio_promo"] = None
            p.__dict__["en_promocion"] = False
            p.__dict__["promocion_id"] = None
            p.__dict__["promocion_nombre"] = None
            p.__dict__["promo_dias_semana"] = None
            p.__dict__["promo_valido_desde"] = None
            p.__dict__["promo_valido_hasta"] = None
            p.__dict__["promo_horario_desde"] = None
            p.__dict__["promo_horario_hasta"] = None
            p.__dict__["promo_es_hora_loca"] = False
            p.__dict__["promo_excluir_fechas"] = None
            p.__dict__["promo_cantidad_minima"] = None


async def get_products_stats(db: AsyncSession, company_id: str) -> dict:
    try:
        c_uuid = UUID(company_id)
    except ValueError:
        c_uuid = UUID("00000000-0000-0000-0000-000000000010")

    total_q = await db.execute(select(func.count(Product.id)).where(Product.company_id == c_uuid))
    total_productos = total_q.scalar() or 0

    activos_q = await db.execute(select(func.count(Product.id)).where(Product.company_id == c_uuid, Product.activo == True))
    activos = activos_q.scalar() or 0

    categorias_q = await db.execute(select(func.count(ProductCategory.id)).where(ProductCategory.company_id == c_uuid))
    total_categorias = categorias_q.scalar() or 0

    val_q = await db.execute(
        select(
            func.sum(Product.costo_promedio),
            func.avg(Product.precio_venta)
        ).where(Product.company_id == c_uuid)
    )
    val_row = val_q.first()

    # stock_bajo / quiebres eran constantes hardcodeadas (42 / 3051) --
    # calculadas de verdad ahora: stock total por producto (sumando todos
    # los depositos), comparado contra stock_minimo. LEFT JOIN (no INNER):
    # un producto que jamas tuvo una fila de stock tambien es quiebre, no
    # solo el que tiene una fila con cantidad <= 0.
    stock_por_producto = (
        select(Stock.product_id, func.sum(Stock.cantidad).label("total_stock"))
        .group_by(Stock.product_id)
        .subquery()
    )
    total_stock_expr = func.coalesce(stock_por_producto.c.total_stock, 0)
    quiebres_q = await db.execute(
        select(func.count()).select_from(Product)
        .outerjoin(stock_por_producto, stock_por_producto.c.product_id == Product.id)
        .where(Product.company_id == c_uuid, Product.activo == True, total_stock_expr <= 0)
    )
    quiebres = quiebres_q.scalar() or 0

    stock_bajo_q = await db.execute(
        select(func.count()).select_from(Product)
        .outerjoin(stock_por_producto, stock_por_producto.c.product_id == Product.id)
        .where(
            Product.company_id == c_uuid, Product.activo == True, Product.stock_minimo > 0,
            total_stock_expr > 0, total_stock_expr <= Product.stock_minimo,
        )
    )
    stock_bajo = stock_bajo_q.scalar() or 0

    pesables_q = await db.execute(
        select(func.count(Product.id)).where(Product.company_id == c_uuid, Product.activo == True, Product.unidad_medida == "KG")
    )
    total_pesables = pesables_q.scalar() or 0

    valorizado_q = await db.execute(
        select(func.sum(Stock.cantidad * func.coalesce(Stock.costo_unitario, 0)))
        .select_from(Stock).join(Product, Product.id == Stock.product_id)
        .where(Product.company_id == c_uuid)
    )
    total_valorizado_costo = float(valorizado_q.scalar() or 0)

    margen_q = await db.execute(
        select(func.avg((Product.precio_venta - Product.costo_promedio) / Product.precio_venta * 100))
        .where(Product.company_id == c_uuid, Product.activo == True, Product.precio_venta > 0)
    )
    margen_promedio_pct = round(float(margen_q.scalar() or 0), 1)

    return {
        "total_productos": total_productos,
        "activos": activos,
        "inactivos": total_productos - activos,
        "total_categorias": total_categorias,
        "precio_promedio": float(val_row[1] or 0) if val_row else 0.0,
        "stock_bajo": stock_bajo,
        "quiebres": quiebres,
        "total_pesables": total_pesables,
        "total_valorizado_costo": total_valorizado_costo,
        "margen_promedio_pct": margen_promedio_pct,
        "total_quiebres": quiebres,
        "total_bajos": stock_bajo,
    }


# ═══════════════════════════════════════════════════════════════
#  FICHA 360° COMPLETA Y CONECTADA
# ═══════════════════════════════════════════════════════════════

async def get_product_360(db: AsyncSession, product_id: str) -> dict | None:

    product = await get_product(db, product_id)
    if not product:
        return None

    p_uuid = UUID(product_id) if isinstance(product_id, str) else product_id

    # 0. Nombre de Categoría
    cat_nombre = product.categoria.nombre if product.categoria else "General / Almacén"

    # 1. Stock por Depósito
    stock_rows = await db.execute(
        text("""
            SELECT s.id, s.warehouse_id, s.cantidad, s.cantidad_reservada, s.costo_unitario,
                   w.nombre as warehouse_nombre, w.codigo as warehouse_codigo
            FROM stock s
            JOIN warehouses w ON w.id = s.warehouse_id
            WHERE s.product_id = :p_id
        """),
        {"p_id": p_uuid}
    )
    stocks = [dict(r._mapping) for r in stock_rows]

    if not stocks:
        w_rows = await db.execute(text("SELECT id as warehouse_id, nombre as warehouse_nombre, codigo as warehouse_codigo FROM warehouses WHERE activo = true LIMIT 5"))
        costo_u = float(product.costo_promedio or product.ultimo_costo or 0)
        stocks = [
            {
                "id": str(uuid.uuid4()),
                "warehouse_id": r.warehouse_id,
                "warehouse_nombre": r.warehouse_nombre,
                "warehouse_codigo": r.warehouse_codigo,
                "cantidad": 0,
                "cantidad_reservada": 0,
                "costo_unitario": costo_u,
            }
            for r in w_rows.all()
        ]

    total_stock = sum(float(s.get("cantidad") or 0) for s in stocks)
    total_reservado = sum(float(s.get("cantidad_reservada") or 0) for s in stocks)

    # 2. Últimas Compras (excluir borradores)
    purchase_rows = await db.execute(
        text("""
            SELECT po.id, po.numero, po.fecha, po.estado, poi.cantidad, poi.precio_unitario, poi.total,
                   s.razon_social as supplier_nombre, s.ruc as supplier_ruc
            FROM purchase_order_items poi
            JOIN purchase_orders po ON po.id = poi.purchase_order_id
            LEFT JOIN suppliers s ON s.id = po.supplier_id
            WHERE poi.product_id = :p_id
              AND LOWER(COALESCE(po.estado, '')) != 'borrador'
            ORDER BY po.fecha DESC
            LIMIT 15
        """),
        {"p_id": p_uuid}
    )
    purchases = [dict(r._mapping) for r in purchase_rows]

    # 3. Últimas Ventas
    sale_rows = await db.execute(
        text("""
            SELECT sa.id, sa.numero, sa.fecha, sa.total as venta_total,
                   si.cantidad, si.precio_unitario, si.total as subtotal,
                   c.razon_social as customer_nombre,
                   COALESCE(cs.cajero_nombre, u.nombre, '—') as cajero_nombre,
                   cr.nombre as caja_nombre
            FROM sale_items si
            JOIN sales sa ON sa.id = si.sale_id
            LEFT JOIN customers c ON c.id = sa.customer_id
            LEFT JOIN cash_sessions cs ON cs.id = sa.session_id
            LEFT JOIN cash_registers cr ON cr.id = cs.register_id
            LEFT JOIN users u ON u.id = sa.user_id
            WHERE si.product_id = :p_id
            ORDER BY sa.fecha DESC
            LIMIT 15
        """),
        {"p_id": p_uuid}
    )
    sales = [dict(r._mapping) for r in sale_rows]

    # 4. Historial mensual de ventas para gráfico (6 meses)
    hist_v_rows = await db.execute(
        text("""
            SELECT
                TO_CHAR(sa.fecha AT TIME ZONE 'America/Asuncion', 'YYYY-MM') as mes,
                TO_CHAR(sa.fecha AT TIME ZONE 'America/Asuncion', 'Mon YY') as mes_label,
                COALESCE(SUM(si.cantidad), 0) as unidades,
                COALESCE(SUM(si.total), 0) as monto,
                COUNT(DISTINCT sa.id) as num_ventas
            FROM sale_items si
            JOIN sales sa ON sa.id = si.sale_id
            WHERE si.product_id = :p_id
              AND sa.fecha >= NOW() - INTERVAL '6 months'
            GROUP BY 1, 2
            ORDER BY 1 ASC
        """),
        {"p_id": p_uuid}
    )
    historial_ventas = [dict(r._mapping) for r in hist_v_rows]

    # 5. Historial mensual de costos para gráfico (6 meses)
    hist_c_rows = await db.execute(
        text("""
            SELECT
                TO_CHAR(po.fecha AT TIME ZONE 'America/Asuncion', 'YYYY-MM') as mes,
                TO_CHAR(po.fecha AT TIME ZONE 'America/Asuncion', 'Mon YY') as mes_label,
                ROUND(AVG(poi.precio_unitario), 0) as costo_promedio_mes,
                SUM(poi.cantidad) as unidades_compradas
            FROM purchase_order_items poi
            JOIN purchase_orders po ON po.id = poi.purchase_order_id
            WHERE poi.product_id = :p_id
              AND po.fecha >= NOW() - INTERVAL '6 months'
              AND po.estado != 'cancelada'
            GROUP BY 1, 2
            ORDER BY 1 ASC
        """),
        {"p_id": p_uuid}
    )
    historial_costos = [dict(r._mapping) for r in hist_c_rows]

    # 6. Rotación (30 días)
    v30_res = await db.execute(
        text("""
            SELECT COALESCE(SUM(si.cantidad), 0) as total_qty,
                   COALESCE(SUM(si.total), 0) as total_monto
            FROM sale_items si
            JOIN sales sa ON sa.id = si.sale_id
            WHERE si.product_id = :p_id AND sa.fecha >= NOW() - INTERVAL '30 days'
        """),
        {"p_id": p_uuid}
    )
    v30 = v30_res.first()
    ventas_30d_qty = float(v30.total_qty) if v30 else 0.0
    ventas_30d_monto = float(v30.total_monto) if v30 else 0.0
    demanda_diaria = round(ventas_30d_qty / 30.0, 2)
    autonomia_dias = round(total_stock / demanda_diaria, 1) if demanda_diaria > 0 else (999 if total_stock > 0 else 0)

    # 7. Kardex / Movimientos (últimos 50 movimientos con comprobante, usuario y desglose)
    mov_rows = await db.execute(
        text("""
            SELECT im.id, im.tipo, im.cantidad, im.costo_unitario, im.motivo, im.referencia_type,
                   im.referencia_id, im.created_at, w.nombre as warehouse_nombre,
                   COALESCE(s.numero, po.numero, pr.numero, adj.codigo, ret.numero, sret.numero_nota_credito) as comprobante_numero,
                   COALESCE(
                       u_im.nombre,
                       cs.cajero_nombre,
                       u_sale.nombre,
                       po.created_by_name,
                       u_po.nombre,
                       u_pr.nombre,
                       adj.aprobado_por_gerencia_nombre,
                       adj.aprobado_por_administracion_nombre,
                       u_adj.nombre,
                       u_ret.nombre,
                       u_sw.nombre,
                       'Sistema'
                   ) as usuario_nombre,
                   COALESCE(
                       u_im.email,
                       u_sale.email,
                       u_po.email,
                       u_pr.email,
                       u_adj.email,
                       u_ret.email,
                       u_sw.email
                   ) as usuario_email,
                   COALESCE(
                       u_im.rol,
                       u_sale.rol,
                       u_po.rol,
                       u_pr.rol,
                       u_adj.rol,
                       'cajero'
                   ) as usuario_rol
            FROM inventory_movements im
            LEFT JOIN warehouses w ON w.id = im.warehouse_id
            LEFT JOIN users u_im ON u_im.id = im.user_id
            LEFT JOIN sales s ON s.id = im.referencia_id AND im.referencia_type = 'sale'
            LEFT JOIN users u_sale ON u_sale.id = s.user_id
            LEFT JOIN cash_sessions cs ON cs.id = s.session_id
            LEFT JOIN purchase_orders po ON po.id = im.referencia_id AND (im.referencia_type = 'purchase_order' OR im.referencia_type = 'purchase')
            LEFT JOIN users u_po ON u_po.id = po.user_id
            LEFT JOIN purchase_receipts pr ON pr.id = im.referencia_id AND im.referencia_type = 'purchase_receipt'
            LEFT JOIN users u_pr ON u_pr.id = pr.user_id
            LEFT JOIN inventory_adjustments adj ON adj.id = im.referencia_id AND im.referencia_type = 'inventory_adjustment'
            LEFT JOIN users u_adj ON u_adj.id = adj.user_id
            LEFT JOIN returns ret ON ret.id = im.referencia_id AND im.referencia_type = 'return'
            LEFT JOIN users u_ret ON u_ret.id = ret.user_id
            LEFT JOIN supermer_waste_logs sw ON sw.id = im.referencia_id AND im.referencia_type = 'supermer_waste_log'
            LEFT JOIN users u_sw ON u_sw.id = sw.registrado_por
            LEFT JOIN supplier_returns sret ON sret.id = im.referencia_id AND im.referencia_type = 'supplier_return'
            WHERE im.product_id = :p_id
            ORDER BY im.created_at DESC
            LIMIT 50
        """),
        {"p_id": p_uuid}
    )
    movements_raw = [dict(r._mapping) for r in mov_rows]

    def _tipo_mov_info(tipo_str: str, cant: float) -> tuple[str, str, bool]:
        t = (tipo_str or "").lower()
        if "venta" in t:
            return "Venta POS", "rose", False
        elif "compra" in t or "recepcion" in t:
            return "Recepción Compra", "emerald", True
        elif "devolucion" in t or "cancelacion_venta" in t:
            return "Devolución Cliente", "sky", True
        elif "cancelacion_recepcion" in t:
            return "Devolución a Proveedor", "amber", False
        elif "ajuste_positivo" in t:
            return "Ajuste Inventario (+)", "emerald", True
        elif "ajuste_negativo" in t or "merma" in t:
            return "Ajuste / Merma (-)", "rose", False
        elif "transferencia" in t:
            return "Transferencia Depósito", "violet", cant > 0
        return t.replace("_", " ").title() or "Movimiento", "slate", cant > 0

    costo_ref = float(product.costo_promedio or product.ultimo_costo or 0)
    movements = []
    total_entradas_kardex = 0.0
    total_salidas_kardex = 0.0

    for m in movements_raw:
        c = float(m.get("cantidad") or 0)
        c_u = float(m.get("costo_unitario") or 0)
        if c_u <= 0:
            c_u = costo_ref

        tipo_label, color_theme, es_entrada = _tipo_mov_info(m.get("tipo"), c)
        if es_entrada:
            total_entradas_kardex += abs(c)
        else:
            total_salidas_kardex += abs(c)

        comprobante = m.get("comprobante_numero")
        if not comprobante and m.get("referencia_id"):
            comprobante = f"REF #{str(m.get('referencia_id'))[:8].upper()}"

        movements.append({
            "id": str(m["id"]),
            "tipo": m.get("tipo") or "desconocido",
            "tipo_label": tipo_label,
            "color_theme": color_theme,
            "es_entrada": es_entrada,
            "cantidad": c,
            "cantidad_abs": abs(c),
            "costo_unitario": c_u,
            "costo_total": round(abs(c) * c_u, 0),
            "motivo": m.get("motivo"),
            "referencia_type": m.get("referencia_type"),
            "referencia_id": str(m.get("referencia_id")) if m.get("referencia_id") else None,
            "comprobante_numero": comprobante,
            "usuario_nombre": m.get("usuario_nombre") or "Sistema",
            "usuario_email": m.get("usuario_email"),
            "usuario_rol": m.get("usuario_rol"),
            "warehouse_nombre": m.get("warehouse_nombre") or "Depósito Central",
            "created_at": m["created_at"].isoformat() if m.get("created_at") else None,
        })

    # Si no había inventory_movements pero sí hay ventas, crear kardex sintético desde ventas
    if not movements and sales:
        for sa in sales:
            q = float(sa.get("cantidad") or 1)
            total_salidas_kardex += q
            movements.append({
                "id": str(sa.get("id")),
                "tipo": "salida_venta",
                "tipo_label": "Venta POS",
                "color_theme": "rose",
                "es_entrada": False,
                "cantidad": -q,
                "cantidad_abs": q,
                "costo_unitario": costo_ref,
                "costo_total": round(q * costo_ref, 0),
                "motivo": "Venta mostrador",
                "referencia_type": "sale",
                "referencia_id": str(sa.get("id")),
                "comprobante_numero": sa.get("numero") or "Ticket Venta",
                "usuario_nombre": sa.get("cajero_nombre") or "Sistema",
                "usuario_email": None,
                "usuario_rol": "cajero",
                "warehouse_nombre": "Salón de Ventas",
                "created_at": sa.get("fecha").isoformat() if hasattr(sa.get("fecha"), "isoformat") else str(sa.get("fecha")),
            })

    # 8. Promociones aplicadas (vigentes e históricas)
    try:
        from zoneinfo import ZoneInfo
        hoy = datetime.now(ZoneInfo("America/Asuncion")).date()
    except Exception:
        hoy = date.today()

    promo_rows = await db.execute(
        text("""
            SELECT
                p.id, p.nombre, p.descripcion, p.tipo, p.valor,
                p.precio_fijo_promocional, p.aplica_a, p.estado,
                p.valido_desde, p.valido_hasta, p.dias_semana,
                p.origen, p.financiamiento, p.activo,
                p.costo_unitario_referencia,
                p.limite_por_compra, p.stock_limite_unidades, p.unidades_vendidas_promo,
                p.usuario_registro, p.origen_fuente, p.legacy_id, p.created_at,
                u.nombre as usuario_aprobador_nombre
            FROM promotions p
            LEFT JOIN users u ON u.id = p.aprobado_por
            WHERE p.company_id = :company_id
              AND :p_id = ANY(p.producto_ids)
            ORDER BY p.valido_hasta DESC
            LIMIT 20
        """),
        {"company_id": product.company_id, "p_id": p_uuid}
    )
    promociones = []
    for pr in promo_rows.all():
        row = dict(pr._mapping)
        desde = row.get("valido_desde")
        hasta = row.get("valido_hasta")
        es_vigente = bool(row.get("activo") and row.get("estado") == "activa" and desde and hasta and desde <= hoy <= hasta)
        row["es_vigente_hoy"] = es_vigente
        precio_base = float(product.precio_venta or 0)
        precio_promo = float(row.get("precio_fijo_promocional") or 0)
        if precio_promo > 0 and precio_base > 0:
            row["ahorro_por_unidad"] = round(precio_base - precio_promo, 0)
            row["ahorro_pct"] = round((precio_base - precio_promo) / precio_base * 100, 1)
        else:
            row["ahorro_por_unidad"] = 0
            row["ahorro_pct"] = 0

        # Usuario que registró la promoción
        usuario = (row.get("usuario_registro") or "").strip()
        if not usuario:
            if row.get("usuario_aprobador_nombre"):
                usuario = row.get("usuario_aprobador_nombre")
            elif row.get("origen_fuente") in ("nemuha", "nemuha_sync") or row.get("legacy_id"):
                usuario = "Operador Ñemuha"
            else:
                usuario = "Sistema"
        row["usuario_registro"] = usuario

        # Asegurar strings de fecha en ISO
        if hasattr(desde, "isoformat"):
            row["valido_desde"] = desde.isoformat()
        if hasattr(hasta, "isoformat"):
            row["valido_hasta"] = hasta.isoformat()

        promociones.append(row)

    # 9. Códigos Alternativos (product_pack_barcodes)
    pack_rows = await db.execute(
        text("""
            SELECT id, codigo_barra, etiqueta, unidades_por_paquete, activo, created_at
            FROM product_pack_barcodes
            WHERE product_id = :p_id
            ORDER BY unidades_por_paquete ASC
        """),
        {"p_id": p_uuid}
    )
    codigos_alternativos = [dict(r._mapping) for r in pack_rows]

    # 9b. Información de Fraccionamiento (Display / Unidad)
    try:
        from api.src.fractionations.service import get_fractionation_for_product
        frac_res = await get_fractionation_for_product(db, product.company_id, p_uuid)
        fractionation_info = frac_res.model_dump()
    except Exception:
        fractionation_info = {
            "es_display": False,
            "es_unidad_fraccionada": False,
            "relacion_id": None,
            "factor_conversion": None,
            "display_parent": None,
            "unidad_child": None,
        }

    # 10. Info del Proveedor vinculado al producto
    supplier_info = None
    if product.supplier_id:
        sup_row = await db.execute(
            text("""
                SELECT id, razon_social, ruc, telefono, email, contacto_nombre,
                       contacto_telefono, plazo_pago_dias, tipo_proveedor, rating,
                       moneda_default, ciudad, plazo_entrega_promedio, grupo
                FROM suppliers WHERE id = :sid
            """),
            {"sid": product.supplier_id}
        )
        sup = sup_row.first()
        if sup:
            supplier_info = dict(sup._mapping)

    # 11. Escalas de Precio Mayoristas (sp_tiered_prices)
    scale_rows = await db.execute(
        text("""
            SELECT id, min_qty, max_qty, precio_unitario, moneda, activo, created_at
            FROM sp_tiered_prices
            WHERE product_id = :p_id AND activo = true
            ORDER BY min_qty ASC
        """),
        {"p_id": p_uuid}
    )
    precio_base_un = float(product.precio_venta or 0)
    costo_prom_eval = float(product.costo_promedio or product.ultimo_costo or 0)
    escalas_precio = []
    for sr in scale_rows.all():
        s_dict = dict(sr._mapping)
        p_esc = float(s_dict.get("precio_unitario") or 0)
        min_q = int(s_dict.get("min_qty") or 1)
        max_q = s_dict.get("max_qty")
        ahorro_un = max(0.0, precio_base_un - p_esc) if precio_base_un > 0 else 0.0
        desc_pct = round((ahorro_un / precio_base_un * 100), 1) if precio_base_un > 0 else 0.0
        tot_min = round(min_q * p_esc, 0)
        mrg_esc = round(((p_esc - costo_prom_eval) / p_esc * 100), 1) if p_esc > 0 else 0.0
        mrk_esc = round(((p_esc - costo_prom_eval) / costo_prom_eval * 100), 1) if costo_prom_eval > 0 else 0.0

        escalas_precio.append({
            "id": str(s_dict["id"]),
            "min_qty": min_q,
            "max_qty": int(max_q) if max_q is not None else None,
            "precio_unitario": p_esc,
            "moneda": s_dict.get("moneda") or "PYG",
            "ahorro_por_unidad": ahorro_un,
            "descuento_pct": desc_pct,
            "total_minimo": tot_min,
            "margen_pct": mrg_esc,
            "markup_pct": mrk_esc,
        })

    # 12. Métricas Financieras y Estructura de Costos Detallada (Margen Real Ponderado por Escalas)
    costo_prom = float(product.costo_promedio or 0)
    costo_ult = float(product.ultimo_costo or 0)
    costo_landed = float(getattr(product, "costo_landed", None) or 0)

    # Si uno es 0, sincronizar con el otro para no romper indicadores
    if costo_prom <= 0 and costo_ult > 0:
        costo_prom = costo_ult
    if costo_ult <= 0 and costo_prom > 0:
        costo_ult = costo_prom
    costo_principal = costo_prom if costo_prom > 0 else costo_ult
    costo_ppp = costo_principal

    precio = float(product.precio_venta or 0)
    precio_regular = float(getattr(product, "precio_regular", None) or precio)

    # 12b. Consulta de la última alteración de precio y ventas de la lista vigente (o últimos 30 días)
    last_price_change_res = await db.execute(
        text("""
            SELECT MAX(created_at) as last_changed_at
            FROM price_variation_logs
            WHERE product_id = :p_id
        """),
        {"p_id": p_uuid}
    )
    last_change_row = last_price_change_res.first()
    last_price_change = last_change_row.last_changed_at if last_change_row else None

    sales_agg_rows = await db.execute(
        text("""
            SELECT 
                COALESCE(SUM(si.cantidad), 0) as total_qty,
                COALESCE(SUM(si.total), 0) as total_monto,
                COUNT(DISTINCT sa.id) as tickets_count
            FROM sale_items si
            JOIN sales sa ON sa.id = si.sale_id
            WHERE si.product_id = :p_id
              AND sa.estado <> 'cancelado'
              AND sa.fecha >= COALESCE(
                  CASE WHEN :last_change >= (NOW() - INTERVAL '30 days') THEN :last_change ELSE NULL END,
                  (NOW() - INTERVAL '30 days')
              )
        """),
        {"p_id": p_uuid, "last_change": last_price_change}
    )
    s_agg = sales_agg_rows.first()
    ventas_totales_qty = float(s_agg.total_qty) if s_agg else 0.0
    ventas_totales_monto = float(s_agg.total_monto) if s_agg else 0.0
    tickets_count = int(s_agg.tickets_count) if s_agg else 0

    # Precio Venta Promedio Ponderado Real (PVP Efectivo en Caja)
    if ventas_totales_qty > 0:
        pvp_promedio_real = round(ventas_totales_monto / ventas_totales_qty, 2)
    else:
        pvp_promedio_real = precio

    if ventas_30d_qty > 0:
        pvp_promedio_30d = round(ventas_30d_monto / ventas_30d_qty, 2)
    else:
        pvp_promedio_30d = pvp_promedio_real

    # MARGEN BRUTO REAL PONDERADO: (PVP Promedio Real - Costo Promedio PPP) / PVP Promedio Real
    margen_real_monto = pvp_promedio_real - costo_ppp
    margen_real_pct = round((margen_real_monto / pvp_promedio_real * 100), 1) if pvp_promedio_real > 0 else 0.0
    markup_real_pct = round((margen_real_monto / costo_ppp * 100), 1) if costo_ppp > 0 else 0.0

    # Margen Real de los últimos 30 días
    margen_real_30d_monto = pvp_promedio_30d - costo_ppp
    margen_real_30d_pct = round((margen_real_30d_monto / pvp_promedio_30d * 100), 1) if pvp_promedio_30d > 0 else 0.0

    # MARGEN TEÓRICO DE LISTA (Unitario Minorista sin escala)
    margen_lista_monto = precio - costo_ppp
    margen_lista_pct = round((margen_lista_monto / precio * 100), 1) if precio > 0 else 0.0
    markup_lista_pct = round((margen_lista_monto / costo_ppp * 100), 1) if costo_ppp > 0 else 0.0

    # Variación de Último Costo vs Costo Promedio (PPP)
    variacion_costo_pct = round(((costo_ult - costo_prom) / costo_prom * 100), 1) if costo_prom > 0 else 0.0

    # Margen sobre Último Costo con PVP Promedio
    margen_ult_monto = pvp_promedio_real - costo_ult
    margen_ult_pct = round((margen_ult_monto / pvp_promedio_real * 100), 1) if pvp_promedio_real > 0 else 0.0
    markup_ult_pct = round((margen_ult_monto / costo_ult * 100), 1) if costo_ult > 0 else 0.0

    # Descuento Promedio Otorgado por Escalas Mayoristas y Promos
    descuento_medio_escala_pct = round(((precio - pvp_promedio_real) / precio * 100), 1) if precio > 0 else 0.0
    diferencial_margen_pct = round(margen_real_pct - margen_lista_pct, 1)

    valor_inventario_costo = total_stock * (costo_principal if costo_principal > 0 else precio * 0.7)
    valor_inventario_venta = total_stock * precio

    costos_estructura = {
        "costo_promedio": costo_prom,
        "ultimo_costo": costo_ult,
        "costo_landed": costo_landed,
        "metodo_costeo": getattr(product, "metodo_costeo", "PPP") or "PPP",
        "variacion_costo_pct": variacion_costo_pct,
        "margen_sobre_promedio_pct": margen_real_pct,
        "margen_sobre_ultimo_pct": margen_ult_pct,
        "markup_sobre_promedio_pct": markup_real_pct,
        "markup_sobre_ultimo_pct": markup_ult_pct,
        "ganancia_unitaria_promedio": margen_real_monto,
        "ganancia_unitaria_ultimo": margen_ult_monto,
    }

    margen_ponderado_analisis = {
        "precio_lista": precio,
        "precio_promedio_real": pvp_promedio_real,
        "precio_promedio_30d": pvp_promedio_30d,
        "costo_promedio_ppp": costo_ppp,
        "ultimo_costo": costo_ult,
        "margen_bruto_real_pct": margen_real_pct,
        "margen_bruto_real_monto": margen_real_monto,
        "markup_real_pct": markup_real_pct,
        "margen_bruto_real_30d_pct": margen_real_30d_pct,
        "margen_lista_nominal_pct": margen_lista_pct,
        "margen_lista_nominal_monto": margen_lista_monto,
        "markup_lista_pct": markup_lista_pct,
        "descuento_medio_escala_pct": descuento_medio_escala_pct,
        "diferencial_margen_pct": diferencial_margen_pct,
        "unidades_totales_vendidas": ventas_totales_qty,
        "monto_total_vendido": ventas_totales_monto,
        "tickets_totales_count": tickets_count,
    }

    kardex_agg = (
        await db.execute(
            text("""
                SELECT
                    COALESCE(SUM(CASE WHEN cantidad > 0 THEN cantidad ELSE 0 END), 0) AS total_entradas,
                    COALESCE(SUM(CASE WHEN cantidad < 0 THEN ABS(cantidad) ELSE 0 END), 0) AS total_salidas,
                    COUNT(*) AS total_count
                FROM inventory_movements
                WHERE product_id = :p_id AND tipo != 'salida_venta_lote'
            """),
            {"p_id": p_uuid},
        )
    ).first()
    if kardex_agg and kardex_agg[2] > 0:
        total_entradas_kardex = float(kardex_agg[0] or 0)
        total_salidas_kardex = float(kardex_agg[1] or 0)
        total_movs_count = int(kardex_agg[2] or 0)
    else:
        total_movs_count = len(movements)

    kardex_resumen = {
        "total_entradas": total_entradas_kardex,
        "total_salidas": total_salidas_kardex,
        "saldo_neto_periodo": total_entradas_kardex - total_salidas_kardex,
        "movimientos_count": total_movs_count,
        "total_valorizado_salidas": round(total_salidas_kardex * costo_principal, 0),
        "total_valorizado_entradas": round(total_entradas_kardex * costo_principal, 0),
    }

    return {
        "product": {
            "id": str(product.id),
            "sku": product.sku,
            "nombre": product.nombre,
            "descripcion": getattr(product, "descripcion", None),
            "codigo_barra": product.codigo_barra,
            "plu_balanza": getattr(product, "plu_balanza", None),
            "unidad_medida": product.unidad_medida or "UN",
            "tipo": product.tipo or "producto",
            "tipo_venta": getattr(product, "tipo_venta", "unidad"),
            "categoria_id": str(product.categoria_id) if product.categoria_id else None,
            "categoria_nombre": cat_nombre,
            "precio_venta": precio,
            "precio_regular": precio_regular,
            "costo_promedio": costo_prom,
            "ultimo_costo": costo_ult,
            "costo_landed": costo_landed,
            "metodo_costeo": getattr(product, "metodo_costeo", "PPP") or "PPP",
            "stock_minimo": float(product.stock_minimo or 0),
            "stock_maximo": float(getattr(product, "stock_maximo", 0) or 0),
            "iva_tasa": float(product.iva_tasa or 10),
            "tiene_lotes": bool(getattr(product, "tiene_lotes", False)),
            "tiene_vencimiento": bool(getattr(product, "tiene_vencimiento", False)),
            "peso_kg": float(getattr(product, "peso_kg", None) or 0),
            "imagen_url": getattr(product, "imagen_url", None),
            "activo": bool(product.activo),
            "created_at": product.created_at.isoformat() if product.created_at else None,
        },
        "stock": {
            "total_fisico": total_stock,
            "total_reservado": total_reservado,
            "total_disponible": max(0.0, total_stock - total_reservado),
            "valor_inventario_costo": valor_inventario_costo,
            "valor_inventario_venta": valor_inventario_venta,
            "por_deposito": stocks,
        },
        "rotacion": {
            "ventas_ultimos_30d_unidades": ventas_30d_qty,
            "ventas_ultimos_30d_gs": ventas_30d_monto,
            "demanda_diaria_estimada": demanda_diaria,
            "autonomia_dias": autonomia_dias,
            "estado_stock": "critico" if total_stock <= 0 else ("bajo" if autonomia_dias < 7 else "optimo"),
        },
        "metricas_financieras": {
            "precio_venta": precio,
            "precio_regular": precio_regular,
            "precio_venta_promedio_real": pvp_promedio_real,
            "precio_venta_promedio_30d": pvp_promedio_30d,
            "costo_unitario": costo_principal,
            "costo_promedio": costo_prom,
            "ultimo_costo": costo_ult,
            "costo_landed": costo_landed,
            "margen_bruto_monto": margen_real_monto,
            "margen_bruto_pct": margen_real_pct,
            "markup_pct": markup_real_pct,
            "margen_lista_pct": margen_lista_pct,
            "margen_lista_monto": margen_lista_monto,
            "descuento_medio_escala_pct": descuento_medio_escala_pct,
            "diferencial_margen_pct": diferencial_margen_pct,
            "valor_inventario": valor_inventario_costo,
        },
        "margen_ponderado_analisis": margen_ponderado_analisis,
        "costos_estructura": costos_estructura,
        "escalas_precio": escalas_precio,
        "historial_ventas_mensual": historial_ventas,
        "historial_costos_mensual": historial_costos,
        "promociones": promociones,
        "codigos_alternativos": codigos_alternativos,
        "fractionation_info": fractionation_info,
        "supplier_info": supplier_info,
        "ultimas_compras": purchases,
        "ultimas_ventas": sales,
        "kardex": movements,
        "kardex_reciente": movements,
        "kardex_resumen": kardex_resumen,
    }


# ═══════════════════════════════════════════════════════════════
#  VARIANTES
# ═══════════════════════════════════════════════════════════════

async def list_variants(db: AsyncSession, company_id: str, product_id: str | None = None) -> list[dict]:
    comp_uuid = UUID(company_id) if isinstance(company_id, str) else company_id
    where = "pv.company_id = :comp_id"
    params: dict = {"comp_id": comp_uuid}

    if product_id:
        where += " AND pv.product_id = :prod_id"
        params["prod_id"] = UUID(product_id) if isinstance(product_id, str) else product_id

    query = f"""
        SELECT 
            pv.id, pv.product_id, pv.company_id, pv.tipo, pv.valor,
            pv.sku_variante, pv.codigo_barra, pv.precio_extra, pv.stock,
            pv.orden, pv.activo, pv.created_at, pv.updated_at,
            p.nombre as product_nombre, p.sku as product_sku, p.precio_venta as product_precio_base
        FROM product_variants pv
        JOIN products p ON p.id = pv.product_id
        WHERE {where}
        ORDER BY p.nombre ASC, pv.orden ASC, pv.valor ASC
    """
    result = await db.execute(text(query), params)
    return [dict(r._mapping) for r in result]


async def create_variant(db: AsyncSession, company_id: str, product_id: str, data: dict) -> dict:
    from api.src.variants.models import ProductVariant

    comp_uuid = UUID(company_id) if isinstance(company_id, str) else company_id
    prod_uuid = UUID(product_id) if isinstance(product_id, str) else product_id

    variant = ProductVariant(
        company_id=comp_uuid,
        product_id=prod_uuid,
        tipo=data.get("tipo", "talle"),
        valor=data.get("valor", ""),
        sku_variante=data.get("sku_variante") or f"VAR-{uuid.uuid4().hex[:6].upper()}",
        codigo_barra=data.get("codigo_barra"),
        precio_extra=float(data.get("precio_extra", 0)),
        stock=int(data.get("stock", 0)),
        orden=int(data.get("orden", 0)),
        activo=data.get("activo", True),
    )
    db.add(variant)
    await db.flush()
    await db.refresh(variant)
    return {
        "id": str(variant.id),
        "product_id": str(variant.product_id),
        "tipo": variant.tipo,
        "valor": variant.valor,
        "sku_variante": variant.sku_variante,
        "codigo_barra": variant.codigo_barra,
        "precio_extra": float(variant.precio_extra or 0),
        "stock": variant.stock,
        "activo": variant.activo,
    }


async def delete_variant(db: AsyncSession, variant_id: str) -> bool:
    from api.src.variants.models import ProductVariant

    v_uuid = UUID(variant_id) if isinstance(variant_id, str) else variant_id
    variant = await db.get(ProductVariant, v_uuid)
    if not variant:
        return False
    await db.delete(variant)
    await db.flush()
    return True


async def assign_product_supplier(
    db: AsyncSession,
    product_id: UUID | str,
    supplier_id: Optional[UUID | str] = None,
) -> dict:
    """Asigna o actualiza el proveedor asignado a un producto."""
    p_uuid = UUID(str(product_id)) if not isinstance(product_id, UUID) else product_id
    s_uuid = UUID(str(supplier_id)) if supplier_id and not isinstance(supplier_id, UUID) else supplier_id

    product = (await db.execute(select(Product).where(Product.id == p_uuid))).scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Producto no encontrado")

    supplier_nombre = None
    if s_uuid:
        supplier = (await db.execute(select(Supplier).where(Supplier.id == s_uuid))).scalar_one_or_none()
        if not supplier:
            raise HTTPException(status_code=404, detail="Proveedor no encontrado")
        supplier_nombre = supplier.razon_social

    product.supplier_id = s_uuid
    product.updated_at = func.now()
    await db.commit()

    return {
        "success": True,
        "product_id": str(product.id),
        "sku": product.sku,
        "nombre": product.nombre,
        "supplier_id": str(s_uuid) if s_uuid else None,
        "supplier_nombre": supplier_nombre,
    }


async def toggle_product_active(
    db: AsyncSession,
    product_id: UUID | str,
    activo: Optional[bool] = None,
) -> dict:
    """Activa o inactiva un producto en la base de datos."""
    pid = UUID(str(product_id))
    product = (await db.execute(select(Product).where(Product.id == pid))).scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Producto no encontrado")

    if activo is None:
        product.activo = not bool(product.activo)
    else:
        product.activo = bool(activo)

    product.updated_at = func.now()
    await db.commit()

    return {
        "success": True,
        "product_id": str(product.id),
        "sku": product.sku,
        "nombre": product.nombre,
        "activo": product.activo,
    }


async def assign_product_supplier_batch(
    db: AsyncSession,
    assignments: list[dict],
) -> dict:
    """Asigna proveedores a múltiples productos en lote."""
    updated = 0
    for a in assignments:
        pid_raw = a.get("product_id")
        if not pid_raw:
            continue
        pid = UUID(str(pid_raw))
        sid_raw = a.get("supplier_id")
        sid = UUID(str(sid_raw)) if sid_raw else None
        res = await db.execute(
            update(Product)
            .where(Product.id == pid)
            .values(supplier_id=sid, updated_at=func.now())
        )
        updated += res.rowcount
    await db.commit()
    return {"success": True, "updated_count": updated}


async def get_unassigned_supplier_catalog(
    db: AsyncSession,
    company_id: str = "00000000-0000-0000-0000-000000000010",
) -> dict:
    """Retorna productos sin proveedor asignado, lista de proveedores activos y estadísticas."""
    cid = UUID(str(company_id))

    # Mapeo de sugerencias de proveedor por marca/prefijo de nombre
    res_ref = await db.execute(text('''
        SELECT split_part(trim(p.nombre), ' ', 1) as word1,
               s.id::text as sup_id, s.razon_social, s.nombre_fantasia, COUNT(*) as cnt
        FROM products p
        JOIN suppliers s ON s.id = p.supplier_id
        WHERE p.company_id = :cid
          AND length(split_part(trim(p.nombre), ' ', 1)) >= 3
        GROUP BY word1, s.id, s.razon_social, s.nombre_fantasia
        HAVING COUNT(*) >= 2
        ORDER BY word1, cnt DESC
    '''), {"cid": cid})
    brand_map = {}
    for r in res_ref.fetchall():
        w = r[0].upper()
        if w not in brand_map:
            brand_map[w] = {
                "supplier_id": r[1],
                "supplier_nombre": r[2],
                "nombre_fantasia": r[3] or "",
                "count": r[4]
            }

    # Productos sin proveedor con stock real consolidado de todos los depósitos
    q_prods = '''
        SELECT 
            p.id::text,
            p.sku,
            p.nombre,
            COALESCE(p.codigo_barra, '') as codigo_barra,
            p.activo,
            COALESCE(c.nombre, 'Sin Categoría') as categoria,
            COALESCE(p.unidad_medida, 'UN') as unidad_medida,
            COALESCE(p.costo_promedio, p.ultimo_costo, 0)::float as costo,
            COALESCE(p.precio_venta, 0)::float as precio_venta,
            COALESCE((SELECT SUM(st.cantidad) FROM stock st WHERE st.product_id = p.id), 0)::float as stock
        FROM products p
        LEFT JOIN product_categories c ON c.id = p.categoria_id
        WHERE p.company_id = :cid
          AND p.supplier_id IS NULL
        ORDER BY p.activo DESC, p.nombre ASC
    '''
    res_prods = await db.execute(text(q_prods), {"cid": cid})
    products = []
    for r in res_prods.fetchall():
        p = dict(r._mapping)
        w1 = p["nombre"].strip().split(" ")[0].upper() if p["nombre"] else ""
        p["sugerencia"] = brand_map.get(w1)
        products.append(p)

    # Proveedores activos
    q_sups = '''
        SELECT 
            s.id::text,
            s.razon_social,
            COALESCE(s.nombre_fantasia, '') as nombre_fantasia,
            COALESCE(s.ruc, '') as ruc
        FROM suppliers s
        WHERE s.company_id = :cid
          AND s.activo = true
        ORDER BY s.razon_social ASC
    '''
    res_sups = await db.execute(text(q_sups), {"cid": cid})
    suppliers = [dict(r._mapping) for r in res_sups.fetchall()]

    return {
        "products": products,
        "suppliers": suppliers,
        "stats": {
            "total": len(products),
            "activos": sum(1 for p in products if p["activo"]),
            "inactivos": sum(1 for p in products if not p["activo"]),
            "con_stock_positivo": sum(1 for p in products if p["stock"] > 0),
            "con_stock_negativo": sum(1 for p in products if p["stock"] < 0),
            "con_stock_cero": sum(1 for p in products if p["stock"] == 0),
            "con_stock": sum(1 for p in products if p["stock"] != 0),
            "con_sugerencia": sum(1 for p in products if p["sugerencia"]),
            "total_suppliers": len(suppliers),
        }
    }


