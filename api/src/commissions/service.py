from decimal import Decimal, ROUND_HALF_UP
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
import uuid

from sqlalchemy import select, func as sa_func, delete, and_
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.commissions.models import (
    CommissionRule,
    SalesCommission,
    SectionCommissionConfig,
    SectionCommissionMember,
    DEFAULT_SECTION_SCALES,
)
from api.src.commissions.schemas import (
    CommissionRuleCreate,
    CommissionRuleUpdate,
    CommissionBatchPayRequest,
    SectionConfigUpsert,
)
from api.src.sales.models import Sale, SaleItem
from api.src.products.models import Product, ProductCategory, ProductSection
from api.src.auth.models import User
from api.src.petty_cash.models import CostCenter, PettyCashFund

PY_TZ = ZoneInfo("America/Asuncion")


def _today_py() -> date:
    return datetime.now(PY_TZ).date()


def _current_periodo_py() -> str:
    return datetime.now(PY_TZ).strftime("%Y-%m")


def _month_utc_bounds(periodo: str) -> tuple[datetime, datetime]:
    year_s, month_s = periodo.split("-")
    year, month = int(year_s), int(month_s)
    start_local = datetime(year, month, 1, 0, 0, 0, tzinfo=PY_TZ)
    if month == 12:
        end_local = datetime(year + 1, 1, 1, 0, 0, 0, tzinfo=PY_TZ)
    else:
        end_local = datetime(year, month + 1, 1, 0, 0, 0, tzinfo=PY_TZ)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


def _sale_local_date(fecha: datetime | None) -> date:
    if not fecha:
        return _today_py()
    if fecha.tzinfo is None:
        return fecha.replace(tzinfo=timezone.utc).astimezone(PY_TZ).date()
    return fecha.astimezone(PY_TZ).date()


ROLE_SECTOR_MAP = {
    "cajero": "Cajas",
    "vendedor": "Salón / Ventas",
    "supervisor": "Supervisión",
    "admin": "Administración",
    "superadmin": "Administración",
    "operador": "Operaciones",
    "deposito": "Depósito",
}


def _map_role_to_sector(rol: str | None) -> str:
    if not rol:
        return "General"
    key = rol.strip().lower()
    return ROLE_SECTOR_MAP.get(key, rol.strip().replace("_", " ").title())


async def _resolve_user_sectors(db: AsyncSession, company_id: str) -> dict[uuid.UUID, str]:
    sectors: dict[uuid.UUID, str] = {}
    u_res = await db.execute(select(User.id, User.rol))
    for uid, rol in u_res.all():
        sectors[uid] = _map_role_to_sector(rol)

    cc_res = await db.execute(
        select(PettyCashFund.custodio_id, CostCenter.nombre)
        .join(CostCenter, PettyCashFund.cost_center_id == CostCenter.id)
        .where(
            PettyCashFund.company_id == company_id,
            PettyCashFund.activo == True,
            PettyCashFund.custodio_id.isnot(None),
        )
    )
    for custodio_id, cc_nombre in cc_res.all():
        if custodio_id and cc_nombre:
            sectors[custodio_id] = cc_nombre
    return sectors


async def create_rule(db: AsyncSession, data: CommissionRuleCreate) -> dict:
    rule = CommissionRule(**data.model_dump())
    db.add(rule)
    await db.flush()
    await db.refresh(rule)

    if rule.activo:
        if rule.tipo == "monto_fijo_producto" and (rule.monto_fijo or 0) > 0 and rule.producto_ids:
            await _apply_fixed_product_rule(db, str(rule.company_id), rule)
            await db.flush()
        elif rule.tipo != "monto_fijo_producto":
            await calculate_batch_commissions(db, str(rule.company_id))

    v_nombre = None
    if rule.vendedor_id:
        u_res = await db.execute(select(User.nombre).where(User.id == rule.vendedor_id))
        v_nombre = u_res.scalar_one_or_none()

    d = {c.name: getattr(rule, c.name) for c in rule.__table__.columns}
    d["vendedor_nombre"] = v_nombre
    return d


async def get_rule(db: AsyncSession, rule_id: str) -> dict | None:
    result = await db.execute(select(CommissionRule).where(CommissionRule.id == uuid.UUID(rule_id)))
    rule = result.scalar_one_or_none()
    if not rule:
        return None
    v_nombre = None
    if rule.vendedor_id:
        u_res = await db.execute(select(User.nombre).where(User.id == rule.vendedor_id))
        v_nombre = u_res.scalar_one_or_none()
    d = {c.name: getattr(rule, c.name) for c in rule.__table__.columns}
    d["vendedor_nombre"] = v_nombre
    return d


