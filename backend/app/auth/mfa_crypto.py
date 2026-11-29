import base64
import re
import secrets
from datetime import datetime
from uuid import UUID

import pyotp
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.auth.exceptions import MfaEncryptionError
from app.auth.security import hash_token
from app.core.config import Settings


def _keys(settings: Settings) -> dict[int, bytes]:
    try:
        keys: dict[int, bytes] = {}
        for entry in settings.auth_mfa_encryption_keys.get_secret_value().split(","):
            version, key = entry.strip().split(":", 1)
            number = int(version)
            decoded = base64.b64decode(key, altchars=b"-_", validate=True)
            if number <= 0 or number in keys or len(decoded) != 32:
                raise ValueError
            keys[number] = decoded
        return keys
    except ValueError:
        raise MfaEncryptionError() from None


def _aad(user_id: UUID, record_id: UUID, purpose: str, version: int) -> bytes:
    return f"vaganexo:mfa:{purpose}:{user_id}:{record_id}:{version}".encode()


def encrypt_secret(
    settings: Settings, secret: str, user_id: UUID, record_id: UUID, purpose: str
) -> tuple[bytes, int]:
    keys = _keys(settings)
    version = max(keys)
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(keys[version]).encrypt(
        nonce, secret.encode("ascii"), _aad(user_id, record_id, purpose, version)
    ), version


def decrypt_secret(
    settings: Settings,
    ciphertext: bytes,
    version: int,
    user_id: UUID,
    record_id: UUID,
    purpose: str,
) -> str:
    try:
        return (
            AESGCM(_keys(settings)[version])
            .decrypt(ciphertext[:12], ciphertext[12:], _aad(user_id, record_id, purpose, version))
            .decode("ascii")
        )
    except (KeyError, InvalidTag, ValueError):
        raise MfaEncryptionError() from None


def matching_step(secret: str, code: str, now: datetime) -> int | None:
    if not re.fullmatch(r"[0-9]{6}", code):
        return None
    current = int(now.timestamp()) // 30
    totp = pyotp.TOTP(secret)
    matches = [
        step
        for step in range(max(0, current - 1), current + 2)
        if secrets.compare_digest(totp.generate_otp(step), code)
    ]
    return max(matches, default=None)


def recovery_digest(code: str) -> str | None:
    if not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{8}){3}", code):
        return None
    return hash_token("mfa:recovery:" + code.lower())


def generate_recovery_code() -> str:
    value = secrets.token_hex(16)
    return "-".join(value[i : i + 8] for i in range(0, 32, 8))
