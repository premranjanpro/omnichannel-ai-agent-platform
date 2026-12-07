import re
from typing import Any
from uuid import UUID

from app.autopilot.discovery import DiscoveredCapability, _tokenize, discover_tenant_capabilities, match_capabilities
from app.autopilot.schemas import BusinessBlueprint
from app.database.models import BusinessBlueprintRecord, CapabilityMatrixEntry
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

_LIVE_CLAIM_RE = re.compile(
    r"\b("
    r"live availability|checked live|confirmed your|slot is available right now|"
    r"currently available|booked successfully|tracking shows|real[- ]?time status|"
    r"just verified live|order is confirmed"
    r")\b",
    re.IGNORECASE,
)

_HONEST_DISCLAIMER_RE = re.compile(
    r"\b(cannot check|unable to check|not available|no live|don'?t have access|cannot verify|"
    r"human|operator|staff|team|manually)\b",
    re.IGNORECASE,
)


def resolve_blueprint_capabilities(
    blueprint: BusinessBlueprint,
    catalog: list[DiscoveredCapability],
) -> tuple[BusinessBlueprint, list[dict[str, Any]]]:
    """Enforce Capability Honesty in code: downgrade unbacked live_api claims automatically."""
    resolved_caps = []
    matrix_rows: list[dict[str, Any]] = []

    kb_items = [c for c in catalog if c.source_kind == "knowledge"]
    pending_items = [c for c in catalog if c.is_pending_approval]

    for cap in blueprint.capabilities:
        query = f"{cap.key} {cap.title} {cap.description}"
        live_matches = match_capabilities(query, catalog, top_k=3, live_only=True)
        # Prioritize tenant OpenAPI/MCP tools over generic built-in lifecycle tools
        strong_live = [
            (item, sc)
            for item, sc in live_matches
            if sc >= 0.34 and (item.source_kind != "builtin" or sc >= 0.6)
        ]
        strong_live.sort(
            key=lambda pair: (0 if pair[0].source_kind in {"openapi", "mcp"} else 1, -pair[1])
        )
        pending_matches = [
            (item, sc)
            for item, sc in match_capabilities(query, pending_items, top_k=2, live_only=False)
            if sc >= 0.34
        ]
        kb_matches = match_capabilities(query, kb_items, top_k=2, live_only=False)

        mode = cap.mode
        backing = list(cap.backing)
        missing = list(cap.missing)
        confidence = cap.confidence

        if strong_live:
            mode = "live_api"
            backing = [item.ref for item, _ in strong_live]
            missing = []
            confidence = max(confidence, strong_live[0][1])
        elif pending_matches:
            # Honesty rule: pending_review tools are NOT executable live_api capabilities
            pending_notes = [f"approval for {item.ref} (pending_review)" for item, _ in pending_matches]
            if kb_matches:
                mode = "knowledge_only"
                backing = [item.ref for item, _ in kb_matches]
                missing = list(dict.fromkeys([*missing, *pending_notes]))
                confidence = min(confidence, 0.7)
            else:
                mode = "unavailable"
                backing = []
                missing = list(dict.fromkeys([*missing, *pending_notes]))
                confidence = min(confidence, 0.45)
        elif mode == "live_api":
            # Code-enforced downgrade: LLM claimed live_api but no approved live tool exists
            if kb_matches:
                mode = "knowledge_only"
                backing = [item.ref for item, _ in kb_matches]
                missing = list(dict.fromkeys([*missing, f"live API for {cap.key}"]))
                confidence = min(confidence, 0.7)
            else:
                mode = "unavailable"
                backing = []
                missing = list(dict.fromkeys([*missing, f"API integration for {cap.key}"]))
                confidence = min(confidence, 0.4)
        elif mode == "knowledge_only":
            if kb_matches:
                backing = [item.ref for item, _ in kb_matches]
            elif kb_items:
                backing = [kb_items[0].ref]
            else:
                mode = "unavailable"
                backing = []
                missing = list(dict.fromkeys([*missing, f"knowledge document for {cap.key}"]))
                confidence = min(confidence, 0.4)
        elif mode == "unavailable":
            backing = []
            if not missing:
                missing = [f"integration or knowledge source for {cap.key}"]

        updated = cap.model_copy(
            update={
                "mode": mode,
                "backing": backing,
                "missing": missing,
                "confidence": round(confidence, 3),
            }
        )
        resolved_caps.append(updated)
        matrix_rows.append(
            {
                "capability_key": updated.key,
                "title": updated.title,
                "mode": updated.mode,
                "backing": updated.backing,
                "missing": updated.missing,
                "confidence": updated.confidence,
            }
        )

    updated_bp = blueprint.model_copy(update={"capabilities": resolved_caps})
    return updated_bp, matrix_rows


