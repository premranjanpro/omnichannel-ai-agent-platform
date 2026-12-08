"""Stripe PaymentProvider Adapter."""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any

import httpx
from app.core.config import get_settings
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
from app.payments.gateways.common import GATEWAY_ENDPOINTS, http_client, parse_amount_minor


class StripeAdapter(PaymentProvider):
    provider_name = "stripe"

    @staticmethod
    def _headers(credentials: dict[str, Any], idempotency_key: str | None = None) -> dict[str, str]:
        api_key = str(credentials.get("api_key") or "").strip()
        if not api_key:
            raise PaymentGatewayError("Stripe requires api_key")
        h = {"Authorization": f"Bearer {api_key}"}
        if idempotency_key:
            h["Idempotency-Key"] = idempotency_key
        return h

    def create_order(
        self,
        req: PaymentOrderRequest,
        *,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentOrderResult:
        api_base = GATEWAY_ENDPOINTS["stripe"][req.mode]
        web_base = get_settings().public_web_url.rstrip("/")
        success_url = req.success_url or f"{web_base}/pay/{req.short_code}?status=paid"
        cancel_url = req.cancel_url or f"{web_base}/pay/{req.short_code}?status=cancelled"
        idem = req.idempotency_key or req.short_code
        try:
            with http_client(transport) as client:
                resp = client.post(
                    f"{api_base}/checkout/sessions",
                    headers=self._headers(credentials, idempotency_key=idem),
                    data={
                        "mode": "payment",
                        "success_url": success_url,
                        "cancel_url": cancel_url,
                        "line_items[0][price_data][currency]": req.currency.lower(),
                        "line_items[0][price_data][unit_amount]": str(int(req.amount_minor)),
                        "line_items[0][price_data][product_data][name]": req.description or f"Payment {req.short_code}",
                        "line_items[0][quantity]": "1",
                        "client_reference_id": req.short_code,
                    },
                )
        except Exception as exc:
            raise PaymentGatewayError(f"Stripe request failed: {exc}") from exc

        if resp.status_code not in {200, 201}:
            raise PaymentGatewayError(f"Stripe error ({resp.status_code}): {resp.text[:300]}")
        data = resp.json()
        return PaymentOrderResult(
            provider="stripe",
            mode=req.mode,
            api_base=api_base,
            provider_order_id=str(data.get("id") or f"cs_{req.short_code}"),
            checkout_url=str(data.get("url") or ""),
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
            verified=tx.status in {"paid", "complete", "succeeded"},
            provider="stripe",
            provider_payment_id=provider_payment_id,
            status=tx.status,
            amount_minor=tx.amount_minor,
            currency=tx.currency,
        )

    DEFAULT_WEBHOOK_TOLERANCE_SECONDS = 300

    def verify_webhook(
        self,
        *,
        raw_body: bytes,
        signature_header: str,
        webhook_secret: str,
        tolerance_seconds: int = DEFAULT_WEBHOOK_TOLERANCE_SECONDS,
        now_ts: int | None = None,
    ) -> bool:
        if not webhook_secret or not signature_header:
            return False

        timestamp: int | None = None
        v1_signatures: list[str] = []
        for part in signature_header.split(","):
            item = part.strip()
            if "=" not in item:
                continue
            k, v = item.split("=", 1)
            k = k.strip()
            v = v.strip()
            if k == "t":
                try:
                    timestamp = int(v)
                except ValueError:
                    return False
            elif k == "v1" and v:
                v1_signatures.append(v)

        if timestamp is None or timestamp <= 0 or not v1_signatures:
            return False

        current_ts = int(time.time()) if now_ts is None else int(now_ts)
        if tolerance_seconds > 0 and abs(current_ts - timestamp) > tolerance_seconds:
            return False

        signed_payload = f"{timestamp}.".encode() + raw_body
        expected = hmac.new(webhook_secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
        return any(hmac.compare_digest(expected, sig) for sig in v1_signatures)

    def fetch_transaction(
        self,
        provider_order_id: str,
        *,
        mode: str,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentTransactionDetails:
        api_base = GATEWAY_ENDPOINTS["stripe"][mode]
        with http_client(transport) as client:
            resp = client.get(f"{api_base}/checkout/sessions/{provider_order_id}", headers=self._headers(credentials))
        if resp.status_code != 200:
            raise PaymentGatewayError(f"Stripe fetch_transaction failed ({resp.status_code})")
        data = resp.json()
        return PaymentTransactionDetails(
            provider="stripe",
            provider_order_id=provider_order_id,
            status=str(data.get("payment_status") or data.get("status") or "unknown"),
            amount_minor=data.get("amount_total"),
            currency=data.get("currency"),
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
        api_base = GATEWAY_ENDPOINTS["stripe"][mode]
        form: dict[str, str] = {"payment_intent": provider_payment_id}
        if amount_minor is not None:
            form["amount"] = str(int(amount_minor))
        with http_client(transport) as client:
            resp = client.post(
                f"{api_base}/refunds",
                headers=self._headers(credentials, idempotency_key=idempotency_key),
                data=form,
            )
        if resp.status_code not in {200, 201}:
            raise PaymentGatewayError(f"Stripe refund failed ({resp.status_code}): {resp.text[:300]}")
        data = resp.json()
        return PaymentRefundResult(
            provider="stripe",
            refund_id=str(data.get("id") or ""),
            provider_payment_id=provider_payment_id,
            status=str(data.get("status") or "succeeded"),
            amount_minor=data.get("amount"),
            raw_response=data,
        )

    def parse_webhook_event(self, payload: dict[str, Any]) -> WebhookEventData:
        event_type = str(payload.get("type") or payload.get("event") or "").strip().lower()
        obj = (payload.get("data") or {}).get("object") or {}
        provider_order_id = str(payload.get("provider_order_id") or obj.get("id") or "").strip()
        provider_payment_id = str(
            payload.get("provider_payment_id") or obj.get("payment_intent") or obj.get("id") or ""
        ).strip()
        payment_status = str(
            obj.get("payment_status") or obj.get("status") or payload.get("status") or ""
        ).strip().lower()
        minor_raw = (
            obj.get("amount_received")
            if obj.get("amount_received") is not None
            else (
                obj.get("amount_total")
                if obj.get("amount_total") is not None
                else (obj.get("amount") if obj.get("amount") is not None else payload.get("amount_minor"))
            )
        )
        amount_minor = parse_amount_minor(minor_val=minor_raw)
        raw_cur = obj.get("currency") or payload.get("currency")
        currency = str(raw_cur).strip().upper() if raw_cur else None
        is_success = event_type in {
            "checkout.session.completed",
            "checkout.session.async_payment_succeeded",
            "payment_intent.succeeded",
            "charge.succeeded",
        } and payment_status in {"paid", "succeeded", "complete"}
        last_err = (obj.get("last_payment_error") or {}).get("message") or ""
        return WebhookEventData(
            provider=self.provider_name,
            event_type=event_type,
            payment_status=payment_status,
            is_success=is_success,
            provider_order_id=provider_order_id,
            provider_payment_id=provider_payment_id,
            amount_minor=amount_minor,
            currency=currency,
            failure_reason=str(last_err or payload.get("failure_reason") or ""),
        )
