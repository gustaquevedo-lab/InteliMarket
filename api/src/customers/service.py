"""Customer service — CRUD & Deuda Consolidada (4 fuentes)."""

import re
from datetime import datetime

from sqlalchemy import select, or_, and_, func, text
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional, Dict, Any, List
import uuid

from api.src.credit_accounts.models import pedidos_abiertos_sql
from api.src.customers.models import Customer
from api.src.customers.schemas import CustomerCreate, CustomerUpdate
from api.src.distribuidora.pricing_policy import NAME_TO_SLUG, POLICY_LABELS, POLICY_TO_BASE_SLUG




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
                (Customer.nombre_fantasia.ilike(f"%{term}%")) |
                (Customer.codigo_legacy == term) |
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


async def catalogos_ficha(db: AsyncSession, company_id: str) -> dict:
    """Valores para elegir en la ficha: los que ya usa algún cliente."""
    async def usados(columna: str) -> list[str]:
        return list((await db.execute(text(
            f"SELECT {columna} FROM customers WHERE company_id = :c AND {columna} IS NOT NULL GROUP BY 1 ORDER BY 1"), {"c": company_id})).scalars())

    subramos = (await db.execute(text("""
        SELECT DISTINCT ON (cod_subramo) cod_subramo, subramo_nombre, cod_ramo, ramo_nombre FROM customers
        WHERE company_id = :c AND subramo_nombre IS NOT NULL ORDER BY cod_subramo, updated_at DESC"""), {"c": company_id})).mappings()
    cobradores = (await db.execute(text("""
        SELECT e.user_id AS id, TRIM(CONCAT(e.nombre, ' ', COALESCE(e.apellido, ''))) AS nombre, e.codigo, e.activo FROM employees e
        WHERE e.company_id = :c AND e.user_id IS NOT NULL
          AND (e.activo OR e.user_id IN (SELECT cobrador_id FROM customers WHERE company_id = :c))
        ORDER BY 2"""), {"c": company_id})).mappings()
    return {
        "barrios": await usados("barrio"), "zonas": await usados("zona"), "canales": await usados("canal_venta"),
        "categorias": await usados("categoria_cliente"), "listas": [{"codigo": k, "nombre": v} for k, v in POLICY_LABELS.items()],
        "subramos": sorted((dict(r) for r in subramos), key=lambda r: r["subramo_nombre"]), "cobradores": [dict(r) for r in cobradores],
    }


async def _con_ramo(db: AsyncSession, company_id, datos: dict) -> None:
    """El subramo manda: su nombre y su ramo salen del que ya usan los demás clientes."""
    if "cod_subramo" not in datos:
        return
    cod = (datos["cod_subramo"] or "").strip() or None
    fila = (await db.execute(text("""
        SELECT subramo_nombre, cod_ramo, ramo_nombre FROM customers
        WHERE company_id = :c AND cod_subramo = :s AND subramo_nombre IS NOT NULL ORDER BY updated_at DESC LIMIT 1"""),
        {"c": str(company_id), "s": cod})).first() if cod else None
    if cod and not fila:
        raise ValueError(f"No existe el subramo {cod}")
    datos.update(cod_subramo=cod, subramo_nombre=fila.subramo_nombre if fila else None,
                 cod_ramo=fila.cod_ramo if fila else None, ramo_nombre=fila.ramo_nombre if fila else None)


async def _con_lista(db: AsyncSession, company_id, datos: dict) -> None:
    """La lista elegida es una política (11-02): guarda también su lista de precios base."""
    politica = datos["precio_politica"]
    if politica not in POLICY_LABELS:
        raise ValueError(f"No existe la lista de precios {politica}")
    base = POLICY_TO_BASE_SLUG[politica]
    nombre = next((n for n, slug in NAME_TO_SLUG.items() if slug == base), None)
    datos["price_list_id"] = (await db.execute(text("SELECT id FROM price_lists WHERE company_id = :c AND nombre = :n LIMIT 1"),
                                               {"c": str(company_id), "n": nombre})).scalar() if nombre else None


