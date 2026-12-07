"""Multi-Tenant Production MCP Server for AgentOS.

Exposes tenant-isolated RAG hybrid search (BM25 + pgvector HNSW), Knowledge Base
inspection, Agent listing, API Tool execution, CSV/PDF report generation, and
Quota telemetry over MCP Streamable HTTP.
"""

import os
from typing import Any
from uuid import UUID

try:
    from mcp.server.fastmcp import FastMCP as _MCPServerClass
except ImportError:  # mcp 2.x renamed FastMCP -> MCPServer
    from mcp.server.mcpserver import MCPServer as _MCPServerClass
from sqlalchemy import select

try:
    from .tenant_scope import get_session, require_active_tenant
except ImportError:
    from tenant_scope import get_session, require_active_tenant  # type: ignore[no-redef]

from app.core.storage import storage_backend  # noqa: E402
from app.database.models import (  # noqa: E402
    Agent,
    ApiTool,
    AuditLog,
    GeneratedFile,
    KnowledgeBase,
    TenantUsageQuota,
    ToolExecution,
)
from app.files.router import _render_minimal_pdf, _sign_download_token  # noqa: E402
from app.rag.pipeline import RagPipelineConfig, run_rag_pipeline, sanitize_retrieved_content  # noqa: E402

mcp_server = _MCPServerClass("AgentOSMultiTenantMCP")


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
async def list_tenant_knowledge_bases(
    tenant_id: str,
    audience_role: str = "all",
) -> list[dict[str, Any]]:
    """List role-scoped RAG knowledge bases and embedding models configured for a tenant."""
    async with get_session() as db:
        tenant = await require_active_tenant(db, tenant_id)
        allowed_roles = ["all"] if audience_role == "all" else ["all", audience_role]
        res = await db.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.tenant_id == tenant.id,
                KnowledgeBase.audience_role.in_(allowed_roles),
            )
        )
        return [
            {
                "id": str(kb.id),
                "name": kb.name,
                "audience_role": kb.audience_role,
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
    audience_role: str = "all",
    top_k: int = 4,
    auth_token: str | None = None,
) -> list[dict[str, Any]]:
    """Run role-scoped RAG pipeline (calibrated confidence gate + injection sanitization + citations)."""
    async with get_session() as db:
        tenant = await require_active_tenant(db, tenant_id, auth_token=auth_token)
        kb_uuid = UUID(knowledge_base_id.strip())
        kb_res = await db.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.id == kb_uuid, KnowledgeBase.tenant_id == tenant.id
            )
        )
        kb = kb_res.scalar_one_or_none()
        if kb is None:
            raise PermissionError("KnowledgeBase not found for tenant")
        if kb.audience_role not in {"all", audience_role}:
            raise PermissionError(f"Role '{audience_role}' cannot access '{kb.audience_role}' knowledge base")

        pipe = await run_rag_pipeline(
            db,
            tenant_id=tenant.id,
            knowledge_base_ids=[kb_uuid],
            query=query,
            config=RagPipelineConfig(top_k=max(1, min(top_k, 12))),
        )
        if pipe.low_confidence:
            return []
        return [
            {
                "filename": h.filename,
                "page_number": h.page_number,
                "chunk_index": h.chunk_index,
                "hybrid_score": h.hybrid_score,
                "lexical_score": h.lexical_score,
                "semantic_score": h.semantic_score,
                "confidence": pipe.confidence,
                "content": sanitize_retrieved_content(h.content),
            }
            for h in pipe.hits
        ]


@mcp_server.tool()
async def capture_lead_tool(
    tenant_id: str,
    customer_name: str,
    contact_info: str,
    ai_score: str = "warm",
    summary: str = "",
) -> dict[str, Any]:
    """Capture a qualified lead directly into the tenant's LeadRecord CRM."""
    from app.database.models import LeadRecord

    async with get_session() as db:
        tenant = await require_active_tenant(db, tenant_id)
        lead = LeadRecord(
            tenant_id=tenant.id,
            customer_name=customer_name.strip(),
            contact_info=contact_info.strip(),
            ai_score=ai_score if ai_score in {"hot", "warm", "cold"} else "warm",
            ai_analysis_summary=summary.strip(),
            source_channel="mcp",
            status="new",
        )
        db.add(lead)
        await db.flush()
        db.add(
            AuditLog(
                tenant_id=tenant.id,
                action="mcp.lead_captured",
                target_type="lead_record",
                target_id=str(lead.id),
                details_json={"ai_score": lead.ai_score},
            )
        )
        await db.commit()
        await db.refresh(lead)
        return {"id": str(lead.id), "status": "captured", "ai_score": lead.ai_score}


