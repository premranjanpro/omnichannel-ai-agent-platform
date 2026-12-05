import time

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.vault import decrypt_secret_dict, encrypt_secret_dict
from app.database.models import ApiConnection, ApiTool, Base, SecretVaultEntry, Tenant
from app.tools.executor import execute_api_tool
from app.tools.openapi_importer import parse_openapi_bundle


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with SessionLocal() as session:
        yield session
    await engine.dispose()


def test_phase2_deep_openapi31_oneof_anyof_allof_arrays_enums_and_multipart():
    spec = {
        "openapi": "3.1.0",
        "info": {"title": "Hospital & School Spec", "version": "2.0.0"},
        "servers": [{"url": "https://api.example.com"}],
        "components": {
            "securitySchemes": {
                "oauth": {
                    "type": "oauth2",
                    "flows": {"clientCredentials": {"tokenUrl": "https://auth.example.com/token"}},
                }
            },
            "schemas": {
                "BaseBooking": {
                    "type": "object",
                    "required": ["patient_id"],
                    "properties": {"patient_id": {"type": "string"}},
                },
                "CardPayment": {"type": "object", "properties": {"card_last4": {"type": "string"}}},
                "UpiPayment": {"type": "object", "properties": {"upi_id": {"type": "string"}}},
                "BookingInput": {
                    "allOf": [
                        {"$ref": "#/components/schemas/BaseBooking"},
                        {
                            "type": "object",
                            "required": ["tags", "payment"],
                            "properties": {
                                "tags": {"type": "array", "items": {"type": "string", "enum": ["urgent", "vip"]}},
                                "payment": {"oneOf": [{"$ref": "#/components/schemas/CardPayment"}, {"$ref": "#/components/schemas/UpiPayment"}]},
                            },
                        },
                    ]
                },
            },
        },
        "paths": {
            "/patients/{patient_id}/records": {
                "get": {
                    "operationId": "getPatientRecords",
                    "summary": "<b>Fetch</b>   patient records",
                    "parameters": [
                        {"name": "patient_id", "in": "path", "required": True, "schema": {"type": "string"}},
                        {"name": "X-Clinic-Code", "in": "header", "required": True, "schema": {"type": "string"}},
                        {"name": "session_pref", "in": "cookie", "required": False, "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/bookings": {
                "post": {
                    "operationId": "createHospitalBooking",
                    "summary": "Create booking",
                    "requestBody": {
                        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/BookingInput"}}}
                    },
                    "responses": {"201": {"description": "OK"}},
                }
            },
            "/documents/upload": {
                "post": {
                    "operationId": "uploadPatientReport",
                    "summary": "Upload lab report",
                    "requestBody": {
                        "content": {
                            "multipart/form-data": {
                                "schema": {
                                    "type": "object",
                                    "required": ["file", "patient_id"],
                                    "properties": {
                                        "file": {"type": "string", "format": "binary"},
                                        "patient_id": {"type": "string"},
                                    },
                                }
                            }
                        }
                    },
                    "responses": {"200": {"description": "Uploaded"}},
                }
            },
        },
    }

    bundle = parse_openapi_bundle(spec)
    assert bundle.security_schemes[0].auth_type == "oauth2"
    assert bundle.security_schemes[0].token_url == "https://auth.example.com/token"
    tmap = {t.name: t for t in bundle.tools}

    rec = tmap["getpatientrecords"]
    assert rec.description == "Fetch patient records"
    assert rec.parameters_schema["properties"]["X-Clinic-Code"]["in"] == "header"
    assert rec.parameters_schema["properties"]["session_pref"]["in"] == "cookie"

    book = tmap["createhospitalbooking"]
    assert "patient_id" in book.parameters_schema["required"]
    assert "tags" in book.parameters_schema["required"]
    assert book.parameters_schema["properties"]["tags"]["items"]["enum"] == ["urgent", "vip"]
    assert len(book.parameters_schema["properties"]["payment"]["oneOf"]) == 2

    up = tmap["uploadpatientreport"]
    assert up.content_type == "multipart/form-data"
    assert up.parameters_schema["x_content_type"] == "multipart/form-data"
    assert up.parameters_schema["properties"]["file"]["in"] == "multipart"


@pytest.mark.asyncio
async def test_phase2_oauth2_refresh_header_cookie_and_multipart_execution(db_session: AsyncSession):
    tenant = Tenant(name="Phase2 Hosp", slug="p2-hosp")
    db_session.add(tenant)
    await db_session.flush()

    vault = SecretVaultEntry(
        tenant_id=tenant.id,
        scope="api_connection",
        name="oauth-p2",
        encrypted_blob=encrypt_secret_dict(
            {
                "access_token": "expired-token",
                "refresh_token": "ref-123",
                "client_id": "cid",
                "client_secret": "csec",
                "token_url": "https://auth.example.com/token",
                "expires_at": str(int(time.time()) - 120),
            }
        ),
    )
    db_session.add(vault)
    await db_session.flush()

    conn = ApiConnection(
        tenant_id=tenant.id,
        name="Hospital API",
        base_url="https://clinic.example.com",
        auth_type="oauth2",
        vault_entry_id=vault.id,
        allow_private_network=True,
    )
    db_session.add(conn)
    await db_session.flush()

    get_tool = ApiTool(
        tenant_id=tenant.id,
        connection_id=conn.id,
        name="get_records",
        description="Get records",
        http_method="GET",
        path="/patients/{patient_id}/records",
        parameters_schema={
            "type": "object",
            "properties": {
                "patient_id": {"type": "string", "in": "path"},
                "X-Clinic-Code": {"type": "string", "in": "header"},
                "session_pref": {"type": "string", "in": "cookie"},
            },
            "required": ["patient_id", "X-Clinic-Code"],
        },
        risk_level="read",
        status="approved",
    )
    upload_tool = ApiTool(
        tenant_id=tenant.id,
        connection_id=conn.id,
        name="upload_report",
        description="Upload report",
        http_method="POST",
        path="/documents/upload",
        parameters_schema={
            "type": "object",
            "x_content_type": "multipart/form-data",
            "properties": {
                "file": {"type": "string", "format": "binary", "in": "multipart"},
                "patient_id": {"type": "string", "in": "multipart"},
            },
            "required": ["file", "patient_id"],
        },
        risk_level="write",
        requires_confirmation=False,
        status="approved",
    )
    db_session.add_all([get_tool, upload_tool])
    await db_session.commit()

    seen = {"auth": "", "clinic_hdr": "", "cookie": "", "multipart_ct": ""}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "auth.example.com":
            return httpx.Response(200, json={"access_token": "fresh-oauth-jwt", "expires_in": 3600})
        if request.method == "GET":
            seen["auth"] = request.headers.get("Authorization", "")
            seen["clinic_hdr"] = request.headers.get("X-Clinic-Code", "")
            seen["cookie"] = request.headers.get("Cookie", "")
            return httpx.Response(200, json={"records": ["cbc"]})
        seen["multipart_ct"] = request.headers.get("Content-Type", "")
        return httpx.Response(200, json={"uploaded": True})

    transport = httpx.MockTransport(handler)
    r1 = await execute_api_tool(
        db_session,
        tenant_id=tenant.id,
        tool=get_tool,
        connection=conn,
        arguments={"patient_id": "P-9", "X-Clinic-Code": "CLN-1", "session_pref": "hi"},
        transport=transport,
    )
    assert r1.status == "success"
    assert seen["auth"] == "Bearer fresh-oauth-jwt"
    assert seen["clinic_hdr"] == "CLN-1"
    assert "session_pref=hi" in seen["cookie"]

    await db_session.refresh(vault)
    assert decrypt_secret_dict(vault.encrypted_blob)["access_token"] == "fresh-oauth-jwt"

    r2 = await execute_api_tool(
        db_session,
        tenant_id=tenant.id,
        tool=upload_tool,
        connection=conn,
        arguments={"file": "pdf-bytes", "patient_id": "P-9"},
        transport=transport,
    )
    assert r2.status == "success"
    assert "multipart/form-data" in seen["multipart_ct"]
