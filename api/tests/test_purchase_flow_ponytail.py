"""Tests para el flujo sin duplicación de OC (Creador -> Receptor Muelle -> Consolidador Contable)."""

from decimal import Decimal
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from api.src.notifications.models import Notification
from api.src.purchases.matching_service import _auto_close_po_if_sncs_resolved
from api.src.purchases.models import PurchaseOrderHistory, SupplierPriceHistory
from api.src.purchases.pdf_reports import generate_purchase_3way_receipt_pdf
from api.src.purchases.service import (
    apply_stage4_price_and_pvp_propagation,
    close_purchase_order,
    confirm_purchase_order,
)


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


@pytest.mark.asyncio
async def test_stage4_propagation_updates_all_layers_and_notifies_creator_and_jorge():
    po_id = uuid.uuid4()
    company_id = uuid.uuid4()
    tenant_id = uuid.uuid4()
    supplier_id = uuid.uuid4()
    wh_id = uuid.uuid4()
    pid = uuid.uuid4()
    rec_id = uuid.uuid4()
    creator_id = uuid.uuid4()
    jorge_id = uuid.uuid4()
    actor_id = uuid.uuid4()

    po = MagicMock(
        id=po_id,
        company_id=company_id,
        supplier_id=supplier_id,
        user_id=creator_id,
        numero="OC-20261225-0001",
        estado="completado",
        moneda="PYG",
        shipping_cost=Decimal("0"),
        insurance_cost=Decimal("0"),
        customs_cost=Decimal("0"),
        otros_costos=Decimal("0"),
    )
    invoice = MagicMock(numero_factura="001-001-0009999")
    prod = MagicMock(
        id=pid,
        nombre="Aceite Test 900ml",
        sku="SKU-999",
        codigo_barra="784000000999",
        ultimo_costo=Decimal("10000"),
        costo_promedio=Decimal("10000"),
        precio_venta=Decimal("13000"),
        precio_regular=None,
    )
    po_item = MagicMock(
        product_id=pid,
        cantidad=Decimal("10"),
        descuento_pct=Decimal("0"),
        iva_tasa=Decimal("10"),
        precio_unitario=Decimal("10000"),
        total=Decimal("100000"),
    )
    rec_item = MagicMock(
        product_id=pid,
        cantidad_recibida=Decimal("10"),
        precio_unitario=Decimal("10000"),
        costo_unitario=Decimal("10000"),
        total=Decimal("100000"),
    )
    rec = MagicMock(id=rec_id, numero="REC-20261225-0001", warehouse_id=wh_id, items=[rec_item], total=Decimal("100000"))
    lot = MagicMock(cantidad=Decimal("10"), costo_unitario=Decimal("10000"), costo_total=Decimal("100000"))
    mov = MagicMock(costo_unitario=Decimal("10000"))
    stock_wh = MagicMock(cantidad=Decimal("20"), costo_unitario=Decimal("10000"))

    _UNSET = object()

    def _mk_res(scalars_list=_UNSET, first_val=_UNSET, scalar_val=_UNSET):
        m = MagicMock()
        if scalars_list is not _UNSET:
            m.scalars.return_value.all.return_value = scalars_list
        if first_val is not _UNSET:
            m.first.return_value = first_val
        if scalar_val is not _UNSET:
            m.scalar_one_or_none.return_value = scalar_val
        return m

    db = AsyncMock()
    db.add = MagicMock()
    db.get = AsyncMock(return_value=prod)
    nest = MagicMock()
    nest.__aenter__ = AsyncMock(return_value=None)
    nest.__aexit__ = AsyncMock(return_value=False)
    db.begin_nested = MagicMock(return_value=nest)

    db.execute = AsyncMock(side_effect=[
        _mk_res(scalars_list=[po_item]),          # po_items
        _mk_res(scalars_list=[rec]),              # active_recs
        _mk_res(scalars_list=[lot]),              # lots
        _mk_res(scalars_list=[mov]),              # movements
        _mk_res(scalars_list=[stock_wh]),         # stocks_wh
        _mk_res(scalars_list=[stock_wh]),         # all_stocks
        MagicMock(),                              # insert price_variation_logs (unitario)
        _mk_res(first_val=None),                  # select sp_tiered_prices (no existía -> insert)
        MagicMock(),                              # insert sp_tiered_prices
        MagicMock(),                              # insert price_variation_logs (escala)
        _mk_res(scalars_list=[jorge_id, creator_id]),  # jorge_rows (deduplica creator_id)
    ])

    changes, pending_sse = await apply_stage4_price_and_pvp_propagation(
        db=db,
        po=po,
        items_override=[{
            "product_id": str(pid),
            "cantidad": 10,
            "precio_unitario": 12000,   # +2.000 costo
            "precio_venta": 15500,      # nuevo PVP salón
            "precio_mayorista": 14000,  # nuevo PVP mayorista
        }],
        propagate_costs=True,
        invoice=invoice,
        user_id=str(actor_id),
        user_name="Juan Gabriel Ruiz",
        tenant_id=str(tenant_id),
    )

    assert len(changes) == 1
    assert changes[0]["cost_changed"] is True and changes[0]["new_cost"] == 12000.0
    assert changes[0]["pvp_changed"] is True and changes[0]["new_pvp"] == 15500.0
    assert changes[0]["mayorista_changed"] is True and changes[0]["new_mayorista"] == 14000.0

    # Efecto en OC, Recepción, Lote, Kardex y Stock PPP:
    # Stock previo era 20u a 10.000 (=200.000) + delta 10u * 2.000 (=20.000) -> 220.000 / 20u = 11.000 PPP
    assert po_item.precio_unitario == Decimal("12000")
    assert po.total == Decimal("120000")
    assert rec_item.costo_unitario == Decimal("12000")
    assert rec.total == Decimal("120000")
    assert lot.costo_unitario == Decimal("12000")
    assert lot.costo_total == Decimal("120000")
    assert mov.costo_unitario == Decimal("12000")
    assert stock_wh.costo_unitario == Decimal("11000")
    assert prod.ultimo_costo == Decimal("12000")
    assert prod.costo_promedio == Decimal("11000")
    assert prod.precio_venta == Decimal("15500")

    added_notifs = [c.args[0] for c in db.add.call_args_list if isinstance(c.args[0], Notification)]
    added_hist = [c.args[0] for c in db.add.call_args_list if isinstance(c.args[0], PurchaseOrderHistory)]
    added_ph = [c.args[0] for c in db.add.call_args_list if isinstance(c.args[0], SupplierPriceHistory)]
    assert {n.user_id for n in added_notifs} == {creator_id, jorge_id}
    assert len(added_notifs) == 2  # Sin duplicar al creador si vino en ambos queries
    assert len(pending_sse) == 2
    assert len(added_hist) == 1
    assert len(added_ph) == 1


