"""CCAvenue PaymentProvider Adapter (AES-128-CBC encrypted transaction, status, and refund API)."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from urllib.parse import urlencode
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
from cryptography.hazmat.primitives import padding as sym_padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

_CCAVENUE_IV = bytes(range(16))


def encrypt_ccavenue(plain_text: str, working_key: str) -> str:
    """Encrypt a CCAvenue request string using AES-128-CBC (MD5(working_key) + standard IV)."""
    key = hashlib.md5(working_key.encode("utf-8")).digest()
    padder = sym_padding.PKCS7(128).padder()
    padded = padder.update(plain_text.encode("utf-8")) + padder.finalize()
    cipher = Cipher(algorithms.AES(key), modes.CBC(_CCAVENUE_IV))
    encryptor = cipher.encryptor()
    encrypted = encryptor.update(padded) + encryptor.finalize()
    return encrypted.hex()


def decrypt_ccavenue(cipher_hex: str, working_key: str) -> str:
    """Decrypt a hex-encoded CCAvenue response string."""
    key = hashlib.md5(working_key.encode("utf-8")).digest()
    cipher = Cipher(algorithms.AES(key), modes.CBC(_CCAVENUE_IV))
    decryptor = cipher.decryptor()
    padded = decryptor.update(bytes.fromhex(cipher_hex.strip())) + decryptor.finalize()
    unpadder = sym_padding.PKCS7(128).unpadder()
    raw = unpadder.update(padded) + unpadder.finalize()
    return raw.decode("utf-8")


class CCAvenueAdapter(PaymentProvider):
    provider_name = "ccavenue"

    @staticmethod
    def _creds(credentials: dict[str, Any]) -> tuple[str, str, str]:
        merchant_id = str(credentials.get("merchant_id") or credentials.get("api_key") or "").strip()
        working_key = str(credentials.get("working_key") or credentials.get("api_secret") or "").strip()
        access_code = str(credentials.get("access_code") or credentials.get("merchant_access_code") or "").strip()
        if not merchant_id or not working_key or not access_code:
            raise PaymentGatewayError("CCAvenue requires merchant_id (or api_key), working_key (or api_secret), and access_code")
        return merchant_id, working_key, access_code

    def create_order(
        self,
        req: PaymentOrderRequest,
        *,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentOrderResult:
        api_base = GATEWAY_ENDPOINTS["ccavenue"][req.mode]
        merchant_id, working_key, access_code = self._creds(credentials)
        web_base = get_settings().public_web_url.rstrip("/")
        order_id = req.idempotency_key or f"cca_{req.short_code}"
        merchant_data = urlencode(
            {
                "merchant_id": merchant_id,
                "order_id": order_id,
                "currency": req.currency.upper(),
                "amount": f"{req.amount_minor / 100.0:.2f}",
                "redirect_url": req.success_url or f"{web_base}/pay/{req.short_code}?status=paid",
                "cancel_url": req.cancel_url or f"{web_base}/pay/{req.short_code}?status=cancelled",
                "billing_name": req.payer_name or "Customer",
                "billing_email": req.payer_email or "customer@example.com",
                "billing_tel": req.payer_phone or "9999999999",
            }
        )
        enc_request = encrypt_ccavenue(merchant_data, working_key)
        try:
            with http_client(transport) as client:
                resp = client.post(
                    f"{api_base}/transaction/transaction.do?command=initiateTransaction",
                    headers={"X-Idempotency-Key": order_id},
                    data={"encRequest": enc_request, "access_code": access_code},
                    follow_redirects=False,
                )
        except Exception as exc:
            raise PaymentGatewayError(f"CCAvenue request failed: {exc}") from exc

        if resp.status_code not in {200, 201, 302, 303}:
            raise PaymentGatewayError(f"CCAvenue error ({resp.status_code}): {resp.text[:300]}")
        checkout_url = str(resp.headers.get("location") or "")
        raw: dict[str, Any] = {}
        try:
            raw = resp.json()
            checkout_url = checkout_url or str(raw.get("checkout_url") or raw.get("payment_url") or "")
        except Exception:
            pass
        if not checkout_url:
            checkout_url = (
                f"{api_base}/transaction/transaction.do?command=initiateTransaction"
                f"&encRequest={enc_request}&access_code={access_code}"
            )
        return PaymentOrderResult(
            provider="ccavenue",
            mode=req.mode,
            api_base=api_base,
            provider_order_id=order_id,
            checkout_url=checkout_url,
            is_mock=False,
            idempotency_key=order_id,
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
            verified=tx.status.lower() in {"shipped", "successful", "success", "paid"},
            provider="ccavenue",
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
        api_base = GATEWAY_ENDPOINTS["ccavenue"][mode]
        _, working_key, access_code = self._creds(credentials)
        enc_req = encrypt_ccavenue(json.dumps({"order_no": provider_order_id}), working_key)
        with http_client(transport) as client:
            resp = client.post(
                f"{api_base}/apis/servlet/DoWebTrans",
                data={
                    "enc_request": enc_req,
                    "access_code": access_code,
                    "request_type": "JSON",
                    "response_type": "JSON",
                    "command": "orderStatusTracker",
                },
            )
        if resp.status_code != 200:
            raise PaymentGatewayError(f"CCAvenue orderStatusTracker failed ({resp.status_code})")
        data = resp.json()
        return PaymentTransactionDetails(
            provider="ccavenue",
            provider_order_id=provider_order_id,
            status=str(data.get("order_status") or data.get("status") or "unknown"),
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
        api_base = GATEWAY_ENDPOINTS["ccavenue"][mode]
        _, working_key, access_code = self._creds(credentials)
        refund_ref = idempotency_key or f"cca_rfnd_{uuid4().hex[:10]}"
        payload = {
            "reference_no": provider_payment_id,
            "refund_amount": f"{(amount_minor or 0) / 100.0:.2f}",
            "refund_ref_no": refund_ref,
        }
        enc_req = encrypt_ccavenue(json.dumps(payload), working_key)
        with http_client(transport) as client:
            resp = client.post(
                f"{api_base}/apis/servlet/DoWebTrans",
                data={
                    "enc_request": enc_req,
                    "access_code": access_code,
                    "request_type": "JSON",
                    "response_type": "JSON",
                    "command": "refundOrder",
                },
            )
        if resp.status_code != 200:
            raise PaymentGatewayError(f"CCAvenue refund failed ({resp.status_code})")
        data = resp.json()
        return PaymentRefundResult(
            provider="ccavenue",
            refund_id=str(data.get("refund_ref_no") or refund_ref),
            provider_payment_id=provider_payment_id,
            status=str(data.get("refund_status") or "queued"),
            amount_minor=amount_minor,
            raw_response=data,
        )

    def parse_webhook_event(self, payload: dict[str, Any]) -> WebhookEventData:
        event_type = str(payload.get("event") or payload.get("type") or "").strip().lower()
        provider_order_id = str(payload.get("provider_order_id") or payload.get("order_id") or "").strip()
        provider_payment_id = str(
            payload.get("provider_payment_id") or payload.get("tracking_id") or ""
        ).strip()
        payment_status = str(payload.get("order_status") or payload.get("status") or "").strip().lower()
        amount_minor = parse_amount_minor(
            minor_val=payload.get("amount_minor"),
            major_val=payload.get("amount"),
        )
        raw_cur = payload.get("currency")
        currency = str(raw_cur).strip().upper() if raw_cur else None
        is_success = event_type in {
            "order.paid",
            "payment.success",
            "ccavenue.success",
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
            failure_reason=str(payload.get("failure_message") or payload.get("failure_reason") or ""),
        )
