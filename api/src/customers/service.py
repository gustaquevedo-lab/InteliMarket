"""Customer service"""

import re
from datetime import datetime

from sqlalchemy import select, or_, and_, func, not_
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.customers.models import Customer
from api.src.customers.schemas import CustomerCreate, CustomerUpdate




async def get_customer(db: AsyncSession, customer_id: str) -> Customer | None:
    import uuid
    result = await db.execute(select(Customer).where(Customer.id == uuid.UUID(customer_id)))
    return result.scalar_one_or_none()


async def get_customer_by_ruc(db: AsyncSession, company_id: str, ruc: str) -> Customer | None:
    result = await db.execute(
        select(Customer).where(Customer.company_id == company_id, Customer.ruc == ruc)
    )
    return result.scalar_one_or_none()


async def get_customer_by_doc(db: AsyncSession, company_id: str, doc: str) -> Customer | None:
    clean = "".join([c for c in doc.split("-")[0] if c.isdigit()])
    if not clean:
        return None
    result = await db.execute(
        select(Customer).where(
            Customer.company_id == company_id,
            or_(
                Customer.ci == clean,
                Customer.ruc == clean,
                Customer.ruc.like(f"{clean}-%"),
            )
        ).limit(1)
    )
    return result.scalar_one_or_none()


def compute_dv_set(clean: str) -> int:
    suma = 0
    factor = 2
    for i in reversed(clean):
        suma += int(i) * factor
        factor = 2 if factor == 11 else factor + 1
    resto = suma % 11
    return 11 - resto if resto > 1 else 0


def enrich_customer_data(data_dict: dict):
    """Enriquece y normaliza los datos del cliente consultando DNIT y TSJE."""
    import sqlite3
    import os

    raw_doc = data_dict.get("ci") or data_dict.get("ruc") or ""
    clean = "".join([c for c in str(raw_doc).split("-")[0] if c.isdigit()])
    if not clean or len(clean) < 5:
        return

    raw_name = str(data_dict.get("razon_social") or "").strip().upper()
    es_empresa = clean.startswith("80") or any(w in raw_name for w in [" S.A", " S.R.L", " E.A.S", " SOCIEDAD", " LTDA", " CIA", " S.C."])

    dnit_paths = [
        "/home/intellihouse/intelimarket/ruc_dnit.db",
        os.path.expanduser("~/Library/CloudStorage/OneDrive-Personal/Dev/Intelimarket/ruc_dnit.db"),
        "ruc_dnit.db"
    ]
    r_dnit = None
    for p in dnit_paths:
        if os.path.exists(p):
            try:
                with sqlite3.connect(p, timeout=1.0) as con:
                    cur = con.cursor()
                    r_dnit = cur.execute("SELECT ruc, dv, razon_social, estado FROM contribuyentes WHERE ruc = ?", (clean,)).fetchone()
                    if not r_dnit and len(clean) >= 6:
                        sub = clean[:-1]
                        r_sub = cur.execute("SELECT ruc, dv, razon_social, estado FROM contribuyentes WHERE ruc = ?", (sub,)).fetchone()
                        if r_sub and str(r_sub[1]) == clean[-1]:
                            r_dnit = r_sub
                            clean = sub
            except Exception:
                pass
            break

    if es_empresa:
        data_dict["tipo_persona"] = "juridica"
        data_dict["tipo"] = "contribuyente"
        data_dict["ci"] = None
        if r_dnit:
            data_dict["ruc"] = f"{r_dnit[0]}-{r_dnit[1]}"
            data_dict["razon_social"] = r_dnit[2]
        else:
            dv = compute_dv_set(clean)
            data_dict["ruc"] = f"{clean}-{dv}"
            if not data_dict.get("razon_social"):
                data_dict["razon_social"] = raw_name
    else:
        data_dict["tipo_persona"] = "fisica"
        data_dict["ci"] = clean
        if r_dnit:
            data_dict["tipo"] = "contribuyente"
            data_dict["ruc"] = f"{r_dnit[0]}-{r_dnit[1]}"
            if not data_dict.get("razon_social") or data_dict["razon_social"].strip().upper() in ("CLIENTE", "CONSUMIDOR FINAL", ""):
                data_dict["razon_social"] = r_dnit[2]
        else:
            data_dict["tipo"] = "consumidor_final"
            dv = compute_dv_set(clean)
            data_dict["ruc"] = f"{clean}-{dv}"
            if not data_dict.get("razon_social") or data_dict["razon_social"].strip().upper() in ("CLIENTE", "CONSUMIDOR FINAL", ""):
                padron_paths = [
                    "/home/intellihouse/intelimarket/padron.db",
                    os.path.expanduser("~/Library/CloudStorage/OneDrive-Personal/Dev/Bingo30k/padron.db"),
                    "padron.db"
                ]
                for pp in padron_paths:
                    if os.path.exists(pp):
                        try:
                            with sqlite3.connect(pp, timeout=1.0) as con_p:
                                r_p = con_p.cursor().execute("SELECT nombre, apellido FROM electors WHERE ci = ?", (clean,)).fetchone()
                                if r_p:
                                    data_dict["razon_social"] = f"{r_p[0]} {r_p[1]}".strip().upper()
                        except Exception:
                            pass
                        break


