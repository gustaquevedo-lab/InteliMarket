"""Tests Etapa 3 (3.1 cuenta corriente, 3.2 SueldOK, 3.3 metas, 3.4 comisiones)."""
from __future__ import annotations

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from api.src.employee_accounts.service import (
    compute_installments,
    add_months,
    validate_vencimiento_not_too_old,
    cancel_movement,
)
from api.src.sueldok import service as sueldok_service
from api.src.commissions import service as comm_service
from api.src.integrated_finance import auto_posting


# ── 3.1 Cuenta corriente & cuotas (10-02, 10-03, 10-06) ─────────────────────

def test_compute_installments_legacy_examples():
    assert compute_installments(4_101_067, 4) == [1_041_067, 1_020_000, 1_020_000, 1_020_000]
    assert sum(compute_installments(4_101_067, 4)) == 4_101_067

    assert compute_installments(2_503_250, 5) == [503_250, 500_000, 500_000, 500_000, 500_000]
    assert sum(compute_installments(2_503_250, 5)) == 2_503_250

    assert compute_installments(150_000, 1) == [150_000]

    small = compute_installments(25_000, 3)
    assert all(isinstance(x, int) for x in small)
    assert sum(small) == 25_000


def test_add_months_end_of_month():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2026, 12, 15), 1) == date(2027, 1, 15)


def test_validate_vencimiento_10_days_rule():
    today = date(2026, 12, 25)
    validate_vencimiento_not_too_old(today - timedelta(days=10), today=today)
    with pytest.raises(ValueError, match="10 dias"):
        validate_vencimiento_not_too_old(today - timedelta(days=11), today=today)


def test_cancel_movement_creates_counter_and_blocks_closed():
    async def _run():
        # Closed period blocks cancel
        db = AsyncMock()
        r_closed = MagicMock()
        r_closed.first.return_value = SimpleNamespace(
            id="m1", closed=True, cerrado=True, anulado=False, signo="debito", monto=100000,
        )
        db.execute.return_value = r_closed
        with pytest.raises(ValueError, match="cerrado"):
            await cancel_movement(db, "00000000-0000-0000-0000-000000000010", "m1", "Error de carga", "u1")

        # Open period inserts counter-movement and preserves original monto
        db2 = AsyncMock()
        orig = SimpleNamespace(
            id="m2", employee_user_id=None, employee_codigo="100", employee_nombre="Juan",
            cedula="123456", tipo="anticipo", signo="debito", monto=250000,
            route_session_id=None, concepto="Anticipo caja", referencia="R1", tercero_nombre=None,
            periodo_id="p1", periodo_ym="2026-12", fecha=date(2026, 12, 10),
            fecha_vencimiento=date(2026, 12, 31), cerrado=False, anulado=False,
        )
        r_open = MagicMock()
        r_open.first.return_value = orig
        db2.execute.side_effect = [r_open, MagicMock(), MagicMock()]
        res = await cancel_movement(db2, "00000000-0000-0000-0000-000000000010", "m2", "Duplicado", "u1")
        assert res["monto_original_preservado"] == 250000
        assert res["signo_contra"] == "credito"
        assert res["anulado"] is True
        # Ensure original amount wasn't overwritten to 0 in UPDATE
        update_sql = str(db2.execute.call_args_list[2].args[0])
        assert "monto = 0" not in update_sql.lower()

    asyncio.run(_run())


# ── 3.2 SueldOK (10-11, 10-12, 10-13, 10-14, 10-21) ─────────────────────────

def _fila(cod, ci, **k):
    return {"cedula": ci, "employee_codigo": cod, "employee_nombre": f"P{cod}", **{c: 0 for c in (
        "anticipos_gs", "cuotas_gs", "consumos_gs", "terceros_gs", "faltantes_gs", "sobrantes_gs", "saldo_negativo_anterior_gs")}, **k}


def _enviar(respuesta, filas, ya=()):
    per, movs, prev = MagicMock(), MagicMock(), MagicMock()
    per.first.return_value = SimpleNamespace(id="p1", estado="abierto", fecha_inicio=date(2026, 12, 1), fecha_fin=date(2026, 12, 31))
    movs.mappings.return_value.all.return_value, prev.all.return_value = filas, list(ya)
    db = AsyncMock(execute=AsyncMock(side_effect=[per, movs, prev, MagicMock(), MagicMock()]))
    with patch.object(sueldok_service, "_llamar_sueldok", new=AsyncMock(side_effect=respuesta)) as api:
        return asyncio.run(sueldok_service.send_period_novedades(db, "00000000-0000-0000-0000-000000000010", "2026-12")), api, db


