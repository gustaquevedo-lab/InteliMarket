"""Comisiones de ventas — motor único mensual (Etapa 3.4: reglas 10-16..10-20).

Restricciones:
- No activar las reglas del 17-ago sin aprobación explícita del dueño.
- El código 4059 (depositero grandes cuentas) nunca comisiona.
- Todo monto se redondea hacia arriba con api.src.common.money.gs() (nunca round()).
- El cálculo viejo por venta con regla automática de 1.5% queda retirado (10-20).
"""
from __future__ import annotations

import calendar
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import select, func as sa_func, text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.common.money import gs
from api.src.commissions.models import CommissionRule, SalesCommission
from api.src.commissions.schemas import CommissionRuleCreate, CommissionRuleUpdate
from api.src.sales.models import Sale
from api.src.auth.models import User

EXCLUDED_COMMISSION_CODES = {"4059"}


def _period_bounds(periodo_ym: str) -> tuple[date, date]:
    parts = (periodo_ym or "").strip().split("-")
    if len(parts) != 2:
        raise ValueError("periodo_ym debe tener formato YYYY-MM")
    year, month = int(parts[0]), int(parts[1])
    if not (1 <= month <= 12):
        raise ValueError("Mes inválido en periodo_ym")
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


async def create_rule(db: AsyncSession, data: CommissionRuleCreate) -> dict:
    rule = CommissionRule(**data.model_dump())
    db.add(rule)
    await db.flush()
    await db.refresh(rule)
    v_nombre = None
    if rule.vendedor_id:
        v_nombre = (await db.execute(select(User.nombre).where(User.id == rule.vendedor_id))).scalar_one_or_none()
    d = {c.name: getattr(rule, c.name) for c in rule.__table__.columns}
    d["vendedor_nombre"] = v_nombre
    return d


async def get_rule(db: AsyncSession, rule_id: str) -> dict | None:
    rule = (await db.execute(select(CommissionRule).where(CommissionRule.id == uuid.UUID(rule_id)))).scalar_one_or_none()
    if not rule:
        return None
    v_nombre = None
    if rule.vendedor_id:
        v_nombre = (await db.execute(select(User.nombre).where(User.id == rule.vendedor_id))).scalar_one_or_none()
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
    result = await db.execute(query.order_by(CommissionRule.nombre))
    return [{**{c.name: getattr(rule, c.name) for c in rule.__table__.columns}, "vendedor_nombre": v_name} for rule, v_name in result.all()]


async def update_rule(db: AsyncSession, rule_id: str, data: CommissionRuleUpdate) -> dict | None:
    rule = (await db.execute(select(CommissionRule).where(CommissionRule.id == uuid.UUID(rule_id)))).scalar_one_or_none()
    if not rule:
        return None
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(rule, field, value)
    await db.flush()
    await db.refresh(rule)
    v_nombre = None
    if rule.vendedor_id:
        v_nombre = (await db.execute(select(User.nombre).where(User.id == rule.vendedor_id))).scalar_one_or_none()
    d = {c.name: getattr(rule, c.name) for c in rule.__table__.columns}
    d["vendedor_nombre"] = v_nombre
    return d


async def delete_rule(db: AsyncSession, rule_id: str) -> bool:
    rule = (await db.execute(select(CommissionRule).where(CommissionRule.id == uuid.UUID(rule_id)))).scalar_one_or_none()
    if not rule:
        return False
    await db.delete(rule)
    await db.flush()
    return True


