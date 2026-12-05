import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
import json
import time
from uuid import UUID

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.router import router as admin_router
from app.agents.router import router as agents_router
from app.ai_coach.router import router as ai_coach_router
from app.auth.router import router as auth_router
from app.billing_cost.router import router as cost_ledger_router
from app.campaigns.router import router as campaigns_router
from app.channels.public.router import router as public_router
from app.channels.voice.router import router as voice_router
from app.channels.whatsapp.router import router as whatsapp_router
from app.contacts.router import router as contacts_router
from app.conversations.router import router as conversations_router
from app.customers.router import router as customers_router
from app.delegation.router import router as delegation_router
from app.core.config import get_settings, validate_production_settings
from app.core.governance import extract_client_ip, mask_sensitive_payload
from app.core.industry_seed import ensure_5_industry_tenants
from app.core.redis_client import get_async_redis
from app.core.security import decode_access_token
from app.core.seed import ensure_demo_agent, ensure_superadmin
from app.database.models import ApiRequestLog, Base
from app.database.session import AsyncSessionLocal, engine, get_db
from app.files.router import router as files_router
from app.heartbeats.router import router as heartbeats_router
from app.incidents.router import router as incidents_router
from app.integrations.router import router as integrations_router
from app.models_registry.router import router as models_router
from app.ops.router import router as ops_router
from app.payments.router import router as payments_router
from app.mcp.router import router as mcp_hub_router
from app.orchestration.router import router as orchestration_router
from app.plugins.router import router as plugins_router
from app.rag.router import router as rag_router
from app.realtime.router import router as realtime_router
from app.roles.router import router as roles_router
from app.tenants.router import router as tenants_router
from app.tools.router import router as tools_router
from app.workflows.router import router as workflows_router


