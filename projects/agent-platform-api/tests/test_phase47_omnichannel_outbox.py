from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.channels.outbox import enqueue_outbox_message, process_outbox_batch
from app.database.models import Base, PlatformIncident, Tenant


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with SessionLocal() as session:
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_phase6_outbox_retry_and_dead_letter_incident(db_session: AsyncSession):
    tenant = Tenant(name="Outbox Co", slug="outbox-co")
    db_session.add(tenant)
    await db_session.commit()

    ok_msg = await enqueue_outbox_message(
        db_session,
        tenant_id=tenant.id,
        channel="whatsapp",
        recipient="+919999999999",
        payload={"text": "Booking confirmed!"},
        max_attempts=2,
    )
    dead_msg = await enqueue_outbox_message(
        db_session,
        tenant_id=tenant.id,
        channel="whatsapp",
        recipient="+918888888888",
        payload={"text": "Always fails"},
        max_attempts=1,
    )

    attempts = {"ok": 0}

    async def mock_sender(row):
        if row.id == dead_msg.id:
            raise RuntimeError("Meta 500")
        attempts["ok"] += 1
        if attempts["ok"] == 1:
            raise RuntimeError("Transient network")

    res1 = await process_outbox_batch(db_session, sender_fn=mock_sender)
    assert res1["retried"] == 1
    assert res1["dead_lettered"] == 1

    # Bypass retry wait for test & re-run ok_msg
    ok_msg.next_retry_at = None
    await db_session.commit()
    res2 = await process_outbox_batch(db_session, sender_fn=mock_sender)
    assert res2["sent"] == 1

    incidents = (
        await db_session.execute(
            select(PlatformIncident).where(
                PlatformIncident.tenant_id == tenant.id,
                PlatformIncident.source == "channel_outbox",
            )
        )
    ).scalars().all()
    assert len(incidents) == 1
