import hashlib
import hmac


def verify_meta_signature(
    raw_body: bytes,
    signature_header: str | None,
    app_secret: str,
) -> bool:
    """Verify Meta X-Hub-Signature-256 header using constant-time HMAC comparison."""
    if not signature_header or not app_secret:
        return False
    if not signature_header.startswith("sha256="):
        return False

    received_hex = signature_header[7:].strip().lower()
    expected_hex = hmac.new(
        app_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(received_hex, expected_hex)
