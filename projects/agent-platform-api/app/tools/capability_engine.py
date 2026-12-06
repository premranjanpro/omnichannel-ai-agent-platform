from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any


@dataclass
class CapabilityDependencyEdge:
    source_tool: str
    target_tool: str
    field_mappings: dict[str, str] = field(default_factory=dict)


def classify_capability_group(name: str, path: str, method: str, description: str = "") -> str:
    """Classify an API endpoint into a standard business capability group."""
    text = f"{name} {path} {description}".lower()
    m = (method or "GET").upper()

    if any(k in text for k in ("pay", "payment", "checkout", "invoice", "razorpay", "stripe", "upi")):
        return "payment"
    if any(k in text for k in ("cancel", "refund", "void", "abort")) or m == "DELETE":
        return "cancellation"
    if any(k in text for k in ("fare", "quote", "price", "estimate", "calculate", "rate")):
        return "fare_quote"
    if any(k in text for k in ("book", "reserve", "order", "create_appointment", "schedule", "confirm")) and m in {"POST", "PUT", "PATCH"}:
        return "booking"
    if any(k in text for k in ("search", "list", "available", "slots", "find", "catalog", "menu", "rooms")):
        return "search"
    if any(k in text for k in ("status", "get_", "detail", "track", "verify", "lookup")) or m == "GET":
        return "lookup"
    return "general"


_GROUP_ORDER = ["search", "fare_quote", "booking", "payment", "lookup", "cancellation", "general"]


def build_capability_graph(tools: list[dict[str, Any]]) -> dict[str, Any]:
    """Group tools into business capabilities and infer step dependencies + I/O field mappings."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for t in tools:
        grp = t.get("capability_group") or classify_capability_group(
            str(t.get("name") or ""),
            str(t.get("path") or ""),
            str(t.get("http_method") or "GET"),
            str(t.get("description") or ""),
        )
        grouped[grp].append(t)

    edges: list[dict[str, Any]] = []
    search_tools = grouped.get("search", [])
    quote_tools = grouped.get("fare_quote", [])
    booking_tools = grouped.get("booking", [])
    payment_tools = grouped.get("payment", [])
    lookup_tools = grouped.get("lookup", [])

    # Search / Quote -> Booking mappings
    for src in search_tools + quote_tools:
        for dst in booking_tools:
            dst_props = set(((dst.get("parameters_schema") or {}).get("properties") or {}).keys())
            mappings: dict[str, str] = {}
            for cand in ("fare", "amount", "quote_id", "slot_id", "vehicle_id", "room_id"):
                if cand in dst_props:
                    mappings[cand] = f"$.steps.{src['name']}.output.{cand}"
            edges.append(
                {
                    "source_tool": src["name"],
                    "target_tool": dst["name"],
                    "field_mappings": mappings,
                }
            )

    # Booking -> Payment & Lookup mappings
    for src in booking_tools:
        for dst in payment_tools + lookup_tools:
            dst_props = set(((dst.get("parameters_schema") or {}).get("properties") or {}).keys())
            mappings = {}
            for cand in ("booking_id", "order_id", "reference_id", "amount", "fare"):
                if cand in dst_props:
                    mappings[cand] = f"$.steps.{src['name']}.output.{cand}"
            edges.append(
                {
                    "source_tool": src["name"],
                    "target_tool": dst["name"],
                    "field_mappings": mappings,
                }
            )

    ordered_groups = {g: grouped[g] for g in _GROUP_ORDER if g in grouped}
    return {
        "capabilities": ordered_groups,
        "capability_counts": {g: len(items) for g, items in ordered_groups.items()},
        "dependencies": edges,
        "recommended_tool_names": [
            t["name"]
            for g in ("search", "fare_quote", "booking", "payment", "lookup", "cancellation")
            for t in grouped.get(g, [])
        ],
    }
