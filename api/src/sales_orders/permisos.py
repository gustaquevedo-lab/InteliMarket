"""Controles de ventas activables por empresa (companies.config).

Sin la clave en la empresa no se exige nada: el vertical Supermercado queda igual.
"""
import re
import uuid

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.rbac.service import get_effective_permissions

CONTROL_ESTRICTO = "ventas_control_estricto"
RUC_REPETIDO = "ruc_repetido_permitido"


async def regla_empresa(db: AsyncSession, company_id, clave: str) -> bool:
    res = await db.execute(
        text("SELECT config ->> CAST(:clave AS text) FROM companies WHERE id = :cid"),
        {"clave": clave, "cid": str(company_id)},
    )
    return res.scalar() == "true"


async def tiene_permiso(db: AsyncSession, user: dict, permiso: str) -> bool:
    if user.get("is_superadmin"):
        return True
    permisos = await get_effective_permissions(db, uuid.UUID(str(user["id"])), uuid.UUID(str(user["tenant_id"])))
    return permiso in permisos


async def exigir(db: AsyncSession, user: dict, company_id, permiso: str) -> None:
    """Igual que rbac.require_permission, pero solo en empresas con control estricto."""
    if await regla_empresa(db, company_id, CONTROL_ESTRICTO) and not await tiene_permiso(db, user, permiso):
        raise HTTPException(status_code=403, detail="No tienes permiso para esta acción")


# Que permiso pide cada modulo para escribir (11-10): alcanza con uno. Gana la primera fila que coincide; None = sin control
# aca (lo resuelve la ruta). Lo que no figura sigue como estaba. Solo rige en empresas con control estricto.
COMPRAS = ("purchases:create", "purchases:approve", "purchases:receive")
FINANZAS = ("accounting:write", "ruta_caja:deposit")
ESCRITURA = [(re.compile(r"^(?:/api)?/v1/(?:companies/[^/]+/)?" + patron), permisos) for patron, permisos in [
    (r"(promotions/calculate|client-app/|supplier-portal/(?!admin/)|commissions/simulate)", None),
    (r"(warehouses|intelifact/config|caja/config|delivery-integrations/config|demand-forecast/config|intelligent-routing/|sueldok/"
     r"|supplier-portal/admin/|purchase-inbox-config|distribuidora/cargos-columbia/config)", ("companies:write",)),
    (r"(currencies|exchange-rates)(/|$)", ("companies:write", "accounting:write")),
    (r"purchases/smart-replenishment-preview", (*COMPRAS, "reports:view")),   # va por POST pero solo calcula: lo usa el tablero
    (r"(suppliers|purchase-orders|purchases|purchase-inbox)(/|$)", COMPRAS),
    (r"imports/customers", ("customers:write",)),
    (r"imports/", ("products:write",)),
    (r"(promotions|smart-pricing)(/|$)", ("price_lists:write",)),
    (r"customer360/", ("customers:write", "customers:update")),
    (r"integrated-finance/accounting/", ("accounting:write",)),
    (r"(expenses|financial|petty-cash-funds|accounts-receivable/corporate-\w+)(/|$)", FINANZAS),
    (r"accounts-receivable/payments(/|$)", ("ruta_caja:operate", *FINANZAS)),
    (r"checks(/|$)", ("ruta_caja:operate", "credit:approve", *FINANZAS)),
    (r"commissions/", ("accounting:write",)),
    (r"intelifact/(ventas|notas)/", ("sales:write", "viajes:operate", "accounting:write")),
    (r"inventory/adjustments/[^/]+/(approve-|reject)", ("inventory:approve_gerencia", "inventory:approve_administracion", "inventory:adjust")),   # quien firma no necesita poder ajustar
    (r"(supermer/)?inventory/", ("inventory:adjust", "inventory:cycle_count", "inventory:transfer")),
    (r"distribuidora/viajes/facturas/impresion", ("viajes:operate", "ruta_caja:operate", "sales:write")),
    (r"(distribuidora/routes|distribuidora/viajes/vehicles|logistics/routes|intelientregas/(vehicles|zones|fleet)|intelientregas/routes(?!/[^/]+/(start|complete)))(/|$)",
     ("viajes:operate",)),
    # 11-12: lo que en el legacy pedia una clave propia y aca alcanzaba con haber entrado
    (r"(security/|migration/|verticals/company|email/|inteliaudit/|sifen/timbrados|distribuidora/cargos-columbia/reglas"
     r"|whatsapp/(config|connect|disconnect|toggle-auto-reply|chatbot-config|flow))", ("companies:write",)),
    (r"(payment-methods|payments|financings|fixed-assets|intelicont|pyg-diario|integrated-finance/(withholding|account-plan|collection|reconciliation))(/|$)", FINANZAS),
    (r"(vault|caja/(treasury-remittances|shortages))(/|$)", ("ruta_caja:authorize", *FINANZAS)),
    (r"cheques(/|$)", ("ruta_caja:operate", "credit:approve", *FINANZAS)),
    (r"(cash-(sessions|registers|handoffs|drop-requests)|delivery-notes|distribuidora/delivery-notes)(/|$)", ("sales:write", "viajes:operate", "ruta_caja:operate", *FINANZAS)),
    (r"((discounts|kits|variants)(/|$)|sales-agent/(apply-price|recommendations))", ("price_lists:write", "products:write")),
    (r"commission-rules(/|$)", ("accounting:write",)),
    (r"(commercial-agreements|rebates|supplier-(contracts|negotiations|nc-requests)|purchase-\w+|distribuidora/(supplier-agreements|containers|po-approval-config))(/|$)", COMPRAS),
    (r"supplier-kpis/", ("purchases:approve", "price_lists:write")),   # metas del proveedor: compras y gerencia comercial
    (r"distribuidora/(customer-agreements|sellers)(/|$)", ("customers:write",)),
    (r"credit-accounts/(mora|dunning)/", ("credit:approve", "accounting:write")),
    (r"sales(/|$)", ("sales:write", "orders:manage")),
    (r"quotes(/|$)", ("sales:write", "orders:manage", "orders:create")),
    (r"returns(/|$)", ("sales:write", "sales:cancel", "orders:manage", "ruta_caja:operate", "viajes:operate")),
]]


