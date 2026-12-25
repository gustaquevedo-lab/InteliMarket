"""Políticas de lista de precios de Casa Gonzalito (regla 11-02).

En el legacy, ``clientes.LISTA`` NO significa "Precio N", sino una política:
  0  -> Lista de Todos (base Precio 1)
  1  -> Precio 1
  2  -> Precios 4 y 5 (base Precio 4)
  3  -> Busca mejor precio (base Precio 3)
  5  -> Micro Estoquista (precios 6 y 7; base Precio 6)
  8  -> Precio 7
  10 -> Solo venta a Costo Para Supermix (sin lista de venta)
"""

from decimal import Decimal
from typing import Mapping, Optional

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
    """Resuelve el precio unitario según la política de precios del cliente.

    - Política 10 (Supermix): devuelve ``costo`` si es positivo.
    - Políticas con rango (2 -> pl4/pl5, 5 -> pl6/pl7): devuelve el menor precio
      positivo dentro de los niveles permitidos.
    - Resto (0/1 -> pl1, 3 -> pl3, 8 -> pl7): devuelve ese nivel; si falta o es 0,
      cae a ``pl1`` si existe y es positivo.
    """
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
