"""Verifica resolución de WhatsApp por sección en Gerente de Ventas IA."""

from unittest.mock import AsyncMock
import pytest
from fastapi import HTTPException

from api.src.sales_agent import service


def test_resolve_section_whatsapp_normalizes_accents_and_digits():
    ws_map = {"Carnicería": "+595 981 123-456", "Bebidas": "595982000111"}
    assert service._resolve_section_whatsapp(ws_map, "carniceria") == "595981123456"
    assert service._resolve_section_whatsapp(ws_map, "Carnicería") == "595981123456"
    assert service._resolve_section_whatsapp(ws_map, "Panadería") is None


@pytest.mark.asyncio
async def test_execute_action_task_rejects_missing_section_phone(monkeypatch):
    class _Res:
        def mappings(self):
            class _M:
                def first(self):
                    return {
                        "id": "t1",
                        "titulo": "Ajuste Carnicería",
                        "descripcion": "Revisar cortes",
                        "payload_accion": {},
                        "area": "Carnicería",
                    }
            return _M()

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_Res())
    monkeypatch.setattr(service, "get_company_settings", AsyncMock(return_value={"whatsapp_por_seccion": {}}))

    with pytest.raises(HTTPException) as exc:
        await service.execute_action_task(db, "c1", "t1", "alerta_whatsapp")
    assert exc.value.status_code == 400
    assert "Carnicería" in exc.value.detail
