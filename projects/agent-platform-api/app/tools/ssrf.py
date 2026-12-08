"""Backward-compatible re-export of core SSRF egress validation utilities."""

from app.core.ssrf import (  # noqa: F401
    BLOCKED_HOSTNAMES,
    TRUSTED_INTERNAL_SERVICES,
    SSRFBlockedError,
    resolve_and_pin_url,
    validate_outbound_url,
)
