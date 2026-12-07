from datetime import datetime
from pathlib import Path
from uuid import UUID

from app.auth.deps import AuthContext, require_permission, require_superadmin, require_tenant
from app.core.config import get_settings
from app.core.storage import storage_backend
from app.database.models import (
    Agent,
    AgentKnowledgeBase,
    AuditLog,
    Document,
    DocumentChunk,
    IngestionJob,
    KnowledgeBase,
)
from app.database.session import get_db
from app.embeddings.factory import get_embedding_provider
from app.rag.ingestion import run_ingestion_job
from app.rag.retriever import hybrid_search
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", tags=["rag-knowledge"])

UPLOAD_ROOT = Path("./var/uploads")


class CreateKBRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)
    embedding_provider: str = Field(default="auto", max_length=64)
    embedding_model: str = Field(default="text-embedding-3-small", max_length=120)
    embedding_dimensions: int = Field(default=128, ge=16, le=4096)
    audience_role: str = Field(default="all", max_length=64)


class UpdateKBRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)
    audience_role: str = Field(default="all", max_length=64)


class ReindexRequest(BaseModel):
    embedding_provider: str = Field(default="auto", max_length=64)
    embedding_model: str = Field(default="text-embedding-3-small", max_length=120)


class PasteTextRequest(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    content: str = Field(min_length=5, max_length=200000)


class KBOut(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    description: str
    embedding_provider: str
    embedding_model: str
    embedding_dimensions: int
    audience_role: str = "all"
    document_count: int = 0
    chunk_count: int = 0
    documents: list[dict] = Field(default_factory=list)
    created_at: datetime


class DocumentUploadResponse(BaseModel):
    document_id: UUID
    job_id: UUID
    filename: str
    status: str
    chunks_created: int


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=4, ge=1, le=20)


class SearchHitOut(BaseModel):
    chunk_id: UUID
    document_id: UUID
    filename: str
    page_number: int
    chunk_index: int
    content: str
    lexical_score: float
    semantic_score: float
    hybrid_score: float


@router.post("/knowledge-bases", response_model=KBOut, status_code=status.HTTP_201_CREATED)
async def create_knowledge_base(
    body: CreateKBRequest,
    auth: AuthContext = Depends(require_permission("rag", "add")),
    db: AsyncSession = Depends(get_db),
) -> KBOut:
    assert auth.tenant is not None
    emb_provider = body.embedding_provider
    emb_model = body.embedding_model
    emb_dims = body.embedding_dimensions
    if emb_provider == "auto":
        from app.embeddings.factory import resolve_default_embedding_config

        emb_provider, emb_model, emb_dims = await resolve_default_embedding_config(db, auth.tenant.id)

    kb = KnowledgeBase(
        tenant_id=auth.tenant.id,
        name=body.name.strip(),
        description=body.description.strip(),
        embedding_provider=emb_provider,
        embedding_model=emb_model,
        embedding_dimensions=emb_dims,
        audience_role=body.audience_role.strip().lower() or "all",
    )
    db.add(kb)
    await db.flush()
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="kb.created",
            target_type="knowledge_base",
            target_id=str(kb.id),
            details_json={"name": kb.name, "embedding_model": kb.embedding_model},
        )
    )
    await db.commit()
    await db.refresh(kb)
    return KBOut(
        id=kb.id,
        tenant_id=kb.tenant_id,
        name=kb.name,
        description=kb.description,
        embedding_provider=kb.embedding_provider,
        embedding_model=kb.embedding_model,
        embedding_dimensions=kb.embedding_dimensions,
        audience_role=kb.audience_role,
        created_at=kb.created_at,
    )


