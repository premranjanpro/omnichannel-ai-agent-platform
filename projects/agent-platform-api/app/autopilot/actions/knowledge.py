from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.autopilot.actions import register_action
from app.autopilot.schemas import ActionContext, ActionResult, Reversibility
from app.database.models import AgentKnowledgeBase, Document, DocumentChunk, KnowledgeBase
from app.embeddings.factory import get_embedding_provider
from app.tools.effects import EffectClass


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
