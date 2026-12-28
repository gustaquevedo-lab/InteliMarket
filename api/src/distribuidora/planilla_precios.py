"""Planilla de precios (07-19): precios 1 a 7 y sugerido de cada producto con su costo y su margen; cambio a mano o por porcentaje.

Los precios son finales con IVA y el costo es neto: el margen sale del precio sin IVA, sobre el último costo, como el legacy.
Los precios 2 y 3 son tramos por cantidad del 1, y el 5 del 4: viven también en sp_tiered_prices, solo si son más baratos.
"""
import uuid
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import text

from api.src.common.money import gs, iva_incluido
from api.src.distribuidora.pricing_policy import NAME_TO_SLUG
from api.src.sales_orders import permisos

NIVELES = {**NAME_TO_SLUG, "Precio Sugerido": "plsug"}
TRAMOS = {"pl2": ("pl1", "c2"), "pl3": ("pl1", "c3"), "pl5": ("pl4", "c5")}   # nivel: (lista base, tramo)
NS_LEGACY = uuid.UUID("c0a5a600-0000-4000-8000-000000000001")   # mismos ids que el conector: no deja dos tramos del mismo nivel

FILTRO = """p.company_id = :c AND p.activo AND COALESCE(p.tipo, '') <> 'servicio'
    AND (:q = '' OR p.nombre ILIKE '%' || :q || '%' OR p.sku = :q OR p.codigo_barra = :q)
    AND (CAST(:sup AS uuid) IS NULL OR p.supplier_id = CAST(:sup AS uuid)) AND (CAST(:lin AS uuid) IS NULL OR p.linea_id = CAST(:lin AS uuid))"""
COSTO = "COALESCE(NULLIF(p.ultimo_costo, 0), NULLIF(p.costo_promedio, 0), 0)"
TASA = "COALESCE(p.iva_tasa, 10)"
SOLO = {   # el sugerido no cuenta: es el precio al público del comercio
    "bajo_costo": f"""EXISTS (SELECT 1 FROM price_list_items i JOIN price_lists l ON l.id = i.price_list_id WHERE i.product_id = p.id AND i.activo
                      AND l.nombre LIKE 'Precio _' AND i.precio > 0 AND i.precio < {COSTO} * (1 + {TASA} / 100.0))""",
    "sin_costo": f"{COSTO} = 0",
    "sin_precio": "COALESCE(p.precio_venta, 0) = 0",
    "costo_subio": """EXISTS (SELECT 1 FROM product_cost_history h WHERE h.product_id = p.id AND h.fecha > now() - interval '15 days'
                      AND h.costo_promedio_nuevo > h.costo_promedio_anterior AND h.costo_promedio_anterior > 0)""",
}


async def exigir_planilla(db, user: dict) -> None:
    """Con control estricto los precios se cambian solo desde la planilla: controla el costo, mueve los tramos y deja historial."""
    if await permisos.regla_empresa(db, user["company_id"], permisos.CONTROL_ESTRICTO):
        raise HTTPException(409, "Los precios se cambian en Listas de Precios, Planilla de precios")


def neto(precio, tasa) -> Decimal:
    return Decimal(str(precio)) - iva_incluido(precio, tasa)


def margen(precio, costo, tasa) -> float | None:
    """% de ganancia sobre la venta sin IVA."""
    base = neto(precio or 0, tasa)
    return round(float((base - Decimal(str(costo))) / base * 100), 1) if base > 0 and costo else None


def nuevo_precio(precio, costo, tasa, porcentaje, sobre: str) -> Decimal | None:
    """Precio final: porcentaje sobre el precio actual, o recargo sobre el costo más el IVA."""
    f = 1 + Decimal(str(porcentaje)) / 100
    if sobre == "costo":
        return gs(Decimal(str(costo)) * f * (1 + Decimal(str(tasa)) / 100)) if costo else None
    return gs(Decimal(str(precio)) * f) if precio else None


async def _listas(db, c) -> dict[str, str]:
    r = (await db.execute(text("SELECT nombre, id::text FROM price_lists WHERE company_id = :c AND activo AND nombre = ANY(:n)"), {"c": c, "n": list(NIVELES)})).fetchall()
    if len(r) < len(NIVELES):
        raise HTTPException(400, "La empresa no tiene cargadas las listas Precio 1 a 7 y Precio Sugerido")
    return {NIVELES[n]: i for n, i in r}


