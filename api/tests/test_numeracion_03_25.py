from api.src.reports.service import numeracion_usada


def _r(numero, fecha, total, tipo="Factura"):
    return {"tipo_comprobante_label": tipo, "numero_comprobante": numero, "fecha_emision": fecha, "exenta": 0,
            "gravada_5": 0, "iva_5": 0, "gravada_10": total - total // 11, "iva_10": total // 11, "total": total}


def test_un_renglon_por_dia_y_otro_cuando_la_numeracion_salta():
    r = numeracion_usada([
        _r("001-001-0000011", "02/11/2026", 1100), _r("001-001-0000010", "02/11/2026", 1100),
        _r("001-001-0000014", "02/11/2026", 2200), _r("001-001-0000015", "03/11/2026", 1100),
        _r("001-001-0000003", "03/11/2026", -1100, "Nota de Crédito")])
    f = [(x["fecha"], x["tipo"], x["desde"][-2:], x["hasta"][-2:], x["cantidad"], x["salto"], x["total"]) for x in r]
    assert f == [("02/11/2026", "Factura", "10", "11", 2, 0, 2200), ("02/11/2026", "Factura", "14", "14", 1, 2, 2200),
                 ("03/11/2026", "Factura", "15", "15", 1, 0, 1100), ("03/11/2026", "Nota de Crédito", "03", "03", 1, 0, -1100)]


def test_numero_sin_formato_fiscal_no_rompe():
    assert numeracion_usada([_r("20261228-000-000001", "28/12/2026", 1100), _r("X", "28/12/2026", 1100)])[0]["cantidad"] >= 1


def test_un_numero_usado_otro_dia_no_falta():
    r = numeracion_usada([_r("001-001-0000010", "02/11/2026", 1100), _r("001-001-0000012", "02/11/2026", 1100),
                          _r("001-001-0000011", "05/11/2026", 1100)])
    assert [x["salto"] for x in r] == [0, 0, 0]
