import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.services import whatsapp_sender_service as sender


def configure_settings(monkeypatch):
    settings = SimpleNamespace(
        whatsapp_access_token="test-access-token",
        whatsapp_phone_number_id="123456789",
        whatsapp_api_version="vXX.X",
    )

    monkeypatch.setattr(sender, "get_settings", lambda: settings)

    return settings


def mock_http_client(monkeypatch, response):
    mock_client = SimpleNamespace(
        post=AsyncMock(return_value=response),
    )

    class MockAsyncClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return mock_client

        async def __aexit__(self, exc_type, exc, tb):
            return None

    monkeypatch.setattr(
        sender.httpx,
        "AsyncClient",
        MockAsyncClient,
    )

    return mock_client


def test_send_text_message_success(monkeypatch):
    configure_settings(monkeypatch)

    response = httpx.Response(
        200,
        json={
            "messages": [
                {"id": "wamid.test-message-id"},
            ],
        },
        request=httpx.Request(
            "POST",
            "https://graph.facebook.com/",
        ),
    )

    mock_client = mock_http_client(monkeypatch, response)

    result = asyncio.run(
        sender.send_whatsapp_text_message(
            recipient="919876543210",
            text="Your complaint has been received.",
        )
    )

    assert result["messages"][0]["id"] == "wamid.test-message-id"

    mock_client.post.assert_awaited_once()

    call = mock_client.post.call_args

    assert call.args[0] == ("https://graph.facebook.com/vXX.X/123456789/messages")

    assert call.kwargs["headers"]["Authorization"] == ("Bearer test-access-token")

    assert call.kwargs["json"]["to"] == "919876543210"
    assert call.kwargs["json"]["type"] == "text"
    assert call.kwargs["json"]["text"]["body"] == ("Your complaint has been received.")


def test_send_interactive_message_success(monkeypatch):
    configure_settings(monkeypatch)

    response = httpx.Response(
        200,
        json={"messages": [{"id": "wamid.interactive-id"}]},
        request=httpx.Request(
            "POST",
            "https://graph.facebook.com/",
        ),
    )
    mock_client = mock_http_client(monkeypatch, response)
    buttons = [
        {"id": "complaint_add_more", "title": "Yes, add details"},
        {"id": "complaint_submit", "title": "No, submit"},
    ]

    result = asyncio.run(
        sender.send_whatsapp_interactive_message(
            recipient="919876543210",
            text="Would you like to add more details to your complaint?",
            buttons=buttons,
        )
    )

    assert result["messages"][0]["id"] == "wamid.interactive-id"
    call = mock_client.post.call_args
    assert call.args[0] == ("https://graph.facebook.com/vXX.X/123456789/messages")
    assert call.kwargs["headers"]["Authorization"] == ("Bearer test-access-token")
    assert call.kwargs["json"] == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": "919876543210",
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": "Would you like to add more details to your complaint?"},
            "action": {
                "buttons": [
                    {
                        "type": "reply",
                        "reply": {
                            "id": "complaint_add_more",
                            "title": "Yes, add details",
                        },
                    },
                    {
                        "type": "reply",
                        "reply": {
                            "id": "complaint_submit",
                            "title": "No, submit",
                        },
                    },
                ],
            },
        },
    }


def test_send_list_message_success(monkeypatch):
    configure_settings(monkeypatch)
    response = httpx.Response(
        200,
        json={"messages": [{"id": "wamid.list-id"}]},
        request=httpx.Request("POST", "https://graph.facebook.com/"),
    )
    mock_client = mock_http_client(monkeypatch, response)
    rows = [
        {
            "id": "c1",
            "title": "CMP-000001",
            "description": "Water leak · 17 Dec 2026",
        },
        {"id": "c2", "title": "CMP-000002", "description": "Road damage"},
    ]

    result = asyncio.run(
        sender.send_whatsapp_list_message(
            recipient="919876543210",
            text="Select a complaint to view its current status and details.",
            rows=rows,
        )
    )

    assert result["messages"][0]["id"] == "wamid.list-id"
    call = mock_client.post.call_args
    assert call.kwargs["json"] == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": "919876543210",
        "type": "interactive",
        "interactive": {
            "type": "list",
            "header": {"type": "text", "text": "Recent complaints"},
            "body": {
                "text": "Select a complaint to view its current status and details."
            },
            "action": {
                "button": "View complaints",
                "sections": [
                    {
                        "title": "Latest complaints",
                        "rows": rows,
                    }
                ],
            },
        },
    }


