import hashlib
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
    token_url: str | None = None


@dataclass
class ParsedOpenAPITool:
    name: str
    description: str
    http_method: str
    path: str
    parameters_schema: dict[str, Any]
    risk_level: str  # "read" | "write" | "write_confirm" | "sensitive" | "restricted"
    requires_confirmation: bool = False
    content_type: str = "application/json"
    example_input: dict[str, Any] = field(default_factory=dict)
    example_output: dict[str, Any] = field(default_factory=dict)
    operation_id: str = ""
    schema_hash: str = ""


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


def _normalize_description(raw: str) -> str:
    clean = re.sub(r"<[^>]+>", " ", raw or "")
    return re.sub(r"\s+", " ", clean).strip()[:1000]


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


def _resolve_ref(
    spec: dict[str, Any],
    node: Any,
    seen: set[str] | None = None,
    depth: int = 0,
) -> Any:
    """Deeply resolve local $ref, allOf, oneOf, anyOf, arrays, and nested object properties."""
    if depth > 8 or not isinstance(node, dict):
        return node
    seen = seen or set()

    if "$ref" in node and isinstance(node["$ref"], str):
        ref = node["$ref"].strip()
        if not ref.startswith("#/"):
            raise ValueError(f"External $ref is not allowed by security policy: '{ref}'")
        if ref in seen:
            return {"type": "object", "description": f"Circular reference to {ref}"}
        seen = seen | {ref}
        target: Any = spec
        for part in ref[2:].split("/"):
            part_unescaped = part.replace("~1", "/").replace("~0", "~")
            if isinstance(target, dict) and part_unescaped in target:
                target = target[part_unescaped]
            else:
                target = {}
                break
        return _resolve_ref(spec, target, seen, depth + 1)

    if "allOf" in node and isinstance(node["allOf"], list):
        _LOWER_BOUNDS = ("minLength", "minimum", "exclusiveMinimum", "minItems", "minProperties")
        _UPPER_BOUNDS = ("maxLength", "maximum", "exclusiveMaximum", "maxItems", "maxProperties")
        _CONSTRAINT_KEYS = (
            *_LOWER_BOUNDS,
            *_UPPER_BOUNDS,
            "multipleOf",
            "pattern",
            "enum",
            "format",
            "default",
            "uniqueItems",
            "additionalProperties",
            "nullable",
            "readOnly",
            "writeOnly",
        )

        def _merge_constraint_dict(dst: dict[str, Any], src: dict[str, Any]) -> dict[str, Any]:
            out = dict(dst)
            for k, v in src.items():
                if k in _LOWER_BOUNDS and k in out and isinstance(out[k], (int, float)) and isinstance(v, (int, float)):
                    out[k] = max(out[k], v)
                elif k in _UPPER_BOUNDS and k in out and isinstance(out[k], (int, float)) and isinstance(v, (int, float)):
                    out[k] = min(out[k], v)
                elif k == "enum" and k in out and isinstance(out[k], list) and isinstance(v, list):
                    out[k] = [item for item in out[k] if item in v]
                else:
                    out[k] = v
            return out

        merged_props: dict[str, Any] = {}
        merged_req: list[str] = []
        merged_desc = node.get("description", "")
        merged_type = node.get("type")
        extra_meta: dict[str, Any] = {k: node[k] for k in _CONSTRAINT_KEYS if k in node}
        for sub in node["allOf"]:
            resolved_sub = _resolve_ref(spec, sub, seen, depth + 1)
            if isinstance(resolved_sub, dict):
                if not merged_type and resolved_sub.get("type"):
                    merged_type = resolved_sub["type"]
                for prop_name, prop_schema in (resolved_sub.get("properties") or {}).items():
                    if (
                        prop_name in merged_props
                        and isinstance(merged_props[prop_name], dict)
                        and isinstance(prop_schema, dict)
                    ):
                        merged_props[prop_name] = _merge_constraint_dict(merged_props[prop_name], prop_schema)
                    else:
                        merged_props[prop_name] = prop_schema
                for r in resolved_sub.get("required") or []:
                    if r not in merged_req:
                        merged_req.append(r)
                if not merged_desc and resolved_sub.get("description"):
                    merged_desc = resolved_sub["description"]
                sub_meta = {k: resolved_sub[k] for k in _CONSTRAINT_KEYS if k in resolved_sub}
                extra_meta = _merge_constraint_dict(extra_meta, sub_meta)
        result: dict[str, Any] = {
            "type": merged_type or "object",
            "description": _normalize_description(str(merged_desc)),
            **extra_meta,
        }
        if merged_props or (merged_type in (None, "object")):
            result["properties"] = merged_props
            result["required"] = merged_req
        return result

    for composite_key in ("oneOf", "anyOf"):
        if composite_key in node and isinstance(node[composite_key], list):
            resolved_variants = [
                _resolve_ref(spec, v, seen, depth + 1)
                for v in node[composite_key]
                if isinstance(v, dict)
            ]
            # Filter out OpenAPI 3.1 null variant when present
            non_null = [v for v in resolved_variants if v.get("type") != "null"]
            variants = non_null or resolved_variants
            if len(variants) == 1:
                return variants[0]
            return {
                **{k: v for k, v in node.items() if k != composite_key},
                composite_key: variants,
            }

    out = dict(node)
    if "properties" in out and isinstance(out["properties"], dict):
        out["properties"] = {
            k: _resolve_ref(spec, v, seen, depth + 1)
            for k, v in out["properties"].items()
        }
    if "items" in out and isinstance(out["items"], dict):
        out["items"] = _resolve_ref(spec, out["items"], seen, depth + 1)
    return out


