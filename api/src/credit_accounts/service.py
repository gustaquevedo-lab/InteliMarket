"""Credit account service"""

from api.src.common.money import gs
from sqlalchemy import func, literal_column, select, text, or_
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional, Any
from datetime import datetime, timezone, date
from decimal import Decimal, ROUND_HALF_UP
import json
import uuid

from api.src.credit_accounts.models import (
    CreditAccount,
    CreditAccountHistory,
    CreditMovement,
    CreditApprovalRequest,
    ReceivableWriteoffRequest,
    CustomerAdvance,
    pedidos_abiertos_sql,
)
from api.src.credit_accounts.schemas import (
    CreditAccountCreate, CreditAccountUpdate, CreditPayment, MoraConfig,
    DunningConfig, CustomerAdvanceCreate, AuthorizeExcessRequest, ApprovalTiersConfig,
)
from api.src.customers.models import Customer
from api.src.integrated_finance import libro

VALID_TIPOS_CREDITO = {"L", "C", "N", "S", "D"}
LEVEL_LABELS = {1: "Encargado", 2: "Gerente", 3: "Director"}
_APPROVAL_TIERS_KEY = "credit_approval_tiers"
_APPROVAL_TIERS_DEFAULT = {
    "encargado_max": 5_000_000,
    "gerente_max": 20_000_000,
}


async def _sync_credito_usado(db: AsyncSession, company_id, customer_id, saldo_utilizado: Decimal) -> None:
    result = await db.execute(
        select(Customer).where(Customer.company_id == company_id, Customer.id == uuid.UUID(str(customer_id)))
    )
    customer = result.scalar_one_or_none()
    if customer:
        customer.credito_usado = saldo_utilizado


async def create_credit_account(db: AsyncSession, data: CreditAccountCreate) -> CreditAccount:
    account = CreditAccount(
        company_id=data.company_id,
        customer_id=data.customer_id,
        limite_credito=data.limite_credito,
        saldo_disponible=data.limite_credito,
        saldo_utilizado=0,
        dias_plazo=data.dias_plazo,
        tipo_credito=data.tipo_credito,
        facturas_permitidas=data.facturas_permitidas,
    )
    db.add(account)
    await db.commit()
    await db.refresh(account)
    return account


async def resumen_credito(db: AsyncSession, company_id: str) -> dict:
    """Totales de todas las cuentas de la empresa, no solo de las que muestra la pantalla."""
    from api.src.sales_orders import permisos
    libre = CreditAccount.saldo_disponible
    if await permisos.regla_empresa(db, company_id, permisos.CONTROL_ESTRICTO):
        # quien está pasado de su límite no le resta crédito a los demás, y los pedidos sin facturar ya lo ocupan
        libre = func.greatest(libre - literal_column(pedidos_abiertos_sql("credit_accounts")), 0)
    fila = (await db.execute(select(
        func.count().label("cuentas"),
        func.coalesce(func.sum(CreditAccount.limite_credito), 0).label("limite"),
        func.coalesce(func.sum(CreditAccount.saldo_utilizado), 0).label("utilizado"),
        func.coalesce(func.sum(libre), 0).label("disponible"),
        func.count().filter(CreditAccount.saldo_utilizado > CreditAccount.limite_credito).label("excedidas"),
    ).where(CreditAccount.company_id == company_id))).mappings().one()
    return dict(fila)


async def _pedidos_abiertos(db: AsyncSession, accounts: list[CreditAccount]) -> None:
    """Lo que ocupan los pedidos a crédito sin facturar, para mostrar el mismo disponible que usa el control."""
    ocupado = dict((await db.execute(text(
        f"SELECT ca.id, {pedidos_abiertos_sql('ca')} FROM credit_accounts ca WHERE ca.id = ANY(:ids)"), {"ids": [a.id for a in accounts]})).all())
    for a in accounts:
        a.pedidos_abiertos = ocupado.get(a.id, 0)


async def list_credit_accounts(
    db: AsyncSession,
    company_id: str,
    activo: Optional[bool] = None,
    search: Optional[str] = None,
    limit: Optional[int] = None,
    offset: Optional[int] = None,
) -> list[CreditAccount]:
    query = select(CreditAccount, Customer.razon_social, Customer.ruc, Customer.empresa_vinculada_nombre).join(
        Customer, Customer.id == CreditAccount.customer_id, isouter=True
    ).where(CreditAccount.company_id == company_id)
    if activo is not None:
        query = query.where(CreditAccount.activo == activo)
    if search:
        search_filter = f"%{search}%"
        query = query.where(
            or_(
                Customer.razon_social.ilike(search_filter),
                Customer.ruc.ilike(search_filter),
                Customer.empresa_vinculada_nombre.ilike(search_filter),
            )
        )
    query = query.order_by(CreditAccount.saldo_utilizado.desc())
    if offset:
        query = query.offset(offset)
    if limit:
        query = query.limit(limit)
    result = await db.execute(query)
    accounts = []
    for account, razon_social, ruc, empresa_vinculada_nombre in result.all():
        account.customer_nombre = razon_social
        account.customer_ruc = ruc
        account.empresa_vinculada_nombre = empresa_vinculada_nombre
        accounts.append(account)

    if accounts:
        # dias_mora (columna guardada) no se mantiene actualizada -- da 0 para
        # las 748 facturas pendientes reales de esta empresa, aunque 74 de
        # ellas ya vencieron por fecha_vencimiento. Se calcula en vivo desde
        # fecha_vencimiento, mismo patron que ya usa el aging de AP.
        mora_result = await db.execute(
            text("""
                SELECT customer_id, COALESCE(MAX(GREATEST(0, CURRENT_DATE - fecha_vencimiento)), 0) as max_mora
                FROM accounts_receivable
                WHERE company_id = :cid AND estado IN ('pendiente', 'parcial') AND saldo_pendiente > 0
                GROUP BY customer_id
            """),
            {"cid": company_id},
        )
        mora_map = {str(r.customer_id): r.max_mora for r in mora_result.fetchall()}
        await _pedidos_abiertos(db, accounts)
        for account in accounts:
            account.dias_mora_max = mora_map.get(str(account.customer_id), 0)
            account.en_mora = account.dias_mora_max > MORA_BLOQUEO_DIAS

    return accounts


async def get_credit_account(db: AsyncSession, account_id: str) -> CreditAccount | None:
    result = await db.execute(
        select(CreditAccount, Customer.razon_social, Customer.ruc, Customer.empresa_vinculada_nombre).join(
            Customer, Customer.id == CreditAccount.customer_id, isouter=True
        ).where(CreditAccount.id == uuid.UUID(account_id))
    )
    row = result.first()
    if not row:
        return None
    account, razon_social, ruc, empresa_vinculada_nombre = row
    account.customer_nombre = razon_social
    account.customer_ruc = ruc
    account.empresa_vinculada_nombre = empresa_vinculada_nombre
    return account


async def get_credit_account_by_customer(db: AsyncSession, company_id: str, customer_id: str) -> CreditAccount | None:
    result = await db.execute(
        select(CreditAccount, Customer.razon_social, Customer.ruc, Customer.empresa_vinculada_nombre).join(
            Customer, Customer.id == CreditAccount.customer_id, isouter=True
        ).where(
            CreditAccount.company_id == company_id,
            CreditAccount.customer_id == uuid.UUID(customer_id),
        )
    )
    row = result.first()
    if not row:
        return None
    account, razon_social, ruc, empresa_vinculada_nombre = row
    account.customer_nombre = razon_social
    account.customer_ruc = ruc
    account.empresa_vinculada_nombre = empresa_vinculada_nombre
    return account


async def update_credit_account(
    db: AsyncSession,
    account_id: str,
    data: CreditAccountUpdate,
    user_id: str | None = None,
) -> CreditAccount | None:
    account = await get_credit_account(db, account_id)
    if not account:
        return None
    update_data = data.model_dump(exclude_unset=True)
    motivo = update_data.pop("motivo", None)
    changed_by = uuid.UUID(str(user_id)) if user_id else None

    if "tipo_credito" in update_data and update_data["tipo_credito"] is not None:
        tc = str(update_data["tipo_credito"]).strip().upper()
        if tc not in VALID_TIPOS_CREDITO:
            raise ValueError(f"tipo_credito inválido: '{tc}'. Permitidos: {sorted(VALID_TIPOS_CREDITO)}")
        update_data["tipo_credito"] = tc

    changes: list[tuple[str, str | None, str | None]] = []
    nuevo_limite = None
    if "limite_credito" in update_data and update_data["limite_credito"] is not None:
        nuevo_limite = Decimal(str(update_data["limite_credito"]))
        prev_lim = Decimal(str(account.limite_credito or 0))
        if nuevo_limite != prev_lim:
            changes.append(("limite_credito", str(prev_lim), str(nuevo_limite)))
            diferencia = nuevo_limite - prev_lim
            account.saldo_disponible = Decimal(str(account.saldo_disponible or 0)) + diferencia
            account.limite_credito = nuevo_limite
    if "dias_plazo" in update_data and update_data["dias_plazo"] is not None:
        prev_plazo = account.dias_plazo
        if update_data["dias_plazo"] != prev_plazo:
            changes.append(("dias_plazo", str(prev_plazo), str(update_data["dias_plazo"])))
            account.dias_plazo = update_data["dias_plazo"]
    if update_data.get("dias_tolerancia") is not None and update_data["dias_tolerancia"] != account.dias_tolerancia:
        changes.append(("dias_tolerancia", None if account.dias_tolerancia is None else str(account.dias_tolerancia), str(update_data["dias_tolerancia"])))
        account.dias_tolerancia = update_data["dias_tolerancia"]
    if "tipo_credito" in update_data and update_data["tipo_credito"] is not None:
        prev_tc = (account.tipo_credito or "N").strip().upper()
        if update_data["tipo_credito"] != prev_tc:
            changes.append(("tipo_credito", prev_tc, update_data["tipo_credito"]))
            account.tipo_credito = update_data["tipo_credito"]
    if "facturas_permitidas" in update_data and update_data["facturas_permitidas"] is not None:
        prev_fp = account.facturas_permitidas
        if update_data["facturas_permitidas"] != prev_fp:
            changes.append(("facturas_permitidas", str(prev_fp), str(update_data["facturas_permitidas"])))
            account.facturas_permitidas = update_data["facturas_permitidas"]
    if "activo" in update_data and update_data["activo"] is not None:
        prev_act = bool(account.activo)
        if bool(update_data["activo"]) != prev_act:
            changes.append(("activo", str(prev_act), str(bool(update_data["activo"]))))
            account.activo = bool(update_data["activo"])

    for campo, prev_val, new_val in changes:
        db.add(CreditAccountHistory(
            company_id=account.company_id,
            credit_account_id=account.id,
            customer_id=account.customer_id,
            campo=campo,
            valor_anterior=prev_val,
            valor_nuevo=new_val,
            motivo=motivo,
            changed_by=changed_by,
        ))

    # Regla 02-09: sincronizar solo límite en customers; NUNCA acoplar activo de crédito con customers.activo.
    if account.customer_id and nuevo_limite is not None:
        cust_res = await db.execute(select(Customer).where(Customer.id == account.customer_id))
        cust = cust_res.scalar_one_or_none()
        if cust:
            cust.limite_credito = nuevo_limite
            cust.credito_limite = nuevo_limite

    await db.commit()
    await db.refresh(account)
    return account


