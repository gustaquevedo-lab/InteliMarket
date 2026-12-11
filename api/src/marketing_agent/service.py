"""Gerente de Marketing IA (CMO Virtual) -- Inteligencia Híbrida, RFM Real y Sincronización Tripartita.

Opera 100% sobre la base de datos de Extra Supermercado:
- 7.856 clientes en cupones_clientes con teléfono, documento y barrio.
- 278.020 líneas de consumo en cupon_ticket_items para detección de productos favoritos.
- Conexión viva con el CFO Virtual (sobre-stock y piso de margen) y el Copiloto Comercial (CSO).
- Impacto real en cajas físicas vía tabla promotions.
- Memoria corporativa permanente en company_business_rules.
"""

from datetime import datetime, timezone, date, timedelta
from decimal import Decimal
import json
import logging
import re
import secrets
import uuid
import zoneinfo
from typing import Optional, List, Dict, Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.finance_agent.service import get_inter_agent_sync, get_liquidity_control_tower
from api.src.marketing_agent.schemas import (
    CustomerSegment, CampaignSuggestion, CustomerProfileDetail, TopProductHabit,
    TripartiteSyncResponse, DirectiveItem, MarketingDashboard, LearnedRuleItem,
    PromotionPulseItem
)

logger = logging.getLogger("cmo_marketing_service")
PARAGUAY_TZ = zoneinfo.ZoneInfo("America/Asuncion")

VIP_MIN_GASTO_GS = 1_500_000  # ₲ 1.500.000 gasto acumulado para VIP en retail
DIAS_CHURN_RIESGO = 20        # > 20 días sin comprar en retail = riesgo de fuga


_LAST_LIVE_SYNC_AT: Dict[str, float] = {}


async def _sync_cupones_from_live_sales(db: AsyncSession, company_id: str, force: bool = False) -> None:
    """Sincroniza en tiempo real cupones_clientes con las ventas confirmadas de POS (`sales`) por documento."""
    import time as _time
    now_mono = _time.monotonic()
    last_ts = _LAST_LIVE_SYNC_AT.get(str(company_id), 0.0)
    if not force and (now_mono - last_ts) < 300.0:
        return
    _LAST_LIVE_SYNC_AT[str(company_id)] = now_mono
    try:
        async with db.begin_nested():
            await db.execute(text("""
                WITH live_cust AS (
                    SELECT
                        regexp_replace(split_part(COALESCE(NULLIF(c.ruc, 'S/R'), c.ci, ''), '-', 1), '[^0-9]', '', 'g') AS doc_root,
                        MAX(COALESCE(s.fecha, s.created_at)) AS max_sale_at,
                        SUM(CASE WHEN COALESCE(s.fecha, s.created_at) > COALESCE(cc_ref.ult_base, TIMESTAMP '1970-01-01 00:00:00+00') THEN COALESCE(s.total, 0) ELSE 0 END) AS extra_total,
                        COUNT(CASE WHEN COALESCE(s.fecha, s.created_at) > COALESCE(cc_ref.ult_base, TIMESTAMP '1970-01-01 00:00:00+00') THEN 1 END) AS extra_count
                    FROM sales s
                    JOIN customers c ON s.customer_id = c.id
                    LEFT JOIN LATERAL (
                        SELECT MAX(cc2.ultimo_consumo) AS ult_base
                        FROM cupones_clientes cc2
                        WHERE cc2.company_id = CAST(:cid AS uuid)
                          AND regexp_replace(split_part(COALESCE(cc2.documento, ''), '-', 1), '[^0-9]', '', 'g') =
                              regexp_replace(split_part(COALESCE(NULLIF(c.ruc, 'S/R'), c.ci, ''), '-', 1), '[^0-9]', '', 'g')
                    ) cc_ref ON TRUE
                    WHERE s.company_id = CAST(:cid AS uuid)
                      AND s.customer_id IS NOT NULL
                      AND s.estado IN ('confirmado', 'completado', 'completada')
                      AND regexp_replace(split_part(COALESCE(NULLIF(c.ruc, 'S/R'), c.ci, ''), '-', 1), '[^0-9]', '', 'g') <> ''
                    GROUP BY 1
                )
                UPDATE cupones_clientes cc
                SET
                    ultimo_consumo = GREATEST(COALESCE(cc.ultimo_consumo, lc.max_sale_at), lc.max_sale_at),
                    total_gastado = COALESCE(cc.total_gastado, 0) + COALESCE(lc.extra_total, 0),
                    cantidad_compras = COALESCE(cc.cantidad_compras, 0) + COALESCE(lc.extra_count, 0),
                    ticket_promedio = CASE
                        WHEN (COALESCE(cc.cantidad_compras, 0) + COALESCE(lc.extra_count, 0)) > 0
                        THEN (COALESCE(cc.total_gastado, 0) + COALESCE(lc.extra_total, 0)) / (COALESCE(cc.cantidad_compras, 0) + COALESCE(lc.extra_count, 0))
                        ELSE COALESCE(cc.ticket_promedio, 0)
                    END,
                    updated_at = NOW()
                FROM live_cust lc
                WHERE cc.company_id = CAST(:cid AS uuid)
                  AND regexp_replace(split_part(COALESCE(cc.documento, ''), '-', 1), '[^0-9]', '', 'g') = lc.doc_root
                  AND (cc.ultimo_consumo IS NULL OR lc.max_sale_at > cc.ultimo_consumo)
            """), {"cid": company_id})

            # Insertar clientes reales de `customers` + `sales` que aún no existían en `cupones_clientes`
            await db.execute(text("""
                WITH live_new AS (
                    SELECT
                        regexp_replace(split_part(COALESCE(NULLIF(c.ruc, 'S/R'), c.ci, ''), '-', 1), '[^0-9]', '', 'g') AS doc_root,
                        MAX(COALESCE(NULLIF(c.ruc, 'S/R'), c.ci)) AS documento,
                        MAX(c.razon_social) AS nombre,
                        MAX(c.telefono) AS telefono,
                        MAX(c.direccion) AS direccion,
                        MAX(COALESCE(NULLIF(c.ciudad, ''), 'Pedro Juan Caballero')) AS ciudad,
                        SUM(COALESCE(s.total, 0)) AS total_gastado,
                        COUNT(s.id) AS cantidad_compras,
                        AVG(COALESCE(s.total, 0)) AS ticket_promedio,
                        MAX(COALESCE(s.fecha, s.created_at)) AS ultimo_consumo
                    FROM sales s
                    JOIN customers c ON s.customer_id = c.id
                    WHERE s.company_id = CAST(:cid AS uuid)
                      AND s.customer_id IS NOT NULL
                      AND s.estado IN ('confirmado', 'completado', 'completada')
                      AND regexp_replace(split_part(COALESCE(NULLIF(c.ruc, 'S/R'), c.ci, ''), '-', 1), '[^0-9]', '', 'g') <> ''
                      AND UPPER(COALESCE(c.razon_social, '')) NOT LIKE '%CONSUMIDOR FINAL%'
                      AND UPPER(COALESCE(c.razon_social, '')) NOT LIKE '%SIN NOMBRE%'
                    GROUP BY 1
                )
                INSERT INTO cupones_clientes (
                    company_id, documento, nombre, telefono, direccion, ciudad,
                    total_gastado, cantidad_compras, ticket_promedio, ultimo_consumo, activo
                )
                SELECT
                    CAST(:cid AS uuid), ln.documento, LEFT(COALESCE(ln.nombre, 'Cliente'), 200),
                    ln.telefono, ln.direccion, COALESCE(ln.ciudad, 'Pedro Juan Caballero'),
                    ln.total_gastado, ln.cantidad_compras, ln.ticket_promedio, ln.ultimo_consumo, TRUE
                FROM live_new ln
                WHERE NOT EXISTS (
                    SELECT 1 FROM cupones_clientes cc
                    WHERE cc.company_id = CAST(:cid AS uuid)
                      AND regexp_replace(split_part(COALESCE(cc.documento, ''), '-', 1), '[^0-9]', '', 'g') = ln.doc_root
                )
            """), {"cid": company_id})
    except Exception as e:
        logger.warning(f"[MarketingAgent] No se pudo sincronizar ventas POS vivas en cupones_clientes: {e}")


async def get_real_rfm_segments(db: AsyncSession, company_id: str) -> Dict[str, Any]:
    """Calcula la segmentación RFM viva sobre cupones_clientes y sales de Extra Supermercado."""
    now = datetime.now(PARAGUAY_TZ)
    await _sync_cupones_from_live_sales(db, company_id)
    
    # 1. Agregado de cupones_clientes con compras y último consumo
    q = text("""
        SELECT 
            id,
            documento,
            nombre,
            telefono,
            barrio,
            ciudad,
            COALESCE(ticket_promedio, 0) as ticket_promedio,
            COALESCE(total_gastado, 0) as total_gastado,
            COALESCE(cantidad_compras, 0) as cantidad_compras,
            ultimo_consumo
        FROM cupones_clientes
        WHERE company_id = :cid AND activo = true
        ORDER BY total_gastado DESC
    """)
    rows = (await db.execute(q, {"cid": company_id})).fetchall()
    
    total_fidelizados = len(rows)
    champions_vip = []
    frecuentes = []
    vip_inactivos = []
    ocasionales = []
    
    for r in rows:
        cid_str = str(r[0])
        doc = str(r[1])
        nom = str(r[2])
        tel = str(r[3]) if r[3] else None
        barrio = str(r[4]) if r[4] else "Centro"
        ciudad = str(r[5]) if r[5] else "Pedro Juan Caballero"
        t_prom = float(r[6] or 0)
        t_gast = float(r[7] or 0)
        c_comp = int(r[8] or 0)
        u_cons = r[9]
        u_cons_py = u_cons.astimezone(PARAGUAY_TZ) if (u_cons and getattr(u_cons, "tzinfo", None) is not None) else u_cons
        dias_inactivo = max(0, (now.date() - u_cons_py.date()).days) if u_cons_py else 60
        
        cli_obj = {
            "id": cid_str,
            "documento": doc,
            "nombre": nom,
            "telefono": tel,
            "barrio": barrio,
            "ciudad": ciudad,
            "ticket_promedio": t_prom,
            "total_gastado": t_gast,
            "cantidad_compras": c_comp,
            "dias_inactivo": dias_inactivo
        }
        
        if t_gast >= VIP_MIN_GASTO_GS or c_comp >= 8:
            champions_vip.append(cli_obj)
            if dias_inactivo >= DIAS_CHURN_RIESGO:
                vip_inactivos.append(cli_obj)
        elif c_comp >= 3:
            frecuentes.append(cli_obj)
        else:
            ocasionales.append(cli_obj)
            
    return {
        "total_clientes": total_fidelizados,
        "champions_vip": champions_vip,
        "vip_inactivos": vip_inactivos,
        "frecuentes": frecuentes,
        "ocasionales": ocasionales,
    }