@pytest.mark.asyncio
async def test_stage4_promo_pvp_and_propagate_costs_false_keeps_stock_untouched():
    po_id = uuid.uuid4()
    company_id = uuid.uuid4()
    tenant_id = uuid.uuid4()
    pid = uuid.uuid4()
    jorge_id = uuid.uuid4()

    po = MagicMock(id=po_id, company_id=company_id, supplier_id=None, user_id=None, numero="OC-20261225-0002", estado="parcial", moneda="PYG")
    prod = MagicMock(
        id=pid,
        nombre="Yerba Promo",
        sku="SKU-777",
        codigo_barra=None,
        ultimo_costo=Decimal("10000"),
        costo_promedio=Decimal("10000"),
        precio_venta=Decimal("12000"),      # Precio oferta activo
        precio_regular=Decimal("15000"),    # Precio regular que debe actualizarse sin pisar oferta
    )
    po_item = MagicMock(product_id=pid, precio_unitario=Decimal("10000"), total=Decimal("50000"))

    def _mk_res(scalars_list=None):
        m = MagicMock()
        if scalars_list is not None:
            m.scalars.return_value.all.return_value = scalars_list
        return m

    db = AsyncMock()
    db.add = MagicMock()
    db.get = AsyncMock(return_value=prod)
    nest = MagicMock()
    nest.__aenter__ = AsyncMock(return_value=None)
    nest.__aexit__ = AsyncMock(return_value=False)
    db.begin_nested = MagicMock(return_value=nest)
    db.execute = AsyncMock(side_effect=[
        _mk_res(scalars_list=[po_item]),
        _mk_res(scalars_list=[]),
        MagicMock(),
        _mk_res(scalars_list=[jorge_id]),
    ])

    changes, _ = await apply_stage4_price_and_pvp_propagation(
        db=db,
        po=po,
        items_override=[{"product_id": str(pid), "precio_unitario": 14000, "precio_venta": 16500}],
        propagate_costs=False,
        tenant_id=str(tenant_id),
    )

    assert len(changes) == 1
    assert changes[0]["cost_changed"] is False
    assert po_item.precio_unitario == Decimal("10000")
    assert prod.ultimo_costo == Decimal("10000")
    assert prod.precio_venta == Decimal("12000")      # Oferta preservada
    assert prod.precio_regular == Decimal("16500")    # Regular actualizado
