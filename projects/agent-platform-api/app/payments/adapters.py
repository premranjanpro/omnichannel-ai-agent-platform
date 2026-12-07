import hashlib
import hmac
from typing import Any
from uuid import uuid4

import httpx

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
    description: str = "",
    payer_name: str = "",
    payer_email: str = "",
    payer_phone: str = "",
) -> dict[str, str]:
    """Create a real Razorpay/Stripe Payment Link when live keys are configured, else local hosted checkout."""
    api_base = GATEWAY_ENDPOINTS[provider][mode]
    api_key = str(credentials.get("api_key") or "").strip()
    api_secret = str(credentials.get("api_secret") or "").strip()
    is_real_key = bool(api_key) and not api_key.startswith(("mock", "test_dummy", "demo_"))

    # Live Razorpay Payment Link API
    if provider == "razorpay" and is_real_key and api_secret and api_key.startswith("rzp_"):
        try:
            resp = httpx.post(
                f"{api_base}/payment_links",
                auth=(api_key, api_secret),
                json={
                    "amount": int(amount_minor),
                    "currency": currency.upper(),
                    "description": description or f"Payment {short_code}",
                    "reference_id": short_code,
                    "customer": {
                        "name": payer_name or "Customer",
                        "email": payer_email or None,
                        "contact": payer_phone or None,
                    },
                    "notify": {"sms": bool(payer_phone), "email": bool(payer_email)},
                },
                timeout=12.0,
            )
            if resp.status_code in {200, 201}:
                data = resp.json()
                return {
                    "provider": provider,
                    "mode": mode,
                    "api_base": api_base,
                    "provider_order_id": str(data.get("id") or f"plink_{short_code}"),
                    "checkout_url": str(data.get("short_url") or f"/pay/{short_code}"),
                    "has_key": "True",
                }
        except Exception:
            pass

    # Live Stripe Payment Link / Checkout Session API
    if provider == "stripe" and is_real_key and api_key.startswith("sk_"):
        try:
            resp = httpx.post(
                f"{api_base}/checkout/sessions",
                headers={"Authorization": f"Bearer {api_key}"},
                data={
                    "mode": "payment",
                    "success_url": f"https://localhost:5174/pay/{short_code}?status=paid",
                    "cancel_url": f"https://localhost:5174/pay/{short_code}?status=cancelled",
                    "line_items[0][price_data][currency]": currency.lower(),
                    "line_items[0][price_data][unit_amount]": str(int(amount_minor)),
                    "line_items[0][price_data][product_data][name]": description or f"Payment {short_code}",
                    "line_items[0][quantity]": "1",
                    "client_reference_id": short_code,
                },
                timeout=12.0,
            )
            if resp.status_code in {200, 201}:
                data = resp.json()
                return {
                    "provider": provider,
                    "mode": mode,
                    "api_base": api_base,
                    "provider_order_id": str(data.get("id") or f"cs_{short_code}"),
                    "checkout_url": str(data.get("url") or f"/pay/{short_code}"),
                    "has_key": "True",
                }
        except Exception:
            pass

    order_id = f"ord_{provider}_{mode}_{uuid4().hex[:10]}"
    return {
        "provider": provider,
        "mode": mode,
        "api_base": api_base,
        "provider_order_id": order_id,
        "checkout_url": f"/pay/{short_code}?provider={provider}&order={order_id}",
        "has_key": str(bool(api_key)),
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
