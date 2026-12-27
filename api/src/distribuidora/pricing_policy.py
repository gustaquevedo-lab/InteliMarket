"""Políticas de lista de precios y escalas por cantidad de Casa Gonzalito (reglas 11-02, 01-03, 01-04).

En el legacy, ``clientes.LISTA`` NO significa "Precio N", sino una política:
  0  -> Lista de Todos (base Precio 1 + tramos CANTIDAD2/3)
  1  -> Precio 1
  2  -> Precios 4 y 5 (base Precio 4 + tramo CANTIDAD5 -> Precio 5)
  3  -> Busca mejor precio (base Precio 3)
  5  -> Micro Estoquista (precios 6 y 7; base Precio 6)
  8  -> Precio 7
  10 -> Solo venta a Costo Para Supermix (sin lista de venta)
"""

from decimal import Decimal
from typing import Mapping, Optional
from uuid import UUID

from api.src.common.money import gs

POLICY_TO_BASE_SLUG: dict[int, Optional[str]] = {
    0: "pl1",
    1: "pl1",
    2: "pl4",
    3: "pl3",
    5: "pl6",
    8: "pl7",
    10: None,
}

POLICY_ALLOWED_SLUGS: dict[int, tuple[str, ...]] = {
    0: ("pl1",),
    1: ("pl1",),
    2: ("pl4", "pl5"),
    3: ("pl3",),
    5: ("pl6", "pl7"),
    8: ("pl7",),
    10: (),
}

POLICY_LABELS: dict[int, str] = {
    0: "Lista de Todos",
    1: "Precio 1",
    2: "Precios 4 y 5",
    3: "Busca mejor precio",
    5: "Micro Estoquista (precios 6 y 7)",
    8: "Precio 7",
    10: "Solo venta a costo (Supermix)",
}

NAME_TO_SLUG: dict[str, str] = {
    "Precio 1": "pl1",
    "Precio 2": "pl2",
    "Precio 3": "pl3",
    "Precio 4": "pl4",
    "Precio 5": "pl5",
    "Precio 6": "pl6",
    "Precio 7": "pl7",
}


def policy_base_slug(lista: Optional[int]) -> Optional[str]:
    """Devuelve el slug de la lista de precios base para un valor de clientes.LISTA."""
    if lista is None:
        return "pl1"
    try:
        code = int(lista)
    except (TypeError, ValueError):
        return "pl1"
    return POLICY_TO_BASE_SLUG.get(code, "pl1")


def resolve_policy_price(
    policy: Optional[int],
    prices_by_slug: Mapping[str, Decimal | int | float],
    costo: Optional[Decimal | int | float] = None,
) -> Optional[Decimal]:
    """Resuelve el precio unitario base según la política de precios del cliente."""
    code = 0 if policy is None else int(policy)
    if code == 10:
        if costo is not None:
            c = Decimal(str(costo))
            if c > 0:
                return c
        return None

    allowed = POLICY_ALLOWED_SLUGS.get(code, ("pl1",))
    candidates = []
    for slug in allowed:
        val = prices_by_slug.get(slug)
        if val is not None:
            d = Decimal(str(val))
            if d > 0:
                candidates.append(d)
    if candidates:
        return min(candidates)

    p1 = prices_by_slug.get("pl1")
    if p1 is not None:
        d1 = Decimal(str(p1))
        if d1 > 0:
            return d1
    return None


def _best_tier_price(
    tiers: list[tuple[int, Decimal | int | float]] | None,
    cantidad: Decimal | int | float,
) -> Optional[Decimal]:
    if not tiers:
        return None
    qty = Decimal(str(cantidad or 0))
    qualifying = [
        (int(min_qty), Decimal(str(price)))
        for min_qty, price in tiers
        if min_qty is not None and qty >= Decimal(str(min_qty)) and price is not None and Decimal(str(price)) > 0
    ]
    if not qualifying:
        return None
    # Elegir el umbral más alto alcanzado (si hay empate, menor precio)
    qualifying.sort(key=lambda t: (t[0], -t[1]))
    return qualifying[-1][1]


def resolve_policy_price_with_tiers(
    policy: Optional[int],
    cantidad: Decimal | int | float,
    prices_by_slug: Mapping[str, Decimal | int | float],
    tiers_by_slug: Optional[Mapping[str, list[tuple[int, Decimal | int | float]]]] = None,
    costo: Optional[Decimal | int | float] = None,
) -> Optional[Decimal]:
    """Resuelve precio por política de cliente aplicando escala por cantidad (01-03, 01-04).

    - Política 10 (Supermix): costo si es positivo.
    - Política 0 o 1: ``pl1``, aplicando tramo de ``tiers_by_slug['pl1']`` si ``cantidad >= min_qty``.
      Si ``pl1`` falta o es 0 y ``costo > 0``, usa ``gs(costo * 1.1)`` (regla 01-04).
    - Política 2: ``pl4``, aplicando tramo de ``tiers_by_slug['pl4']`` (``CANTIDAD5 -> P5``);
      si falta ``pl4``, cae a ``pl5`` y luego ``pl1``.
    - Política 3: ``pl3`` (fallback ``pl1``).
    - Política 5: ``pl6`` (fallback ``pl7``, luego ``pl1``).
    - Política 8: ``pl7`` (fallback ``pl1``).
    """
    code = 0 if policy is None else int(policy)
    tiers_map = tiers_by_slug or {}

    if code == 10:
        if costo is not None and Decimal(str(costo)) > 0:
            return Decimal(str(costo))
        return None

    def _pos(slug: str) -> Optional[Decimal]:
        v = prices_by_slug.get(slug)
        if v is None:
            return None
        d = Decimal(str(v))
        return d if d > 0 else None

    if code in (0, 1):
        base = _pos("pl1")
        tier = _best_tier_price(tiers_map.get("pl1"), cantidad)
        if tier is not None:
            return tier
        if base is not None:
            return base
        if costo is not None and Decimal(str(costo)) > 0:
            return gs(Decimal(str(costo)) * Decimal("1.1"))
        return None

    if code == 2:
        tier = _best_tier_price(tiers_map.get("pl4"), cantidad)
        if tier is not None:
            return tier
        return _pos("pl4") or _pos("pl5") or _pos("pl1")

    if code == 3:
        return _pos("pl3") or _pos("pl1")

    if code == 5:
        return _pos("pl6") or _pos("pl7") or _pos("pl1")

    if code == 8:
        return _pos("pl7") or _pos("pl1")

    return _pos("pl1")


