from fastapi import APIRouter, Depends, HTTPException, Query, Body
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional

from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.features.deps import require_feature
from api.src.customer360 import service
from api.src.customer360.schemas import (
    Customer360DashboardResponse,
)

router = APIRouter(
    prefix="/api/v1/customer360",
    tags=["customer360"],
    dependencies=[Depends(require_feature("customer360")), Depends(require_auth)],
)


@router.get("/dashboard")
async def get_dashboard(
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_dashboard(db, user["company_id"])


@router.get("/profile/{customer_id}")
async def get_customer_profile(
    customer_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    try:
        return await service.get_customer_profile_360(db, user["company_id"], customer_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al calcular perfil 360: {str(e)}")


@router.post("/basket/compute/{customer_id}")
async def compute_basket(
    customer_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.compute_basket_analysis(db, user["company_id"], customer_id)


@router.get("/basket/{customer_id}")
async def get_basket(
    customer_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    result = await service.get_basket_analysis(db, user["company_id"], customer_id)
    if not result:
        raise HTTPException(status_code=404, detail="Basket analysis not found — run compute first")
    return result


@router.post("/penetration/compute/{customer_id}")
async def compute_penetration(
    customer_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.compute_penetration(db, user["company_id"], customer_id)


@router.get("/penetration/{customer_id}")
async def get_penetration(
    customer_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.get_penetration(db, user["company_id"], customer_id)


@router.post("/churn/predict/{customer_id}")
async def predict_churn(
    customer_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.predict_churn(db, user["company_id"], customer_id)


@router.get("/churn/{customer_id}")
async def get_churn(
    customer_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    result = await service.get_churn_prediction(db, user["company_id"], customer_id)
    if not result:
        raise HTTPException(status_code=404, detail="Churn prediction not found — run predict first")
    return result


@router.get("/churn/high-risk")
async def list_high_risk(
    min_score: float = Query(50),
    limit: int = Query(50),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.list_high_risk_churn(db, user["company_id"], min_score, limit)


@router.post("/lifecycle/compute/{customer_id}")
async def compute_lifecycle(
    customer_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.compute_lifecycle(db, user["company_id"], customer_id)


@router.get("/lifecycle/{customer_id}")
async def get_lifecycle(
    customer_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    result = await service.get_lifecycle(db, user["company_id"], customer_id)
    if not result:
        raise HTTPException(status_code=404, detail="Lifecycle not found — run compute first")
    return result


@router.get("/recovery")
async def list_recovery(
    status: Optional[str] = Query(None),
    limit: int = Query(50),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return await service.list_recovery_campaigns(db, user["company_id"], status, limit)


@router.post("/recovery/{campaign_id}/notify")
async def notify_recovery(
    campaign_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    try:
        return await service.notify_recovery(db, user["company_id"], campaign_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/recovery/{campaign_id}/redeem")
async def redeem_recovery(
    campaign_id: str,
    data: dict = Body(...),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    try:
        return await service.redeem_recovery(
            db, user["company_id"], campaign_id,
            data.get("sale_id", ""), data.get("amount", 0),
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/bulk-compute")
async def bulk_compute(
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    from api.src.customers.models import Partner
    from sqlalchemy import select

    r = await db.execute(select(Partner).where(Partner.company_id == user["company_id"]))
    customers = r.scalars().all()

    results = {"basket": 0, "penetration": 0, "churn": 0, "lifecycle": 0}
    for c in customers:
        cid = str(c.id)
        try:
            await service.compute_basket_analysis(db, user["company_id"], cid)
            results["basket"] += 1
        except: pass
        try:
            await service.compute_penetration(db, user["company_id"], cid)
            results["penetration"] += 1
        except: pass
        try:
            await service.predict_churn(db, user["company_id"], cid)
            results["churn"] += 1
        except: pass
        try:
            await service.compute_lifecycle(db, user["company_id"], cid)
            results["lifecycle"] += 1
        except: pass

    await db.flush()
    return results


# ── ARQUETIPOS DINÁMICOS Y PERFILADO IA (GEMINI + QWEN3 FALLBACK) ──

BASE_ARCHETYPES = [
    "Comprador Familiar Gourmet",
    "Abastecedor Mayorista de Frontera",
    "Cazador de Ofertas Frescos",
    "Comprador Express de Al Paso",
    "Consumidor Habitual de Frontera",
    "Cliente VIP Alto Consumo",
    "Cliente en Riesgo de Fuga",
    "Comprador Bimonetario Reales",
]


async def _get_all_archetypes(db: AsyncSession, tenant_id) -> list[str]:
    from sqlalchemy import text
    from api.src.tenants.models import Tenant
    import uuid as _uuid

    tid = _uuid.UUID(str(tenant_id)) if not isinstance(tenant_id, _uuid.UUID) else tenant_id
    t_res = await db.execute(select(Tenant).where(Tenant.id == tid))
    tenant = t_res.scalar_one_or_none()
    custom = []
    if tenant and isinstance(tenant.config, dict):
        custom = [str(a).strip() for a in (tenant.config.get("customer360_archetypes") or []) if str(a).strip()]

    db_res = await db.execute(
        text("SELECT DISTINCT arquetipo FROM customers WHERE arquetipo IS NOT NULL AND TRIM(arquetipo) != ''")
    )
    in_db = [str(r[0]).strip() for r in db_res.fetchall() if r[0]]

    seen = set()
    ordered = []
    for item in BASE_ARCHETYPES + custom + in_db:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            ordered.append(item)
    return ordered


@router.get("/archetypes")
async def list_archetypes(
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Lista los arquetipos disponibles (base + personalizados + usados en BD)."""
    archetypes = await _get_all_archetypes(db, user["tenant_id"])
    return {"archetypes": archetypes}


@router.post("/archetypes")
async def create_archetype(
    data: dict = Body(...),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Crea un nuevo arquetipo personalizado en la configuración del tenant."""
    from api.src.tenants.models import Tenant
    from sqlalchemy.orm.attributes import flag_modified
    import uuid as _uuid

    nombre = str(data.get("nombre") or "").strip()
    if len(nombre) < 3:
        raise HTTPException(status_code=400, detail="El nombre del arquetipo debe tener al menos 3 caracteres")

    tid = _uuid.UUID(str(user["tenant_id"]))
    t_res = await db.execute(select(Tenant).where(Tenant.id == tid))
    tenant = t_res.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant no encontrado")

    cfg = dict(tenant.config or {})
    custom = [str(a).strip() for a in (cfg.get("customer360_archetypes") or []) if str(a).strip()]
    if nombre.lower() not in {a.lower() for a in BASE_ARCHETYPES + custom}:
        custom.append(nombre)
        cfg["customer360_archetypes"] = custom
        tenant.config = cfg
        flag_modified(tenant, "config")
        await db.commit()

    return {"nombre": nombre, "archetypes": await _get_all_archetypes(db, tid)}


@router.post("/profile/{customer_id}/reanalyze")
async def reanalyze_customer_with_qwen(
    customer_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Re-analiza al cliente con Gemini / Qwen3 y actualiza su arquetipo y expediente."""
    from api.src.customer360.qwen_service import profile_customer_with_qwen
    try:
        archetypes = await _get_all_archetypes(db, user["tenant_id"])
        profile_res = await profile_customer_with_qwen(db, customer_id, available_archetypes=archetypes)
        return profile_res
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error durante el re-análisis con IA: {str(e)}")


@router.post("/reanalyze-batch")
async def reanalyze_customers_batch(
    data: dict = Body(default={}),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Re-analiza en lote clientes sin arquetipo definido (priorizando los que tienen compras)."""
    from sqlalchemy import text
    from api.src.customer360.qwen_service import profile_customer_with_qwen

    limit = max(1, min(50, int(data.get("limit") or 20)))
    only_undefined = bool(data.get("only_undefined", True))
    archetypes = await _get_all_archetypes(db, user["tenant_id"])

    where_arch = "AND (c.arquetipo IS NULL OR TRIM(c.arquetipo) = '')" if only_undefined else ""
    rows = (await db.execute(text(f"""
        SELECT c.id
        FROM customers c
        LEFT JOIN (
            SELECT customer_id, MAX(COALESCE(fecha, created_at)) AS last_sale, COUNT(*) AS cnt
            FROM sales
            WHERE estado IN ('confirmado', 'completado', 'completada') AND customer_id IS NOT NULL
            GROUP BY customer_id
        ) s ON s.customer_id = c.id
        WHERE c.company_id = :cid {where_arch}
        ORDER BY s.last_sale DESC NULLS LAST, s.cnt DESC NULLS LAST, c.created_at DESC
        LIMIT :lim
    """), {"cid": str(user["company_id"]), "lim": limit})).fetchall()

    processed = 0
    errors = 0
    for r in rows:
        try:
            await profile_customer_with_qwen(db, str(r[0]), available_archetypes=archetypes)
            processed += 1
        except Exception:
            errors += 1

    return {"processed": processed, "errors": errors, "requested": len(rows)}


@router.patch("/customers/{customer_id}/tags")
async def update_customer_tags(
    customer_id: str,
    data: dict = Body(...),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Actualiza interactivamente los tags de comportamiento del cliente."""
    from api.src.customers.models import Customer
    import uuid

    cid = uuid.UUID(customer_id) if isinstance(customer_id, str) else customer_id
    res = await db.execute(select(Customer).where(Customer.id == cid))
    customer = res.scalar_one_or_none()
    if not customer:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    new_tags = data.get("tags", [])
    if not isinstance(new_tags, list):
        raise HTTPException(status_code=400, detail="'tags' debe ser una lista de strings")

    customer.tags = [str(t).strip() for t in new_tags if str(t).strip()]
    await db.commit()
    await db.refresh(customer)
    return {"customer_id": str(customer.id), "tags": customer.tags}


@router.patch("/customers/{customer_id}/archetype")
async def update_customer_archetype(
    customer_id: str,
    data: dict = Body(...),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Modifica el arquetipo asignado al cliente."""
    from api.src.customers.models import Customer
    import uuid

    cid = uuid.UUID(customer_id) if isinstance(customer_id, str) else customer_id
    res = await db.execute(select(Customer).where(Customer.id == cid))
    customer = res.scalar_one_or_none()
    if not customer:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    new_arch = str(data.get("arquetipo", "")).strip()
    customer.arquetipo = new_arch
    await db.commit()
    await db.refresh(customer)
    return {"customer_id": str(customer.id), "arquetipo": customer.arquetipo}


# ── OFERTAS 1-A-1 CON BLINDAJE DE COSTO "TE EXTRAÑAMOS" ──

@router.post("/offers/create")
async def create_offer(
    data: dict = Body(...),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Crea una oferta dirigida y personalizada para el cliente con validación estricta de costo."""
    customer_id = data.get("customer_id")
    product_id = data.get("product_id")
    titulo = data.get("titulo", "Oferta Especial Personalizada")
    descripcion = data.get("descripcion", "")
    tipo = data.get("tipo", "precio_fijo")
    valor = float(data.get("valor", 0))
    dias_validez = int(data.get("dias_validez", 7))

    if not customer_id or not product_id or valor <= 0:
        raise HTTPException(status_code=400, detail="Faltan parámetros requeridos (customer_id, product_id, valor)")

    try:
        offer = await service.create_personalized_offer(
            db=db,
            company_id=str(user["company_id"]),
            customer_id=customer_id,
            product_id=product_id,
            titulo=titulo,
            descripcion=descripcion,
            tipo=tipo,
            valor=valor,
            dias_validez=dias_validez,
        )
        return offer
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error creando oferta personalizada: {str(e)}")


@router.get("/products/{product_id}/promo-check")
async def check_product_promo_endpoint(
    product_id: str,
    proposed_price: Optional[float] = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Verifica si un producto ya tiene promoción vigente y sugiere un precio seguro con margen."""
    try:
        return await service.check_product_promo_and_margin(
            db, user["company_id"], product_id, proposed_price=proposed_price
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/offers/audit")
async def get_offers_audit_endpoint(
    estado: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(150, ge=1, le=300),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Lista de auditoría de ofertas 1-a-1 (creadas, vigentes, canjeadas con ticket y vencidas)."""
    return await service.get_offers_audit(
        db, user["company_id"], estado=estado, search=search, limit=limit
    )


@router.get("/customers/{customer_id}/offers")
async def list_customer_offers(
    customer_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Lista las ofertas personalizadas generadas para un cliente."""
    try:
        return await service.get_customer_offers(db, str(user["company_id"]), customer_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al obtener ofertas: {str(e)}")


@router.post("/verify-whatsapp")
async def verify_whatsapp_numbers_batch(
    limit: int = Query(100, ge=10, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Verifica contra Evolution API qué clientes tienen WhatsApp activo y descarta los inactivos (whatsapp_valido=false)."""
    from sqlalchemy import text
    from api.src.whatsapp.evolution_client import evolution_client, normalize_phone_e164

    cid = str(user["company_id"])
    # 1. Descartar de inmediato clientes sin teléfono cargado
    await db.execute(
        text("UPDATE customers SET whatsapp_valido = false WHERE company_id = :cid AND (telefono IS NULL OR LENGTH(TRIM(telefono)) < 6)"),
        {"cid": cid},
    )
    await db.commit()

    # 2. Verificar lote con teléfono en Evolution API
    rows = (
        await db.execute(
            text("""
                SELECT id, telefono
                FROM customers
                WHERE company_id = :cid AND activo = true AND telefono IS NOT NULL AND LENGTH(TRIM(telefono)) >= 6
                ORDER BY updated_at DESC NULLS LAST, id
                LIMIT :lim OFFSET :off
            """),
            {"cid": cid, "lim": limit, "off": offset},
        )
    ).fetchall()

    phone_to_ids: dict[str, list] = {}
    for r in rows:
        norm = normalize_phone_e164(str(r[1]))
        if not norm:
            await db.execute(text("UPDATE customers SET whatsapp_valido = false WHERE id = :id"), {"id": r[0]})
            continue
        phone_to_ids.setdefault(norm, []).append(r[0])

    activos = 0
    inactivos = 0
    nums_list = list(phone_to_ids.keys())
    for i in range(0, len(nums_list), 50):
        chunk = nums_list[i:i + 50]
        res_map = await evolution_client.check_whatsapp_numbers(chunk)
        for num in chunk:
            if num not in res_map:
                continue
            exists = bool(res_map[num])
            for cust_id in phone_to_ids[num]:
                await db.execute(
                    text("UPDATE customers SET whatsapp_valido = :v WHERE id = :id"),
                    {"v": exists, "id": cust_id},
                )
                if exists:
                    activos += 1
                else:
                    inactivos += 1
    await db.commit()

    return {
        "verificados": activos + inactivos,
        "activos": activos,
        "inactivos_descartados": inactivos,
        "lote_consultado": len(rows),
    }