async def list_commissions(
    db: AsyncSession, company_id: str, vendedor_id: str | None = None,
    estado: str | None = None, limit: int = 500, offset: int = 0,
) -> list[dict]:
    query = (
        select(
            SalesCommission,
            User.nombre.label("vendedor_nombre"),
            Sale.numero.label("sale_numero"),
            CommissionRule.nombre.label("rule_nombre"),
        )
        .outerjoin(User, SalesCommission.vendedor_id == User.id)
        .outerjoin(Sale, SalesCommission.sale_id == Sale.id)
        .outerjoin(CommissionRule, SalesCommission.rule_id == CommissionRule.id)
        .where(SalesCommission.company_id == company_id)
    )
    if vendedor_id:
        query = query.where(SalesCommission.vendedor_id == uuid.UUID(vendedor_id))
    if estado:
        query = query.where(SalesCommission.estado == estado)
    result = await db.execute(query.order_by(SalesCommission.created_at.desc()).limit(limit).offset(offset))
    records = []
    for comm, v_name, s_num, r_name in result.all():
        d = {c.name: getattr(comm, c.name) for c in comm.__table__.columns}
        d["vendedor_nombre"] = v_name or "Vendedor General"
        d["sale_numero"] = s_num or (str(comm.sale_id)[:8] if comm.sale_id else "—")
        d["rule_nombre"] = r_name or "Regla General"
        records.append(d)
    return records


async def pay_commission(db: AsyncSession, commission_id: str, fecha_pago: date | None = None) -> dict | None:
    comm = (await db.execute(select(SalesCommission).where(SalesCommission.id == uuid.UUID(commission_id)))).scalar_one_or_none()
    if not comm or comm.estado not in ("calculada", "pendiente"):
        return None
    comm.estado = "pagada"
    comm.fecha_pago = fecha_pago or date.today()
    await db.flush()
    await db.refresh(comm)
    u_res = await db.execute(select(User.nombre).where(User.id == comm.vendedor_id))
    s_res = await db.execute(select(Sale.numero).where(Sale.id == comm.sale_id))
    d = {c.name: getattr(comm, c.name) for c in comm.__table__.columns}
    d["vendedor_nombre"] = u_res.scalar_one_or_none()
    d["sale_numero"] = s_res.scalar_one_or_none()
    return d


async def get_commission_summary(db: AsyncSession, company_id: str) -> list[dict]:
    rows = (await db.execute(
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
    )).all()
    summary = []
    for row in rows:
        pendiente = (await db.execute(
            select(sa_func.sum(SalesCommission.monto_comision)).where(
                SalesCommission.company_id == company_id,
                SalesCommission.vendedor_id == row.vendedor_id,
                SalesCommission.estado.in_(["calculada", "pendiente"]),
            )
        )).scalar() or 0
        summary.append({
            "vendedor_id": str(row.vendedor_id) if row.vendedor_id else None,
            "vendedor_nombre": row.vendedor_nombre or "Vendedor General",
            "total_ventas": float(row.total_ventas or 0),
            "total_comisiones": float(row.total_comisiones or 0),
            "cantidad_operaciones": row.cantidad,
            "pendiente_pago": float(pendiente),
        })
    return summary


async def calculate_batch_commissions(db: AsyncSession, company_id: str) -> dict:
    """Retirado (regla 10-20): no crear reglas de 1.5% ni calcular por venta con IVA."""
    raise RuntimeError(
        "Cálculo por venta retirado (regla 10-20). Use el motor mensual: "
        "GET /api/v1/commissions/monthly-base o POST /api/v1/commissions/simulate-monthly."
    )


