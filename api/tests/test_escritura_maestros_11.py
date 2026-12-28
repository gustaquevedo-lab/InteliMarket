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
        asyncio.run(permisos.exigir_modulo(None, {**U, **extra}, metodo, ruta))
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


DEPOSITO = ("inventory:transfer", "orders:manage", "products:view", "purchases:receive", "viajes:operate")
CAJERO = ("customers:view", "reports:view", "ruta_caja:operate")


@pytest.mark.parametrize("ruta", [
    "/api/reports/export/financial", "/api/v1/financial/banks", "/api/v1/expenses", "/api/v1/checks", "/api/v1/integrated-finance/accounting/journal",
    "/api/v1/companies/1/accounts-receivable/aging", "/api/v1/credit-accounts", "/api/v1/cash-sessions", "/api/v1/gerencial/dashboard", "/api/v1/petty-cash-funds",
    "/api/v1/marketing-agent/dashboard",
])
def test_el_vendedor_no_mira_finanzas(monkeypatch, ruta):
    assert not _pasa(monkeypatch, "GET", ruta, VENDEDOR)
    assert not _pasa(monkeypatch, "GET", ruta, DEPOSITO)
    assert _pasa(monkeypatch, "GET", ruta, CAJERO)
    assert _pasa(monkeypatch, "GET", ruta, VENDEDOR, estricto=False)


@pytest.mark.parametrize("ruta", ["/api/v1/rbac/me/permissions", "/api/v1/fiscal/timbrados/1", "/api/v1/companies/1/suppliers", "/api/v1/companies/1/customers", "/api/v1/products/1/360",
                                  "/api/v1/distribuidora/viajes/mi-viaje-hoy", "/api/v1/inteliforce/reports/daily", "/api/v1/companies/1/sales-orders", "/api/v1/price-lists"])
def test_lo_que_el_vendedor_sigue_mirando(monkeypatch, ruta):
    assert _pasa(monkeypatch, "GET", ruta, VENDEDOR)


def test_el_deposito_mira_las_compras_que_recibe(monkeypatch):
    assert _pasa(monkeypatch, "GET", "/api/v1/companies/1/purchase-orders", DEPOSITO)
    assert not _pasa(monkeypatch, "GET", "/api/v1/companies/1/purchase-orders", VENDEDOR)


@pytest.mark.parametrize("nombre,texto", [("Administrador", "admin"), ("Caja y Tesorería", "tesoreria"), ("Contabilidad", "contador"), ("Créditos", "creditos"),
                                          ("Gerente Comercial", "gerente_comercial"), ("gerente_comercial", "gerente_comercial"), ("contador", "contador"), (None, "")])
def test_el_texto_del_rol_es_el_que_mira_el_resto(nombre, texto):
    from api.src.rbac.service import texto_de_rol
    assert texto_de_rol(nombre) == texto


def test_quien_firma_un_ajuste_no_necesita_poder_ajustar(monkeypatch):
    firma = "/api/v1/inventory/adjustments/x/approve-gerencia"
    assert _pasa(monkeypatch, "POST", firma, ("inventory:approve_gerencia",))
    assert not _pasa(monkeypatch, "POST", firma, VENDEDOR)
    assert not _pasa(monkeypatch, "POST", "/api/v1/inventory/adjustments", ("inventory:approve_gerencia",))
