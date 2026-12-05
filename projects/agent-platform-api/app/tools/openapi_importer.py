import re
from dataclasses import dataclass
from typing import Any


@dataclass
class ParsedOpenAPITool:
    name: str
    description: str
    http_method: str
    path: str
    parameters_schema: dict[str, Any]
    risk_level: str


def _sanitize_name(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", raw).strip("_").lower()
    return cleaned[:100] or "unnamed_tool"


def parse_openapi_spec(spec: dict[str, Any]) -> list[ParsedOpenAPITool]:
    """Parse an untrusted OpenAPI 3.x spec into proposed tools (all start as pending_review)."""
    paths = spec.get("paths")
    if not isinstance(paths, dict) or not paths:
        raise ValueError("Invalid OpenAPI spec: missing or empty 'paths' object")

    tools: list[ParsedOpenAPITool] = []
    seen_names: set[str] = set()

    for path, path_item in paths.items():
        if not isinstance(path_item, dict):
            continue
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

            description = str(
                op.get("summary") or op.get("description") or f"{method.upper()} {path}"
            ).strip()

            properties: dict[str, Any] = {}
            required: list[str] = []

            for param in op.get("parameters", []):
                if not isinstance(param, dict) or not param.get("name"):
                    continue
                p_name = str(param["name"])
                p_schema = param.get("schema") or {"type": "string"}
                properties[p_name] = {
                    "type": p_schema.get("type", "string"),
                    "in": param.get("in", "query"),
                    "description": param.get("description", ""),
                }
                if param.get("required"):
                    required.append(p_name)

            req_body = op.get("requestBody")
            if isinstance(req_body, dict):
                content = req_body.get("content") or {}
                app_json = content.get("application/json") or {}
                body_schema = app_json.get("schema") or {}
                if "$ref" in body_schema:
                    ref_name = body_schema["$ref"].split("/")[-1]
                    body_schema = (
                        spec.get("components", {}).get("schemas", {}).get(ref_name, {})
                    )
                for prop_name, prop_def in (body_schema.get("properties") or {}).items():
                    properties[prop_name] = {
                        "type": prop_def.get("type", "string") if isinstance(prop_def, dict) else "string",
                        "in": "body",
                    }
                for req_field in body_schema.get("required") or []:
                    if req_field not in required:
                        required.append(req_field)

            risk_level = "read" if method == "get" else "write_confirm"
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
                )
            )

    if not tools:
        raise ValueError("No HTTP operations found in OpenAPI spec")
    return tools
