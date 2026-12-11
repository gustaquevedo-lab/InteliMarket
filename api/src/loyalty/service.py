from datetime import datetime, timedelta
import uuid

from sqlalchemy import select, func as sa_func, text
from sqlalchemy.ext.asyncio import AsyncSession

from decimal import Decimal
from api.src.loyalty.models import LoyaltyConfig, LoyaltyPoints, LoyaltyReward, LoyaltyRedemption
from api.src.loyalty.schemas import (
    LoyaltyConfigCreate, LoyaltyConfigUpdate, PointsCreate,
    LoyaltyRewardCreate, LoyaltyRewardUpdate, RewardStockEntryCreate, RewardRedeemCreate
)
from api.src.inventory.models import Warehouse, Stock, InventoryMovement
from api.src.purchases.models import Supplier
from api.src.products.models import Product


async def ensure_premios_warehouse(db: AsyncSession, company_id: str) -> Warehouse:
    """Garantiza la existencia del depósito dedicado de premios Extra Club para la empresa."""
    cid = uuid.UUID(company_id) if isinstance(company_id, str) else company_id
    result = await db.execute(
        select(Warehouse).where(
            Warehouse.company_id == cid,
            Warehouse.codigo == "PREMIOS"
        )
    )
    wh = result.scalar_one_or_none()
    if not wh:
        wh = Warehouse(
            company_id=cid,
            codigo="PREMIOS",
            nombre="Depósito Central de Premios Extra Club",
            tipo="premios",
            responsable="Marketing & Fidelidad Extra Club",
            descripcion="Depósito exclusivo para resguardo y control de stock de premios aportados por patrocinadores o adquiridos para canje de socios.",
            activo=True,
        )
        db.add(wh)
        await db.flush()
        await db.refresh(wh)
    return wh


async def get_or_create_config(db: AsyncSession, company_id: str) -> LoyaltyConfig:
    result = await db.execute(
        select(LoyaltyConfig).where(LoyaltyConfig.company_id == uuid.UUID(company_id))
    )
    config = result.scalar_one_or_none()
    if not config:
        config = LoyaltyConfig(company_id=uuid.UUID(company_id))
        db.add(config)
        await db.flush()
        await db.refresh(config)
    return config


