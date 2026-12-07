from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from app.core.config import get_settings
from pwdlib import PasswordHash

password_hasher = PasswordHash.recommended()


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2."""
    return password_hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a stored hash."""
    return password_hasher.verify(plain_password, hashed_password)


def create_access_token(
    *,
    user_id: UUID,
    email: str,
    is_superadmin: bool = False,
    tenant_id: UUID | None = None,
    role: str | None = None,
    impersonated_by: UUID | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a signed JWT access token with optional tenant and impersonation context."""
    settings = get_settings()
    now = datetime.now(UTC)
    expire = now + (expires_delta or timedelta(minutes=settings.access_token_expire_minutes))
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "is_superadmin": is_superadmin,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    if tenant_id is not None:
        payload["tenant_id"] = str(tenant_id)
    if role is not None:
        payload["role"] = role
    if impersonated_by is not None:
        payload["impersonated_by"] = str(impersonated_by)

    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT access token."""
    settings = get_settings()
    return jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])


_REVOKED_TOKENS_MEM: set[str] = set()


def revoke_access_token(token: str, *, ttl_seconds: int = 86400) -> str:
    """Revoke a JWT access token in Redis (with in-memory fallback) until expiry."""
    import hashlib

    from app.core.redis_client import get_sync_redis

    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]
    _REVOKED_TOKENS_MEM.add(digest)
    r = get_sync_redis()
    if r is not None:
        try:
            r.set(f"agentos:revoked_jwt:{digest}", "1", ex=ttl_seconds)
        except Exception:
            pass
    return digest


def is_access_token_revoked(token: str) -> bool:
    """Check whether a JWT access token has been revoked."""
    import hashlib

    from app.core.redis_client import get_sync_redis

    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]
    if digest in _REVOKED_TOKENS_MEM:
        return True
    r = get_sync_redis()
    if r is not None:
        try:
            return bool(r.exists(f"agentos:revoked_jwt:{digest}"))
        except Exception:
            return False
    return False