def test_send_template_message_builds_ordered_meta_payload(monkeypatch):
    configure_settings(monkeypatch)
    response = httpx.Response(
        200,
        json={"messages": [{"id": "wamid.template-id"}]},
        request=httpx.Request("POST", "https://graph.facebook.com/"),
    )
    mock_client = mock_http_client(monkeypatch, response)

    result = asyncio.run(
        sender.send_whatsapp_template_message(
            recipient="919876543210",
            template_name="worker_invitation",
            language_code="en_US",
            body_parameters=["Asha", "North Department"],
            components=[
                {
                    "type": "header",
                    "parameters": [{"type": "text", "text": "Account update"}],
                },
                {
                    "type": "button",
                    "sub_type": "url",
                    "index": "0",
                    "parameters": [{"type": "text", "text": "invite-token"}],
                },
            ],
        )
    )

    assert result["messages"][0]["id"] == "wamid.template-id"
    assert mock_client.post.call_args.kwargs["json"] == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": "919876543210",
        "type": "template",
        "template": {
            "name": "worker_invitation",
            "language": {"code": "en_US"},
            "components": [
                {
                    "type": "header",
                    "parameters": [{"type": "text", "text": "Account update"}],
                },
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": "Asha"},
                        {"type": "text", "text": "North Department"},
                    ],
                },
                {
                    "type": "button",
                    "sub_type": "url",
                    "index": "0",
                    "parameters": [{"type": "text", "text": "invite-token"}],
                },
            ],
        },
    }


def test_send_template_message_supports_quick_reply_button(monkeypatch):
    configure_settings(monkeypatch)
    mock_client = mock_http_client(
        monkeypatch,
        httpx.Response(
            200,
            json={"messages": [{"id": "wamid.template-quick-reply"}]},
            request=httpx.Request("POST", "https://graph.facebook.com/"),
        ),
    )

    asyncio.run(
        sender.send_whatsapp_template_message(
            recipient="919876543210",
            template_name="worker_update",
            language_code="en",
            components=[
                {
                    "type": "button",
                    "sub_type": "quick_reply",
                    "index": "0",
                    "parameters": [{"type": "payload", "payload": "acknowledged"}],
                },
            ],
        )
    )

    assert mock_client.post.call_args.kwargs["json"]["template"]["components"] == [
        {
            "type": "button",
            "sub_type": "quick_reply",
            "index": "0",
            "parameters": [{"type": "payload", "payload": "acknowledged"}],
        },
    ]


def test_send_template_message_omits_empty_components(monkeypatch):
    configure_settings(monkeypatch)
    mock_client = mock_http_client(
        monkeypatch,
        httpx.Response(
            200,
            json={"messages": [{"id": "wamid.template-no-params"}]},
            request=httpx.Request("POST", "https://graph.facebook.com/"),
        ),
    )

    asyncio.run(
        sender.send_whatsapp_template_message(
            recipient="919876543210",
            template_name="worker_notice",
            language_code="en_US",
        )
    )

    assert "components" not in mock_client.post.call_args.kwargs["json"]["template"]


def test_send_template_message_preserves_plus_prefixed_recipient(monkeypatch):
    configure_settings(monkeypatch)
    mock_client = mock_http_client(
        monkeypatch,
        httpx.Response(
            200,
            json={"messages": [{"id": "wamid.template-plus-recipient"}]},
            request=httpx.Request("POST", "https://graph.facebook.com/"),
        ),
    )

    asyncio.run(
        sender.send_whatsapp_template_message(
            recipient="+919876543210",
            template_name="worker_notice",
            language_code="en_US",
        )
    )

    assert mock_client.post.call_args.kwargs["json"]["to"] == "+919876543210"