async def list_rules(db: AsyncSession, company_id: str, activo: bool | None = None) -> list[dict]:
    query = (
        select(CommissionRule, User.nombre.label("vendedor_nombre"))
        .outerjoin(User, CommissionRule.vendedor_id == User.id)
        .where(CommissionRule.company_id == company_id)
    )
    if activo is not None:
        query = query.where(CommissionRule.activo == activo)
    query = query.order_by(CommissionRule.nombre)
    result = await db.execute(query)

    records = []
    for rule, v_name in result.all():
        d = {c.name: getattr(rule, c.name) for c in rule.__table__.columns}
        d["vendedor_nombre"] = v_name
        records.append(d)
    return records


async def update_rule(db: AsyncSession, rule_id: str, data: CommissionRuleUpdate) -> dict | None:
    result = await db.execute(select(CommissionRule).where(CommissionRule.id == uuid.UUID(rule_id)))
    rule = result.scalar_one_or_none()
    if not rule:
        return None
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(rule, field, value)
    await db.flush()
    await db.refresh(rule)

    if rule.activo:
        if rule.tipo == "monto_fijo_producto" and (rule.monto_fijo or 0) > 0 and rule.producto_ids:
            await _apply_fixed_product_rule(db, str(rule.company_id), rule)
            await db.flush()
        elif rule.tipo != "monto_fijo_producto":
            await calculate_batch_commissions(db, str(rule.company_id))

    v_nombre = None
    if rule.vendedor_id:
        u_res = await db.execute(select(User.nombre).where(User.id == rule.vendedor_id))
        v_nombre = u_res.scalar_one_or_none()

    d = {c.name: getattr(rule, c.name) for c in rule.__table__.columns}
    d["vendedor_nombre"] = v_nombre
    return d


async def delete_rule(db: AsyncSession, rule_id: str) -> bool:
    result = await db.execute(select(CommissionRule).where(CommissionRule.id == uuid.UUID(rule_id)))
    rule = result.scalar_one_or_none()
    if not rule:
        return False
    await db.delete(rule)
    await db.flush()
    return True


async def list_commissions(
    db: AsyncSession, company_id: str, vendedor_id: str | None = None,
    estado: str | None = None, sector: str | None = None,
    tipo_origen: str | None = None, periodo: str | None = None,
    limit: int = 500, offset: int = 0,
) -> list[dict]:
    user_sectors = await _resolve_user_sectors(db, company_id)
    query = (
        select(
            SalesCommission,
            User.nombre.label("vendedor_nombre"),
            Sale.numero.label("sale_numero"),
            CommissionRule.nombre.label("rule_nombre"),
            ProductSection.nombre.label("section_nombre"),
            Product.nombre.label("product_nombre"),
        )
        .outerjoin(User, SalesCommission.vendedor_id == User.id)
        .outerjoin(Sale, SalesCommission.sale_id == Sale.id)
        .outerjoin(CommissionRule, SalesCommission.rule_id == CommissionRule.id)
        .outerjoin(ProductSection, SalesCommission.section_id == ProductSection.id)
        .outerjoin(Product, SalesCommission.product_id == Product.id)
        .where(SalesCommission.company_id == company_id)
    )
    if vendedor_id:
        query = query.where(SalesCommission.vendedor_id == uuid.UUID(vendedor_id))
    if estado:
        query = query.where(SalesCommission.estado == estado)
    if tipo_origen:
        query = query.where(SalesCommission.tipo_origen == tipo_origen)
    if periodo:
        query = query.where(SalesCommission.periodo == periodo)
    query = query.order_by(SalesCommission.created_at.desc())
    if not sector:
        query = query.limit(limit).offset(offset)
    result = await db.execute(query)

    sector_norm = sector.strip().lower() if sector and sector.strip() else None
    records = []
    for comm, v_name, s_num, r_name, sec_name, prod_name in result.all():
        sec = sec_name or (user_sectors.get(comm.vendedor_id, "General") if comm.vendedor_id else "General")
        if sector_norm and sec.strip().lower() != sector_norm:
            continue
        d = {c.name: getattr(comm, c.name) for c in comm.__table__.columns}
        d["vendedor_nombre"] = v_name or "Vendedor General"
        d["sale_numero"] = s_num or (str(comm.sale_id)[:8] if comm.sale_id else "—")
        d["rule_nombre"] = r_name or (f"Meta Sección {sec_name}" if sec_name else "Regla General")
        d["section_nombre"] = sec_name
        d["product_nombre"] = prod_name
        d["sector"] = sec
        records.append(d)

    if sector_norm:
        return records[offset : offset + limit]
    return records


