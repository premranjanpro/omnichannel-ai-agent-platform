from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.database.models import Agent, AIModelConfig, AuditLog, PlatformIncident
from app.incidents.service import report_incident


@pytest.mark.asyncio
async def test_self_healing_diagnose_fix_and_mandatory_verification(client, test_session_factory):
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Heal Corp",
            "tenant_slug": f"heal-{uuid4().hex[:6]}",
            "full_name": "Admin",
            "email": f"heal-{uuid4().hex[:6]}@example.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = UUID(reg.json()["tenant_id"])

    # Seed an agent on a broken model + an auth error incident (NO global default model yet!)
    async with test_session_factory() as db:
        ag = Agent(
            tenant_id=tenant_id,
            name="Heal Agent",
            slug="heal-agent",
            public_slug=f"heal-{uuid4().hex[:6]}",
            llm_provider="openai",
            llm_model="gpt-broken",
            status="active",
        )
        db.add(ag)
        await db.flush()
        inc = await report_incident(
            db,
            tenant_id=tenant_id,
            source="llm_model",
            title="OPENAI API Key / Auth Error (gpt-broken)",
            detail="401 invalid_api_key",
            target_page="models",
            fingerprint_key="openai:gpt-broken",
        )
        inc_secret = await report_incident(
            db,
            tenant_id=tenant_id,
            source="api_tool",
            title="Missing API Credentials",
            detail="Vault entry missing",
            target_page="apis",
            error_code="tool.auth_missing",
            fingerprint_key="tool:missing-cred",
        )
        await db.commit()
        inc_id = str(inc.id)
        inc_secret_id = str(inc_secret.id)
        ag_id = ag.id

    # 1. Diagnose llm.auth_error -> proposes AI fix + manual option
    diag = await client.post(f"/api/v1/autopilot/incidents/{inc_id}/diagnose", headers=headers)
    assert diag.status_code == 200
    assert diag.json()["error_code"] == "llm.auth_error"
    assert diag.json()["fix_state"] == "fix_proposed"

    # 2. Attempt fix when NO healthy fallback exists -> verifier FAILS -> escalated (never self-declared fixed!)
    fail_fix = await client.post(f"/api/v1/autopilot/incidents/{inc_id}/fix", headers=headers)
    assert fail_fix.status_code == 200
    assert fail_fix.json()["verified"] is False
    assert fail_fix.json()["fix_state"] == "escalated"
    assert fail_fix.json()["status"] == "open"

    # 3. Now add a healthy public default global model -> fix succeeds & passes verifier!
    async with test_session_factory() as db:
        healthy_model = AIModelConfig(
            tenant_id=None,
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            display_name="Groq Default",
            is_active=True,
            is_public=True,
            is_default=True,
        )
        db.add(healthy_model)
        await db.commit()
        healthy_id = healthy_model.id

    ok_fix = await client.post(f"/api/v1/autopilot/incidents/{inc_id}/fix", headers=headers)
    assert ok_fix.status_code == 200
    assert ok_fix.json()["verified"] is True
    assert ok_fix.json()["fix_state"] == "verified_fixed"
    assert ok_fix.json()["status"] == "resolved"

    async with test_session_factory() as db:
        ag_after = await db.get(Agent, ag_id)
        assert ag_after is not None and ag_after.model_config_id == healthy_id
        inc_after = await db.get(PlatformIncident, UUID(inc_id))
        assert inc_after is not None and inc_after.verified_at is not None and inc_after.fixed_by == "ai"
        audits = (
            await db.execute(
                select(AuditLog).where(
                    AuditLog.tenant_id == tenant_id,
                    AuditLog.action == "autopilot.incident_fix_verified",
                )
            )
        ).scalars().all()
        assert len(audits) == 1

    # 4. tool.auth_missing is manual_only -> escalates cleanly without guessing secrets
    sec_fix = await client.post(f"/api/v1/autopilot/incidents/{inc_secret_id}/fix", headers=headers)
    assert sec_fix.status_code == 200
    assert sec_fix.json()["verified"] is False
    assert sec_fix.json()["fix_state"] == "escalated"
