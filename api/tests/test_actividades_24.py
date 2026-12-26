"""Unit tests for Task 2.4: Actividades (rules 08-12..08-20)."""
from __future__ import annotations

from decimal import Decimal

from api.src.actividades.engine import evaluar


def test_bonificacion_descuento_repartido_prorates_discount():
    # Regla 08-13: cada 10 unidades bonifica 1; valoriza='descuento_repartido' reparte el descuento
    lineas = [
        {"product_id": "p1", "cantidad": Decimal("6"), "precio": Decimal("10000"), "costo": Decimal("7000")},
        {"product_id": "p2", "cantidad": Decimal("4"), "precio": Decimal("10000"), "costo": Decimal("7000")},
    ]
    actividades = [{
        "id": "act-1",
        "tipo": "bonificacion",
        "producto_ids": ["p1", "p2"],
        "vigente_hasta": "2026-12-31",
        "saldo": Decimal("100000"),
        "valoriza": "descuento_repartido",
        "tramos": [{"desde": 10, "cada": 10, "bonifica": 1, "producto_bonificado_id": "p1"}],
    }]
    res = evaluar(lineas, actividades)
    # No agrega línea gratis; reparte Gs 10.000 entre p1 (60% = 6000) y p2 (40% = 4000)
    assert len(res) == 2
    assert all(not r["bonificada"] for r in res)
    assert res[0]["actividad_id"] == "act-1"
    assert res[0]["valor"] == Decimal("6000")
    assert res[1]["valor"] == Decimal("4000")