async def pay_commission(db: AsyncSession, commission_id: str, fecha_pago: date | None = None) -> dict | None:
    result = await db.execute(select(SalesCommission).where(SalesCommission.id == uuid.UUID(commission_id)))
    comm = result.scalar_one_or_none()
    if not comm or comm.estado not in ("calculada", "pendiente"):
        return None
    comm.estado = "pagada"
    comm.fecha_pago = fecha_pago or _today_py()
    await db.flush()
    await db.refresh(comm)

    # Resolve names
    u_res = await db.execute(select(User.nombre).where(User.id == comm.vendedor_id))
    v_nombre = u_res.scalar_one_or_none()

    s_res = await db.execute(select(Sale.numero).where(Sale.id == comm.sale_id))
    s_num = s_res.scalar_one_or_none()
    user_sectors = await _resolve_user_sectors(db, str(comm.company_id))

    d = {c.name: getattr(comm, c.name) for c in comm.__table__.columns}
    d["vendedor_nombre"] = v_nombre
    d["sale_numero"] = s_num
    d["sector"] = user_sectors.get(comm.vendedor_id, "General") if comm.vendedor_id else "General"
    return d


async def get_commission_summary(db: AsyncSession, company_id: str, sector: str | None = None) -> list[dict]:
    user_sectors = await _resolve_user_sectors(db, company_id)
    result = await db.execute(
        select(
            SalesCommission.vendedor_id,
            User.nombre.label("vendedor_nombre"),
            sa_func.sum(SalesCommission.base_calculo).label("total_ventas"),
            sa_func.sum(SalesCommission.monto_comision).label("total_comisiones"),
            sa_func.count(SalesCommission.id).label("cantidad"),
        )
        .outerjoin(User, SalesCommission.vendedor_id == User.id)
        .where(SalesCommission.company_id == company_id)
        .group_by(SalesCommission.vendedor_id, User.nombre)
    )
    rows = result.all()

    sector_norm = sector.strip().lower() if sector and sector.strip() else None
    summary = []
    for row in rows:
        v_id = row.vendedor_id
        sec = user_sectors.get(v_id, "General") if v_id else "General"
        if sector_norm and sec.strip().lower() != sector_norm:
            continue
        pending = await db.execute(
            select(sa_func.sum(SalesCommission.monto_comision)).where(
                SalesCommission.company_id == company_id,
                SalesCommission.vendedor_id == v_id,
                SalesCommission.estado.in_(["calculada", "pendiente"]),
            )
        )
        pendiente = pending.scalar() or 0
        summary.append({
            "vendedor_id": str(v_id) if v_id else None,
            "vendedor_nombre": row.vendedor_nombre or "Vendedor General",
            "sector": sec,
            "total_ventas": float(row.total_ventas or 0),
            "total_comisiones": float(row.total_comisiones or 0),
            "cantidad_operaciones": row.cantidad,
            "pendiente_pago": float(pendiente),
        })

    return summary


async def pay_commissions_batch(
    db: AsyncSession, company_id: str, data: CommissionBatchPayRequest
) -> dict:
    """Marca como pagadas todas las comisiones pendientes filtradas por sector, vendedor o IDs."""
    query = select(SalesCommission).where(
        SalesCommission.company_id == company_id,
        SalesCommission.estado.in_(["calculada", "pendiente"]),
    )
    if data.vendedor_id:
        query = query.where(SalesCommission.vendedor_id == data.vendedor_id)
    if data.commission_ids:
        query = query.where(SalesCommission.id.in_(data.commission_ids))

    result = await db.execute(query)
    comms = list(result.scalars().all())

    sector_norm = data.sector.strip().lower() if data.sector and data.sector.strip() else None
    user_sectors = await _resolve_user_sectors(db, company_id) if sector_norm else {}

    pago_date = data.fecha_pago or _today_py()
    paid_count = 0
    total_monto = Decimal("0")

    for comm in comms:
        if sector_norm:
            sec = user_sectors.get(comm.vendedor_id, "General") if comm.vendedor_id else "General"
            if sec.strip().lower() != sector_norm:
                continue
        comm.estado = "pagada"
        comm.fecha_pago = pago_date
        paid_count += 1
        total_monto += Decimal(str(comm.monto_comision or 0))

    if paid_count > 0:
        await db.flush()

    return {
        "pagadas": paid_count,
        "monto_total": float(total_monto),
        "sector": data.sector,
    }


