import hashlib
import json
import secrets
import time
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from app.core.config import get_settings
from app.core.redis_client import get_sync_redis


class CustomerOtpStore:
    """Redis-backed 5-minute OTP store (with in-memory fallback), SHA-256 hashing & attempt limits."""

    def __init__(self, *, ttl_seconds: int = 300, max_attempts: int = 5) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_attempts = max_attempts
        # key -> (otp_hash, expires_at, attempts_left)
        self._store: dict[str, tuple[str, float, int]] = {}

    def _hash(self, otp: str) -> str:
        return hashlib.sha256(otp.encode("utf-8")).hexdigest()

    def issue(self, key: str) -> str:
        otp = f"{secrets.randbelow(900000) + 100000}"
        otp_hash = self._hash(otp)
        r = get_sync_redis()
        if r is not None:
            try:
                payload = json.dumps({"hash": otp_hash, "attempts": self.max_attempts})
                r.setex(f"agentos:otp:{key}", self.ttl_seconds, payload)
                return otp
            except Exception:
                pass
        self._store[key] = (
            otp_hash,
            time.monotonic() + self.ttl_seconds,
            self.max_attempts,
        )
        return otp

    def verify(self, key: str, otp: str) -> bool:
        r = get_sync_redis()
        if r is not None:
            try:
                rkey = f"agentos:otp:{key}"
                raw = r.get(rkey)
                if raw is None:
                    return False
                data = json.loads(raw)
                attempts = int(data.get("attempts", 0))
                if attempts <= 0:
                    r.delete(rkey)
                    return False
                if self._hash(otp.strip()) == data.get("hash"):
                    r.delete(rkey)
                    return True
                ttl = max(1, int(r.ttl(rkey) or self.ttl_seconds))
                r.setex(rkey, ttl, json.dumps({"hash": data["hash"], "attempts": attempts - 1}))
                return False
            except Exception:
                pass

        entry = self._store.get(key)
        if entry is None:
            return False
        expected_hash, expires_at, attempts_left = entry
        if time.monotonic() > expires_at or attempts_left <= 0:
            self._store.pop(key, None)
            return False
        if self._hash(otp.strip()) == expected_hash:
            self._store.pop(key, None)
            return True
        self._store[key] = (expected_hash, expires_at, attempts_left - 1)
        return False

    def reset(self) -> None:
        self._store.clear()


customer_otp_store = CustomerOtpStore()


def create_customer_token(
    *, tenant_id: UUID, public_slug: str, customer_id: str, role: str = "customer"
) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "purpose": "public_customer",
        "tenant_id": str(tenant_id),
        "public_slug": public_slug,
        "sub": customer_id,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=4)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_customer_token(token: str) -> dict:
    settings = get_settings()
    payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    if payload.get("purpose") != "public_customer":
        raise ValueError("Invalid customer token purpose")
    return payload
