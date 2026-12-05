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


async def ensure_demo_agent(session: AsyncSession, owner: User) -> None:
    """Idempotently seed a default demo-agent for localhost:5174 out-of-the-box testing."""
    demo_ag = (
        await session.execute(select(Agent).where(Agent.public_slug == "demo-agent"))
    ).scalar_one_or_none()
    if demo_ag is not None:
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