def test_novedades_caido_queda_pendiente():
    res, _, db = _enviar(sueldok_service.SueldokNoResponde("SueldOK no responde"), [_fila("10", "111", anticipos_gs=500)])
    assert (res["status"], res["synced"], res["message"]) == ("pendiente", False, "SueldOK no responde")
    assert db.execute.await_count == 4  # el período no pasa a enviado


def test_novedades_manda_el_neto_y_avisa_lo_que_no_entra():
    filas = [_fila("10", "111", anticipos_gs=500, faltantes_gs=20, sobrantes_gs=5), _fila("11", "222", sobrantes_gs=7), _fila("12", "333", cuotas_gs=90)]
    resp = lambda *a, json: {"inserted": 2, "updated": 0, "unmatchedCi": [{"ci": "333", "ticketReference": "IM-2026-12-12"}]}
    res, api, _ = _enviar(resp, filas, ya=[("13", "444", "P13")])
    deudas = {d["ticketReference"]: d["amount"] for d in api.await_args.kwargs["json"]["debts"]}
    assert deudas == {"IM-2026-12-10": 515, "IM-2026-12-12": 90, "IM-2026-12-13": 0}   # al 13 se le anuló todo: se corrige a cero
    assert [x["monto"] for x in res["a_favor"]] == [7] and [x["employee_codigo"] for x in res["sin_encontrar"]] == ["12"]
    assert res["status"] == "pendiente"


def _planilla(items, nov, **k):
    p = {"periodo": "2026-12", "status": "approved", "type": "monthly", "items": items, **k}
    nov = [{**n, "descuento_gs": sueldok_service.descuento_neto(n)} for n in nov]
    with patch.object(sueldok_service, "_llamar_sueldok", new=AsyncMock(return_value={"approvedPayroll": p})), \
         patch.object(sueldok_service, "send_period_novedades", new=AsyncMock(return_value={"payload": {"novedades": nov}})):
        return asyncio.run(sueldok_service.traer_planilla(AsyncMock(), "c", "2026-12"))


def _item(ci, bruto, desc, bonus=0, **k):
    ips = round((bruto - bonus) * .09)
    return {"ci": ci, "nombre": ci, "totalGross": bruto, "bonus": bonus, "ipsWorker": ips, "ipsEmployer": round((bruto - bonus) * .165), "commercialDeduction": desc, "totalNet": bruto - ips - desc, **k}


def test_la_planilla_propone_un_cierre_que_balancea():
    nov = [_fila("10", "1.111", anticipos_gs=500), _fila("11", "222", anticipos_gs=2000), _fila("12", "333", sobrantes_gs=7)]
    r = _planilla([_item("1111", 1000, 500), _item("222", 1000, 2000), _item("333", 1007, 0, bonus=7), _item("444", 1000, 0)], nov)
    c = r["cierre"]
    assert r["diferencias"] == [] and c["saldos_negativos_detalle"] == [{"employee_codigo": "11", "employee_nombre": "P11", "monto": 1090}]
    assert c["sueldos_jornales"] == 4000 and c["anticipos_descontados"] == 2493
    assert c["sueldos_jornales"] + c["aporte_patronal"] + c["saldos_negativos_total"] == c["ips_total"] + c["anticipos_descontados"] + c["sueldos_a_pagar"]


def test_la_planilla_muestra_las_diferencias():
    nov = [_fila("10", "111", anticipos_gs=500), _fila("11", "222", anticipos_gs=90)]
    d = _planilla([_item("111", 1000, 400)], nov)["diferencias"]
    assert [(x["cuenta_personal"], x["sueldok"]) for x in d] == [(500, 400), (90, None)]
    with pytest.raises(ValueError, match="borrador"):
        _planilla([], [], status="calculated")
    with pytest.raises(ValueError, match="todavía no tiene"):
        _planilla([], [], periodo="2026-11")