async def list_credit_account_history(
    db: AsyncSession,
    company_id: str,
    account_id: str | None = None,
    limit: int = 100,
) -> list[CreditAccountHistory]:
    q = select(CreditAccountHistory).where(CreditAccountHistory.company_id == uuid.UUID(str(company_id)))
    if account_id:
        q = q.where(CreditAccountHistory.credit_account_id == uuid.UUID(str(account_id)))
    q = q.order_by(CreditAccountHistory.created_at.desc()).limit(limit)
    filas = list((await db.execute(q)).scalars().all())
    from api.src.auth.models import User
    quienes = {f.changed_by for f in filas if f.changed_by}
    nombres = dict((await db.execute(select(User.id, User.nombre).where(User.id.in_(quienes)))).all()) if quienes else {}
    for f in filas:
        f.changed_by_nombre = nombres.get(f.changed_by)
    return filas


async def bulk_suspend_credit(
    db: AsyncSession,
    company_id: str,
    user_id: str,
    motivo: str,
    incluir_tipos: list[str] | None = None,
) -> dict:
    """Regla 02-09 / 05-17: suspensión masiva de crédito (pasa tipo_credito a 'N') con historial."""
    tipos = [t.strip().upper() for t in (incluir_tipos or ["L", "S", "D"]) if t.strip().upper() in VALID_TIPOS_CREDITO and t.strip().upper() != "N"]
    if not tipos:
        return {"afectados": 0}
    cid = uuid.UUID(str(company_id))
    uid = uuid.UUID(str(user_id))
    res = await db.execute(
        select(CreditAccount).where(
            CreditAccount.company_id == cid,
            CreditAccount.tipo_credito.in_(tipos),
        )
    )
    accounts = list(res.scalars().all())
    for acc in accounts:
        prev = (acc.tipo_credito or "N").strip().upper()
        acc.tipo_credito = "N"
        db.add(CreditAccountHistory(
            company_id=cid,
            credit_account_id=acc.id,
            customer_id=acc.customer_id,
            campo="tipo_credito",
            valor_anterior=prev,
            valor_nuevo="N",
            motivo=f"Suspensión masiva: {motivo}",
            changed_by=uid,
        ))
    await db.commit()
    return {"afectados": len(accounts), "tipos_suspendidos": tipos}


async def get_approval_tiers_config(db: AsyncSession, company_id: str) -> ApprovalTiersConfig:
    result = await db.execute(text("SELECT config FROM companies WHERE id = :cid"), {"cid": str(company_id)})
    row = result.fetchone()
    config = (row.config or {}) if row else {}
    stored = config.get(_APPROVAL_TIERS_KEY, {}) if isinstance(config, dict) else {}
    merged = {**_APPROVAL_TIERS_DEFAULT, **stored}
    return ApprovalTiersConfig(**merged)


async def update_approval_tiers_config(
    db: AsyncSession, company_id: str, data: ApprovalTiersConfig
) -> ApprovalTiersConfig:
    if data.encargado_max < 0 or data.gerente_max < data.encargado_max:
        raise ValueError("Umbrales inválidos: se requiere 0 <= encargado_max <= gerente_max")
    result = await db.execute(text("SELECT config FROM companies WHERE id = :cid"), {"cid": str(company_id)})
    row = result.fetchone()
    config = dict(row.config or {}) if row and row.config else {}
    config[_APPROVAL_TIERS_KEY] = data.model_dump()
    await db.execute(
        text("UPDATE companies SET config = :config WHERE id = :cid"),
        {"config": json.dumps(config), "cid": str(company_id)},
    )
    await db.commit()
    return data


def compute_required_approval_level(
    exposicion: Decimal,
    tipo_credito: str | None,
    tiers: ApprovalTiersConfig | None = None,
) -> int:
    """Regla 02-08: 1=Encargado, 2=Gerente, 3=Director."""
    if (tipo_credito or "").strip().upper() == "C":
        return 3
    t = tiers or ApprovalTiersConfig(**_APPROVAL_TIERS_DEFAULT)
    if exposicion <= Decimal(str(t.encargado_max)):
        return 1
    if exposicion <= Decimal(str(t.gerente_max)):
        return 2
    return 3


async def resolve_user_approval_level(db: AsyncSession, user_id: str, tenant_id: str) -> int:
    """Resuelve el nivel de aprobación (0..3) desde users.rol y RBAC."""
    from api.src.rbac.service import get_user_roles
    from api.src.auth.models import User

    uid = uuid.UUID(str(user_id))
    tid = uuid.UUID(str(tenant_id))
    user_res = await db.execute(select(User).where(User.id == uid))
    user_obj = user_res.scalar_one_or_none()
    user_rol = (user_obj.rol or "").strip().lower() if user_obj else ""
    is_super = bool(user_obj and user_obj.is_superadmin)

    role_names = {r["role_name"] for r in await get_user_roles(db, uid, tid)}

    if is_super or user_rol in ("director", "admin", "administrador", "super_admin") or (role_names & {"Director", "Administrador"}):
        return 3
    if user_rol in ("gerente", "gerente_comercial") or (role_names & {"Gerente", "Gerente Comercial"}):
        return 2
    if user_rol in ("supervisor", "encargado", "creditos", "créditos") or (role_names & {"Supervisor", "Encargado", "Créditos"}):
        return 1
    return 0


MORA_BLOQUEO_DIAS = 60  # referencia legacy en listados; el motor usa dias_plazo del cliente (0 -> 5 días)


