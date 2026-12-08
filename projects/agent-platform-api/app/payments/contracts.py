"""Common Payment Provider Contracts and Adapter Registry.

Every payment gateway (Razorpay, Stripe, Cashfree, PhonePe, PayU, PayPal, Mock)
implements `PaymentProvider` with explicit order creation, payment verification,
webhook verification, transaction lookup, refund, and idempotency support.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import httpx


class PaymentGatewayError(RuntimeError):
    """Raised when a real payment gateway request fails or returns an invalid response."""


@dataclass
class PaymentOrderRequest:
    mode: str
    amount_minor: int
    currency: str
    short_code: str
    description: str = ""
    payer_name: str = ""
    payer_email: str = ""
    payer_phone: str = ""
    success_url: str = ""
    cancel_url: str = ""
    idempotency_key: str = ""


@dataclass
class PaymentOrderResult:
    provider: str
    mode: str
    api_base: str
    provider_order_id: str
    checkout_url: str
    is_mock: bool = False
    idempotency_key: str = ""
    raw_response: dict[str, Any] = field(default_factory=dict)

    def to_legacy_dict(self, has_key: bool) -> dict[str, str]:
        return {
            "provider": self.provider,
            "mode": self.mode,
            "api_base": self.api_base,
            "provider_order_id": self.provider_order_id,
            "checkout_url": self.checkout_url,
            "has_key": str(has_key),
            "is_mock": str(self.is_mock),
        }


@dataclass
class PaymentVerificationResult:
    verified: bool
    provider: str
    provider_payment_id: str
    status: str
    amount_minor: int | None = None
    currency: str | None = None


@dataclass
class PaymentTransactionDetails:
    provider: str
    provider_order_id: str
    status: str
    amount_minor: int | None = None
    currency: str | None = None
    raw_response: dict[str, Any] = field(default_factory=dict)


@dataclass
class PaymentRefundResult:
    provider: str
    refund_id: str
    provider_payment_id: str
    status: str
    amount_minor: int | None = None
    raw_response: dict[str, Any] = field(default_factory=dict)


@dataclass
class WebhookEventData:
    provider: str
    event_type: str
    payment_status: str
    is_success: bool
    provider_order_id: str
    provider_payment_id: str
    amount_minor: int | None = None
    currency: str | None = None
    failure_reason: str = ""


class PaymentProvider(ABC):
    """Contract implemented by all payment gateway adapters."""

    provider_name: str
    is_mock: bool = False

    @abstractmethod
    def create_order(
        self,
        req: PaymentOrderRequest,
        *,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentOrderResult:
        """Create an order or payment link on the gateway."""

    @abstractmethod
    def verify_payment(
        self,
        provider_payment_id: str,
        *,
        mode: str,
        credentials: dict[str, Any],
        order_id: str | None = None,
        signature: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentVerificationResult:
        """Verify payment authenticity / status with the gateway."""

    @abstractmethod
    def verify_webhook(
        self,
        *,
        raw_body: bytes,
        signature_header: str,
        webhook_secret: str,
    ) -> bool:
        """Verify an inbound webhook signature."""

    @abstractmethod
    def fetch_transaction(
        self,
        provider_order_id: str,
        *,
        mode: str,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentTransactionDetails:
        """Fetch live transaction/order status from the gateway."""

    @abstractmethod
    def refund(
        self,
        provider_payment_id: str,
        *,
        mode: str,
        credentials: dict[str, Any],
        amount_minor: int | None = None,
        idempotency_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentRefundResult:
        """Initiate a full or partial refund."""

    def parse_webhook_event(self, payload: dict[str, Any]) -> WebhookEventData:
        """Parse and validate provider-specific webhook event, status, amount, and currency."""
        event_type = str(payload.get("event") or payload.get("type") or "").strip().lower()
        payment_status = str(payload.get("status") or payload.get("payment_status") or "").strip().lower()
        raw_amount = payload.get("amount_minor")
        amount_minor = int(raw_amount) if raw_amount is not None else None
        raw_cur = payload.get("currency")
        currency = str(raw_cur).strip().upper() if raw_cur else None
        is_success = event_type in {
            "payment.captured",
            "payment.succeeded",
            "payment.paid",
            "order.paid",
        } and payment_status in {"paid", "captured", "succeeded", "success", "completed"}
        return WebhookEventData(
            provider=self.provider_name,
            event_type=event_type,
            payment_status=payment_status,
            is_success=is_success,
            provider_order_id=str(payload.get("provider_order_id") or "").strip(),
            provider_payment_id=str(payload.get("provider_payment_id") or "").strip(),
            amount_minor=amount_minor,
            currency=currency,
            failure_reason=str(payload.get("failure_reason") or payload.get("error_description") or ""),
        )


_PAYMENT_PROVIDERS: dict[str, PaymentProvider] = {}


def register_payment_provider(adapter: PaymentProvider) -> None:
    _PAYMENT_PROVIDERS[adapter.provider_name.strip().lower()] = adapter


def get_payment_provider(provider_name: str) -> PaymentProvider | None:
    return _PAYMENT_PROVIDERS.get(provider_name.strip().lower())


def list_payment_providers() -> list[str]:
    return sorted(_PAYMENT_PROVIDERS.keys())


def reset_payment_providers() -> None:
    _PAYMENT_PROVIDERS.clear()
