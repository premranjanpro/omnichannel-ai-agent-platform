from dataclasses import dataclass
from typing import Any


@dataclass
class MetaErrorExplanation:
    summary: str
    field: str | None  # "access_token" | "phone_number_id" | "waba_id" | "meta_account" | None
    side: str  # "user" | "meta"
    code: int | None
    subcode: int | None
    fbtrace_id: str | None


def explain_meta_error(
    error_payload: dict[str, Any],
    *,
    step: str = "verify_number",
) -> MetaErrorExplanation:
    """Turn a Meta Graph API error envelope into an actionable plain-English fix hint."""
    err = error_payload.get("error") if isinstance(error_payload.get("error"), dict) else error_payload
    code = err.get("code")
    subcode = err.get("error_subcode")
    fbtrace = err.get("fbtrace_id")
    msg = str(err.get("message") or "Unknown Meta API error")

    if code == 190:
        return MetaErrorExplanation(
            summary=(
                "Your Meta Access Token is invalid or expired. Generate a new Permanent Token "
                "under Meta Business Settings -> System Users with whatsapp_business_messaging "
                "and whatsapp_business_management permissions."
            ),
            field="access_token",
            side="user",
            code=code,
            subcode=subcode,
            fbtrace_id=fbtrace,
        )

    if code == 100:
        field = "waba_id" if "waba" in step else "phone_number_id"
        return MetaErrorExplanation(
            summary=(
                f"Meta rejected the ID during '{step}': {msg}. "
                f"Double-check your {field} in Meta Developer Console -> WhatsApp -> API Setup."
            ),
            field=field,
            side="user",
            code=code,
            subcode=subcode,
            fbtrace_id=fbtrace,
        )

    if code in {131031, 131026, 200}:
        return MetaErrorExplanation(
            summary=(
                f"Meta permission or account restriction ({code}): {msg}. "
                "Check WhatsApp Manager for account verification or permission scope."
            ),
            field="meta_account",
            side="user",
            code=code,
            subcode=subcode,
            fbtrace_id=fbtrace,
        )

    if code == 133010:
        return MetaErrorExplanation(
            summary="This WhatsApp phone number is not registered on Cloud API yet. Register it first.",
            field="phone_number_id",
            side="user",
            code=code,
            subcode=subcode,
            fbtrace_id=fbtrace,
        )

    if code in {80007, 130429}:
        return MetaErrorExplanation(
            summary="Meta rate limit reached. Wait a minute and retry.",
            field=None,
            side="meta",
            code=code,
            subcode=subcode,
            fbtrace_id=fbtrace,
        )

    return MetaErrorExplanation(
        summary=f"Meta API error during '{step}': {msg}",
        field=None,
        side="meta",
        code=code,
        subcode=subcode,
        fbtrace_id=fbtrace,
    )
