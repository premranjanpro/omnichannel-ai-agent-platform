from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Agent, ApiConnection, ApiTool, Flow, KnowledgeBase, TenantRole


@dataclass
class TenantStateSnapshot:
    role_keys: set[str] = field(default_factory=set)
    agent_slugs: set[str] = field(default_factory=set)
    kb_names: set[str] = field(default_factory=set)
    tool_names: set[str] = field(default_factory=set)
    connection_names: set[str] = field(default_factory=set)
    flow_names: set[str] = field(default_factory=set)


async def snapshot_tenant_state(db: AsyncSession, tenant_id: UUID) -> TenantStateSnapshot:
    """Capture what already exists for a tenant so setup planning is idempotent."""
    roles = (await db.execute(select(TenantRole.role_key).where(TenantRole.tenant_id == tenant_id))).scalars().all()
    agents = (await db.execute(select(Agent.slug).where(Agent.tenant_id == tenant_id))).scalars().all()
    kbs = (await db.execute(select(KnowledgeBase.name).where(KnowledgeBase.tenant_id == tenant_id))).scalars().all()
    tools = (await db.execute(select(ApiTool.name).where(ApiTool.tenant_id == tenant_id))).scalars().all()
    conns = (await db.execute(select(ApiConnection.name).where(ApiConnection.tenant_id == tenant_id))).scalars().all()
    flows = (await db.execute(select(Flow.name).where(Flow.tenant_id == tenant_id))).scalars().all()
    return TenantStateSnapshot(
        role_keys={str(x).lower() for x in roles},
        agent_slugs={str(x).lower() for x in agents},
        kb_names={str(x).strip().lower() for x in kbs},
        tool_names={str(x) for x in tools},
        connection_names={str(x).strip().lower() for x in conns},
        flow_names={str(x).strip().lower() for x in flows},
    )