async def update_config(db: AsyncSession, company_id: str, data: LoyaltyConfigUpdate) -> LoyaltyConfig | None:
    config = await get_or_create_config(db, company_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(config, field, value)
    await db.flush()
    await db.refresh(config)
    return config


async def earn_points(db: AsyncSession, data: PointsCreate, config: LoyaltyConfig | None = None) -> LoyaltyPoints | None:
    from api.src.customers.models import Customer
    cust = await db.get(Customer, data.customer_id)
    if not cust or not cust.extra_club_numero or not cust.extra_club_numero.strip():
        # No socios de Extra Club no pueden acumular puntos
        return None
    if not config:
        config = await get_or_create_config(db, str(data.company_id))
    vence_en = None
    if config.vencimiento_dias > 0:
        vence_en = datetime.utcnow() + timedelta(days=config.vencimiento_dias)
    pts = LoyaltyPoints(
        company_id=data.company_id,
        customer_id=data.customer_id,
        tipo=data.tipo,
        puntos=data.puntos,
        referencia_tipo=data.referencia_tipo,
        referencia_id=data.referencia_id,
        descripcion=data.descripcion,
        vence_en=vence_en,
    )
    db.add(pts)
    await db.flush()
    await db.refresh(pts)
    return pts


async def get_balance(db: AsyncSession, customer_id: str, company_id: str) -> dict:
    from api.src.customers.models import Customer
    cust = await db.get(Customer, uuid.UUID(customer_id))
    is_member = bool(cust and cust.extra_club_numero and cust.extra_club_numero.strip())

    if not is_member:
        return {
            "customer_id": uuid.UUID(customer_id),
            "total_puntos": 0,
            "puntos_por_vencer": 0,
            "is_member": False,
            "extra_club_numero": None,
        }

    now = datetime.utcnow()
    total = await db.execute(
        select(sa_func.coalesce(sa_func.sum(LoyaltyPoints.puntos), 0)).where(
            LoyaltyPoints.customer_id == uuid.UUID(customer_id),
            LoyaltyPoints.company_id == uuid.UUID(company_id),
        )
    )
    puntos_por_vencer = await db.execute(
        select(sa_func.coalesce(sa_func.sum(LoyaltyPoints.puntos), 0)).where(
            LoyaltyPoints.customer_id == uuid.UUID(customer_id),
            LoyaltyPoints.company_id == uuid.UUID(company_id),
            LoyaltyPoints.vence_en.isnot(None),
            LoyaltyPoints.vence_en <= now,
        )
    )
    return {
        "customer_id": uuid.UUID(customer_id),
        "total_puntos": int(total.scalar() or 0),
        "puntos_por_vencer": int(puntos_por_vencer.scalar() or 0),
        "is_member": True,
        "extra_club_numero": cust.extra_club_numero.strip() if cust.extra_club_numero else None,
    }


async def get_balances_map(db: AsyncSession, company_id: str) -> dict[str, int]:
    """Retorna un mapeo customer_id -> total_puntos para todos los clientes con puntos en la empresa."""
    cid = uuid.UUID(company_id) if isinstance(company_id, str) else company_id
    stmt = (
        select(
            LoyaltyPoints.customer_id,
            sa_func.coalesce(sa_func.sum(LoyaltyPoints.puntos), 0).label("total"),
        )
        .where(LoyaltyPoints.company_id == cid)
        .group_by(LoyaltyPoints.customer_id)
    )
    res = await db.execute(stmt)
    return {str(row[0]): int(row[1]) for row in res.all()}



async def audit_loyalty_points(db: AsyncSession, company_id: str, dry_run: bool = True) -> dict:
    """Auditoría de puntos ExtraClub:
    Verifica si existen puntos acreditados a clientes que no cuenten con membresía
    activa (extra_club_numero). Si dry_run=False, aplica movimientos de ajuste correctivo.
    """
    from sqlalchemy import or_
    from api.src.customers.models import Customer

    cid = uuid.UUID(company_id) if isinstance(company_id, str) else company_id
    stmt = (
        select(
            LoyaltyPoints.customer_id,
            Customer.razon_social,
            Customer.ruc,
            sa_func.sum(LoyaltyPoints.puntos).label("puntos_acumulados"),
            sa_func.count(LoyaltyPoints.id).label("total_movimientos"),
        )
        .join(Customer, Customer.id == LoyaltyPoints.customer_id)
        .where(
            LoyaltyPoints.company_id == cid,
            or_(
                Customer.extra_club_numero.is_(None),
                Customer.extra_club_numero == "",
            ),
        )
        .group_by(LoyaltyPoints.customer_id, Customer.razon_social, Customer.ruc)
        .having(sa_func.sum(LoyaltyPoints.puntos) > 0)
    )
    res = await db.execute(stmt)
    rows = res.all()
    ineligible_customers = []
    total_ineligible_points = 0

    for r in rows:
        pts = int(r.puntos_acumulados or 0)
        total_ineligible_points += pts
        ineligible_customers.append({
            "customer_id": str(r.customer_id),
            "razon_social": r.razon_social,
            "ruc": r.ruc,
            "puntos_acumulados": pts,
            "total_movimientos": r.total_movimientos,
        })

    corrected = False
    if not dry_run and ineligible_customers:
        for ic in ineligible_customers:
            if ic["puntos_acumulados"] > 0:
                corr = LoyaltyPoints(
                    company_id=cid,
                    customer_id=uuid.UUID(ic["customer_id"]),
                    tipo="ajuste",
                    puntos=-ic["puntos_acumulados"],
                    descripcion="Ajuste auditoría ExtraClub: Cliente sin tarjeta de membresía registrada",
                )
                db.add(corr)
        await db.commit()
        corrected = True

    return {
        "company_id": str(company_id),
        "dry_run": dry_run,
        "clientes_no_socios_con_puntos": len(ineligible_customers),
        "total_puntos_inconsistentes": total_ineligible_points,
        "detalles": ineligible_customers,
        "corregido": corrected,
    }


async def get_history(db: AsyncSession, customer_id: str, company_id: str, limit: int = 50) -> list[LoyaltyPoints]:
    result = await db.execute(
        select(LoyaltyPoints).where(
            LoyaltyPoints.customer_id == uuid.UUID(customer_id),
            LoyaltyPoints.company_id == uuid.UUID(company_id),
        ).order_by(LoyaltyPoints.created_at.desc()).limit(limit)
    )
    return list(result.scalars().all())


async def create_reward(db: AsyncSession, data: LoyaltyRewardCreate) -> LoyaltyReward:
    cid = data.company_id
    # Garantizar depósito exclusivo de premios si no vino asignado
    warehouse_id = data.warehouse_id
    if not warehouse_id:
        wh = await ensure_premios_warehouse(db, str(cid))
        warehouse_id = wh.id

    patrocinador_nombre = data.patrocinador_nombre
    if data.supplier_id and not patrocinador_nombre:
        sup_res = await db.execute(select(Supplier).where(Supplier.id == data.supplier_id))
        sup = sup_res.scalar_one_or_none()
        if sup:
            patrocinador_nombre = sup.razon_social

    dump = data.model_dump()
    dump["warehouse_id"] = warehouse_id
    dump["patrocinador_nombre"] = patrocinador_nombre
    reward = LoyaltyReward(**dump)
    db.add(reward)
    await db.flush()
    await db.refresh(reward)

    # Si se especificó stock inicial > 0 y tiene product_id, registrar en Stock del depósito
    if reward.stock and reward.stock > 0 and reward.product_id and reward.warehouse_id:
        st_res = await db.execute(
            select(Stock).where(
                Stock.warehouse_id == reward.warehouse_id,
                Stock.product_id == reward.product_id
            )
        )
        st = st_res.scalar_one_or_none()
        if st:
            st.cantidad += reward.stock
        else:
            st = Stock(
                warehouse_id=reward.warehouse_id,
                product_id=reward.product_id,
                cantidad=reward.stock,
                costo_unitario=reward.costo_referencial or 0
            )
            db.add(st)
        mov = InventoryMovement(
            company_id=cid,
            warehouse_id=reward.warehouse_id,
            product_id=reward.product_id,
            tipo="entrada",
            cantidad=reward.stock,
            costo_unitario=reward.costo_referencial or 0,
            referencia_type="loyalty_reward_init",
            referencia_id=reward.id,
            motivo=f"Alta inicial premio Extra Club {reward.nombre}"
        )
        db.add(mov)
        await db.flush()

    return reward


async def get_reward(db: AsyncSession, reward_id: str) -> LoyaltyReward | None:
    result = await db.execute(select(LoyaltyReward).where(LoyaltyReward.id == uuid.UUID(reward_id)))
    return result.scalar_one_or_none()


async def list_rewards(db: AsyncSession, company_id: str, activo: bool | None = None) -> list[dict]:
    cid = uuid.UUID(company_id)
    query = select(LoyaltyReward).where(LoyaltyReward.company_id == cid)
    if activo is not None:
        query = query.where(LoyaltyReward.activo == activo)
    query = query.order_by(LoyaltyReward.puntos_requeridos)
    result = await db.execute(query)
    rewards = list(result.scalars().all())

    wh_res = await db.execute(select(Warehouse.id, Warehouse.nombre).where(Warehouse.company_id == cid))
    wh_map = {w[0]: w[1] for w in wh_res.all()}

    prod_ids = [r.product_id for r in rewards if r.product_id]
    prod_map = {}
    if prod_ids:
        p_res = await db.execute(select(Product.id, Product.sku).where(Product.id.in_(prod_ids)))
        prod_map = {p[0]: p[1] for p in p_res.all()}

    out = []
    for r in rewards:
        d = {
            "id": r.id,
            "company_id": r.company_id,
            "nombre": r.nombre,
            "descripcion": r.descripcion,
            "puntos_requeridos": r.puntos_requeridos,
            "tipo_recompensa": r.tipo_recompensa,
            "valor_recompensa": r.valor_recompensa,
            "stock": r.stock or 0,
            "imagen_url": r.imagen_url,
            "activo": r.activo,
            "supplier_id": r.supplier_id,
            "product_id": r.product_id,
            "warehouse_id": r.warehouse_id,
            "patrocinador_nombre": r.patrocinador_nombre,
            "aporte_tipo": r.aporte_tipo,
            "unidades_pactadas": r.unidades_pactadas or 0,
            "costo_referencial": r.costo_referencial or 0,
            "notas": r.notas,
            "warehouse_nombre": wh_map.get(r.warehouse_id, "Depósito Central de Premios") if r.warehouse_id else "Depósito Central de Premios",
            "product_sku": prod_map.get(r.product_id),
            "created_at": r.created_at,
            "updated_at": r.updated_at,
        }
        out.append(d)
    return out


async def update_reward(db: AsyncSession, reward_id: str, data: LoyaltyRewardUpdate) -> LoyaltyReward | None:
    reward = await get_reward(db, reward_id)
    if not reward:
        return None

    update_dict = data.model_dump(exclude_unset=True)
    if "supplier_id" in update_dict and update_dict["supplier_id"]:
        sup_res = await db.execute(select(Supplier).where(Supplier.id == update_dict["supplier_id"]))
        sup = sup_res.scalar_one_or_none()
        if sup and not update_dict.get("patrocinador_nombre"):
            update_dict["patrocinador_nombre"] = sup.razon_social

    for field, value in update_dict.items():
        setattr(reward, field, value)
    await db.flush()
    await db.refresh(reward)
    return reward


async def delete_reward(db: AsyncSession, reward_id: str) -> bool:
    reward = await get_reward(db, reward_id)
    if not reward:
        return False
    reward.activo = False
    await db.flush()
    return True


async def add_reward_stock(
    db: AsyncSession,
    reward_id: str,
    cantidad: int,
    remision_proveedor: str | None = None,
    costo_unitario: Decimal | None = None,
    notas: str | None = None,
    user_id: uuid.UUID | None = None,
) -> LoyaltyReward:
    reward = await get_reward(db, reward_id)
    if not reward:
        raise ValueError("Premio no encontrado")
    if cantidad <= 0:
        raise ValueError("La cantidad debe ser mayor a 0")

    if not reward.warehouse_id:
        wh = await ensure_premios_warehouse(db, str(reward.company_id))
        reward.warehouse_id = wh.id

    reward.stock = (reward.stock or 0) + cantidad
    if costo_unitario is not None:
        reward.costo_referencial = costo_unitario

    if reward.product_id and reward.warehouse_id:
        st_res = await db.execute(
            select(Stock).where(
                Stock.warehouse_id == reward.warehouse_id,
                Stock.product_id == reward.product_id
            )
        )
        st = st_res.scalar_one_or_none()
        if st:
            st.cantidad += cantidad
            if costo_unitario:
                st.costo_unitario = costo_unitario
        else:
            st = Stock(
                warehouse_id=reward.warehouse_id,
                product_id=reward.product_id,
                cantidad=cantidad,
                costo_unitario=costo_unitario or reward.costo_referencial or 0
            )
            db.add(st)

        mov = InventoryMovement(
            company_id=reward.company_id,
            warehouse_id=reward.warehouse_id,
            product_id=reward.product_id,
            tipo="entrada",
            cantidad=cantidad,
            costo_unitario=costo_unitario or reward.costo_referencial or 0,
            referencia_type="loyalty_stock_in",
            referencia_id=reward.id,
            motivo=f"Ingreso stock premio {reward.nombre}. Remisión: {remision_proveedor or 'S/N'}. Notas: {notas or 'Patrocinio'}",
            user_id=user_id
        )
        db.add(mov)

    await db.flush()
    await db.refresh(reward)
    return reward


async def redeem_reward(
    db: AsyncSession,
    reward_id: str,
    customer_id: str,
    company_id: str,
    cantidad: int = 1,
    notas: str | None = None,
    user_name: str | None = None,
    user_id: uuid.UUID | None = None,
) -> LoyaltyRedemption:
    reward = await get_reward(db, reward_id)
    if not reward:
        raise ValueError("Premio no encontrado")
    if not reward.activo:
        raise ValueError("El premio se encuentra inactivo")

    current_stock = reward.stock or 0
    if current_stock < cantidad:
        raise ValueError(f"Stock insuficiente en el Depósito de Premios. Disponible: {current_stock}, Solicitado: {cantidad}")

    bal = await get_balance(db, customer_id, company_id)
    puntos_necesarios = reward.puntos_requeridos * cantidad
    if bal["total_puntos"] < puntos_necesarios:
        raise ValueError(
            f"Puntos insuficientes. El socio tiene {bal['total_puntos']:,} pts y se requieren {puntos_necesarios:,} pts."
        )

    # 1. Debitar puntos
    pts = LoyaltyPoints(
        company_id=uuid.UUID(company_id),
        customer_id=uuid.UUID(customer_id),
        tipo="canje",
        puntos=-puntos_necesarios,
        referencia_tipo="loyalty_redemption",
        referencia_id=str(reward.id),
        descripcion=f"Canje de Premio: {reward.nombre} (x{cantidad}) - Patrocinado por {reward.patrocinador_nombre or 'Extra Supermercado'}",
    )
    db.add(pts)

    # 2. Descontar stock del premio
    reward.stock = current_stock - cantidad

    # 3. Descontar stock de inventario si tiene producto vinculado
    if reward.product_id and reward.warehouse_id:
        st_res = await db.execute(
            select(Stock).where(
                Stock.warehouse_id == reward.warehouse_id,
                Stock.product_id == reward.product_id
            )
        )
        st = st_res.scalar_one_or_none()
        if st:
            st.cantidad = max(0, st.cantidad - cantidad)

        mov = InventoryMovement(
            company_id=uuid.UUID(company_id),
            warehouse_id=reward.warehouse_id,
            product_id=reward.product_id,
            tipo="salida",
            cantidad=cantidad,
            costo_unitario=reward.costo_referencial or 0,
            referencia_type="loyalty_redemption",
            referencia_id=reward.id,
            motivo=f"Salida por Canje Extra Club a socio {customer_id}",
            user_id=user_id
        )
        db.add(mov)

    # 4. Crear registro de redención
    comprobante_num = f"CANJE-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    redemption = LoyaltyRedemption(
        company_id=uuid.UUID(company_id),
        customer_id=uuid.UUID(customer_id),
        reward_id=reward.id,
        warehouse_id=reward.warehouse_id,
        supplier_id=reward.supplier_id,
        puntos_canjeados=puntos_necesarios,
        cantidad=cantidad,
        comprobante_numero=comprobante_num,
        entregado_por=user_name or "Atención al Cliente",
        notas=notas,
    )
    db.add(redemption)
    await db.flush()
    await db.refresh(redemption)
    return redemption


