from uuid import uuid4

import pytest
from app.core.config import get_settings
from app.core.seed import ensure_superadmin
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_dynamic_industry_default_role_limits_and_superadmin_visibility(
    client: AsyncClient, test_session_factory
) -> None:
    suffix = uuid4().hex[:6]

    # Ensure superadmin exists
    async with test_session_factory() as session:
        await ensure_superadmin(session)

    # 1. Tenant signs up choosing "hospital" industry -> auto-seeds staff + hospital audience roles (patient default)
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": f"City Care {suffix}",
            "tenant_slug": f"city-care-{suffix}",
            "full_name": "Hospital Owner",
            "email": f"owner-{suffix}@citycare.com",
            "password": "Password123!",
            "industry": "hospital",
        },
    )
    assert reg.status_code == 201, reg.text
    owner_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    roles_res = await client.get("/api/v1/roles", headers=owner_headers)
    assert roles_res.status_code == 200
    roles_data = roles_res.json()
    by_key = {r["role_key"]: r for r in roles_data}
    assert "patient" in by_key
    assert "doctor" in by_key
    assert "rag_editor" in by_key
    assert by_key["patient"]["is_default"] is True

    # 2. Tenant renames the industry default public role ("Patient" -> "OPD Clinic Visitor")
    rename_res = await client.patch(
        f"/api/v1/roles/{by_key['patient']['id']}",
        headers=owner_headers,
        json={"display_name": "OPD Clinic Visitor"},
    )
    assert rename_res.status_code == 200, rename_res.text
    assert rename_res.json()["display_name"] == "OPD Clinic Visitor"
    assert rename_res.json()["is_default"] is True

    # Create public agent + role-isolated KBs (patient vs doctor)
    ag = await client.post(
        "/api/v1/agents",
        headers=owner_headers,
        json={"name": "Care Desk AI", "slug": f"care-{suffix}", "is_public": True},
    )
    assert ag.status_code == 201
    agent_id = ag.json()["id"]
    public_slug = ag.json()["public_slug"]

    kb_pat = await client.post(
        "/api/v1/knowledge-bases",
        headers=owner_headers,
        json={"name": "Patient OPD Guide", "audience_role": "patient"},
    )
    kb_doc = await client.post(
        "/api/v1/knowledge-bases",
        headers=owner_headers,
        json={"name": "Doctor Protocol", "audience_role": "doctor"},
    )
    assert kb_pat.status_code == 201 and kb_doc.status_code == 201
    kb_pat_id = kb_pat.json()["id"]
    kb_doc_id = kb_doc.json()["id"]

    up_pat = await client.post(
        f"/api/v1/knowledge-bases/{kb_pat_id}/text",
        headers=owner_headers,
        json={"title": "opd_hours", "content": "Patient OPD timing is 9 AM to 6 PM."},
    )
    up_doc = await client.post(
        f"/api/v1/knowledge-bases/{kb_doc_id}/text",
        headers=owner_headers,
        json={"title": "doctor_triage", "content": "Doctor ICU code blue roster starts at 8 AM."},
    )
    assert up_pat.status_code == 201 and up_doc.status_code == 201
    doc_pat_id = up_pat.json()["document_id"]
    await client.post(f"/api/v1/agents/{agent_id}/knowledge-bases/{kb_pat_id}", headers=owner_headers)
    await client.post(f"/api/v1/agents/{agent_id}/knowledge-bases/{kb_doc_id}", headers=owner_headers)

    # 3. Chat visitor registers via OTP -> automatically assigned tenant's default role ("patient")
    v_res = await client.post(
        f"/api/v1/public/auth/{public_slug}/verify-otp",
        json={"identifier": "+919900001111", "otp": "1234", "name": "Ramesh Visitor"},
    )
    assert v_res.status_code == 200, v_res.text
    assert v_res.json()["audience_role"] == "patient"
    assert v_res.json()["role_display_name"] == "OPD Clinic Visitor"
    pat_tok = v_res.json()["customer_token"]

    pat_chat = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        headers={"Authorization": f"Bearer {pat_tok}"},
        json={"session_id": "s1", "message": "What is OPD timing and ICU code blue roster?"},
    )
    assert pat_chat.status_code == 200
    pat_files = {c["filename"] for c in pat_chat.json()["citations"]}
    assert "opd_hours.txt" in pat_files
    assert "doctor_triage.txt" not in pat_files

    # 4. Existing Doctor with password logs in -> strictly follows "doctor" role in chat & RAG!
    await client.post(
        "/api/v1/customers",
        headers=owner_headers,
        json={
            "display_name": "Dr. Mehta",
            "phone": "+919900002222",
            "password": "DocPass123!",
            "audience_role": "doctor",
        },
    )
    d_login = await client.post(
        f"/api/v1/public/auth/{public_slug}/login",
        json={"identifier": "+919900002222", "password": "DocPass123!"},
    )
    assert d_login.status_code == 200, d_login.text
    assert d_login.json()["audience_role"] == "doctor"
    doc_tok = d_login.json()["customer_token"]

    doc_chat = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        headers={"Authorization": f"Bearer {doc_tok}"},
        json={"session_id": "s2", "message": "What is doctor ICU code blue roster timing?"},
    )
    assert doc_chat.status_code == 200
    doc_files = {c["filename"] for c in doc_chat.json()["citations"]}
    assert "doctor_triage.txt" in doc_files
    assert "opd_hours.txt" not in doc_files

    # 5. Strict Role Limits on Staff Login (custom role + rag_editor can add RAG but CANNOT delete RAG or agents)
    custom_staff = await client.post(
        "/api/v1/roles",
        headers=owner_headers,
        json={
            "role_key": "triage_coordinator",
            "display_name": "Triage Coordinator",
            "role_scope": "staff",
            "menu_permissions": {
                "dashboard": ["read"],
                "rag": ["read", "add"],
                "inbox": ["read", "add", "edit"],
            },
            "limits": {"can_modify_rag": True, "can_delete_records": False, "can_manage_roles": False},
        },
    )
    assert custom_staff.status_code == 201, custom_staff.text

    # Add staff user using dynamic custom role "triage_coordinator"
    add_staff = await client.post(
        "/api/v1/tenants/me/members",
        headers=owner_headers,
        json={
            "email": f"triage-{suffix}@citycare.com",
            "full_name": "Triage Staff",
            "password": "Password123!",
            "role": "triage_coordinator",
        },
    )
    assert add_staff.status_code == 201, add_staff.text

    staff_login = await client.post(
        "/api/v1/auth/login",
        json={"email": f"triage-{suffix}@citycare.com", "password": "Password123!"},
    )
    assert staff_login.status_code == 200
    staff_headers = {"Authorization": f"Bearer {staff_login.json()['access_token']}"}
    staff_me = await client.get("/api/v1/auth/me", headers=staff_headers)
    assert staff_me.status_code == 200
    assert staff_me.json()["role"] == "triage_coordinator"
    assert staff_me.json()["role_limits"]["can_delete_records"] is False

    # Triage coordinator CAN read RAG & add text, CANNOT edit KB metadata, CANNOT delete KB/doc/agent, CANNOT create roles
    assert (await client.get("/api/v1/knowledge-bases", headers=staff_headers)).status_code == 200
    assert (
        await client.put(
            f"/api/v1/knowledge-bases/{kb_pat_id}",
            headers=staff_headers,
            json={"name": "Hacked KB", "audience_role": "all"},
        )
    ).status_code == 403
    assert (await client.delete(f"/api/v1/knowledge-bases/{kb_pat_id}", headers=staff_headers)).status_code == 403
    assert (
        await client.delete(f"/api/v1/knowledge-bases/{kb_pat_id}/documents/{doc_pat_id}", headers=staff_headers)
    ).status_code == 403
    assert (await client.delete(f"/api/v1/agents/{agent_id}", headers=staff_headers)).status_code == 403

    # Also test operator CANNOT touch RAG at all
    await client.post(
        "/api/v1/tenants/me/members",
        headers=owner_headers,
        json={
            "email": f"op-{suffix}@citycare.com",
            "full_name": "Desk Operator",
            "password": "Password123!",
            "role": "operator",
        },
    )
    op_login = await client.post(
        "/api/v1/auth/login",
        json={"email": f"op-{suffix}@citycare.com", "password": "Password123!"},
    )
    op_headers = {"Authorization": f"Bearer {op_login.json()['access_token']}"}
    assert (
        await client.post(
            "/api/v1/knowledge-bases",
            headers=op_headers,
            json={"name": "Unauthorized KB", "audience_role": "all"},
        )
    ).status_code == 403

    # 6. Superadmin Public vs Private Global Role Catalog
    settings = get_settings()
    sa_login = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.superadmin_email, "password": settings.superadmin_password},
    )
    assert sa_login.status_code == 200, sa_login.text
    sa_headers = {"Authorization": f"Bearer {sa_login.json()['access_token']}"}

    # Tenant cannot call superadmin role catalog endpoint
    assert (await client.get("/api/v1/roles/admin/global-templates", headers=owner_headers)).status_code == 403

    priv_tpl = await client.post(
        "/api/v1/roles/admin/global-templates",
        headers=sa_headers,
        json={
            "role_key": f"vip_concierge_{suffix}",
            "display_name": "VIP Concierge",
            "role_scope": "audience",
            "industry": "hospital",
            "template_public": False,
        },
    )
    assert priv_tpl.status_code == 201, priv_tpl.text
    tpl_id = priv_tpl.json()["id"]

    # Private role is hidden from Tenant Admin catalog
    cat_before = (await client.get("/api/v1/roles/global-templates", headers=owner_headers)).json()
    assert f"vip_concierge_{suffix}" not in {r["role_key"] for r in cat_before}

    # Superadmin switches template_public -> True (Admin-level Public) -> Tenant sees & imports it!
    pub_patch = await client.patch(
        f"/api/v1/roles/admin/global-templates/{tpl_id}",
        headers=sa_headers,
        json={"template_public": True},
    )
    assert pub_patch.status_code == 200
    assert pub_patch.json()["template_public"] is True

    cat_after = (await client.get("/api/v1/roles/global-templates", headers=owner_headers)).json()
    assert f"vip_concierge_{suffix}" in {r["role_key"] for r in cat_after}

    imp_res = await client.post(
        f"/api/v1/roles/global-templates/{tpl_id}/import",
        headers=owner_headers,
    )
    assert imp_res.status_code == 201, imp_res.text
    assert imp_res.json()["role_key"] == f"vip_concierge_{suffix}"