async def get_monthly_commission_base(
    db: AsyncSession,
    company_id: str,
    periodo_ym: str,
    dias_mora: int = 60,
    include_breakdown: bool = False,
) -> dict:
    """Reglas 10-18 y 10-19: base de comisión por vendedor en mes calendario:
    venta bruta sin IVA - devoluciones sin IVA (excluye NC por descuento)
    - crédito no cobrado vencido (> dias_mora) + reintegro de crédito cobrado.
    Código 4059 excluido siempre.
    """
    from datetime import timedelta
    p_ini, p_fin = _period_bounds(periodo_ym)
    p_fin_excl = p_fin + timedelta(days=1)
    corte_mora = p_fin - timedelta(days=max(0, int(dias_mora)))

    sales_rows = (await db.execute(
        text("""
            SELECT
                trim(s.vendedor_codigo) AS vendedor_codigo,
                COALESCE(MAX(sr.nombre), MAX(s.vendedor_nombre), trim(s.vendedor_codigo)) AS vendedor_nombre,
                COUNT(*) FILTER (WHERE s.total > 0) AS facturas_cnt,
                COUNT(*) FILTER (WHERE s.total < 0 AND NOT COALESCE(cn.es_descuento, s.es_descuento, false)) AS devoluciones_cnt,
                COUNT(*) FILTER (WHERE s.total < 0 AND COALESCE(cn.es_descuento, s.es_descuento, false)) AS nc_descuento_excl_cnt,
                COALESCE(SUM(CASE WHEN s.total > 0 THEN (s.total - COALESCE(s.iva_10, 0) - COALESCE(s.iva_5, 0)) ELSE 0 END), 0) AS venta_bruta_sin_iva,
                COALESCE(SUM(CASE WHEN s.total < 0 AND NOT COALESCE(cn.es_descuento, s.es_descuento, false)
                                  THEN ABS(s.total - COALESCE(s.iva_10, 0) - COALESCE(s.iva_5, 0)) ELSE 0 END), 0) AS devoluciones_sin_iva,
                COALESCE(SUM(CASE WHEN s.total < 0 AND COALESCE(cn.es_descuento, s.es_descuento, false)
                                  THEN ABS(s.total - COALESCE(s.iva_10, 0) - COALESCE(s.iva_5, 0)) ELSE 0 END), 0) AS nc_descuento_sin_iva,
                COALESCE(SUM(CASE WHEN s.total > 0 THEN s.total ELSE 0 END), 0) AS venta_bruta_con_iva,
                COALESCE(SUM(CASE WHEN s.total < 0 AND NOT COALESCE(cn.es_descuento, s.es_descuento, false)
                                  THEN ABS(s.total) ELSE 0 END), 0) AS devoluciones_con_iva
            FROM sales s
            LEFT JOIN sales_reps sr ON sr.company_id = s.company_id AND sr.funcionario_codigo = trim(s.vendedor_codigo)
            LEFT JOIN (
                SELECT DISTINCT numero, true AS es_descuento
                FROM credit_notes
                WHERE company_id = :cid AND es_descuento = true
            ) cn ON s.total < 0 AND cn.numero = CASE WHEN s.numero LIKE 'NC%' THEN substr(s.numero, 3) ELSE s.numero END
            WHERE s.company_id = :cid
              AND s.estado NOT IN ('anulado', 'cancelado')
              AND s.fecha >= :ini AND s.fecha < :fin_excl
              AND NULLIF(trim(s.vendedor_codigo), '') IS NOT NULL
              AND trim(s.vendedor_codigo) <> ALL(:excl)
            GROUP BY trim(s.vendedor_codigo)
            ORDER BY venta_bruta_sin_iva DESC
        """),
        {"cid": company_id, "ini": p_ini, "fin_excl": p_fin_excl, "excl": list(EXCLUDED_COMMISSION_CODES)},
    )).mappings().all()

    # Crédito no cobrado vencido (> dias_mora) aún no descontado (10-19)
    mora_rows = (await db.execute(
        text("""
            SELECT
                trim(s.vendedor_codigo) AS vendedor_codigo,
                COALESCE(SUM(
                    CASE WHEN s.total > 0
                         THEN (ar.saldo_pendiente / s.total) * (s.total - COALESCE(s.iva_10, 0) - COALESCE(s.iva_5, 0))
                         ELSE ar.saldo_pendiente / 1.1 END
                ), 0) AS mora_sin_iva,
                COUNT(*) AS facturas_mora
            FROM accounts_receivable ar
            JOIN sales s ON s.id = ar.sale_id
            WHERE ar.company_id = :cid
              AND ar.estado IN ('pendiente', 'parcial')
              AND ar.saldo_pendiente > 0
              AND ar.fecha_vencimiento <= :corte_mora
              AND NULLIF(trim(s.vendedor_codigo), '') IS NOT NULL
              AND trim(s.vendedor_codigo) <> ALL(:excl)
              AND NOT EXISTS (
                  SELECT 1 FROM commission_credit_adjustments cca
                  WHERE cca.company_id = ar.company_id
                    AND cca.receivable_id = ar.id
                    AND cca.tipo = 'descuento_mora'
              )
            GROUP BY trim(s.vendedor_codigo)
        """),
        {"cid": company_id, "corte_mora": corte_mora, "excl": list(EXCLUDED_COMMISSION_CODES)},
    )).mappings().all()
    mora_map = {r["vendedor_codigo"]: (int(gs(r["mora_sin_iva"] or 0)), int(r["facturas_mora"] or 0)) for r in mora_rows}

    # Reintegros de facturas previamente descontadas ya cobradas (10-19)
    reint_rows = (await db.execute(
        text("""
            SELECT
                cca.vendedor_codigo,
                COALESCE(SUM(cca.monto_base_sin_iva), 0) AS reintegro_sin_iva,
                COUNT(*) AS facturas_reint
            FROM commission_credit_adjustments cca
            JOIN accounts_receivable ar ON ar.id = cca.receivable_id
            WHERE cca.company_id = :cid
              AND cca.tipo = 'descuento_mora'
              AND (ar.estado = 'pagada' OR ar.saldo_pendiente <= 0)
              AND NOT EXISTS (
                  SELECT 1 FROM commission_credit_adjustments cca2
                  WHERE cca2.company_id = cca.company_id
                    AND cca2.receivable_id = cca.receivable_id
                    AND cca2.tipo = 'reintegro_cobro'
              )
            GROUP BY cca.vendedor_codigo
        """),
        {"cid": company_id},
    )).mappings().all()
    reint_map = {r["vendedor_codigo"]: (int(gs(r["reintegro_sin_iva"] or 0)), int(r["facturas_reint"] or 0)) for r in reint_rows}

    items = []
    tot_bruta = 0
    tot_dev = 0
    tot_mora = 0
    tot_reint = 0
    for r in sales_rows:
        vcod = r["vendedor_codigo"]
        bruta = int(gs(r["venta_bruta_sin_iva"] or 0))
        dev = int(gs(r["devoluciones_sin_iva"] or 0))
        mora, mora_cnt = mora_map.get(vcod, (0, 0))
        reint, reint_cnt = reint_map.get(vcod, (0, 0))
        venta_neta = bruta - dev
        base_com = venta_neta - mora + reint
        tot_bruta += bruta
        tot_dev += dev
        tot_mora += mora
        tot_reint += reint
        items.append({
            "vendedor_codigo": vcod,
            "vendedor_nombre": r["vendedor_nombre"],
            "facturas_cnt": int(r["facturas_cnt"] or 0),
            "devoluciones_cnt": int(r["devoluciones_cnt"] or 0),
            "nc_descuento_excl_cnt": int(r["nc_descuento_excl_cnt"] or 0),
            "venta_bruta_con_iva_gs": int(gs(r["venta_bruta_con_iva"] or 0)),
            "devoluciones_con_iva_gs": int(gs(r["devoluciones_con_iva"] or 0)),
            "venta_bruta_sin_iva_gs": bruta,
            "devoluciones_sin_iva_gs": dev,
            "nc_descuento_excl_sin_iva_gs": int(gs(r["nc_descuento_sin_iva"] or 0)),
            "venta_neta_sin_iva_gs": venta_neta,
            "descuento_credito_mora_gs": mora,
            "facturas_mora_cnt": mora_cnt,
            "reintegro_credito_cobrado_gs": reint,
            "facturas_reintegro_cnt": reint_cnt,
            "base_comisionable_gs": base_com,
        })

    out = {
        "periodo_ym": periodo_ym,
        "periodo_inicio": p_ini.isoformat(),
        "periodo_fin": p_fin.isoformat(),
        "dias_mora": dias_mora,
        "corte_mora": corte_mora.isoformat(),
        "excluded_codes": sorted(EXCLUDED_COMMISSION_CODES),
        "vendedores": len(items),
        "total_venta_bruta_sin_iva_gs": tot_bruta,
        "total_devoluciones_sin_iva_gs": tot_dev,
        "total_venta_neta_sin_iva_gs": tot_bruta - tot_dev,
        "total_descuento_credito_mora_gs": tot_mora,
        "total_reintegro_credito_cobrado_gs": tot_reint,
        "total_base_comisionable_gs": tot_bruta - tot_dev - tot_mora + tot_reint,
        "items": items,
    }

    if include_breakdown:
        bd = (await db.execute(
            text("""
                SELECT
                    trim(s.vendedor_codigo) AS vendedor_codigo,
                    COALESCE(sup.razon_social, 'SIN_PROVEEDOR') AS proveedor,
                    COALESCE(pl.nombre, 'SIN_LINEA') AS linea,
                    COALESCE(SUM(CASE WHEN s.total > 0 THEN (si.total - COALESCE(si.iva_monto, 0))
                                      WHEN s.total < 0 AND NOT COALESCE(cn.es_descuento, s.es_descuento, false)
                                           THEN -ABS(si.total - COALESCE(si.iva_monto, 0))
                                      ELSE 0 END), 0) AS neto_sin_iva
                FROM sales s
                JOIN sale_items si ON si.sale_id = s.id
                JOIN products p ON p.id = si.product_id
                LEFT JOIN suppliers sup ON sup.id = p.supplier_id
                LEFT JOIN product_lines pl ON pl.id = p.linea_id
                LEFT JOIN (
                SELECT DISTINCT numero, true AS es_descuento
                FROM credit_notes
                WHERE company_id = :cid AND es_descuento = true
            ) cn ON s.total < 0 AND cn.numero = CASE WHEN s.numero LIKE 'NC%' THEN substr(s.numero, 3) ELSE s.numero END
                WHERE s.company_id = :cid
                  AND s.estado NOT IN ('anulado', 'cancelado')
                  AND s.fecha >= :ini AND s.fecha < :fin_excl
                  AND NULLIF(trim(s.vendedor_codigo), '') IS NOT NULL
                  AND trim(s.vendedor_codigo) <> ALL(:excl)
                GROUP BY 1, 2, 3
                HAVING COALESCE(SUM(si.total), 0) <> 0
                ORDER BY 1, 4 DESC
            """),
            {"cid": company_id, "ini": p_ini, "fin_excl": p_fin_excl, "excl": list(EXCLUDED_COMMISSION_CODES)},
        )).mappings().all()
        out["breakdown"] = [
            {
                "vendedor_codigo": r["vendedor_codigo"],
                "proveedor": r["proveedor"],
                "linea": r["linea"],
                "neto_sin_iva_gs": int(gs(r["neto_sin_iva"] or 0)),
            }
            for r in bd
        ]
    return out


