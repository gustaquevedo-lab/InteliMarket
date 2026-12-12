"""Pruebas unitarias para el fallback de cliente de marketing desde cupones."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.src.cupones.service import (
    CONSUMIDOR_FINAL_ID,
    reconciliar_cupones_pendientes_venta,
    vincular_cupon_a_venta_y_cliente,
)
from api.src.customer360.service import _effective_customer_id_expr
from api.src.customers.models import Customer
from api.src.sales.models import Sale


def _mock_scalar_result(value):
    res = MagicMock()
    res.scalars.return_value.first.return_value = value
    res.scalars.return_value.all.return_value = [value] if value is not None else []
    return res


@pytest.mark.asyncio
async def test_cupon_atribuye_marketing_sin_pisar_consumidor_final():
    company_id = uuid.uuid4()
    existing_cust = Customer(
        id=uuid.uuid4(),
        company_id=company_id,
        razon_social="JUAN PEREZ",
        ci="1234567",
        ruc="1234567",
        telefono=None,
        ciudad=None,
        direccion=None,
    )
    sale = Sale(
        id=uuid.uuid4(),
        company_id=company_id,
        customer_id=CONSUMIDOR_FINAL_ID,
        marketing_customer_id=None,
        identificacion_origen=None,
        numero="001-002-0000100",
        tipo_comprobante="ticket",
        subtotal=50000,
        total=50000,
    )

    db = AsyncMock()
    db.execute.return_value = _mock_scalar_result(existing_cust)

    cust = await vincular_cupon_a_venta_y_cliente(
        db,
        company_id,
        sale,
        documento="1.234.567",
        nombre="JUAN PEREZ",
        telefono="+595981112233",
        ciudad="Pedro Juan Caballero",
        direccion="Av. Dr. Francia 123",
    )

    assert cust is existing_cust
    # Fiscal intacto
    assert sale.customer_id == CONSUMIDOR_FINAL_ID
    # Atribucion marketing aplicada
    assert sale.marketing_customer_id == existing_cust.id
    assert sale.identificacion_origen == "cupon_fallback"
    # Enriquecimiento de contacto faltante sin pisar razon_social
    assert existing_cust.telefono == "+595981112233"
    assert existing_cust.ciudad == "Pedro Juan Caballero"
    assert existing_cust.direccion == "Av. Dr. Francia 123"
    assert existing_cust.razon_social == "JUAN PEREZ"


@pytest.mark.asyncio
async def test_factura_nominada_impera_sobre_cupon():
    company_id = uuid.uuid4()
    factura_cust_id = uuid.uuid4()
    factura_cust = Customer(
        id=factura_cust_id,
        company_id=company_id,
        razon_social="EMPRESA S.A.",
        ruc="80012345-6",
        ci=None,
    )
    cupon_cust = Customer(
        id=uuid.uuid4(),
        company_id=company_id,
        razon_social="CHOFER EMPLEADO",
        ci="9876543",
        ruc="9876543",
    )
    sale = Sale(
        id=uuid.uuid4(),
        company_id=company_id,
        customer_id=factura_cust_id,
        marketing_customer_id=None,
        identificacion_origen=None,
        numero="001-002-0000101",
        tipo_comprobante="factura",
        subtotal=150000,
        total=150000,
    )

    db = AsyncMock()
    db.execute.return_value = _mock_scalar_result(cupon_cust)
    db.get.return_value = factura_cust

    await vincular_cupon_a_venta_y_cliente(
        db,
        company_id,
        sale,
        documento="9876543",
        nombre="CHOFER EMPLEADO",
    )

    assert sale.customer_id == factura_cust_id
    assert sale.marketing_customer_id is None
    assert sale.identificacion_origen is None


@pytest.mark.asyncio
async def test_reconciliar_cupon_offline_al_llegar_venta():
    company_id = uuid.uuid4()
    cupon_cust = Customer(
        id=uuid.uuid4(),
        company_id=company_id,
        razon_social="MARIA GOMEZ",
        ci="4567890",
        ruc="4567890",
        telefono="+595971000111",
    )
    ticket = SimpleNamespace(
        id=uuid.uuid4(),
        sale_id=None,
        sincronizado=False,
        nro_ticket="001-002-0000999",
        cliente=SimpleNamespace(
            documento="4567890",
            nombre="MARIA GOMEZ",
            telefono="+595971000111",
            direccion=None,
            ciudad="PJC",
        ),
    )
    sale = Sale(
        id=uuid.uuid4(),
        company_id=company_id,
        customer_id=CONSUMIDOR_FINAL_ID,
        marketing_customer_id=None,
        identificacion_origen=None,
        numero="001-002-0000999",
        tipo_comprobante="ticket",
        subtotal=80000,
        total=80000,
    )

    db = AsyncMock()
    # 1ra llamada: buscar tickets pendientes; 2da llamada: buscar Customer en vincular_cupon_a_venta_y_cliente
    db.execute.side_effect = [
        _mock_scalar_result(ticket),
        _mock_scalar_result(cupon_cust),
    ]

    linked = await reconciliar_cupones_pendientes_venta(db, sale)

    assert linked == 1
    assert ticket.sale_id == sale.id
    assert ticket.sincronizado is True
    assert sale.customer_id == CONSUMIDOR_FINAL_ID
    assert sale.marketing_customer_id == cupon_cust.id
    assert sale.identificacion_origen == "cupon_fallback"


def test_effective_customer_id_expr_compila_coalesce_nullif():
    compiled = str(_effective_customer_id_expr())
    assert "coalesce" in compiled.lower()
    assert "nullif" in compiled.lower()
    assert "marketing_customer_id" in compiled
