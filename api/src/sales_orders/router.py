from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.sales_orders.schemas import SalesOrderCreate, SalesOrderUpdate, SalesOrderResponse, SalesOrderWithItems
from api.src.sales_orders import service

router = APIRouter(prefix="/api/v1", tags=["sales-orders"], dependencies=[Depends(require_auth)])


@router.post("/sales-orders", response_model=SalesOrderResponse, status_code=status.HTTP_201_CREATED)
async def create_order(body: SalesOrderCreate, db: AsyncSession = Depends(get_db)):
    return await service.create_order(db, body)


@router.get("/sales-orders/{order_id}", response_model=SalesOrderWithItems)
async def get_order(order_id: str, db: AsyncSession = Depends(get_db)):
    result = await service.get_order_with_items(db, order_id)
    if not result:
        raise HTTPException(status_code=404, detail="Pedido no encontrado")
    return result


@router.get("/companies/{company_id}/sales-orders")
async def list_orders(
    company_id: str,
    customer_id: str | None = Query(None),
    estado: str | None = Query(None),
    canal: str | None = Query(None),
    include_items: bool = Query(False),
    limit: int = Query(50, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_orders(
        db,
        company_id,
        customer_id,
        estado,
        canal_origen=canal,
        include_items=include_items,
        limit=limit,
        offset=offset,
    )


@router.put("/sales-orders/{order_id}", response_model=SalesOrderResponse)
async def update_order(order_id: str, body: SalesOrderUpdate, db: AsyncSession = Depends(get_db)):
    result = await service.update_order(db, order_id, body)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo actualizar el pedido")
    return result


@router.post("/sales-orders/{order_id}/status")
async def change_order_status(
    order_id: str,
    estado: str = Query(...),
    motivo: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    result = await service.change_order_status(db, order_id, estado, motivo)
    if not result:
        raise HTTPException(status_code=400, detail="Transición de estado no válida")
    return result


@router.post("/sales-orders/{order_id}/approve", response_model=SalesOrderResponse)
async def approve_order(order_id: str, aprobado_por: str = Query(...), db: AsyncSession = Depends(get_db)):
    result = await service.approve_order(db, order_id, aprobado_por)
    if not result:
        raise HTTPException(status_code=400, detail="No se pudo aprobar el pedido")
    return result


@router.get("/companies/{company_id}/sales-orders/kpi")
async def orders_kpi(company_id: str, db: AsyncSession = Depends(get_db)):
    return await service.get_orders_kpi(db, company_id)


@router.post("/sales-orders/{order_id}/ask-billing")
async def ask_whatsapp_order_billing(
    order_id: str,
    db: AsyncSession = Depends(get_db),
):
    try:
        return await service.notify_ready_and_ask_billing(db, order_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/sales-orders/{order_id}/invoice-and-ready")
async def invoice_and_ready_whatsapp_order(
    order_id: str,
    body: dict | None = Body(None),
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    try:
        payload = body or {}
        return await service.invoice_and_notify_whatsapp_order(
            db,
            order_id,
            user_id=user.get("id"),
            punto_emision="001-020",
            billing_mode=payload.get("billing_mode"),
            billing_ruc=payload.get("billing_ruc"),
            billing_razon_social=payload.get("billing_razon_social"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/sales-orders/{order_id}/prepare-unpaid")
async def prepare_unpaid_whatsapp_order(
    order_id: str,
    db: AsyncSession = Depends(get_db),
):
    try:
        return await service.prepare_unpaid_whatsapp_order(db, order_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/sales-orders/verify-pickup")
async def verify_pickup(
    body: dict = Body(...),
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    try:
        cid = str(body.get("company_id") or user.get("company_id") or "00000000-0000-0000-0000-000000000010")
        return await service.verify_pickup_code(db, cid, str(body.get("code") or ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/sales-orders/{order_id}/confirm-pickup")
async def confirm_pickup(
    order_id: str,
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    try:
        u_name = str(user.get("nombre") or user.get("email") or "Supervisión")
        return await service.confirm_order_pickup(db, order_id, delivered_by_name=u_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/sales-orders/{order_id}")
async def delete_unpaid_sales_order(
    order_id: str,
    notify_customer: bool = Query(False),
    motivo: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await service.delete_unpaid_order(
            db, order_id, notify_customer=notify_customer, motivo=motivo
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/sales-orders/{order_id}/refundable-items")
async def get_order_refundable_items_endpoint(
    order_id: str,
    db: AsyncSession = Depends(get_db),
):
    try:
        return await service.get_order_refundable_items(db, order_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/sales-orders/{order_id}/return-credit-note")
async def return_whatsapp_order_with_credit_note(
    order_id: str,
    body: dict = Body(...),
    user: dict = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await service.process_whatsapp_order_return_and_nc(
            db=db,
            order_id=order_id,
            user_id=user.get("id"),
            motivo=str(body.get("motivo") or "devolucion_voluntaria"),
            motivo_detalle=body.get("motivo_detalle"),
            selected_items=body.get("items"),
            send_whatsapp_nc=bool(body.get("send_whatsapp_nc", True)),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
