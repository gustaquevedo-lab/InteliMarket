"""Router de Actividades y Rendiciones de Proveedores"""

import uuid
from decimal import Decimal
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, func, desc
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.db import get_db
from api.src.auth.middleware import require_auth
from api.src.actividades.models import Actividad, ActividadTramo, ActividadRendicion, ActividadAplicacion
from api.src.actividades.rendicion import (
    obtener_previa_rendicion,
    cerrar_rendicion,
    generar_excel_previa,
    generar_excel_rendicion,
)
from api.src.purchases.models import Supplier


router = APIRouter(prefix="/api/v1/actividades", tags=["actividades"], dependencies=[Depends(require_auth)])


class CerrarRendicionRequest(BaseModel):
    supplier_id: str
    ciclo: str = Field(pattern=r"^\d{4}(0[1-9]|1[0-2])$")
    montos: Optional[dict[str, Decimal]] = None  # cuenta contable -> lo que se le reclama al proveedor
    notas: list[uuid.UUID] = []  # notas de crédito por acuerdo que se le reclaman


def _get_cid(user: dict) -> uuid.UUID:
    cid_str = user.get("company_id") if isinstance(user, dict) else None
    return uuid.UUID(str(cid_str)) if cid_str else uuid.UUID("00000000-0000-0000-0000-000000000010")


def _get_uid(user: dict) -> Optional[uuid.UUID]:
    if isinstance(user, dict):
        uid_str = user.get("id") or user.get("user_id")
        if uid_str:
            try:
                return uuid.UUID(str(uid_str))
            except ValueError:
                return None
    return None


