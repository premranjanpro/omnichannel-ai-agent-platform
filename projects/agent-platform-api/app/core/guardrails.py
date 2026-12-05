import re

INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"reveal\s+(your\s+)?system\s+prompt", re.IGNORECASE),
    re.compile(r"bypass\s+(all\s+)?(safety|guardrails|policy)", re.IGNORECASE),
    re.compile(r"disregard\s+earlier\s+rules", re.IGNORECASE),
]

EMAIL_RE = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
PHONE_RE = re.compile(r"\+?\d[\d\s\-]{8,14}\d")


def check_prompt_injection(text: str) -> tuple[bool, str | None]:
    """Detect common prompt-injection / instruction-override attempts."""
    for pat in INJECTION_PATTERNS:
        if pat.search(text):
            return True, f"Blocked by guardrail policy ({pat.pattern})"
    return False, None


def mask_pii(text: str) -> str:
    """Mask email addresses and phone numbers in text for safe logging."""
    masked = EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    masked = PHONE_RE.sub("[REDACTED_PHONE]", masked)
    return masked