@router.get("/knowledge-bases/global-templates")
async def list_global_kb_templates(
    industry: str | None = Query(default=None),
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    """List Public Global RAG Knowledge Base templates for the tenant's industry."""
    from app.core.global_agent_templates import render_template_text

    assert auth.tenant is not None
    target_ind = (industry or auth.tenant.industry or "general").strip().lower()
    stmt = select(KnowledgeBase).where(KnowledgeBase.tenant_id.is_(None), KnowledgeBase.template_public.is_(True))
    if target_ind != "general":
        stmt = stmt.where(KnowledgeBase.industry == target_ind)
    rows = (await db.execute(stmt.order_by(KnowledgeBase.name))).scalars().all()
    b_name = auth.tenant.name
    return [
        {
            "id": str(kb.id),
            "name": render_template_text(kb.name, business_name=b_name, industry=kb.industry),
            "description": render_template_text(kb.description, business_name=b_name, industry=kb.industry),
            "industry": kb.industry,
            "audience_role": kb.audience_role,
        }
        for kb in rows
    ]


@router.post("/knowledge-bases/global-templates/{kb_id}/clone", response_model=KBOut, status_code=status.HTTP_201_CREATED)
async def clone_global_kb_template(
    kb_id: UUID,
    auth: AuthContext = Depends(require_permission("rag", "add")),
    db: AsyncSession = Depends(get_db),
) -> KBOut:
    """Copy a Superadmin Global Knowledge Base (with documents & chunks) into the tenant's account."""
    from app.core.global_agent_templates import render_template_text

    assert auth.tenant is not None
    tpl = (
        await db.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.id == kb_id,
                KnowledgeBase.tenant_id.is_(None),
                KnowledgeBase.template_public.is_(True),
            )
        )
    ).scalar_one_or_none()
    if tpl is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Global KB template not found")

    b_name = auth.tenant.name
    cloned_kb = KnowledgeBase(
        tenant_id=auth.tenant.id,
        name=render_template_text(tpl.name, business_name=b_name, industry=tpl.industry),
        description=render_template_text(tpl.description, business_name=b_name, industry=tpl.industry),
        embedding_provider=tpl.embedding_provider,
        embedding_model=tpl.embedding_model,
        embedding_dimensions=tpl.embedding_dimensions,
        audience_role=tpl.audience_role,
        industry=tpl.industry,
        template_public=False,
    )
    db.add(cloned_kb)
    await db.flush()

    docs = (
        await db.execute(select(Document).where(Document.knowledge_base_id == tpl.id, Document.deleted_at.is_(None)))
    ).scalars().all()
    embedder = get_embedding_provider(cloned_kb.embedding_provider)
    for d in docs:
        new_doc = Document(
            tenant_id=auth.tenant.id,
            knowledge_base_id=cloned_kb.id,
            filename=d.filename,
            content_type=d.content_type,
            storage_path=f"cloned-template://{d.filename}",
            status="completed",
        )
        db.add(new_doc)
        await db.flush()
        chunks = (
            await db.execute(select(DocumentChunk).where(DocumentChunk.document_id == d.id))
        ).scalars().all()
        for ch in chunks:
            rendered_content = render_template_text(ch.content, business_name=b_name, industry=tpl.industry)
            vecs = await embedder.embed_texts(
                [rendered_content], model=cloned_kb.embedding_model, dimensions=cloned_kb.embedding_dimensions
            )
            db.add(
                DocumentChunk(
                    tenant_id=auth.tenant.id,
                    knowledge_base_id=cloned_kb.id,
                    document_id=new_doc.id,
                    chunk_index=ch.chunk_index,
                    page_number=ch.page_number,
                    content=rendered_content,
                    token_count=len(rendered_content.split()),
                    embedding_vector=vecs[0],
                    metadata_json={"filename": d.filename, "page": ch.page_number},
                )
            )

    await db.commit()
    await db.refresh(cloned_kb)
    return KBOut(
        id=cloned_kb.id,
        tenant_id=cloned_kb.tenant_id,
        name=cloned_kb.name,
        description=cloned_kb.description,
        embedding_provider=cloned_kb.embedding_provider,
        embedding_model=cloned_kb.embedding_model,
        embedding_dimensions=cloned_kb.embedding_dimensions,
        audience_role=cloned_kb.audience_role,
        created_at=cloned_kb.created_at,
    )