async def get_top_customers_with_favorite_products(
    db: AsyncSession, company_id: str,
    segmento: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 24,
    solo_inactivos: bool = False,
    min_dias_inactivo: Optional[int] = None
) -> List[CustomerProfileDetail]:
    """Recupera clientes reales con filtrado estricto por segmento RFM, búsqueda y hábitos de compra."""
    now = datetime.now(PARAGUAY_TZ)
    today = now.date()
    await _sync_cupones_from_live_sales(db, company_id)

    filtros = ["cc.company_id = :cid", "cc.activo = true"]
    params: Dict[str, Any] = {"cid": company_id, "lim": limit, "today": today}

    if min_dias_inactivo is not None and min_dias_inactivo > 0:
        filtros.append("(cc.ultimo_consumo IS NULL OR (CAST(:today AS date) - DATE(cc.ultimo_consumo AT TIME ZONE 'America/Asuncion')) >= :min_dias)")
        params["min_dias"] = min_dias_inactivo

    # 1. Filtro estricto por segmento RFM y Etiquetas Dinámicas
    seg_clean = (segmento or "").strip().lower()
    if solo_inactivos or any(k in seg_clean for k in ("churn", "inactiv", "riesgo", "abandono")):
        filtros.append("""
            (
                (cc.ultimo_consumo IS NULL OR (CAST(:today AS date) - DATE(cc.ultimo_consumo AT TIME ZONE 'America/Asuncion')) >= :churn_dias)
                AND (cc.total_gastado >= :min_gasto_churn OR cc.cantidad_compras >= 3)
            )
        """)
        params["churn_dias"] = DIAS_CHURN_RIESGO
        params["min_gasto_churn"] = VIP_MIN_GASTO_GS
    elif any(k in seg_clean for k in ("champion", "vip")):
        filtros.append("""
            (
                cc.total_gastado >= :vip_min
                AND cc.ultimo_consumo IS NOT NULL
                AND (CAST(:today AS date) - DATE(cc.ultimo_consumo AT TIME ZONE 'America/Asuncion')) < :churn_dias
            )
        """)
        params["vip_min"] = VIP_MIN_GASTO_GS
        params["churn_dias"] = DIAS_CHURN_RIESGO
    elif "frecuent" in seg_clean:
        filtros.append("""(
            (cc.cantidad_compras >= 4 AND cc.total_gastado < :vip_min)
            OR cc.segmentos ILIKE :seg_tag_frec
        )""")
        params["vip_min"] = VIP_MIN_GASTO_GS
        params["seg_tag_frec"] = "%Frecuente%"
    elif "nuevo" in seg_clean or "ocasional" in seg_clean:
        filtros.append("""(
            (cc.cantidad_compras < 4 AND cc.total_gastado < :vip_min)
            OR cc.segmentos ILIKE :seg_tag_ocas
            OR cc.segmentos ILIKE :seg_tag_nuev
        )""")
        params["vip_min"] = VIP_MIN_GASTO_GS
        params["seg_tag_ocas"] = "%Ocasional%"
        params["seg_tag_nuev"] = "%Nuevo%"
    elif seg_clean and seg_clean != "todos":
        # Buscar por etiqueta dinámica en segmentos
        filtros.append("cc.segmentos ILIKE :seg_tag")
        params["seg_tag"] = f"%{segmento.strip()}%"

    # 2. Filtro de búsqueda libre (nombre, documento, barrio)
    if search and search.strip():
        filtros.append("(cc.nombre ILIKE :kw OR cc.documento ILIKE :kw OR cc.barrio ILIKE :kw)")
        params["kw"] = f"%{search.strip()}%"

    where_sql = " AND ".join(filtros)
    q_cli = text(f"""
        SELECT 
            cc.id,
            cc.nombre,
            cc.documento,
            cc.telefono,
            cc.barrio,
            cc.ciudad,
            COALESCE(cc.ticket_promedio, 0) as ticket_promedio,
            COALESCE(cc.total_gastado, 0) as total_gastado,
            COALESCE(cc.cantidad_compras, 0) as cantidad_compras,
            cc.ultimo_consumo,
            cc.segmentos
        FROM cupones_clientes cc
        WHERE {where_sql}
        ORDER BY cc.total_gastado DESC
        LIMIT :lim
    """)
    rows = (await db.execute(q_cli, params)).fetchall()
    
    profiles = []
    for r in rows:
        cid_val = r[0]
        c_nombre = str(r[1])
        c_doc = str(r[2])
        c_tel = str(r[3]) if r[3] else None
        c_barrio = str(r[4]) if r[4] else "Centro"
        c_ciudad = str(r[5]) if r[5] else "Pedro Juan Caballero"
        c_tprom = float(r[6] or 0)
        c_tot = float(r[7] or 0)
        c_compras = int(r[8] or 0)
        u_cons = r[9]
        u_cons_py = u_cons.astimezone(PARAGUAY_TZ) if (u_cons and getattr(u_cons, "tzinfo", None) is not None) else u_cons
        c_segs_raw = r[10] or ""
        tags_list = [t.strip() for t in c_segs_raw.split(",") if t.strip()]

        dias_inactivo = max(0, (now.date() - u_cons_py.date()).days) if u_cons_py else 60
        
        # Consultar top 3 productos favoritos combinando historial legacy + compras vivas en cajas (sales/sale_items)
        doc_root = re.sub(r"[^0-9]", "", (c_doc or "").split("-")[0])
        q_prod = text("""
            SELECT descripcion, SUM(compras) AS compras, SUM(total_gastado) AS total_gastado
            FROM (
                SELECT cti.descripcion, COUNT(*) AS compras, COALESCE(SUM(cti.total), 0) AS total_gastado
                FROM cupon_ticket_items cti
                JOIN cupon_tickets ct ON cti.ticket_id = ct.id
                WHERE ct.cliente_id = :clid
                GROUP BY cti.descripcion
                UNION ALL
                SELECT COALESCE(p.nombre, si.descripcion) AS descripcion, COUNT(*) AS compras, COALESCE(SUM(si.total), 0) AS total_gastado
                FROM sale_items si
                JOIN sales s ON si.sale_id = s.id
                JOIN customers c ON s.customer_id = c.id
                LEFT JOIN products p ON si.product_id = p.id
                WHERE s.company_id = CAST(:cid AS uuid)
                  AND s.estado IN ('confirmado', 'completado', 'completada')
                  AND :doc_root <> ''
                  AND regexp_replace(split_part(COALESCE(NULLIF(c.ruc, 'S/R'), c.ci, ''), '-', 1), '[^0-9]', '', 'g') = :doc_root
                GROUP BY COALESCE(p.nombre, si.descripcion)
            ) merged
            GROUP BY descripcion
            ORDER BY SUM(compras) DESC, SUM(total_gastado) DESC
            LIMIT 3
        """)
        prod_rows = (await db.execute(q_prod, {"clid": cid_val, "cid": company_id, "doc_root": doc_root})).fetchall()
        favs = [
            TopProductHabit(
                producto_nombre=str(p[0]),
                compras_count=int(p[1]),
                total_gastado_gs=float(p[2] or 0)
            ) for p in prod_rows
        ]

        # Clasificación descriptiva
        es_inactivo = dias_inactivo >= DIAS_CHURN_RIESGO
        if c_tot >= 3_000_000:
            segmento_label = "VIP Platino"
        elif c_tot >= 1_500_000:
            segmento_label = "VIP Oro"
        elif c_compras >= 4:
            segmento_label = "Cliente Frecuente"
        else:
            segmento_label = "Cliente Ocasional"
            
        if es_inactivo and (c_tot >= 1_500_000 or c_compras >= 3):
            segmento_label += " (En Riesgo Churn)"

        # 3. Generación de Acción y Mensaje Individual con IA
        prod_fav_txt = favs[0].producto_nombre if favs else "tus compras habituales"
        if es_inactivo:
            accion_ia = f"Disparar oferta de rescate: 15% OFF en {prod_fav_txt} (Inactivo hace {dias_inactivo} días)"
            msg_wsp = (
                f"¡Hola {c_nombre}! En Extra Supermercado te extrañamos mucho. "
                f"Te preparamos un beneficio especial de 15% de descuento en {prod_fav_txt} "
                f"para tu próxima visita. ¡Solo mencioná tu cédula {c_doc} en caja!"
            )
        else:
            accion_ia = f"Incentivo de fidelización: Combo exclusivo / 2x1 en {prod_fav_txt}"
            msg_wsp = (
                f"¡Hola {c_nombre}! Como cliente destacado de Extra Supermercado, este fin de semana "
                f"tenés una promoción exclusiva en {prod_fav_txt} y productos seleccionados. "
                f"¡Te esperamos con la mejor atención!"
            )

        profiles.append(CustomerProfileDetail(
            id=str(cid_val),
            nombre=c_nombre,
            documento=c_doc,
            telefono=c_tel,
            barrio=c_barrio,
            ciudad=c_ciudad,
            ticket_promedio_gs=c_tprom,
            total_gastado_gs=c_tot,
            cantidad_compras=c_compras,
            dias_inactivo=dias_inactivo,
            segmento=segmento_label,
            segmentos_tags=tags_list,
            productos_favoritos=favs,
            accion_sugerida_ia=accion_ia,
            whatsapp_mensaje_sugerido=msg_wsp
        ))
        
    return profiles