@mcp_server.tool()
async def wake_specialist_agent_tool(
    tenant_id: str,
    agent_slug: str,
    task_text: str,
) -> dict[str, Any]:
    """Wake an internal specialist agent for assigned work (never for mentions alone)."""
    from app.heartbeats.service import wake_agent

    async with get_session() as db:
        tenant = await require_active_tenant(db, tenant_id)
        ag = (
            await db.execute(
                select(Agent).where(
                    Agent.tenant_id == tenant.id,
                    Agent.slug == agent_slug.strip(),
                    Agent.status == "active",
                )
            )
        ).scalar_one_or_none()
        if ag is None:
            return {"woken": False, "error": f"Agent '{agent_slug}' not found"}
        return await wake_agent(db, agent=ag, trigger_type="assigned_work", task_text=task_text)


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
            tool_id=tool.id,
            tool_name=tool.name,
            arguments_json=arguments or {},
            status="verified",
            response_summary="Verified by standalone MCP server",
            selection_reason="mcp_server_tool_check",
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


@mcp_server.resource("tenant://{tenant_id}/overview")
async def get_tenant_overview_resource(tenant_id: str) -> str:
    """MCP Resource primitive returning a concise JSON overview of the tenant's active agents & KBs."""
    import json

    async with get_session() as db:
        tenant = await require_active_tenant(db, tenant_id)
        agents = (
            await db.execute(select(Agent.name, Agent.slug).where(Agent.tenant_id == tenant.id, Agent.status == "active"))
        ).all()
        kbs = (
            await db.execute(select(KnowledgeBase.name, KnowledgeBase.audience_role).where(KnowledgeBase.tenant_id == tenant.id))
        ).all()
        return json.dumps(
            {
                "tenant_slug": tenant.slug,
                "industry": tenant.industry,
                "agents": [{"name": a[0], "slug": a[1]} for a in agents],
                "knowledge_bases": [{"name": k[0], "audience_role": k[1]} for k in kbs],
            }
        )


@mcp_server.prompt()
def customer_support_prompt(industry: str = "general", language: str = "en") -> str:
    """MCP Prompt primitive for grounded multi-tenant customer support."""
    return (
        f"You are a verified {industry} assistant (language={language}). "
        "Always check RAG knowledge bases before quoting prices or policies, "
        "ask for missing required booking parameters, and never fabricate facts."
    )


@mcp_server.tool()
async def read_business_resource_v2(
    api_key: str,
    uri: str = "business://brain",
) -> dict[str, Any]:
    """Read a self-describing MCP v2 resource (business://brain, business://records/schema, business://analytics/today)."""
    from app.mcp.universal_v2 import authenticate_tenant_api_key, read_mcp_resource

    async with get_session() as db:
        ctx = await authenticate_tenant_api_key(db, api_key)
        data = await read_mcp_resource(db, ctx, uri)
        await db.commit()
        return data


@mcp_server.tool()
async def call_universal_tool_v2(
    api_key: str,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute any Universal MCP v2 tool via central commerce/registry engine using a scoped TenantApiKey."""
    from app.mcp.universal_v2 import authenticate_tenant_api_key, call_mcp_tool

    async with get_session() as db:
        ctx = await authenticate_tenant_api_key(db, api_key)
        res = await call_mcp_tool(db, ctx, tool_name, arguments or {})
        await db.commit()
        return res


def build_authenticated_http_app():
    """Wrap MCP Streamable HTTP ASGI app with Bearer / X-MCP-Secret auth when MCP_SHARED_SECRET is set."""
    import hmac

    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import JSONResponse

    app = mcp_server.streamable_http_app()

    class _MCPAuthMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            expected = (os.getenv("MCP_SHARED_SECRET") or "").strip()
            if expected:
                auth_hdr = (request.headers.get("authorization") or "").strip()
                bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
                x_secret = (request.headers.get("x-mcp-secret") or "").strip()
                provided = bearer or x_secret
                if not provided or not hmac.compare_digest(provided, expected):
                    return JSONResponse({"detail": "Unauthorized MCP caller"}, status_code=401)
            return await call_next(request)

    app.add_middleware(_MCPAuthMiddleware)
    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        build_authenticated_http_app(),
        host=os.getenv("MCP_SERVER_HOST", "0.0.0.0"),
        port=int(os.getenv("MCP_SERVER_PORT", "8002")),
    )
