import hashlib
import hmac
import re
import secrets

from app.core.config import Settings

_EXACT_LOGIN_COMMAND = re.compile(r"^LOGIN ([0-9a-f]{32})$")
_LOGIN_COMMAND_PREFIX = re.compile(r"^\s*LOGIN(?:\s|$)", re.IGNORECASE)


class WorkerLoginCodeConfigurationError(RuntimeError):
    """Raised when the login request code cannot be securely generated."""


def generate_worker_login_code() -> str:
    return secrets.token_hex(16)


def _digest_secret(settings: Settings) -> bytes:
    secret = settings.worker_otp_digest_secret
    if secret is None:
        raise WorkerLoginCodeConfigurationError(
            "Worker login request digest secret is not configured."
        )
    value = secret.get_secret_value().encode("utf-8")
    if len(value) < 32:
        raise WorkerLoginCodeConfigurationError(
            "Worker login request digest secret is invalid."
        )
    return value


def digest_worker_login_code(code: str, settings: Settings) -> str:
    digest = hmac.new(
        _digest_secret(settings),
        f"worker-login-request-v1\0{code}".encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return digest


def redact_worker_login_command(
    text: str,
    settings: Settings,
) -> tuple[bool, str | None]:
    """Return whether text is command-like and its digest, never its raw code."""
    if not _LOGIN_COMMAND_PREFIX.match(text):
        return False, None

    match = _EXACT_LOGIN_COMMAND.fullmatch(text)
    if match is None or settings.worker_otp_digest_secret is None:
        return True, None
    return True, digest_worker_login_code(match.group(1), settings)