async def query_customers_by_criteria(
    db: AsyncSession,
    company_id: str,
    producto_comprado: Optional[str] = None,
    categoria_comprada: Optional[str] = None,
    dia_semana: Optional[str] = None,
    solo_ese_dia: bool = False,
    min_compras: Optional[int] = None,
    min_gasto_total: Optional[float] = None,
    min_ticket_promedio: Optional[float] = None,
    min_dias_inactivo: Optional[int] = None,
    max_dias_inactivo: Optional[int] = None,
    ciudad_barrio: Optional[str] = None,
    solo_con_telefono: bool = False,
    limit: int = 15,
) -> Dict[str, Any]:
    """Consulta flexible en vivo sobre customers + sales + sale_items + products + categories."""
    now_py = datetime.now(PARAGUAY_TZ)
    today_py = now_py.date()
    lim = min(30, max(1, int(limit or 15)))

    dow_map = {
        "domingo": 0, "dom": 0, "sunday": 0, "0": 0,
        "lunes": 1, "lun": 1, "monday": 1, "1": 1,
        "martes": 2, "mar": 2, "tuesday": 2, "2": 2,
        "miercoles": 3, "miércoles": 3, "mie": 3, "wednesday": 3, "3": 3,
        "jueves": 4, "jue": 4, "thursday": 4, "4": 4,
        "viernes": 5, "vie": 5, "friday": 5, "5": 5,
        "sabado": 6, "sábado": 6, "sab": 6, "saturday": 6, "6": 6,
    }
    dow_names = ["Domingo", "Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado"]
    target_dow: Optional[int] = None
    if dia_semana is not None and str(dia_semana).strip():
        target_dow = dow_map.get(str(dia_semana).strip().lower())

    params: Dict[str, Any] = {
        "cid": company_id,
        "today_py": today_py,
        "lim": lim,
    }
    where_cust = [
        "c.company_id = CAST(:cid AS uuid)",
        "UPPER(COALESCE(c.razon_social, '')) NOT LIKE '%CONSUMIDOR FINAL%'",
        "UPPER(COALESCE(c.razon_social, '')) NOT LIKE '%SIN NOMBRE%'",
    ]
    if ciudad_barrio and ciudad_barrio.strip():
        params["city_q"] = f"%{ciudad_barrio.strip()}%"
        where_cust.append("(COALESCE(c.ciudad, '') ILIKE :city_q OR COALESCE(c.direccion, '') ILIKE :city_q)")
    if solo_con_telefono:
        where_cust.append("LENGTH(regexp_replace(COALESCE(c.telefono, ''), '[^0-9]', '', 'g')) >= 6")

    having_clauses = ["COUNT(DISTINCT s.id) >= 1"]
    if min_compras is not None and min_compras > 0:
        params["min_comp"] = int(min_compras)
        having_clauses.append("COUNT(DISTINCT s.id) >= :min_comp")
    if min_gasto_total is not None and min_gasto_total > 0:
        params["min_gasto"] = float(min_gasto_total)
        having_clauses.append("COALESCE(SUM(s.total), 0) >= :min_gasto")
    if min_ticket_promedio is not None and min_ticket_promedio > 0:
        params["min_tkt"] = float(min_ticket_promedio)
        having_clauses.append("(COALESCE(SUM(s.total), 0) / GREATEST(COUNT(DISTINCT s.id), 1)) >= :min_tkt")
    if min_dias_inactivo is not None and min_dias_inactivo >= 0:
        params["min_inact"] = int(min_dias_inactivo)
        having_clauses.append("(CAST(:today_py AS date) - MAX(DATE(COALESCE(s.fecha, s.created_at) AT TIME ZONE 'America/Asuncion'))) >= :min_inact")
    if max_dias_inactivo is not None and max_dias_inactivo >= 0:
        params["max_inact"] = int(max_dias_inactivo)
        having_clauses.append("(CAST(:today_py AS date) - MAX(DATE(COALESCE(s.fecha, s.created_at) AT TIME ZONE 'America/Asuncion'))) <= :max_inact")

    prod_filter_sql = ""
    if producto_comprado and producto_comprado.strip():
        params["prod_q"] = f"%{producto_comprado.strip()}%"
        prod_filter_sql += """
          AND EXISTS (
              SELECT 1
              FROM sale_items si2
              JOIN sales s2 ON si2.sale_id = s2.id
              LEFT JOIN products p2 ON si2.product_id = p2.id
              WHERE s2.customer_id = c.id
                AND s2.company_id = CAST(:cid AS uuid)
                AND s2.estado IN ('confirmado', 'completado', 'completada')
                AND (COALESCE(p2.nombre, '') ILIKE :prod_q OR COALESCE(si2.descripcion, '') ILIKE :prod_q)
          )
        """
    if categoria_comprada and categoria_comprada.strip():
        params["cat_q"] = f"%{categoria_comprada.strip()}%"
        prod_filter_sql += """
          AND EXISTS (
              SELECT 1
              FROM sale_items si3
              JOIN sales s3 ON si3.sale_id = s3.id
              JOIN products p3 ON si3.product_id = p3.id
              JOIN product_categories cat3 ON p3.categoria_id = cat3.id
              WHERE s3.customer_id = c.id
                AND s3.company_id = CAST(:cid AS uuid)
                AND s3.estado IN ('confirmado', 'completado', 'completada')
                AND cat3.nombre ILIKE :cat_q
          )
        """

    dow_select = "0 AS dow_count"
    if target_dow is not None:
        params["target_dow"] = target_dow
        dow_select = "COUNT(DISTINCT CASE WHEN EXTRACT(DOW FROM (COALESCE(s.fecha, s.created_at) AT TIME ZONE 'America/Asuncion')) = :target_dow THEN s.id END) AS dow_count"
        if solo_ese_dia:
            having_clauses.append(
                "COUNT(DISTINCT CASE WHEN EXTRACT(DOW FROM (COALESCE(s.fecha, s.created_at) AT TIME ZONE 'America/Asuncion')) = :target_dow THEN s.id END)::float / GREATEST(COUNT(DISTINCT s.id), 1) >= 0.70"
            )
        else:
            having_clauses.append(
                "COUNT(DISTINCT CASE WHEN EXTRACT(DOW FROM (COALESCE(s.fecha, s.created_at) AT TIME ZONE 'America/Asuncion')) = :target_dow THEN s.id END) >= 1"
            )

    q = text(f"""
        SELECT
            c.id AS customer_id,
            c.razon_social AS nombre,
            COALESCE(NULLIF(c.ruc, 'S/R'), c.ci, 'S/D') AS documento,
            c.telefono,
            COALESCE(NULLIF(c.ciudad, ''), 'Pedro Juan Caballero') AS ciudad,
            COUNT(DISTINCT s.id) AS cantidad_compras,
            COALESCE(SUM(s.total), 0) AS total_gastado,
            COALESCE(SUM(s.total), 0) / GREATEST(COUNT(DISTINCT s.id), 1) AS ticket_promedio,
            MAX(COALESCE(s.fecha, s.created_at) AT TIME ZONE 'America/Asuncion') AS ultima_compra_py,
            (CAST(:today_py AS date) - MAX(DATE(COALESCE(s.fecha, s.created_at) AT TIME ZONE 'America/Asuncion'))) AS dias_inactivo,
            MODE() WITHIN GROUP (ORDER BY EXTRACT(DOW FROM (COALESCE(s.fecha, s.created_at) AT TIME ZONE 'America/Asuncion'))::int) AS top_dow,
            {dow_select}
        FROM customers c
        JOIN sales s ON s.customer_id = c.id
        WHERE {' AND '.join(where_cust)}
          AND s.company_id = CAST(:cid AS uuid)
          AND s.estado IN ('confirmado', 'completado', 'completada')
          {prod_filter_sql}
        GROUP BY c.id, c.razon_social, c.ruc, c.ci, c.telefono, c.ciudad
        HAVING {' AND '.join(having_clauses)}
        ORDER BY total_gastado DESC
        LIMIT :lim
    """)
    rows = (await db.execute(q, params)).mappings().all()

    customers_out = []
    for r in rows:
        cust_id = str(r["customer_id"])
        fav_rows = (await db.execute(text("""
            SELECT COALESCE(p.nombre, si.descripcion) AS nombre, COUNT(*) AS cnt
            FROM sale_items si
            JOIN sales s ON si.sale_id = s.id
            LEFT JOIN products p ON si.product_id = p.id
            WHERE s.customer_id = CAST(:cust_id AS uuid)
              AND s.company_id = CAST(:cid AS uuid)
              AND s.estado IN ('confirmado', 'completado', 'completada')
            GROUP BY COALESCE(p.nombre, si.descripcion)
            ORDER BY COUNT(*) DESC, SUM(si.total) DESC
            LIMIT 3
        """), {"cust_id": cust_id, "cid": company_id})).mappings().all()

        top_dow_idx = int(r["top_dow"]) if r["top_dow"] is not None else None
        dia_pref = dow_names[top_dow_idx] if top_dow_idx is not None and 0 <= top_dow_idx <= 6 else None
        if target_dow is not None and int(r["cantidad_compras"] or 0) > 0:
            pct = round((int(r["dow_count"] or 0) / int(r["cantidad_compras"])) * 100)
            dia_pref = f"{dow_names[target_dow]} ({pct}% visitas)"

        customers_out.append({
            "customer_id": cust_id,
            "nombre": r["nombre"] or "Cliente",
            "documento": r["documento"] or "S/D",
            "telefono": r["telefono"],
            "ciudad": r["ciudad"] or "Pedro Juan Caballero",
            "cantidad_compras": int(r["cantidad_compras"] or 0),
            "total_gastado_gs": float(r["total_gastado"] or 0),
            "ticket_promedio_gs": float(r["ticket_promedio"] or 0),
            "dias_inactivo": max(0, int(r["dias_inactivo"] or 0)),
            "ultima_compra": r["ultima_compra_py"].strftime("%d/%m/%Y") if r["ultima_compra_py"] else None,
            "dia_preferido": dia_pref,
            "productos_favoritos": [fr["nombre"] for fr in fav_rows if fr["nombre"]],
        })

    return {
        "total_encontrados": len(customers_out),
        "customers": customers_out,
    }


