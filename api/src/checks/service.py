"""Checks/pagares service"""

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, timezone, date
from decimal import Decimal
import uuid

from api.src.checks.models import Check, CheckEvent, ChequeAuthorization
from api.src.checks.schemas import (
    CheckCreate, CheckChangeStatus, CheckReplace, ChequeAuthorizationCreate,
)

TRANSICIONES_VALIDAS = {
    "cartera": {"depositado", "rechazado"},
    "depositado": {"acreditado", "rechazado"},
}


async def pide_autorizacion(db: AsyncSession, company_id, customer_id, monto) -> bool:
    """Reglas 05-07 / 02-15 (GESTION sub_82f1b0): el cheque a plazo necesita autorización previa cuando la deuda del
    cliente más el cheque pasa su límite. Al cliente tipo L no se le pide. Solo en empresas con control estricto."""
    from api.src.sales_orders import permisos
    if not await permisos.regla_empresa(db, company_id, permisos.CONTROL_ESTRICTO):
        return False
    r = (await db.execute(text("""
        SELECT upper(trim(COALESCE(tipo_credito, 'N'))) AS tipo, COALESCE(limite_credito, 0) AS limite, COALESCE(saldo_utilizado, 0) AS deuda
        FROM credit_accounts WHERE company_id = :c AND customer_id = :k LIMIT 1"""),
        {"c": str(company_id), "k": str(customer_id)})).first()
    if r is None:
        return True
    return r.tipo != "L" and Decimal(r.deuda) + Decimal(str(monto)) > Decimal(r.limite)


async def buscar_autorizacion(db: AsyncSession, company_id, customer_id, numero: str | None) -> ChequeAuthorization | None:
    return (await db.execute(
        select(ChequeAuthorization).where(
            ChequeAuthorization.company_id == uuid.UUID(str(company_id)),
            ChequeAuthorization.customer_id == uuid.UUID(str(customer_id)),
            ChequeAuthorization.numero == (numero or "").strip(),
            ChequeAuthorization.estado == "pendiente",
        ).order_by(ChequeAuthorization.created_at.desc()).limit(1).with_for_update()
    )).scalar_one_or_none()


async def exigir_autorizacion(db: AsyncSession, company_id, customer_id, numero: str | None, monto) -> ChequeAuthorization | None:
    """La autorización que cubre este cheque a plazo, o None si no hace falta. ValueError si falta o es por menos."""
    if not await pide_autorizacion(db, company_id, customer_id, monto):
        return None
    auth = await buscar_autorizacion(db, company_id, customer_id, numero)
    n = (numero or "").strip() or "sin número"
    if auth is None:
        raise ValueError(f"El cliente supera su límite de crédito y el cheque {n} no está autorizado. "
                         "Pedí la autorización en Créditos, con el número y el monto del cheque.")
    if Decimal(str(monto)) > Decimal(str(auth.monto)):
        raise ValueError(f"El cheque {n} está autorizado por Gs. {int(auth.monto):,} y se cargó por Gs. {int(monto):,}".replace(",", "."))
    return auth


async def create_cheque_authorization(
    db: AsyncSession, company_id: str, data: ChequeAuthorizationCreate, user_id: str
) -> ChequeAuthorization:
    numero = (data.numero or "").strip()
    if not numero:
        raise ValueError("El número de cheque es obligatorio")
    if Decimal(str(data.monto or 0)) <= 0:
        raise ValueError("El monto de la autorización debe ser mayor a 0")
    ya = (await db.execute(text("""
        SELECT 'ya está autorizado y sin usar' FROM cheque_authorizations
        WHERE company_id = :c AND customer_id = :k AND numero = :n AND estado = 'pendiente'
        UNION ALL
        SELECT 'ya fue recibido' FROM checks
        WHERE company_id = :c AND customer_id = :k AND tipo = 'cheque' AND estado <> 'anulado' AND ltrim(numero, '0') = ltrim(:n, '0')
        LIMIT 1"""), {"c": str(company_id), "k": str(data.customer_id), "n": numero})).scalar()
    if ya:
        raise ValueError(f"El cheque {numero} de este cliente {ya}")
    auth = ChequeAuthorization(
        company_id=uuid.UUID(str(company_id)),
        customer_id=data.customer_id,
        numero=numero,
        banco=data.banco,
        monto=Decimal(str(data.monto)),
        fecha_cheque=data.fecha_cheque,
        fecha_vencimiento=data.fecha_vencimiento,
        estado="pendiente",
        autorizado_por=uuid.UUID(str(user_id)),
        observaciones=data.observaciones,
    )
    db.add(auth)
    await db.commit()
    await db.refresh(auth)
    return auth


