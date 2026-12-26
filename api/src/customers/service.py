"""Customer service — CRUD & Deuda Consolidada (4 fuentes)."""

import re
from datetime import datetime

from sqlalchemy import select, or_, and_, func, text
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional, Dict, Any, List
import uuid

from api.src.customers.models import Customer
from api.src.customers.schemas import CustomerCreate, CustomerUpdate




async def get_customer(db: AsyncSession, customer_id: str) -> Customer | None:
    result = await db.execute(select(Customer).where(Customer.id == uuid.UUID(customer_id)))
    return result.scalar_one_or_none()


async def get_customer_by_ruc(db: AsyncSession, company_id: str, ruc: str) -> Customer | None:
    result = await db.execute(
        select(Customer).where(Customer.company_id == company_id, Customer.ruc == ruc).limit(1)
    )
    return result.scalars().first()


async def list_customers(
    db: AsyncSession,
    company_id: str,
    search: str | None = None,
    activo: bool | None = None,
    tipo: str | None = None,
    exclude_proveedores: bool = False,
    limit: int = 10000,
    offset: int = 0,
    updated_since: datetime | None = None,
) -> list[Customer]:
    query = select(Customer).where(Customer.company_id == company_id)
    if search:
        search_terms = search.strip().split()
        # El numero de socio Extra Club se guarda con formato UUID
        # (con guiones), pero la tarjeta fisica/lector de QR a veces entrega
        # el mismo valor SIN guiones (el formato crudo de 32 caracteres que
        # usa el legacy antes de que nuestro sync le agregue el formato
        # UUID) -- una comparacion de texto literal nunca matchea eso.
        # func.replace(..., '-', '') compara ignorando los guiones de ambos
        # lados, sin afectar el resto de los campos (ruc/ci/telefono/nombre).
        def _term_conditions(term: str):
            term_sin_guiones = term.replace("-", "")
            condiciones = (
                (Customer.razon_social.ilike(f"%{term}%")) |
                (Customer.ruc.ilike(f"%{term}%")) |
                (Customer.ci.ilike(f"%{term}%")) |
                (Customer.telefono.ilike(f"%{term}%")) |
                (Customer.extra_club_numero.ilike(f"%{term}%")) |
                (func.replace(Customer.extra_club_numero, "-", "").ilike(f"%{term_sin_guiones}%"))
            )
            # El lector de la tarjeta teclea el UUID del QR con la distribucion
            # de teclado que tenga Windows: donde el QR dice "-" puede llegar
            # "'" u otro separador. Paso en caja el 16-09-2026: llego
            # "d5c5c7d3'a43f'4c3f'8565'f0507434d7a2" y el socio no aparecia.
            # Si sacando todo lo que no es hexadecimal quedan los 32
            # caracteres de un UUID, se compara tambien contra el numero de
            # socio sin guiones, sea cual sea el separador que mando el lector.
            solo_hex = re.sub(r"[^0-9a-fA-F]", "", term)
            if len(solo_hex) == 32:
                condiciones = condiciones | (
                    func.replace(Customer.extra_club_numero, "-", "").ilike(solo_hex)
                )
            return condiciones
        if len(search_terms) == 1:
            query = query.where(_term_conditions(search_terms[0]))
        elif len(search_terms) > 1:
            term_conditions = [_term_conditions(term) for term in search_terms]
            query = query.where(and_(*term_conditions))
    if activo is not None:
        query = query.where(Customer.activo == activo)
    if tipo:
        query = query.where(Customer.tipo == tipo)
    elif exclude_proveedores:
        query = query.where(or_(Customer.tipo != "proveedor", Customer.tipo.is_(None)))
    if updated_since is not None:
        query = query.where(Customer.updated_at >= updated_since).order_by(Customer.updated_at.asc())
    else:
        query = query.order_by(Customer.razon_social.asc().nulls_last())
    query = query.limit(limit).offset(offset)
    result = await db.execute(query)
    return list(result.scalars().all())


