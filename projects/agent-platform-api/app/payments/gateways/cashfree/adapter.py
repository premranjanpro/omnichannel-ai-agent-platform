"""Cashfree PaymentProvider Adapter."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import httpx
from app.payments.contracts import (
    PaymentGatewayError,
    PaymentOrderRequest,
    PaymentOrderResult,
    PaymentProvider,
    PaymentRefundResult,
    PaymentTransactionDetails,
    PaymentVerificationResult,
    WebhookEventData,
)
from app.payments.gateways.common import GATEWAY_ENDPOINTS, hmac_sha256_verify, http_client, parse_amount_minor


class CashfreeAdapter(PaymentProvider):
    provider_name = "cashfree"

    @staticmethod
    def _headers(credentials: dict[str, Any], idempotency_key: str | None = None) -> dict[str, str]:
        api_key = str(credentials.get("api_key") or "").strip()
        api_secret = str(credentials.get("api_secret") or "").strip()
        if not api_key or not api_secret:
            raise PaymentGatewayError("Cashfree requires api_key (client_id) and api_secret")
        h = {
            "x-client-id": api_key,
            "x-client-secret": api_secret,
            "x-api-version": "2023-08-01",
            "Content-Type": "application/json",
        }
        if idempotency_key:
            h["x-idempotency-key"] = idempotency_key
        return h

    def create_order(
        self,
        req: PaymentOrderRequest,
        *,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentOrderResult:
        api_base = GATEWAY_ENDPOINTS["cashfree"][req.mode]
        idem = req.idempotency_key or req.short_code
        payload = {
            "order_id": f"cf_{req.short_code}",
            "order_amount": round(req.amount_minor / 100.0, 2),
            "order_currency": req.currency.upper(),
            "order_note": req.description or f"Payment {req.short_code}",
            "customer_details": {
                "customer_id": req.short_code,
                "customer_name": req.payer_name or "Customer",
                "customer_email": req.payer_email or "customer@example.com",
                "customer_phone": req.payer_phone or "9999999999",
            },
        }
        try:
            with http_client(transport) as client:
                resp = client.post(
                    f"{api_base}/orders",
                    headers=self._headers(credentials, idempotency_key=idem),
                    json=payload,
                )
        except Exception as exc:
            raise PaymentGatewayError(f"Cashfree request failed: {exc}") from exc

        if resp.status_code not in {200, 201}:
            raise PaymentGatewayError(f"Cashfree error ({resp.status_code}): {resp.text[:300]}")
        data = resp.json()
        return PaymentOrderResult(
            provider="cashfree",
            mode=req.mode,
            api_base=api_base,
            provider_order_id=str(data.get("cf_order_id") or data.get("order_id") or f"cf_{req.short_code}"),
            checkout_url=str(data.get("payment_link") or data.get("payments", {}).get("url") or ""),
            is_mock=False,
            idempotency_key=idem,
            raw_response=data,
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
        tx = self.fetch_transaction(
            order_id or provider_payment_id, mode=mode, credentials=credentials, transport=transport
        )
        return PaymentVerificationResult(
            verified=tx.status.upper() == "PAID",
            provider="cashfree",
            provider_payment_id=provider_payment_id,
            status=tx.status,
            amount_minor=tx.amount_minor,
            currency=tx.currency,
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
        api_base = GATEWAY_ENDPOINTS["cashfree"][mode]
        with http_client(transport) as client:
            resp = client.get(f"{api_base}/orders/{provider_order_id}", headers=self._headers(credentials))
        if resp.status_code != 200:
            raise PaymentGatewayError(f"Cashfree fetch_transaction failed ({resp.status_code})")
        data = resp.json()
        amt = data.get("order_amount")
        return PaymentTransactionDetails(
            provider="cashfree",
            provider_order_id=provider_order_id,
            status=str(data.get("order_status") or "unknown"),
            amount_minor=int(round(float(amt) * 100)) if amt is not None else None,
            currency=data.get("order_currency"),
            raw_response=data,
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
        api_base = GATEWAY_ENDPOINTS["cashfree"][mode]
        refund_id = idempotency_key or f"cf_rfnd_{uuid4().hex[:10]}"
        body: dict[str, Any] = {"refund_id": refund_id}
        if amount_minor is not None:
            body["refund_amount"] = round(amount_minor / 100.0, 2)
        with http_client(transport) as client:
            resp = client.post(
                f"{api_base}/orders/{provider_payment_id}/refunds",
                headers=self._headers(credentials, idempotency_key=refund_id),
                json=body,
            )
        if resp.status_code not in {200, 201}:
            raise PaymentGatewayError(f"Cashfree refund failed ({resp.status_code}): {resp.text[:300]}")
        data = resp.json()
        return PaymentRefundResult(
            provider="cashfree",
            refund_id=str(data.get("cf_refund_id") or refund_id),
            provider_payment_id=provider_payment_id,
            status=str(data.get("refund_status") or "PENDING"),
            amount_minor=amount_minor,
            raw_response=data,
        )

    def parse_webhook_event(self, payload: dict[str, Any]) -> WebhookEventData:
        event_type = str(payload.get("type") or payload.get("event") or "").strip().lower()
        data = payload.get("data") or {}
        order = data.get("order") or {}
        payment = data.get("payment") or {}
        provider_order_id = str(payload.get("provider_order_id") or order.get("order_id") or "").strip()
        provider_payment_id = str(payload.get("provider_payment_id") or payment.get("cf_payment_id") or "").strip()
        payment_status = str(
            payment.get("payment_status") or order.get("order_status") or payload.get("status") or ""
        ).strip().lower()
        amount_minor = parse_amount_minor(
            minor_val=payload.get("amount_minor"),
            major_val=(
                payment.get("payment_amount")
                if payment.get("payment_amount") is not None
                else order.get("order_amount")
            ),
        )
        raw_cur = payment.get("payment_currency") or order.get("order_currency") or payload.get("currency")
        currency = str(raw_cur).strip().upper() if raw_cur else None
        is_success = event_type in {
            "payment_success_webhook",
            "payment.success",
            "order.paid",
        } and payment_status in {"success", "paid", "captured"}
        return WebhookEventData(
            provider=self.provider_name,
            event_type=event_type,
            payment_status=payment_status,
            is_success=is_success,
            provider_order_id=provider_order_id,
            provider_payment_id=provider_payment_id,
            amount_minor=amount_minor,
            currency=currency,
            failure_reason=str(payment.get("payment_message") or payload.get("failure_reason") or ""),
        )