def _normalize_prop_schema(prop_def: Any, location: str) -> dict[str, Any]:
    if not isinstance(prop_def, dict):
        return {"type": "string", "in": location}
    entry: dict[str, Any] = {"in": location}
    if "oneOf" in prop_def:
        entry["oneOf"] = prop_def["oneOf"]
    elif "anyOf" in prop_def:
        entry["anyOf"] = prop_def["anyOf"]
    else:
        p_type = prop_def.get("type", "string")
        # Preserve OpenAPI 3.1 union type arrays (e.g. ["string", "null"])
        entry["type"] = p_type
    if prop_def.get("format"):
        entry["format"] = prop_def["format"]
    if prop_def.get("description"):
        entry["description"] = _normalize_description(str(prop_def["description"]))
    if prop_def.get("enum"):
        entry["enum"] = prop_def["enum"]
    if prop_def.get("items"):
        entry["items"] = prop_def["items"]
    if prop_def.get("properties"):
        entry["properties"] = prop_def["properties"]
        if prop_def.get("required"):
            entry["required"] = prop_def["required"]
    for constraint_key in (
        "additionalProperties",
        "pattern",
        "minLength",
        "maxLength",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minItems",
        "maxItems",
        "uniqueItems",
        "minProperties",
        "maxProperties",
        "default",
        "nullable",
        "readOnly",
        "writeOnly",
    ):
        if constraint_key in prop_def:
            entry[constraint_key] = prop_def[constraint_key]
    return entry


