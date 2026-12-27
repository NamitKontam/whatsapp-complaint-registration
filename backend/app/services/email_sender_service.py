import asyncio
import smtplib
import ssl
from email.message import EmailMessage
from enum import Enum

from app.core.config import get_settings

SMTP_TIMEOUT_SECONDS = 20


class EmailDeliveryErrorCategory(str, Enum):
    RETRYABLE_PRE_SEND = "RETRYABLE_PRE_SEND"
    PERMANENT = "PERMANENT"
    UNCERTAIN = "UNCERTAIN"


_SAFE_ERROR_DESCRIPTIONS = {
    EmailDeliveryErrorCategory.RETRYABLE_PRE_SEND: (
        "SMTP delivery failed before email submission."
    ),
    EmailDeliveryErrorCategory.PERMANENT: (
        "Email delivery failed due to a permanent SMTP error."
    ),
    EmailDeliveryErrorCategory.UNCERTAIN: (
        "SMTP submission outcome could not be confirmed."
    ),
}


class EmailDeliveryError(RuntimeError):
    """Raised when an email cannot be sent through the configured SMTP server."""

    def __init__(
        self,
        message: str,
        *,
        category: EmailDeliveryErrorCategory,
    ) -> None:
        super().__init__(message)
        self.category = category
        self.error_code = category.value
        self.safe_description = _SAFE_ERROR_DESCRIPTIONS[category]


def _response_category(code: int) -> EmailDeliveryErrorCategory:
    if 400 <= code < 500:
        return EmailDeliveryErrorCategory.RETRYABLE_PRE_SEND
    if code >= 500:
        return EmailDeliveryErrorCategory.PERMANENT
    return EmailDeliveryErrorCategory.UNCERTAIN


def _refused_recipient_category(
    refused_recipients: dict,
) -> EmailDeliveryErrorCategory:
    codes = [
        details[0]
        for details in refused_recipients.values()
        if isinstance(details, tuple) and details and isinstance(details[0], int)
    ]
    if not codes:
        return EmailDeliveryErrorCategory.UNCERTAIN
    if all(400 <= code < 500 for code in codes):
        return EmailDeliveryErrorCategory.RETRYABLE_PRE_SEND
    if any(code >= 500 for code in codes):
        return EmailDeliveryErrorCategory.PERMANENT
    return EmailDeliveryErrorCategory.UNCERTAIN


def send_email(
    *,
    recipient: str,
    subject: str,
    body: str,
) -> None:
    settings = get_settings()
    smtp_host = settings.smtp_host
    smtp_port = settings.smtp_port
    smtp_username = settings.smtp_username
    smtp_password = settings.smtp_password
    smtp_from_email = settings.smtp_from_email
    smtp_use_tls = settings.smtp_use_tls

    if (
        smtp_host is None
        or smtp_port is None
        or smtp_username is None
        or smtp_password is None
        or smtp_from_email is None
        or smtp_use_tls is None
    ):
        raise EmailDeliveryError(
            "SMTP is not fully configured.",
            category=EmailDeliveryErrorCategory.PERMANENT,
        )

    try:
        message = EmailMessage()
        message["From"] = str(smtp_from_email)
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(body)
    except (TypeError, ValueError):
        raise EmailDeliveryError(
            "Email headers or content are invalid.",
            category=EmailDeliveryErrorCategory.PERMANENT,
        ) from None

    try:
        server = smtplib.SMTP(
            smtp_host,
            smtp_port,
            timeout=SMTP_TIMEOUT_SECONDS,
        )
    except smtplib.SMTPResponseException as exc:
        raise EmailDeliveryError(
            "SMTP connection was rejected.",
            category=_response_category(exc.smtp_code),
        ) from None
    except (smtplib.SMTPException, OSError, ssl.SSLError):
        raise EmailDeliveryError(
            "SMTP connection failed before email submission.",
            category=EmailDeliveryErrorCategory.RETRYABLE_PRE_SEND,
        ) from None

    try:
        if smtp_use_tls:
            try:
                server.ehlo()
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
            except ssl.SSLCertVerificationError:
                raise EmailDeliveryError(
                    "SMTP server certificate validation failed.",
                    category=EmailDeliveryErrorCategory.PERMANENT,
                ) from None
            except smtplib.SMTPNotSupportedError:
                raise EmailDeliveryError(
                    "SMTP server does not support STARTTLS.",
                    category=EmailDeliveryErrorCategory.PERMANENT,
                ) from None
            except smtplib.SMTPResponseException as exc:
                raise EmailDeliveryError(
                    "SMTP STARTTLS negotiation was rejected.",
                    category=_response_category(exc.smtp_code),
                ) from None
            except (smtplib.SMTPException, OSError, ssl.SSLError):
                raise EmailDeliveryError(
                    "SMTP STARTTLS negotiation failed before email submission.",
                    category=EmailDeliveryErrorCategory.RETRYABLE_PRE_SEND,
                ) from None

        try:
            server.login(
                smtp_username,
                smtp_password.get_secret_value(),
            )
        except smtplib.SMTPAuthenticationError:
            raise EmailDeliveryError(
                "SMTP authentication failed.",
                category=EmailDeliveryErrorCategory.PERMANENT,
            ) from None
        except smtplib.SMTPNotSupportedError:
            raise EmailDeliveryError(
                "SMTP authentication is not supported by the server.",
                category=EmailDeliveryErrorCategory.PERMANENT,
            ) from None
        except smtplib.SMTPResponseException as exc:
            raise EmailDeliveryError(
                "SMTP authentication was rejected.",
                category=_response_category(exc.smtp_code),
            ) from None
        except (smtplib.SMTPServerDisconnected, OSError, ssl.SSLError):
            raise EmailDeliveryError(
                "SMTP connection failed before email submission.",
                category=EmailDeliveryErrorCategory.RETRYABLE_PRE_SEND,
            ) from None
        except smtplib.SMTPException:
            raise EmailDeliveryError(
                "SMTP authentication failed.",
                category=EmailDeliveryErrorCategory.PERMANENT,
            ) from None

        try:
            refused_recipients = server.send_message(message)
        except smtplib.SMTPRecipientsRefused as exc:
            raise EmailDeliveryError(
                "SMTP rejected the recipient before accepting the email.",
                category=_refused_recipient_category(exc.recipients),
            ) from None
        except smtplib.SMTPResponseException as exc:
            raise EmailDeliveryError(
                "SMTP rejected the email before acceptance.",
                category=_response_category(exc.smtp_code),
            ) from None
        except smtplib.SMTPNotSupportedError:
            raise EmailDeliveryError(
                "SMTP cannot submit the email with the configured message format.",
                category=EmailDeliveryErrorCategory.PERMANENT,
            ) from None
        except (smtplib.SMTPException, OSError, ssl.SSLError):
            raise EmailDeliveryError(
                "SMTP email submission outcome is uncertain.",
                category=EmailDeliveryErrorCategory.UNCERTAIN,
            ) from None

        if refused_recipients:
            raise EmailDeliveryError(
                "SMTP rejected the recipient before accepting the email.",
                category=_refused_recipient_category(refused_recipients),
            )
    finally:
        try:
            server.quit()
        except (smtplib.SMTPException, OSError, ssl.SSLError):
            try:
                server.close()
            except (smtplib.SMTPException, OSError, ssl.SSLError):
                pass


async def send_email_async(
    *,
    recipient: str,
    subject: str,
    body: str,
) -> None:
    await asyncio.to_thread(
        send_email,
        recipient=recipient,
        subject=subject,
        body=body,
    )
