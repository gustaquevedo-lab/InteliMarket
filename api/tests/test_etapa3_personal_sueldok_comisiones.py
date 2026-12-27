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

def test_send_novedades_unconfigured_returns_pendiente_never_confirmado():
    async def _run():
        db = AsyncMock()
        p_res = MagicMock()
        p_res.first.return_value = SimpleNamespace(
            id="p1", estado="abierto", fecha_inicio=date(2026, 12, 1), fecha_fin=date(2026, 12, 31),
        )
        m_res = MagicMock()
        m_res.mappings.return_value.all.return_value = [
            {
                "cedula": "111222", "employee_codigo": "10", "employee_nombre": "Ana",
                "anticipos_gs": 500000, "cuotas_gs": 0, "consumos_gs": 0, "terceros_gs": 0,
                "faltantes_gs": 10000, "sobrantes_gs": 0, "saldo_negativo_anterior_gs": 0,
            }
        ]
        cfg_res = MagicMock()
        cfg_res.mappings.return_value.first.return_value = None
        db.execute.side_effect = [p_res, m_res, cfg_res, MagicMock()]
        res = await sueldok_service.send_period_novedades(db, "00000000-0000-0000-0000-000000000010", "2026-12")
        assert res["status"] == "pendiente"
        assert res["synced"] is False
        assert res["employees_count"] == 1

    asyncio.run(_run())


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
        r_mora = MagicMock()
        r_mora.mappings.return_value.all.return_value = [
            {"vendedor_codigo": "4413", "mora_sin_iva": Decimal("5000000.2"), "facturas_mora": 2}
        ]
        r_reint = MagicMock()
        r_reint.mappings.return_value.all.return_value = [
            {"vendedor_codigo": "4413", "reintegro_sin_iva": Decimal("1000000"), "facturas_reint": 1}
        ]
        db.execute.side_effect = [r_sales, r_mora, r_reint]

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
            requiere_aprobacion_dueno=True, total_liquidado_gs=97_200_000,
        )
        db.execute.return_value = r_set
        with pytest.raises(ValueError, match="aprobación explícita del dueño"):
            await comm_service.approve_monthly_settlement(
                db, "00000000-0000-0000-0000-000000000010", "s1", "u1", aprobacion_dueno_confirmada=False,
            )

        db2 = AsyncMock()
        db2.execute.side_effect = [r_set, MagicMock()]
        ok = await comm_service.approve_monthly_settlement(
            db2, "00000000-0000-0000-0000-000000000010", "s1", "u1", aprobacion_dueno_confirmada=True,
        )
        assert ok["estado"] == "aprobada"

    asyncio.run(_run())
