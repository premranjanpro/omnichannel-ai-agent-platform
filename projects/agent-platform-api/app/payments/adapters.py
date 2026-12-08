"""Concrete PaymentProvider Adapters (Razorpay, Stripe, Cashfree, PhonePe, PayU, PayPal, Mock)."""

from __future__ import annotations

import base64
import hashlib
import hmac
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
    get_payment_provider,
    register_payment_provider,
)

SUPPORTED_PROVIDERS = ("razorpay", "stripe", "cashfree", "phonepe", "payu", "paypal")

GATEWAY_ENDPOINTS: dict[str, dict[str, str]] = {
    "razorpay": {"test": "https://api.razorpay.com/v1", "live": "https://api.razorpay.com/v1"},
    "stripe": {"test": "https://api.stripe.com/v1", "live": "https://api.stripe.com/v1"},
    "cashfree": {"test": "https://sandbox.cashfree.com/pg", "live": "https://api.cashfree.com/pg"},
    "phonepe": {"test": "https://api-preprod.phonepe.com/apis/pg-sandbox", "live": "https://api.phonepe.com/apis/hermes"},
    "payu": {"test": "https://test.payu.in", "live": "https://secure.payu.in"},
    "paypal": {"test": "https://api-m.sandbox.paypal.com", "live": "https://api-m.paypal.com"},
    "mock": {"test": "mock://local", "live": "mock://local"},
}


def _is_mock_credentials(credentials: dict[str, Any]) -> bool:
    api_key = str(credentials.get("api_key") or credentials.get("client_id") or "").strip()
    if not api_key:
        return True
    return api_key.lower().startswith(("mock", "test_dummy", "demo_"))


