from uuid import UUID

from app.core.config import get_settings
from app.core.industry_seed import (
    _ensure_tenant_chat_history,
    _ensure_tenant_customers,
    _ensure_tenant_rag_groups,
)
from app.core.security import hash_password
from app.database.models import Agent, Tenant, TenantMembership, User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def ensure_superadmin(session: AsyncSession) -> User | None:
    """Idempotently ensure the platform superuser exists (skips static seeding in prod bootstrap mode)."""
    settings = get_settings()
    email = settings.superadmin_email.strip().lower()
    result = await session.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    is_prod = (settings.app_env or "development").strip().lower() == "production"
    if user is None:
        if is_prod and (settings.superadmin_bootstrap_token or "").strip():
            # Production one-time bootstrap flow handles superadmin creation.
            return None
        user = User(
            email=email,
            password_hash=hash_password(settings.superadmin_password),
            full_name=settings.superadmin_name,
            is_active=True,
            is_superadmin=True,
            email_verified=True,
            must_rotate_password=is_prod,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
    elif not user.is_superadmin:
        user.is_superadmin = True
        await session.commit()
        await session.refresh(user)
    return user


async def _ensure_demo_staff_users(session: AsyncSession, tenant_id) -> None:
    """Ensure agentos-demo has 2 additional staff users (manager & operator) with password 12345678."""
    pw_hash = hash_password("12345678")
    demo_staff = [
        (
            "admin.demo@gindiahr.com",
            "Admin Demo",
            "admin",
            ["*"],
            {"*": ["read", "add", "edit"]},
        ),
        (
            "manager.demo@gindiahr.com",
            "Manager Demo",
            "manager",
            ["dashboard", "agents", "flows", "rag", "customers", "inbox", "reports"],
            {
                "dashboard": ["read"],
                "agents": ["read", "add", "edit"],
                "flows": ["read", "add", "edit"],
                "rag": ["read", "add"],
                "customers": ["read", "add", "edit"],
                "inbox": ["read", "add", "edit"],
                "reports": ["read"],
            },
        ),
        (
            "operator.demo@gindiahr.com",
            "Operator Demo",
            "operator",
            ["inbox", "customers", "wa", "voice"],
            {
                "inbox": ["read", "add", "edit"],
                "customers": ["read"],
                "wa": ["read"],
                "voice": ["read"],
            },
        ),
        (
            "viewer.demo@gindiahr.com",
            "Viewer Demo",
            "viewer",
            ["dashboard", "reports", "inbox"],
            {"dashboard": ["read"], "reports": ["read"], "inbox": ["read"]},
        ),
    ]
    for email, full_name, role, menus, perms in demo_staff:
        u = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if u is None:
            u = User(
                email=email,
                password_hash=pw_hash,
                full_name=full_name,
                is_active=True,
                is_superadmin=False,
                email_verified=True,
            )
            session.add(u)
            await session.flush()
        exists_mem = (
            await session.execute(
                select(TenantMembership).where(
                    TenantMembership.tenant_id == tenant_id,
                    TenantMembership.user_id == u.id,
                )
            )
        ).scalar_one_or_none()
        if exists_mem is None:
            session.add(
                TenantMembership(
                    tenant_id=tenant_id,
                    user_id=u.id,
                    role=role,
                    allowed_menus_json=menus,
                    menu_permissions_json=perms,
                )
            )


async def _ensure_demo_samples(session: AsyncSession, tenant_id, agent_id) -> None:
    demo_rag = [
        (
            "General Platform & Booking FAQ",
            "all",
            "demo_general_faq.txt",
            "AgentOS Live Studio supports multi-channel AI agents over Web, WhatsApp, and Voice. Instant booking confirmations and payment links are supported 24/7.",
        ),
        (
            "Customer Pricing & Refund Policy",
            "customer",
            "demo_customer_policy.txt",
            "Customers get transparent upfront pricing, instant digital receipts, and 100% wallet refund on eligible cancellations within 24 hours.",
        ),
        (
            "Driver & Field Partner SOP",
            "driver",
            "demo_driver_sop.txt",
            "Drivers and field partners settle payouts every Tuesday. Always verify customer OTP before starting a trip or service.",
        ),
        (
            "Vendor & Corporate SLA Guide",
            "vendor",
            "demo_vendor_sla.txt",
            "Vendors and corporate accounts receive consolidated GST invoices on the 5th of every month with 15-day net settlement.",
        ),
    ]
    demo_customers = [
        ("Trayakh Singh", "+919810000001", "trayakh@example.com", "customer", "Looking for instant appointment booking and pricing.", 75000),
        ("Ramesh Partner", "+919810000002", "ramesh.driver@example.com", "driver", "Active field partner checking weekly payout.", 140000),
        ("Apex Vendor Corp", "+919810000003", "billing@apexvendor.com", "vendor", "Corporate vendor requesting GST invoice.", 320000),
    ]
    await _ensure_tenant_rag_groups(
        session,
        tenant_id=tenant_id,
        tenant_slug="agentos-demo",
        agent_id=agent_id,
        rag_groups=demo_rag,
    )
    await _ensure_tenant_customers(
        session,
        tenant_id=tenant_id,
        customers=demo_customers,
    )
    await _ensure_tenant_chat_history(
        session,
        tenant_id=tenant_id,
        agent_id=agent_id,
        tenant_name="AgentOS Live Studio",
        customers=demo_customers,
    )


async def _ensure_sales_and_support_demo_agents(session: AsyncSession, tenant_id: UUID) -> None:
    """Idempotently seed ready-to-use AI Sales Executive and Support & Problem Resolver demo agents with global model & KB links."""
    from app.database.models import AgentKnowledgeBase, KnowledgeBase
    from app.models_registry.router import get_default_public_global_model

    default_global = await get_default_public_global_model(session)
    tenant_kb_ids = list(
        (
            await session.execute(select(KnowledgeBase.id).where(KnowledgeBase.tenant_id == tenant_id))
        ).scalars().all()
    )

    specs = [
        {
            "slug": "sales-executive",
            "public_slug": "sales-executive",
            "name": "Aarav — AI Sales Executive",
            "system_prompt": (
                "You are Aarav, the AI Sales Executive for AgentOS Live Studio. Follow a 5-stage consultative sales flow: "
                "(1) Discover customer goal, volume, and timeline in 1-2 short questions; "
                "(2) Pitch verified plans and ROI from the Knowledge Base; "
                "(3) Handle pricing/timing objections with concrete facts; "
                "(4) Capture qualified leads (HOT/WARM/COLD) and offer a live demo or payment link; "
                "(5) Hand off custom enterprise deals with a clear deal brief."
            ),
        },
        {
            "slug": "support-resolver",
            "public_slug": "support-resolver",
            "name": "Meera — Support & Problem Resolver",
            "system_prompt": (
                "You are Meera, the Business Support & Problem Resolver for AgentOS Live Studio. "
                "Diagnose customer issues empathetically, provide step-by-step fixes grounded in the Knowledge Base, "
                "ask confirmation before any refund/cancellation action, and escalate unresolved issues cleanly to human support."
            ),
        },
    ]
    for sp in specs:
        ag = (
            await session.execute(select(Agent).where(Agent.public_slug == sp["public_slug"]))
        ).scalar_one_or_none()
        if ag is None:
            ag = Agent(
                tenant_id=tenant_id,
                name=sp["name"],
                slug=sp["slug"],
                public_slug=sp["public_slug"],
                industry="general",
                system_prompt=sp["system_prompt"],
                model_config_id=default_global.id if default_global else None,
                llm_provider=default_global.provider if default_global else "mock",
                llm_model=default_global.model_id if default_global else "mock-gpt-4o",
                is_public=True,
                status="active",
            )
            session.add(ag)
            await session.flush()
        elif default_global is not None and ag.model_config_id is None and ag.llm_provider == "mock":
            ag.model_config_id = default_global.id
            ag.llm_provider = default_global.provider
            ag.llm_model = default_global.model_id

        # Idempotently attach all tenant Knowledge Bases so both agents answer grounded from RAG
        if tenant_kb_ids:
            existing_links = set(
                (
                    await session.execute(
                        select(AgentKnowledgeBase.knowledge_base_id).where(
                            AgentKnowledgeBase.tenant_id == tenant_id,
                            AgentKnowledgeBase.agent_id == ag.id,
                        )
                    )
                ).scalars().all()
            )
            for kb_id in tenant_kb_ids:
                if kb_id not in existing_links:
                    session.add(
                        AgentKnowledgeBase(
                            tenant_id=tenant_id,
                            agent_id=ag.id,
                            knowledge_base_id=kb_id,
                        )
                    )
    await session.flush()


async def ensure_demo_agent(session: AsyncSession, owner: User) -> None:
    """Idempotently seed a default demo-agent + Sales/Support agents, staff users, RAG, customers & chat history."""
    demo_ag = (
        await session.execute(select(Agent).where(Agent.public_slug == "demo-agent"))
    ).scalar_one_or_none()
    if demo_ag is not None:
        if demo_ag.tenant_id is not None:
            await _ensure_demo_staff_users(session, demo_ag.tenant_id)
            await _ensure_demo_samples(session, demo_ag.tenant_id, demo_ag.id)
            await _ensure_sales_and_support_demo_agents(session, demo_ag.tenant_id)
        if demo_ag.name == "Nova AI Assistant":
            demo_ag.name = "Puruva"
            demo_ag.system_prompt = (
                "You are Puruva, a friendly, concise AI assistant. Help visitors with "
                "bookings, support, and general questions."
            )
        await session.commit()
        return

    demo_tenant = (
        await session.execute(select(Tenant).where(Tenant.slug == "agentos-demo"))
    ).scalar_one_or_none()
    if demo_tenant is None:
        demo_tenant = Tenant(
            name="AgentOS Live Studio",
            slug="agentos-demo",
            status="active",
            plan="pro",
            brand_color="#4f46e5",
        )
        session.add(demo_tenant)
        await session.flush()
        session.add(TenantMembership(tenant_id=demo_tenant.id, user_id=owner.id, role="owner"))

    await _ensure_demo_staff_users(session, demo_tenant.id)

    demo_agent = Agent(
        tenant_id=demo_tenant.id,
        name="Puruva",
        slug="demo-agent",
        public_slug="demo-agent",
        industry="general",
        system_prompt=(
            "You are Puruva, a friendly, concise AI assistant. Help visitors with "
            "bookings, support, and general questions."
        ),
        is_public=True,
        status="active",
    )
    session.add(demo_agent)
    await session.flush()
    await _ensure_demo_samples(session, demo_tenant.id, demo_agent.id)
    await _ensure_sales_and_support_demo_agents(session, demo_tenant.id)
    await session.commit()
