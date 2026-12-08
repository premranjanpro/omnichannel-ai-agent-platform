"""PayU PaymentProvider Adapter."""

from __future__ import annotations

import hashlib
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


class PayUAdapter(PaymentProvider):
    provider_name = "payu"

    @staticmethod
    def _creds(credentials: dict[str, Any]) -> tuple[str, str]:
        key = str(credentials.get("api_key") or "").strip()
        salt = str(credentials.get("api_secret") or "").strip()
        if not key or not salt:
            raise PaymentGatewayError("PayU requires merchant key (api_key) and salt (api_secret)")
        return key, salt

    def create_order(
        self,
        req: PaymentOrderRequest,
        *,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentOrderResult:
        api_base = GATEWAY_ENDPOINTS["payu"][req.mode]
        key, salt = self._creds(credentials)
        web_base = get_settings().public_web_url.rstrip("/")
        txnid = req.idempotency_key or f"payu_{req.short_code}"
        amount_str = f"{req.amount_minor / 100.0:.2f}"
        productinfo = req.description or f"Payment {req.short_code}"
        firstname = req.payer_name or "Customer"
        email = req.payer_email or "customer@example.com"
        hash_seq = f"{key}|{txnid}|{amount_str}|{productinfo}|{firstname}|{email}|||||||||||{salt}"
        payu_hash = hashlib.sha512(hash_seq.encode("utf-8")).hexdigest()
        form = {
            "key": key,
            "txnid": txnid,
            "amount": amount_str,
            "productinfo": productinfo,
            "firstname": firstname,
            "email": email,
            "phone": req.payer_phone or "9999999999",
            "surl": req.success_url or f"{web_base}/pay/{req.short_code}?status=paid",
            "furl": req.cancel_url or f"{web_base}/pay/{req.short_code}?status=failed",
            "hash": payu_hash,
        }
        try:
            with http_client(transport) as client:
                resp = client.post(f"{api_base}/_payment", data=form, follow_redirects=False)
        except Exception as exc:
            raise PaymentGatewayError(f"PayU request failed: {exc}") from exc

        if resp.status_code not in {200, 201, 302, 303}:
            raise PaymentGatewayError(f"PayU error ({resp.status_code}): {resp.text[:300]}")
        checkout_url = str(resp.headers.get("location") or "")
        raw: dict[str, Any] = {}
        try:
            raw = resp.json()
            checkout_url = checkout_url or str(raw.get("redirect_url") or "")
        except Exception:
            pass
        return PaymentOrderResult(
            provider="payu",
            mode=req.mode,
            api_base=api_base,
            provider_order_id=txnid,
            checkout_url=checkout_url,
            is_mock=False,
            idempotency_key=txnid,
            raw_response=raw,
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
            verified=tx.status.lower() in {"success", "captured"},
            provider="payu",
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
        api_base = GATEWAY_ENDPOINTS["payu"][mode]
        key, salt = self._creds(credentials)
        command = "verify_payment"
        h = hashlib.sha512(f"{key}|{command}|{provider_order_id}|{salt}".encode()).hexdigest()
        with http_client(transport) as client:
            resp = client.post(
                f"{api_base}/merchant/postservice.php?form=2",
                data={"key": key, "command": command, "var1": provider_order_id, "hash": h},
            )
        if resp.status_code != 200:
            raise PaymentGatewayError(f"PayU verify_payment failed ({resp.status_code})")
        data = resp.json()
        tx_info = ((data.get("transaction_details") or {}).get(provider_order_id)) or {}
        return PaymentTransactionDetails(
            provider="payu",
            provider_order_id=provider_order_id,
            status=str(tx_info.get("status") or "unknown"),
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
        api_base = GATEWAY_ENDPOINTS["payu"][mode]
        key, salt = self._creds(credentials)
        command = "cancel_refund_transaction"
        token = idempotency_key or f"rfnd_{uuid4().hex[:8]}"
        amt = f"{(amount_minor or 0) / 100.0:.2f}"
        h = hashlib.sha512(f"{key}|{command}|{provider_payment_id}|{salt}".encode()).hexdigest()
        with http_client(transport) as client:
            resp = client.post(
                f"{api_base}/merchant/postservice.php?form=2",
                data={"key": key, "command": command, "var1": provider_payment_id, "var2": token, "var3": amt, "hash": h},
            )
        if resp.status_code != 200:
            raise PaymentGatewayError(f"PayU refund failed ({resp.status_code})")
        data = resp.json()
        return PaymentRefundResult(
            provider="payu",
            refund_id=str(data.get("request_id") or token),
            provider_payment_id=provider_payment_id,
            status="queued" if data.get("status") == 1 else "failed",
            amount_minor=amount_minor,
            raw_response=data,
        )

    def parse_webhook_event(self, payload: dict[str, Any]) -> WebhookEventData:
        event_type = str(payload.get("event") or payload.get("type") or "").strip().lower()
        provider_order_id = str(payload.get("provider_order_id") or payload.get("txnid") or "").strip()
        provider_payment_id = str(payload.get("provider_payment_id") or payload.get("mihpayid") or "").strip()
        payment_status = str(payload.get("status") or "").strip().lower()
        amount_minor = parse_amount_minor(
            minor_val=payload.get("amount_minor"),
            major_val=payload.get("amount"),
        )
        raw_cur = payload.get("currency")
        currency = str(raw_cur).strip().upper() if raw_cur else None
        is_success = event_type in {
            "payment.success",
            "payu.success",
            "sale.success",
        } and payment_status in {"success", "captured", "paid"}
        return WebhookEventData(
            provider=self.provider_name,
            event_type=event_type,
            payment_status=payment_status,
            is_success=is_success,
            provider_order_id=provider_order_id,
            provider_payment_id=provider_payment_id,
            amount_minor=amount_minor,
            currency=currency,
            failure_reason=str(payload.get("error_Message") or payload.get("failure_reason") or ""),
        )
