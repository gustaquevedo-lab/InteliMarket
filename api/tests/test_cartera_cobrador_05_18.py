"""05-18: cartera por cobrador, vendedor o ruta y cambio de cobrador en lote."""
import uuid
from datetime import date
from types import SimpleNamespace as N
from unittest.mock import AsyncMock

import pytest

from api.src.accounts_receivable import cartera

HOY = date(2026, 12, 28)


def doc(grupo, cliente, saldo, vence):
    return {"grupo": grupo, "customer_id": cliente, "saldo": saldo, "vence": vence}


def test_resumir_suma_por_persona():
    r = cartera.resumir([doc("a", "1", 100, date(2026, 12, 27)), doc("a", "1", 50, HOY), doc("a", "2", 5, None), doc(None, "3", 7, date(2026, 1, 1))], HOY)
    assert r == {"a": {"documentos": 3, "clientes": 2, "saldo": 155, "vencido": 100}, None: {"documentos": 1, "clientes": 1, "saldo": 7, "vencido": 7}}


def base(personal=1, facturas=0, cheques=0):
    filas = lambda n: N(fetchall=lambda: [(uuid.uuid4(),) for _ in range(n)])
    return N(execute=AsyncMock(side_effect=[N(scalar=lambda: personal), filas(facturas), filas(cheques), N(rowcount=2)]), commit=AsyncMock(), rollback=AsyncMock())


@pytest.mark.asyncio
async def test_cambia_facturas_y_cheques():
    db = base(facturas=2, cheques=1)
    r = await cartera.cambiar_cobrador(db, "c", [uuid.uuid4() for _ in range(3)], uuid.uuid4(), True)
    assert r == {"documentos": 3, "clientes": 2}
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("db, error", [(base(personal=None), "personal activo"), (base(facturas=1), "ya no existe")])
async def test_no_cambia_a_medias(db, error):
    with pytest.raises(ValueError, match=error):
        await cartera.cambiar_cobrador(db, "c", [uuid.uuid4(), uuid.uuid4()], uuid.uuid4(), False)
    db.commit.assert_not_awaited()
