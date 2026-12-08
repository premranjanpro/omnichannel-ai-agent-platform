"""Pluggable Workflow Action Registry for clean separation between Flow Engine and Business Modules.

Any new capability (Commerce, Growth, Broadcast, External ERP, Custom Plugin) registers an
isolated async handler via `register_flow_action(prefix_or_name)` without touching `flow_engine.py`.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

FlowActionHandler = Callable[
    [AsyncSession, UUID, str, dict[str, Any]],
    Awaitable[dict[str, Any]],
]

_EXACT_HANDLERS: dict[str, FlowActionHandler] = {}
_PREFIX_HANDLERS: dict[str, FlowActionHandler] = {}


def register_flow_action(key: str, *, is_prefix: bool = False) -> Callable[[FlowActionHandler], FlowActionHandler]:
    """Decorator to register an exact action name or namespace prefix (e.g. 'commerce:')."""
    clean = key.strip().lower()

    def _decorator(fn: FlowActionHandler) -> FlowActionHandler:
        if is_prefix:
            _PREFIX_HANDLERS[clean] = fn
        else:
            _EXACT_HANDLERS[clean] = fn
        return fn

    return _decorator


def list_registered_flow_actions() -> dict[str, list[str]]:
    return {
        "exact": sorted(_EXACT_HANDLERS.keys()),
        "prefixes": sorted(_PREFIX_HANDLERS.keys()),
    }


async def dispatch_registered_flow_action(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    action_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any] | None:
    """Execute a registered workflow action if matched; returns None to fall back to OpenAPI/MCP."""
    raw = (action_name or "").strip()
    low = raw.lower()
    if low in _EXACT_HANDLERS:
        return await _EXACT_HANDLERS[low](db, tenant_id, raw, arguments)
    for prefix, handler in _PREFIX_HANDLERS.items():
        if low.startswith(prefix):
            return await handler(db, tenant_id, raw[len(prefix) :], arguments)
    return None


# ---------------------------------------------------------------------------
# Built-in Modular Handlers (Commerce + Growth/Broadcast)
# ---------------------------------------------------------------------------
@register_flow_action("commerce:", is_prefix=True)
async def _handle_commerce_action(
    db: AsyncSession,
    tenant_id: UUID,
    sub_tool: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    from app.tools.commerce_tools import execute_commerce_tool

    return await execute_commerce_tool(
        db,
        tenant_id=tenant_id,
        tool_name=sub_tool.strip(),
        arguments=arguments,
    )


@register_flow_action("growth:dispatch_broadcast")
async def _handle_growth_dispatch_broadcast(
    db: AsyncSession,
    tenant_id: UUID,
    _action: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    from app.growth.service import dispatch_broadcast_offers

    lead_id = UUID(str(arguments["lead_record_id"]))
    offers = await dispatch_broadcast_offers(
        db,
        tenant_id=tenant_id,
        lead_record_id=lead_id,
        targets=list(arguments.get("targets") or []),
        title=str(arguments.get("title") or "Broadcast Job Offer"),
        summary_masked=str(arguments.get("summary_masked") or ""),
        customer_payout_minor=int(arguments.get("customer_payout_minor") or 0),
        claim_fee_minor=int(arguments.get("claim_fee_minor") or 0),
        currency=str(arguments.get("currency") or "INR"),
    )
    return {
        "dispatched": True,
        "offers_count": len(offers),
        "offer_ids": [str(o.id) for o in offers],
    }


@register_flow_action("growth:publish_social")
async def _handle_growth_publish_social(
    db: AsyncSession,
    tenant_id: UUID,
    _action: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    from app.database.models import GrowthCampaignLink
    from app.growth.service import publish_campaign_to_social

    camp = await db.get(GrowthCampaignLink, UUID(str(arguments["campaign_id"])))
    if camp is None or camp.tenant_id != tenant_id:
        raise LookupError("GrowthCampaignLink not found for tenant")
    return await publish_campaign_to_social(
        db,
        tenant_id=tenant_id,
        campaign=camp,
        custom_caption=str(arguments.get("custom_caption") or ""),
    )
