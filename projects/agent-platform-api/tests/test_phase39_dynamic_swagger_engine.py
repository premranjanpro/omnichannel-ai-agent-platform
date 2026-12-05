import json
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.vault import encrypt_secret_dict
from app.database.models import ApiConnection, ApiTool, Base, SecretVaultEntry, Tenant
from app.llm.base import ToolSpec
from app.tools.discovery import discover_relevant_tools, search_tools_catalog
from app.tools.executor import execute_api_tool
from app.tools.openapi_importer import diff_openapi_tools, parse_openapi_bundle
from app.tools.ssrf import SSRFBlockedError, validate_outbound_url
from app.tools.unified_registry import RegisteredToolBinding


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with SessionLocal() as session:
        yield session
    await engine.dispose()


CAB_OPENAPI_3 = {
    "openapi": "3.0.3",
    "info": {"title": "Cab Planner API", "version": "1.2.0"},
    "servers": [{"url": "https://cab.example.com/v1"}],
    "components": {
        "securitySchemes": {
            "bearerAuth": {"type": "http", "scheme": "bearer"},
        },
        "schemas": {
            "BookingRequest": {
                "type": "object",
                "required": ["pickup", "drop", "vehicle_type"],
                "properties": {
                    "pickup": {"type": "string", "example": "Patna Airport"},
                    "drop": {"type": "string", "example": "Boring Road"},
                    "vehicle_type": {"type": "string", "enum": ["sedan", "suv", "mini"]},
                },
            }
        },
    },
    "paths": {
        "/vehicles/search": {
            "get": {
                "operationId": "searchAvailableVehicles",
                "summary": "Search available cab vehicles by location and date",
                "parameters": [
                    {"name": "pickup", "in": "query", "required": True, "schema": {"type": "string"}},
                    {"name": "date", "in": "query", "required": False, "schema": {"type": "string"}},
                ],
                "responses": {"200": {"description": "OK"}},
            }
        },
        "/fare/calculate": {
            "post": {
                "operationId": "calculateFare",
                "summary": "Calculate cab trip fare estimate",
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["pickup", "drop"],
                                "properties": {
                                    "pickup": {"type": "string"},
                                    "drop": {"type": "string"},
                                },
                            }
                        }
                    }
                },
                "responses": {"200": {"description": "OK"}},
            }
        },
        "/bookings": {
            "post": {
                "operationId": "createBooking",
                "summary": "Create a new cab booking",
                "requestBody": {
                    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/BookingRequest"}}}
                },
                "responses": {"201": {"description": "Created"}},
            }
        },
        "/bookings/{booking_id}/cancel": {
            "post": {
                "operationId": "cancelBooking",
                "summary": "Cancel an existing cab booking",
                "parameters": [{"name": "booking_id", "in": "path", "required": True, "schema": {"type": "string"}}],
                "responses": {"200": {"description": "Cancelled"}},
            }
        },
        "/driver/location/{driver_id}": {
            "get": {
                "operationId": "getDriverLocation",
                "summary": "Fetch live driver GPS coordinates",
                "parameters": [{"name": "driver_id", "in": "path", "required": True, "schema": {"type": "string"}}],
                "responses": {"200": {"description": "OK"}},
            }
        },
    },
}


HOSPITAL_SWAGGER_2_YAML = """
swagger: "2.0"
info:
  title: Hospital Appointment API
  version: "2.0.1"
host: clinic.example.com
basePath: /api
schemes:
  - https
securityDefinitions:
  ApiKeyAuth:
    type: apiKey
    in: header
    name: X-Hospital-Key
definitions:
  AppointmentInput:
    type: object
    required: [doctor_id, slot_time, patient_name]
    properties:
      doctor_id:
        type: string
      slot_time:
        type: string
      patient_name:
        type: string
paths:
  /doctors:
    get:
      operationId: searchDoctors
      summary: Search doctors by specialization
      parameters:
        - name: specialty
          in: query
          required: true
          type: string
      responses:
        "200":
          description: Doctor list
  /appointments:
    post:
      operationId: bookAppointment
      summary: Book a hospital doctor appointment
      parameters:
        - name: body
          in: body
          required: true
          schema:
            $ref: "#/definitions/AppointmentInput"
      responses:
        "201":
          description: Booked
  /appointments/{id}:
    delete:
      operationId: cancelAppointment
      summary: Cancel a patient appointment
      parameters:
        - name: id
          in: path
          required: true
          type: string
      responses:
        "200":
          description: Cancelled
"""


