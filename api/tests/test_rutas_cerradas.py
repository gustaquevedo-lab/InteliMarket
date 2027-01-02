"""Toda ruta exige sesión salvo las de RUTAS_PUBLICAS (auth/guard.py).

Si este archivo falla por una ruta nueva: agregale Depends(require_auth). Solo
si DEBE ser pública, sumala a RUTAS_PUBLICAS con el motivo.
"""

import re

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from api.src.auth.guard import RUTAS_PUBLICAS, tiene_auth_propia
from api.src.main import app


def _rutas(routes, prefix=""):
    for r in routes:
        if hasattr(r, "original_router"):
            yield from _rutas(r.original_router.routes, prefix + r.include_context.prefix)
        elif isinstance(r, APIRoute):
            yield prefix + r.path, r


# (método, path declarado, URL real, ruta)
TODAS = [(m, r.path, url, r) for url, r in _rutas(app.routes) for m in r.methods]
CERRADAS = [(m, url) for m, p, url, r in TODAS if (m, p) not in RUTAS_PUBLICAS and not tiene_auth_propia(r)]


@pytest.fixture(scope="module")
def http():
    return TestClient(app, raise_server_exceptions=False)


def test_cada_publica_es_un_unico_endpoint():
    for publica in RUTAS_PUBLICAS:
        assert len({r.endpoint for m, p, _, r in TODAS if (m, p) == publica}) == 1, publica


@pytest.mark.parametrize("metodo,path", sorted(CERRADAS))
def test_ruta_sin_auth_propia_rechaza_anonimo(http, metodo, path):
    url = re.sub(r"\{[^}]+\}", "00000000-0000-0000-0000-000000000000", path)
    assert http.request(metodo, url).status_code == 401


@pytest.mark.parametrize("metodo,path", [
    ("POST", "/api/v1/auth/register"),
    ("GET", "/api/public/wa/chat/{phone}"),
    ("POST", "/api/v1/price-lists/audit-apply"),
    ("POST", "/api/v1/products-tool/assign"),
    ("GET", "/api/v1/companies/{company_id}/accounts-receivable"),
    ("GET", "/api/v1/integrated-finance/dashboard"),
    ("POST", "/api/v1/bancard/webhook"),
])
def test_rutas_criticas_no_son_publicas(metodo, path):
    rutas = [(m, p, r) for m, p, url, r in TODAS if (m, url) == (metodo, path)]
    assert rutas
    assert all((m, p) not in RUTAS_PUBLICAS for m, p, _ in rutas)


def test_registro_anonimo_rechazado(http):
    cuerpo = {"email": "x@x.test", "password": "x" * 12, "nombre": "x", "tenant_nombre": "x"}
    assert http.post("/api/v1/auth/register", json=cuerpo).status_code == 401


def test_token_invalido_no_abre(http):
    r = http.get("/api/v1/products-tool/unassigned", headers={"Authorization": "Bearer basura"})
    assert r.status_code == 401


def test_publicas_siguen_abiertas(http):
    assert http.get("/api/health").status_code == 200
    assert http.get("/api/v1/receipts/qr", params={"data": "x"}).status_code == 200
