"""Tests unitarios y de flujo aislado para api/src/plugpay/epix_experiment.py."""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException, Response

from api.src.plugpay import epix_experiment
from api.src.plugpay.models import PlugpayTransaction
from api.src.plugpay.schemas import PixCreateRequest


def _cpf_mod11_valido(cpf: str) -> bool:
    d = "".join(ch for ch in cpf if ch.isdigit())
    if len(d) != 11 or len(set(d)) == 1:
        return False
    for n in (9, 10):
        suma = sum(int(d[i]) * (n + 1 - i) for i in range(n))
        r = (suma * 10) % 11
        dv = 0 if r == 10 else r
        if dv != int(d[n]):
            return False
    return True


def test_trigger_cpf_detection_and_mod11():
    assert _cpf_mod11_valido(epix_experiment.EPIX_TRIGGER_CPF)
    assert epix_experiment.is_epix_cpf("84729163591") is True
    assert epix_experiment.is_epix_cpf("847.291.635-91") is True
    assert epix_experiment.is_epix_cpf("52998224725") is False
    assert epix_experiment.is_epix_cpf("") is False
    assert epix_experiment.is_epix_cpf(None) is False


def test_emv_payload_crc16_and_extract_referencia():
    ref = "a1b2c3d4e5f60718293a4b5c6"
    payload = epix_experiment.build_emv_pix_payload(ref, "14.06")
    assert payload.startswith("000201010212")
    assert "br.gov.bcb.pix" in payload
    assert "EXTRA SUPERMERCADO" in payload
    assert epix_experiment.verify_emv_crc16(payload) is True

    # Extracción desde trama normal, mayúsculas y referencia directa
    assert epix_experiment.extract_referencia_from_payload(payload) == ref
    assert epix_experiment.extract_referencia_from_payload(payload.upper()) == ref
    assert epix_experiment.extract_referencia_from_payload(ref) == ref
    assert epix_experiment.extract_referencia_from_payload(ref.upper()) == ref
    assert epix_experiment.extract_referencia_from_payload("otro-qr-cualquiera") is None


def test_qr_png_and_icon_generation():
    b64 = epix_experiment.generate_qr_base64_png("000201test")
    assert isinstance(b64, str)
    assert len(b64) > 100
    assert not b64.startswith("data:")

    icon180 = epix_experiment._render_icon_png(180)
    icon192 = epix_experiment._render_icon_png(192)
    icon512 = epix_experiment._render_icon_png(512)
    assert icon180.startswith(b"\x89PNG")
    assert icon192.startswith(b"\x89PNG")
    assert icon512.startswith(b"\x89PNG")


def test_app_shell_html_rewrite_and_key_check():
    assert epix_experiment.is_valid_app_key(epix_experiment.EPIX_APP_KEY) is True
    assert epix_experiment.is_valid_app_key("clave-falsa") is False
    assert epix_experiment.is_valid_app_key(None) is False

    sample_html = (
        '<!DOCTYPE html><html><head>'
        '<link rel="icon" type="image/svg+xml" href="/favicon.svg?v=2" />'
        '<link rel="apple-touch-icon" href="/apple-touch-icon.png" />'
        '<meta name="theme-color" content="#0F172A" />'
        '<meta name="apple-mobile-web-app-title" content="InteliMarket" />'
        '<title>InteliMarket — ERP Paraguay</title>'
        '<link rel="manifest" href="/manifest.webmanifest"></head><body></body></html>'
    )
    rewritten = epix_experiment._rewrite_index_html_for_epix(sample_html)
    assert 'href="/manifest.webmanifest"' not in rewritten
    assert f'/api/v1/plugpay/epix/manifest.webmanifest?k={epix_experiment.EPIX_APP_KEY}' in rewritten
    assert f'/api/v1/plugpay/epix/icon-180.png?k={epix_experiment.EPIX_APP_KEY}' in rewritten
    assert '<meta name="apple-mobile-web-app-title" content="e-PIX" />' in rewritten
    assert '<title>e-PIX</title>' in rewritten
    assert 'InteliMarket' not in rewritten

    async def check_404():
        with pytest.raises(HTTPException) as exc:
            await epix_experiment.epix_app_shell("clave-falsa")
        assert exc.value.status_code == 404

    asyncio.run(check_404())


def test_require_epix_dev_user_stealth_404():
    dev = {"email": "dev@superextra.com.py", "nombre": "Dev"}
    assert epix_experiment.require_epix_dev_user(dev) == dev

    dev_upper = {"email": "  DEV@SUPEREXTRA.COM.PY ", "nombre": "Dev"}
    assert epix_experiment.require_epix_dev_user(dev_upper) == dev_upper

    for other_email in ("cajera@superextra.com.py", "admin@superextra.com.py", ""):
        with pytest.raises(HTTPException) as exc:
            epix_experiment.require_epix_dev_user({"email": other_email})
        assert exc.value.status_code == 404