async def _agent_scheduler_loop() -> None:
    """Background scheduler checking time-windowed BG agents, timer heartbeats & recurring routines."""
    from sqlalchemy import select
    from app.database.models import Agent, AgentRoutine, AgentScheduleConfig
    from app.heartbeats.service import wake_agent

    while True:
        try:
            await asyncio.sleep(60)
            ar = get_async_redis()
            if ar is not None:
                try:
                    acquired = await ar.set("agentos:scheduler:leader", "1", ex=55, nx=True)
                    if not acquired:
                        continue
                except Exception:
                    pass
            now = datetime.now()
            hhmm = now.strftime("%H:%M")
            async with AsyncSessionLocal() as session:
                from app.database.session import set_tenant_rls_context
                await set_tenant_rls_context(session, tenant_id=None, is_superadmin=True)
                cfgs = (await session.execute(select(AgentScheduleConfig))).scalars().all()
                for cfg in cfgs:
                    ag = await session.get(Agent, cfg.agent_id)
                    if ag is None or ag.status != "active":
                        continue

                    # 1. Optional Timer Heartbeat (independent of active window)
                    if cfg.heartbeat_interval_minutes > 0:
                        hb_gap = cfg.heartbeat_interval_minutes * 60
                        last = cfg.last_run_at if (cfg.last_run_at and cfg.last_run_at.tzinfo) else (
                            cfg.last_run_at.replace(tzinfo=UTC) if cfg.last_run_at else None
                        )
                        if last is None or (datetime.now(UTC) - last).total_seconds() >= hb_gap:
                            await wake_agent(session, agent=ag, trigger_type="heartbeat_timer")
                            continue

                    # 2. Time-Windowed Background Schedule
                    if cfg.bg_enabled:
                        in_window = cfg.active_start_time <= hhmm <= cfg.active_end_time
                        if not in_window:
                            if cfg.is_running:
                                cfg.is_running = False
                                await session.commit()
                            continue
                        min_gap_sec = 3600 if cfg.schedule_frequency == "hourly" else (
                            604800 if cfg.schedule_frequency == "weekly" else 86400
                        )
                        last = cfg.last_run_at if (cfg.last_run_at and cfg.last_run_at.tzinfo) else (
                            cfg.last_run_at.replace(tzinfo=UTC) if cfg.last_run_at else None
                        )
                        if last is None or (datetime.now(UTC) - last).total_seconds() >= min_gap_sec:
                            await wake_agent(session, agent=ag, trigger_type="scheduled")

                # 3. Recurring Agent Routines
                routines = (
                    await session.execute(select(AgentRoutine).where(AgentRoutine.is_active.is_(True)))
                ).scalars().all()
                for rt in routines:
                    last_r = rt.last_run_at if (rt.last_run_at and rt.last_run_at.tzinfo) else (
                        rt.last_run_at.replace(tzinfo=UTC) if rt.last_run_at else None
                    )
                    if last_r is None or (datetime.now(UTC) - last_r).total_seconds() >= rt.interval_minutes * 60:
                        ag = await session.get(Agent, rt.agent_id)
                        if ag is not None and ag.status == "active":
                            await wake_agent(session, agent=ag, trigger_type="routine", task_text=rt.task_prompt)
                            rt.last_run_at = datetime.now(UTC)
                            await session.commit()
        except asyncio.CancelledError:
            break
        except Exception:
            pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Best-effort superuser seed on startup + background agent scheduler."""
    validate_production_settings(get_settings())
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as session:
            try:
                for stmt in [
                    "ALTER TABLE tenant_control_configs ADD COLUMN IF NOT EXISTS default_public_role VARCHAR(64) NOT NULL DEFAULT 'customer'",
                    "ALTER TABLE ai_model_configs ADD COLUMN IF NOT EXISTS input_cost_per_1k_usd FLOAT NOT NULL DEFAULT 0.0005",
                    "ALTER TABLE ai_model_configs ADD COLUMN IF NOT EXISTS output_cost_per_1k_usd FLOAT NOT NULL DEFAULT 0.0015",
                    "ALTER TABLE agent_schedule_configs ADD COLUMN IF NOT EXISTS max_actions_per_run INTEGER NOT NULL DEFAULT 5",
                    "ALTER TABLE agent_schedule_configs ADD COLUMN IF NOT EXISTS daily_cost_cap_inr FLOAT NOT NULL DEFAULT 100.0",
                    "ALTER TABLE agent_schedule_configs ADD COLUMN IF NOT EXISTS allowed_tool_names_json JSON NOT NULL DEFAULT '[]'",
                    "ALTER TABLE agent_schedule_configs ADD COLUMN IF NOT EXISTS heartbeat_interval_minutes INTEGER NOT NULL DEFAULT 0",
                    "ALTER TABLE agent_schedule_configs ADD COLUMN IF NOT EXISTS runner_type VARCHAR(32) NOT NULL DEFAULT 'internal'",
                    "ALTER TABLE agent_schedule_configs ADD COLUMN IF NOT EXISTS external_webhook_url VARCHAR(500) NOT NULL DEFAULT ''",
                    "ALTER TABLE agent_schedule_configs ADD COLUMN IF NOT EXISTS external_secret VARCHAR(255) NOT NULL DEFAULT ''",
                    "ALTER TABLE api_connections ADD COLUMN IF NOT EXISTS auth_in VARCHAR(16) NOT NULL DEFAULT 'header'",
                    "ALTER TABLE api_connections ADD COLUMN IF NOT EXISTS vault_entry_id UUID",
                    "ALTER TABLE api_connections ADD COLUMN IF NOT EXISTS spec_version VARCHAR(64) NOT NULL DEFAULT '1.0.0'",
                    "ALTER TABLE api_connections ADD COLUMN IF NOT EXISTS security_schemes_json JSON NOT NULL DEFAULT '[]'",
                    "ALTER TABLE api_tools ADD COLUMN IF NOT EXISTS requires_confirmation BOOLEAN NOT NULL DEFAULT FALSE",
                    "ALTER TABLE api_tools ADD COLUMN IF NOT EXISTS response_mapping_json JSON NOT NULL DEFAULT '{}'",
                    "ALTER TABLE api_tools ADD COLUMN IF NOT EXISTS example_input_json JSON NOT NULL DEFAULT '{}'",
                    "ALTER TABLE api_tools ADD COLUMN IF NOT EXISTS example_output_json JSON NOT NULL DEFAULT '{}'",
                    "ALTER TABLE api_tools ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1",
                    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS vault_entry_id UUID",
                    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS discovered_resources_json JSON NOT NULL DEFAULT '[]'",
                    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS discovered_prompts_json JSON NOT NULL DEFAULT '[]'",
                    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS tool_policies_json JSON NOT NULL DEFAULT '{}'",
                    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS health_status VARCHAR(32) NOT NULL DEFAULT 'healthy'",
                    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS consecutive_failures INTEGER NOT NULL DEFAULT 0",
                    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS circuit_state VARCHAR(16) NOT NULL DEFAULT 'closed'",
                    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS avg_latency_ms INTEGER NOT NULL DEFAULT 0",
                    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS last_health_check_at TIMESTAMPTZ",
                    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS schema_version VARCHAR(64) NOT NULL DEFAULT '1'",
                ]:
                    await session.execute(text(stmt))
                await session.commit()
            except Exception:
                await session.rollback()
            sa = await ensure_superadmin(session)
            await ensure_demo_agent(session, sa)
            await ensure_5_industry_tenants(session)
    except Exception:
        # Allow app import / health checks even if DB is started separately
        pass
    scheduler_task = asyncio.create_task(_agent_scheduler_loop())
    yield
    scheduler_task.cancel()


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
        from app.core.correlation import ensure_correlation_id, reset_correlation_id, set_correlation_id

        cid = ensure_correlation_id(request.headers.get("x-correlation-id"))
        cid_token = set_correlation_id(cid)
        request.state.correlation_id = cid
        try:
            path = request.url.path
            if not path.startswith("/api/v1/") or path.startswith("/api/v1/realtime"):
                resp = await call_next(request)
                resp.headers["X-Correlation-ID"] = cid
                return resp

            start = time.perf_counter()
            raw_req = await request.body()
            req_json = None
            if raw_req:
                try:
                    req_json = mask_sensitive_payload(json.loads(raw_req.decode("utf-8", errors="ignore")))
                except Exception:
                    req_json = {"raw": raw_req.decode("utf-8", errors="ignore")[:300]}

            response = await call_next(request)
            response.headers["X-Correlation-ID"] = cid
            duration_ms = int((time.perf_counter() - start) * 1000)
        finally:
            reset_correlation_id(cid_token)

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

    @app.get("/health/ready", tags=["system"])
    async def health_ready(db: AsyncSession = Depends(get_db)) -> JSONResponse:
        from app.core.redis_client import get_async_redis

        db_ok = False
        redis_status = "unconfigured"
        try:
            await db.execute(text("SELECT 1"))
            db_ok = True
        except Exception:
            db_ok = False

        ar = get_async_redis()
        if ar is not None:
            try:
                await ar.ping()
                redis_status = "ok"
            except Exception:
                redis_status = "error"

        ready = db_ok and redis_status in {"ok", "unconfigured"}
        return JSONResponse(
            status_code=200 if ready else 503,
            content={
                "status": "ready" if ready else "degraded",
                "database": "ok" if db_ok else "error",
                "redis": redis_status,
            },
        )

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
    app.include_router(cost_ledger_router)
    app.include_router(delegation_router)
    app.include_router(ai_coach_router)
    app.include_router(incidents_router)
    app.include_router(heartbeats_router)
    app.include_router(mcp_hub_router)
    app.include_router(orchestration_router)

    return app


app = create_app()