@pytest.mark.parametrize(
    ("template_name", "language_code", "body_parameters", "components"),
    [
        ("Invalid Name", "en_US", [], []),
        ("worker_notice", "english", [], []),
        ("worker_notice", "en_US", ["  "], []),
        (
            "worker_notice",
            "en_US",
            [],
            [
                {
                    "type": "button",
                    "sub_type": "url",
                    "index": "0",
                    "parameters": [{"type": "payload", "payload": "token"}],
                },
            ],
        ),
        (
            "worker_notice",
            "en_US",
            [],
            [
                {
                    "type": "button",
                    "sub_type": "quick_reply",
                    "index": "0",
                    "parameters": [{"type": "text", "text": "acknowledged"}],
                },
            ],
        ),
    ],
)
def test_send_template_message_rejects_invalid_requests_before_http(
    monkeypatch,
    template_name,
    language_code,
    body_parameters,
    components,
):
    configure_settings(monkeypatch)
    mock_client = mock_http_client(
        monkeypatch,
        httpx.Response(
            200,
            json={"messages": [{"id": "wamid.unused"}]},
            request=httpx.Request("POST", "https://graph.facebook.com/"),
        ),
    )

    with pytest.raises(sender.WhatsAppSendError, match="Invalid WhatsApp template"):
        asyncio.run(
            sender.send_whatsapp_template_message(
                recipient="919876543210",
                template_name=template_name,
                language_code=language_code,
                body_parameters=body_parameters,
                components=components,
            )
        )

    mock_client.post.assert_not_awaited()


@pytest.mark.parametrize(
    ("setting_name", "error_message"),
    [
        ("whatsapp_access_token", "access token"),
        ("whatsapp_phone_number_id", "phone number ID"),
        ("whatsapp_api_version", "API version"),
    ],
)
def test_send_template_message_rejects_missing_meta_configuration(
    monkeypatch,
    setting_name,
    error_message,
):
    settings = configure_settings(monkeypatch)
    setattr(settings, setting_name, None)
    mock_client = mock_http_client(
        monkeypatch,
        httpx.Response(
            200,
            json={"messages": [{"id": "wamid.unused"}]},
            request=httpx.Request("POST", "https://graph.facebook.com/"),
        ),
    )

    with pytest.raises(sender.WhatsAppSendError, match=error_message):
        asyncio.run(
            sender.send_whatsapp_template_message(
                recipient="919876543210",
                template_name="worker_notice",
                language_code="en_US",
            )
        )

    mock_client.post.assert_not_awaited()


def test_send_template_message_http_rejection_uses_sender_error(monkeypatch):
    configure_settings(monkeypatch)
    mock_http_client(
        monkeypatch,
        httpx.Response(
            400,
            json={"error": {"message": "Template is not approved"}},
            request=httpx.Request("POST", "https://graph.facebook.com/"),
        ),
    )

    with pytest.raises(sender.WhatsAppSendError, match="HTTP 400"):
        asyncio.run(
            sender.send_whatsapp_template_message(
                recipient="919876543210",
                template_name="worker_notice",
                language_code="en_US",
            )
        )


def test_template_message_pre_send_connect_error_is_retryable(monkeypatch):
    configure_settings(monkeypatch)
    request = httpx.Request("POST", "https://graph.facebook.com/messages")
    client = SimpleNamespace(
        post=AsyncMock(
            side_effect=httpx.ConnectError("connection refused", request=request)
        )
    )

    class MockAsyncClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return client

        async def __aexit__(self, exc_type, exc, tb):
            return None

    monkeypatch.setattr(sender.httpx, "AsyncClient", MockAsyncClient)

    with pytest.raises(sender.WhatsAppRetryableSendError):
        asyncio.run(
            sender.send_whatsapp_template_message(
                recipient="919876543210",
                template_name="worker_notice",
                language_code="en_US",
            )
        )