async def list_redemptions(db: AsyncSession, company_id: str, limit: int = 50) -> list[LoyaltyRedemption]:
    cid = uuid.UUID(company_id)
    res = await db.execute(
        select(LoyaltyRedemption)
        .where(LoyaltyRedemption.company_id == cid)
        .order_by(LoyaltyRedemption.created_at.desc())
        .limit(limit)
    )
    return list(res.scalars().all())



# ── Tarjetas Extra Club (Zebra ZC300) ─────────────────────────────────────
#
# El numero de socio es un UUID (asi lo generaba el legacy, y asi lo reconoce la
# caja: POSPage.tsx busca un UUID completo al escanear y abre el saldo del
# socio). Por eso el QR de la tarjeta lleva EL UUID PELADO, sin URL ni JSON: si
# se le agrega cualquier cosa, la caja deja de reconocerlo.

import asyncio as _asyncio
import json as _json
import ssl as _ssl
import urllib.request as _urlreq

from sqlalchemy import or_ as _or

from api.src.customers.models import Customer
from api.src.credit_accounts.models import CreditAccount

ZC300_HOST_DEFAULT = "192.168.0.51"


async def listar_socios_tarjeta(
    db: AsyncSession, company_id: str, q: str | None, solo_con_numero: bool, limit: int
) -> list[dict]:
    """Clientes activos con los datos que pueden ir en la tarjeta y su linea de
    credito real (credit_accounts, no las columnas duplicadas de customers)."""
    cid = uuid.UUID(company_id)
    stmt = (
        select(Customer, CreditAccount)
        .outerjoin(
            CreditAccount,
            (CreditAccount.customer_id == Customer.id) & (CreditAccount.activo.is_(True)),
        )
        .where(Customer.company_id == cid, Customer.activo.is_(True))
    )
    if solo_con_numero:
        stmt = stmt.where(Customer.extra_club_numero.isnot(None), Customer.extra_club_numero != "")
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            _or(
                Customer.razon_social.ilike(like),
                Customer.nombre_fantasia.ilike(like),
                Customer.ci.ilike(like),
                Customer.ruc.ilike(like),
                Customer.extra_club_numero.ilike(like),
            )
        )
    # Primero los que ya son socios (tienen numero), despues por nombre.
    stmt = stmt.order_by(Customer.extra_club_numero.is_(None), Customer.razon_social).limit(limit)
    res = await db.execute(stmt)

    out = []
    for c, ca in res.all():
        out.append({
            "customer_id": str(c.id),
            "nombre": (c.razon_social or c.nombre_fantasia or "").strip(),
            "documento": c.ci or c.ruc,
            "ci": c.ci,
            "ruc": c.ruc,
            "telefono": c.telefono,
            "ciudad": c.ciudad,
            "extra_club_numero": (c.extra_club_numero or "").strip() or None,
            "empresa_vinculada": c.empresa_vinculada_nombre,
            "tiene_credito": ca is not None,
            "limite_credito": float(ca.limite_credito) if ca is not None else None,
            "saldo_disponible": float(ca.saldo_disponible) if ca is not None else None,
        })
    return out


