"""Regla 08-15: alta, edición y copia de actividades de proveedor, como Activida.exe."""

import calendar
import uuid
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from api.src.actividades.models import Actividad, ActividadAplicacion, ActividadRendicion, ActividadTramo
from api.src.common.money import gs
from api.src.employee_accounts.service import hoy_py

CICLO = r"^\d{4}(0[1-9]|1[0-2])$"


class TramoIn(BaseModel):
    desde_cantidad: Decimal = Field(1, ge=0)
    porcentaje: Optional[Decimal] = Field(None, ge=0, le=100)
    cada: Optional[Decimal] = Field(None, gt=0)
    bonifica: Optional[Decimal] = Field(None, gt=0)
    producto_bonificado_id: Optional[uuid.UUID] = None
    tope: Optional[Decimal] = Field(None, gt=0)


class ActividadEdit(BaseModel):
    nombre: str = Field(None, min_length=1, max_length=255)
    vigente_desde: date = None
    vigente_hasta: date = None
    tipo: Literal["escala", "bonificacion"] = None
    alcance: Literal["productos", "proveedor", "division"] = None
    alcance_ids: list[uuid.UUID] = None
    presupuesto: Decimal = Field(None, ge=0)
    valoriza_bonificacion: Literal["lista", "costo", "descuento_repartido"] = None
    participacion: Decimal = Field(None, ge=0, le=100)
    attrib: int = None
    referencia_proveedor: Optional[str] = Field(None, max_length=80)
    cuenta_contable: Optional[str] = None
    activa: bool = None
    tramos: list[TramoIn] = None


class ActividadIn(ActividadEdit):
    nombre: str = Field(min_length=1, max_length=255)
    supplier_id: uuid.UUID
    ciclo: str = Field(pattern=CICLO)
    vigente_desde: date
    vigente_hasta: date
    tipo: Literal["escala", "bonificacion"] = "escala"
    alcance: Literal["productos", "proveedor", "division"] = "productos"
    alcance_ids: list[uuid.UUID] = []
    presupuesto: Decimal = Field(0, ge=0)
    valoriza_bonificacion: Literal["lista", "costo", "descuento_repartido"] = "lista"
    participacion: Decimal = Field(100, ge=0, le=100)
    attrib: int = 0
    activa: bool = True
    tramos: list[TramoIn] = Field(min_length=1)


class CopiarCiclo(BaseModel):
    ciclo_origen: str = Field(pattern=CICLO)
    ciclo_destino: str = Field(pattern=CICLO)

    @model_validator(mode="after")
    def _posterior(self):
        if self.ciclo_destino <= self.ciclo_origen:
            raise ValueError("El ciclo de destino tiene que ser posterior al de origen")
        return self


def exigir_ciclo_vigente(ciclo: str) -> None:
    if ciclo < hoy_py().strftime("%Y%m"):
        raise ValueError(f"El ciclo {ciclo} ya pasó: no se crean ni se modifican sus actividades")


def referencia_en_ciclo(ref: Optional[str], origen: str, destino: str) -> Optional[str]:
    """202612GONZABC pasa a 202701GONZABC. La que no empieza con su ciclo no se puede repetir."""
    return destino + ref[len(origen):] if ref and ref.startswith(origen) else None


def _validar(a: Actividad, tramos) -> None:
    if a.vigente_desde > a.vigente_hasta:
        raise ValueError("La fecha de inicio es posterior a la de fin")
    if a.alcance != "proveedor" and not a.alcance_ids:
        raise ValueError("Falta elegir los productos de la actividad")
    if not tramos:
        raise ValueError("La actividad necesita al menos un tramo")
    for t in tramos:
        if (t.porcentaje is None) if a.tipo == "escala" else (not t.cada or not t.bonifica):
            raise ValueError("Cada tramo necesita su descuento" if a.tipo == "escala" else "Cada tramo necesita cada cuánto y cuánto bonifica")


async def _exigir_referencia_libre(db: AsyncSession, cid, ref: Optional[str], propia=None) -> None:
    if not ref:
        return
    otra = (await db.execute(select(Actividad.id, Actividad.nombre).where(
        Actividad.company_id == cid, Actividad.referencia_proveedor == ref, Actividad.id != (propia or uuid.UUID(int=0))).limit(1))).first()
    if otra:
        raise ValueError(f"La referencia {ref} ya la usa la actividad «{otra.nombre}»")


async def inactivos_sin_stock(db: AsyncSession, cid, ids) -> list[str]:
    ids = list({i for i in ids if i})
    if not ids:
        return []
    filas = await db.execute(text("""
        SELECT p.sku || ' ' || p.nombre FROM products p
        WHERE p.company_id = :c AND p.id = ANY(:ids) AND NOT p.activo
          AND COALESCE((SELECT sum(s.cantidad) FROM stock s WHERE s.product_id = p.id), 0) <= 0 ORDER BY 1"""), {"c": cid, "ids": ids})
    return [f[0] for f in filas]


def _productos(a: Actividad, tramos) -> list:
    return [*(a.alcance_ids if a.alcance == "productos" else []), *(t.producto_bonificado_id for t in tramos)]


async def crear(db: AsyncSession, cid, d: ActividadIn) -> dict:
    exigir_ciclo_vigente(d.ciclo)
    datos = d.model_dump(exclude={"tramos"})
    datos |= {"nombre": d.nombre.strip(), "presupuesto": gs(d.presupuesto), "referencia_proveedor": (d.referencia_proveedor or "").strip() or None}
    a = Actividad(company_id=cid, consumido=0, **datos)
    _validar(a, d.tramos)
    await _exigir_referencia_libre(db, cid, a.referencia_proveedor)
    db.add(a)
    await db.flush()
    db.add_all(ActividadTramo(actividad_id=a.id, **t.model_dump()) for t in d.tramos)
    await db.flush()
    return {"id": str(a.id), "nombre": a.nombre, "ciclo": a.ciclo, "inactivos_sin_stock": await inactivos_sin_stock(db, cid, _productos(a, d.tramos))}