def test_template_message_read_timeout_is_uncertain(monkeypatch):
    configure_settings(monkeypatch)
    request = httpx.Request("POST", "https://graph.facebook.com/messages")
    client = SimpleNamespace(
        post=AsyncMock(side_effect=httpx.ReadTimeout("timed out", request=request))
    )

    class MockAsyncClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return client

        async def __aexit__(self, exc_type, exc, tb):
            return None

    monkeypatch.setattr(sender.httpx, "AsyncClient", MockAsyncClient)

    with pytest.raises(sender.WhatsAppUncertainSendError):
        asyncio.run(
            sender.send_whatsapp_template_message(
                recipient="919876543210",
                template_name="worker_notice",
                language_code="en_US",
            )
        )


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [
            {"id": str(index), "title": f"Complaint {index}"}
            for index in range(11)
        ],
        [{"id": "duplicate", "title": "One"}, {"id": "duplicate", "title": "Two"}],
        [{"id": "1", "title": "T" * 25}],
        [{"id": "1", "title": "Valid", "description": "D" * 73}],
    ],
)
def test_send_list_message_rejects_invalid_rows(monkeypatch, rows):
    configure_settings(monkeypatch)
    mock_client = mock_http_client(
        monkeypatch,
        httpx.Response(
            200,
            json={"messages": [{"id": "wamid.unused"}]},
            request=httpx.Request("POST", "https://graph.facebook.com/"),
        ),
    )

    with pytest.raises(sender.WhatsAppSendError):
        asyncio.run(
            sender.send_whatsapp_list_message(
                recipient="919876543210",
                text="Select a complaint.",
                rows=rows,
            )
        )
    mock_client.post.assert_not_awaited()


def test_send_text_message_http_error(monkeypatch):
    configure_settings(monkeypatch)

    response = httpx.Response(
        400,
        json={"error": {"message": "Invalid recipient"}},
        request=httpx.Request(
            "POST",
            "https://graph.facebook.com/",
        ),
    )

    mock_http_client(monkeypatch, response)

    with pytest.raises(
        sender.WhatsAppSendError,
        match="HTTP 400",
    ):
        asyncio.run(
            sender.send_whatsapp_text_message(
                recipient="919876543210",
                text="Test message",
            )
        )


def test_pre_send_connect_error_is_safely_retryable(monkeypatch):
    configure_settings(monkeypatch)
    request = httpx.Request("POST", "https://graph.facebook.com/messages")
    client = SimpleNamespace(
        post=AsyncMock(
            side_effect=httpx.ConnectError("connection refused", request=request)
        )
    )

    class MockAsyncClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return client

        async def __aexit__(self, exc_type, exc, tb):
            return None

    monkeypatch.setattr(sender.httpx, "AsyncClient", MockAsyncClient)

    with pytest.raises(sender.WhatsAppRetryableSendError):
        asyncio.run(
            sender.send_whatsapp_text_message(
                recipient="919876543210",
                text="Test message",
            )
        )


def test_read_timeout_after_possible_transmission_is_uncertain(monkeypatch):
    configure_settings(monkeypatch)
    request = httpx.Request("POST", "https://graph.facebook.com/messages")
    client = SimpleNamespace(
        post=AsyncMock(side_effect=httpx.ReadTimeout("timed out", request=request))
    )

    class MockAsyncClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return client

        async def __aexit__(self, exc_type, exc, tb):
            return None

    monkeypatch.setattr(sender.httpx, "AsyncClient", MockAsyncClient)

    with pytest.raises(sender.WhatsAppUncertainSendError):
        asyncio.run(
            sender.send_whatsapp_text_message(
                recipient="919876543210",
                text="Test message",
            )
        )


def test_http_429_is_retryable_and_preserves_retry_after(monkeypatch):
    configure_settings(monkeypatch)
    response = httpx.Response(
        429,
        headers={"Retry-After": "75"},
        request=httpx.Request("POST", "https://graph.facebook.com/messages"),
    )
    mock_http_client(monkeypatch, response)

    with pytest.raises(sender.WhatsAppRetryableSendError) as error:
        asyncio.run(
            sender.send_whatsapp_text_message(
                recipient="919876543210",
                text="Test message",
            )
        )

    assert error.value.retry_after == "75"


def test_http_server_error_is_uncertain(monkeypatch):
    configure_settings(monkeypatch)
    response = httpx.Response(
        503,
        request=httpx.Request("POST", "https://graph.facebook.com/messages"),
    )
    mock_http_client(monkeypatch, response)

    with pytest.raises(sender.WhatsAppUncertainSendError, match="HTTP 503"):
        asyncio.run(
            sender.send_whatsapp_text_message(
                recipient="919876543210",
                text="Test message",
            )
        )


def test_send_text_message_missing_token(monkeypatch):
    settings = configure_settings(monkeypatch)
    settings.whatsapp_access_token = None

    with pytest.raises(
        sender.WhatsAppSendError,
        match="access token is not configured",
    ):
        asyncio.run(
            sender.send_whatsapp_text_message(
                recipient="919876543210",
                text="Test message",
            )
        )
