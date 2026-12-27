"""08-15: alta y copia de actividades."""
import asyncio
import uuid
from datetime import date
from types import SimpleNamespace as N
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from api.src.actividades import abm
from api.src.actividades.router import router
from api.src.auth.middleware import require_auth
from api.src.db import get_db

PROV, HOY = uuid.uuid4(), patch.object(abm, "hoy_py", return_value=date(2026, 12, 27))


def test_la_referencia_cambia_de_ciclo():
    assert abm.referencia_en_ciclo("202612GONZAFOOD", "202612", "202701") == "202701GONZAFOOD"
    assert abm.referencia_en_ciclo("SIN CICLO", "202612", "202701") is None
    assert abm.referencia_en_ciclo(None, "202612", "202701") is None


def _origen(nombre, ref):
    return N(nombre=nombre, referencia_proveedor=ref, supplier_id=PROV, tipo="escala", alcance="productos", alcance_ids=[uuid.uuid4()], presupuesto=10,
             valoriza_bonificacion="lista", participacion=80, attrib=0, cuenta_contable="1151",
             tramos=[N(desde_cantidad=1, porcentaje=5, cada=None, bonifica=None, producto_bonificado_id=None, tope=None)])


def _copiar(fuente, ya):
    f, y = MagicMock(), MagicMock()
    f.scalars.return_value.all.return_value, y.all.return_value = fuente, ya
    db = MagicMock(execute=AsyncMock(side_effect=[None, f, y, []]), flush=AsyncMock())
    with HOY:
        r = asyncio.run(abm.copiar_ciclo(db, uuid.uuid4(), abm.CopiarCiclo(ciclo_origen="202612", ciclo_destino="202701")))
    return r, [c.args[0] for c in db.add.call_args_list]


def test_copiar_dos_veces_no_duplica():
    fuente = [_origen("A", "202612A"), _origen("B", "202612B")]
    r, nuevas = _copiar(fuente, [])
    assert r["copied"] == 2 and [n.referencia_proveedor for n in nuevas] == ["202701A", "202701B"]
    assert (nuevas[0].vigente_desde, nuevas[0].vigente_hasta) == (date(2027, 1, 1), date(2027, 1, 31))
    assert nuevas[0].participacion == 80 and nuevas[0].tramos[0].porcentaje == 5
    r, nuevas = _copiar(fuente, [(n.supplier_id, n.nombre, n.referencia_proveedor) for n in nuevas])
    assert (r["copied"], r["omitidas"], nuevas) == (0, ["A", "B"], [])


def test_referencia_repetida_se_copia_sin_ella_y_se_avisa():
    r, nuevas = _copiar([_origen("A", "202612X"), _origen("B", "202612X")], [])
    assert [n.referencia_proveedor for n in nuevas] == ["202701X", None] and r["sin_referencia"] == ["B"]


def test_no_se_tocan_ciclos_pasados_ni_se_copia_hacia_atras():
    with HOY, pytest.raises(ValueError, match="ya pasó"):
        abm.exigir_ciclo_vigente("202611")
    for destino in ("202612", "202611", "202713"):
        with pytest.raises(ValidationError):
            abm.CopiarCiclo(ciclo_origen="202612", ciclo_destino=destino)


def test_un_vendedor_no_puede_tocar_actividades():
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_auth] = lambda: {"sub": str(uuid.uuid4()), "rol": "vendedor"}
    app.dependency_overrides[get_db] = lambda: None
    c = TestClient(app)
    assert c.post("/api/v1/actividades/copy-cycle", json={"ciclo_origen": "202612", "ciclo_destino": "202701"}).status_code == 403
    assert c.post("/api/v1/actividades", json={}).status_code == 403
    assert c.put(f"/api/v1/actividades/{uuid.uuid4()}", json={}).status_code == 403
