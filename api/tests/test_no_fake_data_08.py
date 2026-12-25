"""Tests para tarea 0.8 — Sin datos inventados (06-15, 09-21, 10-21, 06-21)."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.src.shrinkage import service as shrinkage_service
from api.src.sueldok import service as sueldok_service


@pytest.mark.asyncio
async def test_shrinkage_dashboard_returns_zero_when_no_mermas():
    db = AsyncMock()
    # 1. sales sum, 2. inventory sum, 3. merma sum
    results = []
    for val in (1000000, 500000, 0):
        r = MagicMock()
        r.scalar.return_value = val
        results.append(r)
    db.execute.side_effect = results

    dash = await shrinkage_service.get_dashboard(db, "00000000-0000-0000-0000-000000000010", "2026-12-01", "2026-12-25")
    assert dash["kpis"]["merma_total_gs"] == 0.0
    assert dash["kpis"]["merma_tasa_pct"] == 0.0
    assert dash["categorias_criticas"] == []
    for bucket in dash["descomposicion"].values():
        assert bucket["monto"] == 0.0
        assert bucket["pct"] == 0


@pytest.mark.asyncio
async def test_shrinkage_alerts_and_recommendations_empty_when_no_lots():
    db = AsyncMock()
    r = MagicMock()
    r.all.return_value = []
    db.execute.return_value = r

    alerts = await shrinkage_service.list_alerts(db, "00000000-0000-0000-0000-000000000010")
    recs = await shrinkage_service.list_recommendations(db, "00000000-0000-0000-0000-000000000010")
    assert alerts == []
    assert recs == []


@pytest.mark.asyncio
async def test_sueldok_returns_empty_and_no_supermercado_leaks():
    summary = await sueldok_service.get_sueldok_summary(AsyncMock(), "00000000-0000-0000-0000-000000000010")
    assert summary["sueldok_connected"] is False
    assert summary["total_colaboradores"] == 0
    assert await sueldok_service.get_productivity_bonuses(AsyncMock(), "00000000-0000-0000-0000-000000000010") == []
    shifts = await sueldok_service.get_shifts_schedule(AsyncMock(), "00000000-0000-0000-0000-000000000010")
    assert shifts["staff_cuadrante"] == []
    assert shifts["total_hs_extras"] == 0

    src = Path("api/src/sueldok/service.py").read_text(encoding="utf-8")
    for forbidden in ("NILDA AQUINO", "extra_supermercado_py", "sueldok_sec_supermer_2026"):
        assert forbidden not in src


def test_labels_and_sifen_have_no_fake_scale_or_export():
    labels = Path("ui-web/src/pages/labels/LabelsPage.tsx").read_text(encoding="utf-8")
    sifen = Path("ui-web/src/pages/SifenPage.tsx").read_text(encoding="utf-8")
    shrink_ui = Path("ui-web/src/pages/shrinkage/ShrinkagePage.tsx").read_text(encoding="utf-8")
    assert "precio * 0.9" not in labels
    assert "¡Libro IVA Generado!" not in sifen
    assert "179819104" not in shrink_ui
