"""Unit tests for Task 2.1: Compras (rules 07-01..07-16, 07-20)."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import ast
import pathlib
from api.src.purchases import service as p_service
from api.src.reports.service import _sql_libro


def _first_res(row):
    r = MagicMock()
    r.first.return_value = row
    r.fetchone.return_value = row
    r.scalar_one_or_none.return_value = row
    return r


def _scalar_res(val):
    r = MagicMock()
    r.scalar.return_value = val
    r.scalar_one_or_none.return_value = val
    return r


def test_weighted_average_cost_matches_legacy_sku_3012():
    # Regla 06-03 / 07-08: (754*14818.05 + 1120*14836) / 1874 = 14828.778 -> ceil = 14829
    got = p_service.compute_weighted_average_cost(
        Decimal("754"), Decimal("14818.05"), Decimal("1120"), Decimal("14836")
    )
    assert got == Decimal("14829")
    # Existencia negativa: el legacy conserva el promedio (76353, 26-nov-2026: -1 + 20 a 54.000 queda en 50.637,27)
    assert p_service.compute_weighted_average_cost(
        Decimal("-1"), Decimal("50637.27"), Decimal("20"), Decimal("54000")
    ) == Decimal("50637.27")
    # Existencia previa 0 toma costo neto nuevo
    assert p_service.compute_weighted_average_cost(
        Decimal("0"), Decimal("5000"), Decimal("10"), Decimal("7500")
    ) == Decimal("7500")
    # Cantidad negativa (NC/devolución) NO cambia el promedio
    assert p_service.compute_weighted_average_cost(
        Decimal("100"), Decimal("12345"), Decimal("-10"), Decimal("9999")
    ) == Decimal("12345")


def test_sync_iva_tasa_handles_negative_lines():
    # Regla 07-05: líneas negativas conservan tasa 10% o 5%
    src = pathlib.Path("scripts/migracion_casa_gonzalito/sync_incremental.py").read_text()
    mod = ast.parse(src)
    fn_node = next(n for n in mod.body if isinstance(n, ast.FunctionDef) and n.name == "iva_tasa")
    ns = {"Decimal": Decimal}
    exec(compile(ast.Module(body=[fn_node], type_ignores=[]), "sync_incremental.py", "exec"), ns)
    iva_tasa = ns["iva_tasa"]
    assert iva_tasa(-100000, 0, 0) == Decimal("10")
    assert iva_tasa(0, -50000, 0) == Decimal("5")
    assert iva_tasa(0, 0, -25000) == Decimal("0")


def test_sql_libro_compras_uses_fecha_documento_timbrado_and_excludes_negatives():
    sql, params = _sql_libro("compras", "00000000-0000-0000-0000-000000000010", date(2026, 11, 1), date(2026, 11, 30))
    assert "po.fecha_documento" in sql
    assert "po.numero_factura" in sql
    assert "po.timbrado" in sql
    assert "COALESCE(po.total, 0) >= 0" in sql
    assert params["fecha_desde"] == date(2026, 11, 1)


@pytest.mark.asyncio
async def test_direct_invoice_rejects_expired_timbrado_and_header_mismatch_and_service_without_account():
    db = AsyncMock()
    sup_id = str(uuid.uuid4())

    # 1. Timbrado vencido
    db.execute.return_value = _first_res(SimpleNamespace(id=uuid.uuid4(), fecha_fin=date(2025, 12, 31), activo=True))
    with pytest.raises(ValueError, match="vencido"):
        await p_service.create_direct_purchase_invoice(
            db,
            "00000000-0000-0000-0000-000000000010",
            {
                "supplier_id": sup_id,
                "numero_factura": "001-001-0000010",
                "timbrado": "12345678",
                "fecha_documento": "2026-12-20",
                "items": [{"cantidad": 1, "precio_unitario": 10000, "account_code": "6.1.03"}],
            },
        )

    # 2. Descuadre cabecera vs detalle > 10 Gs
    db.execute.side_effect = [
        _first_res(SimpleNamespace(id=uuid.uuid4(), fecha_fin=date(2027, 12, 31), activo=True)),
        _first_res(None),  # no duplicate
    ]
    with pytest.raises(ValueError, match="Descuadre"):
        await p_service.create_direct_purchase_invoice(
            db,
            "00000000-0000-0000-0000-000000000010",
            {
                "supplier_id": sup_id,
                "numero_factura": "001-001-0000011",
                "timbrado": "12345678",
                "fecha_documento": "2026-12-20",
                "tipo_comprobante": "gasto",
                "total_gravada_10": 50000,
                "items": [{"cantidad": 1, "precio_unitario": 49000, "account_code": "6.1.03"}],
            },
        )

    # 2b. Sin totales de cabecera tampoco entra; ni por 100 Gs.
    for cab, aviso in (({}, "Faltan los totales"), ({"total_gravada_10": 49100}, "Descuadre")):
        db.execute.side_effect = [
            _first_res(SimpleNamespace(id=uuid.uuid4(), fecha_fin=date(2027, 12, 31), activo=True)),
            _first_res(None),
        ]
        with pytest.raises(ValueError, match=aviso):
            await p_service.create_direct_purchase_invoice(
                db, "00000000-0000-0000-0000-000000000010",
                {"supplier_id": sup_id, "numero_factura": "001-001-0000011", "timbrado": "12345678", "fecha_documento": "2026-12-20",
                 "tipo_comprobante": "gasto", "items": [{"cantidad": 1, "precio_unitario": 49000, "account_code": "6.1.03"}], **cab},
            )

    # 3. Duplicado
    db.execute.side_effect = [
        _first_res(SimpleNamespace(id=uuid.uuid4(), fecha_fin=date(2027, 12, 31), activo=True)),
        _first_res(SimpleNamespace(id=uuid.uuid4())),  # duplicate!
    ]
    with pytest.raises(FileExistsError):
        await p_service.create_direct_purchase_invoice(
            db,
            "00000000-0000-0000-0000-000000000010",
            {
                "supplier_id": sup_id,
                "numero_factura": "001-001-0000011",
                "timbrado": "12345678",
                "fecha_documento": "2026-12-20",
                "items": [{"cantidad": 1, "precio_unitario": 10000, "account_code": "6.1.03"}],
            },
        )

    # 4. Servicio sin account_code
    db.execute.side_effect = [
        _first_res(SimpleNamespace(id=uuid.uuid4(), fecha_fin=date(2027, 12, 31), activo=True)),
        _first_res(None),
    ]
    with pytest.raises(ValueError, match="account_code"):
        await p_service.create_direct_purchase_invoice(
            db,
            "00000000-0000-0000-0000-000000000010",
            {
                "supplier_id": sup_id,
                "numero_factura": "001-001-0000012",
                "timbrado": "12345678",
                "fecha_documento": "2026-12-20",
                "tipo_comprobante": "gasto",
                "items": [{"cantidad": 1, "precio_unitario": 10000}],
            },
        )


@pytest.mark.asyncio
async def test_cancel_receipt_annuls_supplier_invoice():
    db = AsyncMock()
    db.add = MagicMock()
    receipt = SimpleNamespace(
        id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        warehouse_id=uuid.uuid4(),
        purchase_order_id=None,
        numero="REC-1",
        estado="recibido",
        items=[],
    )
    executed: list[str] = []

    async def _exec(stmt, params=None):
        executed.append(str(stmt))
        return _first_res(receipt)

    db.execute.side_effect = _exec
    with patch.object(db, "refresh", new=AsyncMock()):
        res = await p_service.cancel_receipt(db, str(receipt.id))
    assert res.estado == "cancelado"
    assert any("UPDATE supplier_invoices" in s and "anulada" in s for s in executed)


@pytest.mark.asyncio
async def test_factura_directa_por_bulto_con_descuento_guarda_compra_y_asiento():
    # Fortin 10-001-0020458 (23-dic-2026): 50 cajas de 24 a 45.000, importe impreso con descuento. El total es el del proveedor.
    prod = SimpleNamespace(id=uuid.uuid4(), nombre="X", tipo="producto", costo_promedio=1000, ultimo_costo=0, cuenta_servicio=None)
    gasto = SimpleNamespace(id=uuid.uuid4(), nombre="Flete", tipo="servicio", cuenta_servicio="42112")
    db = AsyncMock(); db.add = MagicMock()
    db.get = AsyncMock(side_effect=lambda m, i: {prod.id: prod, gasto.id: gasto}.get(i, SimpleNamespace(plazo_pago_dias=None)))
    st = SimpleNamespace(cantidad=0, updated_at=None)
    timb = _first_res(SimpleNamespace(id=1, fecha_fin=date(2025, 12, 1), activo=False))
    cuerpo = dict(supplier_id=str(uuid.uuid4()), warehouse_id=str(uuid.uuid4()), numero_factura="1", timbrado="9", fecha_documento="2026-12-23", fecha_registro="2026-12-24",
                  total_gravada_10=2103500, items=[dict(product_id=str(prod.id), cantidad=50, unidades_empaque=24, precio_unitario=45000, total=2092500, iva_tasa=10),
                                                   dict(product_id=str(gasto.id), cantidad=1, precio_unitario=11002, iva_tasa=10)])
    db.execute.side_effect = [timb]
    with pytest.raises(ValueError, match="vencido"):
        await p_service.create_direct_purchase_invoice(db, str(uuid.uuid4()), dict(cuerpo))
    db.execute.side_effect = [timb, _first_res(None), _scalar_res(st), _scalar_res(0), MagicMock(), MagicMock()]
    asentar = AsyncMock()
    with patch.object(p_service.libro, "libro_activo", AsyncMock(return_value=True)), patch.object(p_service.libro, "asentar_compra", asentar), \
         patch.object(p_service, "generate_po_number", AsyncMock(return_value="FC-1")):
        r = await p_service.create_direct_purchase_invoice(db, str(uuid.uuid4()), dict(cuerpo, confirmar_timbrado=True))
    assert r["total"] == 2103500 and st.cantidad == 1200
    assert (prod.ultimo_costo, prod.costo_promedio) == (1705, 1586)  # 45000/24/1,1 y 2092500/1200/1,1
    po = next(c.args[0] for c in db.add.call_args_list if isinstance(c.args[0], p_service.PurchaseOrder))
    assert (po.iva_10, po.base_gravada_10, po.ajuste_redondeo) == (191227, 1912273, -2)
    import json
    lineas = {x["cuenta"]: x["monto"] for x in json.loads(db.execute.call_args_list[-1].args[1]["l"])}
    assert lineas["42112"] == 10002 and sum(lineas.values()) == 1912273
