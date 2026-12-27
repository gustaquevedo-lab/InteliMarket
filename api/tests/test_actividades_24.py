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


def _escala(aid, pct, desde=1):
    return {"id": aid, "tipo": "escala", "producto_ids": ["p1", "p2"], "vigente_hasta": "2026-12-31",
            "saldo": Decimal("1000000"), "tramos": [{"desde": desde, "porcentaje": pct}]}


def test_solo_se_aplica_la_actividad_elegida():
    """En el legacy la elige el vendedor: son acuerdos con clientes puntuales. Aplicar sola la mejor habría regalado
    unos Gs 760 millones en diciembre de 2026."""
    acts = [_escala("general", 3), _escala("raizen", 12)]
    linea = {"product_id": "p1", "cantidad": Decimal("6"), "precio": Decimal("10000"), "costo": None}
    ninguna, general = evaluar([{**linea, "actividad_elegida": None}], acts), evaluar([{**linea, "actividad_elegida": "general"}], acts)
    assert (ninguna[0]["actividad_id"], ninguna[0]["valor"]) == (None, 0)
    assert (general[0]["actividad_id"], general[0]["descuento_unitario"]) == ("general", Decimal("300"))


def test_la_meta_solo_suma_lineas_con_esa_actividad():
    lineas = [
        {"product_id": "p1", "cantidad": Decimal("6"), "precio": Decimal("1000"), "actividad_elegida": "a"},
        {"product_id": "p2", "cantidad": Decimal("6"), "precio": Decimal("1000"), "actividad_elegida": None},
    ]
    assert evaluar(lineas, [_escala("a", 10, desde=10)])[0]["valor"] == 0
    assert evaluar(lineas, [_escala("a", 10, desde=6)])[0]["valor"] == 600


def test_bonificacion_repartida_como_en_facturas_reales():
    """MAESTRA 6+1 (factura 2994793): 711 por unidad. CAMPOBELO 35+1 (3002108): 479, acá 480 por redondear hacia arriba."""
    def act(cada):
        return {"id": "b", "tipo": "bonificacion", "producto_ids": ["p"], "vigente_hasta": "2026-12-31", "saldo": Decimal("9999999"),
                "valoriza": "descuento_repartido",
                "tramos": [{"desde": cada, "cada": cada, "bonifica": 1, "tope": None, "producto_bonificado_id": "p"}]}
    for cada, cant, precio, unitario in ((6, 6, 4263, 711), (35, 105, 16781, 480)):
        r = evaluar([{"product_id": "p", "cantidad": Decimal(cant), "precio": Decimal(precio), "costo": None}], [act(cada)])
        assert len(r) == 1
        assert (r[0]["descuento_unitario"], r[0]["valor"]) == (unitario, unitario * cant)