def test_un_vendedor_no_ve_sueldos_ni_entra_a_sueldok(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api.src.auth.middleware import require_auth
    from api.src.db import get_db
    from api.src.sueldok.router import permisos, router
    monkeypatch.setattr(permisos, "regla_empresa", AsyncMock(return_value=True))
    monkeypatch.setattr(permisos, "tiene_permiso", AsyncMock(return_value=False))
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_auth] = lambda: {"sub": "u", "rol": "vendedor", "company_id": "c"}
    app.dependency_overrides[get_db] = lambda: None
    c = TestClient(app)
    b = "/api/v1/sueldok"
    assert [c.get(b + "/live-overview").status_code, c.post(b + "/live-sso", json={}).status_code, c.get(b + "/sync-config").status_code,
            c.get(b + "/periods/2026-12/planilla").status_code] == [403] * 4


def test_receive_closing_blocks_unbalanced_and_pre_month_end_and_posts_accounts():
    async def _run():
        # 1. Pre-month-end close blocked
        db = AsyncMock()
        p_future = MagicMock()
        p_future.first.return_value = SimpleNamespace(
            id="p1", estado="abierto", fecha_inicio=date(2099, 12, 1), fecha_fin=date(2099, 12, 31),
        )
        db.execute.return_value = p_future
        with pytest.raises(ValueError, match="antes de su fecha fin"):
            await sueldok_service.receive_period_closing(db, "00000000-0000-0000-0000-000000000010", "2099-12", {})

        # 2. Unbalanced entry blocked
        db2 = AsyncMock()
        p_past = MagicMock()
        p_past.first.return_value = SimpleNamespace(
            id="p1", estado="abierto", fecha_inicio=date(2026, 11, 1), fecha_fin=date(2026, 11, 30),
        )
        p_past.scalar.return_value = None
        db2.execute.return_value = p_past
        with pytest.raises(ValueError, match="no balancea"):
            await sueldok_service.receive_period_closing(
                db2, "00000000-0000-0000-0000-000000000010", "2026-11",
                {"sueldos_jornales": 1_000_000, "sueldos_a_pagar": 900_000},
            )

        # 3. Balanced closing posts exact accounts and carries forward negative balance (10-12)
        db3 = AsyncMock()
        p_nov = MagicMock()
        p_nov.first.return_value = SimpleNamespace(
            id="p-nov", estado="abierto", fecha_inicio=date(2026, 11, 1), fecha_fin=date(2026, 11, 30),
        )
        je_res = MagicMock()
        je_res.first.return_value = SimpleNamespace(id="je-1")
        next_p_res = MagicMock()
        next_p_res.first.return_value = SimpleNamespace(id="p-dec", estado="abierto")
        persona = MagicMock()
        persona.mappings.return_value.first.return_value = {"codigo": "77", "nombre": "Pedro", "cedula": "999"}
        sin_anterior, pend = MagicMock(scalar=MagicMock(return_value=None)), MagicMock(scalar=MagicMock(return_value=100_000_000))
        db3.execute.side_effect = [p_nov, sin_anterior, pend, je_res, next_p_res, persona, MagicMock(), MagicMock(), MagicMock()]

        with patch.object(sueldok_service, "post_payroll_closing_entry", new=AsyncMock(return_value=True)) as mock_post:
            res = await sueldok_service.receive_period_closing(
                db3, "00000000-0000-0000-0000-000000000010", "2026-11",
                {
                    "sueldos_jornales": 300_000_000,
                    "personal_superior": 15_000_000,
                    "comisiones": 50_000_000,
                    "aporte_patronal": 49_500_000,
                    "saldos_negativos_total": 500_000,
                    "ips_total": 76_500_000,
                    "anticipos_descontados": 100_000_000,
                    "sueldos_a_pagar": 238_500_000,
                    "aguinaldo_provision": 26_250_000,
                    "saldos_negativos_detalle": [
                        {"cedula": "999", "employee_codigo": "77", "employee_nombre": "Pedro", "monto": 500_000}
                    ],
                },
                user_id="u-admin",
            )
            assert res["estado"] == "cerrado"
            assert res["saldos_negativos_arrastrados"] == 1
            assert res["siguiente_periodo"] == "2026-12"
            assert res["asiento_posteado"] is True
            assert mock_post.await_count == 1

    asyncio.run(_run())