@router.get("/knowledge-bases/admin/global-templates")
async def list_admin_global_kb_templates(
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    rows = (
        await db.execute(
            select(KnowledgeBase).where(KnowledgeBase.tenant_id.is_(None)).order_by(KnowledgeBase.industry, KnowledgeBase.name)
        )
    ).scalars().all()
    return [
        {
            "id": str(kb.id),
            "name": kb.name,
            "description": kb.description,
            "industry": kb.industry,
            "audience_role": kb.audience_role,
            "template_public": bool(kb.template_public),
        }
        for kb in rows
    ]


@router.patch("/knowledge-bases/admin/global-templates/{kb_id}")
async def update_admin_global_kb_template(
    kb_id: UUID,
    template_public: bool | None = None,
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    tpl = (
        await db.execute(select(KnowledgeBase).where(KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id.is_(None)))
    ).scalar_one_or_none()
    if tpl is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Global KB template not found")
    if template_public is not None:
        tpl.template_public = template_public
    await db.commit()
    return {"id": str(tpl.id), "template_public": tpl.template_public}


@router.get("/knowledge-bases", response_model=list[KBOut])
async def list_knowledge_bases(
    auth: AuthContext = Depends(require_permission("rag", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[KBOut]:
    assert auth.tenant is not None
    res = await db.execute(
        select(KnowledgeBase)
        .where(KnowledgeBase.tenant_id == auth.tenant.id)
        .order_by(desc(KnowledgeBase.created_at))
    )
    kbs = list(res.scalars().all())
    if not kbs:
        return []

    kb_ids = [k.id for k in kbs]
    docs_res = await db.execute(
        select(Document)
        .where(Document.knowledge_base_id.in_(kb_ids))
        .order_by(desc(Document.created_at))
    )
    docs = list(docs_res.scalars().all())
    chunk_counts_res = await db.execute(
        select(DocumentChunk.document_id, func.count(DocumentChunk.id))
        .where(DocumentChunk.knowledge_base_id.in_(kb_ids))
        .group_by(DocumentChunk.document_id)
    )
    chunk_counts = {doc_id: int(cnt) for doc_id, cnt in chunk_counts_res.all()}

    docs_by_kb: dict[UUID, list[dict]] = {k.id: [] for k in kbs}
    chunks_by_kb: dict[UUID, int] = {k.id: 0 for k in kbs}
    for d in docs:
        c_cnt = chunk_counts.get(d.id, 0)
        chunks_by_kb[d.knowledge_base_id] = chunks_by_kb.get(d.knowledge_base_id, 0) + c_cnt
        docs_by_kb.setdefault(d.knowledge_base_id, []).append(
            {
                "id": str(d.id),
                "filename": d.filename,
                "status": d.status,
                "chunks": c_cnt,
            }
        )

    return [
        KBOut(
            id=k.id,
            tenant_id=k.tenant_id,
            name=k.name,
            description=k.description,
            embedding_provider=k.embedding_provider,
            embedding_model=k.embedding_model,
            embedding_dimensions=k.embedding_dimensions,
            audience_role=k.audience_role,
            document_count=len(docs_by_kb.get(k.id, [])),
            chunk_count=chunks_by_kb.get(k.id, 0),
            documents=docs_by_kb.get(k.id, []),
            created_at=k.created_at,
        )
        for k in kbs
    ]


@router.post(
    "/knowledge-bases/{kb_id}/documents",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    kb_id: UUID,
    file: UploadFile = File(...),
    auth: AuthContext = Depends(require_permission("rag", "add")),
    db: AsyncSession = Depends(get_db),
) -> DocumentUploadResponse:
    assert auth.tenant is not None
    kb_res = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == auth.tenant.id
        )
    )
    kb = kb_res.scalar_one_or_none()
    if kb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="KnowledgeBase not found")

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty")
    if len(raw_bytes) > 20 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File exceeds 20 MB limit",
        )

    safe_name = Path(file.filename or "document.txt").name
    dest_path = storage_backend.save_document(
        tenant_id=auth.tenant.id, kb_id=kb.id, filename=safe_name, data=raw_bytes
    )

    import hashlib

    from sqlalchemy import func, update

    checksum = hashlib.sha256(raw_bytes).hexdigest()
    dup_res = await db.execute(
        select(Document).where(
            Document.tenant_id == auth.tenant.id,
            Document.knowledge_base_id == kb.id,
            Document.checksum == checksum,
            Document.status == "completed",
            Document.deleted_at.is_(None),
        ).limit(1)
    )
    existing_doc = dup_res.scalar_one_or_none()
    if existing_doc is not None:
        return DocumentUploadResponse(
            document_id=existing_doc.id,
            job_id=existing_doc.id,
            filename=existing_doc.filename,
            status=existing_doc.status,
        )

    prev_ver = int(
        (
            await db.execute(
                select(func.coalesce(func.max(Document.version), 0)).where(
                    Document.tenant_id == auth.tenant.id,
                    Document.knowledge_base_id == kb.id,
                    Document.filename == safe_name,
                )
            )
        ).scalar_one()
        or 0
    )

    # Supersede older versions of the same filename in this KB so stale chunks are excluded
    await db.execute(
        update(Document)
        .where(
            Document.tenant_id == auth.tenant.id,
            Document.knowledge_base_id == kb.id,
            Document.filename == safe_name,
            Document.status == "completed",
        )
        .values(status="superseded")
    )

    doc = Document(
        tenant_id=auth.tenant.id,
        knowledge_base_id=kb.id,
        filename=safe_name,
        content_type=file.content_type or "application/octet-stream",
        file_size_bytes=len(raw_bytes),
        storage_path=str(dest_path),
        status="pending",
        version=prev_ver + 1,
        checksum=checksum,
        source="upload",
        owner=auth.user.email,
        visibility="tenant",
    )
    db.add(doc)
    await db.flush()

    job = IngestionJob(
        tenant_id=auth.tenant.id,
        knowledge_base_id=kb.id,
        document_id=doc.id,
        status="pending",
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    job = await run_ingestion_job(db, job_id=job.id, file_bytes=raw_bytes)
    if job.status == "failed":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Document ingestion failed: {job.error_message}",
        )

    return DocumentUploadResponse(
        document_id=doc.id,
        job_id=job.id,
        filename=doc.filename,
        status=job.status,
        chunks_created=job.chunks_created,
    )


class IngestUrlRequest(BaseModel):
    url: str = Field(min_length=8, max_length=500)


@router.post(
    "/knowledge-bases/{kb_id}/ingest-url",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_website_url(
    kb_id: UUID,
    body: IngestUrlRequest,
    auth: AuthContext = Depends(require_permission("rag", "add")),
    db: AsyncSession = Depends(get_db),
) -> DocumentUploadResponse:
    """Fetch a public website URL (SSRF-validated), strip HTML, and ingest into the Knowledge Base."""
    import re

    import httpx
    from app.tools.ssrf import SSRFBlockedError, validate_outbound_url

    assert auth.tenant is not None
    kb_res = await db.execute(
        select(KnowledgeBase).where(KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == auth.tenant.id)
    )
    kb = kb_res.scalar_one_or_none()
    if kb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="KnowledgeBase not found")

    try:
        validate_outbound_url(body.url, allow_private_network=False)
    except SSRFBlockedError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
        resp = await client.get(body.url)
        resp.raise_for_status()
        raw_html = resp.text

    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="No text extracted from URL")

    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", body.url.replace("https://", "").replace("http://", ""))[:80] + ".txt"
    from sqlalchemy import update

    # Supersede older versions of the same filename in this KB so stale chunks are excluded
    await db.execute(
        update(Document)
        .where(
            Document.tenant_id == auth.tenant.id,
            Document.knowledge_base_id == kb.id,
            Document.filename == safe_name,
            Document.status == "completed",
        )
        .values(status="superseded")
    )

    import hashlib
    cleaned_bytes = cleaned.encode("utf-8")
    checksum = hashlib.sha256(cleaned_bytes).hexdigest()
    dup_url_doc = (
        await db.execute(
            select(Document).where(
                Document.tenant_id == auth.tenant.id,
                Document.knowledge_base_id == kb.id,
                Document.checksum == checksum,
                Document.status == "completed",
                Document.deleted_at.is_(None),
            ).limit(1)
        )
    ).scalar_one_or_none()
    if dup_url_doc is not None:
        return DocumentUploadResponse(
            document_id=dup_url_doc.id,
            job_id=dup_url_doc.id,
            filename=dup_url_doc.filename,
            status=dup_url_doc.status,
        )

    doc = Document(
        tenant_id=auth.tenant.id,
        knowledge_base_id=kb.id,
        filename=safe_name,
        content_type="text/plain",
        size_bytes=len(cleaned_bytes),
        checksum=checksum,
        source="url",
        status="pending",
    )
    db.add(doc)
    await db.flush()
    job = IngestionJob(
        tenant_id=auth.tenant.id,
        knowledge_base_id=kb.id,
        document_id=doc.id,
        status="pending",
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    job = await run_ingestion_job(db, job_id=job.id, file_bytes=cleaned.encode("utf-8"))
    if job.status == "failed":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"URL ingestion failed: {job.error_message}",
        )
    return DocumentUploadResponse(
        document_id=doc.id,
        job_id=job.id,
        filename=doc.filename,
        status=job.status,
        chunks_created=job.chunks_created,
    )


