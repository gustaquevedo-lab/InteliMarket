"""Tests para tarea 0.8 — Sin datos inventados (06-15, 09-21, 10-21, 06-21)."""

import re
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.src.shrinkage import service as shrinkage_service
from api.src.sueldok import service as sueldok_service


@pytest.mark.asyncio
async def test_shrinkage_dashboard_returns_zero_when_no_mermas():
    db = AsyncMock()
    # 1. ventas, 2. inventario, 3. movimientos de merma
    results = []
    for val in (1000000, 500000, 0):
        r = MagicMock()
        r.scalar.return_value = val
        r.all.return_value = []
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
async def test_shrinkage_dashboard_suma_solo_lo_real():
    fila = lambda prod, motivo, dep, monto, cat: MagicMock(
        dia=date(2026, 11, 9), deposito=dep, referencia_id=None, codigo=None, responsable=None, motivo=motivo, categoria=cat, product_id=prod, monto=monto)
    res = [MagicMock(scalar=MagicMock(return_value=v)) for v in (100000, 0)]
    res.append(MagicMock(all=MagicMock(return_value=[
        fila(1, "Inventario", "VENCIDOS", Decimal("1000.2"), "A"), fila(2, "Merma por Rotura / Daño", "Central", 499, "B")])))
    db = AsyncMock()
    db.execute.side_effect = res
    d = await shrinkage_service.get_dashboard(db, str(uuid.uuid4()), "2026-11-01", "2026-11-30")
    assert d["kpis"]["merma_total_gs"] == 1500 and d["kpis"]["merma_tasa_pct"] == 1.5
    assert d["descomposicion"]["caducidad_vencimiento"]["monto"] == 1001
    assert d["descomposicion"]["rotura_manipulacion"]["monto"] == 499
    assert [c["category"] for c in d["categorias_criticas"]] == ["A", "B"]
    assert sum(b["total_gs"] for b in d["bajas"]) == 1500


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
    # La pantalla que se revisa es la que App.tsx enruta, no una copia muerta
    app = Path("ui-web/src/App.tsx").read_text(encoding="utf-8")
    ruta = re.search(r'const SifenPage = lazy\(\(\) => import\("\./(.+?)"\)\)', app).group(1)
    sifen = Path(f"ui-web/src/{ruta}.tsx").read_text(encoding="utf-8")
    shrink_ui = Path("ui-web/src/pages/shrinkage/ShrinkagePage.tsx").read_text(encoding="utf-8")
    assert "precio * 0.9" not in labels
    for inventado in ("Libro IVA Generado", "80150377-9", "18545636", "001-011-", "NILDA AQUINO"):
        assert inventado not in sifen
    assert not Path("ui-web/src/pages/SifenPage.tsx").exists()
    for inventado in ("179819104", "ACT-2026", "Panadería & Rotisería", "(48%)"):
        assert inventado not in shrink_ui


@pytest.mark.parametrize("permitido,esperado", [(False, 403), (True, 200)])
def test_paresa_export_requires_permission(monkeypatch, permitido, esperado):
    from api.src.auth.middleware import require_auth
    from api.src.db import get_db
    from api.src.paresa import router as paresa
    from api.src.rbac import service as rbac_service

    check = AsyncMock(return_value=permitido)
    monkeypatch.setattr(rbac_service, "check_permission", check)
    monkeypatch.setattr(paresa.service, "generate_clientes_txt",
                        AsyncMock(return_value={"filename": "c.txt", "filas": 0, "content": ""}))
    app = FastAPI()
    app.include_router(paresa.router)
    app.dependency_overrides[require_auth] = lambda: {
        "id": str(uuid.uuid4()), "tenant_id": str(uuid.uuid4()), "company_id": str(uuid.uuid4())}
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    res = TestClient(app).get("/api/v1/paresa/export/clientes?fmt=json")
    assert res.status_code == esperado
    assert check.await_args.args[-1] == "reports:export"


def test_ningun_informe_excluye_solo_uno_de_los_dos_estados_de_anulacion():
    """La factura propia anulada queda 'cancelado' y la nota de crédito anulada 'anulado': quien filtre ventas tiene que sacar las dos."""
    import pathlib
    import re
    suelto = re.compile(r"""(?:\b(?:s|v|sa)\.|Sale\.|\{a\}\.)estado\s*(?:<>|!=)\s*['"](?:anulad|cancelad)[ao]['"]""")
    permitidos = {"ruta_caja/service.py"}  # la rendición migrada suma lo cancelado, como el legacy
    raiz = pathlib.Path(__file__).parents[1] / "src"
    malos = [f"{f.relative_to(raiz)}:{n}" for f in raiz.rglob("*.py") if str(f.relative_to(raiz)) not in permitidos
             for n, l in enumerate(f.read_text(encoding="utf8").splitlines(), 1) if suelto.search(l)]
    assert not malos, malos
