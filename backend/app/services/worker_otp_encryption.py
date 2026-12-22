import base64
import binascii
import os
import re
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import Settings, get_settings
from app.models.worker_otp_challenge import WorkerOtpPurpose

_FORMAT_VERSION = 1
_NONCE_LENGTH = 12
_TAG_LENGTH = 16
_OTP_PATTERN = re.compile(r"^[0-9]{6}$")


class WorkerOtpEncryptionError(RuntimeError):
    """Raised when Worker OTP delivery material cannot be safely encrypted."""


def _key(settings: Settings) -> bytes:
    secret = settings.worker_otp_encryption_key
    if secret is None:
        raise WorkerOtpEncryptionError(
            "Worker OTP encryption key is not configured."
        )
    try:
        key = base64.b64decode(
            secret.get_secret_value(),
            validate=True,
        )
    except (binascii.Error, ValueError):
        raise WorkerOtpEncryptionError(
            "Worker OTP encryption key configuration is invalid."
        ) from None
    if len(key) != 32:
        raise WorkerOtpEncryptionError(
            "Worker OTP encryption key must decode to exactly 32 bytes."
        )
    return key


def _associated_data(
    *,
    worker_id: uuid.UUID,
    challenge_id: uuid.UUID,
    purpose: WorkerOtpPurpose,
) -> bytes:
    return (
        "worker-otp-delivery:v1\0"
        f"{purpose.value}\0{worker_id}\0{challenge_id}"
    ).encode("ascii")


def encrypt_worker_otp_delivery_material(
    otp_code: str,
    *,
    worker_id: uuid.UUID,
    challenge_id: uuid.UUID,
    purpose: WorkerOtpPurpose,
    settings: Settings | None = None,
) -> bytes:
    if not isinstance(otp_code, str) or not _OTP_PATTERN.fullmatch(otp_code):
        raise WorkerOtpEncryptionError(
            "Worker OTP delivery material must be a six-digit code."
        )

    nonce = os.urandom(_NONCE_LENGTH)
    encrypted = AESGCM(_key(settings or get_settings())).encrypt(
        nonce,
        otp_code.encode("ascii"),
        _associated_data(
            worker_id=worker_id,
            challenge_id=challenge_id,
            purpose=purpose,
        ),
    )
    return bytes([_FORMAT_VERSION]) + nonce + encrypted


def decrypt_worker_otp_delivery_material(
    delivery_ciphertext: bytes,
    *,
    worker_id: uuid.UUID,
    challenge_id: uuid.UUID,
    purpose: WorkerOtpPurpose,
    settings: Settings | None = None,
) -> str:
    if (
        not isinstance(delivery_ciphertext, bytes)
        or len(delivery_ciphertext) != 1 + _NONCE_LENGTH + 6 + _TAG_LENGTH
        or delivery_ciphertext[0] != _FORMAT_VERSION
    ):
        raise WorkerOtpEncryptionError(
            "Worker OTP delivery material is invalid."
        )

    nonce_start = 1
    nonce_end = nonce_start + _NONCE_LENGTH
    nonce = delivery_ciphertext[nonce_start:nonce_end]
    ciphertext = delivery_ciphertext[nonce_end:]
    try:
        plaintext = AESGCM(_key(settings or get_settings())).decrypt(
            nonce,
            ciphertext,
            _associated_data(
                worker_id=worker_id,
                challenge_id=challenge_id,
                purpose=purpose,
            ),
        )
        otp_code = plaintext.decode("ascii")
    except (InvalidTag, UnicodeDecodeError):
        raise WorkerOtpEncryptionError(
            "Worker OTP delivery material could not be authenticated."
        ) from None

    if not _OTP_PATTERN.fullmatch(otp_code):
        raise WorkerOtpEncryptionError(
            "Worker OTP delivery material is invalid."
        )
    return otp_code
