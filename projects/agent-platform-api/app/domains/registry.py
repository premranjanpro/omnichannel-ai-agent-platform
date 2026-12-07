"""Lightweight Domain Adapters: typed validation and labels without per-industry SQL tables."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class DomainAdapterSpec:
    key: str
    display_name: str
    default_item_type: str
    required_fields: tuple[str, ...]
    optional_fields: tuple[str, ...] = ()
    field_prompts: dict[str, str] = field(default_factory=dict)
    quote_labels: dict[str, str] = field(default_factory=dict)
    invoice_labels: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "display_name": self.display_name,
            "default_item_type": self.default_item_type,
            "required_fields": list(self.required_fields),
            "optional_fields": list(self.optional_fields),
            "field_prompts": dict(self.field_prompts),
            "quote_labels": dict(self.quote_labels),
            "invoice_labels": dict(self.invoice_labels),
        }


DOMAIN_ADAPTERS: dict[str, DomainAdapterSpec] = {
    "general": DomainAdapterSpec(
        key="general",
        display_name="General Business & Services",
        default_item_type="service",
        required_fields=("customer_name", "contact"),
        optional_fields=("city", "notes", "preferred_date"),
        field_prompts={
            "customer_name": "What is your full name?",
            "contact": "Please share your mobile number or email address.",
        },
        quote_labels={"title": "Quotation", "buyer": "Prepared For"},
        invoice_labels={"title": "Tax Invoice", "buyer": "Billed To"},
    ),
    "commerce": DomainAdapterSpec(
        key="commerce",
        display_name="Product / D2C / B2B E-Commerce",
        default_item_type="product",
        required_fields=("sku_code", "qty", "shipping_address", "contact"),
        optional_fields=("variant", "size", "color", "city", "buyer_gstin"),
        field_prompts={
            "sku_code": "Which product or model would you like to order?",
            "qty": "How many units/pairs do you need?",
            "shipping_address": "Please share your full delivery address with pincode.",
            "contact": "Please share your mobile number or email for order & invoice updates.",
        },
        quote_labels={"title": "Proforma / Product Quotation", "buyer": "Ship / Bill To"},
        invoice_labels={"title": "Tax Invoice", "buyer": "Billed & Shipped To"},
    ),
    "app_sell": DomainAdapterSpec(
        key="app_sell",
        display_name="Mobile App & SaaS Promotion / Licensing",
        default_item_type="app",
        required_fields=("platform", "plan_tier", "contact"),
        optional_fields=("company_name", "team_size", "device_os"),
        field_prompts={
            "platform": "Are you using Android, iOS, or Web?",
            "plan_tier": "Which app plan or license tier would you like?",
            "contact": "Please share your email or mobile number so we can send the install/activation link.",
        },
        quote_labels={"title": "App & Subscription Proposal", "buyer": "Subscriber"},
        invoice_labels={"title": "Subscription Tax Invoice", "buyer": "License Holder"},
    ),
    "cab": DomainAdapterSpec(
        key="cab",
        display_name="Cab, Fleet & Travel Mobility",
        default_item_type="rate_card",
        required_fields=("pickup", "drop", "trip_date", "vehicle_type"),
        optional_fields=("trip_type", "days", "passengers", "city"),
        field_prompts={
            "pickup": "What is your pickup city/address?",
            "drop": "What is your drop destination?",
            "trip_date": "On which date and time do you need the cab?",
            "vehicle_type": "Which vehicle type do you prefer (Sedan, SUV, Innova, Tempo)?",
        },
        quote_labels={"title": "Trip Fare Quotation", "buyer": "Passenger"},
        invoice_labels={"title": "Trip Tax Invoice & Receipt", "buyer": "Passenger / Corporate"},
    ),
    "clinic": DomainAdapterSpec(
        key="clinic",
        display_name="Hospital, Clinic & Diagnostics",
        default_item_type="package",
        required_fields=("patient_name", "department_or_service", "preferred_slot", "contact"),
        optional_fields=("doctor_name", "tpa_insurance", "uhid"),
        field_prompts={
            "patient_name": "What is the patient's full name?",
            "department_or_service": "Which doctor, department, or health package do you need?",
            "preferred_slot": "What date and time slot do you prefer?",
            "contact": "Please share your mobile number for appointment confirmation.",
        },
        quote_labels={"title": "Treatment / Package Estimate", "buyer": "Patient"},
        invoice_labels={"title": "Medical Receipt / Bill", "buyer": "Patient"},
    ),
    "b2b_service": DomainAdapterSpec(
        key="b2b_service",
        display_name="Agency, Home Services & AMC",
        default_item_type="service",
        required_fields=("service_scope", "city", "contact"),
        optional_fields=("site_address", "timeline", "buyer_gstin"),
        field_prompts={
            "service_scope": "Please describe the service or project scope you need.",
            "city": "Which city / service location is this for?",
            "contact": "Please share your phone or email to receive the proposal.",
        },
        quote_labels={"title": "Service Quotation & Milestones", "buyer": "Client"},
        invoice_labels={"title": "Service Tax Invoice", "buyer": "Client"},
    ),
    "finance": DomainAdapterSpec(
        key="finance",
        display_name="Loans, Health & Term Insurance",
        default_item_type="package",
        required_fields=("product_category", "amount_inr", "tenure_months", "contact"),
        optional_fields=("age", "monthly_income", "city", "riders"),
        field_prompts={
            "product_category": "Are you looking for a Home/Personal/Business Loan or Health/Term Insurance?",
            "amount_inr": "What loan amount or sum insured are you looking for?",
            "tenure_months": "What tenure (in months or years) do you prefer?",
            "contact": "Please share your mobile number or email for the illustration PDF.",
        },
        quote_labels={"title": "Financial / Coverage Illustration", "buyer": "Applicant"},
        invoice_labels={"title": "Fee / Premium Receipt", "buyer": "Policyholder / Applicant"},
    ),
    "real_estate": DomainAdapterSpec(
        key="real_estate",
        display_name="Real Estate & Property Sales",
        default_item_type="package",
        required_fields=("property_type", "city", "budget_inr", "contact"),
        optional_fields=("bhk", "visit_date", "purpose"),
        field_prompts={
            "property_type": "Are you looking to buy or rent (Residential / Commercial)?",
            "city": "Which city or locality do you prefer?",
            "budget_inr": "What is your approximate budget?",
            "contact": "Please share your mobile number to schedule a site visit.",
        },
        quote_labels={"title": "Property Cost Sheet", "buyer": "Prospective Buyer"},
        invoice_labels={"title": "Booking Token Receipt", "buyer": "Allottee / Buyer"},
    ),
}


def get_domain_adapter(key: str | None) -> DomainAdapterSpec:
    clean = (key or "general").strip().lower()
    alias = {
        "ecommerce": "commerce",
        "shop": "commerce",
        "hospital": "clinic",
        "salon": "clinic",
        "travel": "cab",
        "realestate": "real_estate",
        "saas": "app_sell",
    }.get(clean, clean)
    return DOMAIN_ADAPTERS.get(alias, DOMAIN_ADAPTERS["general"])


def validate_domain_payload(adapter_key: str | None, payload: dict[str, Any] | None) -> dict[str, Any]:
    """Deterministically check required domain fields and return exact clarification prompts."""
    spec = get_domain_adapter(adapter_key)
    data = dict(payload or {})
    missing: list[str] = []
    prompts: list[str] = []
    for f in spec.required_fields:
        val = data.get(f)
        if val is None or (isinstance(val, str) and not val.strip()):
            missing.append(f)
            prompts.append(spec.field_prompts.get(f, f"Please provide {f.replace('_', ' ')}."))
    return {
        "adapter": spec.key,
        "valid": len(missing) == 0,
        "missing_fields": missing,
        "clarification_questions": prompts,
        "normalized_payload": data,
    }