async def simulate_monthly_settlements(
    db: AsyncSession,
    company_id: str,
    periodo_ym: str,
    modo: str = "base_neta",
    dias_mora: int = 60,
    persist: bool = False,
) -> dict:
    """Regla 10-17: simula liquidación mensual.
    - modo='base_neta': solo calcula base neta sin IVA - devoluciones - mora + reintegro.
    - modo='simulacion_reglas_agosto': usa sales_rep_compensation_config + commission_scale_tiers con gs() (NO round()),
      siempre con estado='simulacion' y requiere_aprobacion_dueno=True (NO activa pago automático).
    """
    base = await get_monthly_commission_base(db, company_id, periodo_ym, dias_mora=dias_mora)
    p_ini, p_fin = _period_bounds(periodo_ym)
    anho, mes = p_ini.year, p_ini.month

    comp_map: dict[str, dict] = {}
    tiers: list[dict] = []
    if modo == "simulacion_reglas_agosto":
        comps = (await db.execute(
            text("""
                SELECT sr.id AS sales_rep_id, sr.funcionario_codigo, c.comision_base_pct, c.movilidad_base_gs
                FROM sales_rep_compensation_config c
                JOIN sales_reps sr ON sr.id = c.sales_rep_id
                WHERE c.company_id = :cid AND c.activo = true
            """),
            {"cid": company_id},
        )).mappings().all()
        comp_map = {str(r["funcionario_codigo"]).strip(): dict(r) for r in comps if r["funcionario_codigo"]}
        tier_rows = (await db.execute(
            text("""
                SELECT min_cumplimiento_pct, max_cumplimiento_pct, factor_comision_pct, factor_movilidad_pct, bono_adicional_gs
                FROM commission_scale_tiers
                WHERE company_id = :cid AND activo = true
                ORDER BY min_cumplimiento_pct ASC
            """),
            {"cid": company_id},
        )).mappings().all()
        tiers = [dict(r) for r in tier_rows]

    def _pick_tier(pct: Decimal) -> dict:
        for t in tiers:
            lo = Decimal(str(t["min_cumplimiento_pct"] or 0))
            hi = Decimal(str(t["max_cumplimiento_pct"])) if t["max_cumplimiento_pct"] is not None else Decimal("9999")
            if lo <= pct <= hi:
                return t
        return {"factor_comision_pct": 100, "factor_movilidad_pct": 100, "bono_adicional_gs": 0}

    results = []
    total_liq = 0
    for it in base["items"]:
        vcod = it["vendedor_codigo"]
        base_com = max(0, it["base_comisionable_gs"])
        com_pct = Decimal("0")
        mov_base = 0
        f_com = Decimal("100")
        f_mov = Decimal("100")
        bono = 0
        m_com = 0
        m_mov = 0
        rep_id = None
        if modo == "simulacion_reglas_agosto" and vcod in comp_map:
            cfg = comp_map[vcod]
            rep_id = str(cfg["sales_rep_id"])
            com_pct = Decimal(str(cfg["comision_base_pct"] or 0))
            mov_base = int(gs(cfg["movilidad_base_gs"] or 0))
            tier = _pick_tier(Decimal("100"))
            f_com = Decimal(str(tier["factor_comision_pct"] or 100))
            f_mov = Decimal(str(tier["factor_movilidad_pct"] or 100))
            bono = int(gs(tier["bono_adicional_gs"] or 0))
            m_com = int(gs(Decimal(str(base_com)) * com_pct / Decimal("100") * f_com / Decimal("100")))
            m_mov = int(gs(Decimal(str(mov_base)) * f_mov / Decimal("100")))
        tot_rep = m_com + m_mov + bono
        total_liq += tot_rep

        row_out = {
            **it,
            "sales_rep_id": rep_id,
            "modo": modo,
            "comision_base_pct": float(com_pct),
            "factor_escala_comision_pct": float(f_com),
            "monto_comision_gs": m_com,
            "movilidad_base_gs": mov_base,
            "factor_escala_movilidad_pct": float(f_mov),
            "monto_movilidad_gs": m_mov,
            "bono_superavit_gs": bono,
            "total_liquidado_gs": tot_rep,
            "estado": "simulacion",
            "requiere_aprobacion_dueno": True,
        }
        results.append(row_out)

        row_out["settlement_id"] = None
        if persist and rep_id:
            await db.execute(
                text("""
                    DELETE FROM monthly_commission_settlements
                    WHERE company_id = :cid AND sales_rep_id = :rid
                      AND periodo_anho = :anho AND periodo_mes = :mes
                      AND estado = 'simulacion'
                """),
                {"cid": company_id, "rid": rep_id, "anho": anho, "mes": mes},
            )
            insertado = await db.execute(
                text("""
                    INSERT INTO monthly_commission_settlements
                        (id, company_id, sales_rep_id, periodo_mes, periodo_anho, periodo_inicio, periodo_fin,
                         venta_neta_gs, venta_bruta_sin_iva_gs, devoluciones_sin_iva_gs,
                         descuento_credito_mora_gs, reintegro_credito_cobrado_gs,
                         comision_base_pct, factor_escala_comision_pct, monto_comision_gs,
                         movilidad_base_gs, factor_escala_movilidad_pct, monto_movilidad_gs,
                         bono_superavit_gs, total_liquidado_gs, modo, estado, requiere_aprobacion_dueno, notas)
                    VALUES
                        (gen_random_uuid(), :cid, :rid, :mes, :anho, :ini, :fin,
                         :vneta, :vbruta, :dev, :mora, :reint,
                         :cpct, :fcom, :mcom, :movb, :fmov, :mmov, :bono, :tot,
                         :modo, 'simulacion', true,
                         'Simulación — requiere aprobación explícita del dueño antes de pagar.')
                    ON CONFLICT (company_id, sales_rep_id, periodo_mes, periodo_anho) DO NOTHING
                    RETURNING id
                """),
                {
                    "cid": company_id, "rid": rep_id, "mes": mes, "anho": anho, "ini": p_ini, "fin": p_fin,
                    "vneta": it["venta_neta_sin_iva_gs"], "vbruta": it["venta_bruta_sin_iva_gs"],
                    "dev": it["devoluciones_sin_iva_gs"], "mora": it["descuento_credito_mora_gs"],
                    "reint": it["reintegro_credito_cobrado_gs"], "cpct": com_pct, "fcom": f_com,
                    "mcom": m_com, "movb": mov_base, "fmov": f_mov, "mmov": m_mov, "bono": bono,
                    "tot": tot_rep, "modo": modo,
                },
            )
            # Sin id: ya hay una liquidación aprobada para ese vendedor y mes; no se pisa.
            nuevo = insertado.scalar_one_or_none()
            row_out["settlement_id"] = str(nuevo) if nuevo else None

    return {
        "periodo_ym": periodo_ym,
        "modo": modo,
        "estado": "simulacion",
        "requiere_aprobacion_dueno": True,
        "advertencia": "Las reglas del 17-ago NO están activadas para pago. Se requiere aprobación explícita del dueño.",
        "vendedores": len(results),
        "total_base_comisionable_gs": base["total_base_comisionable_gs"],
        "total_liquidado_simulado_gs": total_liq,
        "items": results,
    }