# Que permiso pide cada modulo para mirar. Todo rol de oficina tiene reports:view; el deposito entra por compras y caja por la suya.
# La lista de proveedores queda libre: productos, precios y actividades filtran por ella.
INFORMES = ("reports:view", "accounting:write")
CAJA = ("ruta_caja:operate", "ruta_caja:authorize", "ruta_caja:deposit")
LECTURA = [(re.compile(r"^(?:/api)?(?:/v1)?/(?:companies/[^/]+/)?" + patron), permisos) for patron, permisos in [
    (r"(rbac/me/|fiscal/timbrados/[^/]+$)", None),   # el timbrado va impreso en cada factura: lo lee el encabezado de toda pantalla
    (r"(rbac/(roles|users)|inteliaudit/|supplier-portal/admin/|historial-cambios)", ("users:manage",)),
    (r"sueldok/", ("sueldok:view", *INFORMES)),
    (r"(purchase-|purchases/|suppliers/[^/]+/|supplier-(contracts|nc-requests|negotiations)|financial/supplier-|agreements/by-supplier|products/[^/]+/supplier-comparison"
     r"|distribuidora/(po-approvals|supplier-agreements))", (*COMPRAS, *INFORMES)),
    (r"(checks|cheques|accounts-receivable|credit-accounts|credit-approval-requests|receivable-writeoff-requests)(/|$)", (*CAJA, "credit:approve", *INFORMES)),
    (r"(caja/|cash-(drop-requests|handoffs|register|sessions)|petty-cash-funds|vault/|distribuidora/treasury/)", (*CAJA, *INFORMES)),
    (r"(fiscal|intelifact)/", ("sales:write", "viajes:operate", "companies:write", *INFORMES)),
    (r"((marketing-agent|branches|retail|comerciales|productividad|shrinkage)/dashboard|reports/|gerencial/|finance-agent/|financial/|expenses(/|$)|integrated-finance/|pyg-diario/|commission|supplier-kpis/|benchmarking/"
     r"|risk-agent/|schedule/(cost-configs|dashboard)|intelientregas/(analytics|fleet/(dashboard|expenses))"
     r"|distribuidora/(margins|profitability|dashboard|credit-authorizations)/)", INFORMES),
]]


async def exigir_modulo(db: AsyncSession, user: dict, metodo: str, ruta: str) -> None:
    if metodo == "OPTIONS" or user.get("is_superadmin"):
        return
    permisos = next((p for patron, p in (LECTURA if metodo in ("GET", "HEAD") else ESCRITURA) if patron.match(ruta)), None)
    if not permisos or not await regla_empresa(db, user["company_id"], CONTROL_ESTRICTO):
        return
    propios = await get_effective_permissions(db, uuid.UUID(str(user["id"])), uuid.UUID(str(user["tenant_id"])))
    if not set(permisos) & set(propios):
        raise HTTPException(status_code=403, detail="No tienes permiso para esta acción")


async def solicitud_de_credito(db: AsyncSession, order_id):
    from api.src.credit_accounts.models import CreditApprovalRequest

    res = await db.execute(select(CreditApprovalRequest).where(CreditApprovalRequest.order_id == order_id))
    return res.scalar_one_or_none()


async def resolver_retenido(db: AsyncSession, user: dict, order, estado: str, motivo: str | None = None) -> bool:
    """Aprobar o rechazar un pedido exige el mismo nivel que la bandeja de crédito.

    Devuelve True si la bandeja ya dejó el pedido resuelto; False si hay que
    seguir con el cambio de estado normal (ya autorizado).
    """
    from api.src.credit_accounts import service as credito

    solicitud = await solicitud_de_credito(db, order.id)
    if solicitud is not None and solicitud.estado == "pendiente":
        if estado == "aprobado":
            res = await credito.approve_credit_request(db, str(solicitud.id), user["id"], user["tenant_id"])
        else:
            res = await credito.reject_credit_request(
                db, str(solicitud.id), user["id"], user["tenant_id"], motivo or "Rechazado"
            )
        if "error" in res:
            raise HTTPException(status_code=403 if "No autorizado" in res["error"] else 400, detail=res["error"])
        return True

    retenido = bool(order.retencion_motivo) or (solicitud is not None and solicitud.estado == "rechazado")
    if retenido:
        requerido = int((solicitud.nivel_requerido if solicitud is not None else 1) or 1)
        if await credito.resolve_user_approval_level(db, user["id"], user["tenant_id"]) < requerido:
            etiqueta = credito.LEVEL_LABELS.get(requerido, requerido)
            raise HTTPException(status_code=403, detail=f"No autorizado: pedido retenido, requiere nivel {etiqueta}")
        return False

    await exigir(db, user, order.company_id, "orders:manage")
    return False
