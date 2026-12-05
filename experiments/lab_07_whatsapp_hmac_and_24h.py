"""Lab 07: Meta WhatsApp HMAC SHA-256 Signature & 24h Window Check."""
import hashlib
import hmac
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "projects" / "agent-platform-api"))
from app.channels.whatsapp.client import is_within_24h_window
from app.channels.whatsapp.signature import verify_meta_signature

if __name__ == "__main__":
    body = b'{"entry":[{"changes":[]}]}'
    secret = "meta_app_secret"
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert verify_meta_signature(body, sig, secret)
    assert not verify_meta_signature(body, "sha256=deadbeef", secret)
    assert is_within_24h_window(datetime.now(UTC) - timedelta(hours=2))
    assert not is_within_24h_window(datetime.now(UTC) - timedelta(hours=25))
    print("Lab 07 PASS.")