TRAVEL_OPENAPI_3_1 = {
    "openapi": "3.1.0",
    "info": {"title": "Wanderlust Travel API", "version": "3.0.0"},
    "servers": [{"url": "https://travel.example.com"}],
    "paths": {
        "/packages/search": {
            "get": {
                "operationId": "searchPackages",
                "summary": "Search holiday tour packages by destination",
                "parameters": [{"name": "destination", "in": "query", "required": True, "schema": {"type": "string"}}],
                "responses": {"200": {"description": "OK"}},
            }
        },
        "/quotations": {
            "post": {
                "operationId": "generateQuotation",
                "summary": "Generate travel quotation and hotel availability",
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["package_id", "travelers"],
                                "properties": {
                                    "package_id": {"type": "string"},
                                    "travelers": {"type": "integer"},
                                },
                            }
                        }
                    }
                },
                "responses": {"200": {"description": "OK"}},
            }
        },
        "/tours/book": {
            "post": {
                "operationId": "bookTour",
                "summary": "Book a confirmed travel tour package",
                "responses": {"201": {"description": "OK"}},
            }
        },
    },
}


def test_three_industries_openapi_and_swagger_import():
    cab = parse_openapi_bundle(CAB_OPENAPI_3)
    assert cab.base_url == "https://cab.example.com/v1"
    assert cab.security_schemes[0].auth_type == "bearer"
    cab_map = {t.name: t for t in cab.tools}
    assert cab_map["searchavailablevehicles"].risk_level == "read"
    assert cab_map["createbooking"].risk_level == "write_confirm"
    assert cab_map["createbooking"].requires_confirmation is True
    assert cab_map["cancelbooking"].risk_level == "sensitive"
    assert cab_map["cancelbooking"].requires_confirmation is True
    assert cab_map["getdriverlocation"].risk_level == "restricted"
    assert "pickup" in cab_map["createbooking"].parameters_schema["required"]

    hosp = parse_openapi_bundle(HOSPITAL_SWAGGER_2_YAML)
    assert hosp.base_url == "https://clinic.example.com/api"
    assert hosp.security_schemes[0].auth_type == "api_key"
    assert hosp.security_schemes[0].header_name == "X-Hospital-Key"
    hosp_map = {t.name: t for t in hosp.tools}
    assert "doctor_id" in hosp_map["bookappointment"].parameters_schema["required"]
    assert hosp_map["cancelappointment"].requires_confirmation is True

    travel = parse_openapi_bundle(TRAVEL_OPENAPI_3_1)
    assert travel.base_url == "https://travel.example.com"
    assert len(travel.tools) == 3


def test_tool_discovery_over_120_tools():
    bindings: dict[str, RegisteredToolBinding] = {}
    for i in range(115):
        name = f"admin_report_endpoint_{i}"
        bindings[name] = RegisteredToolBinding(
            spec=ToolSpec(
                name=name,
                description=f"Internal admin report generator #{i}",
                parameters_schema={"type": "object", "properties": {"report_id": {"type": "string"}}},
            ),
            kind="openapi",
            raw_tool_name=name,
        )

    cab = parse_openapi_bundle(CAB_OPENAPI_3)
    for pt in cab.tools:
        api_tool = ApiTool(
            id=uuid4(),
            tenant_id=uuid4(),
            connection_id=uuid4(),
            name=pt.name,
            description=pt.description,
            http_method=pt.http_method,
            path=pt.path,
            parameters_schema=pt.parameters_schema,
            risk_level=pt.risk_level,
            requires_confirmation=pt.requires_confirmation,
            status="approved",
        )
        bindings[pt.name] = RegisteredToolBinding(
            spec=ToolSpec(name=pt.name, description=pt.description, parameters_schema=pt.parameters_schema),
            kind="openapi",
            raw_tool_name=pt.name,
            api_tool=api_tool,
        )

    selected = discover_relevant_tools("Kal Patna airport se cab chahiye aur fare batao", bindings, top_k=10)
    selected_names = {s.name for s in selected}
    assert len(selected) <= 10
    assert "searchavailablevehicles" in selected_names
    assert "calculatefare" in selected_names
    assert "getdriverlocation" not in selected_names  # restricted excluded

    catalog_hits = search_tools_catalog("cab booking", bindings, limit=5)
    assert any(h["name"] == "createbooking" for h in catalog_hits)


