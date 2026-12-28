import asyncio
import sys
from datetime import date

import pytest
from fastapi import HTTPException

import api.src.reports.router  # noqa: F401

router = sys.modules["api.src.reports.router"]


def _rango(monkeypatch, estricto, desde, hasta):
    async def regla(*a):
        return estricto
    monkeypatch.setattr(router, "regla_empresa", regla)
    return asyncio.run(router._rango_fiscal(None, "x", desde, hasta))


def test_sin_fechas_es_el_mes_y_nunca_mas_de_un_anio(monkeypatch):
    assert _rango(monkeypatch, True, None, None) == (date.today().replace(day=1), date.today())
    assert _rango(monkeypatch, True, None, date(2026, 11, 30)) == (date(2026, 11, 1), date(2026, 11, 30))
    assert _rango(monkeypatch, True, date(2026, 1, 1), date(2026, 12, 31)) == (date(2026, 1, 1), date(2026, 12, 31))
    with pytest.raises(HTTPException):
        _rango(monkeypatch, True, date(2020, 1, 1), date(2026, 12, 31))
    assert _rango(monkeypatch, False, None, None) == (None, None)  # las demás empresas, como estaban