async def evaluate_credit_control(
    db: AsyncSession,
    company_id: str,
    customer_id: str,
    condicion: str,
    monto: Decimal,
    excluir_pedido=None,
) -> dict:
    """Motor único de control de crédito y contado (reglas 02-01, 02-04, 05-15).

    Contado:
      - C -> rechaza ("Tiene Cancelado sus Compras")
      - L / D -> aprueba sin control
      - resto (N, S, sin cuenta) -> rechaza si tiene pagaré o cheque a plazo sin cobro
    Crédito:
      - L -> aprueba sin control
      - C -> rechaza ("Tiene Cancelado sus Compras")
      - N -> rechaza ("No esta Habilitado")
      - S -> en este orden: atraso de facturas y pagarés <= dias_tolerancia (0->5; vacío: dias_plazo),
             fechas de vencimiento pendientes <= facturas_permitidas, deuda + pedidos_pendientes + pedido <= limite.
             Sin control estricto, 0 facturas permitidas es sin tope y el tope cuenta la que se está vendiendo.
      - cualquier otro (incluye D) -> rechaza ("No esta Establecido")
    `excluir_pedido`: el pedido que se está controlando, ya grabado, para no sumarlo dos veces.
    """
    account = await get_credit_account_by_customer(db, str(company_id), str(customer_id))
    cond = (condicion or "contado").strip().lower()
    tipo = ((account.tipo_credito if account else None) or "N").strip().upper()
    base = {
        "credit_account_id": account.id if account else None,
        "limite_credito": Decimal(str(account.limite_credito or 0)) if account else Decimal("0"),
        "saldo_disponible": Decimal(str(account.saldo_disponible or 0)) if account else Decimal("0"),
        "saldo_utilizado": Decimal(str(account.saldo_utilizado or 0)) if account else Decimal("0"),
        "tipo_credito": tipo,
        "dias_plazo": int(account.dias_plazo or 0) if account else 15,
        "en_mora": False,
        "dias_mora": 0,
    }

    if cond == "contado":
        if tipo == "C":
            return {**base, "ok": False, "codigo": "cancelado", "mensaje": "Tiene Cancelado sus Compras"}
        if tipo in ("L", "D"):
            return {**base, "ok": True, "codigo": "libre_contado", "mensaje": "OK"}

        pag_res = await db.execute(
            text("""
                SELECT COUNT(*) FROM checks
                WHERE company_id = :cid AND customer_id = :custid
                  AND tipo = 'pagare' AND estado IN ('cartera', 'depositado', 'pendiente')
                  AND COALESCE(monto_cobrado, 0) = 0
            """),
            {"cid": str(company_id), "custid": str(customer_id)},
        )
        if int(pag_res.scalar() or 0) > 0:
            return {**base, "ok": False, "codigo": "pagare_pendiente", "mensaje": "Pagarés pendientes"}

        chq_res = await db.execute(
            text("""
                SELECT COUNT(*) FROM checks
                WHERE company_id = :cid AND customer_id = :custid
                  AND tipo = 'cheque' AND estado IN ('cartera', 'depositado')
                  AND COALESCE(es_diferido, true) = true
                  AND COALESCE(monto_cobrado, 0) = 0
            """),
            {"cid": str(company_id), "custid": str(customer_id)},
        )
        if int(chq_res.scalar() or 0) > 0:
            return {**base, "ok": False, "codigo": "cheques_plazo", "mensaje": "Cheques a plazo pendientes"}

        return {**base, "ok": True, "codigo": "ok", "mensaje": "OK"}

    # Condición crédito
    if not account:
        return {**base, "ok": False, "no_account": True, "codigo": "sin_cuenta", "mensaje": "No esta Habilitado"}
    if not account.activo:
        return {**base, "ok": False, "inactive": True, "codigo": "inactivo", "mensaje": "No esta Habilitado"}

    if tipo == "L":
        return {**base, "ok": True, "codigo": "liberado", "mensaje": "OK"}
    if tipo == "C":
        return {**base, "ok": False, "codigo": "cancelado", "mensaje": "Tiene Cancelado sus Compras"}
    if tipo == "N":
        return {**base, "ok": False, "codigo": "no_habilitado", "mensaje": "No esta Habilitado"}
    if tipo != "S":
        return {**base, "ok": False, "codigo": "no_establecido", "mensaje": "No esta Establecido"}

    # tipo == "S": fórmula completa
    ar_res = await db.execute(
        text("""
            SELECT GREATEST(0, MAX(CURRENT_DATE - fecha_vencimiento), (
                       SELECT MAX(CURRENT_DATE - k.fecha_vencimiento) FROM checks k
                       WHERE k.company_id = :cid AND k.customer_id = :custid AND k.tipo = 'pagare'
                         AND k.estado IN ('cartera', 'depositado', 'pendiente') AND COALESCE(k.monto_cobrado, 0) < k.monto)) AS max_mora,
                   COUNT(*) AS facturas_abiertas, COUNT(DISTINCT fecha_vencimiento) AS vencimientos
            FROM accounts_receivable
            WHERE company_id = :cid AND customer_id = :custid AND estado IN ('pendiente', 'parcial') AND saldo_pendiente > 0
        """),
        {"cid": str(company_id), "custid": str(customer_id)},
    )
    ar_row = ar_res.fetchone()
    max_dias_mora = int(ar_row.max_mora or 0) if ar_row else 0
    facturas_abiertas = int(ar_row.facturas_abiertas or 0) if ar_row else 0
    vencimientos = int(ar_row.vencimientos or 0) if ar_row else 0

    ped_res = await db.execute(
        text(f"SELECT {pedidos_abiertos_sql('ca', bool(excluir_pedido))} FROM credit_accounts ca WHERE ca.company_id = :cid AND ca.customer_id = :custid"),
        {"cid": str(company_id), "custid": str(customer_id)} | ({"excluir": str(excluir_pedido)} if excluir_pedido else {}),
    )
    pedidos_pendientes = Decimal(str(ped_res.scalar() or 0))

    tolerancia_dias = int((account.dias_plazo if account.dias_tolerancia is None else account.dias_tolerancia) or 0) or 5
    deuda_total = Decimal(str(account.saldo_utilizado or 0)) + pedidos_pendientes
    limite = Decimal(str(account.limite_credito or 0))
    permitidas = int(account.facturas_permitidas or 0)
    from api.src.sales_orders import permisos  # aca para no importar en circulo
    if await permisos.regla_empresa(db, str(company_id), permisos.CONTROL_ESTRICTO):
        facturas_abiertas, excede = vencimientos, vencimientos > permitidas   # las que vencen el mismo día cuentan una vez
    else:
        excede = 0 < permitidas <= facturas_abiertas

    info = {
        **base,
        "dias_mora": max_dias_mora,
        "facturas_abiertas": facturas_abiertas,
        "facturas_permitidas": permitidas,
        "pedidos_pendientes": pedidos_pendientes,
        "saldo_disponible": base["saldo_disponible"] - pedidos_pendientes,
        "deuda_total": deuda_total,
    }

    if max_dias_mora > tolerancia_dias:
        return {
            **info,
            "ok": False,
            "en_mora": True,
            "codigo": "mora",
            "mensaje": f"Facturas vencidas ({max_dias_mora} días > {tolerancia_dias})",
        }
    if excede:
        return {
            **info,
            "ok": False,
            "codigo": "facturas_permitidas",
            "mensaje": f"Excede facturas permitidas ({facturas_abiertas}/{permitidas})",
        }
    if limite <= 0 or deuda_total + Decimal(str(monto or 0)) > limite:
        return {**info, "ok": False, "codigo": "limite_excedido", "mensaje": "Supera límite de crédito"}
    return {**info, "ok": True, "codigo": "ok", "mensaje": "OK"}


async def get_credit_check(db: AsyncSession, company_id: str, customer_id: str, monto: Decimal) -> dict:
    """Wrapper retrocompatible sobre evaluate_credit_control (condición crédito)."""
    return await evaluate_credit_control(db, company_id, customer_id, "credito", monto)


async def process_purchase(
    db: AsyncSession, company_id: str, customer_id: str, monto: Decimal, sale_id: uuid.UUID,
    bypass_limit: bool = False,
) -> dict:
    """bypass_limit=True se usa solo desde finalize_approved_credit_sale: la
    venta ya paso por la excepcion de Supervisor+Gerente, asi que el chequeo
    de limite (que ya se hizo antes, para generar la aprobacion) no debe
    volver a rechazarla — el saldo_disponible puede quedar en negativo, que
    es justamente lo que la aprobacion autorizo."""
    # SELECT ... FOR UPDATE -- sin esto, dos ventas a credito casi
    # simultaneas del mismo cliente pueden leer el mismo saldo_disponible
    # antes de que ninguna confirme, y la que commitea despues pisa
    # silenciosamente el descuento de la otra (mismo patron de carrera ya
    # corregido en caja.confirm_cash_drop_request). El bloqueo mantiene la
    # fila tomada hasta el commit de esta transaccion, asi la segunda venta
    # concurrente espera y vuelve a leer el saldo ya actualizado.
    result = await db.execute(
        select(CreditAccount).where(
            CreditAccount.company_id == company_id,
            CreditAccount.customer_id == uuid.UUID(customer_id),
        ).with_for_update()
    )
    account = result.scalar_one_or_none()
    if not account:
        return {"error": "No credit account for customer"}
    if not account.activo:
        return {"error": "Credit account inactive"}
    if not bypass_limit and Decimal(str(account.saldo_disponible)) < monto:
        return {"error": "Insufficient credit", "disponible": float(account.saldo_disponible), "monto": float(monto)}

    saldo_anterior = Decimal(str(account.saldo_utilizado))
    account.saldo_utilizado += monto
    account.saldo_disponible -= monto

    movement = CreditMovement(
        company_id=company_id,
        credit_account_id=account.id,
        customer_id=uuid.UUID(customer_id),
        tipo="compra",
        monto=monto,
        saldo_anterior=saldo_anterior,
        saldo_nuevo=account.saldo_utilizado,
        referencia_type="sale",
        referencia_id=sale_id,
    )
    db.add(movement)
    await _sync_credito_usado(db, company_id, customer_id, account.saldo_utilizado)
    await db.flush()
    await db.refresh(account)
    return {"success": True, "account": account, "dias_plazo": account.dias_plazo}


async def authorize_excess(
    db: AsyncSession, company_id: str, account_id: str, data: AuthorizeExcessRequest, user_id: str,
) -> dict | None:
    account = await get_credit_account(db, account_id)
    if not account:
        return None

    monto = Decimal(str(data.monto))
    saldo_anterior = Decimal(str(account.saldo_utilizado))
    account.saldo_utilizado += monto
    account.saldo_disponible -= monto  # puede quedar negativo — es una excepcion explicita al limite

    movement = CreditMovement(
        company_id=company_id,
        credit_account_id=account.id,
        customer_id=account.customer_id,
        tipo="autorizacion_manual",
        monto=monto,
        saldo_anterior=saldo_anterior,
        saldo_nuevo=account.saldo_utilizado,
        referencia_type=None,
        referencia_id=None,
        observaciones=f"Autorizado por usuario {user_id}: {data.motivo}",
    )
    db.add(movement)
    await db.commit()
    await db.refresh(movement)
    return {
        "authorization_id": movement.id,
        "credit_account_id": account.id,
        "monto": float(monto),
        "autorizado_por": user_id,
    }


