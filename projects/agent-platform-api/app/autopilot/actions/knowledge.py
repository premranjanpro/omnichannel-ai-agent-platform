from typing import Any
from uuid import UUID

from app.autopilot.actions import register_action
from app.autopilot.schemas import ActionContext, ActionResult, Reversibility
from app.database.models import Agent, AgentKnowledgeBase, Document, DocumentChunk, KnowledgeBase
from app.embeddings.factory import get_embedding_provider
from app.tools.effects import EffectClass
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select


class CreateKbPayload(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    audience_role: str = Field(default="customer", max_length=64)
    description: str = Field(default="", max_length=1000)
    starter_doc_title: str | None = Field(default=None, max_length=200)
    starter_doc_text: str | None = None
    attach_agent_id: UUID | None = None


async def _undo_create_kb(ctx: ActionContext, undo: dict[str, Any]) -> dict[str, Any]:
    raw_id = undo.get("knowledge_base_id")
    if not raw_id:
        return {"deleted": False}
    kb = await ctx.db.get(KnowledgeBase, UUID(str(raw_id)))
    if kb is not None and kb.tenant_id == ctx.tenant_id:
        await ctx.db.execute(
            delete(AgentKnowledgeBase).where(
                AgentKnowledgeBase.tenant_id == ctx.tenant_id,
                AgentKnowledgeBase.knowledge_base_id == kb.id,
            )
        )
        await ctx.db.delete(kb)
        await ctx.db.flush()
        return {"deleted": True, "knowledge_base_id": str(raw_id)}
    return {"deleted": False}


@register_action(
    "create_kb",
    schema=CreateKbPayload,
    effect_class=EffectClass.WRITE,
    reversibility=Reversibility.REVERSIBLE,
    undo_handler=_undo_create_kb,
)
async def create_kb_action(ctx: ActionContext, p: CreateKbPayload) -> ActionResult:
    existing = (
        await ctx.db.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.tenant_id == ctx.tenant_id,
                KnowledgeBase.name == p.name.strip(),
            )
        )
    ).scalar_one_or_none()

    diff = {
        "name": p.name.strip(),
        "audience_role": p.audience_role,
        "already_exists": existing is not None,
        "has_starter_doc": bool(p.starter_doc_text and p.starter_doc_text.strip()),
    }

    if ctx.dry_run:
        return ActionResult(
            action_type="create_kb",
            status="dry_run",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            dry_run=True,
            diff=diff,
        )

    if existing is not None:
        return ActionResult(
            action_type="create_kb",
            status="skipped",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff=diff,
            applied={"knowledge_base_id": str(existing.id)},
            undo=None,
        )

    kb = KnowledgeBase(
        tenant_id=ctx.tenant_id,
        name=p.name.strip(),
        description=p.description.strip(),
        audience_role=p.audience_role.strip() or "customer",
    )
    ctx.db.add(kb)
    await ctx.db.flush()

    doc_id: str | None = None
    if p.starter_doc_text and p.starter_doc_text.strip():
        text = p.starter_doc_text.strip()
        title = (p.starter_doc_title or "starter_knowledge.txt").strip()
        doc = Document(
            tenant_id=ctx.tenant_id,
            knowledge_base_id=kb.id,
            filename=title,
            content_type="text/plain",
            storage_path=f"autopilot://{title}",
            status="completed",
        )
        ctx.db.add(doc)
        await ctx.db.flush()
        doc_id = str(doc.id)

        embedder = get_embedding_provider(kb.embedding_provider)
        vec = (
            await embedder.embed_texts(
                [text],
                model=kb.embedding_model,
                dimensions=kb.embedding_dimensions,
            )
        )[0]
        ctx.db.add(
            DocumentChunk(
                tenant_id=ctx.tenant_id,
                knowledge_base_id=kb.id,
                document_id=doc.id,
                chunk_index=0,
                page_number=1,
                content=text,
                token_count=len(text.split()),
                embedding_vector=vec,
                metadata_json={"filename": title, "page": 1},
            )
        )

    if p.attach_agent_id is not None:
        ctx.db.add(
            AgentKnowledgeBase(
                tenant_id=ctx.tenant_id,
                agent_id=p.attach_agent_id,
                knowledge_base_id=kb.id,
            )
        )

    await ctx.db.flush()
    return ActionResult(
        action_type="create_kb",
        status="applied",
        reversibility=Reversibility.REVERSIBLE,
        effect_class=EffectClass.WRITE,
        diff=diff,
        applied={"knowledge_base_id": str(kb.id), "document_id": doc_id},
        undo={"knowledge_base_id": str(kb.id)},
    )


class AttachKbPayload(BaseModel):
    agent_slug: str | None = Field(default=None, max_length=120)
    agent_id: UUID | None = None
    kb_name: str | None = Field(default=None, max_length=255)
    knowledge_base_id: UUID | None = None
    kb_names: list[str] = Field(default_factory=list)


