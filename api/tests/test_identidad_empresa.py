"""Los documentos impresos o exportados llevan solo los datos de la empresa del usuario."""
import asyncio
import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from reportlab.pdfgen.textobject import PDFTextObject

from api.src.accounts_receivable import pdf_reports as ar
from api.src.caja import pdf_reports as caja
from api.src.common.company import con_empresa, datos_empresa, ruta_logo
from api.src.financial import payment_order_pdf as pagos
from api.src.integrated_finance import pdf_reports as fin
from api.src.petty_cash import expense_pdf, pdf_reports as gastos
from api.src.promotions import pdf_reports as promos
from api.src.purchases import pdf_reports as compras
from api.src.receipts.pdf_service import generate_receipt_pdf
from api.src.reports import export_service, pdf_reports as informes
from api.src.whatsapp.order_pdf import generate_whatsapp_order_pdf

HOY = date(2026, 1, 15)


def _empresa(letra, n):
    return {
        "razon_social": f"RAZON {letra} SA", "nombre_fantasia": f"FANTASIA {letra}", "nombre": f"FANTASIA {letra}",
        "ruc": f"{n}000001-{n}", "direccion": f"CALLE {letra}", "ciudad": f"CIUDAD {letra}",
        "telefono": f"0{n}11", "email": f"{letra}@x.test", "logo_url": "", "timbrado": f"{n}{n}{n}{n}0000",
    }


A, B = _empresa("ALFA", 1), _empresa("BETA", 2)
VACIA = {k: "" for k in A}

DOCUMENTOS = {
    "pnl": lambda c: fin.generate_pnl_pdf(c, {}),
    "antiguedad": lambda c: ar.generate_aging_report_pdf(c, {}, HOY, HOY),
    "deuda": lambda c: ar.generate_deuda_detallada_pdf(c, {}),
    "recibo_a6": lambda c: ar.generate_recibo_a6_pdf(c, {"numero_recibo": "R1", "monto_total": 1000}),
    "extractos": lambda c: ar.generate_extractos_empresa_pdf(c, "Cliente SA", "01-2026", [{}]),
    "remision": lambda c: ar.generate_remision_consolidada_pdf(c, {"numero_remision": "1"}),
    "orden_pago": lambda c: pagos.generate_payment_order_receipt_pdf(c, {}, [], []),
    "pagos": lambda c: pagos.generate_supplier_payments_report_pdf(c, [], {}),
    "lote": lambda c: pagos.generate_batch_payment_report_pdf(c, {"instrument": {}, "totales": {}}),
    "gasto": lambda c: expense_pdf.generate_expense_receipt_pdf(c, {}, []),
    "gastos_sector": lambda c: gastos.generate_gastos_por_sector_pdf(c, {}, HOY, HOY),
    "cobranzas": lambda c: ar.generate_cobranzas_report_pdf(c, [], HOY, HOY),
    "boveda": lambda c: caja.generate_boveda_movimientos_pdf(c, [], HOY, HOY),
    "cierre_sesion": lambda c: caja.generate_cierre_sesion_individual_pdf(c, {}, {}, []),
    "rendicion_valores": lambda c: caja.generate_treasury_remittance_pdf(c, {}, []),
    "por_cajero": lambda c: caja.generate_ventas_por_cajero_pdf(c, {}, HOY, HOY),
    "por_medio": lambda c: caja.generate_ventas_por_medio_pago_pdf(c, {}, HOY, HOY),
    "punteo": lambda c: caja.generate_punteo_vouchers_pdf(c, {}, {}, []),
    "acta_tesoreria": lambda c: caja.generate_acta_verificacion_tesoreria_pdf(c, {}, {}, {}),
    "arqueo": lambda c: caja.generate_arqueo_diario_pdf(c, [], HOY, HOY),
    "ventas_sesion": lambda c: caja.generate_session_sales_pdf(c, {}),
    "promo": lambda c: promos.generate_promotion_official_report_pdf(c, {"financiamiento": "co_financiado"}, []),
    "promo_productos": lambda c: promos.generate_promotion_products_pdf(c, {}, []),
    "orden_compra": lambda c: compras.generate_purchase_order_pdf(c, {}, []),
    "libro_fondos": lambda c: gastos.generate_libro_fondos_fijos_pdf(c, []),
    "libro_compras": lambda c: gastos.generate_libro_compras_fiscal_pdf(c, {}, HOY, HOY),
    "rendicion_fondo": lambda c: gastos.generate_rendicion_fondo_fijo_pdf(c, {}, []),
    "flujo": lambda c: informes.generate_cash_flow_pdf(c, [], 30),
    "ventas_ejecutivo": lambda c: informes.generate_sales_executive_pdf(c, {}),
    "ventas_proveedor": lambda c: informes.generate_sales_by_supplier_pdf(c, {}),
    "ventas_dia": lambda c: informes.generate_sales_detailed_day_pdf(c, {}, HOY),
    "consolidado": lambda c: informes.generate_sales_daily_consolidation_pdf(c, {}),
    "inventario": lambda c: informes.generate_inventory_valuation_pdf(c, {}),
    "factura": lambda c: generate_receipt_pdf(c, {}, []),
    "pedido_wa": lambda c: generate_whatsapp_order_pdf("P1", "Cliente", "0", [], 0, empresa=c),
}