async def editar(db: AsyncSession, cid, actividad_id: uuid.UUID, d: ActividadEdit) -> dict | None:
    a = (await db.execute(select(Actividad).options(selectinload(Actividad.tramos))
                          .where(Actividad.id == actividad_id, Actividad.company_id == cid).with_for_update())).scalar_one_or_none()
    if not a:
        return None
    exigir_ciclo_vigente(a.ciclo)
    if (await db.execute(select(ActividadRendicion.id).where(ActividadRendicion.company_id == cid, ActividadRendicion.supplier_id == a.supplier_id,
                                                              ActividadRendicion.ciclo == a.ciclo).limit(1))).first():
        raise ValueError("El ciclo ya se rindió a este proveedor")
    # un null en un campo obligatorio es «sin cambio»; en referencia y cuenta es «vaciar»
    cambios = {k: v for k, v in d.model_dump(exclude_unset=True, exclude={"tramos"}).items() if v is not None or k in ("referencia_proveedor", "cuenta_contable")}
    if "referencia_proveedor" in cambios:
        cambios["referencia_proveedor"] = (cambios["referencia_proveedor"] or "").strip() or None
        await _exigir_referencia_libre(db, cid, cambios["referencia_proveedor"], a.id)
    if "presupuesto" in cambios:
        cambios["presupuesto"] = gs(cambios["presupuesto"])
    clave = lambda t: tuple(None if (v := getattr(t, c)) is None else v if c == "producto_bonificado_id" else Decimal(v) for c in TramoIn.model_fields)
    nuevos = d.tramos if d.tramos is not None and sorted(map(repr, map(clave, d.tramos))) != sorted(map(repr, map(clave, a.tramos))) else None
    cambia_mecanica = nuevos is not None or any(
        k in cambios and (set(cambios[k]) != set(a.alcance_ids or []) if k == "alcance_ids" else cambios[k] != getattr(a, k)) for k in ("tipo", "alcance", "alcance_ids"))
    if cambia_mecanica and (await db.execute(select(ActividadAplicacion.id).where(ActividadAplicacion.actividad_id == a.id).limit(1))).first():
        raise ValueError("Ya hay ventas con esta actividad: no se pueden cambiar tipo, productos ni tramos. Desactivala y creá otra")
    for k, v in cambios.items():
        setattr(a, k, v)
    _validar(a, nuevos if nuevos is not None else a.tramos)
    if nuevos is not None:
        a.tramos = [ActividadTramo(**t.model_dump()) for t in nuevos]
    await db.flush()
    return {"id": str(a.id), "ok": True, "inactivos_sin_stock": await inactivos_sin_stock(db, cid, _productos(a, a.tramos))}


async def copiar_ciclo(db: AsyncSession, cid, d: CopiarCiclo) -> dict:
    """Copia las activas de un ciclo a otro. Repetirla solo agrega las que falten."""
    exigir_ciclo_vigente(d.ciclo_destino)
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"actividades:{cid}:{d.ciclo_destino}"})
    fuente = (await db.execute(select(Actividad).options(selectinload(Actividad.tramos)).where(
        Actividad.company_id == cid, Actividad.ciclo == d.ciclo_origen, Actividad.activa.is_(True)).order_by(Actividad.nombre, Actividad.id))).scalars().all()
    ya = (await db.execute(select(Actividad.supplier_id, Actividad.nombre, Actividad.referencia_proveedor).where(
        Actividad.company_id == cid, Actividad.ciclo == d.ciclo_destino))).all()
    nombres, refs = {(s, n.strip().upper()) for s, n, _ in ya}, {r for *_, r in ya if r}
    anio, mes = int(d.ciclo_destino[:4]), int(d.ciclo_destino[4:])
    copiadas, omitidas, sin_ref, productos = [], [], [], []
    for o in fuente:
        ref = referencia_en_ciclo(o.referencia_proveedor, d.ciclo_origen, d.ciclo_destino)
        if (o.supplier_id, o.nombre.strip().upper()) in nombres:
            omitidas.append(o.nombre)
            continue
        if not ref or ref in refs:
            ref = None
            sin_ref.append(o.nombre)
        else:
            refs.add(ref)
        n = Actividad(
            id=uuid.uuid4(), company_id=cid, ciclo=d.ciclo_destino, vigente_desde=date(anio, mes, 1),
            vigente_hasta=date(anio, mes, calendar.monthrange(anio, mes)[1]), consumido=0, activa=True, referencia_proveedor=ref,
            alcance_ids=list(o.alcance_ids or []),
            **{c: getattr(o, c) for c in ("nombre", "supplier_id", "tipo", "alcance", "presupuesto", "valoriza_bonificacion", "participacion", "attrib", "cuenta_contable")},
            tramos=[ActividadTramo(**{c: getattr(t, c) for c in TramoIn.model_fields}) for t in o.tramos],
        )
        db.add(n)
        copiadas.append(n)
        productos += _productos(o, o.tramos)
    await db.flush()
    return {"ciclo_origen": d.ciclo_origen, "ciclo_destino": d.ciclo_destino, "copied": len(copiadas), "omitidas": omitidas,
            "sin_referencia": sin_ref, "inactivos_sin_stock": await inactivos_sin_stock(db, cid, productos)}
