import os
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import pytest
from app.database.models import ApiConnection, ApiTool, Tenant
from app.database.session import set_tenant_rls_context
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

POSTGRES_URL = os.getenv("POSTGRES_TEST_URL", "")


@pytest.mark.asyncio
@pytest.mark.skipif(not POSTGRES_URL, reason="Set POSTGRES_TEST_URL to run live PostgreSQL RLS integration test")
async def test_live_postgresql_rls_default_deny_and_with_check() -> None:
    admin_eng = create_async_engine(POSTGRES_URL)
    AdminSession = async_sessionmaker(admin_eng, class_=AsyncSession, expire_on_commit=False)

    async with admin_eng.begin() as conn:
        await conn.execute(
            text(
                "DO $$ BEGIN "
                "IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rls_test_user') THEN "
                "CREATE ROLE rls_test_user LOGIN PASSWORD 'rls_pass' NOSUPERUSER NOBYPASSRLS; "
                "END IF; "
                "END $$;"
            )
        )
        await conn.execute(
            text(
                "GRANT USAGE ON SCHEMA public TO rls_test_user; "
                "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO rls_test_user;"
            )
        )

    parsed = urlsplit(POSTGRES_URL)
    host_port = parsed.hostname or "postgres"
    if parsed.port:
        host_port = f"{host_port}:{parsed.port}"
    rls_url = urlunsplit((parsed.scheme, f"rls_test_user:rls_pass@{host_port}", parsed.path, parsed.query, parsed.fragment))
    rls_eng = create_async_engine(rls_url)
    RlsSession = async_sessionmaker(rls_eng, class_=AsyncSession, expire_on_commit=False)

    t1_obj = Tenant(name="Security Test Tenant 1", slug=f"rls1-{uuid4().hex[:6]}")
    t2_obj = Tenant(name="Security Test Tenant 2", slug=f"rls2-{uuid4().hex[:6]}")
    async with AdminSession() as s:
        await set_tenant_rls_context(s, tenant_id=None, is_superadmin=True)
        s.add_all([t1_obj, t2_obj])
        await s.flush()
        t1, t2 = t1_obj.id, t2_obj.id
        c1_obj = ApiConnection(tenant_id=t1, name="C1", base_url="https://a.com")
        c2_obj = ApiConnection(tenant_id=t2, name="C2", base_url="https://b.com")
        s.add_all([c1_obj, c2_obj])
        await s.flush()
        c1, c2 = c1_obj.id, c2_obj.id
        s.add_all(
            [
                ApiTool(tenant_id=t1, connection_id=c1, name="t_a", http_method="GET", path="/a", status="approved"),
                ApiTool(tenant_id=t2, connection_id=c2, name="t_b", http_method="GET", path="/b", status="approved"),
            ]
        )
        await s.commit()

    # 1. Default-deny: missing tenant context -> 0 rows
    async with RlsSession() as s:
        cnt_none = (await s.execute(text("SELECT count(*) FROM api_tools"))).scalar_one()
        assert cnt_none == 0

    # 2. Tenant 1 context -> only Tenant 1 row visible
    async with RlsSession() as s:
        await set_tenant_rls_context(s, tenant_id=t1)
        rows = (await s.execute(text("SELECT name FROM api_tools"))).scalars().all()
        assert rows == ["t_a"]

        # 3. WITH CHECK blocks cross-tenant INSERT
        blocked = False
        try:
            await s.execute(
                text(
                    "INSERT INTO api_tools (id, tenant_id, connection_id, name, description, http_method, path, parameters_schema, risk_level, status, audience_role, event_hooks_json, created_at, requires_confirmation, response_mapping_json, example_input_json, example_output_json, version) "
                    "VALUES (:id, :tid, :cid, 'evil', 'd', 'GET', '/x', '{}', 'read', 'approved', 'all', '{}', NOW(), false, '{}', '{}', '{}', 1)"
                ),
                {"id": uuid4(), "tid": t2, "cid": c2},
            )
        except Exception:
            blocked = True
        assert blocked is True

    await rls_eng.dispose()
    await admin_eng.dispose()
