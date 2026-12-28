"""Foto de existencia y costo al cierre de cada día (06-16) y existencia a una fecha (06-17).

La foto guarda solo lo que no está en cero. Sale de la existencia de ahora menos los movimientos posteriores a esa fecha, así
que da lo mismo sacarla a la medianoche que días después; lo único que no se puede recuperar tarde es el costo."""
import logging
from datetime import date, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("intelimarket.fotos")
DIAS_ATRAS = 7   # si el servidor estuvo apagado, se completan los días que falten

# Existencia al cierre de :fecha, con el costo de hoy
A_FECHA = """
    SELECT s.warehouse_id, s.product_id, s.cantidad - COALESCE(m.q, 0) AS cantidad, s.costo
    FROM (SELECT st.warehouse_id, st.product_id, SUM(st.cantidad) AS cantidad,
                 CEIL(COALESCE(NULLIF(MAX(st.costo_unitario), 0), NULLIF(MAX(p.costo_promedio), 0), MAX(p.ultimo_costo), 0)) AS costo
          FROM stock st JOIN warehouses w ON w.id = st.warehouse_id JOIN products p ON p.id = st.product_id
          WHERE w.company_id = :cid GROUP BY 1, 2) s
    LEFT JOIN (SELECT warehouse_id, product_id, SUM(cantidad) AS q FROM inventory_movements
               WHERE company_id = :cid AND created_at >= (CAST(:fecha AS date) + 1)::timestamp AT TIME ZONE 'America/Asuncion'
               GROUP BY 1, 2) m USING (warehouse_id, product_id)"""

DE_FOTO = "SELECT warehouse_id, product_id, cantidad, costo FROM stock_fotos WHERE company_id = :cid AND fecha = :fecha"


def hoy() -> date:
    return datetime.now(ZoneInfo("America/Asuncion")).date()


async def tomar(db: AsyncSession, company_id, fecha: date) -> int:
    """Guarda la foto del cierre de `fecha`. Si ya existe no la toca. Devuelve cuántas líneas guardó."""
    if fecha >= hoy():
        raise ValueError("La foto se saca cuando el día terminó")
    p = {"cid": str(company_id), "fecha": fecha}
    if (await db.execute(text("SELECT EXISTS (SELECT 1 FROM stock_fotos WHERE company_id = :cid AND fecha = :fecha)"), p)).scalar():
        return 0
    r = await db.execute(text(f"""INSERT INTO stock_fotos (company_id, fecha, warehouse_id, product_id, cantidad, costo)
        SELECT :cid, :fecha, warehouse_id, product_id, cantidad, costo FROM ({A_FECHA}) x WHERE cantidad <> 0
        ON CONFLICT DO NOTHING"""), p)
    return r.rowcount


async def tomar_pendientes(db: AsyncSession, company_id) -> dict:
    """La de ayer y, si faltan, las de los últimos días. La primera vez saca solo la de ayer."""
    ayer = hoy() - timedelta(days=1)
    ultima = (await db.execute(text("SELECT MAX(fecha) FROM stock_fotos WHERE company_id = :cid AND origen = 'sistema'"),
                               {"cid": str(company_id)})).scalar()
    dia = max(ultima + timedelta(days=1), ayer - timedelta(days=DIAS_ATRAS - 1)) if ultima else ayer
    hechas = {}
    while dia <= ayer:
        hechas[dia.isoformat()] = await tomar(db, company_id, dia)
        dia += timedelta(days=1)
    return hechas


async def origen_a_fecha(db: AsyncSession, company_id, fecha: Optional[date]) -> str:
    """De dónde sale la existencia de esa fecha: 'actual', 'foto' o 'kardex'. Sin datos, lo dice en vez de inventar un número."""
    if not fecha or fecha >= hoy():
        return "actual"
    foto, kardex, cerca = (await db.execute(text("""SELECT
        EXISTS (SELECT 1 FROM stock_fotos WHERE company_id = :cid AND fecha = :fecha),
        (SELECT (MIN(created_at) AT TIME ZONE 'America/Asuncion')::date - 1 FROM inventory_movements WHERE company_id = :cid),
        (SELECT fecha FROM stock_fotos WHERE company_id = :cid ORDER BY ABS(fecha - CAST(:fecha AS date)) LIMIT 1)"""),
        {"cid": str(company_id), "fecha": fecha})).one()
    if foto:
        return "foto"
    if kardex and fecha >= kardex:
        return "kardex"
    desde = f"Hay movimientos desde el {kardex:%d/%m/%Y}. " if kardex else ""
    foto_cerca = f"La foto más cercana es del {cerca:%d/%m/%Y}." if cerca else "No hay fotos guardadas."
    raise ValueError(f"No se puede saber la existencia al {fecha:%d/%m/%Y}. {desde}{foto_cerca}")