def _hmac_sha256_verify(raw_body: bytes, signature_header: str, webhook_secret: str) -> bool:
    if not webhook_secret or not signature_header:
        return False
    expected = hmac.new(webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    sig = signature_header.strip()
    if sig.startswith("sha256="):
        sig = sig[7:]
    return hmac.compare_digest(expected, sig)


def _http_client(transport: httpx.BaseTransport | None) -> httpx.Client:
    return httpx.Client(timeout=12.0, transport=transport)


# ---------------------------------------------------------------------------
# Explicit Mock Adapter (never masquerades as a real gateway order)
# ---------------------------------------------------------------------------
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
        return _hmac_sha256_verify(raw_body, signature_header, webhook_secret)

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


# ---------------------------------------------------------------------------
# Razorpay Adapter
# ---------------------------------------------------------------------------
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
            with _http_client(transport) as client:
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
            return PaymentVerificationResult(
                verified=hmac.compare_digest(expected, signature.strip()),
                provider="razorpay",
                provider_payment_id=provider_payment_id,
                status="paid" if hmac.compare_digest(expected, signature.strip()) else "failed",
            )
        api_base = GATEWAY_ENDPOINTS["razorpay"][mode]
        with _http_client(transport) as client:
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
        return _hmac_sha256_verify(raw_body, signature_header, webhook_secret)

    def fetch_transaction(
        self,
        provider_order_id: str,
        *,
        mode: str,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentTransactionDetails:
        api_base = GATEWAY_ENDPOINTS["razorpay"][mode]
        with _http_client(transport) as client:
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
        with _http_client(transport) as client:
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


# ---------------------------------------------------------------------------
# Stripe Adapter
# ---------------------------------------------------------------------------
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
            with _http_client(transport) as client:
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
        tx = self.fetch_transaction(order_id or provider_payment_id, mode=mode, credentials=credentials, transport=transport)
        return PaymentVerificationResult(
            verified=tx.status in {"paid", "complete", "succeeded"},
            provider="stripe",
            provider_payment_id=provider_payment_id,
            status=tx.status,
            amount_minor=tx.amount_minor,
            currency=tx.currency,
        )

    def verify_webhook(self, *, raw_body: bytes, signature_header: str, webhook_secret: str) -> bool:
        if not webhook_secret or not signature_header:
            return False
        sig = signature_header.strip()
        if "v1=" in sig:
            for part in sig.split(","):
                if part.strip().startswith("v1="):
                    sig = part.strip()[3:]
                    break
        expected = hmac.new(webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, sig)

    def fetch_transaction(
        self,
        provider_order_id: str,
        *,
        mode: str,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentTransactionDetails:
        api_base = GATEWAY_ENDPOINTS["stripe"][mode]
        with _http_client(transport) as client:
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
        with _http_client(transport) as client:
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


# ---------------------------------------------------------------------------
# Cashfree Adapter
# ---------------------------------------------------------------------------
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
            with _http_client(transport) as client:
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
        tx = self.fetch_transaction(order_id or provider_payment_id, mode=mode, credentials=credentials, transport=transport)
        return PaymentVerificationResult(
            verified=tx.status.upper() == "PAID",
            provider="cashfree",
            provider_payment_id=provider_payment_id,
            status=tx.status,
            amount_minor=tx.amount_minor,
            currency=tx.currency,
        )

    def verify_webhook(self, *, raw_body: bytes, signature_header: str, webhook_secret: str) -> bool:
        return _hmac_sha256_verify(raw_body, signature_header, webhook_secret)

    def fetch_transaction(
        self,
        provider_order_id: str,
        *,
        mode: str,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentTransactionDetails:
        api_base = GATEWAY_ENDPOINTS["cashfree"][mode]
        with _http_client(transport) as client:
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
        with _http_client(transport) as client:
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


# ---------------------------------------------------------------------------
# PhonePe Adapter
# ---------------------------------------------------------------------------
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
            with _http_client(transport) as client:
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
        tx = self.fetch_transaction(order_id or provider_payment_id, mode=mode, credentials=credentials, transport=transport)
        return PaymentVerificationResult(
            verified=tx.status in {"PAYMENT_SUCCESS", "COMPLETED", "SUCCESS"},
            provider="phonepe",
            provider_payment_id=provider_payment_id,
            status=tx.status,
            amount_minor=tx.amount_minor,
            currency="INR",
        )

    def verify_webhook(self, *, raw_body: bytes, signature_header: str, webhook_secret: str) -> bool:
        return _hmac_sha256_verify(raw_body, signature_header, webhook_secret)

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
        with _http_client(transport) as client:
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
        with _http_client(transport) as client:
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


# ---------------------------------------------------------------------------
# PayU Adapter
# ---------------------------------------------------------------------------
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
            with _http_client(transport) as client:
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
        tx = self.fetch_transaction(order_id or provider_payment_id, mode=mode, credentials=credentials, transport=transport)
        return PaymentVerificationResult(
            verified=tx.status.lower() in {"success", "captured"},
            provider="payu",
            provider_payment_id=provider_payment_id,
            status=tx.status,
            amount_minor=tx.amount_minor,
            currency="INR",
        )

    def verify_webhook(self, *, raw_body: bytes, signature_header: str, webhook_secret: str) -> bool:
        return _hmac_sha256_verify(raw_body, signature_header, webhook_secret)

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
        with _http_client(transport) as client:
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
        with _http_client(transport) as client:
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


# ---------------------------------------------------------------------------
# PayPal Adapter
# ---------------------------------------------------------------------------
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
            with _http_client(transport) as client:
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
        tx = self.fetch_transaction(order_id or provider_payment_id, mode=mode, credentials=credentials, transport=transport)
        return PaymentVerificationResult(
            verified=tx.status.upper() in {"COMPLETED", "APPROVED"},
            provider="paypal",
            provider_payment_id=provider_payment_id,
            status=tx.status,
            amount_minor=tx.amount_minor,
            currency=tx.currency,
        )

    def verify_webhook(self, *, raw_body: bytes, signature_header: str, webhook_secret: str) -> bool:
        return _hmac_sha256_verify(raw_body, signature_header, webhook_secret)

    def fetch_transaction(
        self,
        provider_order_id: str,
        *,
        mode: str,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> PaymentTransactionDetails:
        api_base = GATEWAY_ENDPOINTS["paypal"][mode]
        with _http_client(transport) as client:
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
        with _http_client(transport) as client:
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


def _register_default_payment_adapters() -> None:
    for adapter in (
        MockPaymentAdapter(),
        RazorpayAdapter(),
        StripeAdapter(),
        CashfreeAdapter(),
        PhonePeAdapter(),
        PayUAdapter(),
        PayPalAdapter(),
    ):
        if get_payment_provider(adapter.provider_name) is None:
            register_payment_provider(adapter)


_register_default_payment_adapters()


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
    """Create a gateway order/payment link via the registered PaymentProvider adapter.

    Raises PaymentGatewayError when real credentials fail; only uses MockPaymentAdapter
    when provider=='mock' or credentials are explicitly mock/empty.
    """
    _register_default_payment_adapters()
    api_key = str(credentials.get("api_key") or credentials.get("client_id") or "").strip()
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

    if provider == "mock" or _is_mock_credentials(credentials):
        mock_adapter = get_payment_provider("mock") or MockPaymentAdapter()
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
    """Verify webhook signature using the registered PaymentProvider adapter."""
    _register_default_payment_adapters()
    adapter = get_payment_provider(provider)
    if adapter is not None:
        return adapter.verify_webhook(
            raw_body=raw_body,
            signature_header=signature_header,
            webhook_secret=webhook_secret,
        )
    return _hmac_sha256_verify(raw_body, signature_header, webhook_secret)
