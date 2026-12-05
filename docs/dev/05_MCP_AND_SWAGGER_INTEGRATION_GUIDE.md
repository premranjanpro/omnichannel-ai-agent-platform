# 05. MCP & Dynamic Swagger Integration Guide

## Part A: Dynamic Swagger-to-Tool Engine (`app/tools/`)
1. **Import (`openapi_importer.py`)**:
   - `parse_openapi_bundle(raw_spec)` accepts JSON or YAML strings/dicts in OpenAPI 3.0, 3.1, or Swagger 2.0 format.
   - Resolves `$ref` pointers (cycle-guarded) and `allOf` schemas, extracts `securitySchemes` / `securityDefinitions`, and generates `example_input` / `example_output`.
   - Auto-classifies risk: `read` (GET), `write_confirm` (POST/PUT/PATCH), `sensitive` (cancel/refund/payment/delete -> `requires_confirmation=True`), `restricted` (admin/driver-location/internal).
2. **Execution (`executor.py`)**:
   - Validates arguments against `parameters_schema` using `jsonschema.validate` *before* sending HTTP traffic.
   - Injects decrypted credentials from `SecretVaultEntry`.
   - Attaches `Idempotency-Key` for mutating calls and caches recent idempotent successes.
   - Retries transient `429`/`502`/`503`/`504`/network errors up to 3 attempts.
   - Shapes responses via `response_mapping_json` (`fields`, `exclude`, `max_items`).
3. **Discovery (`discovery.py`)**:
   - When an agent has >12 tools, `discover_relevant_tools` scores tools by query/name/description/parameter/path overlap and passes only the top-K relevant tools to the LLM, plus `search_available_tools`.

## Part B: Enterprise MCP Hub (`app/mcp/`)
- **Transports (`client.py`)**: `streamable_http`, `sse`, and `stdio`.
- **Distinct Primitives**: Tools (`list_tools` / `call_tool`), Resources (`list_resources` / `read_resource`), and Prompts (`list_prompts` / `get_prompt`).
- **Federation (`hub.py`)**: `get_federated_mcp_catalog` and `collect_agent_tools` merge tools across all active tenant MCP servers.
- **Resilience**: After 3 consecutive failures, `circuit_state` flips to `open`, blocks further calls until `refresh_mcp_connection` succeeds, and logs a deduplicated `PlatformIncident(source="mcp_server")`.


---

## MCP Federation Trust Model

1. **Zero Implicit Trust**: Registering a remote MCP server never grants it trust over platform policies, tool permissions, or other tenants' data.
2. **Untrusted Output Boundary**: All MCP tool/resource/prompt outputs are treated strictly as untrusted data and redacted (`redact_value`) before persistence.
3. **Transport Policy**: `streamable_http` is the primary production transport; `sse` is compatibility-only; `stdio` is disabled in production unless `mcp_stdio_sandbox_enabled=true` (isolated `--read-only --network=none --user=65534:65534` container with `MAX_STDIO_PER_TENANT=2` concurrency quota).
4. **Quarantine & Circuit Breaker**: 3 consecutive failures open the circuit breaker (`open_circuit`); 5 consecutive failures automatically quarantine the server (`status="quarantined"`).
