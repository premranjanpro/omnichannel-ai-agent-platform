import base64
import hashlib
import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


def _fernet_for_secret(secret: str) -> Fernet:
    key_bytes = base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())
    return Fernet(key_bytes)


def _get_fernet() -> Fernet:
    settings = get_settings()
    raw_secret = settings.encryption_key or settings.jwt_secret_key
    return _fernet_for_secret(raw_secret)


def encrypt_secret_dict(data: dict[str, Any]) -> str:
    """Encrypt a dictionary of tenant credentials using versioned Fernet (v1:...)."""
    plaintext = json.dumps(data, sort_keys=True).encode("utf-8")
    return "v1:" + _get_fernet().encrypt(plaintext).decode("utf-8")


def decrypt_secret_dict(token: str) -> dict[str, Any]:
    """Decrypt a stored credential blob, supporting key rotation via previous_encryption_key."""
    raw = token[3:] if token.startswith("v1:") else token
    try:
        decrypted = _get_fernet().decrypt(raw.encode("utf-8"))
        return json.loads(decrypted.decode("utf-8"))
    except InvalidToken:
        prev = (get_settings().previous_encryption_key or "").strip()
        if not prev:
            raise
        decrypted = _fernet_for_secret(prev).decrypt(raw.encode("utf-8"))
        return json.loads(decrypted.decode("utf-8"))


def redact_secrets(data: dict[str, Any]) -> dict[str, Any]:
    """Return a log-safe copy of a dictionary with sensitive values masked."""
    sensitive_keys = ("key", "secret", "token", "password", "auth", "bearer")
    redacted: dict[str, Any] = {}
    for k, v in data.items():
        if any(s in k.lower() for s in sensitive_keys):
            redacted[k] = "***REDACTED***"
        else:
            redacted[k] = v
    return redacted
