"""Shared Workflow Definition Evaluator (expressions, interpolation, and edge routing).

Used by both graph-based `flow_engine.py` and `conversational_flow.py` so
condition evaluation and state interpolation never diverge.
"""

from __future__ import annotations

import re
from typing import Any

_TEMPLATE_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}")
_EXPR_RE = re.compile(r"^\s*([a-zA-Z0-9_.]+)\s*(==|!=|>=|<=|>|<|contains|in)\s*(.+?)\s*$")


def lookup_path(state: dict[str, Any], dotted: str) -> Any:
    cur: Any = state
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return ""
    return cur


def interpolate_value(val: Any, state: dict[str, Any]) -> Any:
    if isinstance(val, str):
        full_match = _TEMPLATE_RE.fullmatch(val.strip())
        if full_match:
            resolved = lookup_path(state, full_match.group(1))
            return resolved if resolved != "" else val
        return _TEMPLATE_RE.sub(lambda m: str(lookup_path(state, m.group(1))), val)
    if isinstance(val, dict):
        return {k: interpolate_value(v, state) for k, v in val.items()}
    if isinstance(val, list):
        return [interpolate_value(v, state) for v in val]
    return val


def strip_literal(raw: str) -> Any:
    s = raw.strip()
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        return float(s) if "." in s else int(s)
    except ValueError:
        return s


def resolve_condition_spec(cfg: dict[str, Any], *, default_var: str = "") -> tuple[str, str, Any]:
    var_name = str(cfg.get("variable") or default_var).strip()
    op = str(cfg.get("operator") or "").strip().lower()
    expected = cfg.get("value")
    if not var_name and cfg.get("conditionExpr"):
        m = _EXPR_RE.match(str(cfg["conditionExpr"]))
        if m:
            var_name = m.group(1)
            op = m.group(2).lower()
            expected = strip_literal(m.group(3))
        else:
            var_name = str(cfg["conditionExpr"]).strip()
            op = op or "truthy"
    return var_name, (op or "equals"), expected


def eval_condition(
    state: dict[str, Any],
    cfg: dict[str, Any],
    *,
    user_message: str | None = None,
    default_var: str = "",
) -> bool:
    var_name, op, expected = resolve_condition_spec(cfg, default_var=default_var)
    if user_message is not None and var_name == "last_message":
        actual = user_message
    elif "." in var_name:
        actual = lookup_path(state, var_name)
    else:
        actual = state.get(var_name)

    op_map = {
        "==": "equals",
        "eq": "equals",
        "!=": "neq",
        "not_equals": "neq",
        ">": "gt",
        ">=": "gte",
        "<": "lt",
        "<=": "lte",
    }
    norm_op = op_map.get(op, op)
    if norm_op == "equals":
        return str(actual).strip().lower() == str(expected).strip().lower()
    if norm_op == "neq":
        return str(actual).strip().lower() != str(expected).strip().lower()
    if norm_op == "contains":
        return str(expected).strip().lower() in str(actual or "").lower()
    if norm_op == "in":
        items = [x.strip().lower() for x in str(expected or "").split(",") if x.strip()]
        return str(actual or "").strip().lower() in items
    if norm_op in {"gt", "gte", "lt", "lte"}:
        try:
            a_num = float(actual)
            e_num = float(expected)
        except (TypeError, ValueError):
            return False
        if norm_op == "gt":
            return a_num > e_num
        if norm_op == "gte":
            return a_num >= e_num
        if norm_op == "lt":
            return a_num < e_num
        return a_num <= e_num
    if norm_op == "not_empty":
        return actual is not None and str(actual).strip() != ""
    if norm_op == "empty":
        return actual is None or str(actual).strip() == ""
    return bool(actual)


def pick_next_node(
    edges: list[dict[str, Any]], current_id: str, edge_label: str | None
) -> str | None:
    outgoing = [e for e in edges if e.get("source") == current_id]
    if not outgoing:
        return None
    if edge_label is not None:
        matched_edge = next(
            (e for e in outgoing if str(e.get("label", "")).strip().lower() == edge_label.lower()),
            outgoing[0],
        )
        return matched_edge.get("target")
    return outgoing[0].get("target")
