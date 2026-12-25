"""Tests para el flujo sin duplicación de OC (Creador -> Receptor Muelle -> Consolidador Contable)."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from api.src.purchases.matching_service import _auto_close_po_if_sncs_resolved
from api.src.purchases.models import PurchaseOrderHistory
from api.src.purchases.pdf_reports import generate_purchase_3way_receipt_pdf
from api.src.purchases.service import close_purchase_order, confirm_purchase_order


@pytest.mark.asyncio
async def test_close_purchase_order_transitions_parcial_to_completado_and_logs_actor():
    po_id = uuid.uuid4()
    user_id = uuid.uuid4()
    order = MagicMock(id=po_id, numero="OC-20261224-0001", estado="parcial", updated_by_name=None)

    db = AsyncMock()
    db.add = MagicMock()

    with (
        patch("api.src.purchases.service.get_purchase_order", new_callable=AsyncMock, return_value=order),
        patch("api.src.purchases.service._attach_suppliers", new_callable=AsyncMock),
    ):
        res = await close_purchase_order(
            db,
            str(po_id),
            motivo="Entrega definitiva sin faltante",
            user_id=str(user_id),
            user_name="Juan Gabriel Ruiz",
        )

    assert res is order
    assert order.estado == "completado"
    assert order.updated_by_name == "Juan Gabriel Ruiz"
    history_entries = [call.args[0] for call in db.add.call_args_list if isinstance(call.args[0], PurchaseOrderHistory)]
    assert len(history_entries) == 1
    assert history_entries[0].estado_anterior == "parcial"
    assert history_entries[0].estado_nuevo == "completado"
    assert history_entries[0].cambiado_por == user_id
    assert history_entries[0].cambiado_por_nombre == "Juan Gabriel Ruiz"
    assert "Entrega definitiva" in (history_entries[0].observaciones or "")


@pytest.mark.asyncio
async def test_close_purchase_order_rejects_already_completed():
    po_id = uuid.uuid4()
    order = MagicMock(id=po_id, numero="OC-20261224-0002", estado="completado")
    db = AsyncMock()

    with patch("api.src.purchases.service.get_purchase_order", new_callable=AsyncMock, return_value=order):
        res = await close_purchase_order(db, str(po_id))

    assert res is None
    assert order.estado == "completado"


@pytest.mark.asyncio
async def test_confirm_purchase_order_blocks_po_with_active_receipts():
    po_id = uuid.uuid4()
    order = MagicMock(id=po_id, numero="OC-20261224-0003", estado="borrador")

    po_res = MagicMock()
    po_res.scalar_one_or_none.return_value = order
    rec_res = MagicMock()
    rec_res.scalar_one_or_none.return_value = uuid.uuid4()

    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[po_res, rec_res])

    res_order, err, pending_auth = await confirm_purchase_order(db, str(po_id), is_admin=True)
    assert res_order is None
    assert pending_auth is False
    assert "recepciones físicas" in (err or "")
    assert order.estado == "borrador"


@pytest.mark.asyncio
async def test_auto_close_po_if_sncs_resolved_only_when_no_open_snc_remains():
    po_id = uuid.uuid4()
    user_id = uuid.uuid4()
    po = MagicMock(id=po_id, estado="parcial")

    # Caso 1: todavía existe una SNC abierta -> permanece en 'parcial'
    open_snc_res = MagicMock()
    open_snc_res.scalar_one_or_none.return_value = uuid.uuid4()
    db = AsyncMock()
    db.get = AsyncMock(return_value=po)
    db.execute = AsyncMock(return_value=open_snc_res)
    db.add = MagicMock()

    await _auto_close_po_if_sncs_resolved(db, po_id, user_id, "SNC-00100")
    assert po.estado == "parcial"

    # Caso 2: ya no quedan SNC abiertas -> pasa automáticamente a 'completado'
    no_snc_res = MagicMock()
    no_snc_res.scalar_one_or_none.return_value = None
    db.execute = AsyncMock(return_value=no_snc_res)

    await _auto_close_po_if_sncs_resolved(db, po_id, user_id, "SNC-00100")
    assert po.estado == "completado"
    history_entries = [call.args[0] for call in db.add.call_args_list if isinstance(call.args[0], PurchaseOrderHistory)]
    assert len(history_entries) == 1
    assert history_entries[0].estado_nuevo == "completado"


def test_pdf_3way_renders_with_three_actor_traceability():
    company = {"razon_social": "GRUPO SANTA TERESA E.A.S.", "ruc": "80150377-9", "nombre_fantasia": "Extra Supermercado Mayorista"}
    data = {
        "order": {"numero": "OC-20261224-0001", "fecha": "2026-12-24", "estado": "completado", "created_by_name": "Rosa (Compras)", "total": 150000},
        "receipt": {"numero": "REC-20261224-0001", "fecha": "2026-12-24", "estado": "completado", "receptor_name": "Oscar (Muelle)", "proveedor_ref": "001-001-0001234", "total": 150000},
        "invoice": {"numero_factura": "001-001-0001234", "timbrado": "12345678", "fecha_emision": "2026-12-24", "total": 150000, "estado": "aprobada", "contable_user_name": "Juan Gabriel Ruiz"},
        "supplier": {"razon_social": "Proveedor Test S.A.", "ruc": "80000001-1"},
        "matching": {"estado_conciliacion": "conciliado_100"},
        "items": [],
    }
    pdf_bytes = generate_purchase_3way_receipt_pdf(company, data, generated_by="Juan Gabriel Ruiz")
    assert isinstance(pdf_bytes, (bytes, bytearray))
    assert pdf_bytes[:4] == b"%PDF"
    assert len(pdf_bytes) > 1000
