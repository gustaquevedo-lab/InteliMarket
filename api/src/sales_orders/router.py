import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.sales_orders.schemas import CotizacionPedido, LineasPendientes, SalesOrderCreate, SalesOrderUpdate, SalesOrderResponse, SalesOrderWithItems
from api.src.sales_orders import permisos, service

router = APIRouter(prefix="/api/v1", tags=["sales-orders"], dependencies=[Depends(require_auth)])


async def _plazo_libre(db: AsyncSession, user: dict, body) -> bool:
    return body.plazo_dias is not None and await permisos.tiene_permiso(db, user, "orders:manage")


@router.post("/sales-orders", response_model=SalesOrderResponse, status_code=status.HTTP_201_CREATED)
async def create_order(body: SalesOrderCreate, db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    if not body.user_id:
        body.user_id = uuid.UUID(str(user["id"]))
    if await permisos.regla_empresa(db, body.company_id, permisos.CONTROL_ESTRICTO):
        # El cliente no puede saltarse el control de crédito ni crear el pedido ya aprobado.
        if body.estado not in (None, "borrador", "pendiente_aprobacion"):
            raise HTTPException(status_code=400, detail="Un pedido nuevo solo puede quedar en borrador o pendiente")
        body.evaluar_credito = True
    try:
        return await service.create_order(db, body, plazo_libre=await _plazo_libre(db, user, body))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/sales-orders/cotizar")
async def cotizar_pedido(body: CotizacionPedido, db: AsyncSession = Depends(get_db)):
    try:
        return await service.cotizar(db, body.company_id, body.customer_id, body.warehouse_id, body.items)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/sales-orders/{order_id}", response_model=SalesOrderWithItems)
async def get_order(order_id: str, db: AsyncSession = Depends(get_db)):
    result = await service.get_order_with_items(db, order_id)
    if not result:
        raise HTTPException(status_code=404, detail="Pedido no encontrado")
    return result


@router.get("/companies/{company_id}/sales-orders", response_model=list[SalesOrderResponse])
async def list_orders(
    company_id: str,
    customer_id: str | None = Query(None),
    estado: str | None = Query(None),
    limit: int = Query(50, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_orders(db, company_id, customer_id, estado, limit=limit, offset=offset)


@router.put("/sales-orders/{order_id}", response_model=SalesOrderResponse)
async def update_order(
    order_id: str, body: SalesOrderUpdate, db: AsyncSession = Depends(get_db), user=Depends(require_auth)
):
    order = await service.get_order(db, order_id)
    if order and await permisos.regla_empresa(db, order.company_id, permisos.CONTROL_ESTRICTO):
        # Editar lo ajeno, o un pedido ya retenido, requiere permiso.
        retenido = order.estado == "pendiente_aprobacion" and (
            order.retencion_motivo or await permisos.solicitud_de_credito(db, order.id)
        )
        if retenido or str(order.user_id) != str(user["id"]):
            await permisos.exigir(db, user, order.company_id, "orders:manage")
    try:
        result = await service.update_order(db, order_id, body, plazo_libre=await _plazo_libre(db, user, body))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo actualizar el pedido")
    return result


@router.post("/sales-orders/{order_id}/status")
async def change_order_status(
    order_id: str,
    estado: str = Query(...),
    motivo: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    order = await service.get_order(db, order_id)
    if not order or estado not in service.ORDER_FLOWS.get(order.estado, []):
        raise HTTPException(status_code=400, detail="Transición de estado no válida")
    if await permisos.regla_empresa(db, order.company_id, permisos.CONTROL_ESTRICTO):
        if estado == "aprobado" or (estado == "rechazado" and order.retencion_motivo):
            if await permisos.resolver_retenido(db, user, order, estado, motivo):
                await db.refresh(order)
                return order
        else:
            await permisos.exigir(db, user, order.company_id, "orders:manage")
            if estado == "cancelado" and (patente := await service.carga_del_pedido(db, order.id)):
                raise HTTPException(status_code=400, detail=f"El pedido está en la carga del camión {patente}: sacalo de ahí primero")
    try:
        result = await service.change_order_status(db, order_id, estado, motivo, aprobado_por=str(user["id"]))
    except ValueError as e:  # ya no hay mercadería para apartar
        raise HTTPException(status_code=400, detail=str(e))
    if not result:
        raise HTTPException(status_code=400, detail="Transición de estado no válida")
    return result


@router.post("/sales-orders/{order_id}/approve", response_model=SalesOrderResponse)
async def approve_order(
    order_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    order = await service.get_order(db, order_id)
    if (
        order
        and order.estado == "pendiente_aprobacion"
        and await permisos.regla_empresa(db, order.company_id, permisos.CONTROL_ESTRICTO)
        and await permisos.resolver_retenido(db, user, order, "aprobado")
    ):
        await db.refresh(order)
        return order
    result = await service.approve_order(db, order_id, str(user["id"]))
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo aprobar el pedido")
    return result


@router.get("/companies/{company_id}/sales-orders/kpi")
async def orders_kpi(company_id: str, db: AsyncSession = Depends(get_db)):
    return await service.get_orders_kpi(db, company_id)


@router.get("/companies/{company_id}/sales-orders/faltantes")
async def faltantes(company_id: str, warehouse_id: str | None = Query(None), todo: bool = Query(False),
                    db: AsyncSession = Depends(get_db), _=Depends(require_auth)):
    """Regla 02-18: mercadería pedida que no alcanza, por producto y depósito, con los pedidos afectados."""
    return await service.list_faltantes(db, company_id, warehouse_id, todo)


@router.get("/companies/{company_id}/sales-orders/pendientes")
async def pendientes(company_id: str, db: AsyncSession = Depends(get_db)):
    """Regla 01-09: lo que quedó esperando mercadería en los últimos 30 días."""
    return await service.list_pendientes(db, company_id)


@router.post("/companies/{company_id}/sales-orders/pendientes/reincorporar", response_model=SalesOrderResponse)
async def reincorporar_pendientes(company_id: uuid.UUID, body: LineasPendientes, db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    await permisos.exigir(db, user, company_id, "orders:manage")
    try:
        return await service.reincorporar_pendientes(db, company_id, body.ids, uuid.UUID(str(user["id"])))
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/companies/{company_id}/sales-orders/pendientes/quitar")
async def quitar_pendientes(company_id: uuid.UUID, body: LineasPendientes, db: AsyncSession = Depends(get_db), user=Depends(require_auth)):
    await permisos.exigir(db, user, company_id, "orders:manage")
    try:
        return {"quitadas": await service.quitar_pendientes(db, company_id, body.ids, uuid.UUID(str(user["id"])))}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
