import httpx
from pydantic import ValidationError

from app.core.config import get_settings
from app.schemas.whatsapp_template import (
    WhatsAppTemplateButtonComponent,
    WhatsAppTemplateHeaderComponent,
    WhatsAppTemplateSendRequest,
)


class WhatsAppSendError(Exception):
    """Raised for a definite WhatsApp Cloud API send failure."""


class WhatsAppRetryableSendError(WhatsAppSendError):
    """Raised when a send failed before acceptance and may safely be retried."""

    def __init__(
        self,
        message: str,
        *,
        retry_after: str | None = None,
    ) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class WhatsAppUncertainSendError(WhatsAppSendError):
    """Raised when Meta may have accepted the message but acceptance is unknown."""


async def _send_whatsapp_payload(
    recipient: str,
    payload: dict,
) -> dict:
    settings = get_settings()

    if not settings.whatsapp_access_token:
        raise WhatsAppSendError("WhatsApp access token is not configured")

    if not settings.whatsapp_phone_number_id:
        raise WhatsAppSendError("WhatsApp phone number ID is not configured")

    if not settings.whatsapp_api_version:
        raise WhatsAppSendError("WhatsApp API version is not configured")

    url = (
        f"https://graph.facebook.com/"
        f"{settings.whatsapp_api_version}/"
        f"{settings.whatsapp_phone_number_id}/messages"
    )

    headers = {
        "Authorization": f"Bearer {settings.whatsapp_access_token}",
        "Content-Type": "application/json",
    }

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                url,
                headers=headers,
                json=payload,
            )

        response.raise_for_status()

    except httpx.HTTPStatusError as err:
        status_code = err.response.status_code
        if status_code == 429:
            raise WhatsAppRetryableSendError(
                "WhatsApp API rate-limited the send request.",
                retry_after=err.response.headers.get("Retry-After"),
            ) from err
        if status_code == 408 or status_code >= 500:
            raise WhatsAppUncertainSendError(
                f"WhatsApp API returned HTTP {status_code}; acceptance is uncertain."
            ) from err
        raise WhatsAppSendError(
            f"WhatsApp API rejected the request with HTTP {status_code}."
        ) from err

    except (
        httpx.ConnectError,
        httpx.ConnectTimeout,
        httpx.PoolTimeout,
    ) as err:
        raise WhatsAppRetryableSendError(
            "The WhatsApp request failed before it was sent."
        ) from err

    except httpx.TimeoutException as err:
        raise WhatsAppUncertainSendError(
            "The WhatsApp request timed out after transmission may have started."
        ) from err

    except httpx.RequestError as err:
        raise WhatsAppUncertainSendError(
            "The WhatsApp request outcome is unknown."
        ) from err

    try:
        result = response.json()
    except ValueError as err:
        raise WhatsAppUncertainSendError(
            "WhatsApp returned an invalid success response."
        ) from err

    if not isinstance(result, dict):
        raise WhatsAppUncertainSendError(
            "WhatsApp returned an invalid success response."
        )

    return result


async def send_whatsapp_text_message(
    recipient: str,
    text: str,
) -> dict:
    """Send a plain text WhatsApp message through Meta Cloud API."""

    return await _send_whatsapp_payload(
        recipient,
        {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient,
            "type": "text",
            "text": {
                "preview_url": False,
                "body": text,
            },
        },
    )


async def send_whatsapp_interactive_message(
    recipient: str,
    text: str,
    buttons: list[dict[str, str]],
) -> dict:
    """Send a reply-button WhatsApp message through Meta Cloud API."""

    if not 1 <= len(buttons) <= 3:
        raise WhatsAppSendError(
            "Interactive WhatsApp messages require one to three buttons."
        )

    payload_buttons = []
    for button in buttons:
        button_id = button.get("id", "")
        title = button.get("title", "")
        if not button_id or len(button_id) > 256:
            raise WhatsAppSendError(
                "Interactive WhatsApp button IDs must be 1-256 characters."
            )
        if not title or len(title) > 20:
            raise WhatsAppSendError(
                "Interactive WhatsApp button titles must be 1-20 characters."
            )

        payload_buttons.append(
            {
                "type": "reply",
                "reply": {
                    "id": button_id,
                    "title": title,
                },
            }
        )

    return await _send_whatsapp_payload(
        recipient,
        {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": text},
                "action": {"buttons": payload_buttons},
            },
        },
    )


