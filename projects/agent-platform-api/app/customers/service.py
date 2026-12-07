import re
from datetime import UTC, datetime
from uuid import UUID

from app.database.models import CustomerProfile, TenantControlConfig
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"\+?\d[\d\s-]{8,15}\d")
_NAME_RE = re.compile(r"\b(?:my name is|i am|i'm)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b", re.IGNORECASE)


def canonical_phone_digits(value: str) -> str:
    """Return canonical last-10 digits (or full digits) for phone matching across country codes."""
    digits = "".join(ch for ch in (value or "") if ch.isdigit())
    return digits[-10:] if len(digits) >= 10 else digits


def _looks_like_phone(value: str) -> bool:
    clean = (value or "").strip()
    if not clean or "@" in clean:
        return False
    digits = "".join(ch for ch in clean if ch.isdigit())
    return len(digits) >= 10


async def get_or_create_customer_profile(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    external_user_id: str,
    channel: str,
) -> CustomerProfile:
    """Fetch or create a strictly tenant-scoped CustomerProfile (matching canonical phone digits)."""
    res = await db.execute(
        select(CustomerProfile).where(
            CustomerProfile.tenant_id == tenant_id,
            CustomerProfile.external_user_id == external_user_id,
        )
    )
    profile = res.scalar_one_or_none()
    if profile is None and _looks_like_phone(external_user_id):
        target_digits = canonical_phone_digits(external_user_id)
        candidates = (
            await db.execute(
                select(CustomerProfile).where(CustomerProfile.tenant_id == tenant_id)
            )
        ).scalars().all()
        for cand in candidates:
            if canonical_phone_digits(cand.phone) == target_digits or canonical_phone_digits(cand.external_user_id) == target_digits:
                profile = cand
                break
    if profile is None:
        ctrl = (
            await db.execute(
                select(TenantControlConfig).where(TenantControlConfig.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        default_role = (ctrl.default_public_role if ctrl and ctrl.default_public_role else "customer").strip().lower()
        profile = CustomerProfile(
            tenant_id=tenant_id,
            external_user_id=external_user_id,
            channel=channel,
            display_name=external_user_id,
            audience_role=default_role,
        )
        db.add(profile)
        await db.flush()
    return profile


def build_customer_memory_prompt(profile: CustomerProfile) -> str:
    """Format Customer Profile + Long-Term Memory + Short-Term Memory for LLM context."""
    parts: list[str] = [
        (
            f"[Verified User Contact] Name={profile.display_name or 'Guest'}, "
            f"Phone={profile.phone or profile.external_user_id}, "
            f"Email={profile.email or 'not set'}, Role={profile.audience_role or 'customer'}. "
            "Always use this verified Name/Phone/Email directly when calling lookup, booking, or appointment tools without re-asking the user, unless they specify a different person."
        )
    ]
    if profile.preferences_json:
        parts.append(f"Preferences={profile.preferences_json}")
    if profile.long_memory_summary:
        parts.append(f"[Long-Term Memory]\n{profile.long_memory_summary}")
    if profile.short_memory_json:
        recent = " | ".join(
            f"{m.get('role', 'user')}: {m.get('text', '')[:120]}"
            for m in profile.short_memory_json[-6:]
        )
        parts.append(f"[Short-Term Memory]\n{recent}")
    return "\n".join(parts)


def update_customer_memories(
    profile: CustomerProfile,
    *,
    user_text: str,
    assistant_reply: str,
) -> None:
    """Update Short-Term sliding window and extract persistent Long-Term facts."""
    short = list(profile.short_memory_json or [])
    short.append({"role": "user", "text": user_text[:500]})
    short.append({"role": "assistant", "text": assistant_reply[:500]})
    profile.short_memory_json = short[-10:]

    long_lines = [ln.strip() for ln in (profile.long_memory_summary or "").splitlines() if ln.strip()]
    prefs = dict(profile.preferences_json or {})

    email_m = _EMAIL_RE.search(user_text)
    if email_m and not profile.email:
        profile.email = email_m.group(0)
        long_lines.append(f"Customer email: {profile.email}")

    phone_m = _PHONE_RE.search(user_text)
    if phone_m and not profile.phone:
        profile.phone = phone_m.group(0).strip()
        long_lines.append(f"Customer phone: {profile.phone}")

    name_m = _NAME_RE.search(user_text)
    if name_m:
        extracted_name = name_m.group(1).strip()
        if extracted_name.lower() not in {"from", "looking", "trying", "asking", "here"}:
            profile.display_name = extracted_name
            fact = f"Customer name is {extracted_name}"
            if fact not in long_lines:
                long_lines.append(fact)

    low = user_text.lower()
    if any(k in low for k in ("prefer ", "remember ", "always ", "allergic to", "my city is")):
        fact = f"Note: {user_text[:200]}"
        if fact not in long_lines:
            long_lines.append(fact)
        prefs["last_explicit_preference"] = user_text[:200]

    profile.preferences_json = prefs
    profile.long_memory_summary = "\n".join(long_lines[-20:])
    profile.last_seen_at = datetime.now(UTC)