async def get_promotions_with_ai_pulse(db: AsyncSession, company_id: str) -> List[PromotionPulseItem]:
    """Obtiene todas las promociones con diagnóstico de IA, productos afectados, ventas reales en cajas
    y ordenamiento estricto: vigentes primero en orden de próximo vencimiento."""
    now = datetime.now(PARAGUAY_TZ)
    today = now.date()
    q = text("""
        SELECT 
            p.id, p.nombre, p.tipo, p.valor, p.valido_desde, p.valido_hasta, 
            p.producto_ids, COALESCE(p.usos_actuales, 0) as usos, p.activo, p.descripcion,
            p.codigo_cupon
        FROM promotions p
        WHERE p.company_id = :cid
        ORDER BY 
            CASE 
                WHEN p.activo = true
                     AND (p.valido_desde IS NULL OR p.valido_desde <= :today)
                     AND (p.valido_hasta IS NULL OR p.valido_hasta >= :today) THEN 0
                WHEN p.activo = true THEN 1
                ELSE 2
            END,
            p.valido_hasta ASC NULLS LAST,
            p.created_at DESC
        LIMIT 35
    """)
    rows = (await db.execute(q, {"cid": company_id, "today": today})).fetchall()
    
    result = []
    for r in rows:
        pid = str(r[0])
        nombre = str(r[1])
        tipo = str(r[2])
        valor = float(r[3] or 0)
        v_desde = r[4]
        v_hasta = r[5]
        p_ids = r[6] or []
        usos = int(r[7] or 0)
        activo = bool(r[8])
        codigo_cupon = str(r[10]) if r[10] else None
        
        # Obtener nombres de productos afectados
        prod_names = []
        valid_uuids = []
        if isinstance(p_ids, list) and p_ids:
            try:
                import uuid as _uuid
                for x in p_ids[:6]:
                    try:
                        valid_uuids.append(str(_uuid.UUID(str(x))))
                    except Exception:
                        pass
                if valid_uuids:
                    q_pnames = text("SELECT nombre FROM products WHERE id::text = ANY(:ids)")
                    pn_rows = (await db.execute(q_pnames, {"ids": valid_uuids})).fetchall()
                    prod_names = [str(pn[0]) for pn in pn_rows]
            except Exception:
                pass

        # Consultar tickets reales y volumen facturado en cajas registradoras
        monto_facturado = 0.0
        descuento_total = 0.0
        if valid_uuids:
            try:
                q_sales = text("""
                    SELECT 
                        COUNT(DISTINCT si.sale_id) as tickets,
                        COALESCE(SUM(si.total), 0) as total_gs,
                        COALESCE(SUM(si.descuento_monto), 0) as desc_gs
                    FROM sale_items si
                    JOIN sales s ON s.id = si.sale_id
                    WHERE si.product_id::text = ANY(:pids)
                      AND s.company_id::text = :cid
                      AND s.estado IN ('completado', 'completada', 'confirmado')
                      AND (CAST(:desde AS date) IS NULL OR s.created_at >= CAST(:desde AS timestamp))
                """)
                s_row = (await db.execute(q_sales, {
                    "pids": valid_uuids,
                    "cid": str(company_id),
                    "desde": v_desde if v_desde else None
                })).fetchone()
                if s_row:
                    usos = max(usos, int(s_row[0] or 0))
                    monto_facturado = float(s_row[1] or 0)
                    descuento_total = float(s_row[2] or 0)
            except Exception as _e:
                import logging
                logging.getLogger("uvicorn.error").warning(f"Error calculando ventas de promo {nombre}: {_e}")
            
        dias_restantes = None
        if v_hasta:
            try:
                v_hasta_date = v_hasta.date() if hasattr(v_hasta, "date") else v_hasta
                now_date = now.date() if hasattr(now, "date") else now
                dias_restantes = max(0, (v_hasta_date - now_date).days)
            except Exception:
                pass
            
        # Calcular pulso comercial y diagnóstico del CMO
        monto_str = f"₲\u00A0{int(monto_facturado):,}".replace(",", ".")
        if usos >= 20:
            nivel = "alta_traccion"
            label = "🔥 Alta Tracción"
            diag = f"Promoción validada en cajas con {usos} tickets de venta reales y {monto_str}. Fuerte respuesta del consumidor."
            rec = "Extender vigencia o promocionar en cabeceras de góndola para maximizar rotación."
        elif usos >= 5:
            nivel = "estable"
            label = "⚡ Pulso Estable"
            diag = f"Registra {usos} tickets en cajas con {monto_str}. Flujo constante sin canibalización de margen."
            rec = "Reforzar con banner en verificadores de precios y WhatsApp para acelerar salida."
        else:
            nivel = "bajo_impacto"
            label = "⚠️ Bajo Rendimiento"
            diag = f"Apenas {usos} tickets registrados. El cliente no percibe la oferta o los productos tienen baja visibilidad en góndola."
            rec = "Revisar cartelera en góndola, aumentar el descuento al 20% o convertir a formato 2x1."
            
        result.append(PromotionPulseItem(
            id=pid,
            nombre=nombre,
            tipo=tipo,
            descuento_pct=valor if tipo == "porcentaje" else None,
            codigo_cupon=codigo_cupon,
            activo=activo,
            fecha_inicio=v_desde.strftime("%d/%m/%Y") if v_desde else None,
            fecha_fin=v_hasta.strftime("%d/%m/%Y") if v_hasta else None,
            dias_restantes=dias_restantes,
            productos_count=len(p_ids) if isinstance(p_ids, list) else 0,
            productos_nombres=prod_names,
            total_usos=usos,
            monto_facturado_gs=monto_facturado,
            descuento_total_gs=descuento_total,
            pulso_nivel=nivel,
            pulso_label=label,
            diagnostico_ia=diag,
            recomendacion_ia=rec
        ))
    return result


