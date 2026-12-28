"""Customer API router"""

import uuid
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.rbac.deps import require_permission
from api.src.rbac import service as rbac_service
from api.src.customers.schemas import CustomerCreate, CustomerDetalle, CustomerUpdate, CustomerResponse
from api.src.customers import service
from api.src.sales_orders import permisos

router = APIRouter(prefix="/api/v1", tags=["customers"], dependencies=[Depends(require_auth)])


async def _exigir_permisos(db: AsyncSession, user: dict, campos: set[str]) -> None:
    """Crédito y lista de precios no los cambia cualquiera que pueda editar la ficha."""
    if user.get("is_superadmin", False):
        return
    for permiso, propios, que in (
        ("customers:credit_limit", {"credito_limite", "limite_credito", "dias_credito", "pago_default", "credito_preventa_habilitado"},
         "límite o condición de crédito"),
        ("price_lists:write", {"price_list_id", "precio_politica"}, "la lista de precios"),
    ):
        if propios & campos and not await rbac_service.check_permission(db, uuid.UUID(str(user["id"])), uuid.UUID(str(user["tenant_id"])), permiso):
            raise HTTPException(status_code=403, detail=f"No tienes permiso para modificar {que}")


@router.post("/customers", response_model=CustomerResponse, status_code=status.HTTP_201_CREATED)
async def create_customer(
    body: CustomerCreate,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_permission("customers:write")),
):
    # dar de alta con lista especial o con crédito en preventa pide lo mismo que cambiarlo después
    await _exigir_permisos(db, user, {k for k in ("precio_politica", "credito_preventa_habilitado") if getattr(body, k)})
    aviso = None
    if body.ruc:
        existing = await service.get_customer_by_ruc(db, str(body.company_id), body.ruc)
        if existing:
            # Regla 11-03: en empresas que lo permiten el RUC repetido avisa, no bloquea.
            if not await permisos.regla_empresa(db, body.company_id, permisos.RUC_REPETIDO):
                raise HTTPException(status_code=400, detail="Ya existe un cliente con ese RUC")
            aviso = f"Atención: el RUC {body.ruc} ya está cargado en el cliente {existing.razon_social}"
    try:
        customer = await service.create_customer(db, body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    customer.aviso = aviso
    return customer


@router.get("/companies/{company_id}/customers", response_model=list[CustomerResponse])
async def list_customers(
    company_id: str,
    search: str | None = Query(None),
    activo: bool | None = Query(None),
    tipo: str | None = Query(None),
    exclude_proveedores: bool = Query(False),
    updated_since: datetime | None = Query(None),
    limit: int = Query(50000, le=100000),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_customers(db, company_id, search, activo, tipo, exclude_proveedores, limit, offset, updated_since=updated_since)


@router.get("/companies/{company_id}/customers/catalogos")
async def catalogos_ficha(company_id: str, db: AsyncSession = Depends(get_db)):
    return await service.catalogos_ficha(db, company_id)


@router.get("/companies/{company_id}/customers/consolidated-debts")
async def list_consolidated_debts(
    company_id: str,
    search: str | None = Query(None),
    solo_con_deuda: bool = Query(False),
    solo_con_rechazados: bool = Query(False),
    limit: int = Query(50, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_consolidated_debts(
        db, company_id, search=search, solo_con_deuda=solo_con_deuda,
        solo_con_rechazados=solo_con_rechazados, limit=limit, offset=offset,
    )


@router.get("/companies/{company_id}/customers/{customer_id}/consolidated-debt")
async def get_customer_consolidated_debt(
    company_id: str,
    customer_id: str,
    db: AsyncSession = Depends(get_db),
):
    data = await service.get_customer_consolidated_debt(db, company_id, customer_id)
    if not data:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
    return data


@router.get("/customers/{customer_id}", response_model=CustomerDetalle)
async def get_customer(customer_id: str, db: AsyncSession = Depends(get_db)):
    customer = await service.get_customer(db, customer_id)
    if not customer:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
    return customer


@router.get("/customers/{customer_id}/360")
async def get_customer_360(customer_id: str, db: AsyncSession = Depends(get_db)):
    from api.src.customer360.service import get_customer_profile_360
    customer = await service.get_customer(db, customer_id)
    if not customer:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
    return await get_customer_profile_360(db, str(customer.company_id), customer_id)


@router.patch("/customers/{customer_id}", response_model=CustomerDetalle)
async def update_customer(
    customer_id: str,
    body: CustomerUpdate,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_permission("customers:write")),
):
    # la pantalla manda la ficha entera: el permiso se pide por lo que cambia, no por lo que viaja
    actual = await service.get_customer(db, customer_id)
    await _exigir_permisos(db, user, {k for k, v in body.model_dump(exclude_unset=True).items() if getattr(actual, k, None) != v})
    try:
        customer = await service.update_customer(db, customer_id, body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not customer:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
    return customer


@router.delete("/customers/{customer_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_customer(
    customer_id: str,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission("customers:delete")),
):
    deleted = await service.delete_customer(db, customer_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")


@router.get("/customers/lookup-ruc/{ruc_or_ci}")
async def lookup_ruc(ruc_or_ci: str, db: AsyncSession = Depends(get_db)):
    """Busca un RUC/CI en base de datos interna y calcula DV oficial SET/DNIT"""
    from sqlalchemy import text
    clean = "".join([c for c in ruc_or_ci if c.isdigit()])
    if not clean:
        raise HTTPException(status_code=400, detail="Documento inválido")

    # 1. Calcular DV oficial SET con Módulo 11
    suma = 0
    factor = 2
    for i in reversed(clean):
        suma += int(i) * factor
        factor = 2 if factor == 11 else factor + 1
    resto = suma % 11
    dv = 11 - resto if resto > 1 else 0
    ruc_completo = f"{clean}-{dv}"

    # 2. Buscar en base de datos local (customers, suppliers, companies)
    query = text("""
        SELECT razon_social, nombre_fantasia, ruc, telefono, email, 'cliente' as origen
        FROM customers
        WHERE ruc = :ruc OR ruc = :clean OR ci = :clean OR ruc LIKE :prefix
        LIMIT 1
    """)
    r = await db.execute(query, {"ruc": ruc_completo, "clean": clean, "prefix": f"{clean}-%"})
    row = r.fetchone()

    if row:
        return {
            "ruc": row.ruc or ruc_completo,
            "ci": clean,
            "dv": str(dv),
            "nombre": row.nombre_fantasia or row.razon_social,
            "razon_social": row.razon_social or row.nombre_fantasia,
            "telefono": row.telefono or "",
            "email": row.email or "",
            "encontrado_en_db": True,
            "fuente": "Base Interna InteliMarket"
        }

    # Buscar en proveedores si no estaba en clientes
    sup_q = text("""
        SELECT razon_social, ruc, telefono, email
        FROM suppliers
        WHERE ruc = :ruc OR ruc = :clean OR ruc LIKE :prefix
        LIMIT 1
    """)
    sup_r = await db.execute(sup_q, {"ruc": ruc_completo, "clean": clean, "prefix": f"{clean}-%"})
    sup_row = sup_r.fetchone()

    if sup_row:
        return {
            "ruc": sup_row.ruc or ruc_completo,
            "ci": clean,
            "dv": str(dv),
            "nombre": sup_row.razon_social,
            "razon_social": sup_row.razon_social,
            "telefono": sup_row.telefono or "",
            "email": sup_row.email or "",
            "encontrado_en_db": True,
            "fuente": "Padrón Proveedores"
        }

    return {
        "ruc": ruc_completo,
        "ci": clean,
        "dv": str(dv),
        "nombre": "",
        "razon_social": "",
        "encontrado_en_db": False,
        "fuente": "Cálculo Módulo 11 SET"
    }

