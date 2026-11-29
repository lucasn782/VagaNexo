import base64
from datetime import UTC, datetime
from uuid import uuid4

import pyotp
import pytest

from app.auth.exceptions import MfaEncryptionError
from app.auth.mfa_crypto import (
    decrypt_secret,
    encrypt_secret,
    generate_recovery_code,
    matching_step,
    recovery_digest,
)
from app.core.config import Settings
from app.schemas.mfa import FactorRequest


def test_secret_keyring_authenticates_owner_version_purpose_and_ciphertext() -> None:
    key = base64.urlsafe_b64encode(bytes(range(32))).decode()
    settings = Settings(auth_mfa_encryption_keys=f"1:{key},2:{key}")
    user, record = uuid4(), uuid4()
    secret = pyotp.random_base32()
    a, version = encrypt_secret(settings, secret, user, record, "enrollment")
    b, _ = encrypt_secret(settings, secret, user, record, "enrollment")
    assert version == 2 and a[:12] != b[:12]
    assert decrypt_secret(settings, a, 2, user, record, "enrollment") == secret
    for blob, key_version, owner, row, purpose in [
        (a, 3, user, record, "enrollment"),
        (a, 2, uuid4(), record, "enrollment"),
        (a, 2, user, uuid4(), "enrollment"),
        (a, 2, user, record, "credential"),
        (a[:-1] + bytes([a[-1] ^ 1]), 2, user, record, "enrollment"),
    ]:
        with pytest.raises(MfaEncryptionError):
            decrypt_secret(settings, blob, key_version, owner, row, purpose)
    for bad in ("", "1:invalid", f"1:{key},1:{key}", f"0:{key}"):
        with pytest.raises(MfaEncryptionError):
            encrypt_secret(
                Settings(auth_mfa_encryption_keys=bad), secret, user, record, "credential"
            )


def test_secret_key_rotation_keeps_old_records_readable_and_writes_new_version() -> None:
    old_key = base64.urlsafe_b64encode(bytes(range(32))).decode()
    new_key = base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode()
    old_settings = Settings(auth_mfa_encryption_keys=f"1:{old_key}")
    rotated_settings = Settings(auth_mfa_encryption_keys=f"1:{old_key},2:{new_key}")
    user, old_record, new_record = uuid4(), uuid4(), uuid4()
    secret = pyotp.random_base32()

    old_blob, old_version = encrypt_secret(old_settings, secret, user, old_record, "credential")
    assert old_version == 1
    assert (
        decrypt_secret(rotated_settings, old_blob, old_version, user, old_record, "credential")
        == secret
    )

    new_blob, new_version = encrypt_secret(rotated_settings, secret, user, new_record, "credential")
    assert new_version == 2
    assert (
        decrypt_secret(rotated_settings, new_blob, new_version, user, new_record, "credential")
        == secret
    )


def test_totp_window_and_rfc_vector() -> None:
    # RFC 6238 Appendix B, SHA-1 at Unix time 59. The six digit value is its suffix.
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert matching_step(secret, "287082", datetime.fromtimestamp(59, UTC)) == 1
    assert matching_step(secret, "287082", datetime.fromtimestamp(60, UTC)) == 1
    assert matching_step(secret, "287082", datetime.fromtimestamp(90, UTC)) is None
    assert matching_step(secret, "287082", datetime.fromtimestamp(0, UTC)) == 1
    assert matching_step(secret, "287082", datetime.fromtimestamp(120, UTC)) is None
    totp = pyotp.TOTP(secret)
    step = next(step for step in range(10, 1000) if totp.generate_otp(step).startswith("0"))
    code = totp.generate_otp(step)
    now = datetime.fromtimestamp(step * 30, UTC)
    assert matching_step(secret, code, now) == step
    assert matching_step(secret, code[1:], now) is None
    assert matching_step(secret, "１２３４５６", now) is None


def test_hotp_rfc4226_appendix_d_vectors() -> None:
    secret = base64.b32encode(b"12345678901234567890").decode()
    hotp = pyotp.HOTP(secret)
    assert [hotp.at(counter) for counter in range(10)] == [
        "755224",
        "287082",
        "359152",
        "969429",
        "338314",
        "254676",
        "287922",
        "162583",
        "399871",
        "520489",
    ]


def test_matching_step_chooses_largest_colliding_window_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime.fromtimestamp(90, UTC)
    monkeypatch.setattr(
        pyotp.TOTP,
        "generate_otp",
        lambda _self, step: "123456" if step in {2, 4} else "000000",
    )
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert matching_step(secret, "123456", now) == 4


def test_recovery_code_strict_normalization_and_schema() -> None:
    from pydantic import ValidationError

    code = generate_recovery_code()
    assert len(code) == 35
    digest = recovery_digest(code)
    assert digest and len(digest) == 64 and digest != code
    assert recovery_digest(code.upper()) == digest
    assert recovery_digest(" " + code) is None
    assert recovery_digest(code.replace("-", "")) is None
    assert FactorRequest(method="totp", code="012345").code == "012345"
    with pytest.raises(ValidationError):
        FactorRequest.model_validate({"method": "totp", "code": 123456})
