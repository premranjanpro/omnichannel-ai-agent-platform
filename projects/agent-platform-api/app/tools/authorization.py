"""Central Capability Authorization Boundary.

Enforces rate limits, single-use ApprovalRequest verification, RBAC/risk policy,
and dry-run schema validation uniformly across all ToolProviders.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.core.rate_limit import check_scoped_rate_limit
from app.database.models import ApprovalRequest
from app.tools.contracts import RegisteredToolBinding
from app.tools.policy import compute_approval_payload_hash, evaluate_tool_policy
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class AuthorizationOutcome:
    allowed: bool
    effective_confirmed: bool = False
    approval_payload_hash: str | None = None
    early_response: dict[str, Any] | None = None


async def authorize_capability_execution(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    binding: RegisteredToolBinding,
    clean_args: dict[str, Any],
    caller_role: str = "operator",
    server_approved: bool = False,
    approval_request_id: UUID | None = None,
    approval_payload_hash: str | None = None,
    dry_run: bool = False,
    execution_scope: str = "agent",
    agent_allowed_tools: set[str] | None = None,
    workflow_allowed_capabilities: set[str] | None = None,
) -> AuthorizationOutcome:
    """Validate rate limit, scope permissions, ApprovalRequest, policy/RBAC, and dry-run schema."""
    if execution_scope == "workflow":
        if workflow_allowed_capabilities is not None and (
            binding.raw_tool_name not in workflow_allowed_capabilities
            and binding.spec.name not in workflow_allowed_capabilities
        ):
            return AuthorizationOutcome(
                allowed=False,
                early_response={
                    "error": f"Workflow capability permission denied for '{binding.raw_tool_name}'"
                },
            )
    else:
        if agent_allowed_tools is not None and (
            binding.raw_tool_name not in agent_allowed_tools
            and binding.spec.name not in agent_allowed_tools
        ):
            return AuthorizationOutcome(
                allowed=False,
                early_response={
                    "error": f"Agent tool permission denied for '{binding.raw_tool_name}'"
                },
            )

    if not check_scoped_rate_limit(
        scope="tool",
        identifier=f"{tenant_id}:{binding.raw_tool_name}",
        max_requests=120,
    ):
        return AuthorizationOutcome(
            allowed=False,
            early_response={"error": f"Rate limit exceeded for capability '{binding.raw_tool_name}'"},
        )

    effective_confirmed = bool(server_approved)
    resolved_hash = approval_payload_hash

    if approval_request_id is not None:
        appr = (
            await db.execute(
                select(ApprovalRequest).where(
                    ApprovalRequest.id == approval_request_id,
                    ApprovalRequest.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if appr is None or appr.status != "approved":
            return AuthorizationOutcome(
                allowed=False,
                early_response={"error": "Approval request missing, already consumed, expired, rejected, or not approved"},
            )
        if appr.action_type and appr.action_type != "tool_call":
            return AuthorizationOutcome(
                allowed=False,
                early_response={"error": f"Approval request action_type mismatch ('{appr.action_type}')"},
            )
        appr_tool = (appr.payload_json or {}).get("tool_name")
        if appr_tool and appr_tool != binding.raw_tool_name:
            return AuthorizationOutcome(
                allowed=False,
                early_response={"error": f"Approval request tool_name mismatch ('{appr_tool}' != '{binding.raw_tool_name}')"},
            )
        expected_hash = compute_approval_payload_hash(binding.raw_tool_name, clean_args)
        if appr.payload_hash != expected_hash:
            return AuthorizationOutcome(
                allowed=False,
                early_response={"error": "Approval payload hash mismatch"},
            )
        appr.status = "consumed"
        await db.flush()
        effective_confirmed = True
        resolved_hash = appr.payload_hash

    http_method = (
        str(getattr(binding.api_tool, "http_method", "") or "").upper()
        if binding.api_tool is not None
        else ("POST" if binding.risk_level in {"write", "write_confirm", "sensitive", "restricted"} else "GET")
    )
    decision = evaluate_tool_policy(
        http_method=http_method,
        tool_name=binding.raw_tool_name,
        risk_level=binding.risk_level,
        requires_confirmation=binding.requires_confirmation,
        user_role=caller_role,
        approved=effective_confirmed,
    )
    if not decision.allowed and decision.category in {"restricted", "rbac_denied"}:
        return AuthorizationOutcome(allowed=False, early_response={"error": decision.reason})
    if (
        binding.requires_confirmation or (binding.api_tool is not None and decision.requires_confirmation)
    ) and not effective_confirmed:
        return AuthorizationOutcome(
            allowed=False,
            early_response={
                "confirmation_required": True,
                "tool_name": binding.raw_tool_name,
                "error": f"Capability '{binding.raw_tool_name}' requires server-verified approval",
            },
        )

    if dry_run:
        schema = binding.spec.parameters_schema if getattr(binding, "spec", None) else None
        if isinstance(schema, dict) and schema.get("properties"):
            try:
                import jsonschema

                jsonschema.validate(instance=clean_args, schema=schema)
            except ImportError:
                pass
            except Exception as exc:
                return AuthorizationOutcome(
                    allowed=False,
                    early_response={"dry_run": True, "error": f"Schema validation failed: {exc}"},
                )
        return AuthorizationOutcome(
            allowed=False,
            early_response={
                "dry_run": True,
                "simulated": True,
                "status": "simulated_ok",
                "tool_name": binding.raw_tool_name,
                "kind": binding.kind,
                "validated_arguments": clean_args,
            },
        )

    return AuthorizationOutcome(
        allowed=True,
        effective_confirmed=effective_confirmed,
        approval_payload_hash=resolved_hash,
    )
