"""11-10: que permiso pide cada modulo para escribir, y que solo rige en empresas con control estricto."""
import asyncio
import uuid

import pytest
from fastapi import HTTPException

from api.src.sales_orders import permisos

U = {"id": str(uuid.uuid4()), "tenant_id": str(uuid.uuid4()), "company_id": str(uuid.uuid4())}


def _pasa(monkeypatch, metodo, ruta, propios=(), estricto=True, **extra):
    async def regla(*a):
        return estricto

    async def efectivos(*a):
        return list(propios)

    monkeypatch.setattr(permisos, "regla_empresa", regla)
    monkeypatch.setattr(permisos, "get_effective_permissions", efectivos)
    try:
        asyncio.run(permisos.exigir_escritura(None, {**U, **extra}, metodo, ruta))
    except HTTPException as e:
        assert e.status_code == 403
        return False
    return True


VENDEDOR = ("customers:view", "orders:create", "products:view")


@pytest.mark.parametrize("ruta", [
    "/api/v1/warehouses", "/v1/warehouses/1", "/api/v1/companies/1/currencies/init", "/api/v1/suppliers/1/evaluate", "/api/v1/purchase-orders",
    "/api/v1/imports/customers", "/api/v1/promotions", "/api/v1/expenses", "/api/v1/financial/banks", "/api/v1/integrated-finance/accounting/entries",
    "/api/v1/companies/1/accounts-receivable/payments", "/api/v1/checks/1/status", "/api/v1/supplier-portal/admin/users", "/api/v1/inventory/adjustments",
])
def test_el_vendedor_no_escribe(monkeypatch, ruta):
    assert not _pasa(monkeypatch, "POST", ruta, VENDEDOR)
    assert _pasa(monkeypatch, "GET", ruta, VENDEDOR)
    assert _pasa(monkeypatch, "POST", ruta, VENDEDOR, estricto=False)
    assert _pasa(monkeypatch, "POST", ruta, is_superadmin=True)


@pytest.mark.parametrize("ruta", ["/api/v1/inteliforce/orders", "/api/v1/inteliforce/visits", "/api/v1/promotions/calculate", "/api/v1/supplier-portal/orders/1/confirm",
                                  "/api/v1/intelientregas/routes/1/start", "/api/v1/sales-orders"])
def test_lo_que_no_se_toca(monkeypatch, ruta):
    assert _pasa(monkeypatch, "POST", ruta, VENDEDOR)


def test_cada_rol_escribe_lo_suyo(monkeypatch):
    assert _pasa(monkeypatch, "POST", "/api/v1/purchase-orders", ["purchases:create"])
    assert _pasa(monkeypatch, "POST", "/api/v1/expenses", ["ruta_caja:deposit"])
    assert not _pasa(monkeypatch, "POST", "/api/v1/integrated-finance/accounting/periods", ["ruta_caja:deposit"])