async def list_cheque_authorizations(
    db: AsyncSession, company_id: str, customer_id: str | None = None, estado: str | None = None
) -> list[dict]:
    where = ["ca.company_id = :cid"]
    params: dict = {"cid": uuid.UUID(str(company_id))}
    if customer_id:
        where.append("ca.customer_id = :cust_id")
        params["cust_id"] = uuid.UUID(str(customer_id))
    if estado:
        where.append("ca.estado = :estado")
        params["estado"] = estado
    res = await db.execute(
        text(f"""
            SELECT ca.*, c.razon_social AS customer_name
            FROM cheque_authorizations ca
            LEFT JOIN customers c ON c.id = ca.customer_id
            WHERE {' AND '.join(where)}
            ORDER BY ca.created_at DESC
            LIMIT 200
        """),
        params,
    )
    return [dict(r._mapping) for r in res.fetchall()]


async def cancel_cheque_authorization(
    db: AsyncSession, company_id: str, auth_id: str
) -> dict:
    res = await db.execute(
        select(ChequeAuthorization).where(
            ChequeAuthorization.id == uuid.UUID(str(auth_id)),
            ChequeAuthorization.company_id == uuid.UUID(str(company_id)),
        )
    )
    auth = res.scalar_one_or_none()
    if not auth:
        return {"error": "Autorización no encontrada", "status": 404}
    if auth.estado != "pendiente":
        return {"error": "No se puede anular una autorización ya ingresada o anulada", "status": 400}
    auth.estado = "anulado"
    await db.commit()
    return {"success": True, "id": str(auth.id)}


async def record_check(
    db: AsyncSession,
    data: CheckCreate,
    require_authorization: bool = False,
    exception_by: uuid.UUID | None = None,
    exception_motivo: str | None = None,
) -> Check:
    """Crea el cheque/pagare y su primer evento SIN comitear — para uso desde
    otro flujo (ej. sales.service.add_payment) que maneja su propio commit
    atomico. create_check() (uso directo via router) le agrega el commit.

    Regla 02-15: cuando require_authorization=True y tipo='cheque', exige
    una ChequeAuthorization pendiente con el mismo cliente, número y monto
    exacto (o una excepción explícita y auditada)."""
    auth = None
    event_motivo = None
    obs = data.observaciones
    if require_authorization and (data.tipo or "cheque").strip().lower() == "cheque":
        from api.src.sales_orders import permisos
        auth = await buscar_autorizacion(db, data.company_id, data.customer_id, data.numero)
        cubre = auth is not None and Decimal(str(auth.monto)) >= Decimal(str(data.monto))
        # con control estricto solo el cheque a plazo del cliente pasado de su limite la necesita (05-07)
        if not cubre and await permisos.regla_empresa(db, data.company_id, permisos.CONTROL_ESTRICTO):
            a_plazo = data.fecha_vencimiento > (data.fecha_emision or data.fecha_vencimiento)
            if not (a_plazo and await pide_autorizacion(db, data.company_id, data.customer_id, data.monto)):
                auth, cubre = None, True
        if not cubre:
            if exception_by and exception_motivo:
                nota = f"Excepción sin autorización previa ({exception_by}): {exception_motivo}"
                event_motivo = nota
                obs = f"{obs} | {nota}" if obs else nota
                auth = None
            else:
                raise ValueError(
                    "El cheque requiere autorización previa por el mismo cliente, número y monto"
                )

    check = Check(
        company_id=data.company_id,
        customer_id=data.customer_id,
        tipo=data.tipo,
        numero=(data.numero or "").strip(),
        banco=data.banco,
        titular=data.titular,
        monto=data.monto,
        moneda=data.moneda,
        fecha_emision=data.fecha_emision,
        fecha_vencimiento=data.fecha_vencimiento,
        payment_id=data.payment_id,
        accounts_receivable_id=data.accounts_receivable_id,
        observaciones=obs,
        estado="cartera",
    )
    db.add(check)
    await db.flush()
    if auth is not None:
        auth.estado = "usado"
        auth.check_id = check.id
        auth.used_at = datetime.now(timezone.utc)
        event_motivo = f"Autorización previa {auth.id}"
    db.add(CheckEvent(check_id=check.id, estado_anterior=None, estado_nuevo="cartera", motivo=event_motivo, user_id=exception_by))
    await db.flush()
    return check


