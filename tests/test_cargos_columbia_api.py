"""Tests de API para el panel de Cargos Logísticos Columbia (contra sandbox Minisforum)."""
import pytest
from httpx import ASGITransport, AsyncClient


@pytest.mark.asyncio
async def test_cargos_columbia_crud_y_simulador():
    from fastapi import FastAPI
    from api.src.distribuidora.cargos_router import router as cargos_router
    from api.src.auth.middleware import require_auth

    app = FastAPI()
    app.include_router(cargos_router)
    app.dependency_overrides[require_auth] = lambda: {"sub": "test-admin", "role": "admin"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Leer config inicial
            r = await client.get("/api/v1/distribuidora/cargos-columbia/config")
            assert r.status_code == 200
            cfg = r.json()
            assert "activo" in cfg
            assert cfg["target_host"] in ("127.0.0.1", "192.168.1.247", "100.104.93.77")
            assert cfg["target_env"] == "SANDBOX"
            assert cfg["target_port"] == 3307

            # 2. Encender ON con default 2.50%
            r = await client.put(
                "/api/v1/distribuidora/cargos-columbia/config",
                json={"activo": True, "porcentaje_default": 2.5, "updated_by": "pytest"},
            )
            assert r.status_code == 200
            assert r.json()["activo"] is True
            assert float(r.json()["porcentaje_default"]) == 2.5

            # 3. Crear regla exenta para cliente 1286
            r = await client.post(
                "/api/v1/distribuidora/cargos-columbia/reglas",
                json={
                    "nombre": "Test Exento 1286",
                    "prioridad": 5,
                    "id_cliente": "1286",
                    "canal": "ALL",
                    "porcentaje": 0,
                    "activo": True,
                },
            )
            assert r.status_code == 201
            regla_id = r.json()["id"]

            # 4. Simular cliente 1286 -> 0%
            r = await client.post(
                "/api/v1/distribuidora/cargos-columbia/simular",
                json={"id_cliente": "1286", "canal": "PREVENTA", "monto_base": 1000000},
            )
            assert r.status_code == 200
            sim = r.json()
            assert float(sim["porcentaje_aplicado"]) == 0.0
            assert sim["monto_cargo"] == 0

            # 5. Simular cliente normal -> 2.5% (25.000 Gs)
            r = await client.post(
                "/api/v1/distribuidora/cargos-columbia/simular",
                json={"id_cliente": "999999", "canal": "PREVENTA", "monto_base": 1000000},
            )
            assert r.status_code == 200
            sim2 = r.json()
            assert float(sim2["porcentaje_aplicado"]) == 2.5
            assert sim2["monto_cargo"] == 25000
            assert sim2["total_final"] == 1025000

            # 6. Verificar resumen contable y reclasificacion 3112 -> 31113
            r = await client.get(
                "/api/v1/distribuidora/cargos-columbia/resumen-contable",
                params={"desde": "2026-12-01", "hasta": "2026-12-31"},
            )
            assert r.status_code == 200
            res_cont = r.json()
            assert res_cont["cuenta_destino"] == 31113
            assert len(res_cont["asiento_reclasificacion"]) == 2
            assert res_cont["asiento_reclasificacion"][0]["codicuent"] == 3112
            assert res_cont["asiento_reclasificacion"][1]["codicuent"] == 31113

            # 7. Simular emision E2E en sandbox (pedido -> SP -> fac_ventas -> assiento -> TXT SICFE)
            r = await client.post(
                "/api/v1/distribuidora/cargos-columbia/simular-emision-sandbox",
                json={"id_cliente": "999999", "id_tipo_venta": 1, "id_deposito": 1, "monto_base": 1000000},
            )
            assert r.status_code == 200
            em = r.json()
            assert em["monto_cargo"] == 25000
            assert em["total_factura"] == 1025000
            assert "SERVICIOS LOGISTICOS Y ADMINISTRATIVOS" in em["txt_sicfe"]
            assert sum(a["debe"] for a in em["asientos"]) == sum(a["haber"] for a in em["asientos"])

            # 7b. Verificar catalogos y busqueda de clientes
            r = await client.get("/api/v1/distribuidora/cargos-columbia/catalogos")
            assert r.status_code == 200
            cats = r.json()
            assert len(cats["depositos"]) > 0
            r = await client.get("/api/v1/distribuidora/cargos-columbia/clientes", params={"q": "1286"})
            assert r.status_code == 200
            assert len(r.json()) >= 1

            r = await client.get("/api/v1/distribuidora/cargos-columbia/productos", params={"q": "COCA"})
            assert r.status_code == 200
            prods = r.json()
            assert len(prods) >= 1

            # Simular factura con productos reales
            r = await client.post(
                "/api/v1/distribuidora/cargos-columbia/simular-emision-sandbox",
                json={
                    "id_cliente": "999999",
                    "id_tipo_venta": 1,
                    "id_deposito": 1,
                    "items": [{"id_producto": str(prods[0]["id"]), "cantidad": 2}],
                },
            )
            assert r.status_code == 200
            assert prods[0]["nombre"] in r.json()["txt_sicfe"]
            assert "SERVICIOS LOGISTICOS Y ADMINISTRATIVOS" in r.json()["txt_sicfe"]

            # 8. Limpiar regla y apagar kill-switch
            r = await client.delete(f"/api/v1/distribuidora/cargos-columbia/reglas/{regla_id}")
            assert r.status_code == 200
            await client.put(
                "/api/v1/distribuidora/cargos-columbia/config",
                json={"activo": False, "porcentaje_default": 0, "updated_by": "pytest"},
            )
    finally:
        app.dependency_overrides.pop(require_auth, None)
