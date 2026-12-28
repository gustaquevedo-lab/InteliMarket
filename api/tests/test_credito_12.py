"""Tests para Tarea 1.2 Crédito (02-01, 02-04, 02-06, 02-07, 02-08, 02-09, 02-15, 02-17, 05-15, 05-17)."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from api.src.credit_accounts.models import CreditAccount, CreditAccountHistory, CreditApprovalRequest
from api.src.credit_accounts.schemas import ApprovalTiersConfig, CreditAccountUpdate
from api.src.checks.models import ChequeAuthorization
from api.src.checks.schemas import CheckCreate
from api.src.sales.models import Sale
from api.src.sales_orders.models import SalesOrder


def _scalar_result(val):
    r = MagicMock()
    r.scalar_one_or_none.return_value = val
    r.scalar.return_value = val
    return r


def _make_account(tipo="N", limite=0, usado=0, dias_plazo=15, permitidas=0, activo=True):
    return CreditAccount(
        id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        tipo_credito=tipo,
        limite_credito=Decimal(str(limite)),
        saldo_utilizado=Decimal(str(usado)),
        saldo_disponible=Decimal(str(limite - usado)),
        dias_plazo=dias_plazo,
        facturas_permitidas=permitidas,
        activo=activo,
    )


# ── 02-01 & 05-15: Estado L/C/N/S/D en crédito ────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("tipo,ok,codigo,msg", [
    ("L", True, "liberado", "OK"),
    ("C", False, "cancelado", "Tiene Cancelado sus Compras"),
    ("N", False, "no_habilitado", "No esta Habilitado"),
    ("D", False, "no_establecido", "No esta Establecido"),
])
async def test_evaluate_credit_estados_lcd_n(tipo, ok, codigo, msg):
    from api.src.credit_accounts.service import evaluate_credit_control

    acc = _make_account(tipo=tipo, limite=1_000_000, usado=5_000_000)
    db = AsyncMock()
    with patch("api.src.credit_accounts.service.get_credit_account_by_customer", return_value=acc):
        res = await evaluate_credit_control(db, str(acc.company_id), str(acc.customer_id), "credito", Decimal("500000"))

    assert res["ok"] is ok
    assert res["codigo"] == codigo
    assert res["mensaje"] == msg


@pytest.mark.asyncio
@pytest.mark.parametrize("estricto,vencimientos,permitidas", [(False, 0, 4), (True, 5, 4), (True, 1, 0)])
async def test_evaluate_credit_estado_s_formula(monkeypatch, estricto, vencimientos, permitidas):
    from api.src.credit_accounts.service import evaluate_credit_control
    from api.src.sales_orders import permisos
    monkeypatch.setattr(permisos, "regla_empresa", AsyncMock(return_value=estricto))

    # Pasa cuando deuda + pedidos + monto <= limite, mora <= dias_plazo, facturas < permitidas
    acc = _make_account(tipo="S", limite=10_000_000, usado=4_000_000, dias_plazo=15, permitidas=permitidas)
    db = AsyncMock()

    ar_row = MagicMock()
    ar_row.max_mora = 10
    ar_row.facturas_abiertas = 2
    ar_row.vencimientos = 0
    ar_res = MagicMock()
    ar_res.fetchone.return_value = ar_row

    ped_res = _scalar_result(Decimal("1000000"))
    db.execute.side_effect = [ar_res, ped_res]

    with patch("api.src.credit_accounts.service.get_credit_account_by_customer", return_value=acc):
        ok_res = await evaluate_credit_control(db, str(acc.company_id), str(acc.customer_id), "credito", Decimal("4000000"))
    assert ok_res["ok"] is True

    # Mora > dias_plazo (16 > 15) -> bloquea
    ar_row.max_mora = 16
    db.execute.side_effect = [ar_res, ped_res]
    with patch("api.src.credit_accounts.service.get_credit_account_by_customer", return_value=acc):
        mora_res = await evaluate_credit_control(db, str(acc.company_id), str(acc.customer_id), "credito", Decimal("100000"))
    assert mora_res["ok"] is False
    assert mora_res["codigo"] == "mora"

    # Facturas abiertas >= permitidas -> bloquea
    ar_row.max_mora = 0
    ar_row.facturas_abiertas = 4
    ar_row.vencimientos = vencimientos
    db.execute.side_effect = [ar_res, ped_res]
    with patch("api.src.credit_accounts.service.get_credit_account_by_customer", return_value=acc):
        perm_res = await evaluate_credit_control(db, str(acc.company_id), str(acc.customer_id), "credito", Decimal("100000"))
    assert perm_res["ok"] is False
    assert perm_res["codigo"] == "facturas_permitidas"

    # Deuda + pedidos pendientes + monto > limite -> bloquea
    ar_row.facturas_abiertas = 1
    ar_row.vencimientos = 0
    db.execute.side_effect = [ar_res, ped_res]
    with patch("api.src.credit_accounts.service.get_credit_account_by_customer", return_value=acc):
        lim_res = await evaluate_credit_control(db, str(acc.company_id), str(acc.customer_id), "credito", Decimal("6000000"))
    assert lim_res["ok"] is False
    assert lim_res["codigo"] == "limite_excedido"


@pytest.mark.asyncio
@pytest.mark.parametrize("tolerancia,mora,ok", [(None, 15, True), (None, 16, False), (0, 5, True), (0, 6, False), (20, 20, True), (20, 21, False)])
async def test_atraso_tolerado_por_cliente(monkeypatch, tolerancia, mora, ok):
    """02-03: manda la tolerancia del cliente; 0 son 5 días y vacía es el plazo. Las facturas que vencen el mismo día cuentan una vez."""
    from api.src.credit_accounts import service
    from api.src.sales_orders import permisos
    acc = _make_account(tipo="S", limite=1_000_000, dias_plazo=15, permitidas=1)
    acc.dias_tolerancia = tolerancia
    fila = MagicMock()
    fila.fetchone.return_value = MagicMock(max_mora=mora, facturas_abiertas=3, vencimientos=1)
    db = AsyncMock()
    db.execute.side_effect = [fila, _scalar_result(Decimal(0))]
    monkeypatch.setattr(permisos, "regla_empresa", AsyncMock(return_value=True))
    monkeypatch.setattr(service, "get_credit_account_by_customer", AsyncMock(return_value=acc))
    r = await service.evaluate_credit_control(db, str(acc.company_id), str(acc.customer_id), "credito", Decimal(1000))
    assert (r["ok"], r["codigo"]) == ((True, "ok") if ok else (False, "mora"))


# ── 02-04: Control de contado ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_evaluate_contado_rules():
    from api.src.credit_accounts.service import evaluate_credit_control

    db = AsyncMock()
    # C -> rechaza
    acc_c = _make_account(tipo="C")
    with patch("api.src.credit_accounts.service.get_credit_account_by_customer", return_value=acc_c):
        res_c = await evaluate_credit_control(db, str(acc_c.company_id), str(acc_c.customer_id), "contado", Decimal("100000"))
    assert res_c["ok"] is False
    assert res_c["codigo"] == "cancelado"

    # L y D -> pasan sin consultar cheques
    for tipo in ("L", "D"):
        acc_ld = _make_account(tipo=tipo)
        db.execute.reset_mock()
        with patch("api.src.credit_accounts.service.get_credit_account_by_customer", return_value=acc_ld):
            res_ld = await evaluate_credit_control(db, str(acc_ld.company_id), str(acc_ld.customer_id), "contado", Decimal("100000"))
        assert res_ld["ok"] is True
        db.execute.assert_not_called()

    # N con pagaré pendiente -> rechaza
    acc_n = _make_account(tipo="N")
    db.execute.side_effect = [_scalar_result(1)]
    with patch("api.src.credit_accounts.service.get_credit_account_by_customer", return_value=acc_n):
        res_pag = await evaluate_credit_control(db, str(acc_n.company_id), str(acc_n.customer_id), "contado", Decimal("100000"))
    assert res_pag["ok"] is False
    assert res_pag["codigo"] == "pagare_pendiente"

    # N con cheque a plazo pendiente -> rechaza
    db.execute.side_effect = [_scalar_result(0), _scalar_result(2)]
    with patch("api.src.credit_accounts.service.get_credit_account_by_customer", return_value=acc_n):
        res_chq = await evaluate_credit_control(db, str(acc_n.company_id), str(acc_n.customer_id), "contado", Decimal("100000"))
    assert res_chq["ok"] is False
    assert res_chq["codigo"] == "cheques_plazo"
    assert res_chq["mensaje"] == "Cheques a plazo pendientes"

    # N limpio -> pasa
    db.execute.side_effect = [_scalar_result(0), _scalar_result(0)]
    with patch("api.src.credit_accounts.service.get_credit_account_by_customer", return_value=acc_n):
        res_ok = await evaluate_credit_control(db, str(acc_n.company_id), str(acc_n.customer_id), "contado", Decimal("100000"))
    assert res_ok["ok"] is True


# ── 02-06: finalize_approved_credit_sale en contado no crea AR ni crédito ────

@pytest.mark.asyncio
async def test_finalize_approved_contado_no_crea_ar_ni_toca_credito():
    from api.src.sales.service import finalize_approved_credit_sale

    sale = Sale(
        id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        numero="001-001-0000001",
        condicion="contado",
        tipo_comprobante="factura",
        moneda="PYG",
        tipo_cambio=Decimal("1"),
        total=Decimal("250000"),
        estado="pendiente_aprobacion",
        created_at=datetime.now(timezone.utc),
    )
    req = MagicMock(sale_id=sale.id, company_id=sale.company_id, customer_id=sale.customer_id)
    db = AsyncMock()

    with patch("api.src.sales.service.get_sale", return_value=sale), \
         patch("api.src.sales.service.get_sale_items", return_value=[]), \
         patch("api.src.sales.service._deduct_stock_for_sale") as mock_deduct, \
         patch("api.src.actividades.service.consumir"), \
         patch("api.src.credit_accounts.service.process_purchase") as mock_purchase, \
         patch("api.src.accounts_receivable.service.create_accounts_receivable_for_sale") as mock_ar:
        out = await finalize_approved_credit_sale(db, req)

    assert out.estado == "confirmado"
    mock_purchase.assert_not_called()
    mock_ar.assert_not_called()
    mock_deduct.assert_called_once()


# ── 02-07 & 02-08: 3 niveles de aprobación y aprobación en 1 paso ──────────────

def test_compute_required_approval_level():
    from api.src.credit_accounts.service import compute_required_approval_level

    tiers = ApprovalTiersConfig(encargado_max=5_000_000, gerente_max=20_000_000)
    assert compute_required_approval_level(Decimal("4000000"), "N", tiers) == 1
    assert compute_required_approval_level(Decimal("5000000"), "N", tiers) == 1
    assert compute_required_approval_level(Decimal("12000000"), "N", tiers) == 2
    assert compute_required_approval_level(Decimal("25000000"), "N", tiers) == 3
    assert compute_required_approval_level(Decimal("100000"), "C", tiers) == 3


@pytest.mark.asyncio
async def test_resolve_user_approval_level_gerente_comercial():
    from api.src.credit_accounts.service import resolve_user_approval_level

    uid = uuid.uuid4()
    tid = uuid.uuid4()
    user = MagicMock(rol="gerente_comercial", is_superadmin=False)
    db = AsyncMock()
    db.execute.return_value = _scalar_result(user)

    with patch("api.src.rbac.service.get_user_roles", return_value=[]):
        assert await resolve_user_approval_level(db, str(uid), str(tid)) == 2

    user.rol = "vendedor"
    with patch("api.src.rbac.service.get_user_roles", return_value=[]):
        assert await resolve_user_approval_level(db, str(uid), str(tid)) == 0


@pytest.mark.asyncio
async def test_approve_credit_request_enforces_tier_and_releases_order():
    from api.src.credit_accounts.service import approve_credit_request

    order_id = uuid.uuid4()
    order = SalesOrder(id=order_id, company_id=uuid.uuid4(), numero="PV-20261225-000001", estado="pendiente_aprobacion")
    req = CreditApprovalRequest(
        id=uuid.uuid4(),
        company_id=order.company_id,
        order_id=order_id,
        sale_id=None,
        customer_id=uuid.uuid4(),
        monto=Decimal("10000000"),
        nivel_requerido=2,
        estado="pendiente",
    )
    uid = uuid.uuid4()
    tid = uuid.uuid4()
    db = AsyncMock()
    db.execute.return_value = _scalar_result(order)

    # Nivel 1 no puede aprobar solicitud nivel 2
    with patch("api.src.credit_accounts.service.get_approval_request", return_value=req), \
         patch("api.src.credit_accounts.service.resolve_user_approval_level", return_value=1):
        denied = await approve_credit_request(db, str(req.id), str(uid), str(tid), motivo="intento")
    assert "No autorizado" in denied["error"]
    assert req.estado == "pendiente"

    # Nivel 2 aprueba en un paso y libera el SalesOrder manteniendo reserva
    with patch("api.src.credit_accounts.service.get_approval_request", return_value=req), \
         patch("api.src.credit_accounts.service.resolve_user_approval_level", return_value=2):
        ok = await approve_credit_request(db, str(req.id), str(uid), str(tid), motivo="Autorizado por gerencia")
    assert ok["success"] is True
    assert ok["completo"] is True
    assert req.estado == "aprobado"
    assert req.aprobado_por == uid
    assert req.aprobado_nivel == 2
    assert req.aprobado_motivo == "Autorizado por gerencia"
    assert order.estado == "aprobado"
    assert order.aprobado_por == uid
    db.commit.assert_called_once()


# ── 02-09 & 05-17: Separar activo de crédito de customers.activo + historial ─

@pytest.mark.asyncio
async def test_update_credit_account_does_not_deactivate_customer_and_logs_history():
    from api.src.credit_accounts.service import update_credit_account

    acc = _make_account(tipo="N", limite=5_000_000, usado=0, activo=True)
    actor = uuid.uuid4()
    db = AsyncMock()
    added = []
    db.add = MagicMock(side_effect=added.append)

    with patch("api.src.credit_accounts.service.get_credit_account", return_value=acc):
        await update_credit_account(
            db,
            str(acc.id),
            CreditAccountUpdate(tipo_credito="L", activo=False, motivo="Prueba"),
            user_id=str(actor),
        )

    assert acc.tipo_credito == "L"
    assert acc.activo is False
    # No consultó ni tocó Customer (no cambió limite_credito)
    db.execute.assert_not_called()
    hist = [x for x in added if isinstance(x, CreditAccountHistory)]
    assert len(hist) == 2
    assert {h.campo for h in hist} == {"tipo_credito", "activo"}
    assert all(h.changed_by == actor and h.motivo == "Prueba" for h in hist)


@pytest.mark.asyncio
async def test_bulk_suspend_credit():
    from api.src.credit_accounts.service import bulk_suspend_credit

    a1 = _make_account(tipo="L")
    a2 = _make_account(tipo="D")
    cid = uuid.uuid4()
    uid = uuid.uuid4()
    db = AsyncMock()
    res_mock = MagicMock()
    res_mock.scalars.return_value.all.return_value = [a1, a2]
    db.execute.return_value = res_mock
    added = []
    db.add = MagicMock(side_effect=added.append)

    out = await bulk_suspend_credit(db, str(cid), str(uid), "Cierre de mes")
    assert out["afectados"] == 2
    assert a1.tipo_credito == "N" and a2.tipo_credito == "N"
    assert len([x for x in added if isinstance(x, CreditAccountHistory)]) == 2
    db.commit.assert_called_once()


# ── 02-15: Autorización previa de cheques ────────────────────────────────────

@pytest.mark.asyncio
async def test_record_check_requires_exact_authorization_and_consumes_it():
    from api.src.checks.service import record_check, cancel_cheque_authorization

    cid = uuid.uuid4()
    cust_id = uuid.uuid4()
    chk_data = CheckCreate(
        company_id=cid,
        customer_id=cust_id,
        tipo="cheque",
        numero="123456",
        monto=Decimal("1500000"),
        fecha_vencimiento=date.today() + timedelta(days=15),
    )

    # Sin autorización -> ValueError
    db = AsyncMock()
    db.execute.return_value = _scalar_result(None)
    with pytest.raises(ValueError, match="autorización previa"):
        await record_check(db, chk_data, require_authorization=True)

    # Monto distinto -> ValueError
    wrong_auth = ChequeAuthorization(
        id=uuid.uuid4(), company_id=cid, customer_id=cust_id, numero="123456",
        monto=Decimal("1400000"), estado="pendiente", autorizado_por=uuid.uuid4(),
    )
    db.execute.return_value = _scalar_result(wrong_auth)
    with pytest.raises(ValueError, match="autorización previa"):
        await record_check(db, chk_data, require_authorization=True)

    # Monto exacto -> crea cheque y marca autorización como usada
    good_auth = ChequeAuthorization(
        id=uuid.uuid4(), company_id=cid, customer_id=cust_id, numero="123456",
        monto=Decimal("1500000"), estado="pendiente", autorizado_por=uuid.uuid4(),
    )
    db.execute.return_value = _scalar_result(good_auth)
    await record_check(db, chk_data, require_authorization=True)
    assert good_auth.estado == "usado"
    assert good_auth.used_at is not None

    # No permite anular autorización ya usada
    db.execute.return_value = _scalar_result(good_auth)
    cancel_res = await cancel_cheque_authorization(db, str(cid), str(good_auth.id))
    assert "error" in cancel_res

    # Excepción auditada sin autorización previa -> permite y registra motivo
    db.execute.return_value = _scalar_result(None)
    exc_uid = uuid.uuid4()
    added = []
    db.add = MagicMock(side_effect=added.append)
    chk_exc = await record_check(
        db, chk_data, require_authorization=True,
        exception_by=exc_uid, exception_motivo="Autorizó dueño por teléfono",
    )
    assert "Excepción sin autorización previa" in (chk_exc.observaciones or "")
    assert any("Excepción sin autorización previa" in (getattr(x, "motivo", None) or "") for x in added)


@pytest.mark.asyncio
async def test_create_ar_defaults_to_15_days():
    from api.src.accounts_receivable.service import create_accounts_receivable_for_sale

    db = AsyncMock()
    emision = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    await create_accounts_receivable_for_sale(
        db, str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4()),
        Decimal("500000"), "001-001-0000001", fecha_emision=emision,
    )
    deuda, factura = (c.args for c in db.execute.call_args_list)
    assert "INSERT INTO accounts_receivable" in str(deuda[0]) and deuda[1]["fecha_vencimiento"] == date(2026, 12, 25)
    assert "UPDATE sales SET fecha_vencimiento" in str(factura[0]) and factura[1]["v"] == date(2026, 12, 25)
