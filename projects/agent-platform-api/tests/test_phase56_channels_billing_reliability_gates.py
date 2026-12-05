from uuid import uuid4

import pytest

from app.billing_cost.ledger import (
    calculate_plan_overage_inr,
    enforce_tenant_budget_quota,
    reconcile_provider_usage,
    record_cost_entry,
)
from app.channels.outbox import enqueue_outbox_message, process_outbox_batch
from app.channels.whatsapp.router import sync_whatsapp_template_status, validate_whatsapp_media
from app.core.redis_client import set_redis_clients_for_test
from app.core.vault import encrypt_secret_dict
from app.database.models import Agent, SecretVaultEntry, Tenant, TenantUsageQuota, WhatsAppChannel, WhatsAppTemplate
from app.tools.executor import is_http_circuit_open, record_http_circuit_outcome


def test_whatsapp_media_malware_block_and_http_circuit_breaker() -> None:
    with pytest.raises(ValueError, match="unsafe executable"):
        validate_whatsapp_media("invoice.pdf", "application/pdf", b"MZ\x90\x00evil")
    with pytest.raises(ValueError, match="Disallowed media content type"):
        validate_whatsapp_media("run.exe", "application/x-msdownload", b"hello")

    cid = f"conn-{uuid4().hex[:6]}"
    assert is_http_circuit_open(cid) is False
    for _ in range(5):
        record_http_circuit_outcome(cid, success=False)
    assert is_http_circuit_open(cid) is True
    record_http_circuit_outcome(cid, success=True)
    assert is_http_circuit_open(cid) is False


@pytest.mark.asyncio
async def test_whatsapp_outbox_dlq_and_template_sync(test_session_factory) -> None:
    async with test_session_factory() as db_session:
        tenant = Tenant(name="WA Outbox", slug=f"waob-{uuid4().hex[:6]}")
        db_session.add(tenant)
        await db_session.flush()

        agent = Agent(
            tenant_id=tenant.id,
            name="WA Agent",
            slug="wa-agent",
            public_slug=f"wa-{uuid4().hex[:6]}",
        )
        db_session.add(agent)
        await db_session.flush()
        vault = SecretVaultEntry(
            tenant_id=tenant.id,
            scope="whatsapp",
            name="wa-ob-sec",
            encrypted_blob=encrypt_secret_dict({"access_token": "tok"}),
        )
        db_session.add(vault)
        await db_session.flush()
        ch = WhatsAppChannel(
            tenant_id=tenant.id,
            agent_id=agent.id,
            waba_id="waba-1",
            phone_number_id=f"pn-{uuid4().hex[:6]}",
            verify_token="vt-1",
            vault_entry_id=vault.id,
        )
        db_session.add(ch)
        await db_session.flush()

        tpl = WhatsAppTemplate(
            tenant_id=tenant.id,
            channel_id=ch.id,
            name="ride_confirmed",
            language="en",
            category="UTILITY",
            body_text="Your ride is confirmed.",
            status="pending",
        )
        db_session.add(tpl)
        await db_session.commit()

        synced = await sync_whatsapp_template_status(db_session, template=tpl, provider_status="approved")
        assert synced.status == "approved"

        row = await enqueue_outbox_message(
            db_session,
            tenant_id=tenant.id,
            channel="whatsapp",
            recipient="+919999999999",
            payload={"text": "hello"},
            max_attempts=2,
        )

        async def always_fail(_item) -> None:
            raise RuntimeError("Meta API 503")

        await process_outbox_batch(db_session, sender_fn=always_fail)
        row.next_retry_at = None
        await db_session.commit()
        await process_outbox_batch(db_session, sender_fn=always_fail)
        await db_session.refresh(row)
        assert row.status == "DEAD_LETTER"


class _FakeSyncRedis:
    def __init__(self) -> None:
        self.kv: dict[str, str] = {}

    def set(self, key: str, value: str, *, ex: int | None = None, nx: bool = False) -> bool:
        if nx and key in self.kv:
            return False
        self.kv[key] = value
        return True


@pytest.mark.asyncio
async def test_billing_4_acceptance_gates(test_session_factory) -> None:
    over = calculate_plan_overage_inr("starter", 300_000)
    assert over["included_tokens"] == 250_000
    assert over["overage_tokens"] == 50_000
    assert over["overage_inr"] == 12.5

    sync_r = _FakeSyncRedis()
    set_redis_clients_for_test(sync_r, None)
    try:
        async with test_session_factory() as db_session:
            tenant = Tenant(name="Bill Co", slug=f"bill-{uuid4().hex[:6]}")
            db_session.add(tenant)
            await db_session.flush()
            db_session.add(TenantUsageQuota(tenant_id=tenant.id, monthly_token_limit=1000))
            await db_session.flush()

            # 1. Duplicate callback with same idempotency_key does not double-bill
            e1 = await record_cost_entry(
                db_session,
                tenant_id=tenant.id,
                agent_id=None,
                model_tier="fast",
                model_id="gpt-4o-mini",
                input_tokens=600,
                output_tokens=500,
                idempotency_key="cb-123",
            )
            e2 = await record_cost_entry(
                db_session,
                tenant_id=tenant.id,
                agent_id=None,
                model_tier="fast",
                model_id="gpt-4o-mini",
                input_tokens=600,
                output_tokens=500,
                idempotency_key="cb-123",
            )
            await db_session.commit()
            assert e1 is not None and e2 is None

            # 2. Over-budget tenant is blocked
            from fastapi import HTTPException

            with pytest.raises(HTTPException) as exc_info:
                await enforce_tenant_budget_quota(db_session, tenant_id=tenant.id)
            assert exc_info.value.status_code == 402

            # 3. Reconciliation matches exact usage
            rec = await reconcile_provider_usage(db_session, tenant_id=tenant.id, provider_reported_tokens=1100)
            assert rec["reconciled"] is True
    finally:
        set_redis_clients_for_test(None, None)