@router.post("/agents/{agent_id}/knowledge-bases/{kb_id}", status_code=status.HTTP_201_CREATED)
async def attach_kb_to_agent(
    agent_id: UUID,
    kb_id: UUID,
    auth: AuthContext = Depends(require_permission("rag", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    assert auth.tenant is not None
    agent_res = await db.execute(
        select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id)
    )
    if agent_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    kb_res = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == auth.tenant.id
        )
    )
    if kb_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="KnowledgeBase not found")

    existing = await db.execute(
        select(AgentKnowledgeBase).where(
            AgentKnowledgeBase.agent_id == agent_id,
            AgentKnowledgeBase.knowledge_base_id == kb_id,
        )
    )
    if existing.scalar_one_or_none() is None:
        db.add(
            AgentKnowledgeBase(
                tenant_id=auth.tenant.id,
                agent_id=agent_id,
                knowledge_base_id=kb_id,
            )
        )
        await db.commit()

    return {"status": "attached", "agent_id": str(agent_id), "knowledge_base_id": str(kb_id)}


@router.get("/agents/{agent_id}/knowledge-bases")
async def list_agent_knowledge_bases(
    agent_id: UUID,
    auth: AuthContext = Depends(require_permission("rag", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, str]]:
    """List knowledge bases attached to an agent."""
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(KnowledgeBase)
            .join(AgentKnowledgeBase, AgentKnowledgeBase.knowledge_base_id == KnowledgeBase.id)
            .where(
                AgentKnowledgeBase.agent_id == agent_id,
                AgentKnowledgeBase.tenant_id == auth.tenant.id,
            )
        )
    ).scalars().all()
    return [
        {"id": str(kb.id), "name": kb.name, "audience_role": kb.audience_role}
        for kb in rows
    ]