async def asignar_numero_socio(db: AsyncSession, company_id: str, customer_id: str) -> dict | None:
    """Le da numero de socio a quien no lo tiene. NUNCA pisa uno existente:
    cambiarlo invalidaria cualquier tarjeta ya impresa con el numero viejo.

    FOR UPDATE: si dos personas emiten la tarjeta del mismo cliente a la vez,
    la segunda espera y encuentra el numero que genero la primera, en vez de
    generar otro distinto."""
    res = await db.execute(
        select(Customer)
        .where(Customer.id == uuid.UUID(customer_id), Customer.company_id == uuid.UUID(company_id))
        .with_for_update()
    )
    c = res.scalar_one_or_none()
    if c is None:
        return None
    actual = (c.extra_club_numero or "").strip()
    if actual:
        return {"extra_club_numero": actual, "asignado_ahora": False}
    c.extra_club_numero = str(uuid.uuid4())
    await db.commit()
    return {"extra_club_numero": c.extra_club_numero, "asignado_ahora": True}


def _leer_json_zc300(host: str, recurso: str) -> dict:
    # La ZC300 trae un certificado autofirmado. Es la red interna del local, y
    # solo se LEE su estado: no se le manda nada por aca.
    ctx = _ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = _ssl.CERT_NONE
    with _urlreq.urlopen(f"https://{host}/{recurso}", timeout=5, context=ctx) as r:
        return _json.loads(r.read().decode("utf-8", "replace"))