def _precio_lista(policy, cantidad, precios, tramos, costo, precio_venta) -> Optional[Decimal]:
    """Precio de lista entero para esa cantidad, sin el especial del cliente."""
    price = resolve_policy_price_with_tiers(policy, cantidad, precios, tramos, costo)
    if price is None and precio_venta is not None and Decimal(str(precio_venta)) > 0:
        price = Decimal(str(precio_venta))
    return gs(price) if price is not None and price > 0 else None


def escala_de_precios(policy, precios, tramos, costo, precio_venta) -> list[tuple[int, Decimal]]:
    """[(desde, precio)] ascendente: lo que cobra esa política según la cantidad. Es lo que se lleva el celular (01-27)."""
    cortes = sorted({0} | {int(q) for lista in (tramos or {}).values() for q, _ in lista if q and q > 0})
    out: list[tuple[int, Decimal]] = []
    for desde in cortes:
        precio = _precio_lista(policy, desde, precios, tramos, costo, precio_venta)
        if precio is not None and (not out or out[-1][1] != precio):
            out.append((desde, precio))
    return out


async def cargar_precios(db, company_id: UUID, product_ids: list) -> tuple[dict, dict, dict]:
    """(precios por lista, tramos por lista, (costo, precio_venta)) de cada producto."""
    from sqlalchemy import select, text
    from api.src.price_lists.models import PriceList, PriceListItem
    from api.src.products.models import Product

    pl_rows = (await db.execute(
        select(PriceList.id, PriceList.nombre).where(PriceList.company_id == company_id)
    )).all()
    pl_id_to_slug = {row[0]: NAME_TO_SLUG[row[1]] for row in pl_rows if row[1] in NAME_TO_SLUG}

    prices_by_prod: dict[UUID, dict[str, Decimal]] = {}
    tiers_by_prod: dict[UUID, dict[str, list[tuple[int, Decimal]]]] = {}
    if pl_id_to_slug:
        pli_rows = (await db.execute(
            select(PriceListItem.price_list_id, PriceListItem.product_id, PriceListItem.precio)
            .where(
                PriceListItem.price_list_id.in_(list(pl_id_to_slug.keys())),
                PriceListItem.product_id.in_(product_ids),
                PriceListItem.activo == True,
            )
        )).all()
        for plid, pid, precio in pli_rows:
            slug = pl_id_to_slug.get(plid)
            if slug and precio is not None:
                prices_by_prod.setdefault(pid, {})[slug] = Decimal(str(precio))

        tier_res = await db.execute(
            text(
                "SELECT price_list_id, product_id, min_qty, precio_unitario "
                "FROM sp_tiered_prices "
                "WHERE company_id = :cid AND activo = true AND product_id = ANY(:pids)"
            ),
            {"cid": company_id, "pids": product_ids},
        )
        for plid, pid, min_qty, precio_u in tier_res.fetchall():
            slug = pl_id_to_slug.get(plid)
            if slug and min_qty is not None and precio_u is not None:
                tiers_by_prod.setdefault(pid, {}).setdefault(slug, []).append(
                    (int(min_qty), Decimal(str(precio_u)))
                )

    prod_rows = (await db.execute(
        select(Product.id, Product.costo_promedio, Product.precio_venta)
        .where(Product.company_id == company_id, Product.id.in_(product_ids))
    )).all()
    return prices_by_prod, tiers_by_prod, {pid: (costo, pv) for pid, costo, pv in prod_rows}


async def resolve_customer_product_prices(
    db,
    company_id,
    customer_id,
    qty_by_product: Mapping[UUID, Decimal],
) -> dict[UUID, Decimal]:
    """Resuelve precios unitarios en servidor (enteros Gs. hacia arriba) para una lista de productos."""
    if not qty_by_product:
        return {}

    from sqlalchemy import select
    from api.src.customers.models import Customer
    from api.src.distribuidora.precios_especiales import aplicar, porcentajes

    product_ids = list(qty_by_product.keys())
    c_uuid = UUID(str(company_id)) if not isinstance(company_id, UUID) else company_id

    policy = 0
    if customer_id is not None:
        cust_uuid = UUID(str(customer_id)) if not isinstance(customer_id, UUID) else customer_id
        raw_pol = (await db.execute(
            select(Customer.precio_politica).where(Customer.id == cust_uuid)
        )).scalar_one_or_none()
        policy = int(raw_pol) if raw_pol is not None else 0

    precios, tramos, info = await cargar_precios(db, c_uuid, product_ids)
    especiales = await porcentajes(db, c_uuid, customer_id, product_ids) if customer_id is not None else {}

    resolved: dict[UUID, Decimal] = {}
    for pid, qty in qty_by_product.items():
        costo, pv = info.get(pid, (None, None))
        price = _precio_lista(policy, qty, precios.get(pid, {}), tramos.get(pid, {}), costo, pv)
        if price is not None:
            resolved[pid] = aplicar(price, especiales.get(pid))
    return resolved
