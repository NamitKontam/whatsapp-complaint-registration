import base64
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.models.worker_otp_challenge import WorkerOtpPurpose
from app.services.worker_otp_encryption import (
    WorkerOtpEncryptionError,
    decrypt_worker_otp_delivery_material,
    encrypt_worker_otp_delivery_material,
)

_KEY = base64.b64encode(b"e" * 32).decode()


def _settings(key=_KEY):
    return Settings(
        _env_file=None,
        worker_otp_encryption_key=key,
    )


def _context():
    return {
        "worker_id": uuid4(),
        "challenge_id": uuid4(),
        "purpose": WorkerOtpPurpose.LOGIN,
    }


def test_worker_otp_delivery_encryption_round_trips():
    context = _context()
    ciphertext = encrypt_worker_otp_delivery_material(
        "000042",
        settings=_settings(),
        **context,
    )

    assert ciphertext != b"000042"
    assert decrypt_worker_otp_delivery_material(
        ciphertext,
        settings=_settings(),
        **context,
    ) == "000042"


def test_worker_otp_delivery_encryption_rejects_wrong_key():
    context = _context()
    ciphertext = encrypt_worker_otp_delivery_material(
        "123456",
        settings=_settings(),
        **context,
    )

    with pytest.raises(WorkerOtpEncryptionError):
        decrypt_worker_otp_delivery_material(
            ciphertext,
            settings=_settings(base64.b64encode(b"d" * 32).decode()),
            **context,
        )


def test_worker_otp_delivery_encryption_rejects_tampered_ciphertext():
    context = _context()
    ciphertext = encrypt_worker_otp_delivery_material(
        "123456",
        settings=_settings(),
        **context,
    )
    tampered = ciphertext[:-1] + bytes([ciphertext[-1] ^ 1])

    with pytest.raises(WorkerOtpEncryptionError):
        decrypt_worker_otp_delivery_material(
            tampered,
            settings=_settings(),
            **context,
        )


def test_worker_otp_delivery_encryption_binds_associated_data():
    context = _context()
    ciphertext = encrypt_worker_otp_delivery_material(
        "123456",
        settings=_settings(),
        **context,
    )
    wrong_context = {**context, "challenge_id": uuid4()}

    with pytest.raises(WorkerOtpEncryptionError):
        decrypt_worker_otp_delivery_material(
            ciphertext,
            settings=_settings(),
            **wrong_context,
        )


@pytest.mark.parametrize(
    "key",
    ["invalid-base64", base64.b64encode(b"short").decode()],
)
def test_worker_otp_delivery_encryption_rejects_invalid_key_configuration(key):
    with pytest.raises(ValidationError):
        _settings(key)
