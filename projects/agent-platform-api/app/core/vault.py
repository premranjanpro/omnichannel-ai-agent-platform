import base64
import hashlib
import json
from typing import Any

from cryptography.fernet import Fernet

from app.core.config import get_settings


def _get_fernet() -> Fernet:
    settings = get_settings()
    raw_secret = (settings.encryption_key or settings.jwt_secret_key).encode("utf-8")
    key_bytes = base64.urlsafe_b64encode(hashlib.sha256(raw_secret).digest())
    return Fernet(key_bytes)


def encrypt_secret_dict(data: dict[str, Any]) -> str:
    """Encrypt a dictionary of tenant credentials using Fernet (AES-128-CBC + HMAC)."""
    plaintext = json.dumps(data, sort_keys=True).encode("utf-8")
    return _get_fernet().encrypt(plaintext).decode("utf-8")


def decrypt_secret_dict(token: str) -> dict[str, Any]:
    """Decrypt a stored credential blob back to a dictionary."""
    decrypted = _get_fernet().decrypt(token.encode("utf-8"))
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
