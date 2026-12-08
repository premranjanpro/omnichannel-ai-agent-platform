"""Common Tool System Contracts and Provider Registry.

Every tool source (Native Python, Plugin, OpenAPI/REST, MCP, Workflow Action, Future Providers)
adapts its tools into `RegisteredToolBinding` and registers a `ToolProvider` implementation.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.llm.base import ToolSpec
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class RegisteredToolBinding:
    """Provider-neutral representation of a callable tool regardless of origin."""

    spec: ToolSpec
    kind: str  # e.g. "plugin" | "openapi" | "mcp" | "builtin_payment" | "builtin_lifecycle" | "builtin_commerce" | "workflow_action" | custom
    plugin_id: str | None = None
    raw_tool_name: str = ""
    vault_entry_id: UUID | None = None
    api_tool: Any | None = None
    api_conn: Any | None = None
    mcp_conn: Any | None = None
    flow_id: UUID | None = None
    output_schema: dict[str, Any] | None = None
    risk_level: str = "read"
    requires_confirmation: bool = False
    timeout_sec: float = 15.0
    retry_policy: str = "none"
    idempotent: bool = False
    cost_estimate_inr: float = 0.0
    provider_payload: dict[str, Any] = field(default_factory=dict)


ToolBinding = RegisteredToolBinding


@dataclass
class ToolExecutionContext:
    """Normalized execution context passed to any ToolProvider."""

    tenant_id: UUID
    agent_id: UUID | None = None
    conversation_id: UUID | None = None
    caller_role: str = "operator"
    server_approved: bool = False
    approval_request_id: UUID | None = None
    approval_payload_hash: str | None = None
    idempotency_key: str | None = None
    dry_run: bool = False
    transport: Any | None = None
    respect_agent_allowlist: bool = True


class ToolProvider(ABC):
    """Contract implemented by each pluggable tool source (Native, OpenAPI, MCP, Workflow, etc.)."""

    provider_kind: str

    @abstractmethod
    async def discover_tools(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        agent_id: UUID,
        audience_role: str = "all",
        allowed_set: set[str] | None = None,
        respect_agent_allowlist: bool = True,
        existing_bindings: dict[str, RegisteredToolBinding] | None = None,
    ) -> dict[str, RegisteredToolBinding]:
        """Discover available tools for the given tenant/agent and return normalized bindings."""

    @abstractmethod
    async def execute_tool(
        self,
        db: AsyncSession,
        *,
        ctx: ToolExecutionContext,
        binding: RegisteredToolBinding,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute a single tool binding and return a normalized dict result."""


_TOOL_PROVIDERS: dict[str, ToolProvider] = {}
_DEFAULTS_INITIALIZED = False


def register_tool_provider(provider: ToolProvider) -> None:
    """Register or replace a ToolProvider by its `provider_kind`."""
    _TOOL_PROVIDERS[provider.provider_kind.strip().lower()] = provider


def unregister_tool_provider(kind: str) -> None:
    """Disable/remove a registered ToolProvider (e.g. disabling MCP)."""
    _TOOL_PROVIDERS.pop(kind.strip().lower(), None)


def get_tool_provider(kind: str) -> ToolProvider | None:
    """Resolve a registered ToolProvider by kind."""
    return _TOOL_PROVIDERS.get(kind.strip().lower())


def list_tool_providers() -> list[str]:
    """List all currently registered ToolProvider kinds."""
    return sorted(_TOOL_PROVIDERS.keys())


def clear_tool_providers() -> None:
    """Clear all registered ToolProviders (for isolated testing)."""
    global _DEFAULTS_INITIALIZED
    _TOOL_PROVIDERS.clear()
    _DEFAULTS_INITIALIZED = False


def mark_defaults_initialized(flag: bool = True) -> None:
    global _DEFAULTS_INITIALIZED
    _DEFAULTS_INITIALIZED = flag


def defaults_initialized() -> bool:
    return _DEFAULTS_INITIALIZED
