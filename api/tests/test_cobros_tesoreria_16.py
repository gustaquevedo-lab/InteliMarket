"""Unit tests for Task 1.6: Cobros y Tesoreria (rules 05-03..05-22, 04-15..04-17)."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from api.src.accounts_receivable import service as ar_service
from api.src.checks import service as checks_service
from api.src.ruta_caja import service as rc_service
from api.src.ruta_caja.models import TreasuryGlobalClosing
from api.src.ruta_caja.schemas import BankDepositCreate


def _scalar_result(value):
    r = MagicMock()
    r.scalar.return_value = value
    r.scalar_one_or_none.return_value = value
    return r


def _first_result(row):
    r = MagicMock()
    r.first.return_value = row
    r.fetchone.return_value = row
    return r


def _rows_result(rows):
    r = MagicMock()
    r.fetchall.return_value = rows
    r.all.return_value = rows
    r.first.return_value = rows[0] if rows else None
    r.fetchone.return_value = rows[0] if rows else None
    return r


@pytest.mark.asyncio
async def test_record_treasury_ingress_cheque_sets_numero_confiable_and_company_beneficiario():
    db = AsyncMock()
    executed: list[tuple[str, dict]] = []

    async def _exec(stmt, params=None):
        sql = str(stmt)
        executed.append((sql, params or {}))
        if "FROM companies" in sql:
            return _scalar_result("CASA GONZALITO S.R.L.")
        return MagicMock()

    db.execute.side_effect = _exec
    data = SimpleNamespace(
        forma_pago="cheque",
        cheque_numero="00123456",
        cheque_banco="Itaú",
        cheque_librador="Cliente Demo",
        cheque_ruc="80012345-6",
        cheque_plaza="PJC",
        cheque_fecha_emision=date(2026, 12, 20),
        cheque_fecha_cobro=date(2027, 1, 20),
        fecha=date(2026, 12, 20),
        observaciones="prueba",
        allocations=[SimpleNamespace(accounts_receivable_id=uuid.uuid4())],
    )
    res = await ar_service._record_treasury_ingress(
        db=db,
        company_id="00000000-0000-0000-0000-000000000010",
        payment_id=uuid.uuid4(),
        customer_id=str(uuid.uuid4()),
        customer_name="Cliente Demo",
        customer_ruc="80012345-6",
        monto=Decimal("1000000"),
        data=data,
        registrado_por=str(uuid.uuid4()),
        numero_recibo="REC-20261220-0001",
    )
    assert res["cheque_id"] is not None
    chq_insert = next((p for s, p in executed if "INSERT INTO cheques" in s), None)
    assert chq_insert is not None
    assert chq_insert["numero_confiable"] is True
    assert chq_insert["beneficiario"] == "CASA GONZALITO S.R.L."
    assert "Extra" not in chq_insert["beneficiario"]
    checks_insert = next((p for s, p in executed if "INSERT INTO checks" in s), None)
    assert checks_insert is not None
    assert checks_insert["es_diferido"] is True
    assert checks_insert["plaza"] == "PJC"


@pytest.mark.asyncio
async def test_create_receivable_payment_deferred_cheque_does_not_reduce_credit_balance():
    db = AsyncMock()
    executed: list[tuple[str, dict]] = []
    ar_id = uuid.uuid4()
    cust_id = uuid.uuid4()
    cob_id = uuid.uuid4()
    rs_id = uuid.uuid4()

    async def _exec(stmt, params=None):
        sql = str(stmt)
        executed.append((sql, params or {}))
        if "SELECT id, saldo_pendiente, customer_id FROM accounts_receivable" in sql:
            return _rows_result([SimpleNamespace(id=ar_id, saldo_pendiente=Decimal("500000"), customer_id=cust_id)])
        if "SELECT razon_social, nombre_fantasia, ruc FROM customers" in sql:
            return _first_result(SimpleNamespace(razon_social="ACME", nombre_fantasia=None, ruc="80000000-1"))
        if "SELECT count(*) FROM receivable_payments" in sql:
            return _scalar_result(0)
        if "FROM companies" in sql:
            return _scalar_result("CASA GONZALITO S.R.L.")
        return MagicMock()

    db.execute.side_effect = _exec
    data = SimpleNamespace(
        customer_id=cust_id,
        monto_total=Decimal("500000"),
        moneda="PYG",
        forma_pago="cheque",
        referencia="CHQ-99",
        fecha=date(2026, 12, 20),
        observaciones=None,
        cobrador_id=cob_id,
        route_session_id=rs_id,
        cheque_numero="998877",
        cheque_banco="Interfisa",
        cheque_fecha_emision=date(2026, 12, 20),
        cheque_fecha_cobro=date(2027, 1, 15),
        allocations=[SimpleNamespace(accounts_receivable_id=ar_id, monto=Decimal("500000"))],
    )
    with patch.object(ar_service, "_post_ar_payment_accounting", new=AsyncMock()):
        await ar_service.create_receivable_payment(
            db, "00000000-0000-0000-0000-000000000010", data, str(cob_id)
        )

    rp_insert = next(p for s, p in executed if "INSERT INTO receivable_payments" in s)
    assert rp_insert["cobrador_id"] == str(cob_id)
    assert rp_insert["route_session_id"] == str(rs_id)
    # Cheque a plazo (diferido) NO debe restar saldo_utilizado de credit_accounts
    assert not any("UPDATE credit_accounts" in s for s, _ in executed)


@pytest.mark.asyncio
async def test_void_payment_blocks_closed_session_and_reverts_open():
    db = AsyncMock()
    pay_id = uuid.uuid4()
    rs_id = uuid.uuid4()
    cust_id = uuid.uuid4()
    ar_id = uuid.uuid4()

    async def _exec_closed(stmt, params=None):
        sql = str(stmt)
        if "FROM receivable_payments" in sql:
            return _first_result(SimpleNamespace(
                id=pay_id, customer_id=cust_id, monto_total=Decimal("200000"),
                forma_pago="efectivo", cheque_id=None, route_session_id=rs_id, anulado=False,
            ))
        if "SELECT estado FROM route_sessions" in sql:
            return _scalar_result("cerrada")
        return MagicMock()

    db.execute.side_effect = _exec_closed
    res_closed = await ar_service.void_receivable_payment(db, "00000000-0000-0000-0000-000000000010", str(pay_id), "error", None)
    assert res_closed["status"] == 400

    executed: list[str] = []

    async def _exec_open(stmt, params=None):
        sql = str(stmt)
        executed.append(sql)
        if "FROM receivable_payments" in sql:
            return _first_result(SimpleNamespace(
                id=pay_id, customer_id=cust_id, monto_total=Decimal("200000"),
                forma_pago="efectivo", cheque_id=None, route_session_id=rs_id, anulado=False,
            ))
        if "SELECT estado FROM route_sessions" in sql:
            return _scalar_result("abierta")
        if "FROM receivable_payment_allocations" in sql:
            return _rows_result([SimpleNamespace(accounts_receivable_id=ar_id, monto=Decimal("200000"))])
        if "SELECT id, saldo_utilizado FROM credit_accounts" in sql:
            return _first_result(SimpleNamespace(id=uuid.uuid4(), saldo_utilizado=Decimal("200000")))
        return MagicMock()

    db.execute.side_effect = _exec_open
    res_open = await ar_service.void_receivable_payment(db, "00000000-0000-0000-0000-000000000010", str(pay_id), "error de cobro", None)
    assert res_open["ok"] is True
    assert any("UPDATE accounts_receivable" in s for s in executed)
    assert any("UPDATE credit_accounts" in s for s in executed)


@pytest.mark.asyncio
async def test_signed_invoice_enforces_authorization_and_customer_term(monkeypatch):
    db = AsyncMock()
    sale_id = uuid.uuid4()
    cust_id = uuid.uuid4()
    executed: list[tuple[str, dict]] = []
    vence = {"factura": None}
    from api.src.credit_accounts import service as credito
    monkeypatch.setattr(credito, "get_credit_account_by_customer", AsyncMock(return_value=SimpleNamespace(dias_plazo=20)))

    async def _exec_unauth(stmt, params=None):
        sql = str(stmt)
        if "FROM sales" in sql:
            return _first_result(SimpleNamespace(
                id=sale_id, customer_id=cust_id, numero="001-001-0000001",
                total=Decimal("100000"), condicion="contado", fecha_vencimiento=vence["factura"],
                fecha=datetime(2026, 12, 21, 1, tzinfo=timezone.utc), estado="confirmado",  # 22:00 del 20 en Asunción
            ))
        if "FROM returns" in sql:
            return MagicMock(scalar=MagicMock(return_value=0))
        if "FROM accounts_receivable" in sql:
            return _first_result(None)
        if "FROM customers" in sql:
            return _first_result(SimpleNamespace(razon_social="No Aut", autorizada=False))
        return MagicMock()

    db.execute.side_effect = _exec_unauth
    data = SimpleNamespace(sale_id=sale_id, monto=None, cobrador_id=None, override_motivo=None)
    res_denied = await ar_service.create_signed_invoice(
        db, "00000000-0000-0000-0000-000000000010", data, {"id": str(uuid.uuid4()), "tenant_id": str(uuid.uuid4())}
    )
    assert res_denied["status"] == 403

    async def _exec_auth(stmt, params=None):
        sql = str(stmt)
        executed.append((sql, params or {}))
        if "FROM sales" in sql:
            return _first_result(SimpleNamespace(
                id=sale_id, customer_id=cust_id, numero="001-001-0000001",
                total=Decimal("100000"), condicion="contado", fecha_vencimiento=vence["factura"],
                fecha=datetime(2026, 12, 21, 1, tzinfo=timezone.utc), estado="confirmado",  # 22:00 del 20 en Asunción
            ))
        if "FROM returns" in sql:
            return MagicMock(scalar=MagicMock(return_value=0))
        if "FROM accounts_receivable" in sql:
            return _first_result(None)
        if "FROM customers" in sql:
            return _first_result(SimpleNamespace(razon_social="Aut OK", autorizada=True))
        if "SELECT id, saldo_utilizado FROM credit_accounts" in sql:
            return _first_result(SimpleNamespace(id=uuid.uuid4(), saldo_utilizado=Decimal("100000")))
        return MagicMock()

    db.execute.side_effect = _exec_auth
    res_ok = await ar_service.create_signed_invoice(
        db, "00000000-0000-0000-0000-000000000010", data, {"id": str(uuid.uuid4()), "tenant_id": str(uuid.uuid4())}
    )
    assert res_ok["tipo"] == "factura_firmada"
    assert res_ok["fecha_vencimiento"] == "2027-01-09"  # 20 días: el plazo registrado del cliente

    vence["factura"] = date(2027, 2, 3)  # factura con vencimiento propio: manda ese
    res_fac = await ar_service.create_signed_invoice(
        db, "00000000-0000-0000-0000-000000000010", data, {"id": str(uuid.uuid4()), "tenant_id": str(uuid.uuid4())}
    )
    assert res_fac["fecha_vencimiento"] == "2027-02-03"


@pytest.mark.asyncio
async def test_bounce_cheque_reopens_debt_only_if_not_deferred_in_cartera():
    db = AsyncMock()
    ch_id = uuid.uuid4()
    cust_id = uuid.uuid4()
    executed: list[str] = []

    async def _exec_al_dia(stmt, params=None):
        sql = str(stmt)
        executed.append(sql)
        if "FROM checks" in sql:
            return _first_result(SimpleNamespace(
                id=ch_id, customer_id=cust_id, tipo="cheque", numero="123",
                monto=Decimal("750000"), estado="depositado", es_diferido=False,
                monto_cobrado=0, bank_deposit_id=None, observaciones=None,
            ))
        if "SELECT id, saldo_utilizado FROM credit_accounts" in sql:
            return _first_result(SimpleNamespace(id=uuid.uuid4(), saldo_utilizado=Decimal("750000")))
        return MagicMock()

    db.execute.side_effect = _exec_al_dia
    res1 = await ar_service.bounce_client_cheque(db, "00000000-0000-0000-0000-000000000010", str(ch_id), "Sin fondos", None)
    assert res1["deuda_reabierta"] is True
    assert any("UPDATE credit_accounts" in s for s in executed)

    executed.clear()

    async def _exec_def(stmt, params=None):
        sql = str(stmt)
        executed.append(sql)
        if "FROM checks" in sql:
            return _first_result(SimpleNamespace(
                id=ch_id, customer_id=cust_id, tipo="cheque", numero="124",
                monto=Decimal("750000"), estado="cartera", es_diferido=True,
                monto_cobrado=0, bank_deposit_id=None, observaciones=None,
            ))
        return MagicMock()

    db.execute.side_effect = _exec_def
    res2 = await ar_service.bounce_client_cheque(db, "00000000-0000-0000-0000-000000000010", str(ch_id), "Rechazo previo", None)
    assert res2["deuda_reabierta"] is False
    assert not any("UPDATE credit_accounts" in s for s in executed)


@pytest.mark.asyncio
async def test_transfer_matured_and_collect_check():
    db = AsyncMock()
    db.add = MagicMock()
    ch = SimpleNamespace(
        id=uuid.uuid4(), customer_id=uuid.uuid4(), tipo="cheque", numero="777",
        monto=Decimal("300000"), monto_cobrado=Decimal("0"), estado="cartera",
        es_diferido=True, route_session_id=None, updated_at=None,
    )
    res_mock = MagicMock()
    res_mock.scalar_one_or_none.return_value = ch
    db.execute.return_value = res_mock

    with patch("api.src.accounts_receivable.service._adjust_credit_balance", new=AsyncMock()) as adj:
        out = await checks_service.transfer_matured_checks(
            db, "00000000-0000-0000-0000-000000000010", [ch.id], str(uuid.uuid4())
        )
        assert out["transferred"] == 1
        assert ch.es_diferido is False
        adj.assert_awaited_once()
        assert adj.call_args.args[3] == Decimal("-300000")

    ch_dev = SimpleNamespace(
        id=uuid.uuid4(), customer_id=uuid.uuid4(), tipo="cheque", numero="888",
        monto=Decimal("500000"), monto_cobrado=Decimal("0"), estado="rechazado",
        es_diferido=False, route_session_id=None, updated_at=None,
    )
    res_mock2 = MagicMock()
    res_mock2.scalar_one_or_none.return_value = ch_dev
    db.execute.return_value = res_mock2
    with patch("api.src.accounts_receivable.service._adjust_credit_balance", new=AsyncMock()):
        part = await checks_service.collect_check(
            db, "00000000-0000-0000-0000-000000000010", str(ch_dev.id), Decimal("200000"), "efectivo", None
        )
        assert part["saldo"] == 300000.0
        assert ch_dev.estado == "rechazado"
        full = await checks_service.collect_check(
            db, "00000000-0000-0000-0000-000000000010", str(ch_dev.id), Decimal("300000"), "efectivo", None
        )
        assert full["saldo"] == 0.0
        assert ch_dev.estado == "acreditado"


@pytest.mark.asyncio
async def test_treasury_daily_summary_avoids_efectivo_contado():
    db = AsyncMock()
    sqls: list[str] = []

    async def _exec(stmt, params=None):
        sql = str(stmt)
        sqls.append(sql)
        if "FROM route_liquidations rl" in sql:
            return _rows_result([])
        if "FROM cash_sessions cs" in sql:
            return _first_result((Decimal("150000"), 2))
        if "FROM checks ch" in sql:
            return _rows_result([])
        if "COUNT(DISTINCT rs.id)" in sql:
            return _scalar_result(0)
        if "FROM bank_accounts" in sql:
            return _rows_result([])
        if "FROM bank_deposits" in sql:
            return _rows_result([])
        return MagicMock()

    db.execute.side_effect = _exec
    out = await rc_service.get_treasury_daily_summary(db, "00000000-0000-0000-0000-000000000010", date(2026, 12, 23))
    assert out["retail"]["total_efectivo"] == 150000
    assert out["retail"]["session_count"] == 2
    assert all("efectivo_contado" not in s for s in sqls)


@pytest.mark.asyncio
async def test_bank_deposit_requires_referencia_and_rejects_duplicate_liquidation():
    db = AsyncMock()
    bad_data = BankDepositCreate(
        company_id="00000000-0000-0000-0000-000000000010",
        fecha=date(2026, 12, 23),
        bank_name="Interfisa",
        account_number="239049590",
        monto_efectivo=Decimal("100000"),
        referencia="",
        created_by=str(uuid.uuid4()),
    )
    with pytest.raises(HTTPException) as exc1:
        await rc_service.create_bank_deposit(db, bad_data)
    assert exc1.value.status_code == 400

    lid = str(uuid.uuid4())
    dup_data = bad_data.model_copy(update={"referencia": "BOL-1", "route_liquidation_ids": [lid]})
    db.execute.return_value = _rows_result([SimpleNamespace(id=lid, estado="autorizada", bank_deposit_id=uuid.uuid4())])
    with pytest.raises(HTTPException) as exc2:
        await rc_service.create_bank_deposit(db, dup_data)
    assert exc2.value.status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize("conciliado, cambiados", [(False, None), (True, None), (False, "123")])
async def test_global_close_blocks_open_sessions_and_revert_restores(conciliado, cambiados):
    db = AsyncMock()
    db.execute.return_value = _scalar_result(1)
    with pytest.raises(HTTPException) as exc:
        await rc_service.create_global_closing(db, "00000000-0000-0000-0000-000000000010", date(2026, 12, 23), "1", str(uuid.uuid4()))
    assert exc.value.status_code == 400

    gc = TreasuryGlobalClosing(
        id=uuid.uuid4(),
        company_id="00000000-0000-0000-0000-000000000010",
        grupo_numero=5,
        sucursal="1",
        fecha=date(2026, 12, 23),
        route_liquidation_ids=[str(uuid.uuid4())],
        bank_deposit_ids=[str(uuid.uuid4())],
        estado="cerrado",
        cerrado_por=uuid.uuid4(),
    )
    db.get.return_value = gc
    chk_id = str(uuid.uuid4())
    executed: list[str] = []

    async def _exec(stmt, params=None):
        sql = str(stmt)
        executed.append(sql)
        if "ORDER BY grupo_numero DESC" in sql:
            return _scalar_result(gc.id)
        if "FROM bank_deposits d WHERE id" in sql:
            return _first_result(SimpleNamespace(id=uuid.uuid4(), referencia="B-1", bank_account_id=uuid.uuid4(), check_ids=[chk_id], total=1500, conciliado=conciliado))
        if "string_agg(numero" in sql:
            return _scalar_result(cambiados)
        return MagicMock()

    db.execute.side_effect = _exec
    with patch("api.src.integrated_finance.libro.libro_activo", new=AsyncMock(return_value=True)), \
            patch("api.src.integrated_finance.libro.revertir", new=AsyncMock()) as inverso:
        if conciliado or cambiados:  # la boleta ya conciliada, o un cheque que el banco devolvió después: no se toca nada
            with pytest.raises(HTTPException) as e:
                await rc_service.revert_global_closing(db, gc.company_id, str(gc.id), "error", str(uuid.uuid4()))
            assert e.value.status_code == 409 and gc.estado == "cerrado" and not any("UPDATE" in s.split("FOR UPDATE")[0] for s in executed)
            return
        rev = await rc_service.revert_global_closing(db, gc.company_id, str(gc.id), "error", str(uuid.uuid4()))
    assert rev["estado"] == "revertido"
    assert inverso.await_args.args[2] == "deposito"
    assert any("saldo_actual - :m" in s for s in executed) and any("anulado_at = NOW()" in s for s in executed)
    assert any("UPDATE checks SET estado = 'cartera'" in s for s in executed)
    assert any("UPDATE route_liquidations SET global_closing_id = NULL" in s for s in executed)


@pytest.mark.asyncio
@pytest.mark.parametrize("campos", [
    dict(estado="acreditado", monto_cobrado=1000),                                                # se cobro en la caja
    dict(estado="acreditado", observaciones="LEGACY:chk_rec:9"),                                  # a plazo que ya se cancelo
    dict(estado="cartera", tipo="pagare"),
])
async def test_no_se_devuelve_lo_que_no_se_deposito(campos):
    ch = dict(id=uuid.uuid4(), customer_id=uuid.uuid4(), tipo="cheque", numero="1", monto=Decimal(1000), es_diferido=False,
              monto_cobrado=0, bank_deposit_id=None, observaciones=None) | campos
    db = AsyncMock(); db.execute.return_value = _first_result(SimpleNamespace(**ch))
    r = await ar_service.bounce_client_cheque(db, "00000000-0000-0000-0000-000000000010", str(ch["id"]), "x", None)
    assert r["status"] == 400
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_transferir_un_cheque_cobrado_en_parte_pasa_solo_el_saldo():
    ch = SimpleNamespace(id=uuid.uuid4(), customer_id=uuid.uuid4(), tipo="cheque", numero="7", monto=Decimal(1000), monto_cobrado=Decimal(400),
                         estado="cartera", es_diferido=True, route_session_id=None, updated_at=None)
    db = AsyncMock(add=MagicMock()); db.execute.return_value = MagicMock(scalar_one_or_none=MagicMock(return_value=ch))
    with patch("api.src.accounts_receivable.service._adjust_credit_balance", new=AsyncMock()) as adj, \
            patch("api.src.integrated_finance.libro.libro_activo", new=AsyncMock(return_value=False)):
        await checks_service.transfer_matured_checks(db, "00000000-0000-0000-0000-000000000010", [ch.id], None)
    assert (ch.monto, ch.monto_cobrado, adj.call_args.args[3]) == (600, 0, Decimal(-600))


@pytest.mark.asyncio
async def test_control_estricto_no_deposita_ni_reabre_la_factura_por_estado():
    from api.src.checks.schemas import CheckChangeStatus
    ch = SimpleNamespace(id=uuid.uuid4(), company_id=uuid.uuid4(), estado="cartera")
    db = AsyncMock()
    with patch.object(checks_service, "get_check", new=AsyncMock(return_value=ch)), \
            patch("api.src.sales_orders.permisos.regla_empresa", new=AsyncMock(return_value=True)), \
            patch("api.src.accounts_receivable.service.bounce_client_cheque", new=AsyncMock(return_value={"ok": True})) as bounce:
        with pytest.raises(ValueError):
            await checks_service.change_check_status(db, str(ch.id), CheckChangeStatus(estado="depositado"))
        await checks_service.change_check_status(db, str(ch.id), CheckChangeStatus(estado="rechazado", motivo="Sin fondos"))
    bounce.assert_awaited_once()
