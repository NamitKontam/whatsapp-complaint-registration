
from datetime import UTC, datetime, timedelta

import jwt
from jwt.exceptions import InvalidTokenError

from app.core.config import get_settings


def create_access_token(admin_id: str, token_version: int) -> str:
    """Create a signed JWT access token for an admin."""

    if type(token_version) is not int or token_version < 0:
        raise ValueError("token_version must be a non-negative integer")

    settings = get_settings()

    if not settings.jwt_secret_key:
        raise RuntimeError("JWT_SECRET_KEY is not configured")

    now = datetime.now(UTC)

    payload = {
        "sub": admin_id,
        "token_version": token_version,
        "iat": now,
        "exp": now + timedelta(
            minutes=settings.access_token_expire_minutes
        ),
    }

    return jwt.encode(
        payload,
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )


def decode_access_token(token: str) -> dict | None:
    """Decode and validate a JWT access token."""

    settings = get_settings()

    if not settings.jwt_secret_key:
        raise RuntimeError("JWT_SECRET_KEY is not configured")

    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp", "token_version"]},
        )

        if (
            not isinstance(payload.get("sub"), str)
            or not payload["sub"]
            or type(payload.get("token_version")) is not int
            or payload["token_version"] < 0
            or payload.get("aud") == "worker"
            or payload.get("token_type") == "worker"
        ):
            return None

        return payload

    except InvalidTokenError:
        return None