def test_lifecycle_create_pending_approve_and_reject():
    async def run():
        company_id = "00000000-0000-0000-0000-000000000010"
        user = {
            "id": str(uuid.uuid4()),
            "company_id": company_id,
            "email": "cajera1@superextra.com.py",
            "nombre": "Caja Test",
        }
        dev_user = {
            "id": str(uuid.uuid4()),
            "company_id": company_id,
            "email": "dev@superextra.com.py",
            "nombre": "Dev",
        }

        stored: list[PlugpayTransaction] = []

        async def fake_log_transaction(db, cid, **kwargs):
            txn = PlugpayTransaction(
                id=uuid.uuid4(),
                company_id=uuid.UUID(cid),
                created_at=datetime.now(timezone.utc) - timedelta(seconds=150),
                **kwargs,
            )
            stored.append(txn)
            return txn

        db = AsyncMock()
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        def make_exec_result(txn_obj):
            r = MagicMock()
            r.scalar_one_or_none.return_value = txn_obj
            r.scalar_one.return_value = 35235
            return r

        # 1. Crear QR interno (exitosa=False, status=0)
        with (
            patch.object(epix_experiment.plugpay_service, "quote_pix", AsyncMock(return_value={"valorEmBRL": "14.06"})),
            patch.object(epix_experiment, "next_realistic_id_transacao", AsyncMock(return_value=35235)),
            patch.object(epix_experiment.transactions_service, "log_transaction", side_effect=fake_log_transaction),
        ):
            res_create = await epix_experiment.create_internal_pix(
                db,
                user,
                PixCreateRequest(monto=15000, moneda="PYG", customer_cpf="84729163591"),
            )

        assert res_create.ok is True
        assert res_create.data["IdTransacao"] == 35235
        assert res_create.data["valueBRL"] == "14.06"
        assert res_create.data["_epix_internal"] is True
        assert res_create.data["_epix_status"] == 0
        assert len(stored) == 1
        txn = stored[0]
        assert txn.exitosa is False
        ref = txn.referencia_interna
        old_created_at = txn.created_at

        # 2. Polling antes de escanear -> status=0
        db.execute = AsyncMock(side_effect=lambda *a, **kw: make_exec_result(txn))
        st_pending = await epix_experiment.get_internal_pix_status(db, company_id, ref)
        assert st_pending["status"] == 0
        assert st_pending["Status"] == 0

        # 3. Aprobar desde validador e-PIX -> exitosa=True, status=1, created_at refrescado (>120s)
        dec_res = await epix_experiment.epix_decide(
            epix_experiment.EpixDecideRequest(
                referencia_interna=res_create.data["qrCodeCopiaCola"],
                decision="approve",
            ),
            Response(),
            db,
            dev_user,
        )
        assert dec_res["ok"] is True
        assert dec_res["item"]["status"] == 1
        assert txn.exitosa is True
        assert txn.created_at > old_created_at

        # 4. Polling tras aprobar -> status=1
        st_approved = await epix_experiment.get_internal_pix_status(db, company_id, ref)
        assert st_approved["status"] == 1
        assert st_approved["statusDescription"] == "APPROVED"

        # 5. Rechazo sobre segunda transacción -> exitosa=False, status=6
        with (
            patch.object(epix_experiment.plugpay_service, "quote_pix", AsyncMock(side_effect=RuntimeError("offline"))),
            patch.object(epix_experiment, "_fallback_brl_rate", AsyncMock(return_value=1000.0)),
            patch.object(epix_experiment, "next_realistic_id_transacao", AsyncMock(return_value=35236)),
            patch.object(epix_experiment.transactions_service, "log_transaction", side_effect=fake_log_transaction),
        ):
            res_create2 = await epix_experiment.create_internal_pix(
                db,
                user,
                PixCreateRequest(monto=10000, moneda="PYG", customer_cpf="847.291.635-91"),
            )
        assert res_create2.data["valueBRL"] == "10.00"
        txn2 = stored[1]
        db.execute = AsyncMock(side_effect=lambda *a, **kw: make_exec_result(txn2))
        dec_rej = await epix_experiment.epix_decide(
            epix_experiment.EpixDecideRequest(referencia_interna=txn2.referencia_interna, decision="reject"),
            Response(),
            db,
            dev_user,
        )
        assert dec_rej["ok"] is True
        assert dec_rej["item"]["status"] == 6
        assert txn2.exitosa is False

        st_rej = await epix_experiment.get_internal_pix_status(db, company_id, txn2.referencia_interna)
        assert st_rej["status"] == 6
        assert st_rej["statusDescription"] == "CANCELLED"

    asyncio.run(run())
