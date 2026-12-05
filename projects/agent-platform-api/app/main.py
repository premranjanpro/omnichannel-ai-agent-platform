from contextlib import asynccontextmanager
import json
import time
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from sqlalchemy import text

from app.admin.router import router as admin_router
from app.agents.router import router as agents_router
from app.auth.router import router as auth_router
from app.campaigns.router import router as campaigns_router
from app.channels.public.router import router as public_router
from app.channels.voice.router import router as voice_router
from app.channels.whatsapp.router import router as whatsapp_router
from app.contacts.router import router as contacts_router
from app.conversations.router import router as conversations_router
from app.customers.router import router as customers_router
from app.core.config import get_settings
from app.core.governance import extract_client_ip, mask_sensitive_payload
from app.core.industry_seed import ensure_5_industry_tenants
from app.core.security import decode_access_token
from app.core.seed import ensure_demo_agent, ensure_superadmin
from app.database.models import ApiRequestLog, Base
from app.database.session import AsyncSessionLocal, engine, get_db
from app.files.router import router as files_router
from app.integrations.router import router as integrations_router
from app.models_registry.router import router as models_router
from app.ops.router import router as ops_router
from app.payments.router import router as payments_router
from app.plugins.router import router as plugins_router
from app.rag.router import router as rag_router
from app.realtime.router import router as realtime_router
from app.roles.router import router as roles_router
from app.tenants.router import router as tenants_router
from app.tools.router import router as tools_router
from app.workflows.router import router as workflows_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Best-effort superuser seed on startup when database is reachable."""
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as session:
            try:
                await session.execute(
                    text(
                        "ALTER TABLE tenant_control_configs ADD COLUMN IF NOT EXISTS "
                        "default_public_role VARCHAR(64) NOT NULL DEFAULT 'customer'"
                    )
                )
                await session.commit()
            except Exception:
                await session.rollback()
            sa = await ensure_superadmin(session)
            await ensure_demo_agent(session, sa)
            await ensure_5_industry_tenants(session)
    except Exception:
        # Allow app import / health checks even if DB is started separately
        pass
    yield


def create_app() -> FastAPI:
    """Create and configure the Agent Platform FastAPI application."""
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.2.0",
        description="Multi-tenant omnichannel AI Agent SaaS control plane & runtime.",
        lifespan=lifespan,
    )

    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def api_request_audit_middleware(request: Request, call_next):
        path = request.url.path
        if not path.startswith("/api/v1/") or path.startswith("/api/v1/realtime"):
            return await call_next(request)

        start = time.perf_counter()
        raw_req = await request.body()
        req_json = None
        if raw_req:
            try:
                req_json = mask_sensitive_payload(json.loads(raw_req.decode("utf-8", errors="ignore")))
            except Exception:
                req_json = {"raw": raw_req.decode("utf-8", errors="ignore")[:300]}

        response = await call_next(request)
        duration_ms = int((time.perf_counter() - start) * 1000)

        # Avoid self-flooding when fetching report logs
        if request.method == "GET" and "/reports/" in path:
            return response

        resp_body_bytes = b""
        if hasattr(response, "body_iterator") and response.body_iterator is not None:
            chunks = []
            async for chunk in response.body_iterator:
                chunks.append(chunk)
            resp_body_bytes = b"".join(chunks)
            response = Response(
                content=resp_body_bytes,
                status_code=response.status_code,
                headers=dict(response.headers),
                media_type=response.media_type,
            )

        resp_json = None
        if resp_body_bytes:
            try:
                resp_json = mask_sensitive_payload(json.loads(resp_body_bytes.decode("utf-8", errors="ignore")))
            except Exception:
                resp_json = {"raw": resp_body_bytes.decode("utf-8", errors="ignore")[:300]}

        tenant_id = getattr(request.state, "audit_tenant_id", None)
        user_id = getattr(request.state, "audit_user_id", None)
        user_email = getattr(request.state, "audit_user_email", "")
        if user_id is None:
            auth_hdr = request.headers.get("authorization", "")
            if auth_hdr.lower().startswith("bearer "):
                try:
                    claims = decode_access_token(auth_hdr.split(" ", 1)[1].strip())
                    if claims.get("sub"):
                        user_id = UUID(str(claims["sub"]))
                    if claims.get("tenant_id"):
                        tenant_id = UUID(str(claims["tenant_id"]))
                    user_email = str(claims.get("email") or "")
                except Exception:
                    pass

        try:
            db_override = app.dependency_overrides.get(get_db)
            if db_override is not None:
                async for session in db_override():
                    session.add(
                        ApiRequestLog(
                            tenant_id=tenant_id,
                            actor_user_id=user_id,
                            actor_email=user_email,
                            method=request.method,
                            path=path[:500],
                            status_code=response.status_code,
                            ip_address=extract_client_ip(request),
                            duration_ms=duration_ms,
                            request_body_json=req_json,
                            response_body_json=resp_json,
                        )
                    )
                    await session.commit()
                    break
            else:
                async with AsyncSessionLocal() as session:
                    session.add(
                        ApiRequestLog(
                            tenant_id=tenant_id,
                            actor_user_id=user_id,
                            actor_email=user_email,
                            method=request.method,
                            path=path[:500],
                            status_code=response.status_code,
                            ip_address=extract_client_ip(request),
                            duration_ms=duration_ms,
                            request_body_json=req_json,
                            response_body_json=resp_json,
                        )
                    )
                    await session.commit()
        except Exception:
            pass

        return response

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "service": "agent-platform-api",
            "env": settings.app_env,
        }

    @app.get("/api/v1/info", tags=["system"])
    def platform_info() -> dict[str, str]:
        return {
            "name": settings.app_name,
            "version": "0.2.0",
            "llm_provider": settings.llm_provider,
            "embedding_provider": settings.embedding_provider,
        }

    app.include_router(auth_router)
    app.include_router(tenants_router)
    app.include_router(admin_router)
    app.include_router(agents_router)
    app.include_router(conversations_router)
    app.include_router(rag_router)
    app.include_router(tools_router)
    app.include_router(workflows_router)
    app.include_router(plugins_router)
    app.include_router(whatsapp_router)
    app.include_router(voice_router)
    app.include_router(public_router)
    app.include_router(ops_router)
    app.include_router(integrations_router)
    app.include_router(models_router)
    app.include_router(contacts_router)
    app.include_router(realtime_router)
    app.include_router(files_router)
    app.include_router(campaigns_router)
    app.include_router(customers_router)
    app.include_router(payments_router)
    app.include_router(roles_router)

    return app


app = create_app()
