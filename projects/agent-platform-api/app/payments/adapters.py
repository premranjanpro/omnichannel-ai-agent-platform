"""Backward-compatible facade re-exporting modular PaymentProvider adapters & registry."""

from app.payments.gateways.cashfree.adapter import CashfreeAdapter
from app.payments.gateways.ccavenue.adapter import CCAvenueAdapter
from app.payments.gateways.mock.adapter import MockPaymentAdapter
from app.payments.gateways.paypal.adapter import PayPalAdapter
from app.payments.gateways.payu.adapter import PayUAdapter
from app.payments.gateways.phonepe.adapter import PhonePeAdapter
from app.payments.gateways.razorpay.adapter import RazorpayAdapter
from app.payments.gateways.stripe.adapter import StripeAdapter
from app.payments.registry import (
    GATEWAY_ENDPOINTS,
    SUPPORTED_PROVIDERS,
    create_gateway_order,
    discover_and_register_payment_gateways,
    verify_gateway_signature,
)

__all__ = [
    "CCAvenueAdapter",
    "CashfreeAdapter",
    "GATEWAY_ENDPOINTS",
    "MockPaymentAdapter",
    "PayPalAdapter",
    "PayUAdapter",
    "PhonePeAdapter",
    "RazorpayAdapter",
    "SUPPORTED_PROVIDERS",
    "StripeAdapter",
    "create_gateway_order",
    "discover_and_register_payment_gateways",
    "verify_gateway_signature",
]