async def _completar(db, c, filas: list, listas: dict) -> list[dict]:
    ids = [f.id for f in filas]
    por_id = {i: s for s, i in listas.items()}
    precios: dict = {}
    for pid, lid, precio in (await db.execute(text("""SELECT product_id, price_list_id::text, precio FROM price_list_items
            WHERE activo AND product_id = ANY(:p) AND price_list_id = ANY(CAST(:l AS uuid[]))"""), {"p": ids, "l": list(por_id)})).fetchall():
        precios.setdefault(pid, {})[por_id[lid]] = int(precio)
    minimos = {i: q for i, q in (await db.execute(text("SELECT id, min_qty FROM sp_tiered_prices WHERE company_id = :c AND product_id = ANY(:p)"), {"c": c, "p": ids})).fetchall()}
    out = []
    for f in filas:
        caja = int(f.unidades_por_caja or 0) or 1
        out.append({"id": str(f.id), "sku": f.sku, "nombre": f.nombre, "iva": int(f.tasa), "costo": float(f.costo), "costo_promedio": float(f.costo_promedio or 0),
                    "caja": caja, "precios": precios.get(f.id, {}),
                    "minimos": {n: minimos.get(_id_tramo(f.sku, n), caja) for n in TRAMOS}})
    return out


def _id_tramo(sku, nivel) -> uuid.UUID:
    base, t = TRAMOS[nivel]
    return uuid.uuid5(NS_LEGACY, f"tier:{sku}:{base}:{t}")


async def planilla(db, c: str, q="", supplier_id=None, linea_id=None, solo=None, limit=100, offset=0, ids=None, compra=None) -> dict:
    listas = await _listas(db, c)
    donde = FILTRO + (f" AND {SOLO[solo]}" if solo else "") + (" AND p.id = ANY(CAST(:ids AS uuid[]))" if ids is not None else "")
    if compra:   # recepción o factura directa: lo que entró con ella
        donde += " AND p.id IN (SELECT h.product_id FROM product_cost_history h WHERE h.company_id = :c AND h.referencia_id = CAST(:compra AS uuid))"
    par = {"c": c, "q": (q or "").strip(), "sup": supplier_id, "lin": linea_id, "lim": limit, "off": offset} | ({"ids": ids} if ids is not None else {}) | ({"compra": compra} if compra else {})
    filas = (await db.execute(text(f"""SELECT p.id, p.sku, p.nombre, {TASA} AS tasa, {COSTO} AS costo, p.costo_promedio, p.unidades_por_caja, count(*) OVER () AS total
        FROM products p WHERE {donde} ORDER BY p.nombre, p.id LIMIT :lim OFFSET :off"""), par)).fetchall()
    return {"total": filas[0].total if filas else 0, "productos": await _completar(db, c, filas, listas)}


async def por_porcentaje(db, c: str, niveles: list[str], porcentaje, sobre: str, q="", supplier_id=None, linea_id=None, solo=None) -> list[dict]:
    """Lo que cambiaría: no guarda nada."""
    if not (supplier_id or linea_id or solo or (q or "").strip()):
        raise HTTPException(400, "Elegí un proveedor, una línea o una búsqueda: no se cambian todos los precios a la vez")
    cambios = []
    for p in (await planilla(db, c, q, supplier_id, linea_id, solo, 5000))["productos"]:
        nuevos = {n: x for n in niveles if (x := nuevo_precio(p["precios"].get(n), p["costo"], p["iva"], porcentaje, sobre)) and int(x) != p["precios"].get(n)}
        if nuevos:
            cambios.append({"product_id": p["id"], "sku": p["sku"], "nombre": p["nombre"], "antes": {n: p["precios"].get(n) for n in nuevos}, "precios": {n: int(x) for n, x in nuevos.items()},
                            "bajo_costo": [n for n, x in nuevos.items() if n != "plsug" and p["costo"] and neto(x, p["iva"]) < Decimal(str(p["costo"]))]})
    return cambios