@pytest.mark.parametrize("anterior,pendiente,cambio,error", [
    ("2026-10", 100, {}, "Primero hay que cerrar el período 2026-10"),
    (None, 150, {}, "no coinciden con lo pendiente"),          # un anticipo cargado después de enviar las novedades
    (None, 100, {"saldos_negativos_detalle": []}, "no coincide con el detalle"),
])
def test_el_cierre_no_pierde_anticipos_ni_saldos(anterior, pendiente, cambio, error):
    per, ant, pen = MagicMock(), MagicMock(), MagicMock()
    per.first.return_value = SimpleNamespace(id="p", estado="abierto", fecha_inicio=date(2026, 11, 1), fecha_fin=date(2026, 11, 30))
    ant.scalar.return_value, pen.scalar.return_value = anterior, pendiente
    db = AsyncMock(execute=AsyncMock(side_effect=[per, ant, pen]))
    cierre = {"sueldos_jornales": 80, "saldos_negativos_total": 20, "anticipos_descontados": 100,
              "saldos_negativos_detalle": [{"employee_codigo": "77", "monto": 20}], **cambio}
    with pytest.raises(ValueError, match=error):
        asyncio.run(sueldok_service.receive_period_closing(db, "00000000-0000-0000-0000-000000000010", "2026-11", cierre))


def test_post_payroll_closing_entry_accounts():
    async def _run():
        engine = MagicMock()
        engine.post = AsyncMock(return_value=True)
        ok = await auto_posting.post_payroll_closing_entry(
            engine, date(2026, 11, 30), "2026-11",
            ref_id=__import__("uuid").uuid4(),
            sueldos_jornales=Decimal("1000"),
            aporte_patronal=Decimal("165"),
            ips_total=Decimal("255"),
            anticipos_descontados=Decimal("100"),
            sueldos_a_pagar=Decimal("810"),
            aguinaldo_provision=Decimal("83"),
        )
        assert ok is True
        lines = engine.post.call_args.args[4]
        codes = {c for c, _, _ in lines}
        assert {"4222", "4224", "42221", "2141", "1131", "2142", "2147"} == codes

    asyncio.run(_run())


# ── 3.4 Comisiones (10-17..10-20) ───────────────────────────────────────────

def test_batch_commissions_retired():
    async def _run():
        db = AsyncMock()
        with pytest.raises(RuntimeError, match="retirado"):
            await comm_service.calculate_batch_commissions(db, "00000000-0000-0000-0000-000000000010")
        assert db.add.call_count == 0

    asyncio.run(_run())


def test_monthly_commission_base_excludes_4059_and_adjusts_credit():
    async def _run():
        db = AsyncMock()
        r_sales = MagicMock()
        r_sales.mappings.return_value.all.return_value = [
            {
                "vendedor_codigo": "4413", "vendedor_nombre": "Carlos",
                "facturas_cnt": 50, "devoluciones_cnt": 5, "nc_descuento_excl_cnt": 2,
                "venta_bruta_con_iva": Decimal("110000000"), "devoluciones_con_iva": Decimal("11000000"),
                "venta_bruta_sin_iva": Decimal("100000000"), "devoluciones_sin_iva": Decimal("10000000"),
                "nc_descuento_sin_iva": Decimal("2000000"),
            }
        ]
        r_aj = MagicMock()
        fila = lambda tipo, monto: {"tipo": tipo, "vendedor_codigo": "4413", "receivable_id": "r", "sale_id": None, "numero": "1", "vence": date(2026, 9, 1), "monto": Decimal(monto)}
        r_aj.mappings.return_value.all.return_value = [fila("descuento_mora", "4000000.2"), fila("descuento_mora", "1000000"), fila("reintegro_cobro", "1000000")]
        db.execute.side_effect = [r_sales, r_aj]

        res = await comm_service.get_monthly_commission_base(db, "00000000-0000-0000-0000-000000000010", "2026-11")
        assert "4059" in res["excluded_codes"]
        # Verify ceiling rounding (gs): 5000000.2 -> 5000001
        item = res["items"][0]
        assert item["venta_neta_sin_iva_gs"] == 90_000_000
        assert item["descuento_credito_mora_gs"] == 5_000_001
        assert item["reintegro_credito_cobrado_gs"] == 1_000_000
        assert item["base_comisionable_gs"] == 85_999_999

    asyncio.run(_run())


