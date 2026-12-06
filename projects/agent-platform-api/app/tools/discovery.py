import re
from typing import TYPE_CHECKING, Any

from app.llm.base import ToolSpec

if TYPE_CHECKING:
    from app.tools.unified_registry import RegisteredToolBinding

_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "in", "on", "at", "to", "for", "of",
    "and", "or", "with", "from", "by", "me", "my", "i", "we", "you", "ka", "ki", "ke",
    "se", "ko", "hai", "hain", "chahiye", "karna", "kro", "kal", "aaj", "please",
}


def _tokenize(text: str) -> set[str]:
    raw_tokens = re.findall(r"[a-zA-Z0-9]+", text.lower())
    tokens: set[str] = set()
    for t in raw_tokens:
        if len(t) <= 1 or t in _STOPWORDS:
            continue
        tokens.add(t)
        if t.endswith("s") and len(t) > 3:
            tokens.add(t[:-1])
        if t.endswith("ing") and len(t) > 5:
            tokens.add(t[:-3])
    return tokens


_INTENT_GROUP_KEYWORDS: dict[str, set[str]] = {
    "cancellation": {"cancel", "cancellation", "radd", "refund", "abort", "delete", "void"},
    "booking": {"book", "booking", "create", "reserve", "schedule", "appointment", "order", "confirm"},
    "search": {"search", "find", "list", "available", "slot", "doctor", "fare", "price", "estimate", "kitna", "rate"},
    "lookup": {"status", "lookup", "track", "check", "detail", "kahan", "verify"},
    "payment": {"pay", "payment", "checkout", "invoice", "wallet", "bill"},
}


def infer_intent_groups(query_tokens: set[str]) -> set[str]:
    """Infer business capability groups from natural language query tokens."""
    matched: set[str] = set()
    for group, keywords in _INTENT_GROUP_KEYWORDS.items():
        if query_tokens & keywords:
            matched.add(group)
    return matched


def score_tool_binding(query_tokens: set[str], name: str, binding: "RegisteredToolBinding") -> float:
    """Compute relevance score for a tool against a user query (intent + capability-group aware)."""
    if binding.api_tool is not None and binding.api_tool.risk_level == "restricted":
        return -1.0

    score = 0.0
    inferred_groups = infer_intent_groups(query_tokens)
    cap_group = getattr(binding.api_tool, "capability_group", None) if binding.api_tool is not None else None
    if cap_group and cap_group in inferred_groups:
        score += 4.0

    name_tokens = _tokenize(name.replace("_", " "))
    desc_tokens = _tokenize(binding.spec.description)
    props = (binding.spec.parameters_schema or {}).get("properties") or {}
    param_text = " ".join(
        f"{p_name} {(p_def or {}).get('description', '')}"
        for p_name, p_def in props.items()
        if isinstance(p_def, dict)
    )
    param_tokens = _tokenize(param_text)
    path_tokens = _tokenize(binding.api_tool.path if binding.api_tool else "")

    for qt in query_tokens:
        if qt in name_tokens:
            score += 3.0
        elif any(qt in nt or nt in qt for nt in name_tokens):
            score += 1.5
        if qt in desc_tokens:
            score += 2.0
        if qt in param_tokens:
            score += 1.5
        if qt in path_tokens:
            score += 1.5
    return score


def discover_relevant_tools(
    query: str,
    bindings: dict[str, "RegisteredToolBinding"],
    *,
    top_k: int = 12,
    always_include_names: set[str] | None = None,
) -> list[ToolSpec]:
    """Select only the top-K relevant tools for the user's query (scales to 100-500+ tools)."""
    always_include = always_include_names or set()
    filtered_items = [
        (name, b)
        for name, b in bindings.items()
        if not (b.api_tool is not None and b.api_tool.risk_level == "restricted")
    ]
    if len(filtered_items) <= top_k:
        return [b.spec for _, b in filtered_items]

    query_tokens = _tokenize(query)
    pinned: list[ToolSpec] = []
    candidates: list[tuple[float, ToolSpec]] = []

    for name, b in filtered_items:
        if name in always_include:
            pinned.append(b.spec)
            continue
        sc = score_tool_binding(query_tokens, name, b)
        candidates.append((sc, b.spec))

    candidates.sort(key=lambda pair: pair[0], reverse=True)
    remaining_slots = max(1, top_k - len(pinned))
    selected = [spec for sc, spec in candidates[:remaining_slots] if sc > 0]
    if not selected:
        selected = [spec for _, spec in candidates[:min(5, remaining_slots)]]
    return [*pinned, *selected]


def search_tools_catalog(
    query: str,
    bindings: dict[str, "RegisteredToolBinding"],
    *,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Search the tenant's full tool registry by intent/keyword."""
    query_tokens = _tokenize(query)
    scored: list[tuple[float, str, "RegisteredToolBinding"]] = []
    for name, b in bindings.items():
        sc = score_tool_binding(query_tokens, name, b)
        if sc > 0:
            scored.append((sc, name, b))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [
        {
            "name": name,
            "description": b.spec.description,
            "parameters": list(((b.spec.parameters_schema or {}).get("properties") or {}).keys()),
            "requires_confirmation": bool(b.api_tool.requires_confirmation) if b.api_tool else False,
        }
        for _, name, b in scored[:limit]
    ]
