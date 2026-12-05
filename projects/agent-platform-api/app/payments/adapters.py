import hashlib
import hmac
from typing import Any
from uuid import uuid4

SUPPORTED_PROVIDERS = ("razorpay", "stripe", "cashfree", "phonepe", "payu", "paypal")

GATEWAY_ENDPOINTS: dict[str, dict[str, str]] = {
    "razorpay": {"test": "https://api.razorpay.com/v1", "live": "https://api.razorpay.com/v1"},
    "stripe": {"test": "https://api.stripe.com/v1", "live": "https://api.stripe.com/v1"},
    "cashfree": {"test": "https://sandbox.cashfree.com/pg", "live": "https://api.cashfree.com/pg"},
    "phonepe": {"test": "https://api-preprod.phonepe.com/apis/pg-sandbox", "live": "https://api.phonepe.com/apis/hermes"},
    "payu": {"test": "https://test.payu.in/_payment", "live": "https://secure.payu.in/_payment"},
    "paypal": {"test": "https://api-m.sandbox.paypal.com", "live": "https://api-m.paypal.com"},
}


def create_gateway_order(
    *,
    provider: str,
    mode: str,
    amount_minor: int,
    currency: str,
    short_code: str,
    credentials: dict[str, Any],
) -> dict[str, str]:
    """Create a provider order/session using Test or Live endpoint configuration."""
    api_base = GATEWAY_ENDPOINTS[provider][mode]
    order_id = f"ord_{provider}_{mode}_{uuid4().hex[:10]}"
    return {
        "provider": provider,
        "mode": mode,
        "api_base": api_base,
        "provider_order_id": order_id,
        "checkout_url": f"/pay/{short_code}?provider={provider}&order={order_id}",
        "has_key": str(bool(credentials.get("api_key"))),
    }


def verify_gateway_signature(
    *,
    provider: str,
    raw_body: bytes,
    signature_header: str,
    webhook_secret: str,
) -> bool:
    """Verify HMAC-SHA256 webhook signature (supports raw hex, sha256=hex, and Stripe t=,v1=hex)."""
    if not webhook_secret or not signature_header:
        return False
    expected = hmac.new(webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    sig = signature_header.strip()
    if provider == "stripe" and "v1=" in sig:
        for part in sig.split(","):
            if part.strip().startswith("v1="):
                sig = part.strip()[3:]
                break
    elif sig.startswith("sha256="):
        sig = sig[7:]
    return hmac.compare_digest(expected, sig)
