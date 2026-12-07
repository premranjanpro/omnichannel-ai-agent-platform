from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.autopilot.fixes import register_fix
from app.autopilot.schemas import Reversibility
from app.database.models import Agent, AgentScheduleConfig, KnowledgeBase, PlatformIncident
from app.embeddings.factory import resolve_default_embedding_config
from app.models_registry.router import get_default_public_global_model


async def _verify_agents_bound_to_active_model(
    db: AsyncSession,
    tenant_id: UUID,
    _incident: PlatformIncident,
    fix_meta: dict[str, Any],
) -> tuple[bool, str]:
    target_model_id = fix_meta.get("target_model_id")
    if not target_model_id:
        return False, "No active healthy default model available to switch to."
    agents = (await db.execute(select(Agent).where(Agent.tenant_id == tenant_id))).scalars().all()
    if not agents:
        return True, "No agents require model reassignment."
    unmatched = [a.slug for a in agents if str(a.model_config_id) != str(target_model_id)]
    if unmatched:
        return False, f"Agents still not bound to healthy model: {', '.join(unmatched)}"
    return True, f"Verified {len(agents)} agent(s) switched to healthy model."


async def _rollback_agent_models(
    db: AsyncSession,
    tenant_id: UUID,
    fix_meta: dict[str, Any],
) -> dict[str, Any]:
    restored = 0
    for item in fix_meta.get("previous") or []:
        ag = await db.get(Agent, UUID(str(item["agent_id"])))
        if ag is not None and ag.tenant_id == tenant_id:
            ag.model_config_id = UUID(item["model_config_id"]) if item.get("model_config_id") else None
            ag.llm_provider = str(item.get("llm_provider") or "mock")
            ag.llm_model = str(item.get("llm_model") or "mock-gpt-4o")
            restored += 1
    await db.flush()
    return {"restored_agents": restored}


async def _switch_agents_to_healthy_default(
    db: AsyncSession,
    tenant_id: UUID,
    _incident: PlatformIncident,
) -> dict[str, Any]:
    default_global = await get_default_public_global_model(db)
    if default_global is None:
        return {"target_model_id": None, "previous": []}

    agents = (await db.execute(select(Agent).where(Agent.tenant_id == tenant_id))).scalars().all()
    previous: list[dict[str, Any]] = []
    for ag in agents:
        previous.append(
            {
                "agent_id": str(ag.id),
                "model_config_id": str(ag.model_config_id) if ag.model_config_id else None,
                "llm_provider": ag.llm_provider,
                "llm_model": ag.llm_model,
            }
        )
        ag.model_config_id = default_global.id
        ag.llm_provider = default_global.provider
        ag.llm_model = default_global.model_id
        cfg = (
            await db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.agent_id == ag.id))
        ).scalar_one_or_none()
        if cfg is not None:
            cfg.fast_model_id = default_global.id
            cfg.deep_model_id = default_global.id
    await db.flush()
    return {"target_model_id": str(default_global.id), "previous": previous}


register_fix(
    "llm.auth_error",
    title="Switch agents to healthy fallback model",
    explanation="The configured model key failed authentication (401/403). Switching to the active default model restores replies while you replace the key.",
    risk="safe",
    reversibility=Reversibility.REVERSIBLE,
    verifier=_verify_agents_bound_to_active_model,
    rollback=_rollback_agent_models,
)(_switch_agents_to_healthy_default)

register_fix(
    "llm.rate_limit",
    title="Switch agents to healthy fallback model",
    explanation="The primary model hit rate limits (429). Switching to the active fallback model restores availability.",
    risk="safe",
    reversibility=Reversibility.REVERSIBLE,
    verifier=_verify_agents_bound_to_active_model,
    rollback=_rollback_agent_models,
)(_switch_agents_to_healthy_default)

register_fix(
    "config.mock_model",
    title="Bind active default LLM model to agents",
    explanation="One or more agents are still using the mock provider instead of an active LLM.",
    risk="safe",
    reversibility=Reversibility.REVERSIBLE,
    verifier=_verify_agents_bound_to_active_model,
    rollback=_rollback_agent_models,
)(_switch_agents_to_healthy_default)


async def _verify_rag_embeddings_upgraded(
    db: AsyncSession,
    tenant_id: UUID,
    _incident: PlatformIncident,
    fix_meta: dict[str, Any],
) -> tuple[bool, str]:
    target_provider = fix_meta.get("provider")
    if not target_provider or target_provider == "mock":
        return False, "No live embedding provider key configured; still on mock."
    kbs = (await db.execute(select(KnowledgeBase).where(KnowledgeBase.tenant_id == tenant_id))).scalars().all()
    still_mock = [k.name for k in kbs if k.embedding_provider == "mock"]
    if still_mock:
        return False, f"KBs still on mock embeddings: {', '.join(still_mock)}"
    return True, f"Verified {len(kbs)} KB(s) upgraded to {target_provider} embeddings."


@register_fix(
    "rag.mock_embeddings",
    title="Upgrade RAG Knowledge Bases to live embeddings",
    explanation="Knowledge bases are using mock embeddings. Upgrading to live semantic embeddings improves search quality.",
    risk="safe",
    reversibility=Reversibility.REVERSIBLE,
    verifier=_verify_rag_embeddings_upgraded,
)
async def _fix_rag_mock_embeddings(
    db: AsyncSession,
    tenant_id: UUID,
    _incident: PlatformIncident,
) -> dict[str, Any]:
    provider, model, dims = await resolve_default_embedding_config(db, tenant_id=tenant_id)
    if provider == "mock":
        return {"provider": "mock", "updated_ids": []}
    kbs = (
        await db.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.tenant_id == tenant_id,
                KnowledgeBase.embedding_provider == "mock",
            )
        )
    ).scalars().all()
    updated_ids: list[str] = []
    for kb in kbs:
        kb.embedding_provider = provider
        kb.embedding_model = model
        kb.embedding_dimensions = dims
        updated_ids.append(str(kb.id))
    await db.flush()
    return {"provider": provider, "model": model, "dimensions": dims, "updated_ids": updated_ids}


async def _verify_never_auto(
    _db: AsyncSession,
    _tenant_id: UUID,
    _incident: PlatformIncident,
    _fix_meta: dict[str, Any],
) -> tuple[bool, str]:
    return False, "Secrets must be entered manually by the tenant owner."


@register_fix(
    "tool.auth_missing",
    title="Provide missing API credentials manually",
    explanation="An API connection is missing valid credentials. For security, AI never guesses secrets — enter them in Business APIs.",
    risk="manual_only",
    reversibility=Reversibility.IRREVERSIBLE,
    verifier=_verify_never_auto,
)
async def _fix_tool_auth_missing(
    _db: AsyncSession,
    _tenant_id: UUID,
    _incident: PlatformIncident,
) -> dict[str, Any]:
    return {"manual_required": True}