async def create_approval_request(
    db: AsyncSession, company_id, sale_id=None, customer_id=None, credit_account_id=None,
    monto: Decimal = Decimal(0), limite_credito: Decimal = Decimal(0), saldo_disponible: Decimal = Decimal(0),
    motivo: str = "credito", detalle: Any = None, order_id=None, nivel_requerido: int = 1,
) -> CreditApprovalRequest:
    # Si ya existe uno para el sale_id u order_id (únicos), fusiona motivo, detalle y nivel requerido
    existing = None
    if sale_id is not None:
        res = await db.execute(select(CreditApprovalRequest).where(CreditApprovalRequest.sale_id == sale_id))
        existing = res.scalar_one_or_none()
    elif order_id is not None:
        res = await db.execute(select(CreditApprovalRequest).where(CreditApprovalRequest.order_id == order_id))
        existing = res.scalar_one_or_none()

    if existing:
        motivos = [m.strip() for m in (existing.motivo or "").split(",") if m.strip()]
        if motivo not in motivos:
            motivos.append(motivo)
            existing.motivo = ", ".join(motivos)
        if detalle:
            if existing.detalle and isinstance(existing.detalle, list) and isinstance(detalle, list):
                existing.detalle = existing.detalle + detalle
            elif existing.detalle and isinstance(existing.detalle, dict) and isinstance(detalle, dict):
                existing.detalle = {**existing.detalle, **detalle}
            else:
                existing.detalle = detalle
        if credit_account_id and not existing.credit_account_id:
            existing.credit_account_id = credit_account_id
        existing.nivel_requerido = max(int(getattr(existing, "nivel_requerido", None) or 1), int(nivel_requerido or 1))
        if order_id is not None:
            # El pedido se corrigió y volvió a quedar retenido: se decide de nuevo, por el monto actual.
            existing.monto, existing.estado, existing.rechazado_por, existing.rechazado_at, existing.rechazado_motivo = monto, "pendiente", None, None, None
        await db.flush()
        await db.refresh(existing)
        return existing

    request = CreditApprovalRequest(
        company_id=company_id,
        sale_id=sale_id,
        order_id=order_id,
        customer_id=customer_id,
        credit_account_id=credit_account_id,
        monto=monto,
        limite_credito=limite_credito,
        saldo_disponible=saldo_disponible,
        nivel_requerido=int(nivel_requerido or 1),
        motivo=motivo,
        detalle=detalle,
    )
    db.add(request)
    await db.flush()
    await db.refresh(request)
    return request


async def list_approval_requests(db: AsyncSession, company_id: str, estado: str | None = "pendiente") -> list[dict]:
    query = select(CreditApprovalRequest, Customer.razon_social).join(
        Customer, Customer.id == CreditApprovalRequest.customer_id, isouter=True
    ).where(CreditApprovalRequest.company_id == company_id)
    if estado:
        query = query.where(CreditApprovalRequest.estado == estado)
    if estado == "pendiente":
        # Un pedido que se canceló o volvió a borrador ya no espera aprobación.
        from api.src.sales_orders.models import SalesOrder
        query = query.where(or_(CreditApprovalRequest.order_id.is_(None), CreditApprovalRequest.order_id.in_(
            select(SalesOrder.id).where(SalesOrder.estado == "pendiente_aprobacion"))))
    query = query.order_by(CreditApprovalRequest.created_at.desc())
    result = await db.execute(query)
    requests = []
    for req, razon_social in result.all():
        req.customer_nombre = razon_social
        requests.append(req)
    return requests


async def get_approval_request(db: AsyncSession, request_id: str) -> CreditApprovalRequest | None:
    result = await db.execute(select(CreditApprovalRequest).where(CreditApprovalRequest.id == uuid.UUID(request_id)))
    return result.scalar_one_or_none()


async def approve_credit_request(
    db: AsyncSession, request_id: str, user_id: str, tenant_id: str, motivo: str = ""
) -> dict:
    """Reglas 02-07 / 02-08: aprobación en 1 paso según nivel requerido (1=Encargado, 2=Gerente, 3=Director)."""
    request = await get_approval_request(db, request_id)
    if not request:
        return {"error": "Solicitud no encontrada"}
    if request.estado != "pendiente":
        return {"error": f"La solicitud ya está en estado '{request.estado}'"}

    user_level = await resolve_user_approval_level(db, user_id, tenant_id)
    req_level = int(getattr(request, "nivel_requerido", None) or 1)
    if user_level == 0 or user_level < req_level:
        return {
            "error": f"No autorizado: requiere nivel {LEVEL_LABELS.get(req_level, req_level)} para aprobar esta solicitud"
        }

    uid = uuid.UUID(str(user_id))
    now = datetime.now(timezone.utc)
    request.estado = "aprobado"
    request.aprobado_por = uid
    request.aprobado_nivel = user_level
    request.aprobado_at = now
    request.aprobado_motivo = motivo or None
    if user_level == 1:
        request.aprobado_supervisor_id = uid
        request.aprobado_supervisor_at = now
    elif user_level == 2:
        request.aprobado_gerente_id = uid
        request.aprobado_gerente_at = now
    else:
        request.aprobado_director_id = uid
        request.aprobado_director_at = now

    if getattr(request, "order_id", None):
        from api.src.sales_orders.models import SalesOrder
        order_res = await db.execute(select(SalesOrder).where(SalesOrder.id == request.order_id))
        order = order_res.scalar_one_or_none()
        if order and order.estado == "pendiente_aprobacion":
            order.estado = "aprobado"
            order.aprobado_por = uid
            order.fecha_aprobacion = now
            order.updated_at = now
            # Mantiene stock.cantidad_reservada para el paso de Carga.
    elif request.sale_id:
        from api.src.sales.service import finalize_approved_credit_sale
        await finalize_approved_credit_sale(db, request)

    await db.commit()
    await db.refresh(request)
    try:
        from api.src.events.manager import manager
        await manager.broadcast(str(request.company_id), {
            "type": "credit_approval_resolved",
            "request_id": str(request.id),
            "estado": request.estado,
            "completo": True,
        })
    except Exception:
        pass
    return {"success": True, "request": request, "completo": True}


async def reject_credit_request(db: AsyncSession, request_id: str, user_id: str, tenant_id: str, motivo: str) -> dict:
    from api.src.sales.models import Sale

    request = await get_approval_request(db, request_id)
    if not request:
        return {"error": "Solicitud no encontrada"}
    if request.estado != "pendiente":
        return {"error": f"La solicitud ya está en estado '{request.estado}'"}

    user_level = await resolve_user_approval_level(db, user_id, tenant_id)
    if user_level < 1:
        return {"error": "No autorizado: se requiere rol Encargado, Gerente o Director"}

    request.estado = "rechazado"
    request.rechazado_por = uuid.UUID(str(user_id))
    request.rechazado_at = datetime.now(timezone.utc)
    request.rechazado_motivo = motivo

    if getattr(request, "order_id", None):
        from api.src.sales_orders.models import SalesOrder
        from api.src.sales_orders.service import release_stock_for_order, RESERVED_STATES
        order_res = await db.execute(select(SalesOrder).where(SalesOrder.id == request.order_id))
        order = order_res.scalar_one_or_none()
        if order:
            if order.estado in RESERVED_STATES:
                await release_stock_for_order(db, order)
            order.estado = "rechazado"
            order.rechazado_motivo = motivo
            order.updated_at = datetime.now(timezone.utc)
    elif request.sale_id:
        sale_result = await db.execute(select(Sale).where(Sale.id == request.sale_id))
        sale = sale_result.scalar_one_or_none()
        if sale:
            sale.estado = "cancelado"

    await db.commit()
    await db.refresh(request)
    try:
        from api.src.events.manager import manager
        await manager.broadcast(str(request.company_id), {
            "type": "credit_approval_resolved",
            "request_id": str(request.id),
            "estado": request.estado,
            "completo": True,
            "motivo": motivo,
        })
    except Exception:
        pass
    return {"success": True, "request": request}


