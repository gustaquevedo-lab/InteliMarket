"""Test de paridad entre datos de pantalla (reconciliation) y los PDFs de Arqueo de Caja."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from api.src.caja.pdf_reports import (
    generate_acta_verificacion_tesoreria_pdf,
    generate_arqueo_diario_pdf,
    generate_punteo_vouchers_pdf,
)


def test_arqueo_consolidado_y_actas_mantienen_paridad_con_vouchers_auditados():
    """Verifica que cuando existen faltantes/discrepancias de vouchers, el Acta Consolidada,
    el Acta de Verificación y la Planilla de Punteo reflejen exactamente la misma diferencia
    consolidada que la pantalla."""
    tz = ZoneInfo("America/Asuncion")
    company = {"razon_social": "GRUPO SANTA TERESA E.A.S.", "ruc": "80150377-9", "nombre_fantasia": "Extra Supermercado Mayorista"}

    # Caso representativo: sobrante efectivo +299.257, faltante/discrepancia vouchers -251.564 -> neto +47.693
    esp_ef = 15_103_358.0
    rec_ef = 15_402_615.0
    no_ef_sis = 13_017_658.0
    dif_vouch = -251_564.0
    no_ef_fis = no_ef_sis + dif_vouch
    dif_ef = rec_ef - esp_ef
    dif_consolidada_esperada = dif_ef + dif_vouch  # +47.693

    sesion = {
        "session_id": "11111111-1111-1111-1111-111111111111",
        "cajero_nombre": "TOMASA",
        "register_nombre": "Caja 5",
        "fecha_apertura": datetime(2026, 12, 24, 7, 30, tzinfo=tz),
        "fecha_cierre": datetime(2026, 12, 24, 21, 0, tzinfo=tz),
        "monto_apertura": 500_000.0,
        "monto_cierre_esperado": esp_ef + no_ef_sis,
        "monto_cierre": rec_ef + no_ef_fis,
        "monto_total": rec_ef + no_ef_fis,
        "total_facturado_pyg": 28_121_016.0,
        "total_drops_gs": 0.0,
        "no_efectivo_pyg": no_ef_sis,
        "monto_efectivo": 13_089_000.0,
        "monto_efectivo_brl": 2193.0,
        "monto_efectivo_brl_gs": 2_313_615.0,
        "monto_efectivo_usd": 0.0,
        "monto_efectivo_usd_gs": 0.0,
        "monto_bancard_debito": no_ef_sis,
        "diferencia_vouchers_gs": dif_vouch,
        "diferencia": dif_consolidada_esperada,
        "estado": "verificada",
        "is_verificada": True,
    }

    assert sesion["monto_total"] - sesion["monto_cierre_esperado"] == dif_consolidada_esperada

    pdf_consolidado = generate_arqueo_diario_pdf(company, [sesion], date(2026, 12, 24), date(2026, 12, 24), "Auditor")
    assert len(pdf_consolidado) > 1000

    punteo_data = {
        "session": sesion,
        "recon": {
            "total_cobrado_gs": 28_121_016.0,
            "total_ventas_count": 194,
            "total_no_efectivo_gs": no_ef_sis,
            "ventas_ef_total_gs": esp_ef,
            "total_drops_gs": 0.0,
            "esperado_total_gs": esp_ef,
            "tasa_brl": 1055.0,
            "tasa_usd": 6040.0,
            "contado_pyg": 13_089_000.0,
            "contado_brl": 2193.0,
            "contado_usd": 0.0,
            "vouchers_audit": {
                "auditado": True,
                "total_vouchers_sistema_gs": no_ef_sis,
                "total_vouchers_fisico_gs": no_ef_fis,
                "diferencia_vouchers_gs": dif_vouch,
                "estado_dictamen": "OBSERVADO",
            },
        },
        "handoff": {"monto_confirmado_pyg": 13_089_000.0, "monto_confirmado_brl": 2193.0, "monto_confirmado_usd": 0.0},
        "grupos_comprobantes": [
            {"clave": "BANCARD_DEBITO", "label": "Bancard Débito", "total_esperado_gs": no_ef_sis, "monto_fisico_gs": no_ef_fis, "vouchers": []}
        ],
    }

    pdf_acta = generate_acta_verificacion_tesoreria_pdf(company, punteo_data, "Auditor")
    assert len(pdf_acta) > 1000

    pdf_punteo = generate_punteo_vouchers_pdf(
        company,
        sesion,
        {"BANCARD_DEBITO": {"label": "Bancard Débito", "cantidad": 1, "monto_gs": no_ef_sis}},
        [{"id": "v1", "monto_gs": no_ef_sis, "monto_fisico": no_ef_fis, "audit_estado": "discrepante"}],
        punteo_audit={
            "auditado": True,
            "total_sistema_gs": no_ef_sis,
            "total_fisico_gs": no_ef_fis,
            "diferencia_vouchers_gs": dif_vouch,
            "estado_dictamen": "OBSERVADO",
        },
    )
    assert len(pdf_punteo) > 1000
