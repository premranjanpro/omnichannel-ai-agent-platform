"""Multi-Tenant Production MCP Server for AgentOS.

Exposes tenant-isolated RAG hybrid search (BM25 + pgvector HNSW), Knowledge Base
inspection, Agent listing, API Tool execution, CSV/PDF report generation, and
Quota telemetry over MCP Streamable HTTP.
"""

from typing import Any
from uuid import UUID

from mcp.server.mcpserver import MCPServer
from sqlalchemy import select

try:
    from .tenant_scope import get_session, require_active_tenant
except ImportError:
    from tenant_scope import get_session, require_active_tenant  # type: ignore[no-redef]

from app.core.storage import storage_backend  # noqa: E402
from app.database.models import (  # noqa: E402
    Agent,
    ApiTool,
    GeneratedFile,
    KnowledgeBase,
    TenantUsageQuota,
    ToolExecution,
)
from app.files.router import _render_minimal_pdf, _sign_download_token  # noqa: E402
from app.rag.retriever import hybrid_search  # noqa: E402

mcp_server = MCPServer("AgentOSMultiTenantMCP")


@mcp_server.tool()
async def list_tenant_agents(tenant_id: str) -> list[dict[str, Any]]:
    """List all active AI agents belonging to the given tenant_id."""
    async with get_session() as db:
        tenant = await require_active_tenant(db, tenant_id)
        res = await db.execute(
            select(Agent).where(Agent.tenant_id == tenant.id, Agent.status == "active")
        )
        return [
            {
                "id": str(a.id),
                "name": a.name,
                "slug": a.slug,
                "public_slug": a.public_slug,
                "industry": a.industry,
                "is_public": a.is_public,
            }
            for a in res.scalars().all()
        ]


@mcp_server.tool()
async def list_tenant_knowledge_bases(tenant_id: str) -> list[dict[str, Any]]:
    """List RAG knowledge bases and embedding models configured for a tenant."""
    async with get_session() as db:
        tenant = await require_active_tenant(db, tenant_id)
        res = await db.execute(select(KnowledgeBase).where(KnowledgeBase.tenant_id == tenant.id))
        return [
            {
                "id": str(kb.id),
                "name": kb.name,
                "embedding_provider": kb.embedding_provider,
                "embedding_model": kb.embedding_model,
                "embedding_dimensions": kb.embedding_dimensions,
            }
            for kb in res.scalars().all()
        ]


@mcp_server.tool()
async def rag_search_knowledge_base(
    tenant_id: str,
    knowledge_base_id: str,
    query: str,
    top_k: int = 4,
) -> list[dict[str, Any]]:
    """Run tenant-scoped hybrid RAG search (BM25 + pgvector HNSW + RRF) with citations."""
    async with get_session() as db:
        tenant = await require_active_tenant(db, tenant_id)
        kb_uuid = UUID(knowledge_base_id.strip())
        kb_res = await db.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.id == kb_uuid, KnowledgeBase.tenant_id == tenant.id
            )
        )
        if kb_res.scalar_one_or_none() is None:
            raise PermissionError("KnowledgeBase not found for tenant")

        hits = await hybrid_search(
            db,
            tenant_id=tenant.id,
            knowledge_base_ids=[kb_uuid],
            query=query,
            top_k=max(1, min(top_k, 12)),
        )
        return [
            {
                "filename": h.filename,
                "page_number": h.page_number,
                "chunk_index": h.chunk_index,
                "hybrid_score": h.hybrid_score,
                "lexical_score": h.lexical_score,
                "semantic_score": h.semantic_score,
                "content": h.content,
            }
            for h in hits
        ]


@mcp_server.tool()
async def list_tenant_tools(tenant_id: str) -> list[dict[str, Any]]:
    """List approved & pending API tools registered under this tenant."""
    async with get_session() as db:
        tenant = await require_active_tenant(db, tenant_id)
        res = await db.execute(select(ApiTool).where(ApiTool.tenant_id == tenant.id))
        return [
            {
                "id": str(t.id),
                "name": t.name,
                "method": t.http_method,
                "path": t.path,
                "status": t.status,
                "risk_level": t.risk_level,
            }
            for t in res.scalars().all()
        ]


@mcp_server.tool()
async def log_tenant_tool_check(
    tenant_id: str,
    tool_id: str,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify tool ownership & approval status before execution."""
    async with get_session() as db:
        tenant = await require_active_tenant(db, tenant_id)
        t_uuid = UUID(tool_id.strip())
        res = await db.execute(
            select(ApiTool).where(ApiTool.id == t_uuid, ApiTool.tenant_id == tenant.id)
        )
        tool = res.scalar_one_or_none()
        if tool is None:
            raise PermissionError("API tool not found for tenant")
        if tool.status != "approved":
            return {"allowed": False, "status": tool.status, "reason": "Requires admin approval"}

        exec_log = ToolExecution(
            tenant_id=tenant.id,
            api_tool_id=tool.id,
            request_payload=arguments or {},
            response_status=200,
            response_payload={"verified_by": "mcp_server"},
            status="verified",
        )
        db.add(exec_log)
        await db.commit()
        return {"allowed": True, "tool": tool.name, "method": tool.http_method, "path": tool.path}


@mcp_server.tool()
async def generate_tenant_pdf_report(
    tenant_id: str,
    filename: str,
    title: str,
    lines: list[str],
) -> dict[str, str]:
    """Generate a tenant-scoped PDF report and return a short-lived signed download URL."""
    async with get_session() as db:
        tenant = await require_active_tenant(db, tenant_id)
        raw_bytes = _render_minimal_pdf(title, lines)
        safe_name = filename if filename.endswith(".pdf") else f"{filename}.pdf"
        stored_path = storage_backend.save_document(
            tenant_id=tenant.id,
            kb_id=tenant.id,
            filename=f"mcp_{safe_name}",
            data=raw_bytes,
        )
        rec = GeneratedFile(
            tenant_id=tenant.id,
            filename=safe_name,
            content_type="application/pdf",
            storage_path=stored_path,
        )
        db.add(rec)
        await db.commit()
        await db.refresh(rec)
        token = _sign_download_token(file_id=rec.id, tenant_id=tenant.id)
        return {
            "file_id": str(rec.id),
            "filename": rec.filename,
            "download_url": f"/api/v1/files/download/{token}",
        }


@mcp_server.tool()
async def get_tenant_quota_status(tenant_id: str) -> dict[str, Any]:
    """Return active tenant plan and monthly token/voice quota limits."""
    async with get_session() as db:
        tenant = await require_active_tenant(db, tenant_id)
        q_res = await db.execute(
            select(TenantUsageQuota).where(TenantUsageQuota.tenant_id == tenant.id)
        )
        quota = q_res.scalar_one_or_none()
        return {
            "tenant_id": str(tenant.id),
            "tenant_slug": tenant.slug,
            "plan": tenant.plan,
            "monthly_token_limit": quota.monthly_token_limit if quota else 100000,
            "tokens_used": quota.tokens_used if quota else 0,
            "voice_minutes_limit": quota.voice_minutes_limit if quota else 60,
            "voice_minutes_used": quota.voice_minutes_used if quota else 0,
        }


if __name__ == "__main__":
    mcp_server.run(transport="streamable-http")
