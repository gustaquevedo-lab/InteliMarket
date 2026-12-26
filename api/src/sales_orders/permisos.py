"""Controles de ventas activables por empresa (companies.config).

Sin la clave en la empresa no se exige nada: el vertical Supermercado queda igual.
"""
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
