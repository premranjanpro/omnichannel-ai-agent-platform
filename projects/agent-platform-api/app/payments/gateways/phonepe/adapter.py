"""PhonePe PaymentProvider Adapter."""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any
from uuid import uuid4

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
from app.payments.gateways.common import GATEWAY_ENDPOINTS, hmac_sha256_verify, http_client, parse_amount_minor


class PhonePeAdapter(PaymentProvider):
    provider_name = "phonepe"

    @staticmethod
    def _creds(credentials: dict[str, Any]) -> tuple[str, str, str]:
        merchant_id = str(credentials.get("api_key") or credentials.get("merchant_id") or "").strip()
        salt_key = str(credentials.get("api_secret") or credentials.get("salt_key") or "").strip()
        salt_index = str(credentials.get("salt_index") or "1").strip()
        if not merchant_id or not salt_key:
            raise PaymentGatewayError("PhonePe requires merchant_id (api_key) and salt_key (api_secret)")
        return merchant_id, salt_key, salt_index

    def create_order(
        self,
        req: PaymentOrderRequest,
        *,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentOrderResult:
        api_base = GATEWAY_ENDPOINTS["phonepe"][req.mode]
        merchant_id, salt_key, salt_index = self._creds(credentials)
        web_base = get_settings().public_web_url.rstrip("/")
        tx_id = req.idempotency_key or f"PP_{req.short_code}"
        payload = {
            "merchantId": merchant_id,
            "merchantTransactionId": tx_id,
            "merchantUserId": req.short_code,
            "amount": int(req.amount_minor),
            "redirectUrl": req.success_url or f"{web_base}/pay/{req.short_code}?status=paid",
            "redirectMode": "REDIRECT",
            "paymentInstrument": {"type": "PAY_PAGE"},
        }
        b64 = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
        x_verify = hashlib.sha256(f"{b64}/pg/v1/pay{salt_key}".encode()).hexdigest() + f"###{salt_index}"
        try:
            with http_client(transport) as client:
                resp = client.post(
                    f"{api_base}/pg/v1/pay",
                    headers={"Content-Type": "application/json", "X-VERIFY": x_verify},
                    json={"request": b64},
                )
        except Exception as exc:
            raise PaymentGatewayError(f"PhonePe request failed: {exc}") from exc

        if resp.status_code not in {200, 201}:
            raise PaymentGatewayError(f"PhonePe error ({resp.status_code}): {resp.text[:300]}")
        data = resp.json()
        if not data.get("success", True):
            raise PaymentGatewayError(f"PhonePe rejected order: {data.get('message', 'unknown error')}")
        redirect_url = (
            ((data.get("data") or {}).get("instrumentResponse") or {}).get("redirectInfo") or {}
        ).get("url") or ""
        return PaymentOrderResult(
            provider="phonepe",
            mode=req.mode,
            api_base=api_base,
            provider_order_id=tx_id,
            checkout_url=str(redirect_url),
            is_mock=False,
            idempotency_key=tx_id,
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
            verified=tx.status in {"PAYMENT_SUCCESS", "COMPLETED", "SUCCESS"},
            provider="phonepe",
            provider_payment_id=provider_payment_id,
            status=tx.status,
            amount_minor=tx.amount_minor,
            currency="INR",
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
        api_base = GATEWAY_ENDPOINTS["phonepe"][mode]
        merchant_id, salt_key, salt_index = self._creds(credentials)
        path = f"/pg/v1/status/{merchant_id}/{provider_order_id}"
        x_verify = hashlib.sha256(f"{path}{salt_key}".encode()).hexdigest() + f"###{salt_index}"
        with http_client(transport) as client:
            resp = client.get(f"{api_base}{path}", headers={"X-VERIFY": x_verify, "X-MERCHANT-ID": merchant_id})
        if resp.status_code != 200:
            raise PaymentGatewayError(f"PhonePe fetch_transaction failed ({resp.status_code})")
        data = resp.json()
        inner = data.get("data") or {}
        return PaymentTransactionDetails(
            provider="phonepe",
            provider_order_id=provider_order_id,
            status=str(data.get("code") or inner.get("state") or "unknown"),
            amount_minor=inner.get("amount"),
            currency="INR",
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
        api_base = GATEWAY_ENDPOINTS["phonepe"][mode]
        merchant_id, salt_key, salt_index = self._creds(credentials)
        refund_id = idempotency_key or f"PPR_{uuid4().hex[:10]}"
        payload = {
            "merchantId": merchant_id,
            "merchantUserId": merchant_id,
            "originalTransactionId": provider_payment_id,
            "merchantTransactionId": refund_id,
            "amount": int(amount_minor or 0),
        }
        b64 = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
        x_verify = hashlib.sha256(f"{b64}/pg/v1/refund{salt_key}".encode()).hexdigest() + f"###{salt_index}"
        with http_client(transport) as client:
            resp = client.post(
                f"{api_base}/pg/v1/refund",
                headers={"Content-Type": "application/json", "X-VERIFY": x_verify},
                json={"request": b64},
            )
        if resp.status_code not in {200, 201}:
            raise PaymentGatewayError(f"PhonePe refund failed ({resp.status_code}): {resp.text[:300]}")
        data = resp.json()
        return PaymentRefundResult(
            provider="phonepe",
            refund_id=refund_id,
            provider_payment_id=provider_payment_id,
            status=str(data.get("code") or "PAYMENT_PENDING"),
            amount_minor=amount_minor,
            raw_response=data,
        )

    def parse_webhook_event(self, payload: dict[str, Any]) -> WebhookEventData:
        event_type = str(payload.get("event") or payload.get("type") or "").strip().lower()
        data = payload.get("data") or {}
        provider_order_id = str(
            payload.get("provider_order_id") or data.get("merchantTransactionId") or ""
        ).strip()
        provider_payment_id = str(
            payload.get("provider_payment_id") or data.get("transactionId") or ""
        ).strip()
        payment_status = str(
            data.get("state") or payload.get("code") or payload.get("status") or ""
        ).strip().lower()
        amount_minor = parse_amount_minor(
            minor_val=data.get("amount") if data.get("amount") is not None else payload.get("amount_minor")
        )
        raw_cur = data.get("currency") or payload.get("currency")
        currency = str(raw_cur).strip().upper() if raw_cur else None
        is_success = event_type in {
            "pg.order.completed",
            "payment.success",
            "checkout.order.completed",
        } and payment_status in {"completed", "success", "paid", "payment_success"}
        return WebhookEventData(
            provider=self.provider_name,
            event_type=event_type,
            payment_status=payment_status,
            is_success=is_success,
            provider_order_id=provider_order_id,
            provider_payment_id=provider_payment_id,
            amount_minor=amount_minor,
            currency=currency,
            failure_reason=str(payload.get("message") or payload.get("failure_reason") or ""),
        )