def test_swagger_version_diffing():
    cab = parse_openapi_bundle(CAB_OPENAPI_3)
    existing = [
        {
            "name": t.name,
            "http_method": t.http_method,
            "path": t.path,
            "parameters_schema": t.parameters_schema,
        }
        for t in cab.tools
    ]
    v2 = json.loads(json.dumps(CAB_OPENAPI_3))
    del v2["paths"]["/driver/location/{driver_id}"]
    v2["paths"]["/vehicles/search"]["get"]["parameters"].append(
        {"name": "city", "in": "query", "required": True, "schema": {"type": "string"}}
    )
    v2["paths"]["/invoices/{id}"] = {
        "get": {"operationId": "getInvoice", "summary": "Get booking invoice"}
    }
    diff = diff_openapi_tools(existing, parse_openapi_bundle(v2).tools)
    assert diff["has_breaking_changes"] is True
    assert len(diff["added"]) == 1
    assert len(diff["removed"]) == 1
    assert len(diff["changed"]) == 1


@pytest.mark.asyncio
async def test_executor_validation_auth_idempotency_retry_and_response_shaping(db_session: AsyncSession):
    tenant = Tenant(name="Metro Cabs", slug="metro-cabs-test")
    db_session.add(tenant)
    await db_session.flush()

    vault = SecretVaultEntry(
        tenant_id=tenant.id,
        scope="api_connection",
        name="cab-secret",
        encrypted_blob=encrypt_secret_dict({"token": "super-secret-jwt"}),
    )
    db_session.add(vault)
    await db_session.flush()

    conn = ApiConnection(
        tenant_id=tenant.id,
        name="Cab API",
        base_url="https://cab.example.com",
        auth_type="bearer",
        vault_entry_id=vault.id,
        allow_private_network=True,
    )
    db_session.add(conn)
    await db_session.flush()

    book_tool = ApiTool(
        tenant_id=tenant.id,
        connection_id=conn.id,
        name="create_booking",
        description="Create booking",
        http_method="POST",
        path="/bookings",
        parameters_schema={
            "type": "object",
            "properties": {"pickup": {"type": "string"}, "drop": {"type": "string"}},
            "required": ["pickup", "drop"],
        },
        risk_level="write",
        status="approved",
        response_mapping_json={"fields": ["booking_id", "status"]},
    )
    db_session.add(book_tool)
    await db_session.commit()

    # 1. Schema validation catches missing required field BEFORE HTTP call
    bad = await execute_api_tool(
        db_session,
        tenant_id=tenant.id,
        tool=book_tool,
        connection=conn,
        arguments={"pickup": "Patna Airport"},
    )
    assert bad.status == "validation_error"
    assert bad.http_status == 422

    # 2. Mock transport verifies Bearer auth, retry on 503, response field filtering, and idempotency
    calls = {"count": 0, "auth": "", "idem": ""}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        calls["auth"] = request.headers.get("Authorization", "")
        calls["idem"] = request.headers.get("Idempotency-Key", "")
        if calls["count"] == 1:
            return httpx.Response(503, json={"error": "temporary"})
        return httpx.Response(
            201,
            json={"booking_id": "BK-101", "status": "confirmed", "internal_debug_blob": "huge-noise"},
        )

    transport = httpx.MockTransport(handler)
    conv_id = uuid4()

    ok1 = await execute_api_tool(
        db_session,
        tenant_id=tenant.id,
        tool=book_tool,
        connection=conn,
        arguments={"pickup": "Patna Airport", "drop": "Boring Road"},
        conversation_id=conv_id,
        confirmed=True,
        transport=transport,
    )
    assert ok1.status == "success"
    assert calls["count"] == 2  # retried once after 503
    assert calls["auth"] == "Bearer super-secret-jwt"
    assert calls["idem"] != ""
    assert ok1.data == {"booking_id": "BK-101", "status": "confirmed"}  # internal_debug_blob filtered out

    # Duplicate call in same conversation returns idempotent cached result without hitting API again
    ok2 = await execute_api_tool(
        db_session,
        tenant_id=tenant.id,
        tool=book_tool,
        connection=conn,
        arguments={"pickup": "Patna Airport", "drop": "Boring Road"},
        conversation_id=conv_id,
        confirmed=True,
        transport=transport,
    )
    assert ok2.status == "success"
    assert calls["count"] == 2


def test_ssrf_blocks_metadata_and_localhost():
    with pytest.raises(SSRFBlockedError):
        validate_outbound_url("http://169.254.169.254/latest/meta-data/")
    with pytest.raises(SSRFBlockedError):
        validate_outbound_url("http://127.0.0.1:8000/secret")