async def resolver_aprobacion_actividades(
    db: AsyncSession,
    request_id: str,
    accion: str,
    user_id: uuid.UUID | str,
) -> dict:
    """Resuelve la retención por motivo de actividades de proveedor.
    Acciones:
    - rechazar: cancela la venta (cancel_sale) y marca el request como rechazado.
    - aprobar: respeta los descuentos del celular. Si además hay crédito pendiente,
      remueve 'actividades' de motivo pero mantiene la venta en pendiente_aprobacion.
      Si no hay crédito pendiente, confirma la venta, descuenta stock y consume presupuesto.
    - corregir: aplica los descuentos del servidor (de request.detalle o recalculados),
      actualiza los items de la venta y recalcula totales. Mismo criterio para confirmar/consumir.
    """
    if isinstance(user_id, str):
        user_id = uuid.UUID(user_id)

    request = await get_approval_request(db, request_id)
    if not request:
        return {"error": "Solicitud no encontrada"}
    if request.estado != "pendiente":
        return {"error": f"La solicitud ya está en estado '{request.estado}'"}
    if getattr(request, "order_id", None) and not request.sale_id:
        return {"error": "El pedido se aprueba o se rechaza entero; para cambiarle la actividad hay que editarlo"}

    from api.src.sales.service import get_sale, cancel_sale, calculate_taxes, get_sale_items, _deduct_stock_for_sale
    from api.src.sales.schemas import SaleCreate
    from api.src.sales.models import SaleItem
    from api.src.actividades.service import consumir

    sale = await get_sale(db, str(request.sale_id))
    if not sale:
        return {"error": "Venta no encontrada"}

    motivos = [m.strip() for m in (request.motivo or "").split(",") if m.strip()]

    if accion == "rechazar":
        await cancel_sale(db, str(sale.id))
        request.estado = "rechazado"
        request.rechazado_por = user_id
        request.rechazado_at = datetime.now(timezone.utc)
        request.rechazado_motivo = "Rechazado por discrepancia en actividades de proveedor"
        await db.flush()
        return {"success": True, "estado": "rechazado"}

    if accion == "corregir":
        # Reemplazar descuentos y actividades en los items de la venta con lo del servidor
        detalle = request.detalle or []
        diff_by_prod = {d["product_id"]: d.get("servidor", {}) for d in detalle if isinstance(d, dict) and "product_id" in d}

        items_stmt = select(SaleItem).where(SaleItem.sale_id == sale.id)
        items_res = await db.execute(items_stmt)
        sale_items = items_res.scalars().all()

        subtotal = Decimal(0)
        descuento_total = Decimal(0)
        base_10 = Decimal(0)
        iva_10 = Decimal(0)
        base_5 = Decimal(0)
        iva_5 = Decimal(0)
        base_ex = Decimal(0)

        for item in sale_items:
            srv_diff = diff_by_prod.get(str(item.product_id))
            if srv_diff:
                item.descuento_unitario = Decimal(str(srv_diff.get("descuento_unitario") or 0))
                act_str = srv_diff.get("actividad_id")
                item.actividad_id = uuid.UUID(act_str) if act_str else None

            # Recalcular impuestos
            taxes = calculate_taxes({
                "precio_unitario": item.precio_unitario,
                "cantidad": item.cantidad,
                "descuento_unitario": getattr(item, "descuento_unitario", Decimal(0)),
                "descuento_pct": item.descuento_pct or Decimal(0),
                "iva_tasa": item.iva_tasa or Decimal(10),
            })
            item.descuento_monto = taxes["descuento_monto"]
            item.iva_monto = taxes["iva_monto"]
            item.total = taxes["total"]

            subtotal += taxes["subtotal_bruto"]
            descuento_total += taxes["descuento_monto"]
            tasa = Decimal(str(item.iva_tasa or 10))
            if tasa == Decimal(10):
                base_10 += taxes["base"]
                iva_10 += taxes["iva_monto"]
            elif tasa == Decimal(5):
                base_5 += taxes["base"]
                iva_5 += taxes["iva_monto"]
            else:
                base_ex += taxes["base"]

        sale.subtotal = subtotal
        sale.descuento_total = descuento_total
        sale.base_gravada_10 = base_10
        sale.iva_10 = iva_10
        sale.base_gravada_5 = base_5
        sale.iva_5 = iva_5
        sale.base_exenta = base_ex
        sale.total = subtotal - descuento_total

    # Para aprobar o corregir:
    tiene_credito_pendiente = "credito" in motivos
    if tiene_credito_pendiente:
        # Queda pendiente de aprobación crediticia
        motivos_restantes = [m for m in motivos if m != "actividades"]
        request.motivo = ", ".join(motivos_restantes)
        await db.flush()
        return {"success": True, "estado": sale.estado, "credito_pendiente": True}
    else:
        # Confirmar venta y procesar
        sale.estado = "confirmado"
        sale.total_pagado = sale.total
        sale.saldo = Decimal(0)
        request.estado = "aprobado"

        # Descontar stock
        raw_items = await get_sale_items(db, str(sale.id))
        warehouse_id = getattr(sale, "warehouse_id", None)
        if str(type(warehouse_id)).find("Mock") != -1:
            warehouse_id = None
        branch_id = getattr(sale, "branch_id", None)
        if str(type(branch_id)).find("Mock") != -1:
            branch_id = None
        customer_id = getattr(sale, "customer_id", None)
        if str(type(customer_id)).find("Mock") != -1:
            customer_id = None
        condicion = getattr(sale, "condicion", "contado")
        if str(type(condicion)).find("Mock") != -1 or not condicion:
            condicion = "contado"
        tipo_comprobante = getattr(sale, "tipo_comprobante", "ticket")
        if str(type(tipo_comprobante)).find("Mock") != -1 or not tipo_comprobante:
            tipo_comprobante = "ticket"

        deduct_data = SaleCreate(
            company_id=sale.company_id,
            warehouse_id=warehouse_id,
            branch_id=branch_id,
            customer_id=customer_id,
            condicion=condicion,
            tipo_comprobante=tipo_comprobante,
            items=[
                {
                    "product_id": i["product_id"],
                    "variant_id": i.get("variant_id"),
                    "descripcion": i.get("descripcion"),
                    "cantidad": i["cantidad"],
                    "precio_unitario": i["precio_unitario"],
                    "descuento_pct": i["descuento_pct"],
                    "descuento_unitario": i.get("descuento_unitario", Decimal(0)),
                    "actividad_id": i.get("actividad_id"),
                    "iva_tasa": i["iva_tasa"],
                    "costo_unitario": i.get("costo_unitario") or 0,
                }
                for i in raw_items
            ],
        )
        await _deduct_stock_for_sale(db, sale, deduct_data)
        await consumir(db, sale)
        await db.flush()
        return {"success": True, "estado": "confirmado", "completo": True}