async def get_tripartite_sync_status(db: AsyncSession, company_id: str) -> TripartiteSyncResponse:
    """Calcula el estado de coherencia y directivas vivas entre CFO, CMO y CSO."""
    cfo_sync = await get_inter_agent_sync(db, company_id)
    cfo_tower = await get_liquidity_control_tower(db, company_id)
    
    # Promociones activas reales en BD (vigentes hoy en hora Paraguay)
    today = datetime.now(PARAGUAY_TZ).date()
    q_promos = text("""
        SELECT COUNT(*) FROM promotions
        WHERE company_id = :cid
          AND activo = true
          AND (valido_desde IS NULL OR valido_desde <= :today)
          AND (valido_hasta IS NULL OR valido_hasta >= :today)
    """)
    promos_activas = (await db.execute(q_promos, {"cid": company_id, "today": today})).scalar() or 0
    
    # Cupones emitidos / clientes impactados
    q_wa = text("SELECT COUNT(*) FROM cupon_tickets WHERE company_id = :cid AND whatsapp_enviado = true")
    wa_enviados = (await db.execute(q_wa, {"cid": company_id})).scalar() or 0
    
    # Directivas en inter_agent_directives
    q_dir = text("""
        SELECT id, codigo, emisor, receptor, titulo, mensaje, accion_sugerida, prioridad, estado, impacto_estimado_gs, created_at, payload
        FROM inter_agent_directives
        WHERE company_id = :cid
        ORDER BY created_at DESC
        LIMIT 10
    """)
    dir_rows = (await db.execute(q_dir, {"cid": company_id})).fetchall()
    
    directivas = []
    for d in dir_rows:
        directivas.append(DirectiveItem(
            id=str(d[0]),
            codigo=str(d[1]),
            emisor=str(d[2]),
            receptor=str(d[3]),
            titulo=str(d[4]),
            mensaje=str(d[5]),
            accion_sugerida=str(d[6]) if d[6] else None,
            prioridad=str(d[7]),
            estado=str(d[8]),
            impacto_estimado_gs=float(d[9] or 0),
            created_at=d[10].strftime("%d/%m/%Y %H:%M") if d[10] else None,
            payload=d[11] if isinstance(d[11], dict) else {}
        ))
        
    # Si no hay directivas registradas aún, sembrar la directiva viva del CFO a partir de su sobrestock real
    if not directivas and cfo_sync.oportunidades_flash_stock:
        top_stock = cfo_sync.oportunidades_flash_stock[0]
        directivas.append(DirectiveItem(
            id=str(uuid.uuid4()),
            codigo="DIR-CFO-01",
            emisor="cfo_agent",
            receptor="marketing_agent",
            titulo=f"Monetizar Sobre-Stock en {top_stock.producto}",
            mensaje=f"Capital inmovilizado de ₲ {top_stock.monto_inmovilizado_gs:,.0f} ({top_stock.stock_actual:,.0f} un). Activar combo o escala con piso de margen {cfo_sync.meta_margen_minimo_exigido_pct}%.",
            accion_sugerida="Crear Combo POS + Notificación WhatsApp",
            prioridad="alta",
            estado="emitida",
            impacto_estimado_gs=top_stock.recaudacion_estimada_gs,
            created_at=datetime.now(PARAGUAY_TZ).strftime("%d/%m/%Y %H:%M"),
            payload={"product_id": top_stock.product_id, "descuento_sugerido_pct": top_stock.descuento_sugerido_pct}
        ))
        
    # Consultar métricas vivas y metas comerciales del Gerente de Ventas (CSO)
    from api.src.sales_agent import service as sa_service
    sa_exec = await sa_service.get_executive_analysis(db, company_id)
    sa_cfg = await sa_service.get_company_settings(db, company_id)

    cso_margen_actual = float(sa_exec.margen_actual_pct)
    cso_margen_piso = float(sa_cfg.get("min_pct") or 20.0)
    cso_margen_ideal = float(sa_cfg.get("ideal_pct") or 24.0)
    cso_tickets = sa_exec.tickets_mes
    cso_facturacion = float(sa_exec.facturacion_mes)
    cso_tkt_prom = cso_facturacion / max(1, cso_tickets)
    cso_gap = float(sa_exec.gap_para_20_pct_gs)
    cso_cumplimiento = round(min(100.0, (cso_margen_actual / max(0.1, cso_margen_piso)) * 100), 1)

    # Calcular semáforo y diagnóstico de alineación tripartita con datos reales
    alertas = []
    estado_general = "sincronizado"
    if cso_margen_actual < cso_margen_piso:
        dif = round(cso_margen_piso - cso_margen_actual, 1)
        alertas.append(
            f"Margen real del mes ({cso_margen_actual}%) está {dif}% por debajo del piso comercial exigido ({cso_margen_piso}%). "
            f"Brecha a recuperar: ₲ {cso_gap:,.0f}. Prohibido autorizar descuentos en KVIs sin combo compensatorio."
        )
        estado_general = "advertencia"
        
    tot_sobrestock = sum(o.monto_inmovilizado_gs for o in cfo_sync.oportunidades_flash_stock)
    if tot_sobrestock > 50_000_000 and promos_activas == 0:
        alertas.append(f"Hay ₲ {tot_sobrestock:,.0f} inmovilizados en sobre-stock y no hay promociones activas en caja para liquidarlo.")
        estado_general = "desalineado"

    return TripartiteSyncResponse(
        estado_general=estado_general,
        cfo_margen_actual_pct=cso_margen_actual,
        cfo_margen_piso_pct=cso_margen_piso,
        cfo_sobrestock_valor_gs=tot_sobrestock,
        cmo_promociones_activas=promos_activas,
        cmo_clientes_fidelizados_impactados=wa_enviados,
        cso_meta_cumplimiento_pct=cso_cumplimiento,
        cso_ticket_promedio_gs=cso_tkt_prom,
        cso_margen_actual_pct=cso_margen_actual,
        cso_margen_piso_pct=cso_margen_piso,
        cso_margen_ideal_pct=cso_margen_ideal,
        cso_tickets_mes=cso_tickets,
        cso_facturacion_mes_gs=cso_facturacion,
        cso_gap_meta_gs=cso_gap,
        cso_proyeccion_cierre_gs=float(sa_exec.proyeccion_cierre_mes_gs),
        directivas_activas=directivas,
        alertas_alineacion=alertas
    )


async def get_marketing_dashboard(db: AsyncSession, company_id: str) -> MarketingDashboard:
    """Dashboard consolidado para el CMO Virtual con datos 100% reales."""
    rfm = await get_real_rfm_segments(db, company_id)
    sync = await get_tripartite_sync_status(db, company_id)
    cfo_sync = await get_inter_agent_sync(db, company_id)
    
    # Conteo de reglas aprendidas
    q_rules = text("SELECT COUNT(*) FROM company_business_rules WHERE company_id = :cid AND activa = true")
    rules_count = (await db.execute(q_rules, {"cid": company_id})).scalar() or 0
    
    segmentos = [
        CustomerSegment(
            id="vip_champions",
            nombre="VIP Champions (Mayor Gasto)",
            cantidad=len(rfm["champions_vip"]),
            criterio=f"Gasto histórico ≥ ₲\u00A0{VIP_MIN_GASTO_GS:,.0f} o 8+ compras".replace(",", "."),
            ticket_promedio_gs=sum(c["ticket_promedio"] for c in rfm["champions_vip"]) / max(1, len(rfm["champions_vip"])),
            gasto_total_gs=sum(c["total_gastado"] for c in rfm["champions_vip"])
        ),
        CustomerSegment(
            id="vip_churn_risk",
            nombre="VIPs en Riesgo de Churn",
            cantidad=len(rfm["vip_inactivos"]),
            criterio=f"VIP sin compras hace más de {DIAS_CHURN_RIESGO} días",
            ticket_promedio_gs=sum(c["ticket_promedio"] for c in rfm["vip_inactivos"]) / max(1, len(rfm["vip_inactivos"])),
            gasto_total_gs=sum(c["total_gastado"] for c in rfm["vip_inactivos"])
        ),
        CustomerSegment(
            id="frecuentes",
            nombre="Clientes Frecuentes",
            cantidad=len(rfm["frecuentes"]),
            criterio="3 a 7 compras registradas",
            ticket_promedio_gs=sum(c["ticket_promedio"] for c in rfm["frecuentes"]) / max(1, len(rfm["frecuentes"])),
            gasto_total_gs=sum(c["total_gastado"] for c in rfm["frecuentes"])
        ),
        CustomerSegment(
            id="ocasionales",
            nombre="Clientes Ocasionales / Nuevos",
            cantidad=len(rfm["ocasionales"]),
            criterio="1 a 2 compras registradas",
            ticket_promedio_gs=sum(c["ticket_promedio"] for c in rfm["ocasionales"]) / max(1, len(rfm["ocasionales"])),
            gasto_total_gs=sum(c["total_gastado"] for c in rfm["ocasionales"])
        )
    ]
    
    # Construir campañas sugeridas reales cruzando con el CFO
    campanas = []
    if rfm["vip_inactivos"]:
        motivo_rescate = f"Gasto combinado de este grupo: ₲ {sum(c['total_gastado'] for c in rfm['vip_inactivos']):,.0f}. Enviar cupón personalizado en su producto favorito."
        campanas.append(CampaignSuggestion(
            id="rescate-vip-inactivos",
            titulo=f"Plan de Rescate: {len(rfm['vip_inactivos'])} VIPs Inactivos",
            segmento="VIPs sin compras en 20+ días",
            cantidad_clientes=len(rfm["vip_inactivos"]),
            motivo=motivo_rescate,
            descripcion=motivo_rescate,
            descuento_sugerido_pct=15.0,
            origen_directiva="DIR-CMO-RESCATE",
            estado="propuesta"
        ))
        
    insumo_keywords = ("insumo", "p/insumo", "bolsa interna", "uso interno", "materia prima")
    cfo_opps_validas = [
        opp for opp in cfo_sync.oportunidades_flash_stock
        if not any(k in opp.producto.lower() for k in insumo_keywords)
    ]
    for idx, opp in enumerate(cfo_opps_validas[:2]):
        motivo_stock = f"Directiva del CFO: ₲ {opp.monto_inmovilizado_gs:,.0f} inmovilizados ({opp.stock_actual:,.0f} un). Margen protegido."
        campanas.append(CampaignSuggestion(
            id=f"promo-sobrestock-{opp.product_id}",
            titulo=f"Liquidación Estratégica: {opp.producto}",
            segmento="Clientes con afinidad a la categoría",
            cantidad_clientes=len(rfm["frecuentes"]),
            producto_destacado=opp.producto,
            producto_ids=[str(opp.product_id)],
            descuento_sugerido_pct=opp.descuento_sugerido_pct,
            motivo=motivo_stock,
            descripcion=motivo_stock,
            origen_directiva=f"DIR-CFO-0{idx+1}",
            estado="propuesta"
        ))

    resumen = (
        f"Base fidelizada de {rfm['total_clientes']:,d} clientes analizada en tiempo real. "
        f"{len(rfm['champions_vip'])} clientes VIP identificados ({len(rfm['vip_inactivos'])} en riesgo de abandono). "
        f"Tríada operando con piso de margen en {sync.cfo_margen_piso_pct}% y ₲ {sync.cfo_sobrestock_valor_gs:,.0f} en stock objetivo."
    )
    
    return MarketingDashboard(
        total_clientes_fidelizados=rfm["total_clientes"],
        segmentos=segmentos,
        campanas_sugeridas=campanas,
        campañas_sugeridas=campanas,
        resumen_ejecutivo=resumen,
        sync_tripartito=sync,
        reglas_aprendidas_count=rules_count
    )