async def create_check(
    db: AsyncSession,
    data: CheckCreate,
    require_authorization: bool = False,
    exception_by: uuid.UUID | None = None,
    exception_motivo: str | None = None,
) -> Check:
    check = await record_check(
        db, data,
        require_authorization=require_authorization,
        exception_by=exception_by,
        exception_motivo=exception_motivo,
    )
    await db.commit()
    await db.refresh(check)
    return check


async def get_check(db: AsyncSession, check_id: str) -> Check | None:
    result = await db.execute(select(Check).where(Check.id == uuid.UUID(check_id)))
    return result.scalar_one_or_none()


HOY = "(now() AT TIME ZONE 'America/Asuncion')::date"


async def _vigentes(db: AsyncSession, company_id: str, t: str = "") -> str:
    from api.src.sales_orders.permisos import CONTROL_ESTRICTO, regla_empresa
    desde = f"{t}fecha_vencimiento >= '2026-01-01'"
    # lo que todavia se debe se muestra aunque venciera antes
    return f"({desde} OR {t}estado IN ('cartera', 'depositado', 'rechazado'))" if await regla_empresa(db, company_id, CONTROL_ESTRICTO) else desde


async def list_checks(
    db: AsyncSession,
    company_id: str,
    customer_id: str | None = None,
    estado: str | None = None,
    tipo: str | None = None,
    search: str | None = None,
    vigente_only: bool = False,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    where_clauses = ["ch.company_id = :cid"]
    params: dict = {"cid": uuid.UUID(company_id), "limit": limit, "offset": offset}

    if customer_id:
        where_clauses.append("ch.customer_id = :cust_id")
        params["cust_id"] = uuid.UUID(customer_id)
    if estado:
        where_clauses.append("ch.estado = :estado")
        params["estado"] = estado
    if tipo:
        where_clauses.append("ch.tipo = :tipo")
        params["tipo"] = tipo
    if vigente_only:
        where_clauses.append(await _vigentes(db, company_id, "ch."))
    if fecha_desde:
        where_clauses.append("ch.fecha_vencimiento >= :f_desde")
        params["f_desde"] = fecha_desde
    if fecha_hasta:
        where_clauses.append("ch.fecha_vencimiento <= :f_hasta")
        params["f_hasta"] = fecha_hasta
    if search:
        where_clauses.append(
            "(ch.numero ILIKE :search OR ch.banco ILIKE :search OR ch.titular ILIKE :search "
            "OR c.razon_social ILIKE :search OR c.ruc ILIKE :search OR ch.observaciones ILIKE :search)"
        )
        params["search"] = f"%{search}%"

    where_stmt = " AND ".join(where_clauses)

    query = text(f"""
        SELECT 
            ch.id, ch.company_id, ch.customer_id, c.razon_social as customer_name, c.ruc as customer_ruc,
            ch.tipo, ch.numero, ch.banco, ch.titular, ch.monto, ch.moneda,
            ch.fecha_emision, ch.fecha_vencimiento, ch.payment_id, ch.accounts_receivable_id,
            ch.reemplaza_check_id, ch.es_diferido, ch.plaza, ch.monto_cobrado, ch.bank_deposit_id, ch.estado, ch.observaciones, ch.created_at, ch.updated_at,
            CASE 
                WHEN ch.fecha_vencimiento IS NOT NULL AND ch.fecha_vencimiento < {HOY} THEN ({HOY} - ch.fecha_vencimiento)::int 
                ELSE 0 
            END as dias_vencido,
            CASE 
                WHEN ch.fecha_vencimiento > {HOY} THEN (ch.fecha_vencimiento - {HOY})::int 
                ELSE 0 
            END as dias_para_cobro
        FROM checks ch
        LEFT JOIN customers c ON c.id = ch.customer_id
        WHERE {where_stmt}
        ORDER BY 
            CASE WHEN ch.estado = 'rechazado' THEN 0 WHEN ch.estado = 'cartera' THEN 1 WHEN ch.estado = 'depositado' THEN 2 ELSE 3 END ASC,
            ch.fecha_vencimiento ASC,
            ch.created_at DESC
        LIMIT :limit OFFSET :offset
    """)
    res = await db.execute(query, params)
    rows = res.fetchall()
    return [dict(r._mapping) for r in rows]


async def get_checks_summary(db: AsyncSession, company_id: str, vigente_only: bool = False, fecha_desde: date | None = None, fecha_hasta: date | None = None) -> dict:
    where_extra = ""
    params: dict = {"cid": uuid.UUID(company_id)}
    from api.src.sales_orders.permisos import CONTROL_ESTRICTO, regla_empresa
    vencido = "tipo = 'pagare' AND estado = 'rechazado'"
    if await regla_empresa(db, company_id, CONTROL_ESTRICTO):  # el pagaré no se rechaza: queda en cartera y vence (05-13)
        vencido = f"tipo = 'pagare' AND estado IN ('cartera', 'rechazado') AND fecha_vencimiento < {HOY}"
    if vigente_only:
        where_extra += " AND " + await _vigentes(db, company_id)
    if fecha_desde:
        where_extra += " AND fecha_vencimiento >= :f_desde"
        params["f_desde"] = fecha_desde
    if fecha_hasta:
        where_extra += " AND fecha_vencimiento <= :f_hasta"
        params["f_hasta"] = fecha_hasta

    query = text(f"""
        SELECT 
            COUNT(id) as total_documentos,
            
            -- Cartera (Custodia)
            COALESCE(SUM(CASE WHEN tipo = 'cheque' AND estado = 'cartera' THEN (monto - COALESCE(monto_cobrado, 0)) ELSE 0 END), 0) as total_cartera,
            COALESCE(COUNT(CASE WHEN tipo = 'cheque' AND estado = 'cartera' THEN id END), 0) as cant_cartera,
            COALESCE(SUM(CASE WHEN tipo = 'cheque' AND estado = 'cartera' AND fecha_vencimiento <= CURRENT_DATE THEN (monto - COALESCE(monto_cobrado, 0)) ELSE 0 END), 0) as total_cartera_al_dia,
            COALESCE(SUM(CASE WHEN tipo = 'cheque' AND estado = 'cartera' AND fecha_vencimiento > CURRENT_DATE THEN (monto - COALESCE(monto_cobrado, 0)) ELSE 0 END), 0) as total_cartera_diferido,
            
            -- Depositados (En Clearing Bancario)
            COALESCE(SUM(CASE WHEN tipo = 'cheque' AND estado = 'depositado' THEN monto ELSE 0 END), 0) as total_depositado,
            COALESCE(COUNT(CASE WHEN tipo = 'cheque' AND estado = 'depositado' THEN id END), 0) as cant_depositado,
            
            -- Acreditados (Fondos Cobrados)
            COALESCE(SUM(CASE WHEN tipo = 'cheque' AND estado = 'acreditado' THEN monto ELSE 0 END), 0) as total_acreditado,
            COALESCE(COUNT(CASE WHEN tipo = 'cheque' AND estado = 'acreditado' THEN id END), 0) as cant_acreditado,
            
            -- Rechazados (Riesgo y Deuda Reabierta)
            COALESCE(SUM(CASE WHEN tipo = 'cheque' AND estado = 'rechazado' THEN (monto - COALESCE(monto_cobrado, 0)) ELSE 0 END), 0) as total_rechazado,
            COALESCE(COUNT(CASE WHEN tipo = 'cheque' AND estado = 'rechazado' THEN id END), 0) as cant_rechazado,
            
            -- Pagarés
            COALESCE(SUM(CASE WHEN tipo = 'pagare' AND estado IN ('cartera', 'depositado') THEN (monto - COALESCE(monto_cobrado, 0)) ELSE 0 END), 0) as total_pagares_activos,
            COALESCE(COUNT(CASE WHEN tipo = 'pagare' AND estado IN ('cartera', 'depositado') THEN id END), 0) as cant_pagares_activos,
            COALESCE(SUM(CASE WHEN {vencido} THEN (monto - COALESCE(monto_cobrado, 0)) ELSE 0 END), 0) as total_pagares_vencidos,
            COALESCE(COUNT(CASE WHEN {vencido} THEN id END), 0) as cant_pagares_vencidos,
            COALESCE(SUM(CASE WHEN tipo = 'pagare' THEN monto ELSE 0 END), 0) as total_pagares_historico
        FROM checks
        WHERE company_id = :cid {where_extra}
    """)
    res = await db.execute(query, params)
    r = res.fetchone()
    return {
        "total_documentos": int(r.total_documentos or 0),
        "total_cartera": float(r.total_cartera or 0),
        "cant_cartera": int(r.cant_cartera or 0),
        "total_cartera_al_dia": float(r.total_cartera_al_dia or 0),
        "total_cartera_diferido": float(r.total_cartera_diferido or 0),
        "total_depositado": float(r.total_depositado or 0),
        "cant_depositado": int(r.cant_depositado or 0),
        "total_acreditado": float(r.total_acreditado or 0),
        "cant_acreditado": int(r.cant_acreditado or 0),
        "total_rechazado": float(r.total_rechazado or 0),
        "cant_rechazado": int(r.cant_rechazado or 0),
        "total_pagares_activos": float(r.total_pagares_activos or 0),
        "cant_pagares_activos": int(r.cant_pagares_activos or 0),
        "total_pagares_vencidos": float(r.total_pagares_vencidos or 0),
        "cant_pagares_vencidos": int(r.cant_pagares_vencidos or 0),
        "total_pagares": float(r.total_pagares_activos or 0),
    }

async def get_cartera(db: AsyncSession, company_id: str, dias: int = 30) -> list[dict]:
    """Cheques/pagares en cartera o depositados con vencimiento dentro de `dias`
    — reemplaza la consulta de 4 fuentes separadas del legacy (Credito/selchckcli.asp)
    por una sola vista."""
    query = text("""
        SELECT ch.*, c.razon_social as customer_name
        FROM checks ch
        LEFT JOIN customers c ON c.id = ch.customer_id
        WHERE ch.company_id = :company_id
        AND ch.estado IN ('cartera', 'depositado')
        AND ch.fecha_vencimiento <= CURRENT_DATE + make_interval(days => :dias)
        ORDER BY ch.fecha_vencimiento ASC
    """)
    result = await db.execute(query, {"company_id": company_id, "dias": dias})
    return [dict(row._mapping) for row in result.fetchall()]


async def _reverse_payment_effects(db: AsyncSession, company_id: str, check: Check) -> None:
    """Al rechazar un cheque/pagare que ya habia saldado (total o parcial) una
    cuenta por cobrar, hay que reabrirla — y reabrir el credito consumido si
    la venta original era a credito. Espejo de accounts_receivable.service
    ::apply_payment_to_receivable, pero en reversa."""
    if not check.accounts_receivable_id:
        return

    result = await db.execute(
        text("SELECT sale_id, saldo_pendiente FROM accounts_receivable WHERE id = :id"),
        {"id": check.accounts_receivable_id},
    )
    ar_row = result.fetchone()
    if not ar_row:
        return

    await db.execute(
        text("""
            UPDATE accounts_receivable
            SET saldo_pendiente = saldo_pendiente + :monto, estado = 'pendiente'
            WHERE id = :id
        """),
        {"monto": float(check.monto), "id": check.accounts_receivable_id},
    )

    if ar_row.sale_id:
        from api.src.sales.models import Sale
        sale_result = await db.execute(select(Sale).where(Sale.id == ar_row.sale_id))
        sale = sale_result.scalar_one_or_none()
        if sale:
            sale.total_pagado = max(Decimal("0"), (sale.total_pagado or Decimal("0")) - check.monto)
            sale.saldo = sale.total - sale.total_pagado
            sale.estado = "parcial" if sale.total_pagado > 0 else "pendiente"
            sale.updated_at = datetime.now(timezone.utc)

    from api.src.credit_accounts.models import CreditAccount, CreditMovement
    cred_result = await db.execute(
        select(CreditAccount).where(
            CreditAccount.company_id == company_id, CreditAccount.customer_id == check.customer_id,
        )
    )
    account = cred_result.scalar_one_or_none()
    if account:
        saldo_anterior = Decimal(str(account.saldo_utilizado))
        account.saldo_utilizado += check.monto
        account.saldo_disponible -= check.monto
        db.add(CreditMovement(
            company_id=company_id, credit_account_id=account.id, customer_id=check.customer_id,
            tipo="ajuste", monto=check.monto, saldo_anterior=saldo_anterior, saldo_nuevo=account.saldo_utilizado,
            referencia_type="check_rechazado", referencia_id=check.id,
            observaciones=f"Reversa por rechazo de {check.tipo} {check.numero}",
        ))


async def change_check_status(db: AsyncSession, check_id: str, data: CheckChangeStatus) -> Check | None:
    check = await get_check(db, check_id)
    if not check:
        return None

    from api.src.sales_orders.permisos import CONTROL_ESTRICTO, regla_empresa
    if data.estado in ("rechazado", "depositado") and await regla_empresa(db, check.company_id, CONTROL_ESTRICTO):
        if data.estado == "depositado":
            raise ValueError("Los cheques se depositan desde Tesorería, con su boleta")
        # el cheque devuelto queda como deuda propia; la factura que pago no se reabre (05-11)
        from api.src.accounts_receivable.service import bounce_client_cheque
        res = await bounce_client_cheque(db, str(check.company_id), check_id, data.motivo or "", str(data.user_id) if data.user_id else None)
        if res.get("error"):
            raise ValueError(res["error"])
        await db.refresh(check)
        return check

    validas = TRANSICIONES_VALIDAS.get(check.estado, set())
    if data.estado not in validas:
        return None

    estado_anterior = check.estado
    check.estado = data.estado
    check.updated_at = datetime.now(timezone.utc)
    if data.motivo:
        check.observaciones = f"{check.observaciones or ''}\n[{data.estado}] {data.motivo}".strip()

    if data.estado == "rechazado":
        await _reverse_payment_effects(db, str(check.company_id), check)

    evento = CheckEvent(
        check_id=check.id, estado_anterior=estado_anterior, estado_nuevo=data.estado,
        motivo=data.motivo, user_id=data.user_id,
    )
    db.add(evento)
    if data.estado == "rechazado":
        from api.src.integrated_finance import libro
        if await libro.libro_activo(db, check.company_id):
            await db.flush()
            await libro.asentar_cheque_rechazado(db, evento.id)
    await db.commit()
    await db.refresh(check)
    return check


async def replace_check(db: AsyncSession, check_id: str, data: CheckReplace) -> Check | None:
    original = await get_check(db, check_id)
    if not original or original.estado != "rechazado":
        return None

    nuevo = Check(
        company_id=original.company_id,
        customer_id=original.customer_id,
        tipo=original.tipo,
        numero=data.numero,
        banco=data.banco or original.banco,
        titular=data.titular or original.titular,
        monto=original.monto,
        moneda=original.moneda,
        fecha_vencimiento=data.fecha_vencimiento,
        payment_id=original.payment_id,
        accounts_receivable_id=original.accounts_receivable_id,
        reemplaza_check_id=original.id,
        estado="cartera",
        observaciones=f"Reemplaza a {original.tipo} {original.numero} (rechazado)",
    )
    db.add(nuevo)

    original.estado = "reemplazado"
    original.updated_at = datetime.now(timezone.utc)

    await db.flush()
    db.add(CheckEvent(check_id=nuevo.id, estado_anterior=None, estado_nuevo="cartera", user_id=data.user_id))
    db.add(CheckEvent(
        check_id=original.id, estado_anterior="rechazado", estado_nuevo="reemplazado", user_id=data.user_id,
    ))
    await db.commit()
    await db.refresh(nuevo)
    return nuevo


async def get_events(db: AsyncSession, check_id: str) -> list[CheckEvent]:
    result = await db.execute(
        select(CheckEvent).where(CheckEvent.check_id == uuid.UUID(check_id)).order_by(CheckEvent.created_at.asc())
    )
    return list(result.scalars().all())


async def list_maturing_checks(db: AsyncSession, company_id: str, hasta: date) -> dict:
    """Regla 05-08: cheques a plazo en cartera con vencimiento <= hasta."""
    res = await db.execute(
        text("""
            SELECT ch.id, ch.customer_id, c.razon_social AS customer_name, ch.numero, ch.banco,
                   ch.titular, (ch.monto - COALESCE(ch.monto_cobrado, 0)) AS monto, ch.fecha_emision, ch.fecha_vencimiento, ch.plaza, ch.estado
            FROM checks ch
            LEFT JOIN customers c ON c.id = ch.customer_id
            WHERE ch.company_id = :cid
              AND ch.tipo = 'cheque'
              AND ch.estado = 'cartera'
              AND COALESCE(ch.es_diferido, true) = true
              AND ch.fecha_vencimiento <= :hasta
            ORDER BY ch.fecha_vencimiento ASC, ch.numero ASC
        """),
        {"cid": uuid.UUID(str(company_id)), "hasta": hasta},
    )
    items = [dict(r._mapping) for r in res.fetchall()]
    total = sum(Decimal(str(i["monto"] or 0)) for i in items)
    return {"hasta": str(hasta), "count": len(items), "total": float(total), "items": items}


async def transfer_matured_checks(
    db: AsyncSession,
    company_id: str,
    check_ids: list[uuid.UUID],
    user_id: str | None,
    route_session_id: uuid.UUID | None = None,
) -> dict:
    """Regla 05-08: transfiere cheques a plazo vencidos a cheques al día y baja la deuda diferida."""
    from api.src.accounts_receivable.service import _adjust_credit_balance
    from api.src.integrated_finance import libro
    con_libro = await libro.libro_activo(db, company_id)
    transferred = []
    for cid in check_ids:
        res = await db.execute(
            select(Check).where(
                Check.id == cid,
                Check.company_id == uuid.UUID(str(company_id)),
            ).with_for_update()
        )
        check = res.scalar_one_or_none()
        if not check or check.tipo != "cheque" or check.estado != "cartera" or not check.es_diferido:
            continue
        cobrado = Decimal(str(check.monto_cobrado or 0))
        if cobrado:  # lo ya cobrado en la caja no se deposita: queda como cheque al dia solo el saldo
            check.monto, check.monto_cobrado = Decimal(str(check.monto)) - cobrado, Decimal(0)
        check.es_diferido = False
        if route_session_id:
            check.route_session_id = route_session_id
        check.updated_at = datetime.now(timezone.utc)
        evento = CheckEvent(
            id=uuid.uuid4(),
            check_id=check.id,
            estado_anterior="cartera",
            estado_nuevo="cartera",
            motivo=libro.TRANSFERIDO + (f" (saldo; cobrado antes {cobrado})" if cobrado else ""),
            user_id=uuid.UUID(str(user_id)) if user_id else None,
        )
        db.add(evento)
        await _adjust_credit_balance(
            db, str(company_id), str(check.customer_id), -Decimal(str(check.monto)),
            "check_transfer_al_dia", check.id,
            f"Vencimiento cheque #{check.numero} transferido a cheque al día",
        )
        if con_libro:
            await db.flush()
            await libro.asentar_cheque_al_dia(db, evento.id)
        transferred.append(str(check.id))
    await db.commit()
    return {"transferred": len(transferred), "check_ids": transferred}


async def update_check_due_date(
    db: AsyncSession, company_id: str, check_id: str, fecha_vencimiento: date, motivo: str, user_id: str | None
) -> dict:
    """Regla 05-09: cambio de fecha de cobro solo para cheques a plazo en cartera."""
    res = await db.execute(
        select(Check).where(
            Check.id == uuid.UUID(str(check_id)),
            Check.company_id == uuid.UUID(str(company_id)),
        )
    )
    check = res.scalar_one_or_none()
    if not check:
        return {"error": "Cheque no encontrado", "status": 404}
    if check.tipo != "cheque" or check.estado != "cartera" or not check.es_diferido:
        return {"error": "Solo se puede cambiar la fecha de un cheque a plazo en cartera", "status": 400}
    if not motivo.strip():
        return {"error": "Hay que escribir por qué se cambia la fecha", "status": 400}
    if fecha_vencimiento == check.fecha_vencimiento:
        return {"error": "El cheque ya tiene esa fecha", "status": 400}
    anterior = check.fecha_vencimiento
    check.fecha_vencimiento = fecha_vencimiento
    check.updated_at = datetime.now(timezone.utc)
    db.add(CheckEvent(
        check_id=check.id,
        estado_anterior=check.estado,
        estado_nuevo=check.estado,
        motivo=f"Fecha de cobro {f'{anterior:%d/%m/%Y}' if anterior else 'sin fecha'} → {fecha_vencimiento:%d/%m/%Y}: {motivo.strip()}",
        user_id=uuid.UUID(str(user_id)) if user_id else None,
    ))
    await db.commit()
    return {"ok": True, "id": str(check.id), "fecha_anterior": str(anterior), "fecha_vencimiento": str(fecha_vencimiento)}


async def aplicar_cobro(
    db: AsyncSession,
    company_id: str,
    check_id: str,
    monto: Decimal,
    forma_pago: str,
    user_id: str | None,
    route_session_id: uuid.UUID | None = None,
    observaciones: str | None = None,
    a_plazo: bool = False,
) -> dict:
    """Reglas 05-12 / 05-13: cobro parcial o total de cheque devuelto o pagaré. No confirma la transacción.
    `a_plazo`: además acepta un cheque todavía en cartera. El cheque a plazo es deuda hasta cobrarse (05-06);
    el que ya está al día la bajó antes."""
    from api.src.accounts_receivable.service import _adjust_credit_balance
    res = await db.execute(
        select(Check).where(
            Check.id == uuid.UUID(str(check_id)),
            Check.company_id == uuid.UUID(str(company_id)),
        ).with_for_update()
    )
    check = res.scalar_one_or_none()
    if not check:
        return {"error": "Documento no encontrado", "status": 404}
    en_cartera = check.tipo == "cheque" and check.estado == "cartera"
    if not ((a_plazo and en_cartera) or (check.tipo == "cheque" and check.estado == "rechazado") or (check.tipo == "pagare" and check.estado == "cartera")):
        return {"error": "Solo se pueden cobrar cheques devueltos o pagarés en cartera", "status": 400}

    saldo = Decimal(str(check.monto)) - Decimal(str(check.monto_cobrado or 0))
    monto_dec = Decimal(str(monto or 0))
    if monto_dec <= 0 or monto_dec > saldo:
        return {"error": f"El monto ({monto_dec}) debe ser mayor a 0 y no superar el saldo ({saldo})", "status": 400}

    estado_anterior = check.estado
    check.monto_cobrado = Decimal(str(check.monto_cobrado or 0)) + monto_dec
    if route_session_id:
        check.route_session_id = route_session_id
    nuevo_saldo = Decimal(str(check.monto)) - Decimal(str(check.monto_cobrado))
    if nuevo_saldo <= 0:
        check.estado = "acreditado"
    check.updated_at = datetime.now(timezone.utc)
    db.add(CheckEvent(
        check_id=check.id,
        estado_anterior=estado_anterior,
        estado_nuevo=check.estado,
        motivo=f"Cobro {forma_pago} Gs {monto_dec} (saldo {nuevo_saldo}). {observaciones or ''}".strip(),
        user_id=uuid.UUID(str(user_id)) if user_id else None,
    ))
    if not en_cartera or check.es_diferido:
        await _adjust_credit_balance(
            db, str(company_id), str(check.customer_id), -monto_dec,
            f"{check.tipo}_cobro", check.id,
            f"Cobro {check.tipo} #{check.numero} ({forma_pago})",
        )
    return {
        "ok": True,
        "id": str(check.id),
        "monto_cobrado": float(check.monto_cobrado),
        "saldo": float(nuevo_saldo),
        "estado": check.estado,
    }


async def collect_check(db: AsyncSession, company_id: str, check_id: str, monto: Decimal, forma_pago: str, user_id: str | None,
                        route_session_id: uuid.UUID | None = None, observaciones: str | None = None) -> dict:
    r = await aplicar_cobro(db, company_id, check_id, monto, forma_pago, user_id, route_session_id, observaciones)
    if r.get("ok"):
        await db.commit()
    return r