async def _undo_attach_kb(ctx: ActionContext, undo: dict[str, Any]) -> dict[str, Any]:
    """Safely remove only the AgentKnowledgeBase links created by this action."""
    raw_ids = list(undo.get("link_ids") or [])
    if undo.get("link_id"):
        raw_ids.append(undo["link_id"])
    removed = 0
    for raw_id in raw_ids:
        link = await ctx.db.get(AgentKnowledgeBase, UUID(str(raw_id)))
        if link is not None and link.tenant_id == ctx.tenant_id:
            await ctx.db.delete(link)
            removed += 1
    await ctx.db.flush()
    return {"removed_links": removed}


@register_action(
    "attach_kb",
    schema=AttachKbPayload,
    effect_class=EffectClass.WRITE,
    reversibility=Reversibility.REVERSIBLE,
    undo_handler=_undo_attach_kb,
)
async def attach_kb_action(ctx: ActionContext, p: AttachKbPayload) -> ActionResult:
    """Attach one or more tenant KnowledgeBases (new or existing) to an Agent via AgentKnowledgeBase."""
    agent: Agent | None = None
    if p.agent_id is not None:
        cand = await ctx.db.get(Agent, p.agent_id)
        if cand is not None and cand.tenant_id == ctx.tenant_id:
            agent = cand
    elif p.agent_slug:
        agent = (
            await ctx.db.execute(
                select(Agent).where(
                    Agent.tenant_id == ctx.tenant_id,
                    Agent.slug == p.agent_slug.strip().lower(),
                )
            )
        ).scalar_one_or_none()

    requested_names: list[str] = []
    if p.kb_name and p.kb_name.strip():
        requested_names.append(p.kb_name.strip())
    for name in p.kb_names:
        clean = (name or "").strip()
        if clean and clean.lower() not in {n.lower() for n in requested_names}:
            requested_names.append(clean)

    diff = {
        "agent_slug": p.agent_slug or (agent.slug if agent else None),
        "kb_names": requested_names,
        "knowledge_base_id": str(p.knowledge_base_id) if p.knowledge_base_id else None,
    }

    if ctx.dry_run:
        return ActionResult(
            action_type="attach_kb",
            status="dry_run",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            dry_run=True,
            diff=diff,
        )

    if agent is None:
        return ActionResult(
            action_type="attach_kb",
            status="skipped",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff={**diff, "reason": "agent_not_found"},
            applied={},
            undo=None,
        )

    kbs: list[KnowledgeBase] = []
    seen_kb_ids: set[UUID] = set()
    if p.knowledge_base_id is not None:
        kb_by_id = await ctx.db.get(KnowledgeBase, p.knowledge_base_id)
        if kb_by_id is not None and kb_by_id.tenant_id == ctx.tenant_id:
            kbs.append(kb_by_id)
            seen_kb_ids.add(kb_by_id.id)

    for req_name in requested_names:
        kb_row = (
            await ctx.db.execute(
                select(KnowledgeBase).where(
                    KnowledgeBase.tenant_id == ctx.tenant_id,
                    func.lower(KnowledgeBase.name) == req_name.lower(),
                )
            )
        ).scalar_one_or_none()
        if kb_row is not None and kb_row.id not in seen_kb_ids:
            kbs.append(kb_row)
            seen_kb_ids.add(kb_row.id)

    if not kbs:
        return ActionResult(
            action_type="attach_kb",
            status="skipped",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff={**diff, "reason": "kb_not_found"},
            applied={},
            undo=None,
        )

    created_link_ids: list[str] = []
    attached_kb_ids: list[str] = []
    for kb in kbs:
        existing_link = (
            await ctx.db.execute(
                select(AgentKnowledgeBase).where(
                    AgentKnowledgeBase.tenant_id == ctx.tenant_id,
                    AgentKnowledgeBase.agent_id == agent.id,
                    AgentKnowledgeBase.knowledge_base_id == kb.id,
                )
            )
        ).scalar_one_or_none()
        if existing_link is not None:
            continue
        link = AgentKnowledgeBase(
            tenant_id=ctx.tenant_id,
            agent_id=agent.id,
            knowledge_base_id=kb.id,
        )
        ctx.db.add(link)
        await ctx.db.flush()
        created_link_ids.append(str(link.id))
        attached_kb_ids.append(str(kb.id))

    if not created_link_ids:
        return ActionResult(
            action_type="attach_kb",
            status="skipped",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff={**diff, "already_linked": True},
            applied={"agent_id": str(agent.id), "attached_kb_ids": []},
            undo=None,
        )

    return ActionResult(
        action_type="attach_kb",
        status="applied",
        reversibility=Reversibility.REVERSIBLE,
        effect_class=EffectClass.WRITE,
        diff={**diff, "attached_count": len(created_link_ids)},
        applied={
            "agent_id": str(agent.id),
            "attached_kb_ids": attached_kb_ids,
            "link_ids": created_link_ids,
        },
        undo={"link_ids": created_link_ids, "agent_id": str(agent.id)},
    )