async def _reconcile_annulled_sale_commissions(db: AsyncSession, company_id: str) -> int:
    """Marca como anuladas las comisiones pendientes cuya venta fue anulada o devuelta."""
    res = await db.execute(
        select(SalesCommission)
        .join(Sale, SalesCommission.sale_id == Sale.id)
        .where(
            SalesCommission.company_id == company_id,
            SalesCommission.estado.in_(["calculada", "pendiente"]),
            Sale.estado != "confirmado",
        )
    )
    annulled = 0
    for comm in res.scalars().all():
        comm.estado = "anulada"
        comm.notas = f"{(comm.notas or '').strip()} [Revertida por anulación/devolución]".strip()
        annulled += 1
    return annulled


async def _apply_fixed_product_rule(
    db: AsyncSession, company_id: str | uuid.UUID, rule: CommissionRule
) -> tuple[int, Decimal]:
    """Calcula e inserta comisiones históricas y vigentes para una regla de monto fijo por producto."""
    comp_uuid = uuid.UUID(str(company_id))
    existing_pairs_res = await db.execute(
        select(SalesCommission.sale_id, SalesCommission.product_id).where(
            SalesCommission.company_id == comp_uuid,
            SalesCommission.rule_id == rule.id,
        )
    )
    existing_pairs = {(r[0], r[1]) for r in existing_pairs_res.all()}

    items_q = (
        select(
            Sale.id.label("sale_id"),
            Sale.user_id.label("user_id"),
            Sale.fecha.label("fecha"),
            SaleItem.product_id.label("product_id"),
            sa_func.coalesce(sa_func.sum(SaleItem.cantidad), 0).label("qty"),
            sa_func.coalesce(sa_func.sum(SaleItem.total), 0).label("base_total"),
        )
        .join(Sale, SaleItem.sale_id == Sale.id)
        .where(
            Sale.company_id == comp_uuid,
            Sale.estado == "confirmado",
            SaleItem.product_id.in_(rule.producto_ids),
        )
        .group_by(Sale.id, Sale.user_id, Sale.fecha, SaleItem.product_id)
        .order_by(Sale.fecha.desc())
    )
    if rule.vendedor_id:
        items_q = items_q.where(Sale.user_id == rule.vendedor_id)

    items_res = await db.execute(items_q)
    monto_fijo_unit = Decimal(str(rule.monto_fijo))
    created_count = 0
    total_monto = Decimal("0")

    for row in items_res.all():
        if (row.sale_id, row.product_id) in existing_pairs:
            continue
        local_d = _sale_local_date(row.fecha)
        if rule.valido_desde and local_d < rule.valido_desde:
            continue
        if rule.valido_hasta and local_d > rule.valido_hasta:
            continue
        qty = Decimal(str(row.qty or 0))
        if qty <= Decimal("0"):
            continue
        monto_com = (qty * monto_fijo_unit).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        if monto_com <= Decimal("0"):
            continue
        qty_lbl = int(qty) if qty == int(qty) else float(qty)
        comm = SalesCommission(
            company_id=comp_uuid,
            rule_id=rule.id,
            sale_id=row.sale_id,
            vendedor_id=row.user_id,
            tipo_origen="producto_caja",
            product_id=row.product_id,
            periodo=local_d.strftime("%Y-%m"),
            cantidad=qty,
            base_calculo=Decimal(str(row.base_total or 0)),
            porcentaje=Decimal("0"),
            monto_comision=monto_com,
            moneda="PYG",
            estado="calculada",
            notas=f"{qty_lbl} u. × ₲ {int(monto_fijo_unit):,}".replace(",", "."),
        )
        db.add(comm)
        existing_pairs.add((row.sale_id, row.product_id))
        created_count += 1
        total_monto += monto_com

    return created_count, total_monto


