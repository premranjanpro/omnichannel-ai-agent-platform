"""Explicit Mock Payment Adapter (never masquerades as a real gateway order)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import httpx
from app.payments.contracts import (
    PaymentOrderRequest,
    PaymentOrderResult,
    PaymentProvider,
    PaymentRefundResult,
    PaymentTransactionDetails,
    PaymentVerificationResult,
)
from app.payments.gateways.common import hmac_sha256_verify


class MockPaymentAdapter(PaymentProvider):
    provider_name = "mock"
    is_mock = True

    def create_order(
        self,
        req: PaymentOrderRequest,
        *,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentOrderResult:
        target_provider = str(credentials.get("_target_provider") or "mock")
        order_id = f"mock_ord_{target_provider}_{req.mode}_{uuid4().hex[:10]}"
        return PaymentOrderResult(
            provider="mock",
            mode=req.mode,
            api_base="mock://local",
            provider_order_id=order_id,
            checkout_url=f"/pay/{req.short_code}?provider=mock&order={order_id}",
            is_mock=True,
            idempotency_key=req.idempotency_key or req.short_code,
            raw_response={"mock": True, "intended_provider": target_provider},
        )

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
        return PaymentVerificationResult(
            verified=True,
            provider="mock",
            provider_payment_id=provider_payment_id,
            status="paid",
        )

    def verify_webhook(self, *, raw_body: bytes, signature_header: str, webhook_secret: str) -> bool:
        return hmac_sha256_verify(raw_body, signature_header, webhook_secret)

    def fetch_transaction(
        self,
        provider_order_id: str,
        *,
        mode: str,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentTransactionDetails:
        return PaymentTransactionDetails(
            provider="mock",
            provider_order_id=provider_order_id,
            status="paid",
            raw_response={"mock": True},
        )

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
        return PaymentRefundResult(
            provider="mock",
            refund_id=f"mock_rfnd_{uuid4().hex[:10]}",
            provider_payment_id=provider_payment_id,
            status="processed",
            amount_minor=amount_minor,
            raw_response={"mock": True},
        )
