"""Backward-compatible facade for the modular Tool System.

Responsibilities have been separated into:
- `app.tools.contracts` (ToolProvider ABC & RegisteredToolBinding)
- `app.tools.registry` (provider registration, discovery & resolution)
- `app.tools.authorization` (rate limit, ApprovalRequest, policy & dry-run)
- `app.tools.execution_service` (central execution boundary)
- `app.tools.providers.*` (Plugin, OpenAPI, Payment, Lifecycle, Commerce)
"""

from app.tools.authorization import AuthorizationOutcome, authorize_capability_execution
from app.tools.contracts import (
    RegisteredToolBinding,
    ToolExecutionContext,
    ToolProvider,
)
from app.tools.execution_service import (
    authorize_and_execute_capability,
    execute_unified_tool,
)
from app.tools.providers.commerce_provider import BuiltinCommerceToolProvider
from app.tools.providers.lifecycle_provider import BuiltinLifecycleToolProvider
from app.tools.providers.openapi_provider import OpenAPIToolProvider
from app.tools.providers.payment_provider import BuiltinPaymentToolProvider
from app.tools.providers.plugins_provider import PluginToolProvider
from app.tools.registry import (
    clear_tool_providers,
    collect_agent_tools,
    ensure_default_tool_providers,
    get_tool_provider,
    list_tool_providers,
    mcp_fq_tool_name,
    register_tool_provider,
    resolve_tool_for_execution,
    resolve_tool_or_error,
    unregister_tool_provider,
)

__all__ = [
    "AuthorizationOutcome",
    "BuiltinCommerceToolProvider",
    "BuiltinLifecycleToolProvider",
    "BuiltinPaymentToolProvider",
    "OpenAPIToolProvider",
    "PluginToolProvider",
    "RegisteredToolBinding",
    "ToolExecutionContext",
    "ToolProvider",
    "authorize_and_execute_capability",
    "authorize_capability_execution",
    "clear_tool_providers",
    "collect_agent_tools",
    "ensure_default_tool_providers",
    "execute_unified_tool",
    "get_tool_provider",
    "list_tool_providers",
    "mcp_fq_tool_name",
    "register_tool_provider",
    "resolve_tool_for_execution",
    "resolve_tool_or_error",
    "unregister_tool_provider",
]
