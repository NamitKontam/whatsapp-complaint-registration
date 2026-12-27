import asyncio
import logging
import smtplib
from email.message import EmailMessage
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call

import pytest
from pydantic import SecretStr

from app.services import email_sender_service as sender


def configure_settings(monkeypatch, **overrides):
    values = {
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "smtp_username": "sender@example.com",
        "smtp_password": "smtp-test-password",
        "smtp_from_email": "sender@example.com",
        "smtp_use_tls": True,
    }
    values.update(overrides)
    if isinstance(values["smtp_password"], str):
        values["smtp_password"] = SecretStr(values["smtp_password"])
    settings = SimpleNamespace(**values)
    monkeypatch.setattr(sender, "get_settings", lambda: settings)
    return settings


def mock_smtp(monkeypatch):
    server = MagicMock()
    server.__enter__.return_value = server
    server.__exit__.return_value = False
    server.send_message.return_value = {}
    smtp_factory = MagicMock(return_value=server)
    monkeypatch.setattr(sender.smtplib, "SMTP", smtp_factory)
    monkeypatch.setattr(
        sender.ssl,
        "create_default_context",
        MagicMock(return_value="test-ssl-context"),
    )
    return server, smtp_factory


def test_send_email_builds_message_and_uses_starttls_before_authentication(
    monkeypatch,
):
    settings = configure_settings(monkeypatch)
    server, smtp_factory = mock_smtp(monkeypatch)

    sender.send_email(
        recipient="recipient@example.com",
        subject="Complaint assigned",
        body="A complaint was assigned to you.",
    )

    smtp_factory.assert_called_once_with(
        "smtp.gmail.com",
        587,
        timeout=sender.SMTP_TIMEOUT_SECONDS,
    )
    assert server.method_calls.index(call.starttls(context="test-ssl-context")) < (
        server.method_calls.index(
            call.login("sender@example.com", settings.smtp_password.get_secret_value())
        )
    )
    server.send_message.assert_called_once()
    message = server.send_message.call_args.args[0]
    assert isinstance(message, EmailMessage)
    assert message["From"] == "sender@example.com"
    assert message["To"] == "recipient@example.com"
    assert message["Subject"] == "Complaint assigned"
    assert message.get_content() == "A complaint was assigned to you.\n"


def test_send_email_reports_authentication_failure_without_exposing_secrets(
    monkeypatch,
    caplog,
):
    settings = configure_settings(monkeypatch)
    server, _ = mock_smtp(monkeypatch)
    server.login.side_effect = smtplib.SMTPAuthenticationError(
        535,
        settings.smtp_password.get_secret_value().encode(),
    )

    with caplog.at_level(logging.ERROR), pytest.raises(
        sender.EmailDeliveryError,
        match="SMTP authentication failed",
    ) as error:
        sender.send_email(
            recipient="recipient@example.com",
            subject="Private subject",
            body="Private email body",
        )

    assert error.value.category is sender.EmailDeliveryErrorCategory.PERMANENT
    assert settings.smtp_password.get_secret_value() not in str(error.value)
    assert "Private subject" not in caplog.text
    assert "Private email body" not in caplog.text
    assert settings.smtp_password.get_secret_value() not in caplog.text


def test_send_email_reports_connection_failure_without_exposing_details(
    monkeypatch,
    caplog,
):
    configure_settings(monkeypatch)
    connection_details = "private SMTP connection details"
    smtp_factory = MagicMock(side_effect=OSError(connection_details))
    monkeypatch.setattr(sender.smtplib, "SMTP", smtp_factory)

    with caplog.at_level(logging.ERROR), pytest.raises(
        sender.EmailDeliveryError,
        match="^SMTP connection failed before email submission\\.$",
    ) as error:
        sender.send_email(
            recipient="recipient@example.com",
            subject="Complaint assigned",
            body="A complaint was assigned to you.",
        )

    assert (
        error.value.category
        is sender.EmailDeliveryErrorCategory.RETRYABLE_PRE_SEND
    )
    assert connection_details not in str(error.value)
    assert connection_details not in caplog.text


def test_send_email_reports_send_failure_without_exposing_email_content(
    monkeypatch,
    caplog,
):
    settings = configure_settings(monkeypatch)
    server, _ = mock_smtp(monkeypatch)
    server.send_message.side_effect = smtplib.SMTPDataError(
        554,
        b"message contents and password must not be surfaced",
    )

    with caplog.at_level(logging.ERROR), pytest.raises(
        sender.EmailDeliveryError,
        match="SMTP rejected the email before acceptance",
    ) as error:
        sender.send_email(
            recipient="recipient@example.com",
            subject="Private subject",
            body="Private email body",
        )

    assert error.value.category is sender.EmailDeliveryErrorCategory.PERMANENT
    assert "message contents" not in str(error.value)
    assert settings.smtp_password.get_secret_value() not in str(error.value)
    assert "Private subject" not in caplog.text
    assert "Private email body" not in caplog.text
    assert settings.smtp_password.get_secret_value() not in caplog.text


def test_send_email_reports_uncertain_submission_without_exposing_details(
    monkeypatch,
    caplog,
):
    configure_settings(monkeypatch)
    server, _ = mock_smtp(monkeypatch)
    private_details = "private disconnect details"
    server.send_message.side_effect = smtplib.SMTPServerDisconnected(
        private_details
    )

    with caplog.at_level(logging.ERROR), pytest.raises(
        sender.EmailDeliveryError,
        match="^SMTP email submission outcome is uncertain\\.$",
    ) as error:
        sender.send_email(
            recipient="recipient@example.com",
            subject="Complaint assigned",
            body="A complaint was assigned to you.",
        )

    assert error.value.category is sender.EmailDeliveryErrorCategory.UNCERTAIN
    assert private_details not in str(error.value)
    assert private_details not in caplog.text


def test_send_email_async_uses_asyncio_to_thread(monkeypatch):
    configure_settings(monkeypatch)
    to_thread = AsyncMock()
    monkeypatch.setattr(sender.asyncio, "to_thread", to_thread)

    asyncio.run(
        sender.send_email_async(
            recipient="recipient@example.com",
            subject="Complaint assigned",
            body="A complaint was assigned to you.",
        )
    )

    to_thread.assert_awaited_once_with(
        sender.send_email,
        recipient="recipient@example.com",
        subject="Complaint assigned",
        body="A complaint was assigned to you.",
    )
