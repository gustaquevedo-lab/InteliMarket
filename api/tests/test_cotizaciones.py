"""La cotización toma empresa y usuario de la sesión y muestra el cliente; el plazo de crédito tiene límites."""
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from api.src.credit_accounts.schemas import CreditAccountUpdate
from api.src.quotes import router, service
from api.src.quotes.schemas import QuoteCreate


@pytest.mark.asyncio
async def test_empresa_y_usuario_salen_de_la_sesion():
    body = QuoteCreate(customer_id=uuid.uuid4(), items=[])
    user = {"id": uuid.uuid4(), "company_id": uuid.uuid4()}
    with patch.object(service, "create_quote", AsyncMock()) as crear:
        await router.create_quote(body, db=None, user=user)
    enviado = crear.await_args.args[1]
    assert (enviado.company_id, enviado.user_id) == (user["company_id"], user["id"])


@pytest.mark.asyncio
async def test_lista_con_nombre_del_cliente():
    cid = uuid.uuid4()
    filas = MagicMock(); filas.all.return_value = [(cid, "CLIENTE SA", "80000000-1")]
    q = SimpleNamespace(customer_id=cid)
    await service._con_cliente(SimpleNamespace(execute=AsyncMock(return_value=filas)), [q])
    assert q.customer == {"razon_social": "CLIENTE SA", "ruc": "80000000-1"}


@pytest.mark.parametrize("dias", [0, -5, 366])
def test_plazo_fuera_de_rango(dias):
    with pytest.raises(ValidationError):
        CreditAccountUpdate(dias_plazo=dias)