async def search_products_for_promo(
    db: AsyncSession, company_id: str, query: str, limit: int = 10
) -> List[Dict[str, Any]]:
    """Busca productos reales en el catálogo con stock y margen para armar promociones sin inventar IDs."""
    kw = (query or "").strip()
    if not kw:
        return []
    q = text("""
        SELECT
            p.id,
            p.nombre,
            COALESCE(p.codigo_barra, p.sku, '') as codigo,
            COALESCE(p.precio_venta, 0) as precio_venta,
            COALESCE(NULLIF(p.costo_promedio, 0), p.ultimo_costo, 0) as costo,
            COALESCE(SUM(st.cantidad), 0) as stock_actual
        FROM products p
        LEFT JOIN stock st ON st.product_id = p.id
        WHERE p.company_id = :cid
          AND p.activo = true
          AND (p.nombre ILIKE :kw OR p.codigo_barra ILIKE :kw OR p.sku ILIKE :kw)
        GROUP BY p.id, p.nombre, p.codigo_barra, p.sku, p.precio_venta, p.costo_promedio, p.ultimo_costo
        ORDER BY COALESCE(SUM(st.cantidad), 0) DESC, p.nombre ASC
        LIMIT :lim
    """)
    rows = (await db.execute(q, {"cid": company_id, "kw": f"%{kw}%", "lim": min(25, max(1, limit))})).fetchall()
    items = []
    for r in rows:
        pv = float(r[3] or 0)
        costo = float(r[4] or 0)
        margen = round(((pv - costo) / pv) * 100, 1) if pv > 0 and costo > 0 else None
        items.append({
            "product_id": str(r[0]),
            "nombre": str(r[1]),
            "codigo": str(r[2]),
            "precio_venta_gs": pv,
            "costo_gs": costo,
            "stock_actual": float(r[5] or 0),
            "margen_actual_pct": margen
        })
    return items


async def approve_or_reject_directive(
    db: AsyncSession, company_id: str, directive_id: str, accion: str, comentarios: Optional[str] = None
) -> Dict[str, Any]:
    """Aprueba o rechaza una directiva inter-agente real en inter_agent_directives."""
    try:
        uid = uuid.UUID(directive_id)
    except Exception:
        return {"success": False, "error": "ID de directiva inválido."}

    nuevo_estado = "completada" if accion == "aprobar_y_ejecutar" else "rechazada"
    q = text("""
        UPDATE inter_agent_directives
        SET estado = :est,
            feedback_receptor = COALESCE(:fb, feedback_receptor),
            updated_at = NOW()
        WHERE id = :id AND company_id = :cid
        RETURNING id, titulo, estado
    """)
    row = (await db.execute(q, {"est": nuevo_estado, "fb": comentarios, "id": uid, "cid": company_id})).fetchone()
    if not row:
        return {"success": False, "error": "Directiva no encontrada en la base de datos."}
    await db.commit()
    return {"success": True, "id": str(row[0]), "titulo": str(row[1]), "estado": str(row[2])}