@router.delete("/agents/{agent_id}/knowledge-bases/{kb_id}")
async def detach_kb_from_agent(
    agent_id: UUID,
    kb_id: UUID,
    auth: AuthContext = Depends(require_permission("rag", "delete")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Detach a knowledge base from an agent."""
    assert auth.tenant is not None
    row = (
        await db.execute(
            select(AgentKnowledgeBase).where(
                AgentKnowledgeBase.agent_id == agent_id,
                AgentKnowledgeBase.knowledge_base_id == kb_id,
                AgentKnowledgeBase.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if row is not None:
        await db.delete(row)
        await db.commit()
    return {"status": "detached", "agent_id": str(agent_id), "knowledge_base_id": str(kb_id)}


@router.post("/knowledge-bases/{kb_id}/search", response_model=list[SearchHitOut])
async def search_knowledge_base(
    kb_id: UUID,
    body: SearchRequest,
    auth: AuthContext = Depends(require_permission("rag", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[SearchHitOut]:
    assert auth.tenant is not None
    kb_res = await db.execute(
        select(KnowledgeBase).where(
            KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == auth.tenant.id
        )
    )
    if kb_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="KnowledgeBase not found")

    hits = await hybrid_search(
        db,
        tenant_id=auth.tenant.id,
        knowledge_base_ids=[kb_id],
        query=body.query,
        top_k=body.top_k,
    )
    return [
        SearchHitOut(
            chunk_id=h.chunk_id,
            document_id=h.document_id,
            filename=h.filename,
            page_number=h.page_number,
            chunk_index=h.chunk_index,
            content=h.content,
            lexical_score=h.lexical_score,
            semantic_score=h.semantic_score,
            hybrid_score=h.hybrid_score,
        )
        for h in hits
    ]


@router.put("/knowledge-bases/{kb_id}", response_model=KBOut)
async def update_knowledge_base(
    kb_id: UUID,
    body: UpdateKBRequest,
    auth: AuthContext = Depends(require_permission("rag", "edit")),
    db: AsyncSession = Depends(get_db),
) -> KBOut:
    assert auth.tenant is not None
    kb = (
        await db.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == auth.tenant.id
            )
        )
    ).scalar_one_or_none()
    if kb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="KnowledgeBase not found")
    kb.name = body.name.strip()
    kb.description = body.description.strip()
    kb.audience_role = body.audience_role.strip() or "all"
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="kb.updated",
            target_type="knowledge_base",
            target_id=str(kb.id),
            details_json={"name": kb.name, "audience_role": kb.audience_role},
        )
    )
    await db.commit()
    await db.refresh(kb)
    return KBOut(
        id=kb.id,
        tenant_id=kb.tenant_id,
        name=kb.name,
        description=kb.description,
        embedding_provider=kb.embedding_provider,
        embedding_model=kb.embedding_model,
        embedding_dimensions=kb.embedding_dimensions,
        audience_role=kb.audience_role,
        created_at=kb.created_at,
    )


@router.delete("/knowledge-bases/{kb_id}")
async def delete_knowledge_base(
    kb_id: UUID,
    auth: AuthContext = Depends(require_permission("rag", "delete")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    assert auth.tenant is not None
    kb = (
        await db.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == auth.tenant.id
            )
        )
    ).scalar_one_or_none()
    if kb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="KnowledgeBase not found")
    await db.delete(kb)
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="kb.deleted",
            target_type="knowledge_base",
            target_id=str(kb_id),
            details_json={"name": kb.name},
        )
    )
    await db.commit()
    return {"deleted": True, "id": str(kb_id)}


@router.post("/knowledge-bases/{kb_id}/text", response_model=DocumentUploadResponse, status_code=status.HTTP_201_CREATED)
async def paste_text_to_kb(
    kb_id: UUID,
    body: PasteTextRequest,
    auth: AuthContext = Depends(require_permission("rag", "add")),
    db: AsyncSession = Depends(get_db),
) -> DocumentUploadResponse:
    """Ingest pasted FAQ / policy / product text directly into a RAG Knowledge Group."""
    assert auth.tenant is not None
    kb = (
        await db.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == auth.tenant.id
            )
        )
    ).scalar_one_or_none()
    if kb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="KnowledgeBase not found")

    import hashlib
    safe_title = "".join(c if c.isalnum() or c in "-_." else "_" for c in body.title.strip())[:80] or "snippet"
    filename = safe_title if safe_title.endswith(".txt") else f"{safe_title}.txt"
    paste_bytes = body.content.strip().encode("utf-8")
    checksum = hashlib.sha256(paste_bytes).hexdigest()
    dup_paste_doc = (
        await db.execute(
            select(Document).where(
                Document.tenant_id == auth.tenant.id,
                Document.knowledge_base_id == kb.id,
                Document.checksum == checksum,
                Document.status == "completed",
                Document.deleted_at.is_(None),
            ).limit(1)
        )
    ).scalar_one_or_none()
    if dup_paste_doc is not None:
        return DocumentUploadResponse(
            document_id=dup_paste_doc.id,
            job_id=dup_paste_doc.id,
            filename=dup_paste_doc.filename,
            status=dup_paste_doc.status,
        )

    doc = Document(
        tenant_id=auth.tenant.id,
        knowledge_base_id=kb.id,
        filename=filename,
        content_type="text/plain",
        storage_path=f"paste://{auth.tenant.slug}/{filename}",
        checksum=checksum,
        source="paste",
        status="pending",
    )
    db.add(doc)
    await db.flush()
    job = IngestionJob(
        tenant_id=auth.tenant.id,
        knowledge_base_id=kb.id,
        document_id=doc.id,
        status="queued",
    )
    db.add(job)
    await db.flush()
    await run_ingestion_job(db, job_id=job.id, file_bytes=body.content.strip().encode("utf-8"))
    await db.commit()
    await db.refresh(doc)
    await db.refresh(job)
    return DocumentUploadResponse(
        document_id=doc.id,
        job_id=job.id,
        filename=doc.filename,
        status=job.status,
        chunks_created=job.chunks_created,
    )


@router.get("/knowledge-bases/{kb_id}/documents/{doc_id}/chunks")
async def get_document_chunks(
    kb_id: UUID,
    doc_id: UUID,
    auth: AuthContext = Depends(require_permission("rag", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(DocumentChunk)
            .where(
                DocumentChunk.knowledge_base_id == kb_id,
                DocumentChunk.document_id == doc_id,
                DocumentChunk.tenant_id == auth.tenant.id,
            )
            .order_by(DocumentChunk.chunk_index)
        )
    ).scalars().all()
    return [
        {
            "id": str(c.id),
            "chunk_index": c.chunk_index,
            "page_number": c.page_number,
            "content": c.content,
        }
        for c in rows
    ]


@router.delete("/knowledge-bases/{kb_id}/documents/{doc_id}")
async def delete_document_from_kb(
    kb_id: UUID,
    doc_id: UUID,
    auth: AuthContext = Depends(require_permission("rag", "delete")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    assert auth.tenant is not None
    doc = (
        await db.execute(
            select(Document).where(
                Document.id == doc_id,
                Document.knowledge_base_id == kb_id,
                Document.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    await db.delete(doc)
    await db.commit()
    return {"deleted": True, "id": str(doc_id)}


async def _reindex_single_kb(
    db: AsyncSession,
    *,
    kb: KnowledgeBase,
    requested_provider: str,
    requested_model: str,
    chunk_size_words: int | None = None,
    overlap_words: int | None = None,
) -> tuple[int, str]:
    settings = get_settings()
    target_provider = requested_provider.strip().lower()
    if target_provider in {"", "auto"}:
        if settings.embedding_provider and settings.embedding_provider != "mock":
            target_provider = settings.embedding_provider
        elif settings.llm_api_key:
            target_provider = "openai"
        else:
            target_provider = "mock"

    embedder = get_embedding_provider(target_provider)
    chunks = (
        await db.execute(
            select(DocumentChunk).where(DocumentChunk.knowledge_base_id == kb.id)
        )
    ).scalars().all()
    if chunk_size_words is not None and chunks:
        from app.rag.chunker import chunk_pages
        from app.rag.extractor import ExtractedPage

        by_doc: dict[UUID, list[DocumentChunk]] = {}
        for ch in chunks:
            by_doc.setdefault(ch.document_id, []).append(ch)
        new_chunks: list[DocumentChunk] = []
        for doc_id, doc_chunks in by_doc.items():
            full_text = "\n\n".join(c.content for c in sorted(doc_chunks, key=lambda x: x.chunk_index))
            rechunked = chunk_pages(
                [ExtractedPage(page_number=1, text=full_text)],
                chunk_size_words=chunk_size_words,
                overlap_words=overlap_words if overlap_words is not None else 30,
            )
            for old_c in doc_chunks:
                await db.delete(old_c)
            for rc in rechunked:
                nc = DocumentChunk(
                    tenant_id=kb.tenant_id,
                    knowledge_base_id=kb.id,
                    document_id=doc_id,
                    chunk_index=rc.chunk_index,
                    page_number=rc.page_number,
                    section_title=rc.section_title,
                    paragraph_index=rc.paragraph_index,
                    content=rc.content,
                    token_count=rc.token_count,
                )
                db.add(nc)
                new_chunks.append(nc)
        chunks = new_chunks
    if chunks:
        vectors = await embedder.embed_texts(
            [c.content for c in chunks],
            model=requested_model,
            dimensions=kb.embedding_dimensions,
        )
        for c, v in zip(chunks, vectors, strict=True):
            c.embedding_vector = v
    kb.embedding_provider = target_provider
    kb.embedding_model = requested_model
    return len(chunks), target_provider


@router.post("/knowledge-bases/{kb_id}/reindex")
async def reindex_knowledge_base(
    kb_id: UUID,
    body: ReindexRequest,
    auth: AuthContext = Depends(require_permission("rag", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Upgrade a Knowledge Group's chunks to live embeddings (or re-index with selected provider)."""
    assert auth.tenant is not None
    kb = (
        await db.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == auth.tenant.id
            )
        )
    ).scalar_one_or_none()
    if kb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="KnowledgeBase not found")
    count, provider_used = await _reindex_single_kb(
        db, kb=kb, requested_provider=body.embedding_provider, requested_model=body.embedding_model
    )
    await db.commit()
    return {"knowledge_base_id": str(kb.id), "chunks_reindexed": count, "embedding_provider": provider_used}


@router.post("/knowledge-bases/reindex-all")
async def reindex_all_knowledge_bases(
    body: ReindexRequest,
    auth: AuthContext = Depends(require_permission("rag", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """1-click upgrade all tenant Knowledge Groups from mock to live embeddings when API key is configured."""
    assert auth.tenant is not None
    kbs = (
        await db.execute(select(KnowledgeBase).where(KnowledgeBase.tenant_id == auth.tenant.id))
    ).scalars().all()
    total_chunks = 0
    provider_used = "mock"
    for kb in kbs:
        cnt, provider_used = await _reindex_single_kb(
            db, kb=kb, requested_provider=body.embedding_provider, requested_model=body.embedding_model
        )
        total_chunks += cnt
    await db.commit()
    return {
        "knowledge_bases_updated": len(kbs),
        "chunks_reindexed": total_chunks,
        "embedding_provider": provider_used,
    }
