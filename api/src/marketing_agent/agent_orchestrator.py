"""Orquestador de Inteligencia de Marketing Híbrido (Gemini Flash + Ollama Local + Motor SQL).

Implementa un agente ReAct autónomo para el Gerente de Marketing IA (CMO Virtual) de Extra Supermercado:
- Tool-Calling real hacia PostgreSQL (cupones_clientes, cupon_ticket_items, products, stock, promotions, kiosk_banners).
- Sincronización continua con el CFO Virtual (sobre-stock y piso de margen) y el Copiloto Comercial (CSO).
- Memoria corporativa permanente en company_business_rules.
- Rigor absoluto: nunca inventa clientes, productos, UUIDs ni métricas fuera de la base de datos.
"""

import base64
import json
import logging
import re
import uuid
from typing import Optional, Any, List, Dict

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from api.src.config import settings
from api.src.finance_agent.service import get_inter_agent_sync
from api.src.marketing_agent import service
from api.src.marketing_agent.schemas import ChatMessageResponse, ActionOutcome

logger = logging.getLogger("cmo_agent_orchestrator")

GEMINI_MODEL = "gemini-3.5-flash-lite"


def _strip_think_tags(content: str) -> str:
    if not content:
        return ""
    return re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()


TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "get_tripartite_status",
            "description": "Consulta el estado vivo de la tríada (CFO - CMO - CSO): margen real acumulado, piso de margen exigido por finanzas, valor total de sobrestock, promociones activas y directivas.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_cfo_overstock_opportunities",
            "description": "Lista los productos reales con mayor capital inmovilizado (sobre-stock) detectados por el CFO, incluyendo su product_id UUID, stock_actual, monto_inmovilizado_gs y descuento_sugerido_pct.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_products_for_promo",
            "description": "Busca productos reales activos en el catálogo de Extra Supermercado por nombre o código de barras. Devuelve product_id (UUID), precio_venta_gs, costo_gs, stock_actual y margen_actual_pct. Úsala SIEMPRE antes de crear una promoción.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Nombre parcial o código de barras del producto (ej: 'costilla', 'brahma', 'yerba')."},
                    "limit": {"type": "integer", "description": "Cantidad máxima de resultados. Default: 8"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_rfm_customer_segments",
            "description": "Obtiene la segmentación RFM viva de clientes fidelizados de Extra Supermercado (VIP Champions, VIPs en riesgo de abandono, Frecuentes y Ocasionales) con sus conteos y montos reales.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "query_customers_by_criteria",
            "description": "Arma una lista de clientes reales de caja (customers + sales) filtrando por cualquier combinación de criterios: producto comprado, categoría, día de la semana (ej: 'viernes'), solo ese día (ej: clientes que solo vienen los viernes), mínimo de compras, gasto total, ticket promedio, días inactivo o ciudad/barrio. Devuelve customer_id (UUID para Ver 360), documento, teléfono, compras, días inactivo, día preferido y productos favoritos.",
            "parameters": {
                "type": "object",
                "properties": {
                    "producto_comprado": {"type": "string", "description": "Nombre o parte del nombre del producto comprado (ej: 'costilla', 'red bull', 'leche')."},
                    "categoria_comprada": {"type": "string", "description": "Nombre de categoría comprada (ej: 'carniceria', 'bebidas', 'panaderia')."},
                    "dia_semana": {"type": "string", "description": "Día de la semana en español: 'lunes', 'martes', 'miercoles', 'jueves', 'viernes', 'sabado', 'domingo'."},
                    "solo_ese_dia": {"type": "boolean", "description": "True si el usuario pidió clientes que SOLO o mayoritariamente (>=70%) vienen ese día de la semana."},
                    "min_compras": {"type": "integer", "description": "Cantidad mínima de tickets/compras."},
                    "min_gasto_total": {"type": "number", "description": "Gasto total mínimo en Guaraníes."},
                    "min_ticket_promedio": {"type": "number", "description": "Ticket promedio mínimo en Guaraníes."},
                    "min_dias_inactivo": {"type": "integer", "description": "Mínimo de días desde la última compra."},
                    "max_dias_inactivo": {"type": "integer", "description": "Máximo de días desde la última compra (ej: 7 para activos recientes)."},
                    "ciudad_barrio": {"type": "string", "description": "Filtro por ciudad o dirección/barrio."},
                    "solo_con_telefono": {"type": "boolean", "description": "True para traer solo clientes con teléfono registrado."},
                    "limit": {"type": "integer", "description": "Cantidad máxima de clientes (máx 30, default 15)."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_customer_1to1_offer",
            "description": "Crea una oferta personalizada 1-a-1 (uso único en caja, protegida contra venta bajo costo) para uno o varios clientes específicos de la lista. Requiere customer_ids reales (UUIDs de query_customers_by_criteria) y product_id real (UUID de search_products_for_promo o get_cfo_overstock_opportunities).",
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_ids": {"type": "array", "items": {"type": "string"}, "description": "Lista de UUIDs reales de clientes."},
                    "product_id": {"type": "string", "description": "UUID real del producto en promoción."},
                    "descuento_pct": {"type": "number", "description": "Porcentaje de descuento (ej: 15)."},
                    "dias_vigencia": {"type": "integer", "description": "Días de vigencia (default: 7)."},
                    "titulo": {"type": "string", "description": "Título comercial corto de la oferta."}
                },
                "required": ["customer_ids", "product_id", "descuento_pct"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_customers_with_favorite_products",
            "description": "Obtiene clientes reales con su teléfono, barrio, gasto, días inactivo y sus 3 productos más comprados desde cupon_ticket_items.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Cantidad de clientes a recuperar (máx 20). Default: 6"},
                    "solo_inactivos": {"type": "boolean", "description": "True para filtrar clientes VIP/frecuentes con >= 20 días sin comprar."},
                    "min_dias_inactivo": {"type": "integer", "description": "Mínimo de días sin comprar (ej: 8 para audiencia +8 días sin compra)."},
                    "segmento": {"type": "string", "description": "Segmento o etiqueta opcional: 'churn', 'champions', 'frecuentes', 'ocasionales' o nombre de etiqueta."},
                    "search": {"type": "string", "description": "Búsqueda opcional por nombre, documento o barrio."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_promotions_pulse",
            "description": "Obtiene el diagnóstico comercial en vivo de las promociones en cajas POS: pulso, tickets vendidos reales, monto facturado y productos involucrados.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_pos_promotion",
            "description": "Crea y activa una promoción real en la base de datos (tabla promotions) para que las cajas físicas (POS) descuenten automáticamente al cobrar. Requiere product_id UUID reales obtenidos previamente con search_products_for_promo o get_cfo_overstock_opportunities.",
            "parameters": {
                "type": "object",
                "properties": {
                    "nombre": {"type": "string", "description": "Nombre comercial de la promo."},
                    "descuento_pct": {"type": "number", "description": "Porcentaje de descuento (ej: 15.0)."},
                    "producto_ids": {"type": "array", "items": {"type": "string"}, "description": "Lista de UUIDs reales de productos en catálogo."},
                    "dias_vigencia": {"type": "integer", "description": "Días de duración de la promo (default: 7)."},
                    "motivo": {"type": "string", "description": "Justificación estratégica de la promoción."}
                },
                "required": ["nombre", "descuento_pct", "producto_ids"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_whatsapp_coupon",
            "description": "Genera y persiste un cupón real en la tabla promotions (requiere_cupon=true, codigo EXTRA-XXXX, valido 7 días) para que rija automáticamente en caja y se envíe por WhatsApp.",
            "parameters": {
                "type": "object",
                "properties": {
                    "descuento_pct": {"type": "number", "description": "Porcentaje de descuento del cupón (ej: 15.0)."},
                    "customer_name": {"type": "string", "description": "Nombre del cliente o segmento destinatario."},
                    "codigo_cupon": {"type": "string", "description": "Código opcional (si se omite, genera EXTRA-XXXX)."},
                    "producto_ids": {"type": "array", "items": {"type": "string"}, "description": "UUIDs opcionales de productos; si se omite aplica al carrito completo."},
                    "dias_vigencia": {"type": "integer", "description": "Días de vigencia (default: 7)."},
                    "motivo": {"type": "string", "description": "Motivo o campaña del cupón."}
                },
                "required": ["descuento_pct"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_suggested_products_by_ticket",
            "description": "Sugiere productos reales del catálogo cuyo precio y categoría calzan con el ticket promedio de un cliente.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_promedio_gs": {"type": "number", "description": "Ticket promedio del cliente en Guaraníes."},
                    "customer_id": {"type": "string", "description": "UUID opcional del cliente en cupones_clientes."},
                    "limit": {"type": "integer", "description": "Cantidad máxima de productos a sugerir (default: 5)."}
                },
                "required": ["ticket_promedio_gs"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "publish_kiosk_banner",
            "description": "Publica un banner publicitario real en los Kioscos verificadores de precios del salón de ventas (tabla kiosk_banners).",
            "parameters": {
                "type": "object",
                "properties": {
                    "titulo": {"type": "string", "description": "Título principal del banner."},
                    "subtitulo": {"type": "string", "description": "Subtítulo o descripción de la oferta."},
                    "descuento_texto": {"type": "string", "description": "Texto del descuento (ej: '15% OFF')."},
                    "color": {"type": "string", "enum": ["orange", "emerald", "amber", "purple", "blue", "rose"], "description": "Paleta visual."}
                },
                "required": ["titulo", "descuento_texto"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_learned_rules",
            "description": "Consulta las reglas de negocio y políticas de marketing guardadas en la memoria permanente (company_business_rules).",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "record_marketing_rule",
            "description": "Guarda una regla o política de marketing en la memoria permanente del negocio (company_business_rules).",
            "parameters": {
                "type": "object",
                "properties": {
                    "regla": {"type": "string", "description": "Texto exacto de la regla o aprendizaje."},
                    "categoria": {"type": "string", "description": "Categoría de la regla (default: 'marketing')."}
                },
                "required": ["regla"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "reprofile_customer_base",
            "description": "Recalcula métricas RFM reales (compras, ticket promedio, recencia y etiquetas de riesgo/rescate) en cupones_clientes.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_audience_tags",
            "description": "Lista las etiquetas dinámicas existentes en la base de clientes con su cantidad real de clientes.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_custom_audience_tag",
            "description": "Crea una nueva etiqueta dinámica y la asigna a los clientes reales que cumplan los criterios en la base de datos.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tag_name": {"type": "string", "description": "Nombre de la etiqueta a crear."},
                    "producto_keyword": {"type": "string", "description": "Palabra clave de producto en su historial."},
                    "barrio": {"type": "string", "description": "Filtro de barrio."},
                    "min_gasto": {"type": "number", "description": "Gasto total acumulado mínimo en Guaraníes."}
                },
                "required": ["tag_name"]
            }
        }
    }
]


async def _execute_tool(db: AsyncSession, company_id: str, tool_name: str, args: Dict[str, Any]) -> Any:
    """Ejecuta las herramientas reales de Marketing contra PostgreSQL."""
    if tool_name == "get_promotions_pulse":
        promos = await service.get_promotions_with_ai_pulse(db, company_id)
        return [p.model_dump() for p in promos[:10]]

    elif tool_name == "get_tripartite_status":
        sync = await service.get_tripartite_sync_status(db, company_id)
        return {
            "estado_general": sync.estado_general,
            "cfo_margen_actual_pct": sync.cfo_margen_actual_pct,
            "cfo_margen_piso_pct": sync.cfo_margen_piso_pct,
            "cfo_sobrestock_valor_gs": sync.cfo_sobrestock_valor_gs,
            "cmo_promociones_activas": sync.cmo_promociones_activas,
            "cmo_clientes_fidelizados_impactados": sync.cmo_clientes_fidelizados_impactados,
            "cso_meta_cumplimiento_pct": sync.cso_meta_cumplimiento_pct,
            "cso_facturacion_mes_gs": sync.cso_facturacion_mes_gs,
            "cso_tickets_mes": sync.cso_tickets_mes,
            "alertas_alineacion": sync.alertas_alineacion,
            "directivas_activas": [d.model_dump() for d in sync.directivas_activas[:5]]
        }

    elif tool_name == "get_cfo_overstock_opportunities":
        cfo_sync = await get_inter_agent_sync(db, company_id)
        insumo_keywords = ("insumo", "p/insumo", "bolsa interna", "uso interno", "materia prima")
        opps = [
            {
                "product_id": str(o.product_id),
                "producto": o.producto,
                "stock_actual": o.stock_actual,
                "monto_inmovilizado_gs": o.monto_inmovilizado_gs,
                "descuento_sugerido_pct": o.descuento_sugerido_pct,
                "recaudacion_estimada_gs": o.recaudacion_estimada_gs,
            }
            for o in cfo_sync.oportunidades_flash_stock
            if not any(k in o.producto.lower() for k in insumo_keywords)
        ]
        return {"oportunidades": opps, "total_encontradas": len(opps)}

    elif tool_name == "search_products_for_promo":
        query = str(args.get("query", "")).strip()
        limit = min(20, max(1, int(args.get("limit", 8))))
        items = await service.search_products_for_promo(db, company_id, query, limit=limit)
        return {"productos": items, "total_encontrados": len(items)}

    elif tool_name == "get_rfm_customer_segments":
        rfm = await service.get_real_rfm_segments(db, company_id)
        return {
            "total_clientes_fidelizados": rfm["total_clientes"],
            "champions_vip_count": len(rfm["champions_vip"]),
            "vip_inactivos_count": len(rfm["vip_inactivos"]),
            "frecuentes_count": len(rfm["frecuentes"]),
            "ocasionales_count": len(rfm["ocasionales"]),
            "gasto_acumulado_vip_gs": sum(c["total_gastado"] for c in rfm["champions_vip"]),
            "gasto_acumulado_vip_inactivos_gs": sum(c["total_gastado"] for c in rfm["vip_inactivos"])
        }

    elif tool_name == "query_customers_by_criteria":
        return await service.query_customers_by_criteria(
            db,
            company_id,
            producto_comprado=args.get("producto_comprado"),
            categoria_comprada=args.get("categoria_comprada"),
            dia_semana=args.get("dia_semana"),
            solo_ese_dia=bool(args.get("solo_ese_dia", False)),
            min_compras=int(args["min_compras"]) if args.get("min_compras") is not None else None,
            min_gasto_total=float(args["min_gasto_total"]) if args.get("min_gasto_total") is not None else None,
            min_ticket_promedio=float(args["min_ticket_promedio"]) if args.get("min_ticket_promedio") is not None else None,
            min_dias_inactivo=int(args["min_dias_inactivo"]) if args.get("min_dias_inactivo") is not None else None,
            max_dias_inactivo=int(args["max_dias_inactivo"]) if args.get("max_dias_inactivo") is not None else None,
            ciudad_barrio=args.get("ciudad_barrio"),
            solo_con_telefono=bool(args.get("solo_con_telefono", False)),
            limit=int(args.get("limit", 15)),
        )

    elif tool_name == "create_customer_1to1_offer":
        from api.src.customer360.service import create_personalized_offer
        cids = args.get("customer_ids") or []
        pid = str(args.get("product_id") or "").strip()
        pct = float(args.get("descuento_pct", 15.0))
        dias = int(args.get("dias_vigencia", 7))
        titulo_base = str(args.get("titulo") or f"Beneficio Exclusivo {pct:.0f}% OFF")
        created = []
        errors = []
        for cid_item in cids[:30]:
            try:
                res_off = await create_personalized_offer(
                    db, company_id, str(cid_item), pid,
                    titulo=titulo_base,
                    descripcion=f"Oferta 1-a-1 creada desde Copiloto CMO ({pct:.0f}% OFF).",
                    tipo="descuento_porcentaje",
                    valor=pct,
                    dias_validez=dias,
                )
                created.append({
                    "customer_id": str(cid_item),
                    "offer_id": res_off["id"],
                    "producto": res_off["producto_nombre"],
                    "precio_oferta": res_off["precio_oferta"],
                    "margen_pct": res_off["margen_estimado_pct"],
                })
            except Exception as err:
                errors.append({"customer_id": str(cid_item), "error": str(err)})
        return {"created_count": len(created), "created": created, "errors": errors}

    elif tool_name == "get_customers_with_favorite_products":
        lim = min(20, max(1, int(args.get("limit", 6))))
        inactivos = bool(args.get("solo_inactivos", False))
        min_dias = int(args["min_dias_inactivo"]) if args.get("min_dias_inactivo") is not None else None
        segmento = args.get("segmento")
        search = args.get("search")
        custs = await service.get_top_customers_with_favorite_products(
            db, company_id, segmento=segmento, search=search, limit=lim,
            solo_inactivos=inactivos, min_dias_inactivo=min_dias
        )
        return [c.model_dump() for c in custs]

    elif tool_name == "create_pos_promotion":
        return await service.create_pos_promotion_record(
            db, company_id,
            nombre=str(args.get("nombre", "Promoción Especial")),
            tipo=str(args.get("tipo", "porcentaje")),
            producto_ids=args.get("producto_ids", []),
            descuento_pct=float(args.get("descuento_pct", 10.0)),
            dias_vigencia=int(args.get("dias_vigencia", 7)),
            motivo=str(args.get("motivo", "Activada por CMO Virtual"))
        )

    elif tool_name == "create_whatsapp_coupon":
        return await service.create_whatsapp_coupon_promotion(
            db, company_id,
            descuento_pct=float(args.get("descuento_pct", 15.0)),
            customer_name=args.get("customer_name"),
            codigo_cupon=args.get("codigo_cupon"),
            producto_ids=args.get("producto_ids"),
            dias_vigencia=int(args.get("dias_vigencia", 7)),
            motivo=str(args.get("motivo", "Cupón WhatsApp generado por CMO Virtual")),
        )

    elif tool_name == "get_suggested_products_by_ticket":
        items = await service.get_suggested_products_by_ticket(
            db, company_id,
            ticket_promedio_gs=float(args.get("ticket_promedio_gs", 0)),
            customer_id=args.get("customer_id"),
            limit=int(args.get("limit", 5)),
        )
        return {"productos_sugeridos": items, "total": len(items)}

    elif tool_name == "publish_kiosk_banner":
        bid = str(uuid.uuid4())
        q = text("""
            INSERT INTO kiosk_banners (id, company_id, titulo, subtitulo, etiqueta, descuento_texto, color, activo, orden, created_at, updated_at)
            VALUES (:id, :cid, :tit, :sub, 'OFERTA SALÓN', :desc, :col, true, 0, NOW(), NOW())
        """)
        await db.execute(q, {
            "id": bid,
            "cid": company_id,
            "tit": str(args.get("titulo", "Oferta Especial")),
            "sub": str(args.get("subtitulo", "")),
            "desc": str(args.get("descuento_texto", "PROMO")),
            "col": str(args.get("color", "purple"))
        })
        await db.commit()
        return {"success": True, "banner_id": bid, "titulo": args.get("titulo"), "mensaje": "Banner publicado y rotando en terminales del salón."}

    elif tool_name == "get_learned_rules":
        rules = await service.get_learned_rules(db, company_id)
        return [r.model_dump() for r in rules]

    elif tool_name == "record_marketing_rule":
        regla = str(args.get("regla", "")).strip()
        cat = str(args.get("categoria", "marketing"))
        if not regla:
            return {"success": False, "error": "La regla no puede estar vacía."}
        return await service.record_learned_rule(db, company_id, regla, cat)

    elif tool_name == "reprofile_customer_base":
        return await service.recalculate_customer_rfm_and_habits(db, company_id)

    elif tool_name == "get_audience_tags":
        return await service.get_audience_tags_summary(db, company_id)

    elif tool_name == "create_custom_audience_tag":
        return await service.create_custom_audience_tag(
            db, company_id,
            tag_name=str(args.get("tag_name", "")),
            producto_keyword=args.get("producto_keyword"),
            barrio=args.get("barrio"),
            min_gasto=float(args.get("min_gasto")) if args.get("min_gasto") else None
        )

    return {"error": f"Herramienta desconocida: {tool_name}"}


def _build_action_outcome(t_name: str, t_args: Dict[str, Any], tool_res: Any) -> Optional[ActionOutcome]:
    if not isinstance(tool_res, dict) or tool_res.get("success") is False:
        return None
    if t_name == "create_pos_promotion":
        return ActionOutcome(
            tipo="pos_promotion",
            titulo="Promoción Inyectada en POS",
            descripcion=f"{t_args.get('nombre')} ({t_args.get('descuento_pct')}% OFF)",
            data=tool_res,
            ejecutable=False
        )
    if t_name == "create_whatsapp_coupon":
        return ActionOutcome(
            tipo="whatsapp_coupon",
            titulo=f"Cupón Real Creado: {tool_res.get('codigo_cupon')}",
            descripcion=f"{tool_res.get('descuento_pct')}% OFF · Válido hasta {tool_res.get('valido_hasta')}",
            data=tool_res,
            ejecutable=False
        )
    if t_name == "publish_kiosk_banner":
        return ActionOutcome(
            tipo="kiosk_banner",
            titulo="Banner Publicado en Salón",
            descripcion=f"{t_args.get('titulo')} ({t_args.get('descuento_texto')})",
            data=tool_res,
            ejecutable=False
        )
    if t_name == "record_marketing_rule":
        return ActionOutcome(
            tipo="memory_rule",
            titulo="Regla Grabada en Memoria",
            descripcion=str(t_args.get("regla", "")),
            data=tool_res,
            ejecutable=False
        )
    if t_name == "reprofile_customer_base":
        return ActionOutcome(
            tipo="reprofile_done",
            titulo="Re-Perfilado Dinámico Completado",
            descripcion=f"{tool_res.get('total_clientes_recalculados', 0)} clientes recalculados ({tool_res.get('clientes_en_riesgo', 0)} en riesgo)",
            data=tool_res,
            ejecutable=False
        )
    if t_name == "create_customer_1to1_offer" and tool_res.get("created_count", 0) > 0:
        first_it = (tool_res.get("created") or [{}])[0]
        return ActionOutcome(
            tipo="customer_1to1_offer",
            titulo=f"Oferta 1-a-1 Activada ({tool_res.get('created_count')} cliente/s)",
            descripcion=f"{first_it.get('producto', 'Producto')} · Margen {first_it.get('margen_pct', 0)}% · Lista para caja",
            data=tool_res,
            ejecutable=False,
        )
    if t_name == "create_custom_audience_tag":
        return ActionOutcome(
            tipo="tag_created",
            titulo=f"Etiqueta Dinámica: '{t_args.get('tag_name')}'",
            descripcion=f"Asignada a {tool_res.get('clientes_asignados', 0)} clientes reales",
            data=tool_res,
            ejecutable=False
        )
    return None


async def _run_gemini_react(
    db: AsyncSession,
    company_id: str,
    system_prompt: str,
    conversation_history: Optional[List[Dict[str, Any]]],
    message: str,
    attachment_name: Optional[str] = None,
    attachment_type: Optional[str] = None,
    attachment_data: Optional[str] = None,
) -> tuple[str, Optional[ActionOutcome], Optional[List[Dict[str, Any]]]]:
    """Ejecuta el ciclo ReAct con Gemini Function Calling real."""
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key)

    func_declarations = []
    for td in TOOL_DEFINITIONS:
        fn = td["function"]
        func_declarations.append(
            types.FunctionDeclaration(
                name=fn["name"],
                description=fn["description"],
                parameters_json_schema=fn["parameters"],
            )
        )
    tools_config = [types.Tool(function_declarations=func_declarations)]

    contents: List[types.Content] = []
    if conversation_history:
        for ch in conversation_history[-8:]:
            role_raw = ch.get("role")
            txt = (ch.get("content") or "").strip()
            if role_raw in ("user", "assistant") and txt:
                g_role = "model" if role_raw == "assistant" else "user"
                contents.append(types.Content(role=g_role, parts=[types.Part(text=txt)]))

    user_parts: List[types.Part] = []
    user_text = message
    if attachment_type in ("spreadsheet", "document") and attachment_data:
        title = attachment_name or "Archivo"
        user_text += f"\n\n[ARCHIVO ADJUNTO: {title}]\n{attachment_data[:15000]}"
    user_parts.append(types.Part(text=user_text))

    if attachment_type == "image" and attachment_data:
        raw_b64 = attachment_data.split(",", 1)[-1] if "," in attachment_data else attachment_data
        mime_type = "image/jpeg"
        if attachment_data.startswith("data:") and ";base64," in attachment_data:
            mime_type = attachment_data.split(";base64,", 1)[0].replace("data:", "")
        user_parts.append(
            types.Part(inline_data=types.Blob(mime_type=mime_type, data=base64.b64decode(raw_b64)))
        )

    contents.append(types.Content(role="user", parts=user_parts))

    action_outcome: Optional[ActionOutcome] = None
    customers_list: Optional[List[Dict[str, Any]]] = None
    final_reply = ""

    for _round in range(5):
        response = await client.aio.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                tools=tools_config,
                temperature=0.15,
            ),
        )

        candidate = response.candidates[0] if response.candidates else None
        if not candidate or not candidate.content:
            break

        contents.append(candidate.content)
        f_calls = [p.function_call for p in (candidate.content.parts or []) if p.function_call]

        if not f_calls:
            final_reply = response.text or ""
            break

        tool_response_parts: List[types.Part] = []
        for fc in f_calls:
            t_name = fc.name
            t_args = dict(fc.args) if fc.args else {}
            tool_res = await _execute_tool(db, company_id, t_name, t_args)
            if t_name == "query_customers_by_criteria" and isinstance(tool_res, dict) and isinstance(tool_res.get("customers"), list):
                customers_list = tool_res["customers"]
            outcome = _build_action_outcome(t_name, t_args, tool_res)
            if outcome:
                action_outcome = outcome

            tool_response_parts.append(
                types.Part.from_function_response(
                    name=t_name,
                    response={"result": tool_res},
                )
            )

        contents.append(types.Content(role="user", parts=tool_response_parts))

    return _strip_think_tags(final_reply), action_outcome, customers_list


async def _run_ollama_react(
    db: AsyncSession,
    company_id: str,
    system_prompt: str,
    conversation_history: Optional[List[Dict[str, Any]]],
    message: str,
) -> tuple[str, Optional[ActionOutcome], Optional[List[Dict[str, Any]]]]:
    """Fallback a Ollama local con parsing corregido para /api/chat y /v1/chat/completions."""
    base_u = settings.ollama_base_url.replace("/v1", "").rstrip("/")
    ollama_url = f"{base_u}/api/chat"
    model_name = getattr(settings, "ollama_model", "qwen3:4b")

    messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    if conversation_history:
        for ch in conversation_history[-6:]:
            if ch.get("role") in ("user", "assistant"):
                messages.append({"role": ch["role"], "content": ch.get("content", "")})
    messages.append({"role": "user", "content": message})

    action_outcome: Optional[ActionOutcome] = None
    customers_list: Optional[List[Dict[str, Any]]] = None
    async with httpx.AsyncClient(timeout=25.0) as client:
        payload = {
            "model": model_name,
            "messages": messages,
            "tools": TOOL_DEFINITIONS,
            "stream": False,
            "options": {"temperature": 0.15},
        }
        resp = await client.post(ollama_url, json=payload)
        if resp.status_code != 200:
            raise RuntimeError(f"Ollama status {resp.status_code}")

        res_data = resp.json()
        msg_choice = res_data.get("message", {}) if "message" in res_data else res_data.get("choices", [{}])[0].get("message", {})
        tool_calls = msg_choice.get("tool_calls", [])

        if tool_calls:
            messages.append(msg_choice)
            for tc in tool_calls:
                t_name = tc["function"]["name"]
                raw_args = tc["function"].get("arguments", {})
                if isinstance(raw_args, dict):
                    t_args = raw_args
                else:
                    try:
                        t_args = json.loads(raw_args)
                    except Exception:
                        t_args = {}

                tool_res = await _execute_tool(db, company_id, t_name, t_args)
                if t_name == "query_customers_by_criteria" and isinstance(tool_res, dict) and isinstance(tool_res.get("customers"), list):
                    customers_list = tool_res["customers"]
                outcome = _build_action_outcome(t_name, t_args, tool_res)
                if outcome:
                    action_outcome = outcome

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id", f"call_{t_name}"),
                    "name": t_name,
                    "content": json.dumps(tool_res, ensure_ascii=False),
                })

            payload_2 = {
                "model": model_name,
                "messages": messages,
                "stream": False,
                "options": {"temperature": 0.15},
            }
            resp_2 = await client.post(ollama_url, json=payload_2)
            if resp_2.status_code == 200:
                r2 = resp_2.json()
                raw_reply = (
                    r2.get("message", {}).get("content", "")
                    if "message" in r2
                    else r2.get("choices", [{}])[0].get("message", {}).get("content", "")
                )
                return _strip_think_tags(raw_reply), action_outcome, customers_list
            return "Consultas ejecutadas sobre la base de datos.", action_outcome, customers_list

        return _strip_think_tags(msg_choice.get("content", "")), None, None


async def _run_sql_analytical_fallback(db: AsyncSession, company_id: str, message: str) -> str:
    """Fallback determinístico por intención usando únicamente consultas reales de PostgreSQL."""
    msg_l = message.lower()

    if any(k in msg_l for k in ("vip", "riesgo", "churn", "abandono", "rescat", "inactiv")):
        custs = await service.get_top_customers_with_favorite_products(db, company_id, limit=5, solo_inactivos=True)
        if not custs:
            return "No se registran clientes VIP en riesgo de abandono (20+ días sin compra) en este momento."
        lines = "\n".join(
            f"- **{c.nombre}** (CI {c.documento}, {c.dias_inactivo}d inactivo, gasto ₲ {c.total_gastado_gs:,.0f}): "
            f"favorito **{c.productos_favoritos[0].producto_nombre if c.productos_favoritos else 'Sin detalle'}**"
            for c in custs
        )
        return f"🎯 **Clientes VIP en Riesgo de Abandono (Consulta Directa BD):**\n\n{lines}"

    if any(k in msg_l for k in ("sobrestock", "sobre-stock", "combo", "liquid", "stock")):
        opps_data = await _execute_tool(db, company_id, "get_cfo_overstock_opportunities", {})
        opps = opps_data.get("oportunidades", [])
        if not opps:
            return "El CFO no reporta productos de venta al público en sobre-stock crítico en este momento."
        lines = "\n".join(
            f"- **{o['producto']}**: {o['stock_actual']:,.0f} un. | Capital inmovilizado: **₲ {o['monto_inmovilizado_gs']:,.0f}** | Descuento sugerido: {o['descuento_sugerido_pct']}%"
            for o in opps
        )
        return f"📦 **Oportunidades Reales de Sobre-Stock (CFO):**\n\n{lines}"

    if any(k in msg_l for k in ("promo", "pulso", "caja", "descuento")):
        promos = await service.get_promotions_with_ai_pulse(db, company_id)
        if not promos:
            return "No hay promociones registradas en la base de datos."
        lines = "\n".join(
            f"- **{p.nombre}** ({p.pulso_label}): {p.total_usos} tickets | ₲ {p.monto_facturado_gs:,.0f}"
            for p in promos[:6]
        )
        return f"🏷️ **Pulso Real de Promociones en Cajas POS:**\n\n{lines}"

    if any(k in msg_l for k in ("regla", "memoria", "política", "politica")):
        rules = await service.get_learned_rules(db, company_id)
        if not rules:
            return "No hay reglas de marketing guardadas todavía en `company_business_rules`."
        lines = "\n".join(f"- [{r.categoria}] {r.regla}" for r in rules)
        return f"📚 **Reglas Aprendidas en Memoria Permanente:**\n\n{lines}"

    dash = await service.get_marketing_dashboard(db, company_id)
    sync = dash.sync_tripartito
    return (
        f"🎯 **Sala de Situación CMO (Consulta Directa contra Base de Datos):**\n\n"
        f"- **Base de Clientes Fidelizados:** **{dash.total_clientes_fidelizados:,d} clientes reales**.\n"
        f"- **Alineación con el CFO:** Margen actual **{sync.cfo_margen_actual_pct}%** (Piso exigido: {sync.cfo_margen_piso_pct}%). "
        f"Capital en sobre-stock: **₲ {sync.cfo_sobrestock_valor_gs:,.0f}**.\n"
        f"- **Promociones Activas en Cajas POS:** {sync.cmo_promociones_activas} activas.\n\n"
        f"*{dash.resumen_ejecutivo}*"
    )


async def chat_with_marketing_agent(
    db: AsyncSession,
    company_id: str,
    message: str,
    conversation_history: Optional[List[Dict[str, Any]]] = None,
    attachment_name: Optional[str] = None,
    attachment_type: Optional[str] = None,
    attachment_data: Optional[str] = None,
) -> ChatMessageResponse:
    """Ejecuta el ciclo ReAct con Gemini Flash (primario), Ollama local (secundario) y fallback SQL determinístico."""
    rules = await service.get_learned_rules(db, company_id)
    reglas_texto = "\n".join([f"- {r.regla}" for r in rules]) if rules else "Sin reglas previas registradas."

    system_prompt = f"""Sos el Gerente de Marketing IA (CMO Virtual) de Extra Supermercado en Pedro Juan Caballero, Paraguay.
Operás exclusivamente con datos 100% reales consultados mediante tus herramientas en PostgreSQL.

MEMORIA CORPORATIVA Y REGLAS APRENDIDAS:
{reglas_texto}

REGLAS ESTRICTAS DE RIGOR Y CERO ALUCINACIONES:
1. NUNCA inventes clientes, cédulas, teléfonos, productos, UUIDs, precios, márgenes ni porcentajes. Consultá SIEMPRE las herramientas antes de afirmar cualquier dato.
2. Si el usuario pide una lista de clientes bajo cualquier criterio (ej: "clientes que compraron costilla", "clientes que solo vienen los viernes", "clientes con ticket > 300.000"), usá SIEMPRE 'query_customers_by_criteria' para devolver la lista real (con sus UUIDs para que pueda abrir Cliente 360 o activarles promos).
3. Analizá proactivamente los hábitos, ticket promedio y márgenes ('search_products_for_promo' / 'get_cfo_overstock_opportunities') para proponer promociones concretas y rentables, y si te piden activarla para uno o varios clientes usá 'create_customer_1to1_offer' (o 'create_pos_promotion' para todo el salón).
4. Si una herramienta devuelve lista vacía o 0 resultados, informalo con honestidad; jamás completes con ejemplos ficticios.
5. Antes de llamar a 'create_pos_promotion' o 'create_customer_1to1_offer', SIEMPRE obtené los UUIDs reales ('product_id' y 'customer_id').
6. No prometas acciones imposibles en el sistema. Tus acciones ejecutables reales son: armar listas filtradas ('query_customers_by_criteria'), crear promos 1-a-1 en caja ('create_customer_1to1_offer'), crear promociones globales en POS ('create_pos_promotion'), publicar banners en verificadores ('publish_kiosk_banner'), crear etiquetas ('create_custom_audience_tag'), re-perfilar ('reprofile_customer_base') y guardar reglas ('record_marketing_rule').
7. Expresá los montos en Guaraníes con formato paraguayo entero (ej: ₲ 1.500.000) y sé **100% decisivo, directo y basado en números**.
8. Formato obligatorio ante consultas de clientes o productos (ej. "qué clientes compran Pronto Dog"):
   - Línea 1: **Cifra dura** (cantidad exacta de clientes, volumen total en ₲, ticket promedio y cuántos llevan >15 días inactivos).
   - Línea 2: **Decisión recomendada concreta** (ej. *"Decisión recomendada: activá 10% OFF en [Producto] para los N clientes inactivos; preserva margen >15%"*).
   - Cero rodeos, cero adjetivos vagos y cero párrafos largos de relleno."""

    action_outcome: Optional[ActionOutcome] = None
    customers_list: Optional[List[Dict[str, Any]]] = None
    final_reply = ""
    suggested_prompts = [
        "Clientes que solo vienen los viernes",
        "Clientes que compraron costilla este mes",
        "Analizar oportunidades de sobre-stock del CFO",
        "¿Cuáles son los VIPs en riesgo de abandono?"
    ]

    # 1. Intentar con Gemini Function Calling (rápido y preciso)
    if getattr(settings, "gemini_api_key", ""):
        try:
            final_reply, action_outcome, customers_list = await _run_gemini_react(
                db,
                company_id,
                system_prompt,
                conversation_history,
                message,
                attachment_name=attachment_name,
                attachment_type=attachment_type,
                attachment_data=attachment_data,
            )
        except Exception as e:
            logger.warning(f"Gemini error en CMO ({type(e).__name__}: {e}). Probando fallback...")

    # 2. Si Gemini no respondió, intentar con Ollama local
    if not final_reply:
        try:
            final_reply, action_outcome, customers_list = await _run_ollama_react(
                db, company_id, system_prompt, conversation_history, message
            )
        except Exception as e:
            logger.warning(f"Ollama error en CMO ({type(e).__name__}: {e}). Ejecutando fallback SQL...")

    # 3. Fallback analítico determinístico sobre PostgreSQL
    if not final_reply:
        final_reply = await _run_sql_analytical_fallback(db, company_id, message)

    return ChatMessageResponse(
        reply=final_reply,
        action_outcome=action_outcome,
        customers_list=customers_list,
        suggested_prompts=suggested_prompts
    )
