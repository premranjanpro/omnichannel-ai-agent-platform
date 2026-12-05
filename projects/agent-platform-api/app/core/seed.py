from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import hash_password
from app.database.models import Agent, Tenant, TenantMembership, User


async def ensure_superadmin(session: AsyncSession) -> User:
    """Idempotently ensure the platform superuser (premranjan.pro@gmail.com) exists."""
    settings = get_settings()
    email = settings.superadmin_email.strip().lower()
    result = await session.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None:
        user = User(
            email=email,
            password_hash=hash_password(settings.superadmin_password),
            full_name=settings.superadmin_name,
            is_active=True,
            is_superadmin=True,
            email_verified=True,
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


async def ensure_demo_agent(session: AsyncSession, owner: User) -> None:
    """Idempotently seed a default demo-agent + 2 extra staff users for localhost:5174 & 5173."""
    demo_ag = (
        await session.execute(select(Agent).where(Agent.public_slug == "demo-agent"))
    ).scalar_one_or_none()
    if demo_ag is not None:
        if demo_ag.tenant_id is not None:
            await _ensure_demo_staff_users(session, demo_ag.tenant_id)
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

    session.add(
        Agent(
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
    )
    await session.commit()
