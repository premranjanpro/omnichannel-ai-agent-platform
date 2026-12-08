import asyncio
import json
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID

from app.admin.router import router as admin_router
from app.agents.router import router as agents_router
from app.ai_coach.router import router as ai_coach_router
from app.auth.router import router as auth_router
from app.autopilot.readiness_router import router as readiness_router
from app.autopilot.router import router as autopilot_router
from app.billing_cost.router import router as cost_ledger_router
from app.campaigns.router import router as campaigns_router
from app.channels.public.router import router as public_router
from app.channels.voice.router import router as voice_router
from app.channels.whatsapp.router import router as whatsapp_router
from app.commerce.router import router as commerce_router
from app.contacts.router import router as contacts_router
from app.conversations.router import router as conversations_router
from app.core.config import get_settings, validate_production_settings
from app.core.global_agent_templates import ensure_global_agent_templates, ensure_global_kb_and_flow_templates
from app.core.governance import extract_client_ip, mask_sensitive_payload
from app.core.industry_seed import ensure_5_industry_tenants
from app.core.redis_client import get_async_redis
from app.core.security import decode_access_token
from app.core.seed import ensure_demo_agent, ensure_superadmin
from app.customers.router import router as customers_router
from app.database.models import ApiRequestLog, Base
from app.database.session import AsyncSessionLocal, engine, get_db
from app.delegation.router import router as delegation_router
from app.email.router import router as email_config_router
from app.feedback.router import router as feedback_router
from app.files.router import router as files_router
from app.growth.router import router as growth_router
from app.heartbeats.router import router as heartbeats_router
from app.incidents.router import router as incidents_router
from app.integrations.router import router as integrations_router
from app.mcp.router import router as mcp_hub_router
from app.mcp.v2_router import router as mcp_v2_router
from app.models_registry.router import router as models_router
from app.ops.router import router as ops_router
from app.orchestration.router import router as orchestration_router
from app.payments.router import router as payments_router
from app.plugins.router import router as plugins_router
from app.rag.router import router as rag_router
from app.realtime.router import router as realtime_router
from app.roles.router import router as roles_router
from app.tenants.router import router as tenants_router
from app.tools.router import router as tools_router
from app.workflows.router import router as workflows_router
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def _agent_scheduler_loop() -> None:
    """Background scheduler checking time-windowed BG agents, timer heartbeats & recurring routines."""
    from app.database.models import Agent, AgentRoutine, AgentScheduleConfig
    from app.heartbeats.service import wake_agent
    from sqlalchemy import select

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
                # 4. Drain durable channel outbox, recover stuck workflows, run autonomous jobs & prune logs
                from app.channels.outbox import process_outbox_batch
                from app.core.redaction import prune_old_execution_logs
                from app.orchestration.autonomous_jobs import (
                    process_due_followups_and_feedback,
                    reopen_expired_broadcast_offers,
                )
                from app.workflows.recovery import recover_stuck_workflow_runs

                await process_outbox_batch(session, limit=25)
                await recover_stuck_workflow_runs(session, limit=10)
                await reopen_expired_broadcast_offers(session, limit=25)
                await process_due_followups_and_feedback(session, limit=25)
                await prune_old_execution_logs(session, retention_days=30)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            from app.core.correlation import log_structured_error

            log_structured_error("agent_scheduler_loop", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Best-effort superuser seed on startup + background agent scheduler."""
    validate_production_settings(get_settings())
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSessionLocal() as session:
            sa = await ensure_superadmin(session)
            await ensure_demo_agent(session, sa)
            await ensure_5_industry_tenants(session)
            await ensure_global_agent_templates(session)
            await ensure_global_kb_and_flow_templates(session)
            from app.core.role_catalog import ensure_global_role_templates

            await ensure_global_role_templates(session)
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
        from app.core.telemetry import trace_span

        cid = ensure_correlation_id(request.headers.get("x-correlation-id"))
        cid_token = set_correlation_id(cid)
        request.state.correlation_id = cid

        jwt_tenant_id: UUID | None = None
        jwt_user_id: UUID | None = None
        jwt_email = ""
        auth_hdr = request.headers.get("authorization", "")
        if auth_hdr.lower().startswith("bearer "):
            try:
                claims = decode_access_token(auth_hdr.split(" ", 1)[1].strip())
                if claims.get("sub"):
                    jwt_user_id = UUID(str(claims["sub"]))
                if claims.get("tenant_id"):
                    jwt_tenant_id = UUID(str(claims["tenant_id"]))
                jwt_email = str(claims.get("email") or "")
            except Exception:
                pass

        path = request.url.path
        with trace_span(
            "http.request",
            incoming_traceparent=request.headers.get("traceparent"),
            tenant_id=jwt_tenant_id,
            attributes={"http.method": request.method, "http.path": path[:200], "correlation_id": cid},
        ) as root_span:
            try:
                if not path.startswith("/api/v1/") or path.startswith("/api/v1/realtime"):
                    resp = await call_next(request)
                    resp.headers["X-Correlation-ID"] = cid
                    resp.headers["traceparent"] = root_span["traceparent"]
                    resp.headers["X-Trace-ID"] = root_span["trace_id"]
                    root_span["attributes"]["http.status_code"] = resp.status_code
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
                response.headers["traceparent"] = root_span["traceparent"]
                response.headers["X-Trace-ID"] = root_span["trace_id"]
                root_span["attributes"]["http.status_code"] = response.status_code
                if getattr(request.state, "audit_tenant_id", None):
                    root_span["tenant_id"] = str(request.state.audit_tenant_id)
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

        tenant_id = getattr(request.state, "audit_tenant_id", None) or jwt_tenant_id
        user_id = getattr(request.state, "audit_user_id", None) or jwt_user_id
        user_email = getattr(request.state, "audit_user_email", "") or jwt_email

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
                "scheduler": "running",
                "outbox_worker": "active",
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
    app.include_router(email_config_router)
    app.include_router(feedback_router)
    app.include_router(ai_coach_router)
    app.include_router(incidents_router)
    app.include_router(heartbeats_router)
    app.include_router(mcp_hub_router)
    app.include_router(mcp_v2_router)
    app.include_router(orchestration_router)
    app.include_router(autopilot_router)
    app.include_router(readiness_router)
    app.include_router(commerce_router)
    app.include_router(growth_router)

    return app


app = create_app()
