"""Shared utilities for PaymentProvider gateway adapters."""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

import httpx

GATEWAY_ENDPOINTS: dict[str, dict[str, str]] = {
    "razorpay": {"test": "https://api.razorpay.com/v1", "live": "https://api.razorpay.com/v1"},
    "stripe": {"test": "https://api.stripe.com/v1", "live": "https://api.stripe.com/v1"},
    "cashfree": {"test": "https://sandbox.cashfree.com/pg", "live": "https://api.cashfree.com/pg"},
    "phonepe": {"test": "https://api-preprod.phonepe.com/apis/pg-sandbox", "live": "https://api.phonepe.com/apis/hermes"},
    "payu": {"test": "https://test.payu.in", "live": "https://secure.payu.in"},
    "paypal": {"test": "https://api-m.sandbox.paypal.com", "live": "https://api-m.paypal.com"},
    "ccavenue": {"test": "https://test.ccavenue.com", "live": "https://secure.ccavenue.com"},
    "mock": {"test": "mock://local", "live": "mock://local"},
}


def is_mock_credentials(credentials: dict[str, Any]) -> bool:
    api_key = str(
        credentials.get("api_key") or credentials.get("client_id") or credentials.get("merchant_id") or ""
    ).strip()
    if not api_key:
        return True
    return api_key.lower().startswith(("mock", "test_dummy", "demo_"))


def hmac_sha256_verify(raw_body: bytes, signature_header: str, webhook_secret: str) -> bool:
    if not webhook_secret or not signature_header:
        return False
    expected = hmac.new(webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    sig = signature_header.strip()
    if sig.startswith("sha256="):
        sig = sig[7:]
    return hmac.compare_digest(expected, sig)


def http_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(timeout=12.0, transport=transport)


def parse_amount_minor(minor_val: Any = None, major_val: Any = None) -> int | None:
    """Parse minor integer units directly or convert major decimal units (e.g. '499.00') to minor."""
    if minor_val is not None:
        return int(minor_val)
    if major_val is not None:
        return int(round(float(major_val) * 100))
    return None