async def create_pos_promotion_record(
    db: AsyncSession, company_id: str, nombre: str, tipo: str,
    producto_ids: List[str], descuento_pct: float, dias_vigencia: int = 7,
    motivo: str = "Creada por Gerente de Marketing IA",
    valor_maximo: Optional[float] = None,
    monto_minimo_compra: Optional[float] = None,
    excluir_categoria_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Crea e inserta una promoción real en la tabla promotions para impacto inmediato en caja."""
    valid_uuids: List[uuid.UUID] = []
    for p in (producto_ids or []):
        try:
            valid_uuids.append(uuid.UUID(str(p).strip()))
        except Exception:
            pass

    if not valid_uuids:
        return {
            "success": False,
            "error": "No se recibieron product_id válidos del catálogo. Busque primero los productos reales antes de activar la promoción."
        }

    excluir_uuids: List[uuid.UUID] = []
    for c in (excluir_categoria_ids or []):
        try:
            excluir_uuids.append(uuid.UUID(str(c).strip()))
        except Exception:
            pass

    # Verificar que existan en products y pertenezcan a la empresa
    q_check = text("""
        SELECT id, nombre, COALESCE(precio_venta, 0), COALESCE(NULLIF(costo_promedio, 0), ultimo_costo, 0)
        FROM products
        WHERE company_id = :cid AND id = ANY(:pids) AND activo = true
    """)
    prod_rows = (await db.execute(q_check, {"cid": company_id, "pids": valid_uuids})).fetchall()
    if not prod_rows:
        return {
            "success": False,
            "error": "Ninguno de los IDs de producto proporcionados existe como producto activo en el catálogo."
        }

    verified_uuids = [r[0] for r in prod_rows]
    verified_names = [str(r[1]) for r in prod_rows]

    promo_id = str(uuid.uuid4())
    today = datetime.now(PARAGUAY_TZ).date()
    hasta = today + timedelta(days=max(1, dias_vigencia))

    q = text("""
        INSERT INTO promotions (
            id, company_id, nombre, descripcion, tipo, valor, valor_maximo, monto_minimo_compra,
            aplica_a, producto_ids, excluir_categoria_ids, valido_desde, valido_hasta, activo, estado,
            base_calculo_pct, origen, usuario_registro, created_at, updated_at
        ) VALUES (
            :pid, :cid, :nombre, :desc, :tipo, :valor, :vmax, :mmin,
            'producto', :pids, :exc_cats, :desde, :hasta, true, 'activa',
            'venta', 'cmo_agent', 'cmo_agent', NOW(), NOW()
        )
    """)
    promo_tipo = tipo or "porcentaje"
    promo_valor = Decimal("0") if promo_tipo in ("dos_por_uno", "tres_por_dos") else Decimal(str(descuento_pct))
    await db.execute(q, {
        "pid": promo_id,
        "cid": company_id,
        "nombre": nombre[:150],
        "desc": motivo,
        "tipo": promo_tipo,
        "valor": promo_valor,
        "vmax": Decimal(str(valor_maximo)) if valor_maximo else None,
        "mmin": Decimal(str(monto_minimo_compra)) if monto_minimo_compra else None,
        "pids": verified_uuids,
        "exc_cats": excluir_uuids if excluir_uuids else None,
        "desde": today,
        "hasta": hasta
    })
    await db.execute(
        text("UPDATE products SET updated_at = NOW() WHERE id = ANY(:pids)"),
        {"pids": verified_uuids},
    )
    await db.commit()

    # Emitir directiva hacia el Copiloto Comercial (CSO) informando de la promo activa en POS
    q_dir = text("""
        INSERT INTO inter_agent_directives (
            id, company_id, codigo, emisor, receptor, titulo, mensaje, accion_sugerida, prioridad, estado, payload, created_at, updated_at
        ) VALUES (
            :id, :cid, :cod, 'marketing_agent', 'sales_agent', :tit, :msg, 'Impulsar en Cajas POS y Góndolas', 'alta', 'emitida', :pay, NOW(), NOW()
        )
    """)
    await db.execute(q_dir, {
        "id": uuid.uuid4(),
        "cid": company_id,
        "cod": f"DIR-CMO-{int(datetime.now().timestamp()) % 10000}",
        "tit": f"Promo POS Activa: {nombre}",
        "msg": f"Se activó un descuento del {descuento_pct}% en POS para {len(verified_uuids)} productos ({', '.join(verified_names[:3])}) hasta el {hasta.strftime('%d/%m/%Y')}.",
        "pay": json.dumps({"promo_id": promo_id, "producto_ids": [str(u) for u in verified_uuids], "descuento_pct": descuento_pct})
    })
    await db.commit()

    return {
        "success": True,
        "promotion_id": promo_id,
        "nombre": nombre,
        "productos_incluidos": verified_names,
        "descuento_pct": descuento_pct,
        "valido_hasta": hasta.strftime("%Y-%m-%d"),
        "mensaje": f"Promoción activa en POS para {', '.join(verified_names[:3])} hasta el {hasta.strftime('%d/%m/%Y')}."
    }


async def get_overstock_directive_detail(db: AsyncSession, company_id: str) -> Dict[str, Any]:
    """Devuelve los productos reales en sobre-stock del CFO para mostrar en el modal de DIR-CFO-001."""
    cfo_sync = await get_inter_agent_sync(db, company_id)
    insumo_keywords = ("insumo", "p/insumo", "bolsa interna", "uso interno", "materia prima")
    opps = [
        o for o in cfo_sync.oportunidades_flash_stock
        if not any(k in o.producto.lower() for k in insumo_keywords)
    ]
    total_inmov = sum(float(o.monto_inmovilizado_gs) for o in opps)
    total_recaud = sum(float(o.recaudacion_estimada_gs) for o in opps)
    return {
        "titulo": "Productos en Sobre-Stock a Monetizar (CFO)",
        "subtitulo": "Inventario real de venta al público con mayor capital inmovilizado detectado por Finanzas.",
        "resumen": {
            "productos_detectados": len(opps),
            "capital_inmovilizado_gs": total_inmov,
            "recaudacion_estimada_gs": total_recaud,
            "margen_piso_pct": float(cfo_sync.meta_margen_minimo_exigido_pct or 20.0),
        },
        "columnas": [
            {"key": "producto", "label": "Producto", "format": "text"},
            {"key": "stock_actual", "label": "Stock Actual", "format": "int"},
            {"key": "monto_inmovilizado_gs", "label": "Capital Inmovilizado", "format": "pyg"},
            {"key": "descuento_sugerido_pct", "label": "Desc. Sugerido", "format": "pct"},
            {"key": "recaudacion_estimada_gs", "label": "Recaudación Est.", "format": "pyg"},
        ],
        "filas": [
            {
                "product_id": str(o.product_id),
                "producto": o.producto,
                "stock_actual": float(o.stock_actual),
                "monto_inmovilizado_gs": float(o.monto_inmovilizado_gs),
                "descuento_sugerido_pct": float(o.descuento_sugerido_pct),
                "recaudacion_estimada_gs": float(o.recaudacion_estimada_gs),
            }
            for o in opps
        ],
    }


async def create_whatsapp_coupon_promotion(
    db: AsyncSession,
    company_id: str,
    descuento_pct: float = 15.0,
    customer_name: Optional[str] = None,
    codigo_cupon: Optional[str] = None,
    producto_ids: Optional[List[str]] = None,
    dias_vigencia: int = 7,
    motivo: str = "Cupón WhatsApp generado desde CMO Virtual",
    tipo_beneficio: str = "porcentaje",
    descuento_gs: Optional[float] = None,
    valor_maximo: Optional[float] = None,
    monto_minimo_compra: Optional[float] = None,
    excluir_categoria_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Persiste un cupón real en promotions (requiere_cupon=true, origen='marketing_cmo') para uso en caja."""
    today = datetime.now(PARAGUAY_TZ).date()
    hasta = today + timedelta(days=max(1, dias_vigencia))

    # Generar código único EXTRA-XXXX si no se proveyó uno válido
    code = (codigo_cupon or "").strip().upper()[:50]
    if not code:
        code = f"EXTRA-{secrets.token_hex(2).upper()}"
    for _ in range(5):
        exists = (await db.execute(
            text("SELECT 1 FROM promotions WHERE company_id = :cid AND UPPER(codigo_cupon) = :code LIMIT 1"),
            {"cid": company_id, "code": code}
        )).first()
        if not exists:
            break
        code = f"EXTRA-{secrets.token_hex(2).upper()}"

    verified_uuids: List[uuid.UUID] = []
    for p in (producto_ids or []):
        try:
            verified_uuids.append(uuid.UUID(str(p).strip()))
        except Exception:
            pass
    if verified_uuids:
        rows = (await db.execute(
            text("SELECT id FROM products WHERE company_id = :cid AND id = ANY(:pids) AND activo = true"),
            {"cid": company_id, "pids": verified_uuids},
        )).fetchall()
        verified_uuids = [r[0] for r in rows]

    excluir_uuids: List[uuid.UUID] = []
    for c in (excluir_categoria_ids or []):
        try:
            excluir_uuids.append(uuid.UUID(str(c).strip()))
        except Exception:
            pass

    promo_id = str(uuid.uuid4())
    aplica_a = "producto" if verified_uuids else "carrito"
    nombre_promo = f"Cupón {code}" + (f" - {customer_name}" if customer_name else "")
    es_monto_fijo = tipo_beneficio == "monto_fijo" and descuento_gs and descuento_gs > 0
    tipo_col = "monto_fijo" if es_monto_fijo else "porcentaje"
    valor_col = Decimal(str(descuento_gs)) if es_monto_fijo else Decimal(str(descuento_pct))

    await db.execute(text("""
        INSERT INTO promotions (
            id, company_id, nombre, descripcion, tipo, valor, valor_maximo, monto_minimo_compra,
            aplica_a, producto_ids, excluir_categoria_ids, requiere_cupon, codigo_cupon,
            valido_desde, valido_hasta, activo, estado,
            base_calculo_pct, origen, usuario_registro, created_at, updated_at
        ) VALUES (
            :pid, :cid, :nombre, :desc, :tipo_col, :valor, :vmax, :mmin,
            :aplica_a, :pids, :exc_cats, true, :code,
            :desde, :hasta, true, 'aprobada',
            'venta', 'marketing_cmo', 'cmo_agent', NOW(), NOW()
        )
    """), {
        "pid": promo_id,
        "cid": company_id,
        "nombre": nombre_promo[:150],
        "desc": motivo,
        "tipo_col": tipo_col,
        "valor": valor_col,
        "vmax": Decimal(str(valor_maximo)) if valor_maximo else None,
        "mmin": Decimal(str(monto_minimo_compra)) if monto_minimo_compra else None,
        "aplica_a": aplica_a,
        "pids": verified_uuids or None,
        "exc_cats": excluir_uuids or None,
        "code": code,
        "desde": today,
        "hasta": hasta,
    })
    await db.commit()

    desc_label = f"₲ {int(descuento_gs):,d}".replace(",", ".") + " OFF" if es_monto_fijo else f"{descuento_pct:g}% OFF"
    return {
        "success": True,
        "promotion_id": promo_id,
        "codigo_cupon": code,
        "tipo": tipo_col,
        "descuento_pct": float(descuento_pct) if not es_monto_fijo else 0.0,
        "descuento_gs": float(descuento_gs) if es_monto_fijo else 0.0,
        "aplica_a": aplica_a,
        "categorias_excluidas": len(excluir_uuids),
        "valido_desde": today.strftime("%Y-%m-%d"),
        "valido_hasta": hasta.strftime("%Y-%m-%d"),
        "mensaje": f"Cupón {code} ({desc_label}) activado en caja hasta el {hasta.strftime('%d/%m/%Y')}."
    }


async def get_suggested_products_by_ticket(
    db: AsyncSession,
    company_id: str,
    ticket_promedio_gs: float,
    customer_id: Optional[str] = None,
    limit: int = 5,
) -> List[Dict[str, Any]]:
    """Sugiere productos reales del catálogo cuyo precio y categoría calzan con el ticket promedio del cliente."""
    t_prom = max(0.0, float(ticket_promedio_gs or 0))
    # Rango objetivo: entre 15% y 85% del ticket promedio (o 10.000 - 120.000 si no tiene ticket aún)
    min_p = round(t_prom * 0.15) if t_prom > 20_000 else 10_000
    max_p = round(t_prom * 0.85) if t_prom > 20_000 else 120_000
    target_p = round(t_prom * 0.40) if t_prom > 20_000 else 45_000

    # Categorías/productos que el cliente ya compró para priorizar afinidad sin repetir exactamente lo mismo
    fav_keywords: List[str] = []
    if customer_id:
        try:
            async with db.begin_nested():
                fav_rows = (await db.execute(text("""
                    SELECT DISTINCT split_part(UPPER(cti.descripcion), ' ', 1)
                    FROM cupon_ticket_items cti
                    JOIN cupon_tickets ct ON cti.ticket_id = ct.id
                    WHERE ct.cliente_id::text = :clid
                    LIMIT 5
                """), {"clid": customer_id})).fetchall()
                fav_keywords = [str(r[0]) for r in fav_rows if r[0] and len(str(r[0])) >= 4]
        except Exception:
            pass

    q = text("""
        SELECT
            p.id,
            p.nombre,
            COALESCE(p.precio_venta, 0) AS precio_venta,
            COALESCE(NULLIF(p.costo_promedio, 0), p.ultimo_costo, 0) AS costo,
            COALESCE(c.nombre, 'General') AS categoria,
            COALESCE(SUM(st.cantidad), 0) AS stock_actual
        FROM products p
        LEFT JOIN product_categories c ON c.id = p.categoria_id
        LEFT JOIN stock st ON st.product_id = p.id
        WHERE p.company_id = CAST(:cid AS uuid)
          AND p.activo = true
          AND COALESCE(p.precio_venta, 0) BETWEEN :min_p AND :max_p
          AND p.nombre NOT ILIKE '%insumo%'
          AND p.nombre NOT ILIKE '%uso interno%'
        GROUP BY p.id, p.nombre, p.precio_venta, p.costo_promedio, p.ultimo_costo, c.nombre
        HAVING COALESCE(SUM(st.cantidad), 0) > 0
        ORDER BY ABS(COALESCE(p.precio_venta, 0) - :target_p) ASC, COALESCE(SUM(st.cantidad), 0) DESC
        LIMIT :lim
    """)
    rows = (await db.execute(q, {
        "cid": company_id,
        "min_p": min_p,
        "max_p": max_p,
        "target_p": target_p,
        "lim": min(15, max(1, limit)),
    })).fetchall()

    items = []
    for r in rows:
        pv = float(r[2] or 0)
        costo = float(r[3] or 0)
        margen = round(((pv - costo) / pv) * 100, 1) if pv > 0 and costo > 0 else None
        afinidad = any(kw in str(r[1]).upper() for kw in fav_keywords)
        motivo = (
            f"Afinidad con su historial y calza con su ticket promedio (₲ {int(t_prom):,})".replace(",", ".")
            if afinidad
            else f"Calza con su ticket promedio (₲ {int(t_prom):,}) · Stock disponible".replace(",", ".")
        )
        items.append({
            "product_id": str(r[0]),
            "nombre": str(r[1]),
            "precio_venta_gs": pv,
            "categoria": str(r[4]),
            "margen_pct": margen,
            "stock_actual": float(r[5] or 0),
            "motivo": motivo,
        })
    return items


async def record_learned_rule(
    db: AsyncSession, company_id: str, regla: str, categoria: str = "marketing", origen: str = "cmo_agent"
) -> Dict[str, Any]:
    """Guarda una regla o aprendizaje en company_business_rules para memoria permanente."""
    rule_id = str(uuid.uuid4())
    q = text("""
        INSERT INTO company_business_rules (id, company_id, regla, categoria, origen, activa, confianza, created_at)
        VALUES (:id, :cid, :regla, :cat, :orig, true, 0.95, NOW())
    """)
    await db.execute(q, {
        "id": rule_id,
        "cid": company_id,
        "regla": regla,
        "cat": categoria,
        "orig": origen
    })
    await db.commit()
    return {"success": True, "id": rule_id, "regla": regla}


async def get_learned_rules(db: AsyncSession, company_id: str) -> List[LearnedRuleItem]:
    """Recupera la memoria continua del negocio y buenas prácticas aprendidas."""
    q = text("""
        SELECT id, regla, categoria, origen, activa, confianza, created_at
        FROM company_business_rules
        WHERE company_id = :cid AND (categoria LIKE '%market%' OR categoria = 'general')
        ORDER BY created_at DESC
        LIMIT 20
    """)
    rows = (await db.execute(q, {"cid": company_id})).fetchall()
    rules = []
    for r in rows:
        rules.append(LearnedRuleItem(
            id=str(r[0]),
            regla=str(r[1]),
            categoria=str(r[2]),
            origen=str(r[3]),
            activa=bool(r[4]),
            confianza=float(r[5] or 1.0),
            created_at=r[6].strftime("%d/%m/%Y %H:%M") if r[6] else None
        ))
    return rules


async def recalculate_customer_rfm_and_habits(db: AsyncSession, company_id: str) -> Dict[str, Any]:
    """Motor de Re-Perfilado Dinámico Continuo.
    Recalcula compras, ticket promedio, recencia, y reasigna etiquetas vivas sobre cupones_clientes."""
    now = datetime.now(PARAGUAY_TZ)

    # 1. Recalcular métricas de consumo acumuladas desde cupon_tickets
    q_recalc_metrics = text("""
        UPDATE cupones_clientes cc
        SET 
            total_gastado = sub.tot_gastado,
            cantidad_compras = sub.cant_compras,
            ticket_promedio = sub.t_promedio,
            ultimo_consumo = sub.ult_consumo,
            updated_at = NOW()
        FROM (
            SELECT 
                cliente_id,
                COALESCE(SUM(monto_compra), 0) as tot_gastado,
                COUNT(id) as cant_compras,
                COALESCE(AVG(monto_compra), 0) as t_promedio,
                MAX(COALESCE(fecha_compra, fecha_captura)) as ult_consumo
            FROM cupon_tickets
            WHERE company_id = :cid
            GROUP BY cliente_id
        ) sub
        WHERE cc.id = sub.cliente_id AND cc.company_id = :cid
    """)
    await db.execute(q_recalc_metrics, {"cid": company_id})
    await db.commit()
    await _sync_cupones_from_live_sales(db, company_id, force=True)
    await db.commit()

    # 2. Asignar etiquetas básicas de valor y riesgo (VIP Platino, Oro, Frecuente, Riesgo Churn)
    q_all = text("""
        SELECT id, total_gastado, cantidad_compras, ultimo_consumo, segmentos
        FROM cupones_clientes
        WHERE company_id = :cid AND activo = true
    """)
    rows = (await db.execute(q_all, {"cid": company_id})).fetchall()

    actualizados = 0
    rescatados_count = 0
    en_riesgo_count = 0

    for r in rows:
        cid_val = r[0]
        tot = float(r[1] or 0)
        compras = int(r[2] or 0)
        ult = r[3]
        ult_py = ult.astimezone(PARAGUAY_TZ) if (ult and getattr(ult, "tzinfo", None) is not None) else ult
        seg_actual = (r[4] or "").split(",") if r[4] else []
        seg_set = set([s.strip() for s in seg_actual if s.strip()])

        dias_inactivo = max(0, (now.date() - ult_py.date()).days) if ult_py else 60

        # Nivel de valor
        if tot >= 3_000_000:
            seg_set.add("VIP Platino")
            seg_set.discard("VIP Oro")
            seg_set.discard("Ocasional")
        elif tot >= 1_500_000:
            seg_set.add("VIP Oro")
            seg_set.discard("VIP Platino")
            seg_set.discard("Ocasional")
        elif compras >= 4:
            seg_set.add("Frecuente")
            seg_set.discard("Ocasional")
        else:
            seg_set.add("Ocasional")

        # Dinámica de Churn / Rescate
        if dias_inactivo >= DIAS_CHURN_RIESGO and (tot >= 1_500_000 or compras >= 3):
            seg_set.add("Riesgo Churn")
            en_riesgo_count += 1
        else:
            if "Riesgo Churn" in seg_set:
                seg_set.discard("Riesgo Churn")
                seg_set.add("Cliente Rescatado")
                rescatados_count += 1

        # Guardar etiquetas actualizadas
        new_segs = ",".join(sorted(list(seg_set)))
        q_upd = text("UPDATE cupones_clientes SET segmentos = :segs WHERE id = :id")
        await db.execute(q_upd, {"segs": new_segs, "id": cid_val})
        actualizados += 1

    await db.commit()

    return {
        "success": True,
        "total_clientes_recalculados": actualizados,
        "clientes_en_riesgo": en_riesgo_count,
        "clientes_rescatados_recientes": rescatados_count,
        "mensaje": f"Se recalcularon {actualizados:,d} clientes. {en_riesgo_count} en riesgo de abandono y {rescatados_count} clientes que volvieron a comprar tras campañas."
    }


async def create_custom_audience_tag(
    db: AsyncSession, company_id: str, tag_name: str,
    producto_keyword: Optional[str] = None, barrio: Optional[str] = None, min_gasto: Optional[float] = None
) -> Dict[str, Any]:
    """Crea una etiqueta personalizada y la asigna a los clientes que cumplan los criterios de hábitos reales."""
    clean_tag = tag_name.strip()
    if not clean_tag:
        return {"success": False, "error": "El nombre de la etiqueta no puede estar vacío."}

    # Buscar clientes objetivo
    cliente_ids_target = set()

    # Si hay palabra clave de producto (ej. 'Costilla', 'Cerveza', 'Pañal', 'Yerba')
    if producto_keyword:
        q_prod = text("""
            SELECT DISTINCT ct.cliente_id
            FROM cupon_ticket_items cti
            JOIN cupon_tickets ct ON cti.ticket_id = ct.id
            WHERE ct.company_id = :cid AND cti.descripcion ILIKE :kw
        """)
        p_rows = (await db.execute(q_prod, {"cid": company_id, "kw": f"%{producto_keyword}%"})).fetchall()
        for pr in p_rows:
            if pr[0]:
                cliente_ids_target.add(str(pr[0]))

    # Si hay filtro de barrio o gasto
    filtros = ["company_id = :cid", "activo = true"]
    params: Dict[str, Any] = {"cid": company_id}
    if barrio:
        filtros.append("barrio ILIKE :barrio")
        params["barrio"] = f"%{barrio}%"
    if min_gasto:
        filtros.append("total_gastado >= :min_gasto")
        params["min_gasto"] = min_gasto

    q_cli = text(f"SELECT id FROM cupones_clientes WHERE {' AND '.join(filtros)}")
    c_rows = (await db.execute(q_cli, params)).fetchall()

    if not producto_keyword:
        for cr in c_rows:
            cliente_ids_target.add(str(cr[0]))
    else:
        # Intersección
        cli_ids_barrio = set(str(cr[0]) for cr in c_rows)
        cliente_ids_target = cliente_ids_target.intersection(cli_ids_barrio)

    if not cliente_ids_target:
        return {"success": True, "etiqueta": clean_tag, "clientes_asignados": 0, "mensaje": "Ningún cliente cumplió con los criterios especificados."}

    # Asignar etiqueta en segmentos
    for cid_str in cliente_ids_target:
        q_get = text("SELECT segmentos FROM cupones_clientes WHERE id = :id")
        curr = (await db.execute(q_get, {"id": cid_str})).scalar() or ""
        segs = set([s.strip() for s in curr.split(",") if s.strip()])
        segs.add(clean_tag)
        await db.execute(text("UPDATE cupones_clientes SET segmentos = :s WHERE id = :id"), {"s": ",".join(sorted(list(segs))), "id": cid_str})

    await db.commit()

    # Guardar la regla de creación de etiqueta en la memoria continua del CMO
    await record_learned_rule(
        db, company_id,
        f"Etiqueta creada: '{clean_tag}' (Criterio: {producto_keyword or ''} {barrio or ''} {f'Gasto >= ₲ {min_gasto:,.0f}'.replace(',', '.') if min_gasto else ''}) asignada a {len(cliente_ids_target)} clientes.",
        categoria="audiencias",
        origen="cmo_segmentacion"
    )

    return {
        "success": True,
        "etiqueta": clean_tag,
        "clientes_asignados": len(cliente_ids_target),
        "mensaje": f"Etiqueta '{clean_tag}' creada y asignada a {len(cliente_ids_target):,d} clientes reales."
    }


async def get_audience_tags_summary(db: AsyncSession, company_id: str) -> List[Dict[str, Any]]:
    """Obtiene el listado de todas las etiquetas dinámicas activas con el conteo de clientes."""
    q = text("SELECT segmentos FROM cupones_clientes WHERE company_id = :cid AND activo = true AND segmentos IS NOT NULL")
    rows = (await db.execute(q, {"cid": company_id})).fetchall()

    conteo: Dict[str, int] = {}
    for r in rows:
        cadena = r[0] or ""
        tags = [t.strip() for t in cadena.split(",") if t.strip()]
        for t in tags:
            conteo[t] = conteo.get(t, 0) + 1

    resultado = [{"etiqueta": k, "cantidad": v} for k, v in sorted(conteo.items(), key=lambda x: x[1], reverse=True)]
    return resultado

