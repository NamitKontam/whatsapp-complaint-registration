from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException, Request, Response, status

from app.core.config import get_settings

SameSite = Literal["lax", "strict", "none"]


def validate_cookie_origin(request: Request, settings=None) -> None:
    origin = request.headers.get("origin")
    configured_settings = settings or get_settings()
    allowed_origins = configured_settings.get_cors_allowed_origins()
    if origin is None or origin not in allowed_origins:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request origin is not allowed",
        )


def get_cookie_attributes(
    *,
    same_site: SameSite,
    app_env: str,
) -> tuple[bool, SameSite]:
    secure = app_env in {"production", "prod"} or same_site == "none"
    return secure, same_site


def set_refresh_cookie(
    response: Response,
    *,
    cookie_name: str,
    cookie_path: str,
    refresh_token: str,
    idle_expires_at: datetime,
    same_site: SameSite,
    app_env: str,
) -> None:
    secure, same_site = get_cookie_attributes(
        same_site=same_site,
        app_env=app_env,
    )
    max_age = max(
        0,
        int((idle_expires_at - datetime.now(UTC)).total_seconds()),
    )
    response.set_cookie(
        key=cookie_name,
        value=refresh_token,
        max_age=max_age,
        path=cookie_path,
        secure=secure,
        httponly=True,
        samesite=same_site,
    )


def clear_refresh_cookie(
    response: Response,
    *,
    cookie_name: str,
    cookie_path: str,
    same_site: SameSite,
    app_env: str,
) -> None:
    secure, same_site = get_cookie_attributes(
        same_site=same_site,
        app_env=app_env,
    )
    response.delete_cookie(
        key=cookie_name,
        path=cookie_path,
        secure=secure,
        httponly=True,
        samesite=same_site,
    )