VALID_WA_MOBILE_SQL_REGEX = (
    r"^(5959[6-9][0-9]{7}|5950+9[6-9][0-9]{7}|0?9[6-9][0-9]{7}"
    r"|55[1-9][1-9]9?[0-9]{8}|59555[1-9][1-9]9?[0-9]{8}|595679[0-9]{8}"
    r"|549?[1-9][0-9]{9,10})$"
)


def normalize_whatsapp_phone_e164(raw_phone: str | None) -> str | None:
    """Normaliza teléfonos móviles PY/BR/AR de frontera (corrigiendo prefijos 59509, 97x, 59555 y 595679) y descarta RUCs/líneas fijas/ceros."""
    digits = re.sub(r"\D", "", str(raw_phone or ""))
    if not digits:
        return None
    if re.match(r"^5959[6-9][0-9]{7}$", digits):
        return digits
    m_py_zero = re.match(r"^5950+(9[6-9][0-9]{7})$", digits)
    if m_py_zero:
        return "595" + m_py_zero.group(1)
    m_py_local = re.match(r"^0?(9[6-9][0-9]{7})$", digits)
    if m_py_local:
        return "595" + m_py_local.group(1)
    if re.match(r"^55[1-9][1-9]9?[0-9]{8}$", digits):
        return digits
    m_br_dup = re.match(r"^595(55[1-9][1-9]9?[0-9]{8})$", digits)
    if m_br_dup:
        return m_br_dup.group(1)
    m_br_ms = re.match(r"^595(679[0-9]{8})$", digits)
    if m_br_ms:
        return "55" + m_br_ms.group(1)
    if re.match(r"^549?[1-9][0-9]{9,10}$", digits):
        return digits
    return None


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
    country: str | None = None,
    extra_club_only: bool = False,
    has_offers_only: bool = False,
    without_active_offers: bool = False,
    exclude_recent_offer_days: int | None = None,
    whatsapp_only: bool = False,
    sin_whatsapp: bool = False,
    inactivos_dias: int | None = None,
    archetype: str | None = None,
    sort_by: str | None = None,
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

    # Filtro por País / Idioma
    if country == "brasil":
        query = query.where(or_(Customer.idioma == "pt", Customer.telefono.like("+55%")))
    elif country == "paraguay":
        query = query.where(and_(or_(Customer.idioma != "pt", Customer.idioma.is_(None)), not_(Customer.telefono.like("+55%"))))

    # Filtro de Socios ExtraClub
    if extra_club_only:
        query = query.where(and_(Customer.extra_club_numero.isnot(None), Customer.extra_club_numero != ""))

    # Filtro por Arquetipo conductual
    if archetype:
        query = query.where(Customer.arquetipo == archetype)

    # Filtro por WhatsApp activo / descartados (exigiendo formato móvil real PY/BR/AR, excluyendo RUCs, fijos y ceros)
    clean_phone_digits = func.regexp_replace(func.coalesce(Customer.telefono, ""), r"\D", "", "g")
    if whatsapp_only:
        query = query.where(
            and_(
                Customer.whatsapp_valido.isnot(False),
                clean_phone_digits.op("~")(VALID_WA_MOBILE_SQL_REGEX),
            )
        )
    elif sin_whatsapp:
        query = query.where(
            or_(
                Customer.whatsapp_valido.is_(False),
                not_(clean_phone_digits.op("~")(VALID_WA_MOBILE_SQL_REGEX)),
            )
        )

    # Filtro por Inactividad en compras (clientes con historial que no compran hace >= X días)
    if inactivos_dias and inactivos_dias > 0:
        from datetime import timedelta, timezone
        from api.src.sales.models import Sale
        cutoff_dt = datetime.now(timezone.utc) - timedelta(days=inactivos_dias)
        active_recent_subq = select(Sale.customer_id).where(
            Sale.company_id == company_id,
            Sale.customer_id.isnot(None),
            Sale.estado.in_(["confirmado", "completado", "completada"]),
            func.coalesce(Sale.fecha, Sale.created_at) >= cutoff_dt,
        ).distinct()
        ever_bought_subq = select(Sale.customer_id).where(
            Sale.company_id == company_id,
            Sale.customer_id.isnot(None),
            Sale.estado.in_(["confirmado", "completado", "completada"]),
        ).distinct()
        query = query.where(
            Customer.id.in_(ever_bought_subq),
            not_(Customer.id.in_(active_recent_subq)),
        )

    # Filtro de Clientes con ofertas activas en caja (o inverso: sin ofertas vigentes)
    if has_offers_only or without_active_offers:
        from api.src.marketing.models import CustomerOffer
        from datetime import timezone
        now_utc = datetime.now(timezone.utc)
        offers_subq = select(CustomerOffer.customer_id).where(
            CustomerOffer.company_id == company_id,
            CustomerOffer.customer_id.isnot(None),
            CustomerOffer.usado.is_(False),
            or_(CustomerOffer.valido_hasta.is_(None), CustomerOffer.valido_hasta >= now_utc),
        ).distinct()
        if has_offers_only:
            query = query.where(Customer.id.in_(offers_subq))
        elif without_active_offers:
            query = query.where(not_(Customer.id.in_(offers_subq)))

    # Filtro anti-repetición: excluir clientes que recibieron ofertas o plantillas en los últimos N días
    if exclude_recent_offer_days and exclude_recent_offer_days > 0:
        from datetime import timedelta, timezone
        from api.src.marketing.models import CustomerOffer
        from api.src.whatsapp.models import WhatsAppMessage, WhatsAppConversation, MessageDirection, MessageStatus

        cutoff_recent = datetime.now(timezone.utc) - timedelta(days=int(exclude_recent_offer_days))
        recent_offers_subq = select(CustomerOffer.customer_id).where(
            CustomerOffer.company_id == company_id,
            CustomerOffer.customer_id.isnot(None),
            func.coalesce(CustomerOffer.valido_desde, CustomerOffer.created_at) >= cutoff_recent,
        ).distinct()
        query = query.where(not_(Customer.id.in_(recent_offers_subq)))

        wa_recent_rows = (
            await db.execute(
                select(WhatsAppConversation.contact_phone)
                .join(WhatsAppMessage, WhatsAppMessage.conversation_id == WhatsAppConversation.id)
                .where(
                    WhatsAppMessage.direction == MessageDirection.outbound,
                    WhatsAppMessage.status != MessageStatus.failed,
                    WhatsAppMessage.created_at >= cutoff_recent,
                    or_(
                        WhatsAppMessage.sender_name == "Campaña Te Extrañamos",
                        WhatsAppMessage.content.ilike("[Plantilla %"),
                    ),
                )
                .distinct()
            )
        ).scalars().all()
        recent_tails = list({
            re.sub(r"\D", "", str(ph or ""))[-8:]
            for ph in wa_recent_rows
            if len(re.sub(r"\D", "", str(ph or ""))) >= 8
        })
        if recent_tails:
            cust_phone_tail = func.right(
                func.regexp_replace(func.coalesce(Customer.telefono, ""), r"\D", "", "g"),
                8,
            )
            query = query.where(not_(cust_phone_tail.in_(recent_tails)))

    if updated_since is not None:
        query = query.where(Customer.updated_at >= updated_since).order_by(Customer.updated_at.asc())
    elif sort_by in ("gasto", "compras"):
        from api.src.sales.models import Sale
        sales_agg = (
            select(
                Sale.customer_id.label("cid"),
                func.coalesce(func.sum(Sale.total), 0).label("total_gasto"),
                func.count(Sale.id).label("total_compras"),
            )
            .where(
                Sale.company_id == company_id,
                Sale.customer_id.isnot(None),
                Sale.estado.in_(["confirmado", "completado", "completada"]),
            )
            .group_by(Sale.customer_id)
            .subquery()
        )
        query = query.outerjoin(sales_agg, Customer.id == sales_agg.c.cid)
        order_col = sales_agg.c.total_gasto if sort_by == "gasto" else sales_agg.c.total_compras
        query = query.order_by(order_col.desc().nulls_last(), Customer.razon_social.asc().nulls_last())
    else:
        query = query.order_by(Customer.razon_social.asc().nulls_last())
    query = query.limit(limit).offset(offset)
    result = await db.execute(query)
    customers = list(result.scalars().all())

    if customers:
        from api.src.accounts_receivable.models import Account
        debt_q = await db.execute(
            select(
                Account.customer_id,
                func.coalesce(func.sum(Account.saldo_pendiente), 0),
            )
            .where(
                Account.company_id == company_id,
                Account.saldo_pendiente > 0,
                Account.estado != "pagado",
            )
            .group_by(Account.customer_id)
        )
        debt_map = {row[0]: float(row[1] or 0) for row in debt_q.fetchall()}
        for c in customers:
            setattr(c, "saldo_deuda", debt_map.get(c.id, 0.0))

    return customers


async def create_customer(db: AsyncSession, data: CustomerCreate) -> Customer:
    data_dict = data.model_dump()
    enrich_customer_data(data_dict)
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


async def delete_customer(db: AsyncSession, customer_id: str) -> bool:
    customer = await get_customer(db, customer_id)
    if not customer:
        return False
    from api.src.credit_accounts.models import CreditAccount
    from sqlalchemy import delete
    await db.execute(delete(CreditAccount).where(CreditAccount.customer_id == customer.id))
    await db.delete(customer)
    await db.flush()
    return True

