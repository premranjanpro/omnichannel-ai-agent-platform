import re
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol
from uuid import UUID

from app.database.models import ApiTool, KnowledgeBase
from app.mcp.hub import get_federated_mcp_catalog
from app.tools.effects import EffectClass, ToolStatus, classify_tool_effect
from app.tools.lifecycle_tools import LIFECYCLE_TOOL_SPECS
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall((text or "").lower()) if len(t) >= 2}


@dataclass
class DiscoveredCapability:
    ref: str
    name: str
    source_kind: Literal["openapi", "mcp", "knowledge", "builtin"]
    description: str = ""
    capability_group: str = "general"
    effect_class: EffectClass = EffectClass.READ
    status: str = ToolStatus.APPROVED.value
    parameters_schema: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_live_tool(self) -> bool:
        """True ONLY for executable, approved live tools (never pending_review or disabled)."""
        return self.source_kind in {"openapi", "mcp", "builtin"} and self.status == ToolStatus.APPROVED.value

    @property
    def is_pending_approval(self) -> bool:
        return self.source_kind in {"openapi", "mcp"} and self.status == ToolStatus.PENDING_REVIEW.value


class CapabilitySource(Protocol):
    async def discover(self, db: AsyncSession, tenant_id: UUID) -> list[DiscoveredCapability]: ...


class OpenApiCapabilitySource:
    async def discover(self, db: AsyncSession, tenant_id: UUID) -> list[DiscoveredCapability]:
        rows = (
            await db.execute(
                select(ApiTool).where(
                    ApiTool.tenant_id == tenant_id,
                    ApiTool.status.in_([ToolStatus.APPROVED.value, ToolStatus.PENDING_REVIEW.value]),
                )
            )
        ).scalars().all()
        out: list[DiscoveredCapability] = []
        for t in rows:
            eff = classify_tool_effect(
                http_method=t.http_method,
                name=t.name,
                path=t.path,
                description=t.description,
                parameters_schema=t.parameters_schema,
            )
            out.append(
                DiscoveredCapability(
                    ref=f"openapi:{t.name}",
                    name=t.name,
                    source_kind="openapi",
                    description=t.description or f"{t.http_method} {t.path}",
                    capability_group=t.capability_group or "general",
                    effect_class=eff.effect_class,
                    status=t.status,
                    parameters_schema=t.parameters_schema or {},
                    metadata={"tool_id": str(t.id), "http_method": t.http_method, "path": t.path},
                )
            )
        return out


class McpCapabilitySource:
    async def discover(self, db: AsyncSession, tenant_id: UUID) -> list[DiscoveredCapability]:
        catalog = await get_federated_mcp_catalog(db, tenant_id=tenant_id)
        out: list[DiscoveredCapability] = []
        for item in catalog.get("tools") or []:
            t_name = str(item.get("name") or "").strip()
            fq = str(item.get("fq_name") or t_name).strip()
            if not t_name:
                continue
            item_status = str(item.get("status") or ToolStatus.APPROVED.value).strip().lower()
            if item.get("enabled") is False or item.get("permission") == "restricted" or item_status == ToolStatus.DISABLED.value:
                continue
            resolved_status = (
                ToolStatus.PENDING_REVIEW.value
                if item_status == ToolStatus.PENDING_REVIEW.value
                else ToolStatus.APPROVED.value
            )
            desc = str(item.get("description") or "")
            eff = classify_tool_effect(
                http_method="POST" if item.get("permission") not in {None, "read"} else "GET",
                name=t_name,
                description=desc,
            )
            out.append(
                DiscoveredCapability(
                    ref=f"mcp:{fq}",
                    name=fq,
                    source_kind="mcp",
                    description=desc,
                    capability_group="general",
                    effect_class=eff.effect_class,
                    status=resolved_status,
                    parameters_schema=item.get("input_schema") or {},
                    metadata={"raw_name": t_name, "server_name": item.get("server_name", "")},
                )
            )
        return out


class KnowledgeBaseCapabilitySource:
    async def discover(self, db: AsyncSession, tenant_id: UUID) -> list[DiscoveredCapability]:
        kbs = (
            await db.execute(select(KnowledgeBase).where(KnowledgeBase.tenant_id == tenant_id))
        ).scalars().all()
        return [
            DiscoveredCapability(
                ref=f"kb:{kb.id}",
                name=kb.name,
                source_kind="knowledge",
                description=kb.description or f"Knowledge base ({kb.audience_role})",
                capability_group="knowledge",
                effect_class=EffectClass.READ,
                status="ready",
                metadata={"knowledge_base_id": str(kb.id), "audience_role": kb.audience_role},
            )
            for kb in kbs
        ]


class BuiltinToolCapabilitySource:
    async def discover(self, db: AsyncSession, tenant_id: UUID) -> list[DiscoveredCapability]:
        out: list[DiscoveredCapability] = []
        for spec in LIFECYCLE_TOOL_SPECS:
            eff = classify_tool_effect(http_method="POST", name=spec.name, description=spec.description)
            out.append(
                DiscoveredCapability(
                    ref=f"builtin:{spec.name}",
                    name=spec.name,
                    source_kind="builtin",
                    description=spec.description,
                    capability_group="lifecycle",
                    effect_class=eff.effect_class,
                    status=ToolStatus.APPROVED.value,
                    parameters_schema=spec.parameters_schema or {},
                )
            )
        return out


DEFAULT_CAPABILITY_SOURCES: list[CapabilitySource] = [
    OpenApiCapabilitySource(),
    McpCapabilitySource(),
    KnowledgeBaseCapabilitySource(),
    BuiltinToolCapabilitySource(),
]


async def discover_tenant_capabilities(
    db: AsyncSession,
    tenant_id: UUID,
    *,
    sources: list[CapabilitySource] | None = None,
) -> list[DiscoveredCapability]:
    """Aggregate all live tools, MCP tools, KBs, and built-in capabilities for a tenant."""
    catalog: list[DiscoveredCapability] = []
    for src in sources or DEFAULT_CAPABILITY_SOURCES:
        catalog.extend(await src.discover(db, tenant_id))
    return catalog


def match_capabilities(
    query: str,
    catalog: list[DiscoveredCapability],
    *,
    top_k: int = 8,
    live_only: bool = False,
) -> list[tuple[DiscoveredCapability, float]]:
    """Rank discovered capabilities by normalized token overlap against a capability query."""
    q_tokens = _tokenize(query)
    if not q_tokens:
        return []
    scored: list[tuple[DiscoveredCapability, float]] = []
    for item in catalog:
        if live_only and not item.is_live_tool:
            continue
        hay_tokens = _tokenize(f"{item.name} {item.description} {item.capability_group}")
        if not hay_tokens:
            continue
        overlap = len(q_tokens & hay_tokens)
        if overlap == 0:
            continue
        score = overlap / max(1, len(q_tokens))
        scored.append((item, round(min(1.0, score), 4)))
    scored.sort(key=lambda pair: pair[1], reverse=True)
    return scored[:top_k]