async def guardar(db, c: str, usuario: str, cambios: list, motivo: str | None, acepta_bajo_costo: bool, tipo="manual") -> dict:
    listas = await _listas(db, c)
    pedidos = {str(x.product_id): x for x in cambios}
    if len(pedidos) != len(cambios):
        raise HTTPException(400, "Hay un producto repetido en los cambios")
    # el candado evita que dos personas guarden el mismo producto a la vez
    await db.execute(text("SELECT id FROM products WHERE company_id = :c AND id = ANY(CAST(:p AS uuid[])) ORDER BY id FOR UPDATE"), {"c": c, "p": list(pedidos)})
    actuales = {p["id"]: p for p in (await planilla(db, c, limit=len(pedidos), ids=list(pedidos)))["productos"]}
    if len(actuales) != len(pedidos):
        raise HTTPException(404, "Hay productos que no existen o están inactivos")
    bajo, hist, tramos, n = [], [], [], 0
    for pid, x in pedidos.items():
        p = actuales[pid]
        for nivel, v in x.precios.items():
            if v == 0 and nivel == "pl1":
                raise HTTPException(400, f"{p['nombre']}: el precio 1 no puede quedar en cero")
            if v and nivel != "plsug" and p["costo"] and v != p["precios"].get(nivel) and neto(v, p["iva"]) < Decimal(str(p["costo"])):
                bajo.append({"sku": p["sku"], "nombre": p["nombre"], "nivel": nivel, "precio": v, "minimo": int(nuevo_precio(None, p["costo"], p["iva"], 0, "costo"))})
    if bajo and not acepta_bajo_costo:
        ej = ", ".join(f"{b['sku']} {b['nivel'].replace('pl', 'precio ')} (mínimo {b['minimo']})" for b in bajo[:5])
        raise HTTPException(409, f"{len(bajo)} precio(s) quedan por debajo del costo: {ej}")
    for pid, x in pedidos.items():
        p = actuales[pid]
        quedan = p["precios"] | {k: v for k, v in x.precios.items()}
        for nivel, v in x.precios.items():
            antes = p["precios"].get(nivel, 0)
            if v == antes:
                continue
            n += 1
            par = {"l": listas[nivel], "p": pid, "v": v, "on": v > 0}
            r = await db.execute(text("UPDATE price_list_items SET precio = CASE WHEN :on THEN :v ELSE precio END, activo = :on, updated_at = now() WHERE price_list_id = :l AND product_id = :p"), par)
            if not r.rowcount and v:
                await db.execute(text("INSERT INTO price_list_items (id, price_list_id, product_id, precio, moneda, activo) VALUES (:i, :l, :p, :v, 'PYG', true)"),
                                 {"i": uuid.uuid5(NS_LEGACY, f"pp:{p['sku']}:{nivel}"), "l": listas[nivel], "p": pid, "v": v})
            if nivel == "pl1":
                await db.execute(text("UPDATE products SET precio_venta = :v, updated_at = now() WHERE id = :p"), {"v": v, "p": pid})
            hist.append({"i": uuid.uuid4(), "c": c, "p": pid, "l": listas[nivel], "a": antes, "v": v, "u": usuario, "t": tipo, "m": motivo})
        for nivel, (base, _) in TRAMOS.items():
            q = int(x.minimos.get(nivel, p["minimos"][nivel])); v, b = quedan.get(nivel) or 0, quedan.get(base) or 0
            tramos.append({"i": _id_tramo(p["sku"], nivel), "c": c, "l": listas[base], "p": pid, "q": max(q, 1), "v": v or b, "on": q > 1 and 0 < v < b})
    if hist:
        await db.execute(text("""INSERT INTO sp_price_change_history (id, company_id, product_id, price_list_id, old_price, new_price, changed_by, change_type, reason, created_at)
            VALUES (:i, :c, :p, :l, :a, :v, :u, :t, :m, now())"""), hist)
    if tramos:
        await db.execute(text("""INSERT INTO sp_tiered_prices (id, company_id, price_list_id, product_id, min_qty, precio_unitario, moneda, activo) VALUES (:i, :c, :l, :p, :q, :v, 'PYG', :on)
            ON CONFLICT (id) DO UPDATE SET min_qty = EXCLUDED.min_qty, precio_unitario = EXCLUDED.precio_unitario, activo = EXCLUDED.activo, updated_at = now()"""), tramos)
    await db.commit()
    return {"cambiados": n, "bajo_costo": len(bajo)}


async def historial(db, c: str, product_id: str) -> list[dict]:
    r = await db.execute(text("""SELECT h.created_at AS fecha, l.nombre AS lista, h.old_price::int AS antes, h.new_price::int AS despues, h.reason AS motivo, u.nombre AS usuario
        FROM sp_price_change_history h LEFT JOIN price_lists l ON l.id = h.price_list_id LEFT JOIN users u ON u.id = h.changed_by
        WHERE h.company_id = :c AND h.product_id = CAST(:p AS uuid) ORDER BY h.created_at DESC LIMIT 100"""), {"c": c, "p": product_id})
    return [dict(x._mapping) for x in r.fetchall()]