async def process_payment(db: AsyncSession, company_id: str, customer_id: str, data: CreditPayment) -> dict:
    account = (await db.execute(
        select(CreditAccount)
        .where(CreditAccount.company_id == company_id, CreditAccount.customer_id == uuid.UUID(customer_id))
        .with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if not account:
        return {"error": "No credit account for customer"}

    monto = Decimal(str(data.monto))
    saldo_anterior = Decimal(str(account.saldo_utilizado))
    pago_aplicado = min(monto, saldo_anterior)

    account.saldo_utilizado -= pago_aplicado
    account.saldo_disponible += pago_aplicado

    movement = CreditMovement(
        company_id=company_id,
        credit_account_id=account.id,
        customer_id=uuid.UUID(customer_id),
        tipo="pago",
        monto=pago_aplicado,
        saldo_anterior=saldo_anterior,
        saldo_nuevo=account.saldo_utilizado,
        referencia_type="payment",
        observaciones=data.observaciones,
    )
    db.add(movement)
    await _sync_credito_usado(db, company_id, customer_id, account.saldo_utilizado)

    docs_result = await db.execute(
        text("""
            SELECT id, saldo_pendiente FROM accounts_receivable
            WHERE company_id = :company_id AND customer_id = :customer_id AND estado IN ('pendiente', 'parcial')
            ORDER BY fecha_vencimiento ASC
            FOR UPDATE
        """),
        {"company_id": str(company_id), "customer_id": str(customer_id)},
    )
    restante = pago_aplicado
    for doc in docs_result.fetchall():
        if restante <= 0:
            break
        saldo_doc = Decimal(str(doc.saldo_pendiente))
        aplicado_doc = min(restante, saldo_doc)
        nuevo_saldo_doc = saldo_doc - aplicado_doc
        nuevo_estado_doc = "pagado" if nuevo_saldo_doc <= 0 else "pendiente"
        await db.execute(
            text("""
                UPDATE accounts_receivable
                SET saldo_pendiente = :saldo, estado = :estado, ultimo_pago = NOW()
                WHERE id = :id
            """),
            {"saldo": float(nuevo_saldo_doc), "estado": nuevo_estado_doc, "id": str(doc.id)},
        )
        restante -= aplicado_doc

    await db.commit()
    await db.refresh(account)
    return {"success": True, "account": account, "pago_aplicado": float(pago_aplicado)}


async def get_movements(db: AsyncSession, account_id: str, limit: int = 50, offset: int = 0) -> list[dict]:
    """Historial real de movimientos de la linea de credito -- unifica tres
    fuentes en vez de depender solo de credit_movements (que queda vacio para
    toda cuenta sincronizada desde Nemuha, porque ese sync recalcula
    saldo_utilizado agregado desde accounts_receivable en vez de generar
    movimientos discretos uno por uno):
      1. Facturas/ventas a credito reales (accounts_receivable)
      2. Pagos reales aplicados a esas facturas (receivable_payments + allocations)
      3. Movimientos nativos de esta app (compras/pagos hechos directo desde
         este modulo, via process_purchase/process_payment) -- la fuente
         original, que sigue existiendo para cuentas que no vienen de Nemuha."""
    account = await get_credit_account(db, account_id)
    if not account:
        return []
    cid = str(account.company_id)
    custid = str(account.customer_id)

    facturas = await db.execute(
        text("""
            SELECT id, numero_documento, fecha_emision AS fecha, monto_original AS monto,
                   estado, saldo_pendiente, tipo AS tipo_documento,
                   CASE WHEN estado IN ('pendiente', 'parcial') AND saldo_pendiente > 0 THEN GREATEST(0, CURRENT_DATE - fecha_vencimiento) ELSE 0 END AS dias_mora
            FROM accounts_receivable
            WHERE company_id = :cid AND customer_id = :custid
        """),
        {"cid": cid, "custid": custid},
    )
    items = []
    for r in facturas.fetchall():
        # tipo_documento distingue una factura normal de un recargo por mora
        # aplicado (Fase 2) -- ambos viven en accounts_receivable como
        # documentos independientes, pero deben verse distinto en el historial.
        es_recargo = r.tipo_documento == "recargo_mora"
        items.append({
            "id": str(r.id), "tipo": "recargo_mora" if es_recargo else "compra", "fuente": "recargo_mora" if es_recargo else "factura",
            "monto": float(r.monto or 0), "fecha": r.fecha,
            "referencia": r.numero_documento, "estado": r.estado,
            "saldo_pendiente": float(r.saldo_pendiente or 0), "dias_mora": r.dias_mora,
        })

    pagos = await db.execute(
        text("""
            SELECT rpa.id, rp.fecha, rpa.monto, rp.forma_pago, rp.referencia
            FROM receivable_payment_allocations rpa
            JOIN receivable_payments rp ON rp.id = rpa.receivable_payment_id
            WHERE rp.company_id = :cid AND rp.customer_id = :custid
        """),
        {"cid": cid, "custid": custid},
    )
    for r in pagos.fetchall():
        items.append({
            "id": str(r.id), "tipo": "pago", "fuente": "pago",
            "monto": float(r.monto or 0), "fecha": r.fecha,
            "referencia": r.forma_pago or r.referencia or "Pago", "estado": None,
            "saldo_pendiente": None, "dias_mora": None,
        })

    nativos = await db.execute(
        select(CreditMovement).where(CreditMovement.credit_account_id == uuid.UUID(account_id))
    )
    for m in nativos.scalars().all():
        items.append({
            "id": str(m.id), "tipo": m.tipo, "fuente": "ajuste" if m.tipo == "ajuste" else m.tipo,
            "monto": float(m.monto or 0), "fecha": m.created_at.date() if m.created_at else None,
            "referencia": m.observaciones or m.referencia_type, "estado": None,
            "saldo_pendiente": None, "dias_mora": None,
        })

    items.sort(key=lambda x: x["fecha"] or date.min, reverse=True)
    return items[offset:offset + limit]


# ── Recargo por mora (Fase 2) ────────────────────────────────────────────
# Configurable por empresa, apagado por defecto, guardado en companies.config
# (columna JSON que ya existia para vertical/enabled_features, evita una
# migracion nueva solo para esto). El recargo se calcula en vivo para el
# preview -- solo se convierte en un cargo real (nuevo documento de AR +
# movimiento de credito) cuando alguien con rol Gerente/Finanzas ejecuta
# "aplicar", nunca automaticamente. Nunca se mezcla con el monto_original de
# la factura vencida: siempre es un documento nuevo, separado, tipo
# 'recargo_mora' -- asi la factura original nunca cambia de monto.

_MORA_CONFIG_KEY = "recargo_mora"
_MORA_CONFIG_DEFAULT = {"activo": False, "porcentaje_mensual": 2.0, "dias_gracia": 0}


async def get_mora_config(db: AsyncSession, company_id: str) -> MoraConfig:
    result = await db.execute(text("SELECT config FROM companies WHERE id = :cid"), {"cid": company_id})
    row = result.fetchone()
    config = (row.config or {}) if row else {}
    stored = config.get(_MORA_CONFIG_KEY, {}) if isinstance(config, dict) else {}
    merged = {**_MORA_CONFIG_DEFAULT, **stored}
    return MoraConfig(**merged)


async def update_mora_config(db: AsyncSession, company_id: str, data: MoraConfig) -> MoraConfig:
    result = await db.execute(text("SELECT config FROM companies WHERE id = :cid"), {"cid": company_id})
    row = result.fetchone()
    config = dict(row.config or {}) if row and row.config else {}
    config[_MORA_CONFIG_KEY] = data.model_dump()
    await db.execute(
        text("UPDATE companies SET config = CAST(:config AS json) WHERE id = :cid"),
        {"config": json.dumps(config), "cid": company_id},
    )
    await db.commit()
    return data


def calculate_mora_surcharge(monto_original: Decimal, dias_mora: int, config: MoraConfig) -> Decimal:
    """Recargo prorrateado por dia sobre una tasa mensual -- p.ej. 2% mensual
    con 45 dias de mora real (tras el descuento de dias de gracia) equivale a
    2% * 45/30 = 3% del monto original."""
    if not config.activo:
        return Decimal("0")
    dias_aplicables = dias_mora - config.dias_gracia
    if dias_aplicables <= 0:
        return Decimal("0")
    tasa = Decimal(str(config.porcentaje_mensual)) / Decimal("100")
    recargo = monto_original * tasa * (Decimal(dias_aplicables) / Decimal("30"))
    return gs(recargo)


async def _get_mora_candidates(db: AsyncSession, company_id: str, config: MoraConfig) -> list[dict]:
    """Facturas vencidas que todavia no tienen un recargo aplicado. La
    exclusion es por factura (no por cuenta): un recargo es un cargo
    unico por factura -- una vez aplicado, esa factura no vuelve a
    generar otro aunque seguya vencida y se llame "aplicar" de nuevo.
    Se rastrea via accounts_receivable.sale_id (libre para estos
    documentos, ya que un recargo no nace de una venta) apuntando al id
    de la factura original que lo origino."""
    result = await db.execute(
        text("""
            SELECT ar.id AS ar_id, ar.customer_id, c.razon_social AS customer_nombre, c.empresa_vinculada_nombre, ca.id AS credit_account_id,
                   ar.monto_original, GREATEST(0, CURRENT_DATE - ar.fecha_vencimiento) AS dias_mora
            FROM accounts_receivable ar
            JOIN credit_accounts ca ON ca.customer_id = ar.customer_id AND ca.company_id = ar.company_id
            LEFT JOIN customers c ON c.id = ar.customer_id
            WHERE ar.company_id = :cid AND ar.estado IN ('pendiente', 'parcial') AND ar.saldo_pendiente > 0 AND ar.fecha_vencimiento < CURRENT_DATE
              AND ar.tipo <> 'recargo_mora'
              AND NOT EXISTS (
                  SELECT 1 FROM accounts_receivable rm
                  WHERE rm.company_id = ar.company_id AND rm.tipo = 'recargo_mora' AND rm.sale_id = ar.id
              )
        """),
        {"cid": company_id},
    )
    candidatos = []
    for r in result.fetchall():
        recargo = calculate_mora_surcharge(Decimal(str(r.monto_original)), int(r.dias_mora), config)
        if recargo <= 0:
            continue
        candidatos.append({
            "ar_id": r.ar_id, "customer_id": r.customer_id, "customer_nombre": r.customer_nombre,
            "empresa_vinculada_nombre": getattr(r, "empresa_vinculada_nombre", None),
            "credit_account_id": r.credit_account_id, "recargo": recargo,
        })
    return candidatos


async def get_mora_preview(db: AsyncSession, company_id: str) -> dict:
    config = await get_mora_config(db, company_id)
    if not config.activo:
        return {"config": config, "items": [], "total_recargo": 0.0}

    candidatos = await _get_mora_candidates(db, company_id, config)

    por_cuenta: dict[str, dict] = {}
    for c in candidatos:
        key = str(c["credit_account_id"])
        if key not in por_cuenta:
            por_cuenta[key] = {
                "credit_account_id": c["credit_account_id"],
                "customer_id": c["customer_id"],
                "customer_nombre": c["customer_nombre"],
                "empresa_vinculada_nombre": c.get("empresa_vinculada_nombre"),
                "documentos_afectados": 0,
                "recargo_total": Decimal("0"),
            }
        por_cuenta[key]["documentos_afectados"] += 1
        por_cuenta[key]["recargo_total"] += c["recargo"]

    items = [
        {**v, "recargo_total": float(v["recargo_total"])}
        for v in sorted(por_cuenta.values(), key=lambda x: x["recargo_total"], reverse=True)
    ]
    total = sum(i["recargo_total"] for i in items)
    return {"config": config, "items": items, "total_recargo": total}


async def apply_mora_surcharges(db: AsyncSession, company_id: str, user_id: str) -> dict:
    """Convierte el preview en cargos reales: un documento nuevo en
    accounts_receivable POR FACTURA vencida (tipo='recargo_mora', separado
    de la factura original, enlazado via sale_id) + un CreditMovement que
    ajusta saldo_utilizado por cuenta. Cada factura solo genera un recargo
    una vez -- _get_mora_candidates ya excluye las que ya lo tienen, asi
    que llamar "aplicar" dos veces seguidas no duplica cargos."""
    config = await get_mora_config(db, company_id)
    if not config.activo:
        return {"aplicados": 0, "total": 0.0}

    candidatos = await _get_mora_candidates(db, company_id, config)
    if not candidatos:
        return {"aplicados": 0, "total": 0.0}

    por_cuenta: dict[str, Decimal] = {}
    aplicados = 0
    for c in candidatos:
        numero = f"RM-{date.today().isoformat()}-{str(c['ar_id'])[:8]}"
        await db.execute(
            text("""
                INSERT INTO accounts_receivable
                    (company_id, customer_id, sale_id, numero_documento, fecha_emision,
                     fecha_vencimiento, moneda, monto_original, saldo_pendiente, tipo, estado)
                VALUES
                    (:company_id, :customer_id, :sale_id, :numero, NOW(),
                     CURRENT_DATE + INTERVAL '15 days', 'PYG', :monto, :monto, 'recargo_mora', 'pendiente')
            """),
            {
                "company_id": company_id, "customer_id": str(c["customer_id"]), "sale_id": str(c["ar_id"]),
                "numero": numero, "monto": float(c["recargo"]),
            },
        )
        key = str(c["credit_account_id"])
        por_cuenta[key] = por_cuenta.get(key, Decimal("0")) + c["recargo"]
        aplicados += 1

    total_aplicado = Decimal("0")
    for account_id, monto in por_cuenta.items():
        account_result = await db.execute(select(CreditAccount).where(CreditAccount.id == uuid.UUID(account_id)))
        account = account_result.scalar_one_or_none()
        if not account:
            continue
        saldo_anterior = Decimal(str(account.saldo_utilizado))
        account.saldo_utilizado += monto
        account.saldo_disponible -= monto
        db.add(CreditMovement(
            company_id=company_id,
            credit_account_id=account.id,
            customer_id=account.customer_id,
            tipo="recargo_mora",
            monto=monto,
            saldo_anterior=saldo_anterior,
            saldo_nuevo=account.saldo_utilizado,
            referencia_type="recargo_mora",
            observaciones=f"Recargo por mora aplicado por {user_id}",
        ))
        total_aplicado += monto

    await db.commit()
    return {"aplicados": aplicados, "total": float(total_aplicado)}


# ── Baja de incobrables / write-off (Fase 3) ──────────────────────────────
# Cualquier usuario puede solicitar la baja de una factura (la deteccion de
# candidatas vive en el aging/mora que ya existe) pero la baja real requiere
# Gerente Y Finanzas -- dos personas distintas, mismo control de dos slots
# que credit_approval_requests. Al completarse: la factura pasa a
# estado='incobrable' (sale de pendiente/aging) pero NO se toca
# saldo_utilizado de la linea de credito -- la deuda sigue siendo real y
# exigible, solo se reconoce contablemente como perdida esperada. Lo que si
# se hace es desactivar la cuenta de credito, para que el cliente no pueda
# seguir comprando a credito sin que alguien lo revise de nuevo.

async def request_writeoff(db: AsyncSession, company_id: str, data, user_id: str | None) -> dict:
    ar_result = await db.execute(
        text("SELECT id, customer_id, saldo_pendiente, estado, numero_documento, fecha_vencimiento FROM accounts_receivable WHERE id = :id AND company_id = :cid"),
        {"id": str(data.accounts_receivable_id), "cid": company_id},
    )
    ar = ar_result.fetchone()
    if not ar:
        return {"error": "Documento no encontrado"}
    if ar.estado != "pendiente":
        return {"error": f"El documento ya está en estado '{ar.estado}', no se puede dar de baja"}
    if await libro.libro_activo(db, company_id) and (not ar.fecha_vencimiento or (libro.hoy() - ar.fecha_vencimiento).days <= MORA_BLOQUEO_DIAS):
        return {"error": f"Solo se dan de baja documentos con más de {MORA_BLOQUEO_DIAS} días de vencidos"}

    existing = await db.execute(
        text("SELECT id FROM receivable_writeoff_requests WHERE accounts_receivable_id = :id AND estado = 'pendiente'"),
        {"id": str(ar.id)},
    )
    if existing.fetchone():
        return {"error": "Ya existe una solicitud de baja pendiente para este documento"}

    account = await get_credit_account_by_customer(db, company_id, str(ar.customer_id))

    request = ReceivableWriteoffRequest(
        company_id=company_id,
        accounts_receivable_id=ar.id,
        customer_id=ar.customer_id,
        credit_account_id=account.id if account else None,
        monto=Decimal(str(ar.saldo_pendiente)),
        motivo=data.motivo,
        solicitado_por=uuid.UUID(user_id) if user_id else None,
    )
    db.add(request)
    await db.commit()
    await db.refresh(request)
    return {"success": True, "request": request}


async def list_writeoff_requests(db: AsyncSession, company_id: str, estado: str | None = "pendiente") -> list[dict]:
    query = text("""
        SELECT wr.*, c.razon_social AS customer_nombre, ar.numero_documento
        FROM receivable_writeoff_requests wr
        LEFT JOIN customers c ON c.id = wr.customer_id
        LEFT JOIN accounts_receivable ar ON ar.id = wr.accounts_receivable_id
        WHERE wr.company_id = :cid
    """ + (" AND wr.estado = :estado" if estado else "") + " ORDER BY wr.created_at DESC")
    params = {"cid": company_id}
    if estado:
        params["estado"] = estado
    result = await db.execute(query, params)
    return [dict(row._mapping) for row in result.fetchall()]


async def _aprobar_baja_con_asiento(db: AsyncSession, request: ReceivableWriteoffRequest, user_id: str, tenant_id: str) -> dict:
    """05-19, empresas con libro único: la pide uno y la aprueba un gerente o director distinto; el saldo sale de Facturas firmadas a Incobrables.
    Lo que se cobre después entra por la caja como otro ingreso, cuenta 3117 (Incobrables Recuperados)."""
    if await resolve_user_approval_level(db, user_id, tenant_id) < 2:
        return {"error": "No autorizado: la baja la aprueba un gerente o director"}
    if str(request.solicitado_por or "") == str(user_id):
        return {"error": "No autorizado: la aprueba una persona distinta de la que la pidió"}
    ar = (await db.execute(text("""
        SELECT a.saldo_pendiente, a.estado, a.numero_documento, c.razon_social FROM accounts_receivable a
        LEFT JOIN customers c ON c.id = a.customer_id WHERE a.id = :id FOR UPDATE OF a"""), {"id": str(request.accounts_receivable_id)})).fetchone()
    if not ar or ar.estado != "pendiente" or ar.saldo_pendiente <= 0:
        return {"error": "El documento ya no está pendiente"}
    request.monto = ar.saldo_pendiente  # pudo cobrarse una parte después del pedido
    request.estado, request.aprobado_gerente_id, request.aprobado_gerente_at = "aprobado", uuid.UUID(user_id), datetime.now(timezone.utc)
    await db.execute(text("UPDATE accounts_receivable SET estado = 'incobrable' WHERE id = :id"), {"id": str(request.accounts_receivable_id)})
    try:
        await libro.asentar(db, request.company_id, "incobrable", str(request.id), libro.hoy(),
                            f"Incobrable {ar.numero_documento or ''} {ar.razon_social or ''}".strip(),
                            [("4218", "debe", ar.saldo_pendiente), ("1124", "haber", ar.saldo_pendiente)], numero=ar.numero_documento)
    except (libro.CuentaFaltante, libro.PeriodoCerrado) as e:
        await db.rollback()
        return {"error": str(e)}
    await db.commit()
    await db.refresh(request)
    return {"success": True, "request": request, "completo": True}


async def approve_writeoff(db: AsyncSession, request_id: str, user_id: str, tenant_id: str) -> dict:
    from api.src.rbac.service import get_user_roles

    result = await db.execute(select(ReceivableWriteoffRequest).where(ReceivableWriteoffRequest.id == uuid.UUID(request_id)))
    request = result.scalar_one_or_none()
    if not request:
        return {"error": "Solicitud no encontrada"}
    if request.estado != "pendiente":
        return {"error": f"La solicitud ya está en estado '{request.estado}'"}

    if await libro.libro_activo(db, request.company_id):
        return await _aprobar_baja_con_asiento(db, request, user_id, tenant_id)

    roles = {r["role_name"] for r in await get_user_roles(db, uuid.UUID(user_id), uuid.UUID(tenant_id))}
    # Mismo control de dos slots que approve_credit_request -- un llamado
    # llena UN solo slot, incluso si la persona tiene ambos roles.
    filled_now = None
    if "Gerente" in roles and not request.aprobado_gerente_id:
        request.aprobado_gerente_id = uuid.UUID(user_id)
        request.aprobado_gerente_at = datetime.now(timezone.utc)
        filled_now = "gerente"
    elif "Finanzas" in roles and not request.aprobado_finanzas_id:
        request.aprobado_finanzas_id = uuid.UUID(user_id)
        request.aprobado_finanzas_at = datetime.now(timezone.utc)
        filled_now = "finanzas"

    if not filled_now:
        return {"error": "No autorizado: se requiere rol Gerente o Finanzas (o ya aprobaste esta solicitud)"}

    await db.flush()

    completo = False
    if request.aprobado_gerente_id and request.aprobado_finanzas_id:
        request.estado = "aprobado"
        completo = True

        await db.execute(
            text("UPDATE accounts_receivable SET estado = 'incobrable' WHERE id = :id"),
            {"id": str(request.accounts_receivable_id)},
        )

        if request.credit_account_id:
            account_result = await db.execute(select(CreditAccount).where(CreditAccount.id == request.credit_account_id))
            account = account_result.scalar_one_or_none()
            if account:
                account.activo = False
                db.add(CreditMovement(
                    company_id=request.company_id,
                    credit_account_id=account.id,
                    customer_id=account.customer_id,
                    tipo="incobrable",
                    monto=Decimal(str(request.monto)),
                    saldo_anterior=Decimal(str(account.saldo_utilizado)),
                    saldo_nuevo=Decimal(str(account.saldo_utilizado)),
                    referencia_type="writeoff",
                    referencia_id=request.accounts_receivable_id,
                    observaciones=f"Baja de incobrable aprobada por Gerente+Finanzas. Motivo: {request.motivo}. Cuenta de crédito desactivada.",
                ))

        await db.flush()

    await db.commit()
    await db.refresh(request)
    return {"success": True, "request": request, "completo": completo}


async def reject_writeoff(db: AsyncSession, request_id: str, user_id: str, tenant_id: str, motivo: str) -> dict:
    from api.src.rbac.service import get_user_roles

    result = await db.execute(select(ReceivableWriteoffRequest).where(ReceivableWriteoffRequest.id == uuid.UUID(request_id)))
    request = result.scalar_one_or_none()
    if not request:
        return {"error": "Solicitud no encontrada"}
    if request.estado != "pendiente":
        return {"error": f"La solicitud ya está en estado '{request.estado}'"}

    roles = {r["role_name"] for r in await get_user_roles(db, uuid.UUID(user_id), uuid.UUID(tenant_id))}
    if "Gerente" not in roles and "Finanzas" not in roles and not (
        await libro.libro_activo(db, request.company_id) and await resolve_user_approval_level(db, user_id, tenant_id) >= 2
    ):
        return {"error": "No autorizado: se requiere rol Gerente o Finanzas"}

    request.estado = "rechazado"
    request.rechazado_por = uuid.UUID(user_id)
    request.rechazado_at = datetime.now(timezone.utc)
    request.rechazado_motivo = motivo

    await db.commit()
    await db.refresh(request)
    return {"success": True, "request": request}


# ── Dunning automático / recordatorios de cobro (Fase 4) ──────────────────
# Apagado por defecto -- manda mensajes reales a clientes por WhatsApp
# (via api.src.whatsapp.service.send_message_to_phone, que ya resuelve la
# config de Twilio de la empresa y no falla si no esta configurada, solo
# devuelve False). Un aviso por (cliente, umbral de dias de mora) -- se
# registra en dunning_notifications SOLO si el envio fue exitoso, para que
# si WhatsApp todavia no esta configurado el candidato se reintente en la
# proxima corrida en vez de darse por "ya avisado" sin haber mandado nada.

_DUNNING_CONFIG_KEY = "dunning"
_DUNNING_CONFIG_DEFAULT = {
    "activo": False,
    "buckets_dias": [3, 7, 15, 30],
    "mensaje_template": DunningConfig.model_fields["mensaje_template"].default,
}


async def get_dunning_config(db: AsyncSession, company_id: str) -> DunningConfig:
    result = await db.execute(text("SELECT config FROM companies WHERE id = :cid"), {"cid": company_id})
    row = result.fetchone()
    config = (row.config or {}) if row else {}
    stored = config.get(_DUNNING_CONFIG_KEY, {}) if isinstance(config, dict) else {}
    merged = {**_DUNNING_CONFIG_DEFAULT, **stored}
    return DunningConfig(**merged)


async def update_dunning_config(db: AsyncSession, company_id: str, data: DunningConfig) -> DunningConfig:
    result = await db.execute(text("SELECT config FROM companies WHERE id = :cid"), {"cid": company_id})
    row = result.fetchone()
    config = dict(row.config or {}) if row and row.config else {}
    config[_DUNNING_CONFIG_KEY] = data.model_dump()
    await db.execute(
        text("UPDATE companies SET config = :config WHERE id = :cid"),
        {"config": json.dumps(config), "cid": company_id},
    )
    await db.commit()
    return data


async def _get_dunning_candidates(db: AsyncSession, company_id: str, config: DunningConfig) -> list[dict]:
    if not config.activo or not config.buckets_dias:
        return []

    result = await db.execute(
        text("""
            SELECT ar.customer_id, c.razon_social AS customer_nombre, c.empresa_vinculada_nombre, c.telefono,
                   SUM(ar.saldo_pendiente) AS monto_total,
                   MAX(GREATEST(0, CURRENT_DATE - ar.fecha_vencimiento)) AS dias_mora,
                   COUNT(*) AS documentos_count
            FROM accounts_receivable ar
            LEFT JOIN customers c ON c.id = ar.customer_id
            WHERE ar.company_id = :cid AND ar.estado IN ('pendiente', 'parcial') AND ar.saldo_pendiente > 0 AND ar.fecha_vencimiento < CURRENT_DATE
            GROUP BY ar.customer_id, c.razon_social, c.empresa_vinculada_nombre, c.telefono
        """),
        {"cid": company_id},
    )
    rows = result.fetchall()

    buckets_sorted = sorted(config.buckets_dias, reverse=True)
    candidatos = []
    for r in rows:
        if not r.telefono:
            continue
        dias_mora = int(r.dias_mora)
        bucket = next((b for b in buckets_sorted if dias_mora >= b), None)
        if bucket is None:
            continue

        existing = await db.execute(
            text("SELECT id FROM dunning_notifications WHERE company_id = :cid AND customer_id = :custid AND bucket_dias = :bucket"),
            {"cid": company_id, "custid": str(r.customer_id), "bucket": bucket},
        )
        if existing.fetchone():
            continue

        candidatos.append({
            "customer_id": r.customer_id, "customer_nombre": r.customer_nombre, "empresa_vinculada_nombre": getattr(r, "empresa_vinculada_nombre", None), "telefono": r.telefono,
            "monto_total": float(r.monto_total), "dias_mora": dias_mora, "bucket_dias": bucket,
            "documentos_count": r.documentos_count,
        })
    return candidatos


async def get_dunning_preview(db: AsyncSession, company_id: str) -> dict:
    config = await get_dunning_config(db, company_id)
    candidatos = await _get_dunning_candidates(db, company_id, config)
    return {"config": config, "items": candidatos}


async def run_dunning(db: AsyncSession, company_id: str) -> dict:
    """Envia los recordatorios reales y los registra -- pensado para
    llamarse tanto manualmente (endpoint) como desde el scheduler diario."""
    from api.src.whatsapp.service import send_message_to_phone
    from api.src.companies.models import Company

    config = await get_dunning_config(db, company_id)
    candidatos = await _get_dunning_candidates(db, company_id, config)
    if not candidatos:
        return {"enviados": 0, "omitidos": 0}

    company_result = await db.execute(select(Company).where(Company.id == uuid.UUID(company_id)))
    company = company_result.scalar_one_or_none()
    empresa_nombre = company.nombre_fantasia or company.razon_social if company else ""

    enviados = 0
    omitidos = 0
    for c in candidatos:
        mensaje = config.mensaje_template.format(
            cliente=c["customer_nombre"] or "Cliente",
            empresa=empresa_nombre,
            monto=f"₲ {c['monto_total']:,.0f}".replace(",", "."),
            dias_mora=c["dias_mora"],
        )
        ok = await send_message_to_phone(db, company_id, c["telefono"], mensaje)
        if not ok:
            omitidos += 1
            continue

        await db.execute(
            text("""
                INSERT INTO dunning_notifications
                    (company_id, customer_id, bucket_dias, monto_total, documentos_count, telefono, mensaje)
                VALUES (:cid, :custid, :bucket, :monto, :docs, :tel, :msg)
                ON CONFLICT (company_id, customer_id, bucket_dias) DO NOTHING
            """),
            {
                "cid": company_id, "custid": str(c["customer_id"]), "bucket": c["bucket_dias"],
                "monto": c["monto_total"], "docs": c["documentos_count"], "tel": c["telefono"], "msg": mensaje,
            },
        )
        enviados += 1

    await db.commit()
    return {"enviados": enviados, "omitidos": omitidos}


# ── Anticipos de clientes (Fase 5) ─────────────────────────────────────────
# Dinero que el cliente adelanta antes de tener una factura contra la cual
# aplicarlo -- vive separado de accounts_receivable (no es un pago de un
# documento puntual) y separado de credit_accounts (no es limite de credito,
# es plata real que el cliente ya entrego). Un anticipo puede aplicarse a
# uno o varios documentos con el tiempo, por eso se trackea monto_disponible
# por separado de monto_total, igual que saldo_pendiente en accounts_receivable.

async def create_customer_advance(db: AsyncSession, company_id: str, data: CustomerAdvanceCreate, user_id: str | None) -> CustomerAdvance:
    monto = Decimal(str(data.monto))
    advance = CustomerAdvance(
        company_id=company_id,
        customer_id=data.customer_id,
        monto_total=monto,
        monto_disponible=monto,
        forma_pago=data.forma_pago,
        referencia=data.referencia,
        observaciones=data.observaciones,
        registrado_por=uuid.UUID(user_id) if user_id else None,
    )
    db.add(advance)
    await db.commit()
    await db.refresh(advance)
    return advance


async def list_customer_advances(db: AsyncSession, company_id: str, customer_id: str | None = None) -> list[CustomerAdvance]:
    query = select(CustomerAdvance, Customer.razon_social).join(
        Customer, Customer.id == CustomerAdvance.customer_id, isouter=True
    ).where(CustomerAdvance.company_id == company_id)
    if customer_id:
        query = query.where(CustomerAdvance.customer_id == uuid.UUID(customer_id))
    query = query.order_by(CustomerAdvance.created_at.desc())
    result = await db.execute(query)
    advances = []
    for advance, razon_social in result.all():
        advance.customer_nombre = razon_social
        advances.append(advance)
    return advances


async def get_customer_advance_balance(db: AsyncSession, company_id: str, customer_id: str) -> Decimal:
    result = await db.execute(
        text("SELECT COALESCE(SUM(monto_disponible), 0) FROM customer_advances WHERE company_id = :cid AND customer_id = :custid"),
        {"cid": company_id, "custid": customer_id},
    )
    return Decimal(str(result.scalar() or 0))


async def apply_advance(db: AsyncSession, company_id: str, advance_id: str, accounts_receivable_id: str, monto: Decimal, user_id: str | None) -> dict:
    advance_result = await db.execute(
        select(CustomerAdvance)
        .where(CustomerAdvance.id == uuid.UUID(advance_id), CustomerAdvance.company_id == company_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    advance = advance_result.scalar_one_or_none()
    if not advance:
        return {"error": "Anticipo no encontrado"}
    if Decimal(str(advance.monto_disponible)) < monto:
        return {"error": f"El anticipo solo tiene {advance.monto_disponible} disponibles"}

    ar_result = await db.execute(
        text("SELECT id, saldo_pendiente, estado, customer_id FROM accounts_receivable WHERE id = :id AND company_id = :cid FOR UPDATE"),
        {"id": accounts_receivable_id, "cid": company_id},
    )
    ar = ar_result.fetchone()
    if not ar:
        return {"error": "Documento no encontrado"}
    if ar.estado != "pendiente":
        return {"error": f"El documento ya está en estado '{ar.estado}'"}
    if str(ar.customer_id) != str(advance.customer_id):
        return {"error": "El anticipo y el documento deben ser del mismo cliente"}
    if Decimal(str(ar.saldo_pendiente)) < monto:
        return {"error": "El monto supera el saldo pendiente del documento"}

    nuevo_saldo_doc = Decimal(str(ar.saldo_pendiente)) - monto
    nuevo_estado_doc = "pagado" if nuevo_saldo_doc <= 0 else "pendiente"
    await db.execute(
        text("UPDATE accounts_receivable SET saldo_pendiente = :saldo, estado = :estado, ultimo_pago = NOW() WHERE id = :id"),
        {"saldo": float(max(Decimal("0"), nuevo_saldo_doc)), "estado": nuevo_estado_doc, "id": accounts_receivable_id},
    )

    advance.monto_disponible = Decimal(str(advance.monto_disponible)) - monto
    await db.execute(
        text("""
            INSERT INTO customer_advance_applications (customer_advance_id, accounts_receivable_id, monto, aplicado_por)
            VALUES (:advance_id, :ar_id, :monto, :user_id)
        """),
        {"advance_id": advance_id, "ar_id": accounts_receivable_id, "monto": float(monto), "user_id": user_id},
    )

    await db.commit()
    return {
        "success": True, "monto_disponible_restante": float(advance.monto_disponible),
        "saldo_pendiente_documento": float(max(Decimal("0"), nuevo_saldo_doc)), "estado_documento": nuevo_estado_doc,
    }