async def send_whatsapp_list_message(
    recipient: str,
    text: str,
    rows: list[dict[str, str]],
    *,
    header_title: str = "Recent complaints",
    button_title: str = "View complaints",
    section_title: str = "Latest complaints",
) -> dict:
    """Send an interactive WhatsApp list message through Meta Cloud API."""

    if not 1 <= len(rows) <= 10:
        raise WhatsAppSendError(
            "Interactive WhatsApp list messages require one to ten rows."
        )
    if not text or len(text) > 1024:
        raise WhatsAppSendError(
            "Interactive WhatsApp list body must be 1-1024 characters."
        )
    if not header_title or len(header_title) > 60:
        raise WhatsAppSendError(
            "Interactive WhatsApp list header must be 1-60 characters."
        )
    if not button_title or len(button_title) > 20:
        raise WhatsAppSendError(
            "Interactive WhatsApp list button must be 1-20 characters."
        )
    if not section_title or len(section_title) > 24:
        raise WhatsAppSendError(
            "Interactive WhatsApp list section title must be 1-24 characters."
        )

    payload_rows = []
    seen_ids = set()
    for row in rows:
        if not isinstance(row, dict):
            raise WhatsAppSendError(
                "Interactive WhatsApp list rows must be objects."
            )
        row_id = row.get("id")
        title = row.get("title")
        description = row.get("description")
        if not isinstance(row_id, str) or not 1 <= len(row_id) <= 200:
            raise WhatsAppSendError(
                "Interactive WhatsApp list row IDs must be 1-200 characters."
            )
        if row_id in seen_ids:
            raise WhatsAppSendError(
                "Interactive WhatsApp list row IDs must be unique."
            )
        seen_ids.add(row_id)
        if not isinstance(title, str) or not 1 <= len(title) <= 24:
            raise WhatsAppSendError(
                "Interactive WhatsApp list row titles must be 1-24 characters."
            )
        if description is not None and (
            not isinstance(description, str) or len(description) > 72
        ):
            raise WhatsAppSendError(
                "Interactive WhatsApp list row descriptions may be at most 72 characters."
            )

        payload_row = {"id": row_id, "title": title}
        if description:
            payload_row["description"] = description
        payload_rows.append(payload_row)

    return await _send_whatsapp_payload(
        recipient,
        {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient,
            "type": "interactive",
            "interactive": {
                "type": "list",
                "header": {
                    "type": "text",
                    "text": header_title,
                },
                "body": {"text": text},
                "action": {
                    "button": button_title,
                    "sections": [
                        {
                            "title": section_title,
                            "rows": payload_rows,
                        }
                    ],
                },
            },
        },
    )


async def send_whatsapp_template_message(
    recipient: str,
    template_name: str,
    language_code: str,
    *,
    body_parameters: list[str] | None = None,
    components: list[
        WhatsAppTemplateHeaderComponent | WhatsAppTemplateButtonComponent
    ]
    | None = None,
) -> dict:
    """Send a validated WhatsApp template message through Meta Cloud API."""

    try:
        request = WhatsAppTemplateSendRequest(
            recipient=recipient,
            template_name=template_name,
            language_code=language_code,
            body_parameters=(
                body_parameters if body_parameters is not None else []
            ),
            components=components if components is not None else [],
        )
    except ValidationError:
        raise WhatsAppSendError("Invalid WhatsApp template request.") from None

    payload_components = []
    headers = [
        component
        for component in request.components
        if isinstance(component, WhatsAppTemplateHeaderComponent)
    ]
    buttons = [
        component
        for component in request.components
        if isinstance(component, WhatsAppTemplateButtonComponent)
    ]

    payload_components.extend(
        component.model_dump(mode="json", exclude_none=True)
        for component in headers
    )
    if request.body_parameters:
        payload_components.append(
            {
                "type": "body",
                "parameters": [
                    {"type": "text", "text": value}
                    for value in request.body_parameters
                ],
            }
        )
    payload_components.extend(
        component.model_dump(mode="json", exclude_none=True)
        for component in buttons
    )

    template_payload = {
        "name": request.template_name,
        "language": {"code": request.language_code},
    }
    if payload_components:
        template_payload["components"] = payload_components

    return await _send_whatsapp_payload(
        request.recipient,
        {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": request.recipient,
            "type": "template",
            "template": template_payload,
        },
    )
