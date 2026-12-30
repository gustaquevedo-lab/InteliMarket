"""Cantidades de mercadería: hasta tres decimales (2,5 kg). La plata va aparte, en `money.py`, siempre entera.

Una cantidad entera vuelve como `int` y una con fracción como `Decimal`: lo que se vende por unidad se ve y se calcula igual que siempre."""
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import Numeric
from sqlalchemy.types import TypeDecorator

MILESIMA = Decimal("0.001")


def a_cantidad(x) -> int | Decimal:
    d = Decimal(str(x or 0)).quantize(MILESIMA, ROUND_HALF_UP)
    return int(d) if d == d.to_integral_value() else d.normalize()


def de_bultos(bultos, por_bulto) -> int | Decimal:
    """Unidades de una compra en bultos: 1,917 cajas de 12 son 23, no 23,004. De a uno (o por kilo) queda como viene."""
    b, n = Decimal(str(bultos or 0)), Decimal(str(por_bulto or 1))
    q = b * n
    if n == 1:
        return a_cantidad(q)
    entero = q.to_integral_value(ROUND_HALF_UP)
    return int(entero) if entero and abs(q - entero) <= (abs(b) + n) * MILESIMA / 2 else a_cantidad(q)


class Cantidad(TypeDecorator):
    """Columna numeric(15,3) que entrega `a_cantidad`."""
    impl = Numeric(15, 3)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else Decimal(str(value)).quantize(MILESIMA, ROUND_HALF_UP)

    def process_result_value(self, value, dialect):
        return None if value is None else a_cantidad(value)
