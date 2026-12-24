from datetime import date, datetime, timezone
from io import BytesIO

from openpyxl import load_workbook

from api.src.inventory.export_service import export_kardex_excel
from api.src.inventory.pdf_reports import _fmt_dt_py, _fmt_qty, generate_kardex_pdf
from api.src.inventory.service import (
    _build_kardex_tipo_clause,
    _parse_kardex_asuncion_bounds,
    _parse_kardex_product_ids,
)


def test_kardex_helpers_and_timezone_bounds():
    u1 = "11111111-1111-1111-1111-111111111111"
    u2 = "22222222-2222-2222-2222-222222222222"
    pids = _parse_kardex_product_ids(product_id=u1, product_ids=f"{u1},{u2}")
    assert [str(x) for x in pids] == [u1, u2]

    start_dt, end_dt = _parse_kardex_asuncion_bounds("2026-12-24", "2026-12-24")
    assert start_dt is not None and end_dt is not None
    assert start_dt.tzinfo is not None
    assert (end_dt - start_dt).total_seconds() == 86400
    # 2026-12-24 00:00 UTC equivale a 23/12/2026 21:00 en Asunción (UTC-3)
    utc_ts = datetime(2026, 12, 24, 0, 20, tzinfo=timezone.utc)
    assert utc_ts < start_dt
    assert _fmt_dt_py(utc_ts) == "23/12/2026 21:20"

    assert _fmt_qty(-0.768, signed=True) == "-0,768"
    assert _fmt_qty(24.0, signed=True) == "+24"
    assert _fmt_qty(153309.615, signed=True) == "+153.309,615"

    params = {}
    clause_v = _build_kardex_tipo_clause("VENTAS", "im", params)
    assert "im.tipo IN" in (clause_v or "")
    assert "salida_venta" in params.values()

    params2 = {}
    assert _build_kardex_tipo_clause("SALIDA", "sub", params2) == "sub.cantidad < 0"


def test_kardex_pdf_and_excel_modes():
    company = {
        "nombre_fantasia": "Extra Supermercado Mayorista",
        "razon_social": "GRUPO SANTA TERESA E.A.S.",
        "ruc": "80150377-9",
    }
    movs_general = [
        {
            "id": "m1",
            "product_id": "11111111-1111-1111-1111-111111111111",
            "product_nombre": "SALCHICHA P/ KG (6)",
            "product_sku": "120177",
            "product_unidad": "KG",
            "warehouse_nombre": "DEPÓSITO CENTRAL",
            "tipo": "salida_venta",
            "cantidad": -0.768,
            "saldo_acumulado": None,
            "costo_unitario": 8377,
            "user_nombre": "TOMASA",
            "motivo": "Ticket POS #9012",
            "created_at": datetime(2026, 12, 24, 14, 6, tzinfo=timezone.utc),
        }
    ]
    summary_general = {
        "modo": "general",
        "total_movimientos": 1,
        "productos_con_movimiento": 1,
        "total_entradas": 0.0,
        "total_salidas": -0.768,
        "neto_periodo": -0.768,
        "productos_detalle": [],
    }
    pdf_gen = generate_kardex_pdf(company, movs_general, date(2026, 12, 24), date(2026, 12, 24), "Admin", summary=summary_general)
    assert pdf_gen.startswith(b"%PDF-")

    xlsx_gen = export_kardex_excel(movs_general, date(2026, 12, 24), date(2026, 12, 24), summary=summary_general)
    wb_gen = load_workbook(BytesIO(xlsx_gen))
    ws_gen = wb_gen.active
    # En modo general el saldo acumulado debe ser '—' y nunca un 0 falso, y la salida debe preservar -0.768
    assert ws_gen.cell(row=8, column=8).value == -0.768
    assert ws_gen.cell(row=8, column=9).value == "—"

    movs_prod = [
        {
            **movs_general[0],
            "saldo_acumulado": 19.232,
        }
    ]
    summary_prod = {
        "modo": "producto",
        "tiene_subfiltro": False,
        "total_movimientos": 1,
        "productos_con_movimiento": 1,
        "total_entradas": 0.0,
        "total_salidas": -0.768,
        "movimientos_entrada": 0,
        "movimientos_salida": 1,
        "neto_periodo": -0.768,
        "saldo_inicial": 20.0,
        "saldo_final": 19.232,
        "stock_actual": 19.232,
        "productos_detalle": [
            {
                "id": "11111111-1111-1111-1111-111111111111",
                "sku": "120177",
                "nombre": "SALCHICHA P/ KG (6)",
                "unidad_medida": "KG",
                "saldo_inicial": 20.0,
                "entradas": 0.0,
                "salidas": -0.768,
                "neto": -0.768,
                "saldo_final": 19.232,
                "stock_actual": 19.232,
            }
        ],
    }
    pdf_prod = generate_kardex_pdf(company, movs_prod, date(2026, 12, 24), date(2026, 12, 24), "Admin", summary=summary_prod)
    assert pdf_prod.startswith(b"%PDF-")

    xlsx_prod = export_kardex_excel(movs_prod, date(2026, 12, 24), date(2026, 12, 24), summary=summary_prod)
    wb_prod = load_workbook(BytesIO(xlsx_prod))
    ws_prod = wb_prod.active
    assert "120177" in str(ws_prod.cell(row=1, column=1).value)
    assert ws_prod.cell(row=8, column=9).value == 19.232
