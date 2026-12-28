"""PARESA export and cold equipment router (Task 2.3)."""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.auth.middleware import require_auth
from api.src.db import get_db
from api.src.paresa import avance, service
from api.src.rbac.deps import require_permission

router = APIRouter(prefix="/api/v1/paresa", tags=["paresa"])


@router.get("/export/{tipo}")
async def export_paresa(
    tipo: str,
    fecha: Optional[date] = Query(None),
    modo: str = Query("fecha_cierre"),
    fmt: str = Query("txt"),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_permission("reports:export")),
):
    cid = user["company_id"]
    try:
        if tipo in ("venta", "caja_unitaria"):
            if not fecha:
                raise HTTPException(status_code=400, detail="El parámetro 'fecha' es obligatorio")
            res = await service.generate_venta_txt(
                db, cid, fecha, modo=modo, user_id=user.get("id"), caja_unitaria=(tipo == "caja_unitaria")
            )
        elif tipo == "clientes":
            res = await service.generate_clientes_txt(db, cid)
        elif tipo == "articulos":
            res = await service.generate_articulos_txt(db, cid)
        elif tipo == "vendedores":
            res = await service.generate_vendedores_txt(db, cid)
        elif tipo == "equipos_frio":
            res = await service.generate_equipos_frio_txt(db, cid)
        else:
            raise HTTPException(status_code=404, detail=f"Tipo de archivo PARESA desconocido: {tipo}")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if fmt == "json":
        return {k: v for k, v in res.items() if k != "content"}
    return PlainTextResponse(
        content=res["content"],
        headers={"Content-Disposition": f'attachment; filename="{res["filename"]}"'},
    )


@router.get("/avance")
async def avance_paresa(
    mes: str = Query(..., pattern=r"^20\d{2}-(0[1-9]|1[0-2])$"),
    vendedor: Optional[str] = Query(None, max_length=20),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_permission("reports:view")),
):
    return await avance.avance_del_mes(db, user["company_id"], date.fromisoformat(f"{mes}-01"), vendedor)


@router.get("/batches")
async def list_batches(
    limit: int = Query(50, le=200),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    res = await db.execute(
        text("""
            SELECT id, fecha_cierre, tipo_archivo, nombre_archivo, filas, monto_total, cajas_total, created_at
            FROM paresa_export_batches
            WHERE company_id = :cid
            ORDER BY fecha_cierre DESC, created_at DESC
            LIMIT :lim
        """),
        {"cid": user["company_id"], "lim": limit},
    )
    return [dict(r._mapping) for r in res.fetchall()]


@router.get("/cold-equipment")
async def list_cold_equipment(
    customer_id: Optional[str] = Query(None),
    limit: int = Query(200, le=1000),
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_auth),
):
    where = ["e.company_id = :cid", "e.activo = true"]
    params: dict = {"cid": user["company_id"], "lim": limit}
    if customer_id:
        where.append("e.customer_id = :cust_id")
        params["cust_id"] = customer_id
    res = await db.execute(
        text(f"""
            SELECT e.*, c.razon_social AS customer_name
            FROM customer_cold_equipment e
            LEFT JOIN customers c ON c.id = e.customer_id
            WHERE {' AND '.join(where)}
            ORDER BY e.created_at DESC
            LIMIT :lim
        """),
        params,
    )
    return [dict(r._mapping) for r in res.fetchall()]


@router.post("/cold-equipment")
async def create_cold_equipment(
    body: dict,
    db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_permission("customers:update")),
):
    res = await db.execute(
        text("""
            INSERT INTO customer_cold_equipment
                (company_id, customer_id, codigo_interno, codigo_barra, numero_serie, tipo_equipo, marca, logo, localidad)
            VALUES
                (:cid, :cust_id, :cod, :bar, :ser, :tipo, :marca, :logo, :loc)
            RETURNING *
        """),
        {
            "cid": user["company_id"],
            "cust_id": body.get("customer_id"),
            "cod": body.get("codigo_interno"),
            "bar": body.get("codigo_barra"),
            "ser": body.get("numero_serie"),
            "tipo": body.get("tipo_equipo"),
            "marca": body.get("marca"),
            "logo": body.get("logo"),
            "loc": body.get("localidad"),
        },
    )
    row = res.first()
    await db.commit()
    return dict(row._mapping)
