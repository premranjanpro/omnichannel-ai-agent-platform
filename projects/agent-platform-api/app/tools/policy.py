from app.database.models import ApiTool


def requires_tool_confirmation(tool: ApiTool) -> bool:
    """Single authoritative policy engine for Swagger/OpenAPI tool confirmation.

    All write/mutating (POST/PUT/PATCH/DELETE), write_confirm, sensitive, and restricted
    operations require confirmation by default unless a tenant admin explicitly sets
    risk_level='write' (or 'read') with requires_confirmation=False.
    """
    if bool(tool.requires_confirmation):
        return True
    if tool.risk_level in {"write_confirm", "sensitive", "restricted"}:
        return True
    if tool.http_method.upper() in {"POST", "PUT", "PATCH", "DELETE"} and tool.risk_level not in {"read", "write"}:
        return True
    return False


from dataclasses import dataclass

_PAYMENT_KEYWORDS = ("pay", "charge", "refund", "invoice", "payout", "transfer", "billing")
_DELETE_KEYWORDS = ("delete", "remove", "cancel", "terminate", "purge")


@dataclass(frozen=True)
class OperationPolicyDecision:
    allowed: bool
    requires_confirmation: bool
    category: str
    reason: str = ""


def evaluate_tool_policy(
    *,
    http_method: str,
    tool_name: str,
    risk_level: str,
    requires_confirmation: bool,
    user_role: str | None = None,
    approved: bool = False,
) -> OperationPolicyDecision:
    """Authoritative pre-execution policy engine for OpenAPI, MCP, and internal tools."""
    method = (http_method or "GET").upper()
    risk = (risk_level or "read").lower()
    low_name = (tool_name or "").lower()
    role = (user_role or "operator").lower()

    if risk == "restricted":
        return OperationPolicyDecision(
            allowed=False,
            requires_confirmation=True,
            category="restricted",
            reason="Tool is restricted by tenant policy",
        )

    if role == "viewer" and method not in {"GET", "HEAD", "OPTIONS"}:
        return OperationPolicyDecision(
            allowed=False,
            requires_confirmation=True,
            category="rbac_denied",
            reason="Viewer role cannot execute mutating operations",
        )

    is_payment = any(k in low_name for k in _PAYMENT_KEYWORDS)
    is_delete = method == "DELETE" or any(k in low_name for k in _DELETE_KEYWORDS)
    is_write = method in {"POST", "PUT", "PATCH", "DELETE"}

    category = "payment" if is_payment else "delete" if is_delete else "write" if is_write else "read"
    needs_confirm = bool(requires_confirmation or risk in {"write_confirm", "sensitive"} or is_payment or is_delete)

    if needs_confirm and not approved:
        return OperationPolicyDecision(
            allowed=False,
            requires_confirmation=True,
            category=category,
            reason=f"Explicit approval required for {category} operation '{tool_name}'",
        )

    return OperationPolicyDecision(
        allowed=True,
        requires_confirmation=needs_confirm,
        category=category,
    )


import hashlib
import json
from datetime import UTC, datetime


def compute_approval_payload_hash(tool_name: str, arguments: dict) -> str:
    """Deterministic SHA-256 hash of tool_name + arguments bound to a human approval."""
    payload = json.dumps({"tool_name": tool_name, "arguments": arguments}, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def verify_approval_gate(
    *,
    tool_name: str,
    arguments: dict,
    approved_payload_hash: str,
    expires_at: datetime | None,
) -> tuple[bool, str]:
    """Verify approval payload integrity and expiry immediately before external API execution."""
    if expires_at is not None:
        exp = expires_at if expires_at.tzinfo is not None else expires_at.replace(tzinfo=UTC)
        if datetime.now(UTC) > exp:
            return False, "Human approval has expired; request fresh approval"
    current_hash = compute_approval_payload_hash(tool_name, arguments)
    if current_hash != approved_payload_hash:
        return False, "Approval payload hash mismatch; arguments changed after approval"
    return True, "ok"