async def create_customer(db: AsyncSession, data: CustomerCreate) -> Customer:
    data_dict = data.model_dump()
    from decimal import Decimal
    # Asegurar sincronización de ambos campos de límite
    limite = None
    if data_dict.get("credito_limite") is not None and Decimal(str(data_dict["credito_limite"])) > 0:
        limite = Decimal(str(data_dict["credito_limite"]))
    elif data_dict.get("limite_credito") is not None and Decimal(str(data_dict["limite_credito"])) > 0:
        limite = Decimal(str(data_dict["limite_credito"]))
    if limite is not None:
        data_dict["credito_limite"] = limite
        data_dict["limite_credito"] = limite

    customer = Customer(**data_dict)
    db.add(customer)
    await db.flush()
    await db.refresh(customer)

    # Si se creó con crédito, registrar también en credit_accounts
    if limite is not None and limite > 0:
        from api.src.credit_accounts.models import CreditAccount
        db.add(CreditAccount(
            company_id=customer.company_id,
            customer_id=customer.id,
            limite_credito=limite,
            saldo_disponible=limite,
            saldo_utilizado=Decimal("0"),
            activo=customer.activo,
        ))
        await db.flush()

    return customer


async def update_customer(db: AsyncSession, customer_id: str, data: CustomerUpdate) -> Customer | None:
    customer = await get_customer(db, customer_id)
    if not customer:
        return None
    from decimal import Decimal
    update_data = data.model_dump(exclude_unset=True)

    # Sincronizar credito_limite y limite_credito si alguno fue enviado
    nuevo_limite = None
    if "credito_limite" in update_data and update_data["credito_limite"] is not None:
        nuevo_limite = Decimal(str(update_data["credito_limite"]))
    elif "limite_credito" in update_data and update_data["limite_credito"] is not None:
        nuevo_limite = Decimal(str(update_data["limite_credito"]))

    if nuevo_limite is not None:
        update_data["credito_limite"] = nuevo_limite
        update_data["limite_credito"] = nuevo_limite

    for key, value in update_data.items():
        setattr(customer, key, value)

    # Sincronizar tabla credit_accounts para que el POS y cuentas de crédito reflejen el cambio
    if nuevo_limite is not None or "activo" in update_data:
        from api.src.credit_accounts.models import CreditAccount
        r = await db.execute(
            select(CreditAccount).where(
                CreditAccount.company_id == customer.company_id,
                CreditAccount.customer_id == customer.id
            )
        )
        ca = r.scalar_one_or_none()
        if ca:
            if nuevo_limite is not None:
                ca.limite_credito = nuevo_limite
                saldo_utilizado = ca.saldo_utilizado or Decimal("0")
                ca.saldo_disponible = nuevo_limite - saldo_utilizado
            if "activo" in update_data:
                ca.activo = update_data["activo"]
        elif nuevo_limite is not None and nuevo_limite > 0:
            db.add(CreditAccount(
                company_id=customer.company_id,
                customer_id=customer.id,
                limite_credito=nuevo_limite,
                saldo_disponible=nuevo_limite,
                saldo_utilizado=Decimal("0"),
                activo=customer.activo if "activo" not in update_data else update_data["activo"],
            ))

    await db.flush()
    await db.refresh(customer)
    return customer


async def tiene_movimientos(db: AsyncSession, customer_id) -> bool:
    res = await db.execute(
        text("""
            SELECT EXISTS (SELECT 1 FROM sales WHERE customer_id = :id)
                OR EXISTS (SELECT 1 FROM sales_orders WHERE customer_id = :id)
                OR EXISTS (SELECT 1 FROM accounts_receivable WHERE customer_id = :id)
                OR EXISTS (SELECT 1 FROM credit_movements WHERE customer_id = :id)
                OR EXISTS (SELECT 1 FROM checks WHERE customer_id = :id)
                OR EXISTS (SELECT 1 FROM credit_accounts WHERE customer_id = :id AND saldo_utilizado <> 0)
        """),
        {"id": str(customer_id)},
    )
    return bool(res.scalar())


async def delete_customer(db: AsyncSession, customer_id: str) -> bool:
    customer = await get_customer(db, customer_id)
    if not customer:
        return False
    from api.src.credit_accounts.models import CreditAccount
    from sqlalchemy import delete, update
    from api.src.sales_orders.permisos import CONTROL_ESTRICTO, regla_empresa

    # Regla 11-04: con movimientos no se borra, se inactiva.
    if await regla_empresa(db, customer.company_id, CONTROL_ESTRICTO) and await tiene_movimientos(db, customer.id):
        customer.activo = False
        await db.execute(update(CreditAccount).where(CreditAccount.customer_id == customer.id).values(activo=False))
        await db.flush()
        return True
    await db.execute(delete(CreditAccount).where(CreditAccount.customer_id == customer.id))
    await db.delete(customer)
    await db.flush()
    return True