def _extract_security_schemes(spec: dict[str, Any]) -> list[ParsedSecurityScheme]:
    schemes: list[ParsedSecurityScheme] = []
    raw_schemes = (spec.get("components") or {}).get("securitySchemes") or {}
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
            flows = cfg.get("flows") or {}
            flow_cfg = (
                flows.get("clientCredentials")
                or flows.get("authorizationCode")
                or flows.get("password")
                or {}
            )
            token_url = cfg.get("tokenUrl") or flow_cfg.get("tokenUrl")
            schemes.append(
                ParsedSecurityScheme(
                    name=str(name),
                    auth_type="oauth2",
                    header_name="Authorization",
                    location="header",
                    token_url=str(token_url) if token_url else None,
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
    if depth > 4 or not isinstance(schema, dict):
        return None
    schema = _resolve_ref(spec, schema)
    if not isinstance(schema, dict):
        return None
    if "example" in schema:
        return schema["example"]
    if schema.get("oneOf"):
        return _example_from_schema(spec, schema["oneOf"][0], depth + 1)
    if schema.get("anyOf"):
        return _example_from_schema(spec, schema["anyOf"][0], depth + 1)
    s_type = schema.get("type", "string")
    if isinstance(s_type, list):
        s_type = next((t for t in s_type if t != "null"), "string")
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


def _classify_risk(
    method: str,
    path: str,
    name: str,
    description: str,
    *,
    op_meta: dict[str, Any] | None = None,
) -> tuple[str, bool]:
    """Classify tool risk using explicit OpenAPI extensions, OAuth scopes, HTTP method, and keywords."""
    if op_meta:
        explicit = str(op_meta.get("x-risk-level") or "").strip().lower()
        if explicit in {"read", "write", "write_confirm", "sensitive", "restricted"}:
            return explicit, explicit in {"write_confirm", "sensitive", "restricted"}
        for sec in op_meta.get("security") or []:
            if isinstance(sec, dict):
                for scopes in sec.values():
                    if isinstance(scopes, list) and any(
                        any(w in str(sc).lower() for w in ("admin", "write:all", "delete", "billing"))
                        for sc in scopes
                    ):
                        return "sensitive", True
    text = f"{path} {name} {description}".lower()
    if any(k in text for k in _RESTRICTED_KEYWORDS):
        return "restricted", True
    if method == "delete" or any(k in text for k in _SENSITIVE_KEYWORDS):
        return "sensitive", True
    if method in ("post", "put", "patch"):
        return "write_confirm", True
    return "read", False


def parse_openapi_bundle(raw_spec: str | dict[str, Any]) -> ParsedOpenAPISpec:
    """Parse OpenAPI 3.0/3.1 or Swagger 2.0 (JSON or YAML) with deep schema, header/cookie, and multipart support."""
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

            summary = _normalize_description(str(op.get("summary") or ""))
            desc = _normalize_description(str(op.get("description") or ""))
            description = summary or desc or f"{method.upper()} {path}"
            if summary and desc and desc != summary:
                description = f"{summary} — {desc[:300]}"

            properties: dict[str, Any] = {}
            required: list[str] = []
            example_input: dict[str, Any] = {}
            content_type = "application/json"

            op_params = op.get("parameters") if isinstance(op.get("parameters"), list) else []
            for raw_param in [*path_params, *op_params]:
                param = _resolve_ref(spec, raw_param)
                if not isinstance(param, dict) or not param.get("name"):
                    continue
                p_name = str(param["name"])
                p_in = str(param.get("in") or "query").lower()

                if p_in == "body" and isinstance(param.get("schema"), dict):
                    body_schema = _resolve_ref(spec, param["schema"])
                    if isinstance(body_schema, dict):
                        for prop_name, prop_def in (body_schema.get("properties") or {}).items():
                            r_prop = _resolve_ref(spec, prop_def)
                            properties[prop_name] = _normalize_prop_schema(r_prop, "body")
                            example_input[prop_name] = _example_from_schema(spec, r_prop)
                        for req_field in body_schema.get("required") or []:
                            if req_field not in required:
                                required.append(req_field)
                    continue

                if p_in == "formdata":
                    content_type = "multipart/form-data"
                    p_schema = _resolve_ref(spec, param.get("schema") or param)
                    properties[p_name] = _normalize_prop_schema(p_schema, "multipart")
                    if param.get("required") and p_name not in required:
                        required.append(p_name)
                    continue

                p_schema = _resolve_ref(spec, param.get("schema") or param)
                prop_entry = _normalize_prop_schema(p_schema, p_in)
                if param.get("description") and not prop_entry.get("description"):
                    prop_entry["description"] = _normalize_description(str(param["description"]))
                properties[p_name] = prop_entry
                if param.get("required") or p_in == "path":
                    if p_name not in required:
                        required.append(p_name)
                example_input[p_name] = param.get("example") or _example_from_schema(spec, p_schema)

            req_body = _resolve_ref(spec, op.get("requestBody"))
            if isinstance(req_body, dict):
                content = req_body.get("content") or {}
                if "multipart/form-data" in content and "application/json" not in content:
                    content_type = "multipart/form-data"
                    media_obj = content.get("multipart/form-data") or {}
                    body_loc = "multipart"
                else:
                    media_obj = (
                        content.get("application/json")
                        or content.get("application/*+json")
                        or (next(iter(content.values())) if content else {})
                        or {}
                    )
                    body_loc = "body"
                body_schema = _resolve_ref(spec, media_obj.get("schema") or {})
                if isinstance(body_schema, dict):
                    for prop_name, prop_def in (body_schema.get("properties") or {}).items():
                        r_prop = _resolve_ref(spec, prop_def)
                        properties[prop_name] = _normalize_prop_schema(r_prop, body_loc)
                        example_input[prop_name] = _example_from_schema(spec, r_prop)
                    for req_field in body_schema.get("required") or []:
                        if req_field not in required:
                            required.append(req_field)

            example_output: dict[str, Any] = {}
            responses = op.get("responses") or {}
            ok_resp = _resolve_ref(spec, responses.get("200") or responses.get("201") or {})
            if isinstance(ok_resp, dict):
                resp_schema = ok_resp.get("schema")
                if not resp_schema and isinstance(ok_resp.get("content"), dict):
                    json_resp = ok_resp["content"].get("application/json") or {}
                    resp_schema = json_resp.get("schema")
                if resp_schema:
                    ex = _example_from_schema(spec, resp_schema)
                    if isinstance(ex, dict):
                        example_output = ex
                    elif ex is not None:
                        example_output = {"result": ex}

            risk_level, requires_confirmation = _classify_risk(
                method, path, name, description, op_meta=op
            )
            params_schema = {
                "type": "object",
                "properties": properties,
                "required": required,
                "x_content_type": content_type,
            }
            raw_op_id = str(op.get("operationId") or name)
            canon = json.dumps(
                {"method": method.upper(), "path": path, "schema": params_schema},
                sort_keys=True,
            ).encode("utf-8")
            schema_hash = hashlib.sha256(canon).hexdigest()[:32]
            tools.append(
                ParsedOpenAPITool(
                    name=name,
                    description=description,
                    http_method=method.upper(),
                    path=path,
                    parameters_schema=params_schema,
                    risk_level=risk_level,
                    requires_confirmation=requires_confirmation,
                    example_input=example_input,
                    example_output=example_output,
                    content_type=content_type,
                    operation_id=raw_op_id,
                    schema_hash=schema_hash,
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


def preview_openapi_import(spec: dict[str, Any]) -> dict[str, Any]:
    """Return an import preview (operations, methods, risk labels, auth schemes) before persistence."""
    parsed_tools = parse_openapi_spec(spec)
    security_schemes = list(((spec.get("components") or {}).get("securitySchemes") or spec.get("securityDefinitions") or {}).keys())
    return {
        "total_operations": len(parsed_tools),
        "security_schemes": security_schemes,
        "operations": [
            {
                "name": t.name,
                "method": t.http_method,
                "path": t.path,
                "risk_level": t.risk_level,
                "requires_confirmation": t.requires_confirmation,
                "parameter_count": len((t.parameters_schema or {}).get("properties") or {}),
            }
            for t in parsed_tools
        ],
    }


def validate_openapi_spec(spec: dict[str, Any]) -> str:
    """Validate OpenAPI 3.0/3.1 or Swagger 2.0 header and required structure."""
    if not isinstance(spec, dict):
        raise ValueError("OpenAPI spec must be a JSON/YAML object")
    openapi_ver = str(spec.get("openapi") or "").strip()
    swagger_ver = str(spec.get("swagger") or "").strip()
    if openapi_ver:
        if not (openapi_ver.startswith("3.0") or openapi_ver.startswith("3.1")):
            raise ValueError(f"Unsupported OpenAPI version '{openapi_ver}'; expected 3.0.x or 3.1.x")
        detected = openapi_ver
    elif swagger_ver:
        if swagger_ver != "2.0":
            raise ValueError(f"Unsupported Swagger version '{swagger_ver}'; expected 2.0")
        detected = "2.0"
    else:
        raise ValueError("Spec must declare 'openapi' (3.0/3.1) or 'swagger' (2.0)")

    paths = spec.get("paths")
    if not isinstance(paths, dict) or not paths:
        raise ValueError("OpenAPI spec must define a non-empty 'paths' object")
    return detected


def extract_paginated_response(data: Any, mapping: dict[str, Any] | None) -> dict[str, Any]:
    """Extract paginated items and cursor metadata using explicit response_mapping_json config."""
    if not mapping or not isinstance(data, dict):
        return {"items": data if isinstance(data, list) else [data], "next_cursor": None}

    def _walk(obj: Any, dotted: str | None) -> Any:
        if not dotted:
            return None
        cur = obj
        for part in dotted.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                return None
        return cur

    items = _walk(data, mapping.get("items_path"))
    if items is None:
        items = data.get("items") or data.get("results") or data.get("data") or []
    next_cursor = _walk(data, mapping.get("next_cursor_path"))
    return {"items": items, "next_cursor": next_cursor}


async def deprecate_and_bump_tool_version(
    db: Any,
    *,
    old_tool: Any,
    new_parameters_schema: dict[str, Any],
    new_description: str,
) -> Any:
    """Preserve old ApiTool version as deprecated and create an immutable bumped version."""
    from app.database.models import ApiTool
    from app.tools.effects import ToolStatus

    base_name = old_tool.name.split("__v")[0]
    old_ver = old_tool.version or 1
    old_tool.status = ToolStatus.DISABLED.value
    old_tool.name = f"{base_name}__v{old_ver}"
    await db.flush()

    bumped = ApiTool(
        tenant_id=old_tool.tenant_id,
        connection_id=old_tool.connection_id,
        name=base_name,
        description=new_description,
        http_method=old_tool.http_method,
        path=old_tool.path,
        parameters_schema=new_parameters_schema,
        risk_level=old_tool.risk_level,
        requires_confirmation=old_tool.requires_confirmation,
        version=old_ver + 1,
        status=ToolStatus.APPROVED.value,
    )
    db.add(bumped)
    await db.commit()
    await db.refresh(bumped)
    return bumped


async def rollback_tool_version(
    db: Any,
    *,
    connection_id: Any,
    tool_name: str,
    target_version: int,
) -> Any:
    """Activate a previous immutable ApiTool version and deprecate other versions."""
    from app.database.models import ApiTool
    from app.tools.effects import ToolStatus
    from sqlalchemy import select

    base_name = tool_name.split("__v")[0]
    rows = (
        await db.execute(
            select(ApiTool).where(
                ApiTool.connection_id == connection_id,
                ApiTool.name.in_([base_name]) | ApiTool.name.like(f"{base_name}__v%"),
            )
        )
    ).scalars().all()
    target = None
    for r in rows:
        if r.version != target_version:
            r.status = ToolStatus.DISABLED.value
            r.name = f"{base_name}__v{r.version}"
        else:
            target = r
    await db.flush()
    if target is None:
        raise ValueError(f"Tool '{tool_name}' version {target_version} not found")
    target.status = ToolStatus.APPROVED.value
    target.name = base_name
    await db.commit()
    await db.refresh(target)
    return target
