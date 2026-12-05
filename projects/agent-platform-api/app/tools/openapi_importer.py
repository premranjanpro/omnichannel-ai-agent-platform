import json
import re
from dataclasses import dataclass, field
from typing import Any

import yaml


@dataclass
class ParsedSecurityScheme:
    name: str
    auth_type: str  # "api_key" | "bearer" | "basic" | "oauth2" | "none"
    header_name: str | None = None
    location: str = "header"  # "header" | "query"


@dataclass
class ParsedOpenAPITool:
    name: str
    description: str
    http_method: str
    path: str
    parameters_schema: dict[str, Any]
    risk_level: str  # "read" | "write" | "sensitive" | "restricted"
    requires_confirmation: bool = False
    example_input: dict[str, Any] = field(default_factory=dict)
    example_output: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedOpenAPISpec:
    title: str
    version: str
    base_url: str | None
    security_schemes: list[ParsedSecurityScheme]
    tools: list[ParsedOpenAPITool]


_SENSITIVE_KEYWORDS = (
    "cancel",
    "refund",
    "payment",
    "pay",
    "charge",
    "delete",
    "remove",
    "terminate",
    "discharge",
    "prescription",
)
_RESTRICTED_KEYWORDS = (
    "admin",
    "driver/location",
    "live-location",
    "internal",
    "secret",
    "audit",
    "config",
    "settings",
)


