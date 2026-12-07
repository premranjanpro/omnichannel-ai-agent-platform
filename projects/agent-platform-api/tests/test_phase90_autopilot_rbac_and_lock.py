"""Acceptance tests for Issue 5 (Autopilot action-level RBAC) and Issue 6 (Atomic same-plan lock + lease renewal)."""

import asyncio
from datetime import UTC, timedelta
from uuid import UUID, uuid4

import pytest
from app.autopilot.executor import (
    PlanLockConflictError,
    acquire_setup_lock,
    release_setup_lock,
    renew_setup_lock,
)
from app.core.security import create_access_token, hash_password
from app.database.models import (
    BusinessBlueprintRecord,
    SetupAction,
    SetupPlan,
    SetupQuestionRecord,
    TenantMembership,
    TenantSetupLock,
    User,
)


@pytest.mark.asyncio
async def test_autopilot_rbac_blocks_viewer_and_allows_owner_and_admin(client, test_session_factory):
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": f"rbac-owner-{suffix}@example.com",
            "password": "Password123!",
            "full_name": "Tenant Owner",
            "tenant_name": "RbacOps",
            "tenant_slug": f"rbacops-{suffix}",
        },
    )
    assert reg.status_code == 201
    owner_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = UUID(reg.json()["tenant_id"])

    async with test_session_factory() as db:
        # Create Viewer and Admin users in the same tenant
        viewer_user = User(
            email=f"viewer-{suffix}@example.com",
            full_name="Read Only Viewer",
            password_hash=hash_password("Password123!"),
            is_active=True,
        )
        admin_user = User(
            email=f"admin-{suffix}@example.com",
            full_name="Tenant Admin",
            password_hash=hash_password("Password123!"),
            is_active=True,
        )
        db.add_all([viewer_user, admin_user])
        await db.flush()

        db.add_all(
            [
                TenantMembership(tenant_id=tenant_id, user_id=viewer_user.id, role="viewer"),
                TenantMembership(tenant_id=tenant_id, user_id=admin_user.id, role="admin"),
            ]
        )

        # Seed a Blueprint, SetupPlan, SetupAction, and secret SetupQuestion
        bp = BusinessBlueprintRecord(
            tenant_id=tenant_id, version=1, source_json={}, blueprint_json={"business_name": "RbacOps"}
        )
        db.add(bp)
        await db.flush()
        plan = SetupPlan(tenant_id=tenant_id, blueprint_id=bp.id, mode="copilot", status="preview")
        db.add(plan)
        await db.flush()
        act = SetupAction(
            tenant_id=tenant_id,
            plan_id=plan.id,
            key="roles.init",
            type="create_roles",
            title="Init roles",
            why="test",
            risk="safe",
            effect_class="write",
            reversibility="reversible",
            payload_json={"roles": [{"role_key": "customer", "display_name": "Customer", "description": "User"}]},
            idempotency_key=f"idem-{suffix}",
            status="pending",
        )
        q = SetupQuestionRecord(
            tenant_id=tenant_id,
            plan_id=plan.id,
            key="secret.api.import",
            kind="secret",
            text="Provide API key",
            status="open",
        )
        db.add_all([act, q])
        await db.commit()

        plan_id = str(plan.id)
        action_id = str(act.id)
        question_id = str(q.id)
        viewer_tok = create_access_token(
            user_id=viewer_user.id, email=viewer_user.email, tenant_id=tenant_id, role="viewer"
        )
        admin_tok = create_access_token(
            user_id=admin_user.id, email=admin_user.email, tenant_id=tenant_id, role="admin"
        )

    viewer_headers = {"Authorization": f"Bearer {viewer_tok}"}
    admin_headers = {"Authorization": f"Bearer {admin_tok}"}
    fake_id = str(uuid4())

    # 1. Viewer CAN access read-only Autopilot endpoints
    assert (await client.get("/api/v1/autopilot/home", headers=viewer_headers)).status_code == 200
    assert (await client.get("/api/v1/autopilot/questions", headers=viewer_headers)).status_code == 200
    assert (await client.get("/api/v1/autopilot/capabilities", headers=viewer_headers)).status_code == 200

    # 2. Viewer is BLOCKED (403) on ALL mutating Autopilot endpoints
    assert (await client.post(f"/api/v1/autopilot/plans/{plan_id}/apply", headers=viewer_headers)).status_code == 403
    assert (await client.post(f"/api/v1/autopilot/plans/{plan_id}/resume", headers=viewer_headers)).status_code == 403
    assert (await client.post(f"/api/v1/autopilot/plans/{plan_id}/rollback", headers=viewer_headers)).status_code == 403
    assert (await client.post(f"/api/v1/autopilot/actions/{action_id}/undo", headers=viewer_headers)).status_code == 403
    assert (
        await client.post(
            f"/api/v1/autopilot/questions/{question_id}/answer",
            headers=viewer_headers,
            json={"answer": "secret_key_123"},
        )
    ).status_code == 403
    assert (await client.post(f"/api/v1/autopilot/incidents/{fake_id}/fix", headers=viewer_headers)).status_code == 403
    assert (
        await client.post(
            f"/api/v1/autopilot/knowledge-gaps/{fake_id}/approve",
            headers=viewer_headers,
            json={"answer_text": "approved"},
        )
    ).status_code == 403
    assert (
        await client.patch(
            "/api/v1/autopilot/settings",
            headers=viewer_headers,
            json={"automation_level": "autopilot"},
        )
    ).status_code == 403

    # 3. Admin & Owner ARE allowed on mutating Autopilot endpoints
    assert (
        await client.patch(
            "/api/v1/autopilot/settings",
            headers=admin_headers,
            json={"ui_mode": "advanced"},
        )
    ).status_code == 200
    assert (
        await client.post(
            f"/api/v1/autopilot/questions/{question_id}/answer",
            headers=admin_headers,
            json={"answer": "sk_admin_secret_123"},
        )
    ).status_code == 200
    assert (await client.post(f"/api/v1/autopilot/plans/{plan_id}/apply", headers=owner_headers)).status_code == 200
    assert (await client.post(f"/api/v1/autopilot/plans/{plan_id}/rollback", headers=owner_headers)).status_code == 200