def _campo(d: dict, ruta: str):
    """La interfaz de la ZC300 usa claves con puntos ("ribbon.description").
    Se acepta tanto la clave plana como la anidada, por si cambia el firmware."""
    if not isinstance(d, dict):
        return None
    if ruta in d:
        return d[ruta]
    cur = d
    for parte in ruta.split("."):
        if not isinstance(cur, dict) or parte not in cur:
            return None
        cur = cur[parte]
    return cur


def _entero(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


async def estado_impresora_tarjetas(db: AsyncSession, company_id: str) -> dict:
    """Estado real de la ZC300, leido de su propia interfaz: errores, tarjetas,
    cinta. Sirve para avisar ANTES de imprimir, no despues."""
    host = ZC300_HOST_DEFAULT
    try:
        from api.src.label_printing.models import LabelPrinterConfig

        res = await db.execute(
            select(LabelPrinterConfig).where(
                LabelPrinterConfig.company_id == uuid.UUID(company_id),
                LabelPrinterConfig.tipo == "zc300_tarjeta",
            )
        )
        cfg = res.scalar_one_or_none()
        if cfg is not None and cfg.host:
            host = cfg.host
    except Exception:
        pass

    try:
        st, idx = await _asyncio.gather(
            _asyncio.to_thread(_leer_json_zc300, host, "StatusValues.json"),
            _asyncio.to_thread(_leer_json_zc300, host, "IndexValues.json"),
        )
    except Exception as e:
        return {"alcanzable": False, "host": host, "mensaje": f"No se pudo leer la impresora: {e}"}

    s = st.get("status_values", st)
    i = idx.get("index_values", idx)
    err = str(_campo(s, "device.printer_error") or _campo(i, "device.printer_error") or "0").strip()
    msg = " ".join(str(_campo(s, "device.printer_status_msg") or _campo(i, "device.printer_status_msg") or "").split())
    return {
        "alcanzable": True,
        "host": host,
        "estado": _campo(s, "device.printer_state"),
        "error_code": err,
        "con_error": err not in ("0", ""),
        "mensaje": msg,
        "sin_tarjetas": err == "4001" or "out of cards" in msg.lower(),
        "doble_faz": str(_campo(i, "hwconfig.printer_is_dualsided")).lower() in ("true", "yes", "1"),
        "cinta": _campo(i, "ribbon.description"),
        "cinta_codigo": _campo(i, "ribbon.part_number"),
        "paneles_restantes": _entero(_campo(i, "ribbon.panels_remaining")),
        "paneles_iniciales": _entero(_campo(i, "ribbon.initial_panel_count")),
        "total_impresas": _entero(_campo(i, "card.total_printed")),
    }


# ═══════════════════════════════════════════════════════════════
# CONVENIOS CORPORATIVOS — LISTADO, CONSUMO MENSUAL & ANÁLISIS QWEN
# ═══════════════════════════════════════════════════════════════

_CONVENIO_AI_CACHE: dict[tuple[str, str], tuple[float, dict]] = {}
_CONVENIO_AI_TTL_SECONDS = 6 * 3600


async def list_convenios_customers(
    db: AsyncSession,
    company_id: str,
    empresa: str | None = None,
    search: str | None = None,
) -> dict:
    """Lista clientes con convenio corporativo (empresa_vinculada_nombre) + consumo histórico + línea mensual + deuda."""
    from zoneinfo import ZoneInfo
    from sqlalchemy import or_
    from api.src.customers.models import Customer
    from api.src.sales.models import Sale
    from api.src.accounts_receivable.models import Account

    cid = uuid.UUID(company_id)

    # Empresas únicas disponibles para filtro desplegable
    emp_q = await db.execute(
        select(sa_func.trim(Customer.empresa_vinculada_nombre))
        .where(
            Customer.company_id == cid,
            Customer.empresa_vinculada_nombre.isnot(None),
            sa_func.trim(Customer.empresa_vinculada_nombre) != "",
        )
        .distinct()
        .order_by(sa_func.trim(Customer.empresa_vinculada_nombre).asc())
    )
    empresas = [r[0] for r in emp_q.fetchall() if r[0]]

    q = select(Customer).where(
        Customer.company_id == cid,
        Customer.empresa_vinculada_nombre.isnot(None),
        sa_func.trim(Customer.empresa_vinculada_nombre) != "",
    )
    if empresa and empresa.strip():
        q = q.where(sa_func.trim(Customer.empresa_vinculada_nombre).ilike(empresa.strip()))
    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.where(
            or_(
                Customer.razon_social.ilike(term),
                Customer.ci.ilike(term),
                Customer.ruc.ilike(term),
                Customer.empresa_vinculada_nombre.ilike(term),
            )
        )
    q = q.order_by(Customer.empresa_vinculada_nombre.asc(), Customer.razon_social.asc())
    custs = list((await db.execute(q)).scalars().all())
    if not custs:
        return {"empresas": empresas, "items": []}

    cids = [c.id for c in custs]

    # Consumo histórico acumulado por cliente
    sales_q = await db.execute(
        select(
            Sale.customer_id,
            sa_func.coalesce(sa_func.sum(Sale.total), 0),
            sa_func.count(Sale.id),
            sa_func.max(sa_func.coalesce(Sale.fecha, Sale.created_at)),
        )
        .where(
            Sale.company_id == cid,
            Sale.customer_id.in_(cids),
            Sale.estado.in_(["confirmado", "completado", "completada"]),
        )
        .group_by(Sale.customer_id)
    )
    sales_map = {
        r[0]: {
            "consumo_historico": float(r[1] or 0),
            "cantidad_compras": int(r[2] or 0),
            "ultima_compra": r[3],
        }
        for r in sales_q.fetchall()
    }

    # Deuda vigente en cuenta corriente
    debt_q = await db.execute(
        select(
            Account.customer_id,
            sa_func.coalesce(sa_func.sum(Account.saldo_pendiente), 0),
        )
        .where(
            Account.company_id == cid,
            Account.customer_id.in_(cids),
            Account.saldo_pendiente > 0,
            Account.estado != "pagado",
        )
        .group_by(Account.customer_id)
    )
    debt_map = {r[0]: float(r[1] or 0) for r in debt_q.fetchall()}

    asu = ZoneInfo("America/Asuncion")
    items = []
    for c in custs:
        s_info = sales_map.get(c.id, {})
        ult = s_info.get("ultima_compra")
        ult_str = None
        if ult:
            if ult.tzinfo is None:
                ult = ult.replace(tzinfo=timezone.utc)
            ult_str = ult.astimezone(asu).strftime("%d/%m/%Y")
        linea = float(c.limite_credito or c.credito_limite or 0)
        items.append({
            "id": str(c.id),
            "razon_social": c.razon_social,
            "ci": c.ci,
            "ruc": c.ruc,
            "telefono": c.telefono,
            "extra_club_numero": c.extra_club_numero,
            "empresa_vinculada_nombre": (c.empresa_vinculada_nombre or "").strip(),
            "empresa_vinculada_ruc": c.empresa_vinculada_ruc,
            "linea_credito_mensual": linea,
            "consumo_historico": s_info.get("consumo_historico", 0.0),
            "cantidad_compras": s_info.get("cantidad_compras", 0),
            "ultima_compra": ult_str,
            "saldo_deuda": debt_map.get(c.id, 0.0),
        })

    return {"empresas": empresas, "items": items}


def _strip_think_tags(raw: str) -> str:
    import re
    return re.sub(r"<think>.*?</think>\s*", "", raw or "", flags=re.S).strip()


async def get_convenio_customer_detail(
    db: AsyncSession,
    company_id: str,
    customer_id: str,
    include_ai: bool = True,
    force_ai: bool = False,
) -> dict | None:
    """Retorna consumo mensual (America/Asuncion) + análisis de hábitos con Qwen para un cliente de convenio."""
    import time
    import json
    import httpx
    from sqlalchemy import text
    from api.src.customers.models import Customer
    from api.src.accounts_receivable.models import Account
    from api.src.customer360.qwen_service import get_customer_consumption_vector
    from api.src.config import get_settings

    cid_obj = uuid.UUID(customer_id)
    comp_obj = uuid.UUID(company_id)

    cust = await db.get(Customer, cid_obj)
    if not cust or cust.company_id != comp_obj:
        return None

    linea_credito = float(cust.limite_credito or cust.credito_limite or 0)

    # Consumo detallado por mes (últimos 12 meses en America/Asuncion)
    monthly_q = await db.execute(
        text("""
            SELECT
                to_char(COALESCE(s.fecha, s.created_at) AT TIME ZONE 'America/Asuncion', 'YYYY-MM') AS mes,
                COUNT(s.id) AS cantidad_compras,
                COALESCE(SUM(s.total), 0) AS total_consumido
            FROM sales s
            WHERE s.customer_id = :cid
              AND s.company_id = :comp_id
              AND s.estado IN ('confirmado', 'completado', 'completada')
              AND COALESCE(s.fecha, s.created_at) >= (NOW() - INTERVAL '12 months')
            GROUP BY 1
            ORDER BY 1 DESC
        """),
        {"cid": str(cid_obj), "comp_id": str(comp_obj)},
    )
    consumo_mensual = []
    for r in monthly_q.fetchall():
        total_m = float(r.total_consumido or 0)
        pct = round((total_m / linea_credito) * 100, 1) if linea_credito > 0 else 0.0
        consumo_mensual.append({
            "mes": r.mes,
            "cantidad_compras": int(r.cantidad_compras or 0),
            "total_consumido": total_m,
            "pct_linea": pct,
        })

    # Deuda vigente
    debt_q = await db.execute(
        select(sa_func.coalesce(sa_func.sum(Account.saldo_pendiente), 0)).where(
            Account.company_id == comp_obj,
            Account.customer_id == cid_obj,
            Account.saldo_pendiente > 0,
            Account.estado != "pagado",
        )
    )
    saldo_deuda = float(debt_q.scalar() or 0)

    # Vector de consumo (reutiliza customer360) + días/horarios frecuentes en America/Asuncion
    vector = await get_customer_consumption_vector(db, cust)
    habits_q = await db.execute(
        text("""
            SELECT
                EXTRACT(DOW FROM (COALESCE(s.fecha, s.created_at) AT TIME ZONE 'America/Asuncion'))::int AS dow,
                EXTRACT(HOUR FROM (COALESCE(s.fecha, s.created_at) AT TIME ZONE 'America/Asuncion'))::int AS hr,
                COUNT(*) AS cnt
            FROM sales s
            WHERE s.customer_id = :cid
              AND s.company_id = :comp_id
              AND s.estado IN ('confirmado', 'completado', 'completada')
            GROUP BY 1, 2
            ORDER BY cnt DESC
            LIMIT 5
        """),
        {"cid": str(cid_obj), "comp_id": str(comp_obj)},
    )
    dias_es = ["Domingo", "Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado"]
    horarios_top = [
        f"{dias_es[r.dow]} ~{int(r.hr):02d}:00 ({int(r.cnt)} compras)"
        for r in habits_q.fetchall()
        if 0 <= int(r.dow) <= 6
    ]

    ai_analysis = None
    ai_cached = False
    settings = get_settings()
    ai_model = getattr(settings, "ollama_model", None) or "qwen3:4b"

    cache_key = (str(comp_obj), str(cid_obj))
    existing_ia = dict(getattr(cust, "ia_analisis", None) or {})
    db_cached = existing_ia.get("convenio_habitos") if isinstance(existing_ia.get("convenio_habitos"), dict) else None
    cached = _CONVENIO_AI_CACHE.get(cache_key)
    if db_cached and not force_ai and (time.time() - float(db_cached.get("ts", 0)) < _CONVENIO_AI_TTL_SECONDS):
        ai_analysis = db_cached.get("data")
        ai_cached = True
    elif cached and not force_ai and (time.time() - cached[0] < _CONVENIO_AI_TTL_SECONDS):
        ai_analysis = cached[1]
        ai_cached = True
    elif include_ai:
        from sqlalchemy.orm.attributes import flag_modified
        from api.src.customer360.qwen_service import GEMINI_MODEL

        top_prods = vector.get("top_productos", [])[:4]
        prod_by_id = {str(x["product_id"]): x for x in top_prods if x.get("product_id")}
        top_prod_txt = ", ".join(
            f"{x['producto']} [id={x['product_id']}, cat={x['categoria']}, {x['veces']}x, precio={int(x['precio_normal'])}, costo={int(x['costo'])}]"
            for x in top_prods
        ) or "Sin datos"
        meses_txt = ", ".join(
            f"{m['mes']}: Gs. {int(m['total_consumido']):,} ({m['pct_linea']}%)"
            for m in consumo_mensual[:4]
        ) or "Sin datos"
        horarios_txt = "; ".join(horarios_top[:3]) or "Sin datos"

        sys_msg = (
            "Eres el analista comercial IA de Extra Supermercado (Paraguay).\n/no_think\n"
            "Analiza los datos reales del cliente de convenio y responde EXCLUSIVAMENTE un JSON válido en español (sin inventar productos ni IDs): "
            "{\"perfil_comprador\": \"...\", \"habitos_frecuencia\": \"...\", \"categorias_preferidas\": \"...\", "
            "\"salud_crediticia\": \"...\", \"recomendacion_comercial\": \"...\", "
            "\"ofertas_sugeridas\": [{\"product_id\": \"UUID exacto\", \"producto\": \"...\", \"titulo\": \"...\", \"descripcion\": \"...\", \"precio_oferta\": 12345}]}. "
            "Para ofertas_sugeridas elige 2 o 3 productos de la lista con precio_oferta estrictamente mayor al costo y menor al precio normal."
        )
        user_summary = (
            f"Cliente: {cust.razon_social} (Convenio: {cust.empresa_vinculada_nombre}). "
            f"Línea mensual: Gs. {int(linea_credito):,}. Deuda actual: Gs. {int(saldo_deuda):,}. "
            f"Tickets: {vector.get('total_tickets', 0)}. Consumo histórico: Gs. {int(vector.get('total_gastado', 0)):,}. "
            f"Ticket promedio: Gs. {int(vector.get('ticket_promedio', 0)):,}. Días sin comprar: {vector.get('dias_sin_compra', 0)}. "
            f"Horarios frecuentes: {horarios_txt}. Productos top: {top_prod_txt}. Últimos meses: {meses_txt}."
        )

        # 1. Primario rápido: Gemini Flash (~1-2s)
        gemini_key = getattr(settings, "gemini_api_key", "")
        if gemini_key:
            try:
                from google import genai
                from google.genai import types

                g_client = genai.Client(api_key=gemini_key)
                g_resp = await g_client.aio.models.generate_content(
                    model=GEMINI_MODEL,
                    contents=user_summary,
                    config=types.GenerateContentConfig(
                        system_instruction=sys_msg,
                        temperature=0.25,
                        response_mime_type="application/json",
                    ),
                )
                if g_resp.text:
                    ai_analysis = json.loads(g_resp.text)
                    ai_model = GEMINI_MODEL
            except Exception as g_err:
                ai_analysis = None
                _g_err_msg = f"{type(g_err).__name__}: {g_err}"

        # 2. Fallback local: Ollama Qwen
        if not ai_analysis or not isinstance(ai_analysis, dict) or "perfil_comprador" not in ai_analysis:
            ollama_url = (getattr(settings, "ollama_base_url", None) or "http://100.72.38.119:11434/v1").rstrip("/")
            payload = {
                "model": ai_model,
                "messages": [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": user_summary},
                ],
                "temperature": 0.2,
                "max_tokens": 550,
                "stream": False,
                "response_format": {"type": "json_object"},
            }
            if "qwen3" in ai_model.lower():
                payload["reasoning_effort"] = "none"
            try:
                async with httpx.AsyncClient(timeout=90.0) as client:
                    resp = await client.post(f"{ollama_url}/chat/completions", json=payload)
                    if resp.status_code == 200:
                        raw = resp.json().get("choices", [{}])[0].get("message", {}).get("content", "")
                        clean = _strip_think_tags(raw)
                        if "{" in clean and "}" in clean:
                            clean = clean[clean.find("{"):clean.rfind("}") + 1]
                        try:
                            ai_analysis = json.loads(clean)
                        except Exception:
                            ai_analysis = {"perfil_comprador": clean or "Sin datos suficientes para análisis."}
                    else:
                        ai_analysis = {"error": f"Ollama devolvió HTTP {resp.status_code}"}
            except Exception as err:
                ai_analysis = {"error": f"No se pudo conectar con IA ({type(err).__name__}: {err})"}

        # Blindaje de margen para ofertas_sugeridas (nunca debajo de costo + 5%)
        if isinstance(ai_analysis, dict) and isinstance(ai_analysis.get("ofertas_sugeridas"), list):
            safe_offers = []
            for of in ai_analysis["ofertas_sugeridas"][:3]:
                if not isinstance(of, dict):
                    continue
                pid = str(of.get("product_id") or "")
                p_info = prod_by_id.get(pid)
                if not p_info:
                    continue
                p_norm = float(p_info.get("precio_normal") or 0)
                p_cost = float(p_info.get("costo") or 0)
                if p_norm <= 0:
                    continue
                min_safe = round(p_cost * 1.05) if p_cost > 0 else round(p_norm * 0.8)
                raw_val = float(of.get("precio_oferta") or round(p_norm * 0.9))
                safe_val = int(max(min_safe, min(round(p_norm * 0.96), round(raw_val))))
                if safe_val >= p_norm:
                    safe_val = int(round(p_norm * 0.92))
                safe_offers.append({
                    "product_id": pid,
                    "producto": p_info["producto"],
                    "precio_normal": int(p_norm),
                    "precio_oferta": safe_val,
                    "titulo": str(of.get("titulo") or f"Oferta Convenio: {p_info['producto']}")[:120],
                    "descripcion": str(of.get("descripcion") or "Precio especial exclusivo para tu convenio.")[:200],
                })
            ai_analysis["ofertas_sugeridas"] = safe_offers

        if isinstance(ai_analysis, dict) and not ai_analysis.get("error"):
            _CONVENIO_AI_CACHE[cache_key] = (time.time(), ai_analysis)
            existing_ia["convenio_habitos"] = {"ts": time.time(), "model": ai_model, "data": ai_analysis}
            cust.ia_analisis = existing_ia
            flag_modified(cust, "ia_analisis")
            await db.commit()

    return {
        "customer": {
            "id": str(cust.id),
            "razon_social": cust.razon_social,
            "ci": cust.ci,
            "ruc": cust.ruc,
            "telefono": cust.telefono,
            "extra_club_numero": cust.extra_club_numero,
            "empresa_vinculada_nombre": cust.empresa_vinculada_nombre,
            "empresa_vinculada_ruc": cust.empresa_vinculada_ruc,
            "linea_credito_mensual": linea_credito,
            "saldo_deuda": saldo_deuda,
        },
        "resumen": {
            "total_tickets": vector.get("total_tickets", 0),
            "consumo_historico": float(vector.get("total_gastado", 0)),
            "ticket_promedio": float(vector.get("ticket_promedio", 0)),
            "dias_sin_compra": vector.get("dias_sin_compra", 0),
            "horarios_top": horarios_top,
            "top_productos": vector.get("top_productos", []),
        },
        "consumo_mensual": consumo_mensual,
        "ai_analysis": ai_analysis,
        "ai_cached": ai_cached,
        "ai_model": ai_model,
    }
