from pathlib import Path

import pytest

SAMPLE_PDF = (
    Path(__file__).resolve().parents[3] / "sample-data" / "school" / "school_prospectus.pdf"
)


@pytest.mark.asyncio
async def test_pdf_ingestion_hybrid_search_citations_and_isolation(client) -> None:
    assert SAMPLE_PDF.exists(), f"Sample PDF missing at {SAMPLE_PDF}"

    # Register Tenant A and Tenant B
    reg_a = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "School A",
            "tenant_slug": "school-a",
            "full_name": "Admin A",
            "email": "admin@schoola.edu",
            "password": "Password123!",
        },
    )
    headers_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

    reg_b = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "School B",
            "tenant_slug": "school-b",
            "full_name": "Admin B",
            "email": "admin@schoolb.edu",
            "password": "Password123!",
        },
    )
    headers_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}

    # 1. Create Knowledge Base in Tenant A
    kb_res = await client.post(
        "/api/v1/knowledge-bases",
        headers=headers_a,
        json={
            "name": "School Prospectus KB",
            "description": "Admissions and fees",
            "embedding_provider": "mock",
            "embedding_model": "mock-embed-v1",
            "embedding_dimensions": 128,
        },
    )
    assert kb_res.status_code == 201
    kb_id = kb_res.json()["id"]

    # 2. Upload real sample school_prospectus.pdf
    pdf_bytes = SAMPLE_PDF.read_bytes()
    upload_res = await client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=headers_a,
        files={"file": ("school_prospectus.pdf", pdf_bytes, "application/pdf")},
    )
    assert upload_res.status_code == 201
    up_data = upload_res.json()
    assert up_data["status"] == "completed"
    assert up_data["chunks_created"] >= 1

    # 3. Direct hybrid search (exact term)
    search_exact = await client.post(
        f"/api/v1/knowledge-bases/{kb_id}/search",
        headers=headers_a,
        json={"query": "What is the Class 2 admission fee?", "top_k": 3},
    )
    assert search_exact.status_code == 200
    hits = search_exact.json()
    assert len(hits) >= 1
    assert hits[0]["filename"] == "school_prospectus.pdf"
    assert hits[0]["page_number"] >= 1

    # 4. Unrelated query returns zero hits (safe no-answer)
    search_none = await client.post(
        f"/api/v1/knowledge-bases/{kb_id}/search",
        headers=headers_a,
        json={"query": "quantum mars rocket propulsion", "top_k": 3},
    )
    assert search_none.status_code == 200
    assert search_none.json() == []

    # 5. Create agent, attach KB, and chat -> verify citations returned
    agent_res = await client.post(
        "/api/v1/agents",
        headers=headers_a,
        json={"name": "School Counselor", "slug": "counselor", "industry": "school"},
    )
    agent_id = agent_res.json()["id"]

    attach_res = await client.post(
        f"/api/v1/agents/{agent_id}/knowledge-bases/{kb_id}",
        headers=headers_a,
    )
    assert attach_res.status_code == 201

    chat_res = await client.post(
        f"/api/v1/agents/{agent_id}/chat",
        headers=headers_a,
        json={"message": "What is the admission fee for Class 2?"},
    )
    assert chat_res.status_code == 200
    c_data = chat_res.json()
    assert len(c_data["citations"]) >= 1
    assert c_data["citations"][0]["filename"] == "school_prospectus.pdf"

    # 6. Cross-tenant isolation: Tenant B CANNOT search Tenant A's KB
    cross_res = await client.post(
        f"/api/v1/knowledge-bases/{kb_id}/search",
        headers=headers_b,
        json={"query": "admission fee"},
    )
    assert cross_res.status_code == 404
