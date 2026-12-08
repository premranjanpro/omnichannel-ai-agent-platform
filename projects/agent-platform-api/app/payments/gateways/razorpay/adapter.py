"""Razorpay PaymentProvider Adapter."""

from __future__ import annotations

import hashlib
import hmac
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
)
from app.payments.gateways.common import GATEWAY_ENDPOINTS, hmac_sha256_verify, http_client


class RazorpayAdapter(PaymentProvider):
    provider_name = "razorpay"

    @staticmethod
    def _auth(credentials: dict[str, Any]) -> tuple[str, str]:
        api_key = str(credentials.get("api_key") or "").strip()
        api_secret = str(credentials.get("api_secret") or "").strip()
        if not api_key or not api_secret:
            raise PaymentGatewayError("Razorpay requires both api_key and api_secret")
        return api_key, api_secret

    def create_order(
        self,
        req: PaymentOrderRequest,
        *,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentOrderResult:
        api_base = GATEWAY_ENDPOINTS["razorpay"][req.mode]
        auth = self._auth(credentials)
        idem = req.idempotency_key or req.short_code
        try:
            with http_client(transport) as client:
                resp = client.post(
                    f"{api_base}/payment_links",
                    auth=auth,
                    headers={"X-Razorpay-Idempotency": idem},
                    json={
                        "amount": int(req.amount_minor),
                        "currency": req.currency.upper(),
                        "description": req.description or f"Payment {req.short_code}",
                        "reference_id": req.short_code,
                        "customer": {
                            "name": req.payer_name or "Customer",
                            "email": req.payer_email or None,
                            "contact": req.payer_phone or None,
                        },
                        "notify": {"sms": bool(req.payer_phone), "email": bool(req.payer_email)},
                    },
                )
        except Exception as exc:
            raise PaymentGatewayError(f"Razorpay request failed: {exc}") from exc

        if resp.status_code not in {200, 201}:
            raise PaymentGatewayError(f"Razorpay error ({resp.status_code}): {resp.text[:300]}")
        data = resp.json()
        return PaymentOrderResult(
            provider="razorpay",
            mode=req.mode,
            api_base=api_base,
            provider_order_id=str(data.get("id") or f"plink_{req.short_code}"),
            checkout_url=str(data.get("short_url") or ""),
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
        api_key, api_secret = self._auth(credentials)
        if signature and order_id:
            expected = hmac.new(
                api_secret.encode("utf-8"),
                f"{order_id}|{provider_payment_id}".encode(),
                hashlib.sha256,
            ).hexdigest()
            ok = hmac.compare_digest(expected, signature.strip())
            return PaymentVerificationResult(
                verified=ok,
                provider="razorpay",
                provider_payment_id=provider_payment_id,
                status="paid" if ok else "failed",
            )
        api_base = GATEWAY_ENDPOINTS["razorpay"][mode]
        with http_client(transport) as client:
            resp = client.get(f"{api_base}/payments/{provider_payment_id}", auth=(api_key, api_secret))
        if resp.status_code != 200:
            raise PaymentGatewayError(f"Razorpay verify_payment failed ({resp.status_code})")
        data = resp.json()
        status = str(data.get("status") or "")
        return PaymentVerificationResult(
            verified=status in {"captured", "authorized"},
            provider="razorpay",
            provider_payment_id=provider_payment_id,
            status=status,
            amount_minor=data.get("amount"),
            currency=data.get("currency"),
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
        api_base = GATEWAY_ENDPOINTS["razorpay"][mode]
        with http_client(transport) as client:
            resp = client.get(f"{api_base}/payment_links/{provider_order_id}", auth=self._auth(credentials))
        if resp.status_code != 200:
            raise PaymentGatewayError(f"Razorpay fetch_transaction failed ({resp.status_code})")
        data = resp.json()
        return PaymentTransactionDetails(
            provider="razorpay",
            provider_order_id=provider_order_id,
            status=str(data.get("status") or "unknown"),
            amount_minor=data.get("amount"),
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
        api_base = GATEWAY_ENDPOINTS["razorpay"][mode]
        body: dict[str, Any] = {}
        if amount_minor is not None:
            body["amount"] = int(amount_minor)
        headers = {"X-Razorpay-Idempotency": idempotency_key} if idempotency_key else {}
        with http_client(transport) as client:
            resp = client.post(
                f"{api_base}/payments/{provider_payment_id}/refund",
                auth=self._auth(credentials),
                headers=headers,
                json=body,
            )
        if resp.status_code not in {200, 201}:
            raise PaymentGatewayError(f"Razorpay refund failed ({resp.status_code}): {resp.text[:300]}")
        data = resp.json()
        return PaymentRefundResult(
            provider="razorpay",
            refund_id=str(data.get("id") or ""),
            provider_payment_id=provider_payment_id,
            status=str(data.get("status") or "processed"),
            amount_minor=data.get("amount"),
            raw_response=data,
        )
