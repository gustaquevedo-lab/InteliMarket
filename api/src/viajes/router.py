from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.auth.middleware import require_auth
from api.src.db import get_db
from api.src.sales_orders.permisos import exigir
from api.src.viajes import impresion, service
from api.src.viajes.models import Trip, TripStop
from api.src.viajes.schemas import (
    BatchInvoiceRequest,
    ImpresionInput,
    KmLlegadaInput,
    KmSalidaInput,
    PendingOrderForDispatch,
    StopConfirmInput,
    TripCreate,
    TripResponse,
    TripStopResponse,
    TripStopsUpdate,
    TripVehicleCreate,
    TripVehicleResponse,
)

router = APIRouter(prefix="/viajes", tags=["viajes"])


async def _operar(db: AsyncSession, user: dict) -> None:
    await exigir(db, user, user["company_id"], "viajes:operate")


async def _propio_u_operar(db: AsyncSession, user: dict, query) -> None:
    """El cobrador o chofer del viaje opera el suyo sin permiso especial."""
    trip = (await db.execute(query)).scalar_one_or_none()
    if trip and str(user["id"]) in (str(trip.cobrador_id), str(trip.chofer_id)):
        return
    await _operar(db, user)


def _viaje(trip_id: str):
    return select(Trip).where(Trip.id == uuid.UUID(trip_id))


@router.get("/vehicles", response_model=List[TripVehicleResponse])
async def list_vehicles(
    company_id: str,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_auth),
):
    return await service.list_vehicles(db, company_id)


@router.post("/vehicles", response_model=TripVehicleResponse, status_code=201)
async def create_vehicle(
    body: TripVehicleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_auth),
):
    await _operar(db, current_user)
    return await service.create_vehicle(db, body)


@router.get("/pending-orders", response_model=List[PendingOrderForDispatch])
async def list_pending_orders(
    company_id: str,
    fecha: date,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_auth),
):
    return await service.list_pending_orders(db, company_id, fecha)


@router.get("/assigned-orders", response_model=List[PendingOrderForDispatch])
async def list_assigned_orders(
    fecha: date,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    return await service.list_assigned_orders(db, user["company_id"], fecha)


@router.get("/mi-viaje-hoy", response_model=Optional[TripResponse])
async def get_mi_viaje_hoy(
    company_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_auth),
):
    today = datetime.now(ZoneInfo("America/Asuncion")).date()
    return await service.get_mi_viaje_hoy(db, company_id, current_user["sub"], today)


@router.get("/", response_model=List[TripResponse])
async def list_trips(
    company_id: str,
    fecha: date,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_auth),
):
    return await service.list_trips(db, company_id, fecha)


@router.post("/", response_model=TripResponse, status_code=201)
async def create_trip(
    body: TripCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_auth),
):
    await _operar(db, current_user)
    return await service.create_trip(db, body)


@router.patch("/{trip_id}/stops", response_model=TripResponse)
async def update_trip_stops(
    trip_id: str,
    body: TripStopsUpdate,
    company_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_auth),
):
    await _operar(db, current_user)
    return await service.update_trip_stops(db, trip_id, body.stops, company_id)


@router.get("/facturas/impresion")
async def facturas_para_imprimir(
    trip_id: Optional[uuid.UUID] = None,
    session_id: Optional[uuid.UUID] = None,
    sale_id: Optional[uuid.UUID] = None,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    """03-11: facturas de una carga, de una caja o una sola, en orden de reparto, con lo que hace falta para la hoja."""
    x = {k: str(v) if v else None for k, v in (("trip_id", trip_id), ("session_id", session_id), ("sale_id", sale_id))}
    return await impresion.facturas_para_imprimir(db, str(user["company_id"]), **x)


@router.post("/facturas/impresion")
async def registrar_impresion(body: ImpresionInput, db: AsyncSession = Depends(get_db), user: dict = Depends(require_auth)):
    return {"registradas": await impresion.registrar_impresion(db, str(user["company_id"]), str(user["id"]), [str(i) for i in body.sale_ids], body.copias)}


@router.get("/{trip_id}/validate")
async def validate_trip_batch(
    trip_id: str,
    company_id: str,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_auth),
):
    return await service.validate_trip_batch(db, trip_id, company_id)


@router.get("/{trip_id}/romaneo")
async def get_trip_romaneo(
    trip_id: str,
    company_id: str,
    mark_printed: bool = False,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_auth),
):
    return await service.get_trip_romaneo(db, trip_id, company_id, mark_printed=mark_printed)


@router.post("/{trip_id}/invoice")
async def invoice_trip_batch(
    trip_id: str,
    body: BatchInvoiceRequest,
    company_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_auth),
):
    await _operar(db, current_user)
    return await service.invoice_trip_batch(db, trip_id, company_id, current_user["sub"], body)


@router.post("/{trip_id}/confirm", response_model=TripResponse)
async def confirm_trip(
    trip_id: str,
    company_id: str,
    aceptar_exceso: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_auth),
):
    await _operar(db, current_user)
    return await service.confirm_trip(db, trip_id, company_id, aceptar_exceso)


@router.post("/{trip_id}/salida", response_model=TripResponse)
async def register_salida(
    trip_id: str,
    body: KmSalidaInput,
    company_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_auth),
):
    await _propio_u_operar(db, current_user, _viaje(trip_id))
    return await service.register_salida(db, trip_id, body.km_salida, company_id)


@router.post("/{trip_id}/stops/{stop_id}/confirm", response_model=TripStopResponse)
async def confirm_stop(
    trip_id: str,
    stop_id: str,
    body: StopConfirmInput,
    company_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_auth),
):
    await _propio_u_operar(db, current_user, select(Trip).join(TripStop, TripStop.trip_id == Trip.id).where(TripStop.id == uuid.UUID(stop_id)))
    return await service.confirm_stop(db, stop_id, body, company_id, current_user["sub"])


@router.post("/{trip_id}/llegada", response_model=TripResponse)
async def register_llegada(
    trip_id: str,
    body: KmLlegadaInput,
    company_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_auth),
):
    await _propio_u_operar(db, current_user, _viaje(trip_id))
    return await service.register_llegada(db, trip_id, body.km_llegada, company_id)
