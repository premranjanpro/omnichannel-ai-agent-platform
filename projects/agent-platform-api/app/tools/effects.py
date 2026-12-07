from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ToolStatus(str, Enum):
    """Canonical lifecycle status for ApiTool (no legacy 'active' alias)."""

    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    DISABLED = "disabled"


class EffectClass(str, Enum):
    """Multi-signal operational effect classification for tools and actions."""

    READ = "read"
    WRITE = "write"
    EXTERNAL_SIDE_EFFECT = "external_side_effect"
    FINANCIAL = "financial"
    MESSAGING = "messaging"
    DESTRUCTIVE = "destructive"
    UNKNOWN = "unknown"


EFFECT_SEVERITY: dict[EffectClass, int] = {
    EffectClass.READ: 0,
    EffectClass.WRITE: 1,
    EffectClass.UNKNOWN: 1,
    EffectClass.EXTERNAL_SIDE_EFFECT: 2,
    EffectClass.MESSAGING: 2,
    EffectClass.FINANCIAL: 3,
    EffectClass.DESTRUCTIVE: 3,
}

_FINANCIAL_VERBS = (
    "pay",
    "payment",
    "charge",
    "refund",
    "invoice",
    "payout",
    "transfer",
    "billing",
    "checkout",
    "upi",
    "wallet",
    "debit",
    "credit",
)
_DESTRUCTIVE_VERBS = (
    "delete",
    "remove",
    "cancel",
    "terminate",
    "purge",
    "wipe",
    "destroy",
    "revoke",
    "drop",
    "void",
)
_MESSAGING_VERBS = (
    "send",
    "notify",
    "sms",
    "email",
    "whatsapp",
    "broadcast",
    "dispatch",
    "webhook",
    "alert",
    "publish",
)
_SIDE_EFFECT_VERBS = (
    "trigger",
    "confirm",
    "approve",
    "execute",
    "submit",
    "book",
    "reserve",
    "order",
    "create",
    "update",
    "modify",
    "assign",
    "schedule",
    "enroll",
    "register",
)


@dataclass(frozen=True)
class ToolEffectAssessment:
    effect_class: EffectClass
    risk_level: str
    requires_confirmation: bool
    signals: list[str] = field(default_factory=list)


def raise_effect_class(base: EffectClass, suggested: EffectClass) -> EffectClass:
    """Allow an LLM or policy hint to raise risk severity, never lower it."""
    if EFFECT_SEVERITY.get(suggested, 1) > EFFECT_SEVERITY.get(base, 1):
        return suggested
    return base


def _has_body_params(parameters_schema: dict[str, Any] | None) -> bool:
    if not isinstance(parameters_schema, dict):
        return False
    props = parameters_schema.get("properties")
    if not isinstance(props, dict) or not props:
        return False
    for spec in props.values():
        if isinstance(spec, dict):
            loc = str(spec.get("in") or "").lower()
            if loc in {"body", "multipart"}:
                return True
    return False


def classify_tool_effect(
    *,
    http_method: str,
    name: str,
    path: str = "",
    description: str = "",
    parameters_schema: dict[str, Any] | None = None,
    mcp_annotations: dict[str, Any] | None = None,
) -> ToolEffectAssessment:
    """Classify a tool's real operational effect using multiple signals, never HTTP method alone."""
    method = (http_method or "").strip().upper()
    haystack = f"{name} {path} {description}".lower()
    signals: list[str] = []

    effect = EffectClass.UNKNOWN

    if any(k in haystack for k in _FINANCIAL_VERBS):
        signals.append("financial_keyword")
        effect = raise_effect_class(effect, EffectClass.FINANCIAL)

    if method == "DELETE" or any(k in haystack for k in _DESTRUCTIVE_VERBS):
        signals.append("destructive_signal")
        effect = raise_effect_class(effect, EffectClass.DESTRUCTIVE)

    if any(k in haystack for k in _MESSAGING_VERBS):
        signals.append("messaging_keyword")
        effect = raise_effect_class(effect, EffectClass.MESSAGING)

    has_side_effect_verb = any(k in haystack for k in _SIDE_EFFECT_VERBS)
    has_body = _has_body_params(parameters_schema)

    if mcp_annotations and isinstance(mcp_annotations, dict):
        if mcp_annotations.get("destructiveHint") is True:
            signals.append("mcp_destructive_hint")
            effect = raise_effect_class(effect, EffectClass.DESTRUCTIVE)
        elif mcp_annotations.get("readOnlyHint") is False:
            signals.append("mcp_mutating_hint")
            effect = raise_effect_class(effect, EffectClass.WRITE)

    if effect == EffectClass.UNKNOWN:
        if method in {"POST", "PUT", "PATCH"}:
            signals.append(f"http_{method.lower()}")
            effect = EffectClass.WRITE
        elif method in {"GET", "HEAD", "OPTIONS"}:
            if has_side_effect_verb or has_body:
                signals.append("get_with_side_effect_signal")
                effect = EffectClass.EXTERNAL_SIDE_EFFECT
            else:
                effect = EffectClass.READ
        else:
            signals.append("unknown_method")
            effect = EffectClass.UNKNOWN
    elif method in {"GET", "HEAD", "OPTIONS"} and has_side_effect_verb:
        signals.append("get_with_side_effect_signal")

    if effect in {EffectClass.FINANCIAL, EffectClass.DESTRUCTIVE}:
        return ToolEffectAssessment(
            effect_class=effect,
            risk_level="sensitive",
            requires_confirmation=True,
            signals=signals,
        )
    if effect in {EffectClass.EXTERNAL_SIDE_EFFECT, EffectClass.MESSAGING, EffectClass.WRITE, EffectClass.UNKNOWN}:
        return ToolEffectAssessment(
            effect_class=effect,
            risk_level="write_confirm",
            requires_confirmation=True,
            signals=signals,
        )
    return ToolEffectAssessment(
        effect_class=EffectClass.READ,
        risk_level="read",
        requires_confirmation=False,
        signals=signals,
    )