async def create_customer(db: AsyncSession, data: CustomerCreate) -> Customer:
    data_dict = data.model_dump()
    await _con_ramo(db, data.company_id, data_dict)
    if data_dict["precio_politica"]:
        await _con_lista(db, data.company_id, data_dict)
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
    if update_data.get("cod_subramo", customer.cod_subramo) != customer.cod_subramo:
        await _con_ramo(db, customer.company_id, update_data)
    else:
        update_data.pop("cod_subramo", None)
    if update_data.get("precio_politica") is not None and update_data["precio_politica"] != customer.precio_politica:
        await _con_lista(db, customer.company_id, update_data)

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


async def list_consolidated_debts(
    db: AsyncSession,
    company_id: str,
    search: Optional[str] = None,
    solo_con_deuda: bool = False,
    solo_con_rechazados: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    cid = uuid.UUID(company_id)

    search_filter = ""
    params: dict = {"company_id": cid, "limit": limit, "offset": offset}
    if search:
        search_filter = "AND (c.razon_social ILIKE :search OR c.ruc ILIKE :search OR c.ci ILIKE :search)"
        params["search"] = f"%{search}%"

    condiciones = []
    if solo_con_deuda:
        condiciones.append("(COALESCE(ar.facturas_pendiente, 0) + COALESCE(ch.cheques_cartera, 0) + COALESCE(ch.cheques_rechazados, 0) + COALESCE(ch.pagares, 0)) > 0")
    if solo_con_rechazados:
        condiciones.append("COALESCE(ch.cheques_rechazados, 0) > 0")

    filtro = "AND " + " AND ".join(condiciones) if condiciones else ""

    query = text(f"""
        SELECT 
            c.id as customer_id,
            c.razon_social,
            c.ruc,
            c.telefono,
            COALESCE(ar.facturas_pendiente, 0) as facturas_pendiente,
            COALESCE(ar.monto_vencido, 0) as monto_vencido,
            COALESCE(ar.dias_mora_max, 0) as dias_mora_max,
            COALESCE(ch.cheques_cartera, 0) as cheques_cartera,
            COALESCE(ch.cheques_rechazados, 0) as cheques_rechazados,
            COALESCE(ch.pagares, 0) as pagares,
            (COALESCE(ar.facturas_pendiente, 0) + COALESCE(ch.cheques_cartera, 0) + COALESCE(ch.cheques_rechazados, 0) + COALESCE(ch.pagares, 0)) as deuda_total,
            COALESCE(ca.limite_credito, c.credito_limite, 0) as limite_credito,
            COALESCE(ca.saldo_disponible, 0) - {pedidos_abiertos_sql('ca')} as saldo_disponible,
            s.last_numero, s.last_fecha, s.last_total
        FROM customers c
        LEFT JOIN (
            SELECT customer_id,
                   SUM(saldo_pendiente) as facturas_pendiente,
                   SUM(CASE WHEN fecha_vencimiento < CURRENT_DATE THEN saldo_pendiente ELSE 0 END) as monto_vencido,
                   MAX(CASE WHEN fecha_vencimiento < CURRENT_DATE THEN (CURRENT_DATE - fecha_vencimiento) ELSE 0 END) as dias_mora_max
            FROM accounts_receivable
            WHERE estado IN ('pendiente', 'parcial')
            GROUP BY customer_id
        ) ar ON ar.customer_id = c.id
        LEFT JOIN (
            SELECT customer_id,
                   SUM(CASE WHEN tipo = 'cheque' AND estado IN ('cartera', 'depositado') THEN (monto - COALESCE(monto_cobrado, 0)) ELSE 0 END) as cheques_cartera,
                   SUM(CASE WHEN tipo = 'cheque' AND estado = 'rechazado' THEN (monto - COALESCE(monto_cobrado, 0)) ELSE 0 END) as cheques_rechazados,
                   SUM(CASE WHEN tipo = 'pagare' AND estado IN ('cartera', 'depositado', 'rechazado') THEN (monto - COALESCE(monto_cobrado, 0)) ELSE 0 END) as pagares
            FROM checks
            GROUP BY customer_id
        ) ch ON ch.customer_id = c.id
        LEFT JOIN credit_accounts ca ON ca.customer_id = c.id
        LEFT JOIN LATERAL (
            SELECT numero as last_numero, fecha as last_fecha, total as last_total
            FROM sales
            WHERE customer_id = c.id AND company_id = :company_id
            ORDER BY fecha DESC LIMIT 1
        ) s ON true
        WHERE c.company_id = :company_id {search_filter}
        {filtro}
        ORDER BY deuda_total DESC
        LIMIT :limit OFFSET :offset
    """)

    res = await db.execute(query, params)
    rows = res.fetchall()

    # Total summary KPIs across company
    summary_query = text("""
        SELECT 
            COALESCE(SUM(saldo_pendiente), 0) as total_facturas_pendiente,
            COALESCE(SUM(CASE WHEN fecha_vencimiento < CURRENT_DATE THEN saldo_pendiente ELSE 0 END), 0) as total_monto_vencido
        FROM accounts_receivable WHERE company_id = :company_id AND estado IN ('pendiente', 'parcial')
    """)
    sum_res = await db.execute(summary_query, {"company_id": cid})
    sum_row = sum_res.fetchone()

    checks_summary = text("""
        SELECT 
            COALESCE(SUM(CASE WHEN tipo = 'cheque' AND estado IN ('cartera', 'depositado') THEN (monto - COALESCE(monto_cobrado, 0)) ELSE 0 END), 0) as total_cheques_cartera,
            COALESCE(SUM(CASE WHEN tipo = 'cheque' AND estado = 'rechazado' THEN (monto - COALESCE(monto_cobrado, 0)) ELSE 0 END), 0) as total_cheques_rechazados,
            COALESCE(SUM(CASE WHEN tipo = 'pagare' THEN (monto - COALESCE(monto_cobrado, 0)) ELSE 0 END), 0) as total_pagares
        FROM checks WHERE company_id = :company_id
    """)
    ch_res = await db.execute(checks_summary, {"company_id": cid})
    ch_row = ch_res.fetchone()

    facturas_sum = float(sum_row.total_facturas_pendiente) if sum_row else 0.0
    vencidos_sum = float(sum_row.total_monto_vencido) if sum_row else 0.0
    cartera_sum = float(ch_row.total_cheques_cartera) if ch_row else 0.0
    rechazados_sum = float(ch_row.total_cheques_rechazados) if ch_row else 0.0
    pagares_sum = float(ch_row.total_pagares) if ch_row else 0.0
    grand_total_debt = facturas_sum + cartera_sum + rechazados_sum + pagares_sum

    formatted_items = []
    for r in rows:
        f_p = float(r.facturas_pendiente)
        c_c = float(r.cheques_cartera)
        c_r = float(r.cheques_rechazados)
        p_g = float(r.pagares)
        d_tot = float(r.deuda_total)
        formatted_items.append({
            "customer_id": str(r.customer_id),
            "razon_social": r.razon_social,
            "ruc": r.ruc,
            "telefono": r.telefono,
            "facturas_pendiente": f_p,
            "monto_vencido": float(r.monto_vencido),
            "dias_mora_max": int(r.dias_mora_max),
            "cheques_cartera": c_c,
            "cheques_rechazados": c_r,
            "pagares": p_g,
            "deuda_total_consolidada": d_tot,
            "limite_credito": float(r.limite_credito),
            "saldo_disponible": float(r.saldo_disponible),
            "ultima_compra": {
                "numero": r.last_numero,
                "fecha": r.last_fecha.isoformat() if r.last_fecha else None,
                "total": float(r.last_total) if r.last_total else None,
            } if r.last_numero else None,
        })

    return {
        "summary": {
            "deuda_total_sistema": grand_total_debt,
            "total_facturas_pendiente": facturas_sum,
            "total_monto_vencido": vencidos_sum,
            "total_cheques_cartera": cartera_sum,
            "total_cheques_rechazados": rechazados_sum,
            "total_pagares": pagares_sum,
        },
        "clientes": formatted_items,
    }


async def get_customer_consolidated_debt(db: AsyncSession, company_id: str, customer_id: str) -> dict | None:
    cid = uuid.UUID(company_id)
    cust_id = uuid.UUID(customer_id)

    customer = await get_customer(db, customer_id)
    if not customer:
        return None

    # Query 4 sources & credit
    query = text(f"""
        SELECT 
            COALESCE(ar.facturas_pendiente, 0) as facturas_pendiente,
            COALESCE(ar.monto_vencido, 0) as monto_vencido,
            COALESCE(ar.dias_mora_max, 0) as dias_mora_max,
            COALESCE(ch.cheques_cartera, 0) as cheques_cartera,
            COALESCE(ch.cheques_rechazados, 0) as cheques_rechazados,
            COALESCE(ch.pagares, 0) as pagares,
            COALESCE(ca.limite_credito, c.credito_limite, 0) as limite_credito,
            COALESCE(ca.saldo_utilizado, c.credito_usado, 0) as saldo_utilizado,
            COALESCE(ca.saldo_disponible, 0) - {pedidos_abiertos_sql('ca')} as saldo_disponible
        FROM customers c
        LEFT JOIN (
            SELECT customer_id,
                   SUM(saldo_pendiente) as facturas_pendiente,
                   SUM(CASE WHEN fecha_vencimiento < CURRENT_DATE THEN saldo_pendiente ELSE 0 END) as monto_vencido,
                   MAX(CASE WHEN fecha_vencimiento < CURRENT_DATE THEN (CURRENT_DATE - fecha_vencimiento) ELSE 0 END) as dias_mora_max
            FROM accounts_receivable
            WHERE estado IN ('pendiente', 'parcial') AND customer_id = :cust_id
            GROUP BY customer_id
        ) ar ON ar.customer_id = c.id
        LEFT JOIN (
            SELECT customer_id,
                   SUM(CASE WHEN tipo = 'cheque' AND estado IN ('cartera', 'depositado') THEN (monto - COALESCE(monto_cobrado, 0)) ELSE 0 END) as cheques_cartera,
                   SUM(CASE WHEN tipo = 'cheque' AND estado = 'rechazado' THEN (monto - COALESCE(monto_cobrado, 0)) ELSE 0 END) as cheques_rechazados,
                   SUM(CASE WHEN tipo = 'pagare' AND estado IN ('cartera', 'depositado', 'rechazado') THEN (monto - COALESCE(monto_cobrado, 0)) ELSE 0 END) as pagares
            FROM checks
            WHERE customer_id = :cust_id
            GROUP BY customer_id
        ) ch ON ch.customer_id = c.id
        LEFT JOIN credit_accounts ca ON ca.customer_id = c.id
        WHERE c.id = :cust_id AND c.company_id = :company_id
    """)

    res = await db.execute(query, {"cust_id": cust_id, "company_id": cid})
    row = res.fetchone()

    # Fetch last purchase
    sales_res = await db.execute(
        text("""
            SELECT numero, fecha, total, estado
            FROM sales
            WHERE customer_id = :cust_id AND company_id = :company_id
            ORDER BY fecha DESC LIMIT 1
        """),
        {"cust_id": cust_id, "company_id": cid},
    )
    last_sale = sales_res.fetchone()

    facturas_p = float(row.facturas_pendiente) if row else 0.0
    monto_v = float(row.monto_vencido) if row else 0.0
    dias_mora = int(row.dias_mora_max) if row else 0
    ch_cartera = float(row.cheques_cartera) if row else 0.0
    ch_rechazados = float(row.cheques_rechazados) if row else 0.0
    pagares = float(row.pagares) if row else 0.0
    deuda_total = facturas_p + ch_cartera + ch_rechazados + pagares

    return {
        "customer_id": str(customer.id),
        "razon_social": customer.razon_social,
        "ruc": customer.ruc,
        "direccion": customer.direccion,
        "telefono": customer.telefono,
        "facturas_pendiente": facturas_p,
        "monto_vencido": monto_v,
        "dias_mora_max": dias_mora,
        "cheques_cartera": ch_cartera,
        "cheques_rechazados": ch_rechazados,
        "pagares": pagares,
        "deuda_total_consolidada": deuda_total,
        "limite_credito": float(row.limite_credito) if row else 0.0,
        "saldo_utilizado": float(row.saldo_utilizado) if row else 0.0,
        "saldo_disponible": float(row.saldo_disponible) if row else 0.0,
        "ultima_compra": {
            "numero": last_sale.numero if last_sale else None,
            "fecha": last_sale.fecha.isoformat() if (last_sale and last_sale.fecha) else None,
            "total": float(last_sale.total) if last_sale else None,
        } if last_sale else None,
    }
