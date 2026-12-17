"""Router FastAPI para el panel de Cargos Logísticos Columbia."""

from fastapi import APIRouter, Depends, HTTPException, Query

from api.src.auth.middleware import require_auth
from api.src.distribuidora import cargos_schemas as sc
from api.src.distribuidora import cargos_service as svc

router = APIRouter(
    prefix="/api/v1/distribuidora/cargos-columbia",
    tags=["distribuidora-cargos-columbia"],
)


@router.get("/config", response_model=sc.CargoConfigOut)
async def get_config(_=Depends(require_auth)):
    return await svc.get_config()


@router.put("/config", response_model=sc.CargoConfigOut)
async def update_config(body: sc.CargoConfigUpdate, _=Depends(require_auth)):
    return await svc.update_config(body.activo, body.porcentaje_default, body.updated_by)


@router.get("/reglas", response_model=list[sc.CargoReglaOut])
async def list_reglas(_=Depends(require_auth)):
    return await svc.list_reglas()


@router.post("/reglas", response_model=sc.CargoReglaOut, status_code=201)
async def create_regla(body: sc.CargoReglaIn, _=Depends(require_auth)):
    return await svc.create_regla(body.model_dump())


@router.put("/reglas/{regla_id}", response_model=sc.CargoReglaOut)
async def update_regla(regla_id: int, body: sc.CargoReglaIn, _=Depends(require_auth)):
    row = await svc.update_regla(regla_id, body.model_dump())
    if not row:
        raise HTTPException(status_code=404, detail="Regla no encontrada")
    return row


@router.delete("/reglas/{regla_id}")
async def delete_regla(regla_id: int, _=Depends(require_auth)):
    ok = await svc.delete_regla(regla_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Regla no encontrada")
    return {"deleted": True, "id": regla_id}


@router.post("/simular", response_model=sc.CargoSimularOut)
async def simular_cargo(body: sc.CargoSimularIn, _=Depends(require_auth)):
    return await svc.simular(body.model_dump())


@router.get("/logs", response_model=list[sc.CargoLogOut])
async def list_logs(limit: int = Query(100, ge=1, le=500), _=Depends(require_auth)):
    return await svc.list_logs(limit)


@router.get("/resumen-contable", response_model=sc.ResumenContableOut)
async def resumen_contable(
    desde: str = Query(..., description="YYYY-MM-DD"),
    hasta: str = Query(..., description="YYYY-MM-DD"),
    _=Depends(require_auth),
):
    return await svc.resumen_contable(desde, hasta)


@router.post("/simular-emision-sandbox", response_model=sc.SimularEmisionOut)
async def simular_emision_sandbox(body: sc.SimularEmisionIn, _=Depends(require_auth)):
    try:
        return await svc.simular_emision_sandbox(body.model_dump())
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@router.get("/catalogos")
async def get_catalogos(_=Depends(require_auth)):
    return await svc.get_catalogos()


@router.get("/clientes")
async def buscar_clientes(q: str = Query("", min_length=1), _=Depends(require_auth)):
    return await svc.buscar_clientes(q)


@router.get("/productos")
async def buscar_productos(q: str = Query("", min_length=1), _=Depends(require_auth)):
    return await svc.buscar_productos(q)