@router.get("")
async def list_actividades(
    supplier_id: Optional[str] = None,
    ciclo: Optional[str] = None,
    tipo: Optional[str] = None,
    activa: Optional[bool] = None,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    cid = _get_cid(user)
    stmt = (
        select(Actividad, Supplier.razon_social.label("supplier_nombre"))
        .outerjoin(Supplier, Supplier.id == Actividad.supplier_id)
        .where(Actividad.company_id == cid)
        .options(selectinload(Actividad.tramos))
    )

    if supplier_id:
        try:
            stmt = stmt.where(Actividad.supplier_id == uuid.UUID(supplier_id))
        except ValueError:
            return []
    if ciclo:
        stmt = stmt.where(Actividad.ciclo == ciclo)
    if tipo:
        stmt = stmt.where(Actividad.tipo == tipo)
    if activa is not None:
        stmt = stmt.where(Actividad.activa == activa)

    stmt = stmt.order_by(desc(Actividad.created_at))
    res = await db.execute(stmt)
    rows = res.all()

    result = []
    for act, sup_nom in rows:
        result.append({
            "id": str(act.id),
            "company_id": str(act.company_id),
            "legacy_id": act.legacy_id,
            "nombre": act.nombre,
            "supplier_id": str(act.supplier_id),
            "supplier_nombre": sup_nom or "",
            "ciclo": act.ciclo,
            "vigente_desde": act.vigente_desde.isoformat() if act.vigente_desde else None,
            "vigente_hasta": act.vigente_hasta.isoformat() if act.vigente_hasta else None,
            "tipo": act.tipo,
            "alcance": act.alcance,
            "alcance_ids": [str(i) for i in (act.alcance_ids or [])],
            "presupuesto": float(act.presupuesto or 0),
            "consumido": float(act.consumido or 0),
            "saldo": float((act.presupuesto or 0) - (act.consumido or 0)),
            "pacing_pct": round(float(act.consumido / act.presupuesto * 100), 1) if act.presupuesto and act.presupuesto > 0 else 0.0,
            "valoriza_bonificacion": act.valoriza_bonificacion,
            "cuenta_contable": act.cuenta_contable,
            "activa": act.activa,
            "tramos": [
                {
                    "id": str(t.id),
                    "desde_cantidad": float(t.desde_cantidad or 0),
                    "porcentaje": float(t.porcentaje) if t.porcentaje is not None else None,
                    "cada": float(t.cada) if t.cada is not None else None,
                    "bonifica": float(t.bonifica) if t.bonifica is not None else None,
                    "producto_bonificado_id": str(t.producto_bonificado_id) if t.producto_bonificado_id else None,
                    "tope": float(t.tope) if t.tope is not None else None,
                }
                for t in (act.tramos or [])
            ],
            "created_at": act.created_at.isoformat() if act.created_at else None,
        })
    return result


@router.get("/rendiciones")
async def list_rendiciones(
    supplier_id: Optional[str] = None,
    ciclo: Optional[str] = None,
    estado: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    cid = _get_cid(user)
    stmt = (
        select(ActividadRendicion, Supplier.razon_social.label("supplier_nombre"))
        .outerjoin(Supplier, Supplier.id == ActividadRendicion.supplier_id)
        .where(ActividadRendicion.company_id == cid)
    )

    if supplier_id:
        try:
            stmt = stmt.where(ActividadRendicion.supplier_id == uuid.UUID(supplier_id))
        except ValueError:
            return []
    if ciclo:
        stmt = stmt.where(ActividadRendicion.ciclo == ciclo)
    if estado:
        stmt = stmt.where(ActividadRendicion.estado == estado)

    stmt = stmt.order_by(desc(ActividadRendicion.created_at))
    res = await db.execute(stmt)
    rows = res.all()

    return [
        {
            "id": str(r.id),
            "company_id": str(r.company_id),
            "supplier_id": str(r.supplier_id),
            "supplier_nombre": sup_nom or "",
            "ciclo": r.ciclo,
            "total_descuentos": float(r.total_descuentos or 0),
            "total_bonificaciones": float(r.total_bonificaciones or 0),
            "total_rendicion": float(r.total_rendicion or r.monto or 0),
            "cobrado": float(r.cobrado or 0),
            "total_recuperar": float(r.monto or 0),
            "saldo_pendiente": float((r.monto or 0) - (r.cobrado or 0)),
            "estado": r.estado,
            "asiento_id": str(r.asiento_id) if r.asiento_id else None,
            "cerrada_at": r.cerrada_at.isoformat() if r.cerrada_at else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r, sup_nom in rows
    ]


@router.get("/rendiciones/previa")
async def previa_rendicion(
    supplier_id: str = Query(..., description="UUID del proveedor"),
    ciclo: str = Query(..., description="Ciclo en formato AAAAMM"),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    cid = _get_cid(user)
    return await obtener_previa_rendicion(db, cid, supplier_id, ciclo)


@router.get("/rendiciones/previa/excel")
async def exportar_excel_previa(
    supplier_id: uuid.UUID,
    ciclo: str = Query(..., pattern=r"^\d{6}$"),
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    return Response(
        content=await generar_excel_previa(db, _get_cid(user), supplier_id, ciclo),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="Actividades_{ciclo}.xlsx"'},
    )


@router.post("/rendiciones/cerrar")
async def cerrar_rendicion_endpoint(
    data: CerrarRendicionRequest,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    cid = _get_cid(user)
    uid = _get_uid(user)
    return await cerrar_rendicion(db, cid, data.supplier_id, data.ciclo, uid, data.montos, [str(n) for n in data.notas])


@router.get("/rendiciones/{rendicion_id}/excel")
async def exportar_excel_rendicion(
    rendicion_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    excel_bytes = await generar_excel_rendicion(db, rendicion_id)
    return Response(
        content=excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="Rendicion_{rendicion_id}.xlsx"'
        },
    )


@router.post("/rendiciones/{rendicion_id}/cobrar")
async def cobrar_rendicion_endpoint(
    rendicion_id: str,
    body: dict,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Regla 08-20: registra la aplicación de la NC del proveedor contra la rendición."""
    from sqlalchemy import text as sa_text
    monto = Decimal(str(body.get("monto_cobrado") or 0))
    if monto <= 0:
        raise HTTPException(status_code=400, detail="El monto cobrado debe ser mayor a 0")
    res = await db.execute(
        sa_text("""
            UPDATE actividad_rendiciones
            SET cobrado = COALESCE(cobrado, 0) + :monto,
                estado = CASE WHEN COALESCE(cobrado, 0) + :monto >= COALESCE(monto, 0) THEN 'conciliada' ELSE estado END,
                updated_at = NOW()
            WHERE id = :rid AND company_id = :cid
            RETURNING id, total_rendicion, cobrado, estado
        """),
        {"monto": float(monto), "rid": uuid.UUID(rendicion_id), "cid": _get_cid(user)},
    )
    row = res.first()
    if not row:
        raise HTTPException(status_code=404, detail="Rendición no encontrada")
    await db.commit()
    return dict(row._mapping)


@router.post("")
async def create_actividad_endpoint(
    body: dict,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Regla 08-15: alta de actividad comercial con tramos."""
    from datetime import date, datetime
    from api.src.actividades.models import ActividadTramo
    cid = _get_cid(user)
    ciclo = str(body.get("ciclo") or "").strip()
    if len(ciclo) != 6 or not ciclo.isdigit():
        raise HTTPException(status_code=400, detail="El ciclo debe tener formato AAAAMM")
    if ciclo < datetime.now().strftime("%Y%m"):
        raise HTTPException(status_code=400, detail="No se puede crear una actividad en un ciclo pasado")
    ref = (body.get("referencia_proveedor") or "").strip() or None
    if ref:
        dup = (await db.execute(
            select(Actividad.id).where(Actividad.company_id == cid, Actividad.referencia_proveedor == ref)
        )).scalar_one_or_none()
        if dup:
            raise HTTPException(status_code=409, detail=f"La referencia de proveedor '{ref}' ya existe")
    act = Actividad(
        company_id=cid,
        nombre=(body.get("nombre") or "").strip(),
        supplier_id=uuid.UUID(str(body["supplier_id"])),
        ciclo=ciclo,
        vigente_desde=date.fromisoformat(str(body["vigente_desde"])),
        vigente_hasta=date.fromisoformat(str(body["vigente_hasta"])),
        tipo=body.get("tipo", "escala"),
        alcance=body.get("alcance", "productos"),
        alcance_ids=[uuid.UUID(str(x)) for x in (body.get("alcance_ids") or [])],
        presupuesto=Decimal(str(body.get("presupuesto") or 0)),
        valoriza_bonificacion=body.get("valoriza_bonificacion", "lista"),
        participacion=Decimal(str(body.get("participacion", 100))),
        attrib=int(body.get("attrib") or 0),
        referencia_proveedor=ref,
        cuenta_contable=body.get("cuenta_contable"),
        activa=bool(body.get("activa", True)),
    )
    db.add(act)
    await db.flush()
    for t in (body.get("tramos") or []):
        db.add(ActividadTramo(
            actividad_id=act.id,
            desde_cantidad=Decimal(str(t.get("desde_cantidad", 1))),
            porcentaje=Decimal(str(t["porcentaje"])) if t.get("porcentaje") is not None else None,
            cada=Decimal(str(t["cada"])) if t.get("cada") is not None else None,
            bonifica=Decimal(str(t["bonifica"])) if t.get("bonifica") is not None else None,
            producto_bonificado_id=uuid.UUID(str(t["producto_bonificado_id"])) if t.get("producto_bonificado_id") else None,
            tope=Decimal(str(t["tope"])) if t.get("tope") is not None else None,
        ))
    await db.commit()
    return {"id": str(act.id), "nombre": act.nombre, "ciclo": act.ciclo}


@router.put("/{actividad_id}")
async def update_actividad_endpoint(
    actividad_id: str,
    body: dict,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Regla 08-15: edición de actividad comercial."""
    from datetime import date
    cid = _get_cid(user)
    res = await db.execute(select(Actividad).where(Actividad.id == uuid.UUID(actividad_id), Actividad.company_id == cid))
    act = res.scalar_one_or_none()
    if not act:
        raise HTTPException(status_code=404, detail="Actividad no encontrada")
    for field in ("nombre", "tipo", "alcance", "valoriza_bonificacion", "cuenta_contable", "referencia_proveedor"):
        if field in body:
            setattr(act, field, body[field])
    for df in ("vigente_desde", "vigente_hasta"):
        if field_val := body.get(df):
            setattr(act, df, date.fromisoformat(str(field_val)))
    for nf in ("presupuesto", "participacion"):
        if nf in body and body[nf] is not None:
            setattr(act, nf, Decimal(str(body[nf])))
    if "attrib" in body:
        act.attrib = int(body["attrib"] or 0)
    if "activa" in body:
        act.activa = bool(body["activa"])
    await db.commit()
    return {"id": str(act.id), "ok": True}


@router.post("/copy-cycle")
async def copy_cycle_endpoint(
    body: dict,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    """Regla 08-15: copia actividades activas y sus tramos al ciclo siguiente."""
    from datetime import date
    from api.src.actividades.models import ActividadTramo
    cid = _get_cid(user)
    origen = str(body["ciclo_origen"])
    destino = str(body["ciclo_destino"])
    v_desde = date.fromisoformat(str(body["vigente_desde"]))
    v_hasta = date.fromisoformat(str(body["vigente_hasta"]))
    res = await db.execute(
        select(Actividad)
        .options(selectinload(Actividad.tramos))
        .where(Actividad.company_id == cid, Actividad.ciclo == origen, Actividad.activa == True)
    )
    copied = 0
    for src in res.scalars().all():
        n_act = Actividad(
            company_id=cid,
            nombre=src.nombre,
            supplier_id=src.supplier_id,
            ciclo=destino,
            vigente_desde=v_desde,
            vigente_hasta=v_hasta,
            tipo=src.tipo,
            alcance=src.alcance,
            alcance_ids=list(src.alcance_ids or []),
            presupuesto=src.presupuesto,
            consumido=0,
            valoriza_bonificacion=src.valoriza_bonificacion,
            participacion=src.participacion,
            attrib=src.attrib,
            cuenta_contable=src.cuenta_contable,
            activa=True,
        )
        db.add(n_act)
        await db.flush()
        for t in (src.tramos or []):
            db.add(ActividadTramo(
                actividad_id=n_act.id,
                desde_cantidad=t.desde_cantidad,
                porcentaje=t.porcentaje,
                cada=t.cada,
                bonifica=t.bonifica,
                producto_bonificado_id=t.producto_bonificado_id,
                tope=t.tope,
            ))
        copied += 1
    await db.commit()
    return {"ciclo_origen": origen, "ciclo_destino": destino, "copied": copied}


@router.get("/{actividad_id}")
async def get_actividad(
    actividad_id: str,
    db: AsyncSession = Depends(get_db),
    user=Depends(require_auth),
):
    cid = _get_cid(user)
    try:
        aid = uuid.UUID(actividad_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="ID de actividad inválido")

    stmt = (
        select(Actividad, Supplier.razon_social.label("supplier_nombre"))
        .outerjoin(Supplier, Supplier.id == Actividad.supplier_id)
        .where(Actividad.id == aid, Actividad.company_id == cid)
        .options(selectinload(Actividad.tramos))
    )
    res = await db.execute(stmt)
    row = res.first()
    if not row:
        raise HTTPException(status_code=404, detail="Actividad no encontrada")

    act, sup_nom = row
    return {
        "id": str(act.id),
        "company_id": str(act.company_id),
        "legacy_id": act.legacy_id,
        "nombre": act.nombre,
        "supplier_id": str(act.supplier_id),
        "supplier_nombre": sup_nom or "",
        "ciclo": act.ciclo,
        "vigente_desde": act.vigente_desde.isoformat() if act.vigente_desde else None,
        "vigente_hasta": act.vigente_hasta.isoformat() if act.vigente_hasta else None,
        "tipo": act.tipo,
        "alcance": act.alcance,
        "alcance_ids": [str(i) for i in (act.alcance_ids or [])],
        "presupuesto": float(act.presupuesto or 0),
        "consumido": float(act.consumido or 0),
        "saldo": float((act.presupuesto or 0) - (act.consumido or 0)),
        "valoriza_bonificacion": act.valoriza_bonificacion,
        "cuenta_contable": act.cuenta_contable,
        "activa": act.activa,
        "tramos": [
            {
                "id": str(t.id),
                "desde_cantidad": float(t.desde_cantidad or 0),
                "porcentaje": float(t.porcentaje) if t.porcentaje is not None else None,
                "cada": float(t.cada) if t.cada is not None else None,
                "bonifica": float(t.bonifica) if t.bonifica is not None else None,
                "producto_bonificado_id": str(t.producto_bonificado_id) if t.producto_bonificado_id else None,
                "tope": float(t.tope) if t.tope is not None else None,
            }
            for t in (act.tramos or [])
        ],
        "created_at": act.created_at.isoformat() if act.created_at else None,
    }
