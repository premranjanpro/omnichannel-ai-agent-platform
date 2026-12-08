"""Pluggable Brain, Tool-Selector, and Event-Hook Registries for clean modular expansion.

Design Goal:
    Any team or future developer can swap the Agent Brain (e.g. default bounded runtime vs
    LangGraph vs custom specialist), plug in a new Tool Selection strategy, or register a new
    domain/workflow action WITHOUT modifying routers, database models, or MCP servers.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from app.orchestration.contracts import CanonicalMessage, CanonicalResponse
from sqlalchemy.ext.asyncio import AsyncSession


class AgentBrainRunner(Protocol):
    """Protocol implemented by any pluggable Agent Brain execution engine."""

    async def __call__(self, db: AsyncSession, msg: CanonicalMessage) -> CanonicalResponse: ...


class ToolSelectorFn(Protocol):
    """Protocol for pluggable tool-ranking / top-K selection strategies."""

    def __call__(
        self,
        *,
        query: str,
        candidates: list[dict[str, Any]],
        max_tools: int,
    ) -> list[dict[str, Any]]: ...


_BRAIN_ENGINES: dict[str, AgentBrainRunner] = {}
_TOOL_SELECTORS: dict[str, ToolSelectorFn] = {}
_EVENT_HOOKS: dict[str, list[Callable[..., Awaitable[Any]]]] = {}


def register_brain_engine(name: str, runner: AgentBrainRunner) -> None:
    """Register a named Agent Brain engine (e.g. 'default', 'langgraph', 'custom_sales')."""
    _BRAIN_ENGINES[name.strip().lower()] = runner


def resolve_brain_engine(name: str | None = None) -> AgentBrainRunner | None:
    """Resolve a registered Brain engine by name, falling back to 'default' if registered."""
    key = (name or "default").strip().lower()
    return _BRAIN_ENGINES.get(key) or _BRAIN_ENGINES.get("default")


def list_brain_engines() -> list[str]:
    return sorted(_BRAIN_ENGINES.keys())


async def dispatch_agent_turn(
    db: AsyncSession,
    msg: Any,
    *,
    engine_name: str | None = None,
) -> Any:
    """Route an agent turn through the agent's configured (or requested) Brain engine."""
    resolved_engine = engine_name
    if not resolved_engine and isinstance(getattr(msg, "metadata", None), dict):
        resolved_engine = msg.metadata.get("brain_engine")
    if not resolved_engine and getattr(msg, "agent_id", None) is not None and db is not None:
        from app.database.models import Agent

        agent = await db.get(Agent, msg.agent_id)
        if agent is not None:
            meta = agent.template_meta_json or {}
            resolved_engine = meta.get("brain_engine")

    runner = resolve_brain_engine(resolved_engine)
    if runner is None:
        from app.orchestration.runtime import run_agent_turn

        runner = run_agent_turn
    return await runner(db, msg)


def register_tool_selector(name: str, selector: ToolSelectorFn) -> None:
    """Register a pluggable tool-selection algorithm."""
    _TOOL_SELECTORS[name.strip().lower()] = selector


def resolve_tool_selector(name: str | None = None) -> ToolSelectorFn | None:
    key = (name or "default").strip().lower()
    return _TOOL_SELECTORS.get(key) or _TOOL_SELECTORS.get("default")


def register_event_hook(event_name: str, handler: Callable[..., Awaitable[Any]]) -> None:
    """Subscribe an async handler to a platform domain event (e.g. 'payment.settled', 'lead.created')."""
    key = event_name.strip().lower()
    bucket = _EVENT_HOOKS.setdefault(key, [])
    if handler not in bucket:
        bucket.append(handler)


async def emit_platform_event(event_name: str, **kwargs: Any) -> list[dict[str, Any]]:
    """Fire all registered async hooks for a platform event safely (isolated error handling)."""
    key = event_name.strip().lower()
    results: list[dict[str, Any]] = []
    for handler in list(_EVENT_HOOKS.get(key, [])):
        try:
            out = await handler(**kwargs)
            results.append({"handler": getattr(handler, "__name__", "hook"), "ok": True, "result": out})
        except Exception as exc:
            results.append({"handler": getattr(handler, "__name__", "hook"), "ok": False, "error": str(exc)})
    return results
