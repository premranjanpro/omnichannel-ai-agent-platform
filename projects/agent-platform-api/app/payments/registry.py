"""Central Payment Gateway Connector & Auto-Discovery Registry.

Automatically discovers and connects every `PaymentProvider` subclass located
inside `app/payments/gateways/<gateway>/adapter.py`. Adding a new payment
gateway folder connects it without modifying core payment routing or services.
"""

from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path
from typing import Any

import httpx
from app.payments.contracts import (
    PaymentGatewayError,
    PaymentOrderRequest,
    PaymentProvider,
    WebhookEventData,
    get_payment_provider,
    list_payment_providers,
    register_payment_provider,
    reset_payment_providers,
)
from app.payments.gateways.common import GATEWAY_ENDPOINTS, hmac_sha256_verify, is_mock_credentials


def discover_and_register_payment_gateways() -> list[str]:
    """Auto-discover and register all PaymentProvider adapters under app/payments/gateways/*."""
    gateways_dir = Path(__file__).resolve().parent / "gateways"
    for mod_info in pkgutil.iter_modules([str(gateways_dir)]):
        if not mod_info.ispkg or mod_info.name.startswith("_"):
            continue
        mod = importlib.import_module(f"app.payments.gateways.{mod_info.name}.adapter")
        for attr in vars(mod).values():
            if (
                isinstance(attr, type)
                and issubclass(attr, PaymentProvider)
                and attr is not PaymentProvider
            ):
                instance = attr()
                if get_payment_provider(instance.provider_name) is None:
                    register_payment_provider(instance)
    return list_payment_providers()


# Connect all gateway folders at module import
discover_and_register_payment_gateways()


def get_supported_providers(*, include_mock: bool = False) -> list[str]:
    """Return all registered payment gateway names discovered from app/payments/gateways/*."""
    providers = discover_and_register_payment_gateways()
    if include_mock:
        return providers
    return [p for p in providers if p != "mock"]


SUPPORTED_PROVIDERS = tuple(get_supported_providers())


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
    idempotency_key: str = "",
    transport: httpx.BaseTransport | None = None,
) -> dict[str, str]:
    """Create a gateway order/payment link via the connected PaymentProvider adapter."""
    discover_and_register_payment_gateways()
    api_key = str(
        credentials.get("api_key") or credentials.get("client_id") or credentials.get("merchant_id") or ""
    ).strip()
    req = PaymentOrderRequest(
        mode=mode,
        amount_minor=amount_minor,
        currency=currency,
        short_code=short_code,
        description=description,
        payer_name=payer_name,
        payer_email=payer_email,
        payer_phone=payer_phone,
        idempotency_key=idempotency_key or short_code,
    )

    if provider == "mock" or is_mock_credentials(credentials):
        mock_adapter = get_payment_provider("mock")
        if mock_adapter is None:
            raise PaymentGatewayError("MockPaymentAdapter is not registered")
        res = mock_adapter.create_order(
            req,
            credentials={**credentials, "_target_provider": provider},
            transport=transport,
        )
        return res.to_legacy_dict(has_key=bool(api_key))

    adapter = get_payment_provider(provider)
    if adapter is None:
        raise PaymentGatewayError(f"Unsupported payment provider '{provider}'")
    res = adapter.create_order(req, credentials=credentials, transport=transport)
    return res.to_legacy_dict(has_key=True)


def verify_gateway_signature(
    *,
    provider: str,
    raw_body: bytes,
    signature_header: str,
    webhook_secret: str,
) -> bool:
    """Verify webhook signature using the connected PaymentProvider adapter."""
    discover_and_register_payment_gateways()
    adapter = get_payment_provider(provider)
    if adapter is not None:
        return adapter.verify_webhook(
            raw_body=raw_body,
            signature_header=signature_header,
            webhook_secret=webhook_secret,
        )
    return hmac_sha256_verify(raw_body, signature_header, webhook_secret)


def parse_gateway_webhook(
    *,
    provider: str,
    payload: dict[str, Any],
) -> WebhookEventData:
    """Parse and validate a provider-specific webhook payload."""
    discover_and_register_payment_gateways()
    adapter = get_payment_provider(provider)
    if adapter is None:
        raise PaymentGatewayError(f"Unsupported payment provider '{provider}'")
    return adapter.parse_webhook_event(payload)


__all__ = [
    "GATEWAY_ENDPOINTS",
    "SUPPORTED_PROVIDERS",
    "create_gateway_order",
    "discover_and_register_payment_gateways",
    "get_payment_provider",
    "get_supported_providers",
    "list_payment_providers",
    "parse_gateway_webhook",
    "register_payment_provider",
    "reset_payment_providers",
    "verify_gateway_signature",
]
