import pytest


@pytest.mark.asyncio
async def test_tenant_export_and_gdpr_data_deletion_and_rag_url_ssrf(client) -> None:
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Export Co",
            "tenant_slug": "export-co-41",
            "full_name": "Owner",
            "email": "owner@exportco.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # 1. Create KB and verify SSRF protection blocks localhost/metadata URLs
    kb_res = await client.post(
        "/api/v1/knowledge-bases",
        headers=headers,
        json={"name": "Website FAQ", "description": "Public FAQ"},
    )
    assert kb_res.status_code == 201
    kb_id = kb_res.json()["id"]

    ssrf_res = await client.post(
        f"/api/v1/knowledge-bases/{kb_id}/ingest-url",
        headers=headers,
        json={"url": "http://169.254.169.254/latest/meta-data/"},
    )
    assert ssrf_res.status_code == 400
    assert "Blocked" in ssrf_res.json()["detail"]

    # 2. Export tenant data (no secrets exposed)
    exp = await client.get("/api/v1/tenants/me/export", headers=headers)
    assert exp.status_code == 200
    data = exp.json()
    assert data["tenant"]["slug"] == "export-co-41"
    assert len(data["knowledge_bases"]) == 1
    assert "encrypted_blob" not in str(data)

    # 3. GDPR deletion requires ?confirm=DELETE
    bad_del = await client.delete("/api/v1/tenants/me/data", headers=headers)
    assert bad_del.status_code == 400

    ok_del = await client.delete("/api/v1/tenants/me/data?confirm=DELETE", headers=headers)
    assert ok_del.status_code == 200
    assert ok_del.json()["status"] == "deleted"