async def approve_monthly_settlement(
    db: AsyncSession,
    company_id: str,
    settlement_id: str,
    user_id: str,
    aprobacion_dueno_confirmada: bool = False,
) -> dict:
    """Bloquea aprobación si las reglas del 17-ago no tienen aprobación explícita del dueño."""
    row = (await db.execute(
        text("SELECT id, estado, modo, requiere_aprobacion_dueno, total_liquidado_gs FROM monthly_commission_settlements WHERE id = :id AND company_id = :cid"),
        {"id": settlement_id, "cid": company_id},
    )).first()
    if not row:
        raise ValueError("Liquidación mensual no encontrada.")
    if row.estado != "simulacion":
        raise ValueError(f"La liquidación ya está '{row.estado}'.")
    if row.requiere_aprobacion_dueno and not aprobacion_dueno_confirmada:
        raise ValueError(
            "No se puede aprobar sin aprobación explícita del dueño (aprobacion_dueno_confirmada=true)."
        )
    now_utc = datetime.now(timezone.utc)
    await db.execute(
        text("""
            UPDATE monthly_commission_settlements
            SET estado = 'aprobada', aprobado_por = :uid, aprobado_at = :now, updated_at = :now
            WHERE id = :id AND company_id = :cid
        """),
        {"uid": user_id, "now": now_utc, "id": settlement_id, "cid": company_id},
    )
    return {"id": settlement_id, "estado": "aprobada", "total_liquidado_gs": int(row.total_liquidado_gs or 0)}