async def calculate_batch_commissions(db: AsyncSession, company_id: str) -> dict:
    """Calcula comisiones por productos fijos en caja (ej. Telebingo) y por porcentaje general, y revierte anuladas."""
    anuladas = await _reconcile_annulled_sale_commissions(db, company_id)

    rules_res = await db.execute(
        select(CommissionRule).where(CommissionRule.company_id == company_id, CommissionRule.activo == True)
    )
    rules = list(rules_res.scalars().all())
    if not rules:
        default_rule = CommissionRule(
            company_id=company_id,
            nombre="Comisión Estándar Mostrador (1.5%)",
            tipo="porcentaje",
            porcentaje=Decimal("1.50"),
            aplica_a="total",
            activo=True,
        )
        db.add(default_rule)
        await db.flush()
        rules = [default_rule]

    created_count = 0
    total_monto = Decimal("0")

    # 1) Reglas de monto fijo por producto vendido en caja (ej. Telebingo)
    fixed_rules = [r for r in rules if r.tipo == "monto_fijo_producto" and (r.monto_fijo or 0) > 0 and r.producto_ids]
    for rule in fixed_rules:
        c, m = await _apply_fixed_product_rule(db, company_id, rule)
        created_count += c
        total_monto += m

    # 2) Reglas porcentuales generales (comportamiento base)
    pct_rules = [r for r in rules if r.tipo != "monto_fijo_producto"]
    if pct_rules:
        existing_sales = select(SalesCommission.sale_id).where(
            SalesCommission.company_id == company_id,
            SalesCommission.tipo_origen == "venta",
            SalesCommission.sale_id.isnot(None),
        )
        sales_res = await db.execute(
            select(Sale)
            .where(
                Sale.company_id == company_id,
                Sale.estado == "confirmado",
                Sale.id.not_in(existing_sales),
            )
            .order_by(Sale.fecha.desc())
            .limit(200)
        )
        rule = pct_rules[0]
        porc = Decimal(str(rule.porcentaje or "1.5"))
        for sale in sales_res.scalars().all():
            base = Decimal(str(sale.total or 0))
            if base <= Decimal("0") or porc <= Decimal("0"):
                continue
            local_d = _sale_local_date(sale.fecha)
            monto_com = (base * porc / Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            comm = SalesCommission(
                company_id=company_id,
                rule_id=rule.id,
                sale_id=sale.id,
                vendedor_id=sale.user_id,
                tipo_origen="venta",
                periodo=local_d.strftime("%Y-%m"),
                base_calculo=base,
                porcentaje=porc,
                monto_comision=monto_com,
                moneda="PYG",
                estado="calculada",
            )
            db.add(comm)
            created_count += 1
            total_monto += monto_com

    if created_count > 0 or anuladas > 0:
        await db.flush()

    return {
        "calculadas": created_count,
        "anuladas": anuladas,
        "monto_total_comisiones": float(total_monto),
    }


def _pick_section_scale(cumplimiento_pct: Decimal, escalas: list[dict]) -> dict | None:
    if not escalas:
        return None
    sorted_scales = sorted(escalas, key=lambda x: Decimal(str(x.get("min_cumplimiento_pct", 0))))
    matched = None
    for s in sorted_scales:
        if cumplimiento_pct >= Decimal(str(s.get("min_cumplimiento_pct", 0))):
            matched = s
    return matched


async def upsert_section_config(
    db: AsyncSession, company_id: str, section_id: str, data: SectionConfigUpsert
) -> dict:
    sec_uuid = uuid.UUID(section_id)
    comp_uuid = uuid.UUID(company_id)
    sec_res = await db.execute(select(ProductSection).where(ProductSection.id == sec_uuid))
    section = sec_res.scalar_one_or_none()
    if not section:
        raise ValueError("Sección no encontrada")

    cfg_res = await db.execute(
        select(SectionCommissionConfig).where(
            SectionCommissionConfig.company_id == comp_uuid,
            SectionCommissionConfig.section_id == sec_uuid,
        )
    )
    cfg = cfg_res.scalar_one_or_none()
    scales_payload = [
        {"min_cumplimiento_pct": float(s.min_cumplimiento_pct), "porcentaje_comision": float(s.porcentaje_comision)}
        for s in (data.escalas or [])
    ] or list(DEFAULT_SECTION_SCALES)

    if not cfg:
        cfg = SectionCommissionConfig(
            company_id=comp_uuid,
            section_id=sec_uuid,
            meta_venta=data.meta_venta,
            meta_rentabilidad_pct=data.meta_rentabilidad_pct,
            escalas=scales_payload,
            activo=data.activo,
        )
        db.add(cfg)
        await db.flush()
    else:
        cfg.meta_venta = data.meta_venta
        cfg.meta_rentabilidad_pct = data.meta_rentabilidad_pct
        cfg.escalas = scales_payload
        cfg.activo = data.activo
        await db.flush()

    await db.execute(delete(SectionCommissionMember).where(SectionCommissionMember.config_id == cfg.id))
    for m in data.members:
        db.add(
            SectionCommissionMember(
                config_id=cfg.id,
                user_id=m.user_id,
                rol_en_seccion=m.rol_en_seccion,
                porcentaje_reparto=m.porcentaje_reparto,
            )
        )
    await db.flush()
    return {"config_id": str(cfg.id), "section_id": str(sec_uuid), "ok": True}


async def get_sections_tracking(
    db: AsyncSession, company_id: str, periodo: str | None = None
) -> dict:
    """Seguimiento en tiempo real de ventas, rentabilidad y metas por sección (America/Asuncion)."""
    periodo = periodo or _current_periodo_py()
    start_utc, end_utc = _month_utc_bounds(periodo)
    comp_uuid = uuid.UUID(company_id)

    sec_res = await db.execute(
        select(ProductSection)
        .where(ProductSection.company_id == comp_uuid, ProductSection.activo == True)
        .order_by(ProductSection.orden, ProductSection.nombre)
    )
    sections = list(sec_res.scalars().all())

    cfg_res = await db.execute(
        select(SectionCommissionConfig).where(SectionCommissionConfig.company_id == comp_uuid)
    )
    configs = {c.section_id: c for c in cfg_res.scalars().all()}

    mem_res = await db.execute(
        select(SectionCommissionMember, User.nombre)
        .join(SectionCommissionConfig, SectionCommissionMember.config_id == SectionCommissionConfig.id)
        .join(User, SectionCommissionMember.user_id == User.id)
        .where(SectionCommissionConfig.company_id == comp_uuid)
    )
    members_by_cfg: dict[uuid.UUID, list[dict]] = {}
    for m, u_name in mem_res.all():
        members_by_cfg.setdefault(m.config_id, []).append(
            {
                "user_id": str(m.user_id),
                "nombre": u_name,
                "rol_en_seccion": m.rol_en_seccion,
                "porcentaje_reparto": float(m.porcentaje_reparto),
            }
        )

    # Ventas y costos reales por sección en el período (America/Asuncion)
    sales_agg_res = await db.execute(
        select(
            ProductCategory.section_id,
            sa_func.coalesce(sa_func.sum(SaleItem.total), 0).label("venta_neta"),
            sa_func.coalesce(
                sa_func.sum(SaleItem.cantidad * sa_func.coalesce(SaleItem.costo_unitario, Product.ultimo_costo, Product.costo_promedio, 0)), 0
            ).label("costo_total"),
            sa_func.count(sa_func.distinct(Sale.id)).label("tickets"),
        )
        .join(Sale, SaleItem.sale_id == Sale.id)
        .join(Product, SaleItem.product_id == Product.id)
        .join(ProductCategory, Product.categoria_id == ProductCategory.id)
        .where(
            Sale.company_id == comp_uuid,
            Sale.estado == "confirmado",
            Sale.fecha >= start_utc,
            Sale.fecha < end_utc,
            ProductCategory.section_id.isnot(None),
        )
        .group_by(ProductCategory.section_id)
    )
    sales_by_sec = {
        r.section_id: {
            "venta_neta": Decimal(str(r.venta_neta or 0)),
            "costo_total": Decimal(str(r.costo_total or 0)),
            "tickets": int(r.tickets or 0),
        }
        for r in sales_agg_res.all()
    }

    # Estado de liquidación existente para el período
    liq_res = await db.execute(
        select(SalesCommission.section_id, SalesCommission.estado, sa_func.sum(SalesCommission.monto_comision))
        .where(
            SalesCommission.company_id == comp_uuid,
            SalesCommission.tipo_origen == "seccion",
            SalesCommission.periodo == periodo,
            SalesCommission.estado != "anulada",
        )
        .group_by(SalesCommission.section_id, SalesCommission.estado)
    )
    liq_by_sec: dict[uuid.UUID, dict] = {}
    for sid, est, tot in liq_res.all():
        if sid:
            liq_by_sec[sid] = {"estado": est, "monto": float(tot or 0)}

    rows = []
    for sec in sections:
        agg = sales_by_sec.get(sec.id, {"venta_neta": Decimal("0"), "costo_total": Decimal("0"), "tickets": 0})
        venta_neta = agg["venta_neta"]
        costo_total = agg["costo_total"]
        utilidad_bruta = venta_neta - costo_total
        rentabilidad_pct = (
            (utilidad_bruta / venta_neta * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if venta_neta > 0
            else Decimal("0")
        )

        cfg = configs.get(sec.id)
        meta_venta = Decimal(str(cfg.meta_venta)) if cfg else Decimal("0")
        meta_rent_pct = Decimal(str(cfg.meta_rentabilidad_pct)) if cfg else Decimal("0")
        escalas = (cfg.escalas if cfg and cfg.escalas else None) or list(DEFAULT_SECTION_SCALES)
        members = members_by_cfg.get(cfg.id, []) if cfg else []

        cumpl_venta_pct = (
            (venta_neta / meta_venta * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if meta_venta > 0
            else Decimal("0")
        )
        cumpl_rent = (rentabilidad_pct >= meta_rent_pct) if meta_venta > 0 else False
        matched_scale = _pick_section_scale(cumpl_venta_pct, escalas) if (cfg and cfg.activo and meta_venta > 0 and cumpl_rent) else None
        tramo_pct = Decimal(str(matched_scale["porcentaje_comision"])) if matched_scale else Decimal("0")
        comision_total = (
            (venta_neta * tramo_pct / Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            if tramo_pct > 0
            else Decimal("0")
        )

        members_out = []
        for m in members:
            reparto = Decimal(str(m["porcentaje_reparto"]))
            monto_m = (comision_total * reparto / Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            members_out.append({**m, "monto_estimado": float(monto_m)})

        liq_info = liq_by_sec.get(sec.id)
        rows.append(
            {
                "section_id": str(sec.id),
                "section_nombre": sec.nombre,
                "configurado": cfg is not None,
                "activo": cfg.activo if cfg else True,
                "meta_venta": float(meta_venta),
                "meta_rentabilidad_pct": float(meta_rent_pct),
                "escalas": escalas,
                "venta_neta": float(venta_neta),
                "costo_total": float(costo_total),
                "utilidad_bruta": float(utilidad_bruta),
                "rentabilidad_pct": float(rentabilidad_pct),
                "tickets": agg["tickets"],
                "cumplimiento_venta_pct": float(cumpl_venta_pct),
                "cumplimiento_rentabilidad": cumpl_rent,
                "tramo_comision_pct": float(tramo_pct),
                "comision_total_estimada": float(comision_total),
                "members": members_out,
                "ya_calculada": liq_info is not None,
                "estado_liquidacion": liq_info["estado"] if liq_info else None,
            }
        )

    return {"periodo": periodo, "sections": rows}


async def calculate_section_commissions(
    db: AsyncSession, company_id: str, periodo: str, section_id: str | None = None
) -> dict:
    """Genera registros en sales_commissions para las secciones que cumplieron meta/rentabilidad en el período."""
    tracking = await get_sections_tracking(db, company_id, periodo)
    comp_uuid = uuid.UUID(company_id)

    created = 0
    total_monto = Decimal("0")
    for sec in tracking["sections"]:
        if section_id and sec["section_id"] != section_id:
            continue
        if sec["ya_calculada"] or sec["comision_total_estimada"] <= 0 or not sec["members"]:
            continue
        sec_uuid = uuid.UUID(sec["section_id"])
        for m in sec["members"]:
            monto_m = Decimal(str(m["monto_estimado"]))
            if monto_m <= 0:
                continue
            db.add(
                SalesCommission(
                    company_id=comp_uuid,
                    vendedor_id=uuid.UUID(m["user_id"]),
                    tipo_origen="seccion",
                    section_id=sec_uuid,
                    periodo=periodo,
                    base_calculo=Decimal(str(sec["venta_neta"])),
                    porcentaje=Decimal(str(sec["tramo_comision_pct"])),
                    monto_comision=monto_m,
                    moneda="PYG",
                    estado="calculada",
                    notas=(
                        f"{sec['section_nombre']} ({periodo}) | Venta {sec['cumplimiento_venta_pct']}% "
                        f"| Rent {sec['rentabilidad_pct']}% | Reparto {m['porcentaje_reparto']}%"
                    ),
                )
            )
            created += 1
            total_monto += monto_m

    if created > 0:
        await db.flush()
    return {"periodo": periodo, "calculadas": created, "monto_total_comisiones": float(total_monto)}


async def get_cashier_product_summary(
    db: AsyncSession, company_id: str, periodo: str | None = None
) -> list[dict]:
    """Resumen por cajera y producto específico (ej. Telebingo) para liquidar comisiones fijas de caja."""
    comp_uuid = uuid.UUID(company_id)
    query = (
        select(
            SalesCommission.vendedor_id,
            User.nombre.label("cajera_nombre"),
            SalesCommission.product_id,
            Product.nombre.label("producto_nombre"),
            SalesCommission.rule_id,
            CommissionRule.monto_fijo.label("monto_fijo_actual"),
            sa_func.coalesce(sa_func.sum(SalesCommission.cantidad), 0).label("unidades"),
            sa_func.coalesce(sa_func.sum(SalesCommission.monto_comision), 0).label("total_comision"),
            sa_func.count(SalesCommission.id).label("tickets"),
        )
        .outerjoin(User, SalesCommission.vendedor_id == User.id)
        .outerjoin(Product, SalesCommission.product_id == Product.id)
        .outerjoin(CommissionRule, SalesCommission.rule_id == CommissionRule.id)
        .where(
            SalesCommission.company_id == comp_uuid,
            SalesCommission.tipo_origen == "producto_caja",
            SalesCommission.estado != "anulada",
        )
        .group_by(
            SalesCommission.vendedor_id,
            User.nombre,
            SalesCommission.product_id,
            Product.nombre,
            SalesCommission.rule_id,
            CommissionRule.monto_fijo,
        )
    )
    if periodo:
        query = query.where(SalesCommission.periodo == periodo)

    rows = (await db.execute(query)).all()
    out = []
    for r in rows:
        pend_q = select(sa_func.coalesce(sa_func.sum(SalesCommission.monto_comision), 0)).where(
            SalesCommission.company_id == comp_uuid,
            SalesCommission.tipo_origen == "producto_caja",
            SalesCommission.vendedor_id == r.vendedor_id,
            SalesCommission.product_id == r.product_id,
            SalesCommission.estado.in_(["calculada", "pendiente"]),
        )
        if periodo:
            pend_q = pend_q.where(SalesCommission.periodo == periodo)
        pendiente = (await db.execute(pend_q)).scalar() or 0
        out.append(
            {
                "vendedor_id": str(r.vendedor_id) if r.vendedor_id else None,
                "cajera_nombre": r.cajera_nombre or "Cajera",
                "product_id": str(r.product_id) if r.product_id else None,
                "producto_nombre": r.producto_nombre or "Producto",
                "rule_id": str(r.rule_id) if r.rule_id else None,
                "monto_fijo_actual": float(r.monto_fijo_actual or 0),
                "unidades": float(r.unidades or 0),
                "tickets": int(r.tickets or 0),
                "total_comision": float(r.total_comision or 0),
                "pendiente_pago": float(pendiente),
            }
        )
    return out


async def export_commissions_to_sueldok(
    db: AsyncSession, company_id: str, periodo: str, commission_ids: list[uuid.UUID] | None = None
) -> dict:
    """Consolida comisiones pendientes por empleado y las marca como enviadas a SueldOK para el período."""
    comp_uuid = uuid.UUID(company_id)
    query = (
        select(SalesCommission, User.nombre)
        .outerjoin(User, SalesCommission.vendedor_id == User.id)
        .where(
            SalesCommission.company_id == comp_uuid,
            SalesCommission.estado.in_(["calculada", "pendiente"]),
        )
    )
    if commission_ids:
        query = query.where(SalesCommission.id.in_(commission_ids))
    else:
        query = query.where(SalesCommission.periodo == periodo)

    rows = (await db.execute(query)).all()
    today_py = _today_py()
    by_user: dict[str, dict] = {}
    exported_count = 0
    total_monto = Decimal("0")

    for comm, u_name in rows:
        comm.estado = "enviada_sueldok"
        comm.fecha_pago = today_py
        comm.notas = f"{(comm.notas or '').strip()} [Enviado a SueldOK {periodo}]".strip()
        uid_key = str(comm.vendedor_id) if comm.vendedor_id else "sin_usuario"
        entry = by_user.setdefault(
            uid_key,
            {
                "user_id": uid_key,
                "nombre": u_name or "General",
                "seccion": 0.0,
                "producto_caja": 0.0,
                "venta": 0.0,
                "total": 0.0,
            },
        )
        m = float(comm.monto_comision or 0)
        origen = comm.tipo_origen or "venta"
        if origen == "seccion":
            entry["seccion"] += m
        elif origen == "producto_caja":
            entry["producto_caja"] += m
        else:
            entry["venta"] += m
        entry["total"] += m
        exported_count += 1
        total_monto += Decimal(str(comm.monto_comision or 0))

    if exported_count > 0:
        await db.flush()

    return {
        "periodo": periodo,
        "exportadas": exported_count,
        "monto_total": float(total_monto),
        "detalle_empleados": list(by_user.values()),
    }