def test_aug17_simulation_blocked_from_approval_without_owner_flag():
    async def _run():
        db = AsyncMock()
        r_set = MagicMock()
        r_set.first.return_value = SimpleNamespace(
            id="s1", estado="simulacion", modo="simulacion_reglas_agosto",
            requiere_aprobacion_dueno=True, total_liquidado_gs=97_200_000, periodo_anho=2026, periodo_mes=11, vendedor_codigo="4413",
            ajustes_credito=[{"tipo": "descuento_mora", "receivable_id": "r", "sale_id": None, "numero": "306", "monto_gs": 100}],
        )
        db.execute.return_value = r_set
        with pytest.raises(ValueError, match="aprobación explícita del dueño"):
            await comm_service.approve_monthly_settlement(
                db, "00000000-0000-0000-0000-000000000010", "s1", "u1", aprobacion_dueno_confirmada=False,
            )

        db2 = AsyncMock()
        db2.execute.side_effect = [r_set, MagicMock(), MagicMock()]
        ok = await comm_service.approve_monthly_settlement(
            db2, "00000000-0000-0000-0000-000000000010", "s1", "u1", aprobacion_dueno_confirmada=True,
        )
        assert ok["estado"] == "aprobada"

        # la misma factura en dos liquidaciones aprobadas: la segunda se frena
        repetida = MagicMock()
        repetida.first.return_value = None
        db3 = AsyncMock()
        db3.execute.side_effect = [r_set, MagicMock(), repetida]
        with pytest.raises(ValueError, match="306 ya se ajustó"):
            await comm_service.approve_monthly_settlement(
                db3, "00000000-0000-0000-0000-000000000010", "s1", "u1", aprobacion_dueno_confirmada=True)

    asyncio.run(_run())


# ── Pagos (10-14, 10-21) ────────────────────────────────────────────────────

def test_la_liquidacion_se_asienta_por_concepto_y_no_admite_diferencias():
    from api.src.sueldok.pagos import lineas_liquidacion
    liq = {"nombre": "P", "montoNeto": 353940, "proporcionalSalario": 2435200, "vacaciones": 710267, "preaviso": -1522000,
           "aguinaldo": 1919008, "proporcionalIps": 301356, "descuentoAnticipos": 2887179}
    assert {c: m for c, _, m, _ in lineas_liquidacion(liq)} == {"4222": 2435200, "4229": 710267, "4226": -1522000, "2147": 1919008, "2141": 301356, "1131": 2887179}
    with pytest.raises(ValueError, match="sin concepto"):
        lineas_liquidacion({**liq, "montoNeto": 353941})


def test_sin_cuenta_bancaria_se_paga_en_efectivo():
    from api.src.sueldok.pagos import _medio, _persona
    medio = lambda **k: _medio(_persona({"nombre": "P", "ci": "1", **k}, 1))
    assert medio(bank="X", bankAccount="1") == "transferencia"
    assert medio(bank="X") == medio(bank="X", bankAccount="1", paymentMethod="efectivo") == "efectivo"
    assert medio(paymentMethod="cheque") == "cheque"


def test_un_anticipo_de_sueldok_no_bloquea_la_planilla():
    nov = [_fila("10", "111", anticipos_gs=500, origen_sueldok_gs=300)]
    r = _planilla([_item("111", 10000, 500, loanDeduction=300, totalNet=10000 - 900 - 800)], nov)
    assert r["diferencias"] == [] and r["cierre"]["anticipos_descontados"] == 800


def test_retenciones_a_depositar_de_la_planilla():
    from api.src.sueldok.pagos import retenciones_de
    it = {"ci": "1.234", "nombre": "P", "judicialDeduction": 700000, "otherDeduction": 150000}
    otros = lambda **k: {"otherDeductions": [{"id": "o1", "ci": "1234", "amount": 150000, "status": "active", "thirdPartyName": "X", **k}]}
    claves = lambda plan: {r["clave"]: r["monto"] for r in retenciones_de(it, plan, "2026-12")}
    judicial = {"ret:2026-12:1234:judicial": 700000}
    assert claves(otros()) == {**judicial, "ret:2026-12:1234:o1": 150000}
    # sin nombre del tercero, o con un importe que no es el descontado, no se inventa a quién pagarle
    assert claves(otros(thirdPartyName="")) == claves(otros(amount=1)) == claves({}) == judicial


def test_la_planilla_dice_que_retencion_falta_pagar():
    r = _planilla([_item("111", 10000, 500, judicialDeduction=300, totalNet=10000 - 900 - 800)], [_fila("10", "111", anticipos_gs=500)])
    assert "judicial" in r["diferencias"][0]["motivo"]


def test_reenviar_no_manda_deuda_negativa_a_quien_tiene_saldo_a_favor():
    assert sueldok_service._deuda({**_fila("10", "111", sobrantes_gs=7), "descuento_gs": -7}, "2026-12", date(2026, 12, 31))["amount"] == 0
