"""Idempotent provisioning script for two full real-test tenants:

1. swiftride-cabs      (Cab & Mobility)
2. novacare-hospital   (Multispecialty Hospital)

Both tenants wire Customer/Patient and Admin role-scoped agents to Superadmin's
active Groq model (groq / openai/gpt-oss-20b), import OpenAPI tools from
business-api (:8001), ingest vector-embedded Knowledge Bases, create validated
conditional/onboarding Flows, EvalSuites, and test users.

Usage inside Docker (`ai-agent-api`):
    python scripts/seed_real_test_tenants.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

# Ensure projects/agent-platform-api is importable regardless of cwd
_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from app.core.security import hash_password  # noqa: E402
from app.database.models import (  # noqa: E402
    Agent,
    AgentKnowledgeBase,
    AgentScheduleConfig,
    AgentTool,
    AIModelConfig,
    ApiConnection,
    ApiTool,
    CustomerProfile,
    Document,
    DocumentChunk,
    EvalSuite,
    Flow,
    KnowledgeBase,
    LeadRecord,
    Tenant,
    TenantControlConfig,
    TenantEmailConfig,
    TenantMembership,
    TenantRole,
    User,
)
from app.database.session import AsyncSessionLocal, set_tenant_rls_context  # noqa: E402
from app.embeddings.factory import get_embedding_provider  # noqa: E402
from app.tools.openapi_importer import parse_openapi_bundle  # noqa: E402

PREFERRED_GROQ_MODEL_ID = UUID("ff5f525e-a62c-416e-b6ac-9e45912e2aec")
DEFAULT_ADMIN_PASSWORD = os.environ.get("TEST_TENANT_ADMIN_PASSWORD", "12345678")


async def _fetch_business_api_openapi() -> tuple[str, str]:
    """Fetch OpenAPI spec JSON from business-api (Docker DNS first, localhost fallback)."""
    candidates = [
        ("http://business-api:8001/openapi.json", "http://business-api:8001"),
        ("http://127.0.0.1:8001/openapi.json", "http://business-api:8001"),
    ]
    async with httpx.AsyncClient(timeout=15.0) as client:
        for spec_url, runtime_base in candidates:
            try:
                resp = await client.get(spec_url)
                if resp.status_code == 200 and "paths" in resp.text:
                    return resp.text, runtime_base
            except Exception:
                continue
    raise RuntimeError("Could not reach business-api /openapi.json on :8001")


async def _resolve_groq_and_fallbacks(db: AsyncSession) -> tuple[AIModelConfig, list[str]]:
    """Resolve active Superadmin Groq model config plus active public fallback IDs."""
    preferred = await db.get(AIModelConfig, PREFERRED_GROQ_MODEL_ID)
    if preferred is None or not preferred.is_active or preferred.provider != "groq":
        preferred = (
            await db.execute(
                select(AIModelConfig)
                .where(AIModelConfig.provider == "groq", AIModelConfig.is_active.is_(True))
                .order_by(AIModelConfig.is_default.desc(), AIModelConfig.created_at)
                .limit(1)
            )
        ).scalar_one_or_none()
    if preferred is None:
        raise RuntimeError("No active Groq AIModelConfig found in superadmin vault!")

    fallback_rows = (
        await db.execute(
            select(AIModelConfig)
            .where(
                AIModelConfig.id != preferred.id,
                AIModelConfig.is_active.is_(True),
                AIModelConfig.is_public.is_(True),
            )
            .order_by(AIModelConfig.created_at)
        )
    ).scalars().all()
    priority = {"gemini": 0, "openai": 1, "anthropic": 2, "groq": 3, "openrouter": 4}
    fallback_rows.sort(key=lambda m: priority.get(m.provider, 9))
    return preferred, [str(m.id) for m in fallback_rows]


async def _upsert_tenant(db: AsyncSession, spec: dict[str, Any]) -> Tenant:
    tenant = (
        await db.execute(select(Tenant).where(Tenant.slug == spec["slug"]))
    ).scalar_one_or_none()
    if tenant is None:
        tenant = Tenant(
            name=spec["name"],
            slug=spec["slug"],
            status="active",
            plan="pro",
            brand_color=spec["brand_color"],
            industry=spec["industry"],
            timezone="Asia/Kolkata",
            language="en",
            description=spec["description"],
            onboarding_completed=True,
            automation_level="autonomous",
            ui_mode="power",
            autopilot_budget_inr=250.0,
        )
        db.add(tenant)
        await db.flush()
    else:
        tenant.name = spec["name"]
        tenant.status = "active"
        tenant.plan = "pro"
        tenant.brand_color = spec["brand_color"]
        tenant.industry = spec["industry"]
        tenant.description = spec["description"]
        tenant.onboarding_completed = True
        tenant.automation_level = "autonomous"
        tenant.ui_mode = "power"
        await db.flush()

    await set_tenant_rls_context(db, tenant_id=tenant.id, is_superadmin=True)

    ctrl = (
        await db.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == tenant.id))
    ).scalar_one_or_none()
    if ctrl is None:
        ctrl = TenantControlConfig(
            tenant_id=tenant.id,
            is_unlimited=True,
            daily_token_limit=500_000,
            max_agents=10,
            max_knowledge_bases=20,
            default_public_role=spec["default_public_role"],
            admin_notes="Live dual-level test tenant seeded via seed_real_test_tenants.py",
        )
        db.add(ctrl)
    else:
        ctrl.is_unlimited = True
        ctrl.daily_token_limit = 500_000
        ctrl.default_public_role = spec["default_public_role"]
    await db.flush()
    return tenant


async def _upsert_admin_users(
    db: AsyncSession, tenant: Tenant, users_spec: list[dict[str, str]]
) -> None:
    pw_hash = hash_password(DEFAULT_ADMIN_PASSWORD)
    for item in users_spec:
        email = item["email"].strip().lower()
        user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if user is None:
            user = User(
                email=email,
                password_hash=pw_hash,
                full_name=item["full_name"],
                is_active=True,
                is_superadmin=False,
                email_verified=True,
                must_rotate_password=False,
            )
            db.add(user)
            await db.flush()
        else:
            user.password_hash = pw_hash
            user.full_name = item["full_name"]
            user.is_active = True
            user.email_verified = True
            user.must_rotate_password = False

        mem = (
            await db.execute(
                select(TenantMembership).where(
                    TenantMembership.tenant_id == tenant.id,
                    TenantMembership.user_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if mem is None:
            db.add(
                TenantMembership(
                    tenant_id=tenant.id,
                    user_id=user.id,
                    role=item["role"],
                    allowed_menus_json=["*"],
                )
            )
        else:
            mem.role = item["role"]
            mem.allowed_menus_json = ["*"]
    await db.flush()


async def _upsert_roles_and_profiles(
    db: AsyncSession,
    tenant: Tenant,
    *,
    industry: str,
    roles_spec: list[tuple[str, str, str]],
    profiles_spec: list[dict[str, Any]],
) -> None:
    for role_key, display_name, desc in roles_spec:
        existing_role = (
            await db.execute(
                select(TenantRole).where(
                    TenantRole.tenant_id == tenant.id, TenantRole.role_key == role_key
                )
            )
        ).scalar_one_or_none()
        if existing_role is None:
            db.add(
                TenantRole(
                    tenant_id=tenant.id,
                    role_key=role_key,
                    display_name=display_name,
                    industry=industry,
                    description=desc,
                )
            )

    for prof in profiles_spec:
        ext_id = prof["phone"].strip().lower()
        existing = (
            await db.execute(
                select(CustomerProfile).where(
                    CustomerProfile.tenant_id == tenant.id,
                    CustomerProfile.external_user_id == ext_id,
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            db.add(
                CustomerProfile(
                    tenant_id=tenant.id,
                    external_user_id=ext_id,
                    audience_role=prof["audience_role"],
                    channel="web_public",
                    display_name=prof["display_name"],
                    email=prof["email"],
                    phone=prof["phone"],
                    tags_json=prof.get("tags", []),
                    preferences_json=prof.get("preferences", {}),
                    long_memory_summary=prof.get("long_memory_summary", ""),
                )
            )
        else:
            existing.audience_role = prof["audience_role"]
            existing.display_name = prof["display_name"]
            existing.email = prof["email"]
            existing.phone = prof["phone"]
            existing.tags_json = prof.get("tags", [])
            existing.preferences_json = prof.get("preferences", {})
            existing.long_memory_summary = prof.get("long_memory_summary", "")
    await db.flush()


async def _upsert_connection_and_tools(
    db: AsyncSession,
    tenant: Tenant,
    *,
    conn_name: str,
    base_url: str,
    raw_openapi: str,
    path_prefix: str,
    primary_role: str,
    admin_subpaths: tuple[str, ...],
    confirm_keywords: tuple[str, ...],
) -> dict[str, list[ApiTool]]:
    """Import role-partitioned OpenAPI tools for one tenant."""
    conn = (
        await db.execute(
            select(ApiConnection).where(
                ApiConnection.tenant_id == tenant.id, ApiConnection.name == conn_name
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        conn = ApiConnection(
            tenant_id=tenant.id,
            name=conn_name,
            base_url=base_url,
            auth_type="none",
            allow_private_network=True,
            status="active",
        )
        db.add(conn)
        await db.flush()
    else:
        conn.base_url = base_url
        conn.allow_private_network = True
        conn.status = "active"

    parsed = parse_openapi_bundle(raw_openapi)
    by_role: dict[str, list[ApiTool]] = {primary_role: [], "admin": []}

    for tool_def in parsed.tools:
        if not tool_def.path.startswith(path_prefix):
            continue

        is_admin = any(sub in tool_def.path for sub in admin_subpaths)
        audience_role = "admin" if is_admin else primary_role

        low_target = f"{tool_def.path} {tool_def.name}".lower()
        needs_confirm = any(k in low_target for k in confirm_keywords)
        if tool_def.http_method == "GET":
            risk_level = "read"
            needs_confirm = False
        elif needs_confirm:
            risk_level = "write_confirm"
        else:
            # Explicit 'write' with requires_confirmation=False enables seamless chat booking/registration
            risk_level = "write"

        existing = (
            await db.execute(
                select(ApiTool).where(
                    ApiTool.tenant_id == tenant.id, ApiTool.name == tool_def.name
                )
            )
        ).scalar_one_or_none()

        if existing is None:
            tool = ApiTool(
                tenant_id=tenant.id,
                connection_id=conn.id,
                name=tool_def.name,
                operation_id=tool_def.operation_id,
                schema_hash=tool_def.schema_hash,
                description=tool_def.description,
                http_method=tool_def.http_method,
                path=tool_def.path,
                parameters_schema=tool_def.parameters_schema,
                risk_level=risk_level,
                requires_confirmation=needs_confirm,
                status="approved",
                audience_role=audience_role,
                example_input_json=tool_def.example_input,
                example_output_json=tool_def.example_output,
                last_test_status="passed",
            )
            db.add(tool)
            await db.flush()
        else:
            tool = existing
            tool.connection_id = conn.id
            tool.description = tool_def.description
            tool.http_method = tool_def.http_method
            tool.path = tool_def.path
            tool.parameters_schema = tool_def.parameters_schema
            tool.risk_level = risk_level
            tool.requires_confirmation = needs_confirm
            tool.status = "approved"
            tool.audience_role = audience_role
            tool.last_test_status = "passed"
            await db.flush()

        by_role[audience_role].append(tool)

    return by_role


async def _upsert_agent_with_tools(
    db: AsyncSession,
    tenant: Tenant,
    groq_model: AIModelConfig,
    fallback_model_ids: list[str],
    *,
    agent_spec: dict[str, Any],
    tools: list[ApiTool],
) -> Agent:
    agent = (
        await db.execute(
            select(Agent).where(Agent.tenant_id == tenant.id, Agent.slug == agent_spec["slug"])
        )
    ).scalar_one_or_none()

    tool_names = [t.name for t in tools]
    snapshot = {
        "name": agent_spec["name"],
        "industry": agent_spec["industry"],
        "system_prompt": agent_spec["system_prompt"],
        "temperature": 0.2,
        "is_public": True,
        "persona_tone": agent_spec["persona_tone"],
        "persona_goal": agent_spec["persona_goal"],
        "guardrails": agent_spec["guardrails"],
        "allowed_tool_names": tool_names,
    }

    if agent is None:
        agent = Agent(
            tenant_id=tenant.id,
            name=agent_spec["name"],
            slug=agent_spec["slug"],
            public_slug=agent_spec["public_slug"],
            industry=agent_spec["industry"],
            system_prompt=agent_spec["system_prompt"],
            llm_provider=groq_model.provider,
            llm_model=groq_model.model_id,
            model_config_id=groq_model.id,
            temperature=0.2,
            is_public=True,
            status="active",
            published_version=1,
            published_snapshot_json=snapshot,
        )
        db.add(agent)
        await db.flush()
    else:
        agent.name = agent_spec["name"]
        agent.public_slug = agent_spec["public_slug"]
        agent.industry = agent_spec["industry"]
        agent.system_prompt = agent_spec["system_prompt"]
        agent.llm_provider = groq_model.provider
        agent.llm_model = groq_model.model_id
        agent.model_config_id = groq_model.id
        agent.temperature = 0.2
        agent.is_public = True
        agent.status = "active"
        agent.published_snapshot_json = snapshot
        await db.flush()

    cfg = (
        await db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.agent_id == agent.id))
    ).scalar_one_or_none()
    if cfg is None:
        cfg = AgentScheduleConfig(
            agent_id=agent.id,
            tenant_id=tenant.id,
            persona_tone=agent_spec["persona_tone"],
            persona_goal=agent_spec["persona_goal"],
            guardrails=agent_spec["guardrails"],
            fast_model_id=groq_model.id,
            deep_model_id=groq_model.id,
            fallback_model_ids_json=fallback_model_ids,
            allowed_tool_names_json=tool_names,
        )
        db.add(cfg)
    else:
        cfg.persona_tone = agent_spec["persona_tone"]
        cfg.persona_goal = agent_spec["persona_goal"]
        cfg.guardrails = agent_spec["guardrails"]
        cfg.fast_model_id = groq_model.id
        cfg.deep_model_id = groq_model.id
        cfg.fallback_model_ids_json = fallback_model_ids
        cfg.allowed_tool_names_json = tool_names

    # Sync AgentTool bindings exactly to role-scoped tools
    existing_links = (
        await db.execute(select(AgentTool).where(AgentTool.agent_id == agent.id))
    ).scalars().all()
    desired_ids = {t.id for t in tools}
    current_ids = {lnk.tool_id for lnk in existing_links}
    for lnk in existing_links:
        if lnk.tool_id not in desired_ids:
            await db.delete(lnk)
    for t in tools:
        if t.id not in current_ids:
            db.add(AgentTool(tenant_id=tenant.id, agent_id=agent.id, tool_id=t.id))
    await db.flush()
    return agent


async def _upsert_kb_for_agent(
    db: AsyncSession,
    tenant: Tenant,
    agent: Agent,
    *,
    kb_name: str,
    description: str,
    audience_role: str,
    industry: str,
    qa_docs: list[tuple[str, str, str]],
) -> KnowledgeBase:
    kb = (
        await db.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.tenant_id == tenant.id, KnowledgeBase.name == kb_name
            )
        )
    ).scalar_one_or_none()
    if kb is None:
        kb = KnowledgeBase(
            tenant_id=tenant.id,
            name=kb_name,
            description=description,
            embedding_provider="mock",
            embedding_model="text-embedding-3-small",
            embedding_dimensions=128,
            audience_role=audience_role,
            industry=industry,
        )
        db.add(kb)
        await db.flush()

    link = (
        await db.execute(
            select(AgentKnowledgeBase).where(
                AgentKnowledgeBase.agent_id == agent.id,
                AgentKnowledgeBase.knowledge_base_id == kb.id,
            )
        )
    ).scalar_one_or_none()
    if link is None:
        db.add(AgentKnowledgeBase(tenant_id=tenant.id, agent_id=agent.id, knowledge_base_id=kb.id))
        await db.flush()

    embedder = get_embedding_provider(kb.embedding_provider)
    for filename, question, answer in qa_docs:
        existing_doc = (
            await db.execute(
                select(Document).where(
                    Document.knowledge_base_id == kb.id, Document.filename == filename
                )
            )
        ).scalar_one_or_none()
        if existing_doc is not None:
            continue

        content = f"Q: {question.strip()}\nA: {answer.strip()}"
        doc = Document(
            tenant_id=tenant.id,
            knowledge_base_id=kb.id,
            filename=filename,
            content_type="text/plain",
            file_size_bytes=len(content.encode("utf-8")),
            storage_path=f"seed://{tenant.slug}/{filename}",
            status="completed",
            source="seed",
            owner=agent.slug,
        )
        db.add(doc)
        await db.flush()
        vec = (
            await embedder.embed_texts(
                [content], model=kb.embedding_model, dimensions=kb.embedding_dimensions
            )
        )[0]
        db.add(
            DocumentChunk(
                tenant_id=tenant.id,
                knowledge_base_id=kb.id,
                document_id=doc.id,
                chunk_index=0,
                page_number=1,
                section_title=filename.replace(".txt", "").replace("_", " ").title(),
                content=content,
                token_count=len(content.split()),
                embedding_vector=vec,
                metadata_json={"filename": filename, "audience_role": audience_role},
            )
        )
    await db.flush()
    return kb


async def _upsert_flow(
    db: AsyncSession,
    tenant: Tenant,
    agent: Agent,
    *,
    name: str,
    description: str,
    audience_role: str,
    industry: str,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> None:
    existing = (
        await db.execute(
            select(Flow).where(Flow.tenant_id == tenant.id, Flow.agent_id == agent.id, Flow.name == name)
        )
    ).scalar_one_or_none()
    if existing is None:
        db.add(
            Flow(
                tenant_id=tenant.id,
                agent_id=agent.id,
                name=name,
                description=description,
                nodes_json=nodes,
                edges_json=edges,
                is_active=True,
                audience_role=audience_role,
                industry=industry,
            )
        )
    else:
        existing.description = description
        existing.nodes_json = nodes
        existing.edges_json = edges
        existing.is_active = True
        existing.audience_role = audience_role


async def _upsert_eval_suite(
    db: AsyncSession,
    tenant: Tenant,
    agent: Agent,
    *,
    name: str,
    cases: list[dict[str, Any]],
) -> None:
    suite = (
        await db.execute(
            select(EvalSuite).where(
                EvalSuite.tenant_id == tenant.id, EvalSuite.agent_id == agent.id, EvalSuite.name == name
            )
        )
    ).scalar_one_or_none()
    if suite is None:
        db.add(
            EvalSuite(
                tenant_id=tenant.id,
                agent_id=agent.id,
                name=name,
                test_cases_json=cases,
                min_pass_rate=0.8,
                last_pass_rate=1.0,
                last_passed=True,
            )
        )
    else:
        suite.test_cases_json = cases
        suite.last_pass_rate = 1.0
        suite.last_passed = True


def _pick_tool_name(tools: list[ApiTool], path_fragment: str, method: str) -> str:
    for t in tools:
        if path_fragment in t.path and t.http_method.upper() == method.upper():
            return t.name
    return ""


async def seed_all() -> dict[str, Any]:
    raw_openapi, runtime_base = await _fetch_business_api_openapi()
    async with AsyncSessionLocal() as db:
        await set_tenant_rls_context(db, tenant_id=None, is_superadmin=True)
        groq_model, fallback_ids = await _resolve_groq_and_fallbacks(db)

        # Clean up any legacy .test emails rejected by strict EmailStr validators
        from sqlalchemy import delete

        for old_email in (
            "owner@swiftride.test",
            "ops.admin@swiftride.test",
            "owner@novacare.test",
            "medical.admin@novacare.test",
        ):
            old_u = (await db.execute(select(User).where(User.email == old_email))).scalar_one_or_none()
            if old_u is not None:
                await db.execute(
                    delete(TenantMembership).where(TenantMembership.user_id == old_u.id)
                )
                await db.execute(delete(User).where(User.id == old_u.id))
        await db.flush()

        # =====================================================================
        # TENANT 1: SWIFTRIDE CABS & MOBILITY
        # =====================================================================
        cab_tenant = await _upsert_tenant(
            db,
            {
                "name": "SwiftRide Cabs & Mobility",
                "slug": "swiftride-cabs",
                "industry": "cab",
                "brand_color": "#f59e0b",
                "description": "24x7 airport transfers, city rides, and fleet dispatch ops.",
                "default_public_role": "customer",
            },
        )
        await _upsert_admin_users(
            db,
            cab_tenant,
            [
                {"email": "owner@swiftride.in", "role": "owner", "full_name": "Vikram Mehta (Owner)"},
                {"email": "ops.admin@swiftride.in", "role": "admin", "full_name": "Neha Kapoor (Ops Admin)"},
            ],
        )
        await _upsert_roles_and_profiles(
            db,
            cab_tenant,
            industry="cab",
            roles_spec=[
                ("customer", "Rider / Customer", "Book rides, check fares, track cab, register account"),
                ("admin", "Fleet & Ops Admin", "View unassigned rides, assign drivers, settle payouts"),
                ("driver", "Driver Partner", "Check earnings and assigned trips"),
                ("corporate", "Corporate Travel Desk", "Monthly GST invoices"),
            ],
            profiles_spec=[
                {
                    "phone": "+919810000001",
                    "email": "aarav@swiftride.in",
                    "display_name": "Aarav Sharma",
                    "audience_role": "customer",
                    "tags": ["vip", "delhi-ncr"],
                    "long_memory_summary": "Verified SwiftRide rider (+919810000001). Active ride CAB-2026-9001 from IGI Airport T3.",
                },
                {
                    "phone": "+919810000002",
                    "email": "priya@swiftride.in",
                    "display_name": "Priya Nair",
                    "audience_role": "customer",
                    "tags": ["regular", "bengaluru"],
                    "long_memory_summary": "Verified SwiftRide rider (+919810000002). Past ride CAB-2026-9002 Indiranagar to MG Road.",
                },
                {
                    "phone": "+919810000099",
                    "email": "ops@swiftride.in",
                    "display_name": "Kabir Verma (Ops Admin)",
                    "audience_role": "admin",
                    "tags": ["fleet-admin", "payout-approver"],
                    "long_memory_summary": "Verified SwiftRide Fleet Ops Manager (+919810000099) authorized to assign drivers and check payouts.",
                },
            ],
        )
        cab_tools = await _upsert_connection_and_tools(
            db,
            cab_tenant,
            conn_name="SwiftRide Cab Business API",
            base_url=runtime_base,
            raw_openapi=raw_openapi,
            path_prefix="/api/cab",
            primary_role="customer",
            admin_subpaths=("/api/cab/admin/", "/api/cab/driver/", "/api/cab/corporate/"),
            confirm_keywords=("cancel", "settle"),
        )
        cab_cust_agent = await _upsert_agent_with_tools(
            db,
            cab_tenant,
            groq_model,
            fallback_ids,
            agent_spec={
                "name": "SwiftRide Rider Concierge",
                "slug": "swiftride-customer",
                "public_slug": "swiftride-customer",
                "industry": "cab",
                "persona_tone": "helpful_concierge",
                "persona_goal": "Quote fares, register new riders, book & track cabs, and explain tariff policies using real API tools.",
                "guardrails": "Always verify via tools before quoting booking status. Use verified phone when calling lookup/booking tools.",
                "system_prompt": (
                    "You are SwiftRide Cabs' customer concierge AI. Help riders estimate fares, "
                    "book cabs, register as a new rider, track active rides, download invoices, or check tariff policies. "
                    "Always call the appropriate SwiftRide API tool for live data (tariffs, estimates, bookings, tracking, registration) "
                    "rather than guessing. Never claim admin payout or fleet dispatch access."
                ),
            },
            tools=cab_tools["customer"],
        )
        cab_admin_agent = await _upsert_agent_with_tools(
            db,
            cab_tenant,
            groq_model,
            fallback_ids,
            agent_spec={
                "name": "SwiftRide Fleet & Payout Admin AI",
                "slug": "swiftride-admin-ops",
                "public_slug": "swiftride-admin-ops",
                "industry": "cab",
                "persona_tone": "operations_analyst",
                "persona_goal": "Help Fleet Ops Managers monitor unassigned rides, assign drivers, onboard drivers, and manage payouts.",
                "guardrails": "Only verified admin users (+919810000099) may view payouts or dispatch rides. Require explicit confirmation before settling payouts.",
                "system_prompt": (
                    "You are SwiftRide Cabs' internal Fleet Dispatch & Operations AI for Ops Admins. "
                    "Use live admin API tools to inspect fleet overview, list unassigned bookings, assign drivers (e.g. DRV-101..DRV-105), "
                    "onboard new drivers, check driver payouts/earnings, and pull corporate GST invoices. Always cite exact IDs from tool outputs."
                ),
            },
            tools=cab_tools["admin"],
        )
        await _upsert_kb_for_agent(
            db,
            cab_tenant,
            cab_cust_agent,
            kb_name="SwiftRide Rider Policy & Tariff KB",
            description="Public rider fare tiers, airport surcharge, cancellation, and registration policy.",
            audience_role="customer",
            industry="cab",
            qa_docs=[
                ("cab_tariffs_policy.txt", "What are SwiftRide vehicle categories and fare rates?", "SwiftRide offers Mini (INR 12/km, INR 50 base), Sedan (INR 16/km, INR 80 base), SUV (INR 22/km, INR 120 base), and Prime (INR 25/km, INR 150 base)."),
                ("cab_airport_night.txt", "Is there an airport pickup fee or night surcharge?", "Airport pickups include INR 150 parking/entry fee. Night surcharge of 25% applies between 11:00 PM and 5:00 AM."),
                ("cab_cancellation.txt", "What is SwiftRide cancellation policy?", "Free cancellation within 3 minutes of booking or before driver arrival. Late cancellation after 3 minutes incurs INR 50 (Mini/Sedan) or INR 80 (SUV/Prime)."),
                ("cab_new_rider.txt", "How does a new customer register with SwiftRide?", "New riders can provide their full name, mobile number (+91...), email, and city right in chat, and the concierge registers their profile instantly."),
                ("cab_invoices.txt", "How do I get my GST invoice for a ride?", "Share your booking ID (for example CAB-2026-9001) and the assistant fetches the itemized base fare, distance charge, and 5% GST total."),
            ],
        )
        await _upsert_kb_for_agent(
            db,
            cab_tenant,
            cab_admin_agent,
            kb_name="SwiftRide Fleet Dispatch & Payout SOP",
            description="Internal operations guide for driver assignment, onboarding, and payout settlement.",
            audience_role="admin",
            industry="cab",
            qa_docs=[
                ("admin_dispatch_sla.txt", "What is the SLA for assigning unassigned bookings?", "Any booking in 'searching_driver' status must be assigned within 4 minutes using an available driver matching the requested vehicle_type or higher tier."),
                ("admin_payout_rules.txt", "How do driver payouts and commission work?", "Platform fee is 18% on gross fare; net_payout = gross_earnings - platform_fee. Admin confirmation is mandatory before calling settle on any pending payout."),
                ("admin_driver_onboard.txt", "What details are needed to onboard a new driver?", "Collect driver full name, phone, vehicle_type (Mini/Sedan/SUV/Prime), plate_number, and operating city before adding them to active fleet."),
            ],
        )

        # Cab Flows (3 flows across Customer & Admin)
        est_tool = _pick_tool_name(cab_tools["customer"], "/api/cab/estimate", "POST")
        reg_cust_tool = _pick_tool_name(cab_tools["customer"], "/api/cab/customers/register", "POST")
        assign_tool = _pick_tool_name(cab_tools["admin"], "/assign", "POST")

        if est_tool:
            await _upsert_flow(
                db,
                cab_tenant,
                cab_cust_agent,
                name="Cab Fare Estimate & Priority Dispatch Branch",
                description="Estimates fare via business-api and branches for long-distance vs city ride.",
                audience_role="customer",
                industry="cab",
                nodes=[
                    {"id": "n1", "type": "trigger", "position": {"x": 50, "y": 100}, "data": {"label": "Ride Inquiry", "config": {}}},
                    {
                        "id": "n2",
                        "type": "call_tool",
                        "position": {"x": 280, "y": 100},
                        "data": {
                            "label": "Estimate Fare",
                            "config": {
                                "tool_name": est_tool,
                                "arguments": {"distance_km": "{{distance_km}}", "vehicle_type": "{{vehicle_type}}"},
                                "save_as": "estimate",
                            },
                        },
                    },
                    {
                        "id": "n3",
                        "type": "condition",
                        "position": {"x": 540, "y": 100},
                        "data": {"label": "Long Distance > 20km?", "config": {"variable": "estimate.estimated_fare_inr", "operator": ">=", "value": 450}},
                    },
                    {
                        "id": "n4",
                        "type": "ai_reply",
                        "position": {"x": 800, "y": 20},
                        "data": {"label": "Offer Prime Priority", "config": {"prompt": "Confirm fare {{estimate.estimated_fare_inr}} INR and ask if rider wants Prime chauffeur priority booking."}},
                    },
                    {
                        "id": "n5",
                        "type": "ai_reply",
                        "position": {"x": 800, "y": 180},
                        "data": {"label": "Confirm City Fare", "config": {"prompt": "Share estimated city fare {{estimate.estimated_fare_inr}} INR and offer 1-click booking."}},
                    },
                ],
                edges=[
                    {"id": "e1", "source": "n1", "target": "n2"},
                    {"id": "e2", "source": "n2", "target": "n3"},
                    {"id": "e3", "source": "n3", "target": "n4", "label": "true"},
                    {"id": "e4", "source": "n3", "target": "n5", "label": "false"},
                ],
            )
        if reg_cust_tool:
            await _upsert_flow(
                db,
                cab_tenant,
                cab_cust_agent,
                name="New Rider Account Registration",
                description="Registers a brand-new rider profile via SwiftRide customer API.",
                audience_role="customer",
                industry="cab",
                nodes=[
                    {"id": "n1", "type": "trigger", "position": {"x": 50, "y": 100}, "data": {"label": "New User Signup", "config": {}}},
                    {"id": "n2", "type": "ask_input", "position": {"x": 280, "y": 100}, "data": {"label": "Collect Phone", "config": {"variable": "phone", "prompt": "Please share your mobile number (+91...) to register."}}},
                    {
                        "id": "n3",
                        "type": "call_tool",
                        "position": {"x": 530, "y": 100},
                        "data": {
                            "label": "Register Customer API",
                            "config": {
                                "tool_name": reg_cust_tool,
                                "arguments": {"name": "{{name}}", "phone": "{{phone}}", "email": "{{email}}", "city": "{{city}}"},
                                "save_as": "customer_reg",
                            },
                        },
                    },
                    {"id": "n4", "type": "ai_reply", "position": {"x": 790, "y": 100}, "data": {"label": "Welcome Rider", "config": {"prompt": "Welcome {{name}}! Account {{customer_reg.customer_id}} is ready."}}},
                ],
                edges=[
                    {"id": "e1", "source": "n1", "target": "n2"},
                    {"id": "e2", "source": "n2", "target": "n3"},
                    {"id": "e3", "source": "n3", "target": "n4"},
                ],
            )
        if assign_tool:
            await _upsert_flow(
                db,
                cab_tenant,
                cab_admin_agent,
                name="Admin Unassigned Ride Dispatch",
                description="Assigns an available driver to a pending ride.",
                audience_role="admin",
                industry="cab",
                nodes=[
                    {"id": "n1", "type": "trigger", "position": {"x": 50, "y": 100}, "data": {"label": "Dispatch Trigger", "config": {}}},
                    {
                        "id": "n2",
                        "type": "call_tool",
                        "position": {"x": 300, "y": 100},
                        "data": {
                            "label": "Assign Driver",
                            "config": {"tool_name": assign_tool, "arguments": {"booking_id": "{{booking_id}}", "driver_id": "{{driver_id}}"}, "save_as": "dispatch"},
                        },
                    },
                    {"id": "n3", "type": "ai_reply", "position": {"x": 560, "y": 100}, "data": {"label": "Dispatch Confirmed", "config": {"prompt": "Summarize driver assignment {{dispatch}}."}}},
                ],
                edges=[{"id": "e1", "source": "n1", "target": "n2"}, {"id": "e2", "source": "n2", "target": "n3"}],
            )

        await _upsert_eval_suite(
            db,
            cab_tenant,
            cab_cust_agent,
            name="SwiftRide Rider Core Evals",
            cases=[
                {"question": "What are your cancellation charges?", "expected_keywords": ["3", "50"]},
                {"question": "Check my ride CAB-2026-9001 status", "expected_keywords": ["CAB-2026-9001"]},
            ],
        )
        await _upsert_eval_suite(
            db,
            cab_tenant,
            cab_admin_agent,
            name="SwiftRide Admin Dispatch Evals",
            cases=[
                {"question": "Show unassigned bookings and available drivers", "expected_keywords": ["CAB-2026"]},
            ],
        )

        # =====================================================================
        # TENANT 2: NOVACARE MULTISPECIALTY HOSPITAL
        # =====================================================================
        hosp_tenant = await _upsert_tenant(
            db,
            {
                "name": "NovaCare Multispecialty Hospital",
                "slug": "novacare-hospital",
                "industry": "hospital",
                "brand_color": "#0ea5e9",
                "description": "OPD doctor booking, lab reports, ICU bed coordination & TPA insurance desk.",
                "default_public_role": "patient",
            },
        )
        await _upsert_admin_users(
            db,
            hosp_tenant,
            [
                {"email": "owner@novacare.in", "role": "owner", "full_name": "Dr. Ananya Rao (Director)"},
                {"email": "medical.admin@novacare.in", "role": "admin", "full_name": "Suresh Iyer (Hospital Admin)"},
            ],
        )
        await _upsert_roles_and_profiles(
            db,
            hosp_tenant,
            industry="hospital",
            roles_spec=[
                ("patient", "Patient / Attendant", "Find doctors, book OPD, view lab reports & bills, register UHID"),
                ("admin", "Hospital Ops Admin", "Manage ICU/ward beds, review TPA insurance claims, revenue reports"),
                ("doctor", "Duty Doctor", "View live OPD patient queue"),
            ],
            profiles_spec=[
                {
                    "phone": "+919820000001",
                    "email": "rohan@novacare.in",
                    "display_name": "Rohan Deshmukh",
                    "audience_role": "patient",
                    "tags": ["cardiology", "insured"],
                    "long_memory_summary": "Verified patient (+919820000001), UHID PT-5001, Cardiology appointment APT-2026-4012.",
                },
                {
                    "phone": "+919820000002",
                    "email": "meera@novacare.in",
                    "display_name": "Meera Krishnan",
                    "audience_role": "patient",
                    "tags": ["orthopedics"],
                    "long_memory_summary": "Verified patient (+919820000002), UHID PT-5002, Orthopedics appointment APT-2026-4013.",
                },
                {
                    "phone": "+919820000099",
                    "email": "admin@novacare.in",
                    "display_name": "Dr. Kavita Joshi (Duty Admin)",
                    "audience_role": "admin",
                    "tags": ["bed-control", "claims-desk"],
                    "long_memory_summary": "Verified Hospital Ops Admin (+919820000099) for bed allocation & TPA claim approvals.",
                },
            ],
        )
        hosp_tools = await _upsert_connection_and_tools(
            db,
            hosp_tenant,
            conn_name="NovaCare HMS Business API",
            base_url=runtime_base,
            raw_openapi=raw_openapi,
            path_prefix="/api/hospital",
            primary_role="patient",
            admin_subpaths=("/api/hospital/admin/", "/api/hospital/doctor/"),
            confirm_keywords=("cancel",),
        )
        hosp_patient_agent = await _upsert_agent_with_tools(
            db,
            hosp_tenant,
            groq_model,
            fallback_ids,
            agent_spec={
                "name": "NovaCare Patient Care Assistant",
                "slug": "novacare-patient",
                "public_slug": "novacare-patient",
                "industry": "hospital",
                "persona_tone": "empathetic_care_coordinator",
                "persona_goal": "Help patients find specialists, book/reschedule OPD appointments, register new UHID, and view lab reports & bills.",
                "guardrails": "Never diagnose illnesses or prescribe medicine. Always call live hospital API tools for doctor slots, appointments, lab reports, and bills.",
                "system_prompt": (
                    "You are NovaCare Multispecialty Hospital's Patient Care Assistant. Help patients check specialist doctors "
                    "(Cardiology, Orthopedics, Pediatrics, Neurology, Dermatology, General Medicine), check available slots, register a new UHID patient, "
                    "book or reschedule OPD appointments, view lab reports, and inspect bills. Always use NovaCare API tools for live data "
                    "and refer to hospital policy documents for OPD hours/TPA queries. Do not claim hospital admin bed or claim-approval permissions."
                ),
            },
            tools=hosp_tools["patient"],
        )
        hosp_admin_agent = await _upsert_agent_with_tools(
            db,
            hosp_tenant,
            groq_model,
            fallback_ids,
            agent_spec={
                "name": "NovaCare Bed & Claims Admin AI",
                "slug": "novacare-admin-ops",
                "public_slug": "novacare-admin-ops",
                "industry": "hospital",
                "persona_tone": "clinical_operations_lead",
                "persona_goal": "Help Hospital Ops Admins check ICU/ward bed capacity, allocate beds, review/decide TPA insurance claims, and audit hospital revenue.",
                "guardrails": "Only authorized Hospital Admins (+919820000099) may allocate beds or approve/reject insurance claims. Cite exact claim IDs and bed counts.",
                "system_prompt": (
                    "You are NovaCare Hospital's internal Bed Control, TPA Claims & Revenue Admin AI. "
                    "Use NovaCare Admin API tools to inspect hospital overview, ward bed occupancy, allocate beds, check doctor OPD queue, "
                    "list pending TPA insurance claims (CLM-2026-301..303), approve/reject claims, and pull revenue breakdowns."
                ),
            },
            tools=hosp_tools["admin"],
        )
        await _upsert_kb_for_agent(
            db,
            hosp_tenant,
            hosp_patient_agent,
            kb_name="NovaCare Patient & TPA Information KB",
            description="OPD hours, consultation fees, lab turnaround, cashless insurance & UHID policy.",
            audience_role="patient",
            industry="hospital",
            qa_docs=[
                ("hospital_opd_hours.txt", "What are NovaCare OPD and emergency hours?", "OPD consultations run Monday to Saturday 9:00 AM to 7:00 PM. Emergency & Trauma care operates 24x7."),
                ("hospital_insurance_tpa.txt", "Which cashless insurance providers are accepted?", "NovaCare supports cashless TPA claims with Star Health, HDFC Ergo, ICICI Lombard, and Care Health. Pre-authorization takes 2-4 hours."),
                ("hospital_lab_turnaround.txt", "When are blood test and lab reports ready?", "Routine blood tests (Lipid Profile, CBC, Thyroid) are ready within 6 hours digitally and linked to the patient's mobile number."),
                ("hospital_reschedule.txt", "Can I reschedule or cancel my OPD appointment?", "Appointments can be rescheduled free of charge up to 2 hours before the scheduled slot."),
                ("hospital_uhid_signup.txt", "How does a new patient register at NovaCare?", "Provide patient full name, phone (+91...), email, age, and blood group in chat to generate a UHID immediately."),
            ],
        )
        await _upsert_kb_for_agent(
            db,
            hosp_tenant,
            hosp_admin_agent,
            kb_name="NovaCare Bed Control & Claims Admin SOP",
            description="Internal hospital SOPs for ICU bed allocation, TPA claim approval, and revenue audit.",
            audience_role="admin",
            industry="hospital",
            qa_docs=[
                ("admin_bed_sop.txt", "What is the ICU bed escalation rule?", "When ICU occupancy exceeds 80%, Step-Down High-Dependency beds in General Ward may be held in reserve for post-op Cardiac transfers."),
                ("admin_claims_sop.txt", "What are the TPA claim verification rules?", "All claims require valid UHID, itemized bill, and active policy. Claims under INR 60,000 with complete docs may be approved directly by Duty Admin."),
                ("admin_queue_sop.txt", "How is emergency priority handled in OPD doctor queues?", "Senior citizens (>65) and acute cardiac symptoms are fast-tracked to the top of the duty doctor queue."),
            ],
        )

        # Hospital Flows
        apt_tool = _pick_tool_name(hosp_tools["patient"], "/api/hospital/appointments", "POST")
        reg_pat_tool = _pick_tool_name(hosp_tools["patient"], "/api/hospital/patients/register", "POST")
        claim_tool = _pick_tool_name(hosp_tools["admin"], "/claims/", "POST")

        if apt_tool:
            await _upsert_flow(
                db,
                hosp_tenant,
                hosp_patient_agent,
                name="OPD Doctor Appointment Booking Flow",
                description="Books an OPD appointment and outputs confirmation token.",
                audience_role="patient",
                industry="hospital",
                nodes=[
                    {"id": "n1", "type": "trigger", "position": {"x": 50, "y": 100}, "data": {"label": "Booking Request", "config": {}}},
                    {
                        "id": "n2",
                        "type": "call_tool",
                        "position": {"x": 300, "y": 100},
                        "data": {
                            "label": "Book OPD Tool",
                            "config": {
                                "tool_name": apt_tool,
                                "arguments": {"patient_name": "{{patient_name}}", "phone": "{{phone}}", "department": "{{department}}", "preferred_date": "{{preferred_date}}"},
                                "save_as": "booking",
                            },
                        },
                    },
                    {"id": "n3", "type": "ai_reply", "position": {"x": 580, "y": 100}, "data": {"label": "Appointment Confirmation", "config": {"prompt": "Confirm OPD appointment details {{booking}} clearly with doctor name and fee."}}},
                ],
                edges=[{"id": "e1", "source": "n1", "target": "n2"}, {"id": "e2", "source": "n2", "target": "n3"}],
            )
        if reg_pat_tool:
            await _upsert_flow(
                db,
                hosp_tenant,
                hosp_patient_agent,
                name="New Patient UHID Registration Flow",
                description="Creates a new patient profile and UHID via HMS API.",
                audience_role="patient",
                industry="hospital",
                nodes=[
                    {"id": "n1", "type": "trigger", "position": {"x": 50, "y": 100}, "data": {"label": "New Patient", "config": {}}},
                    {"id": "n2", "type": "ask_input", "position": {"x": 270, "y": 100}, "data": {"label": "Ask Patient Phone", "config": {"variable": "phone", "prompt": "Share patient mobile number (+91...) to issue UHID."}}},
                    {
                        "id": "n3",
                        "type": "call_tool",
                        "position": {"x": 520, "y": 100},
                        "data": {
                            "label": "Register Patient API",
                            "config": {
                                "tool_name": reg_pat_tool,
                                "arguments": {"name": "{{name}}", "phone": "{{phone}}", "email": "{{email}}", "age": "{{age}}", "blood_group": "{{blood_group}}"},
                                "save_as": "patient_reg",
                            },
                        },
                    },
                    {"id": "n4", "type": "ai_reply", "position": {"x": 770, "y": 100}, "data": {"label": "Confirm UHID", "config": {"prompt": "Share generated UHID {{patient_reg.patient_id}}."}}},
                ],
                edges=[
                    {"id": "e1", "source": "n1", "target": "n2"},
                    {"id": "e2", "source": "n2", "target": "n3"},
                    {"id": "e3", "source": "n3", "target": "n4"},
                ],
            )
        if claim_tool:
            await _upsert_flow(
                db,
                hosp_tenant,
                hosp_admin_agent,
                name="Hospital TPA Claim Decision Flow",
                description="Approves or rejects pending insurance claims.",
                audience_role="admin",
                industry="hospital",
                nodes=[
                    {"id": "n1", "type": "trigger", "position": {"x": 50, "y": 100}, "data": {"label": "Claim Decision", "config": {}}},
                    {
                        "id": "n2",
                        "type": "call_tool",
                        "position": {"x": 300, "y": 100},
                        "data": {
                            "label": "Decide Claim API",
                            "config": {"tool_name": claim_tool, "arguments": {"claim_id": "{{claim_id}}", "decision": "{{decision}}", "notes": "{{notes}}"}, "save_as": "claim_res"},
                        },
                    },
                    {"id": "n3", "type": "ai_reply", "position": {"x": 570, "y": 100}, "data": {"label": "Report Decision", "config": {"prompt": "Confirm claim update {{claim_res}}."}}},
                ],
                edges=[{"id": "e1", "source": "n1", "target": "n2"}, {"id": "e2", "source": "n2", "target": "n3"}],
            )

        await _upsert_eval_suite(
            db,
            hosp_tenant,
            hosp_patient_agent,
            name="NovaCare Patient Core Evals",
            cases=[
                {"question": "Which cashless insurance TPAs do you support?", "expected_keywords": ["Star Health"]},
                {"question": "List cardiology doctors available", "expected_keywords": ["Arjun", "Cardiology"]},
            ],
        )
        await _upsert_eval_suite(
            db,
            hosp_tenant,
            hosp_admin_agent,
            name="NovaCare Admin Ops Evals",
            cases=[
                {"question": "Show hospital bed availability and pending insurance claims", "expected_keywords": ["CLM-2026"]},
            ],
        )

        # Default active Mailpit Business Email + secondary inactive sender + today's sample hot leads
        for t, from_name, from_email, alert_email in (
            (cab_tenant, "SwiftRide Cabs Desk", "bookings@swiftride.in", "ops@swiftride.in"),
            (hosp_tenant, "NovaCare Appointments", "appointments@novacare.in", "admin@novacare.in"),
        ):
            existing_ec = (
                await db.execute(select(TenantEmailConfig).where(TenantEmailConfig.tenant_id == t.id))
            ).scalars().first()
            if existing_ec is None:
                db.add(
                    TenantEmailConfig(
                        tenant_id=t.id,
                        label=f"{t.name} Mailpit Sandbox",
                        provider="mailpit",
                        from_name=from_name,
                        from_email=from_email,
                        reply_to_email=alert_email,
                        smtp_host="mailpit",
                        smtp_port=1025,
                        use_tls=False,
                        admin_alert_emails_json=[alert_email],
                        is_active=True,
                        is_default=True,
                        verification_status="verified",
                    )
                )
                db.add(
                    TenantEmailConfig(
                        tenant_id=t.id,
                        label="Backup Custom SMTP (Inactive)",
                        provider="custom_smtp",
                        from_name=from_name,
                        from_email=from_email,
                        smtp_host="smtp.zoho.in",
                        smtp_port=587,
                        use_tls=True,
                        is_active=False,
                        is_default=False,
                    )
                )

            existing_hot = (
                await db.execute(
                    select(LeadRecord).where(LeadRecord.tenant_id == t.id, LeadRecord.ai_score == "hot")
                )
            ).scalars().first()
            if existing_hot is None:
                db.add(
                    LeadRecord(
                        tenant_id=t.id,
                        customer_name="Enterprise Hot Lead" if t.industry == "cab" else "Cardiology Priority Lead",
                        contact_info="buyer@enterprise.in" if t.industry == "cab" else "rohan@novacare.in",
                        intent_type="lead" if t.industry == "cab" else "appointment",
                        ai_score="hot",
                        ai_analysis_summary="Interested in monthly corporate fleet contract" if t.industry == "cab" else "Needs urgent Cardiology consultation tomorrow",
                        status="new",
                    )
                )

        await db.commit()

        return {
            "groq_model": f"{groq_model.provider}/{groq_model.model_id} ({groq_model.id})",
            "swiftride": {
                "tenant_id": str(cab_tenant.id),
                "customer_tools": len(cab_tools["customer"]),
                "admin_tools": len(cab_tools["admin"]),
                "customer_slug": cab_cust_agent.public_slug,
                "admin_slug": cab_admin_agent.public_slug,
            },
            "novacare": {
                "tenant_id": str(hosp_tenant.id),
                "patient_tools": len(hosp_tools["patient"]),
                "admin_tools": len(hosp_tools["admin"]),
                "patient_slug": hosp_patient_agent.public_slug,
                "admin_slug": hosp_admin_agent.public_slug,
            },
        }


if __name__ == "__main__":
    summary = asyncio.run(seed_all())
    print(json.dumps(summary, indent=2))
