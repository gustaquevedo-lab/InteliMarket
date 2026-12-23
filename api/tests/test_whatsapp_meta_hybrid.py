import hashlib
import hmac
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from api.src.whatsapp.meta_cloud_client import (
    MetaCloudClient,
    is_meta_configured,
    parse_meta_webhook_payload,
    resolve_meta_credentials,
    verify_meta_signature,
)


def test_resolve_meta_credentials_and_configured_flag():
    creds = resolve_meta_credentials({
        "phone_number_id": "123456789",
        "access_token": "EAAG_test_token",
        "waba_id": "987654321",
    })
    assert creds["phone_number_id"] == "123456789"
    assert creds["access_token"] == "EAAG_test_token"
    assert creds["waba_id"] == "987654321"
    assert is_meta_configured(creds) is True
    assert is_meta_configured({"phone_number_id": "", "access_token": ""}) is False


def test_verify_meta_signature():
    secret = "super_app_secret"
    body = b'{"entry":[]}'
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    assert verify_meta_signature(body, f"sha256={digest}", secret) is True
    assert verify_meta_signature(body, "sha256=deadbeef", secret) is False
    assert verify_meta_signature(body, None, secret) is False
    # Sin secret configurado no bloquea
    assert verify_meta_signature(body, None, "") is True


def test_parse_meta_webhook_payload_messages_reactions_and_statuses():
    sample = {
        "entry": [{
            "changes": [{
                "value": {
                    "metadata": {"phone_number_id": "111222333"},
                    "contacts": [{"wa_id": "595981555666", "profile": {"name": "Juan Perez"}}],
                    "messages": [
                        {
                            "from": "595981555666",
                            "id": "wamid.msg1",
                            "type": "text",
                            "text": {"body": "Hola, quiero el descuento"},
                            "context": {"id": "wamid.prev0"},
                        },
                        {
                            "from": "595981555666",
                            "id": "wamid.react1",
                            "type": "reaction",
                            "reaction": {"message_id": "wamid.msg1", "emoji": "❤️"},
                        },
                    ],
                    "statuses": [
                        {
                            "id": "wamid.out1",
                            "status": "delivered",
                            "recipient_id": "595981555666",
                            "timestamp": "1700000000",
                        }
                    ],
                }
            }]
        }]
    }
    parsed = parse_meta_webhook_payload(sample)
    assert len(parsed["messages"]) == 1
    assert parsed["messages"][0]["from_phone"] == "595981555666"
    assert parsed["messages"][0]["push_name"] == "Juan Perez"
    assert parsed["messages"][0]["content"] == "Hola, quiero el descuento"
    assert parsed["messages"][0]["reply_to_message_id"] == "wamid.prev0"

    assert len(parsed["reactions"]) == 1
    assert parsed["reactions"][0]["target_message_id"] == "wamid.msg1"
    assert parsed["reactions"][0]["emoji"] == "❤️"

    assert len(parsed["statuses"]) == 1
    assert parsed["statuses"][0]["status"] == "delivered"


@pytest.mark.asyncio
async def test_meta_cloud_client_send_template_mocked():
    client = MetaCloudClient()
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {"messages": [{"id": "wamid.HBgLNTk1OTgx"}]}

    mock_http = AsyncMock()
    mock_http.__aenter__.return_value.post = AsyncMock(return_value=fake_resp)

    with patch("api.src.whatsapp.meta_cloud_client.httpx.AsyncClient", return_value=mock_http):
        res = await client.send_template_message(
            phone="0981555666",
            template_name="te_extranamos_es",
            language_code="es",
            body_params=["Juan", "Asado 20% OFF"],
            cfg_override={"phone_number_id": "111222333", "access_token": "EAAG_TOKEN"},
        )

    assert res["success"] is True
    assert res["provider"] == "meta_cloud"
    assert res["message_id"] == "wamid.HBgLNTk1OTgx"
    called_kwargs = mock_http.__aenter__.return_value.post.call_args.kwargs
    assert called_kwargs["json"]["to"] == "595981555666"
    assert called_kwargs["json"]["template"]["name"] == "te_extranamos_es"
