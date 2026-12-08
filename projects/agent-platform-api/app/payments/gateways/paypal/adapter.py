"""PayPal PaymentProvider Adapter."""

from __future__ import annotations

import base64
from typing import Any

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


class PayPalAdapter(PaymentProvider):
    provider_name = "paypal"

    @staticmethod
    def _auth_header(credentials: dict[str, Any]) -> dict[str, str]:
        bearer = str(credentials.get("access_token") or "").strip()
        if bearer:
            return {"Authorization": f"Bearer {bearer}", "Content-Type": "application/json"}
        cid = str(credentials.get("api_key") or credentials.get("client_id") or "").strip()
        sec = str(credentials.get("api_secret") or "").strip()
        if not cid or not sec:
            raise PaymentGatewayError("PayPal requires client_id (api_key) and api_secret")
        basic = base64.b64encode(f"{cid}:{sec}".encode()).decode("ascii")
        return {"Authorization": f"Basic {basic}", "Content-Type": "application/json"}

    def create_order(
        self,
        req: PaymentOrderRequest,
        *,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentOrderResult:
        api_base = GATEWAY_ENDPOINTS["paypal"][req.mode]
        idem = req.idempotency_key or req.short_code
        headers = {**self._auth_header(credentials), "PayPal-Request-Id": idem}
        body = {
            "intent": "CAPTURE",
            "purchase_units": [
                {
                    "reference_id": req.short_code,
                    "description": req.description or f"Payment {req.short_code}",
                    "amount": {
                        "currency_code": req.currency.upper(),
                        "value": f"{req.amount_minor / 100.0:.2f}",
                    },
                }
            ],
        }
        try:
            with http_client(transport) as client:
                resp = client.post(f"{api_base}/v2/checkout/orders", headers=headers, json=body)
        except Exception as exc:
            raise PaymentGatewayError(f"PayPal request failed: {exc}") from exc

        if resp.status_code not in {200, 201}:
            raise PaymentGatewayError(f"PayPal error ({resp.status_code}): {resp.text[:300]}")
        data = resp.json()
        approve_url = next(
            (lnk.get("href") for lnk in (data.get("links") or []) if lnk.get("rel") in {"approve", "payer-action"}),
            "",
        )
        return PaymentOrderResult(
            provider="paypal",
            mode=req.mode,
            api_base=api_base,
            provider_order_id=str(data.get("id") or f"pp_{req.short_code}"),
            checkout_url=str(approve_url or ""),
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
            verified=tx.status.upper() in {"COMPLETED", "APPROVED"},
            provider="paypal",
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
        api_base = GATEWAY_ENDPOINTS["paypal"][mode]
        with http_client(transport) as client:
            resp = client.get(f"{api_base}/v2/checkout/orders/{provider_order_id}", headers=self._auth_header(credentials))
        if resp.status_code != 200:
            raise PaymentGatewayError(f"PayPal fetch_transaction failed ({resp.status_code})")
        data = resp.json()
        return PaymentTransactionDetails(
            provider="paypal",
            provider_order_id=provider_order_id,
            status=str(data.get("status") or "unknown"),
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
        api_base = GATEWAY_ENDPOINTS["paypal"][mode]
        headers = self._auth_header(credentials)
        if idempotency_key:
            headers["PayPal-Request-Id"] = idempotency_key
        body: dict[str, Any] = {}
        if amount_minor is not None:
            body["amount"] = {"value": f"{amount_minor / 100.0:.2f}", "currency_code": "USD"}
        with http_client(transport) as client:
            resp = client.post(
                f"{api_base}/v2/payments/captures/{provider_payment_id}/refund",
                headers=headers,
                json=body,
            )
        if resp.status_code not in {200, 201}:
            raise PaymentGatewayError(f"PayPal refund failed ({resp.status_code}): {resp.text[:300]}")
        data = resp.json()
        return PaymentRefundResult(
            provider="paypal",
            refund_id=str(data.get("id") or ""),
            provider_payment_id=provider_payment_id,
            status=str(data.get("status") or "COMPLETED"),
            amount_minor=amount_minor,
            raw_response=data,
        )

    def parse_webhook_event(self, payload: dict[str, Any]) -> WebhookEventData:
        event_type = str(payload.get("event_type") or payload.get("event") or "").strip().lower()
        res = payload.get("resource") or {}
        amt_obj = res.get("amount") or {}
        provider_order_id = str(
            payload.get("provider_order_id")
            or ((res.get("supplementary_data") or {}).get("related_ids") or {}).get("order_id")
            or res.get("id")
            or ""
        ).strip()
        provider_payment_id = str(payload.get("provider_payment_id") or res.get("id") or "").strip()
        payment_status = str(res.get("status") or payload.get("status") or "").strip().lower()
        amount_minor = parse_amount_minor(
            minor_val=payload.get("amount_minor"),
            major_val=amt_obj.get("value"),
        )
        raw_cur = amt_obj.get("currency_code") or payload.get("currency")
        currency = str(raw_cur).strip().upper() if raw_cur else None
        is_success = event_type in {
            "payment.capture.completed",
            "checkout.order.completed",
        } and payment_status in {"completed", "captured", "paid"}
        return WebhookEventData(
            provider=self.provider_name,
            event_type=event_type,
            payment_status=payment_status,
            is_success=is_success,
            provider_order_id=provider_order_id,
            provider_payment_id=provider_payment_id,
            amount_minor=amount_minor,
            currency=currency,
            failure_reason=str(payload.get("summary") or payload.get("failure_reason") or ""),
        )
