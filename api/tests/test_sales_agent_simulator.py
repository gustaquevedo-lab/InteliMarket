import uuid
from decimal import Decimal

from api.src.sales_agent.service import compute_margin_simulation, round_retail_price
from api.src.sales_agent.schemas import (
    PreviewSkuItem,
    AppliedBatchItem,
    SimulationReportRequest,
    AppliedBatchReportRequest,
)
from api.src.sales_agent.reports import (
    _fmt_pyg,
    build_simulation_preview_pdf,
    build_simulation_preview_xlsx,
    build_applied_batch_pdf,
    build_applied_batch_xlsx,
)


def _sample_depts():
    return [
        {"departamento": "Carnicería", "facturacion_gs": 60_000_000, "margen_actual_pct": 20.0},
        {"departamento": "Bebidas", "facturacion_gs": 30_000_000, "margen_actual_pct": 15.0},
    ]


def test_simulation_zero_adjustments_reconciles_100_percent():
    # Total includes 10M outside top depts ("Otras Categorías" at 25% margin)
    res = compute_margin_simulation(
        fact_base_total=100_000_000.0,
        costo_base_total=81_000_000.0,
        margen_actual_pct=19.0,
        departamentos=_sample_depts(),
        meta_objetivo_pct=24.0,
        cat_map={},
        usar_elasticidad=False,
    )
    assert res.ganancia_base_gs == Decimal("19000000")
    assert res.ganancia_simulada_gs == Decimal("19000000")
    assert res.ganancia_adicional_gs == Decimal("0")
    assert res.margen_simulado_pct == 19.0
    assert res.gap_actual_gs == Decimal("5000000")
    assert res.gap_restante_gs == Decimal("5000000")


def test_simulation_positive_deterministic_gain_and_gap_closed():
    # +10% on Carniceria (60M -> 66M, cost stays 48M => +6M profit, closes 5M gap completely)
    res = compute_margin_simulation(
        fact_base_total=100_000_000.0,
        costo_base_total=81_000_000.0,
        margen_actual_pct=19.0,
        departamentos=_sample_depts(),
        meta_objetivo_pct=24.0,
        cat_map={"CARNICERÍA": 10.0},
        usar_elasticidad=False,
    )
    assert res.ganancia_adicional_gs == Decimal("6000000")
    assert res.ganancia_simulada_gs == Decimal("25000000")
    # Meta 24% on 106M = 25.44M -> gap_restante = 440.000
    assert res.gap_restante_gs == Decimal("440000")
    assert res.reduccion_gap_pct > 90.0


def test_simulation_negative_adjustment_shows_loss_not_clamped():
    # -10% on Carniceria => -6M profit
    res = compute_margin_simulation(
        fact_base_total=100_000_000.0,
        costo_base_total=81_000_000.0,
        margen_actual_pct=19.0,
        departamentos=_sample_depts(),
        meta_objetivo_pct=24.0,
        cat_map={"CARNICERÍA": -10.0},
        usar_elasticidad=False,
    )
    assert res.ganancia_adicional_gs == Decimal("-6000000")
    assert res.ganancia_simulada_gs == Decimal("13000000")
    assert res.gap_restante_gs > res.gap_actual_gs


def test_simulation_elasticity_reduces_volume_on_price_hike():
    res_det = compute_margin_simulation(
        fact_base_total=100_000_000.0,
        costo_base_total=81_000_000.0,
        margen_actual_pct=19.0,
        departamentos=_sample_depts(),
        meta_objetivo_pct=24.0,
        cat_map={"BEBIDAS": 10.0},
        usar_elasticidad=False,
    )
    res_el = compute_margin_simulation(
        fact_base_total=100_000_000.0,
        costo_base_total=81_000_000.0,
        margen_actual_pct=19.0,
        departamentos=_sample_depts(),
        meta_objetivo_pct=24.0,
        cat_map={"BEBIDAS": 10.0},
        usar_elasticidad=True,
    )
    assert res_el.usar_elasticidad is True
    assert res_el.ganancia_adicional_gs < res_det.ganancia_adicional_gs


def test_simulation_sku_override_does_not_double_count():
    # Carniceria = 60M (cost 48M). One SKU in Carniceria = 10M (cost 8M, price 10.000 -> 12.000 = +20%)
    # Category slider = 0%. Expected additional gain = +2M (not +2M + category)
    sku_overrides = [{
        "product_id": str(uuid.uuid4()),
        "categoria": "Carnicería",
        "precio_actual": 10000.0,
        "nuevo_precio": 12000.0,
        "facturacion_base": 10_000_000.0,
        "costo_base": 8_000_000.0,
    }]
    res = compute_margin_simulation(
        fact_base_total=100_000_000.0,
        costo_base_total=81_000_000.0,
        margen_actual_pct=19.0,
        departamentos=_sample_depts(),
        meta_objetivo_pct=24.0,
        cat_map={},
        sku_overrides=sku_overrides,
        usar_elasticidad=False,
    )
    assert res.ganancia_adicional_gs == Decimal("2000000")


def test_round_retail_price_psychological_pyg():
    assert round_retail_price(3420) == Decimal("3400")
    assert round_retail_price(12460) == Decimal("12500")
    assert round_retail_price(28320) == Decimal("28500")


def test_reports_pdf_and_xlsx_generation():
    assert _fmt_pyg(1500000) == "1.500.000"
    assert "Gs" not in _fmt_pyg(1500000)

    cid = uuid.uuid4()
    pid = uuid.uuid4()
    prev_req = SimulationReportRequest(
        company_id=cid,
        format="pdf",
        margen_actual_pct=19.0,
        margen_simulado_pct=22.5,
        meta_objetivo_pct=24.0,
        ganancia_base_gs=Decimal("19000000"),
        ganancia_simulada_gs=Decimal("23500000"),
        ganancia_adicional_gs=Decimal("4500000"),
        gap_actual_gs=Decimal("5000000"),
        gap_restante_gs=Decimal("1500000"),
        kvis_protegidos_count=3,
        items=[
            PreviewSkuItem(
                product_id=pid,
                codigo_barra="7840001",
                nombre="Costilla de Primera",
                categoria="Carnicería",
                costo_unitario=Decimal("28000"),
                precio_actual=Decimal("35000"),
                precio_sugerido=Decimal("38500"),
                margen_actual_pct=20.0,
                margen_nuevo_pct=27.3,
                unidades_periodo=Decimal("500"),
                impacto_ganancia_gs=Decimal("1750000"),
            )
        ],
    )
    assert build_simulation_preview_pdf(prev_req).startswith(b"%PDF-")
    assert build_simulation_preview_xlsx(prev_req).startswith(b"PK")

    app_req = AppliedBatchReportRequest(
        company_id=cid,
        format="pdf",
        batch_id="AB12CD34",
        fecha_aplicacion="30/11/2026 14:30",
        motivo_general="Ajuste margen Carnicería",
        items=[
            AppliedBatchItem(
                product_id=pid,
                nombre="Costilla de Primera",
                categoria="Carnicería",
                precio_anterior=Decimal("35000"),
                precio_nuevo=Decimal("38500"),
                costo_unitario=Decimal("28000"),
                margen_anterior_pct=20.0,
                margen_nuevo_pct=27.3,
            )
        ],
    )
    assert build_applied_batch_pdf(app_req).startswith(b"%PDF-")
    assert build_applied_batch_xlsx(app_req).startswith(b"PK")