def _sanitize_name(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", raw).strip("_").lower()
    return cleaned[:100] or "unnamed_tool"


def load_openapi_spec(raw: str | dict[str, Any]) -> dict[str, Any]:
    """Load an OpenAPI/Swagger spec from a dict, JSON string, or YAML string."""
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("Empty OpenAPI/Swagger specification")
    text = raw.strip()
    try:
        loaded = json.loads(text)
    except json.JSONDecodeError:
        try:
            loaded = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ValueError(f"Invalid JSON/YAML OpenAPI spec: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ValueError("OpenAPI spec root must be a JSON/YAML object")
    return loaded


def _resolve_ref(spec: dict[str, Any], node: Any, seen: set[str] | None = None) -> Any:
    """Resolve local $ref pointers and merge allOf schemas safely (cycle-guarded)."""
    if not isinstance(node, dict):
        return node
    seen = seen or set()
    if "$ref" in node and isinstance(node["$ref"], str):
        ref = node["$ref"]
        if ref in seen or not ref.startswith("#/"):
            return node
        seen = seen | {ref}
        parts = ref[2:].split("/")
        target: Any = spec
        for part in parts:
            part_unescaped = part.replace("~1", "/").replace("~0", "~")
            if isinstance(target, dict) and part_unescaped in target:
                target = target[part_unescaped]
            else:
                target = {}
                break
        return _resolve_ref(spec, target, seen)

    if "allOf" in node and isinstance(node["allOf"], list):
        merged_props: dict[str, Any] = {}
        merged_req: list[str] = []
        merged_desc = node.get("description", "")
        for sub in node["allOf"]:
            resolved_sub = _resolve_ref(spec, sub, seen)
            if isinstance(resolved_sub, dict):
                merged_props.update(resolved_sub.get("properties") or {})
                for r in resolved_sub.get("required") or []:
                    if r not in merged_req:
                        merged_req.append(r)
                if not merged_desc and resolved_sub.get("description"):
                    merged_desc = resolved_sub["description"]
        return {
            "type": "object",
            "description": merged_desc,
            "properties": merged_props,
            "required": merged_req,
        }
    return node


def _extract_security_schemes(spec: dict[str, Any]) -> list[ParsedSecurityScheme]:
    schemes: list[ParsedSecurityScheme] = []
    # OpenAPI 3.x
    raw_schemes = (spec.get("components") or {}).get("securitySchemes") or {}
    # Swagger 2.0
    if not raw_schemes:
        raw_schemes = spec.get("securityDefinitions") or {}

    for name, cfg in raw_schemes.items():
        if not isinstance(cfg, dict):
            continue
        s_type = str(cfg.get("type", "")).lower()
        if s_type == "apikey":
            schemes.append(
                ParsedSecurityScheme(
                    name=str(name),
                    auth_type="api_key",
                    header_name=str(cfg.get("name") or "X-API-Key"),
                    location=str(cfg.get("in") or "header"),
                )
            )
        elif s_type == "http":
            scheme = str(cfg.get("scheme", "")).lower()
            schemes.append(
                ParsedSecurityScheme(
                    name=str(name),
                    auth_type="bearer" if scheme == "bearer" else "basic" if scheme == "basic" else "bearer",
                    header_name="Authorization",
                    location="header",
                )
            )
        elif s_type == "basic":
            schemes.append(
                ParsedSecurityScheme(
                    name=str(name),
                    auth_type="basic",
                    header_name="Authorization",
                    location="header",
                )
            )
        elif s_type == "oauth2":
            schemes.append(
                ParsedSecurityScheme(
                    name=str(name),
                    auth_type="oauth2",
                    header_name="Authorization",
                    location="header",
                )
            )
    return schemes


def _extract_base_url(spec: dict[str, Any]) -> str | None:
    servers = spec.get("servers")
    if isinstance(servers, list) and servers:
        first = servers[0]
        if isinstance(first, dict) and first.get("url"):
            return str(first["url"]).rstrip("/")
    host = spec.get("host")
    if host:
        schemes = spec.get("schemes") or ["https"]
        scheme = schemes[0] if isinstance(schemes, list) and schemes else "https"
        base_path = str(spec.get("basePath") or "").rstrip("/")
        return f"{scheme}://{str(host).rstrip('/')}{base_path}"
    return None


def _example_from_schema(spec: dict[str, Any], schema: Any, depth: int = 0) -> Any:
    if depth > 3 or not isinstance(schema, dict):
        return None
    schema = _resolve_ref(spec, schema)
    if not isinstance(schema, dict):
        return None
    if "example" in schema:
        return schema["example"]
    s_type = schema.get("type", "string")
    if s_type == "object" or "properties" in schema:
        out: dict[str, Any] = {}
        for k, v in (schema.get("properties") or {}).items():
            out[k] = _example_from_schema(spec, v, depth + 1)
        return out
    if s_type == "array":
        item_ex = _example_from_schema(spec, schema.get("items") or {"type": "string"}, depth + 1)
        return [item_ex] if item_ex is not None else []
    if schema.get("enum"):
        return schema["enum"][0]
    if s_type == "integer":
        return 1
    if s_type == "number":
        return 100.0
    if s_type == "boolean":
        return True
    return "sample"


def _classify_risk(method: str, path: str, name: str, description: str) -> tuple[str, bool]:
    text = f"{path} {name} {description}".lower()
    if any(k in text for k in _RESTRICTED_KEYWORDS):
        return "restricted", True
    if method == "delete" or any(k in text for k in _SENSITIVE_KEYWORDS):
        return "sensitive", True
    if method in ("post", "put", "patch"):
        return "write_confirm", False
    return "read", False


def parse_openapi_bundle(raw_spec: str | dict[str, Any]) -> ParsedOpenAPISpec:
    """Parse OpenAPI 3.0/3.1 or Swagger 2.0 (JSON or YAML) into full metadata + AI tools."""
    spec = load_openapi_spec(raw_spec)
    paths = spec.get("paths")
    if not isinstance(paths, dict) or not paths:
        raise ValueError("Invalid OpenAPI/Swagger spec: missing or empty 'paths' object")

    info = spec.get("info") if isinstance(spec.get("info"), dict) else {}
    title = str(info.get("title") or "Imported API")
    version = str(info.get("version") or "1.0.0")
    base_url = _extract_base_url(spec)
    security_schemes = _extract_security_schemes(spec)

    tools: list[ParsedOpenAPITool] = []
    seen_names: set[str] = set()

    for path, path_item in paths.items():
        if not isinstance(path_item, dict):
            continue
        path_params = path_item.get("parameters") if isinstance(path_item.get("parameters"), list) else []

        for method in ("get", "post", "put", "patch", "delete"):
            op = path_item.get(method)
            if not isinstance(op, dict):
                continue

            op_id = op.get("operationId") or f"{method}_{path}"
            base_name = _sanitize_name(str(op_id))
            name = base_name
            suffix = 2
            while name in seen_names:
                name = f"{base_name}_{suffix}"
                suffix += 1
            seen_names.add(name)

            summary = str(op.get("summary") or "").strip()
            desc = str(op.get("description") or "").strip()
            description = summary or desc or f"{method.upper()} {path}"
            if summary and desc and desc != summary:
                description = f"{summary} — {desc[:300]}"

            properties: dict[str, Any] = {}
            required: list[str] = []
            example_input: dict[str, Any] = {}

            op_params = op.get("parameters") if isinstance(op.get("parameters"), list) else []
            for raw_param in [*path_params, *op_params]:
                param = _resolve_ref(spec, raw_param)
                if not isinstance(param, dict) or not param.get("name"):
                    continue
                p_name = str(param["name"])
                p_in = str(param.get("in") or "query")

                # Swagger 2.0 body parameter
                if p_in == "body" and isinstance(param.get("schema"), dict):
                    body_schema = _resolve_ref(spec, param["schema"])
                    if isinstance(body_schema, dict):
                        for prop_name, prop_def in (body_schema.get("properties") or {}).items():
                            r_prop = _resolve_ref(spec, prop_def)
                            p_obj: dict[str, Any] = {
                                "type": r_prop.get("type", "string") if isinstance(r_prop, dict) else "string",
                                "in": "body",
                            }
                            if isinstance(r_prop, dict):
                                if r_prop.get("description"):
                                    p_obj["description"] = r_prop["description"]
                                if r_prop.get("enum"):
                                    p_obj["enum"] = r_prop["enum"]
                            properties[prop_name] = p_obj
                            example_input[prop_name] = _example_from_schema(spec, r_prop)
                        for req_field in body_schema.get("required") or []:
                            if req_field not in required:
                                required.append(req_field)
                    continue

                p_schema = _resolve_ref(spec, param.get("schema") or {"type": param.get("type", "string")})
                if not isinstance(p_schema, dict):
                    p_schema = {"type": "string"}
                prop_entry: dict[str, Any] = {
                    "type": p_schema.get("type", "string"),
                    "in": p_in,
                    "description": str(param.get("description") or p_schema.get("description") or ""),
                }
                if p_schema.get("enum"):
                    prop_entry["enum"] = p_schema["enum"]
                properties[p_name] = prop_entry
                if param.get("required"):
                    if p_name not in required:
                        required.append(p_name)
                example_input[p_name] = param.get("example") or _example_from_schema(spec, p_schema)

            # OpenAPI 3.x requestBody
            req_body = _resolve_ref(spec, op.get("requestBody"))
            if isinstance(req_body, dict):
                content = req_body.get("content") or {}
                app_json = (
                    content.get("application/json")
                    or content.get("application/*+json")
                    or (next(iter(content.values())) if content else {})
                    or {}
                )
                body_schema = _resolve_ref(spec, app_json.get("schema") or {})
                if isinstance(body_schema, dict):
                    for prop_name, prop_def in (body_schema.get("properties") or {}).items():
                        r_prop = _resolve_ref(spec, prop_def)
                        p_obj = {
                            "type": r_prop.get("type", "string") if isinstance(r_prop, dict) else "string",
                            "in": "body",
                        }
                        if isinstance(r_prop, dict):
                            if r_prop.get("description"):
                                p_obj["description"] = r_prop["description"]
                            if r_prop.get("enum"):
                                p_obj["enum"] = r_prop["enum"]
                        properties[prop_name] = p_obj
                        example_input[prop_name] = _example_from_schema(spec, r_prop)
                    for req_field in body_schema.get("required") or []:
                        if req_field not in required:
                            required.append(req_field)

            # Extract response example (200 / 201)
            example_output: dict[str, Any] = {}
            responses = op.get("responses") or {}
            ok_resp = _resolve_ref(spec, responses.get("200") or responses.get("201") or {})
            if isinstance(ok_resp, dict):
                resp_schema = ok_resp.get("schema")  # Swagger 2.0
                if not resp_schema and isinstance(ok_resp.get("content"), dict):
                    json_resp = ok_resp["content"].get("application/json") or {}
                    resp_schema = json_resp.get("schema")
                if resp_schema:
                    ex = _example_from_schema(spec, resp_schema)
                    if isinstance(ex, dict):
                        example_output = ex
                    elif ex is not None:
                        example_output = {"result": ex}

            risk_level, requires_confirmation = _classify_risk(method, path, name, description)
            tools.append(
                ParsedOpenAPITool(
                    name=name,
                    description=description,
                    http_method=method.upper(),
                    path=path,
                    parameters_schema={
                        "type": "object",
                        "properties": properties,
                        "required": required,
                    },
                    risk_level=risk_level,
                    requires_confirmation=requires_confirmation,
                    example_input=example_input,
                    example_output=example_output,
                )
            )

    if not tools:
        raise ValueError("No HTTP operations found in OpenAPI/Swagger spec")

    return ParsedOpenAPISpec(
        title=title,
        version=version,
        base_url=base_url,
        security_schemes=security_schemes,
        tools=tools,
    )


def parse_openapi_spec(spec: dict[str, Any] | str) -> list[ParsedOpenAPITool]:
    """Backwards-compatible wrapper returning the list of parsed tools."""
    return parse_openapi_bundle(spec).tools


def diff_openapi_tools(
    existing_tools: list[dict[str, Any]],
    new_tools: list[ParsedOpenAPITool],
) -> dict[str, Any]:
    """Identify added, removed, changed, and breaking endpoint changes for Swagger version management."""
    old_by_key = {f"{t.get('http_method', 'GET').upper()} {t.get('path', '')}": t for t in existing_tools}
    new_by_key = {f"{t.http_method.upper()} {t.path}": t for t in new_tools}

    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    changed: list[dict[str, Any]] = []
    breaking_changes: list[str] = []

    for key, nt in new_by_key.items():
        if key not in old_by_key:
            added.append({"name": nt.name, "method": nt.http_method, "path": nt.path})
        else:
            ot = old_by_key[key]
            old_req = set((ot.get("parameters_schema") or {}).get("required") or [])
            new_req = set((nt.parameters_schema or {}).get("required") or [])
            newly_required = sorted(new_req - old_req)
            old_props = set(((ot.get("parameters_schema") or {}).get("properties") or {}).keys())
            new_props = set(((nt.parameters_schema or {}).get("properties") or {}).keys())
            removed_props = sorted(old_props - new_props)
            if newly_required or removed_props or old_props != new_props:
                changed.append(
                    {
                        "name": nt.name,
                        "method": nt.http_method,
                        "path": nt.path,
                        "newly_required": newly_required,
                        "removed_params": removed_props,
                    }
                )
                if newly_required:
                    breaking_changes.append(
                        f"{nt.http_method} {nt.path}: new required parameter(s) {', '.join(newly_required)}"
                    )
                if removed_props:
                    breaking_changes.append(
                        f"{nt.http_method} {nt.path}: removed parameter(s) {', '.join(removed_props)}"
                    )

    for key, ot in old_by_key.items():
        if key not in new_by_key:
            removed.append(
                {"name": ot.get("name"), "method": ot.get("http_method"), "path": ot.get("path")}
            )
            breaking_changes.append(f"Removed endpoint: {ot.get('http_method')} {ot.get('path')}")

    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "breaking_changes": breaking_changes,
        "has_breaking_changes": bool(breaking_changes),
    }