@pytest.fixture
def texto(monkeypatch):
    capturado = []
    original = PDFTextObject._formatText
    monkeypatch.setattr(PDFTextObject, "_formatText",
                        lambda self, t, *a, **k: capturado.append(t) or original(self, t, *a, **k))

    def generar(doc, empresa):
        capturado.clear()
        assert DOCUMENTOS[doc](empresa).startswith(b"%PDF")
        return " ".join(str(t) for t in capturado)

    return generar


PROHIBIDO = re.compile(r"80150377|SANTA TERESA|18545636|Extra Super|superextra|Alejo Garc|992052200", re.I)


@pytest.mark.parametrize("doc", DOCUMENTOS)
def test_pdf_sin_datos_cruzados(texto, doc):
    for propia, ajena in ((A, B), (B, A), (VACIA, A)):
        t = texto(doc, propia)
        assert not PROHIBIDO.search(t)
        if propia is VACIA:
            continue
        assert propia["nombre"].lower() in t.lower() or propia["razon_social"].lower() in t.lower()
        for clave in ("razon_social", "nombre", "ruc", "direccion", "timbrado"):
            assert ajena[clave].lower() not in t.lower(), clave


def test_excel_rg90_sin_datos_de_otra_empresa():
    zip_bytes, nombre = export_service.export_fiscal_rg90_ventas_zip({"company": A})
    assert nombre.startswith("1000001_REG_")
    assert export_service.export_fiscal_rg90_ventas_xlsx({"company": VACIA})


def test_datos_empresa_no_inventa_nada():
    fila = SimpleNamespace(id="x", razon_social="RAZON ALFA SA", nombre_fantasia=None, ruc="1-1", direccion=None,
                           ciudad=None, departamento=None, telefono=None, email=None, logo_url=None,
                           timbrado_numero=None, timbrado_vigencia_desde=None, timbrado_vigencia_hasta=None, config=None)

    class DB:
        def __init__(self, *filas):
            self.filas = list(filas)

        async def execute(self, *a):
            f = self.filas.pop(0)
            return SimpleNamespace(first=lambda: f)

    d = asyncio.run(datos_empresa(DB(fila, None), "x"))
    assert d["nombre"] == "RAZON ALFA SA" and d["direccion"] == d["telefono"] == d["timbrado"] == ""
    assert set(asyncio.run(datos_empresa(DB(), None)).values()) == {""}
    assert con_empresa({"a": ["Hola de {empresa} {puntos}"]}, d) == {"a": ["Hola de RAZON ALFA SA {puntos}"]}
    assert ruta_logo(VACIA) is None and ruta_logo(A) is None


def test_el_codigo_no_tiene_datos_de_una_empresa():
    # main.py: patron CORS. brain_engine: conocimiento de Casa Gonzalito que nombra a un cliente suyo.
    excluidos = {"main.py", "brain_engine.py"}
    hallados = [str(p) for p in (Path(__file__).parents[1] / "src").rglob("*.py")
                if p.name not in excluidos
                and re.search(r"80150377|SANTA TERESA|18545636|Extra Supermercado|superextra\.com|Alejo Garc|992052200",
                              p.read_text(encoding="utf-8"), re.I)]
    assert hallados == []