async def refresh_tenant_capability_matrix(db: AsyncSession, tenant_id: UUID) -> list[dict[str, Any]]:
    """Recompute and persist the Capability Matrix for the tenant's latest blueprint after tool approval/status changes."""
    bp_rec = (
        await db.execute(
            select(BusinessBlueprintRecord)
            .where(BusinessBlueprintRecord.tenant_id == tenant_id)
            .order_by(BusinessBlueprintRecord.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if bp_rec is None:
        return []

    bp = BusinessBlueprint.model_validate(bp_rec.blueprint_json)
    catalog = await discover_tenant_capabilities(db, tenant_id)
    updated_bp, matrix_rows = resolve_blueprint_capabilities(bp, catalog)
    bp_rec.blueprint_json = updated_bp.model_dump()

    await db.execute(
        delete(CapabilityMatrixEntry).where(
            CapabilityMatrixEntry.tenant_id == tenant_id,
            CapabilityMatrixEntry.blueprint_id == bp_rec.id,
        )
    )
    for row in matrix_rows:
        db.add(
            CapabilityMatrixEntry(
                tenant_id=tenant_id,
                blueprint_id=bp_rec.id,
                capability_key=row["capability_key"],
                title=row["title"],
                mode=row["mode"],
                backing_json=row["backing"],
                missing_json=row["missing"],
                confidence=row["confidence"],
            )
        )
    await db.flush()
    return matrix_rows


def build_capability_manifest(entries: list[dict[str, Any]]) -> str:
    """Render the runtime Capability Manifest injected into agent system prompts."""
    if not entries:
        return ""
    live = [e for e in entries if e.get("mode") == "live_api"]
    kb_only = [e for e in entries if e.get("mode") == "knowledge_only"]
    unavail = [e for e in entries if e.get("mode") in {"unavailable", "owner_manual"}]

    lines = [
        "[CAPABILITY HONESTY MANIFEST — STRICTLY ENFORCED]",
        "Never invent live data, availability, prices, or booking confirmations without calling a live tool.",
    ]
    if live:
        lines.append(
            "LIVE CAPABILITIES (backed by real tools): "
            + ", ".join(f"{e['capability_key']} ({e.get('title') or e['capability_key']})" for e in live)
        )
    if kb_only:
        lines.append(
            "KNOWLEDGE-ONLY CAPABILITIES (answer strictly from documents; do NOT claim live checks): "
            + ", ".join(f"{e['capability_key']} ({e.get('title') or e['capability_key']})" for e in kb_only)
        )
    if unavail:
        lines.append(
            "UNAVAILABLE CAPABILITIES (state clearly that live check/action is not available and offer human handoff): "
            + ", ".join(f"{e['capability_key']} ({e.get('title') or e['capability_key']})" for e in unavail)
        )
    return "\n".join(lines)


def check_honesty_violation(
    *,
    reply: str,
    user_text: str,
    entries: list[dict[str, Any]],
    live_tools_executed: list[str],
) -> tuple[bool, str | None]:
    """Detect assertive live claims when the user asked about an unavailable/knowledge-only capability."""
    if live_tools_executed or not entries or not reply:
        return False, None

    user_tokens = _tokenize(user_text)
    if not user_tokens:
        return False, None

    matched_limited: list[dict[str, Any]] = []
    for e in entries:
        if e.get("mode") not in {"unavailable", "knowledge_only", "owner_manual"}:
            continue
        cap_tokens = _tokenize(f"{e.get('capability_key', '')} {e.get('title', '')}")
        if user_tokens & cap_tokens:
            matched_limited.append(e)

    if not matched_limited:
        return False, None

    if _LIVE_CLAIM_RE.search(reply) and not _HONEST_DISCLAIMER_RE.search(reply):
        cap_names = ", ".join(str(e.get("title") or e.get("capability_key")) for e in matched_limited[:2])
        safe_msg = (
            f"I cannot verify live status or execute '{cap_names}' directly because no live integration is connected "
            "for that capability. I can share general policy details or connect you with a human team member."
        )
        return True, safe_msg

    return False, None