@pytest.mark.asyncio
async def test_setup_lock_blocks_same_plan_concurrent_execution_and_renews_lease(
    client, test_session_factory, monkeypatch
):
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": f"lock-test-{suffix}@example.com",
            "password": "Password123!",
            "full_name": "Lock Owner",
            "tenant_name": "LockOps",
            "tenant_slug": f"lockops-{suffix}",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = UUID(reg.json()["tenant_id"])

    async with test_session_factory() as db:
        bp = BusinessBlueprintRecord(
            tenant_id=tenant_id, version=1, source_json={}, blueprint_json={"business_name": "LockOps"}
        )
        db.add(bp)
        await db.flush()
        plan = SetupPlan(tenant_id=tenant_id, blueprint_id=bp.id, mode="copilot", status="preview")
        db.add(plan)
        await db.flush()
        db.add(
            SetupAction(
                tenant_id=tenant_id,
                plan_id=plan.id,
                key="roles.init",
                type="create_roles",
                title="Init roles",
                why="test",
                risk="safe",
                effect_class="write",
                reversibility="reversible",
                payload_json={"roles": [{"role_key": "customer", "display_name": "Customer", "description": "User"}]},
                idempotency_key=f"lock-idem-{suffix}",
                status="pending",
            )
        )
        await db.commit()
        plan_id = plan.id

    # 1. Direct lock unit test: same plan_id MUST conflict while lease is active
    async with test_session_factory() as db:
        holder1 = await acquire_setup_lock(db, tenant_id=tenant_id, plan_id=plan_id, lease_seconds=60)
        with pytest.raises(PlanLockConflictError):
            await acquire_setup_lock(db, tenant_id=tenant_id, plan_id=plan_id, lease_seconds=60)

        # Lease renewal extends expiry
        lock_before = await db.get(TenantSetupLock, tenant_id)
        assert lock_before is not None
        old_exp = lock_before.lease_expires_at
        if old_exp.tzinfo is None:
            old_exp = old_exp.replace(tzinfo=UTC)

        renewed = await renew_setup_lock(db, tenant_id=tenant_id, holder=holder1, lease_seconds=300)
        assert renewed is True
        await db.refresh(lock_before)
        new_exp = lock_before.lease_expires_at
        if new_exp.tzinfo is None:
            new_exp = new_exp.replace(tzinfo=UTC)
        assert new_exp > old_exp + timedelta(seconds=100)

        await release_setup_lock(db, tenant_id=tenant_id, holder=holder1)

    # 2. Simultaneous HTTP apply requests on the SAME plan_id -> exactly one 200, one 409 Conflict
    from app.autopilot import executor as exec_mod

    orig_execute = exec_mod.execute_action

    async def _slow_execute(ctx, action_type, payload, *, action_key=""):
        await asyncio.sleep(0.25)
        return await orig_execute(ctx, action_type, payload, action_key=action_key)

    monkeypatch.setattr(exec_mod, "execute_action", _slow_execute)

    r1, r2 = await asyncio.gather(
        client.post(f"/api/v1/autopilot/plans/{plan_id}/apply", headers=headers),
        client.post(f"/api/v1/autopilot/plans/{plan_id}/apply", headers=headers),
    )
    codes = sorted([r1.status_code, r2.status_code])
    assert codes == [200, 409], f"Expected [200, 409] for concurrent same-plan apply, got {codes}"
