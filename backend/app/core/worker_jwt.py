from datetime import UTC, datetime, timedelta

import jwt
from jwt.exceptions import InvalidTokenError

from app.core.config import get_settings


def create_worker_access_token(
    worker_id: str,
    token_version: int,
) -> str:
    """Create a signed access token using the dedicated Worker key."""
    if type(token_version) is not int or token_version < 0:
        raise ValueError("token_version must be a non-negative integer")

    settings = get_settings()
    secret = settings.worker_jwt_secret_key
    if secret is None:
        raise RuntimeError("WORKER_JWT_SECRET_KEY is not configured")

    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": worker_id,
            "aud": "worker",
            "token_type": "worker",
            "token_version": token_version,
            "iat": now,
            "exp": now
            + timedelta(minutes=settings.worker_access_token_expire_minutes),
        },
        secret.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )


def decode_worker_access_token(token: str) -> dict | None:
    """Decode a token only when its Worker claims and signature are valid."""
    settings = get_settings()
    secret = settings.worker_jwt_secret_key
    if secret is None:
        raise RuntimeError("WORKER_JWT_SECRET_KEY is not configured")

    try:
        payload = jwt.decode(
            token,
            secret.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
            audience="worker",
            options={
                "require": [
                    "sub",
                    "aud",
                    "token_type",
                    "iat",
                    "exp",
                    "token_version",
                ],
            },
        )
    except InvalidTokenError:
        return None

    if (
        not isinstance(payload.get("sub"), str)
        or not payload["sub"]
        or payload.get("aud") != "worker"
        or payload.get("token_type") != "worker"
        or type(payload.get("token_version")) is not int
        or payload["token_version"] < 0
    ):
        return None

    return payload
