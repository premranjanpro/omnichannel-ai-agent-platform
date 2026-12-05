"""Lab 06: Credential Vault Fernet Envelope Encryption."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "projects" / "agent-platform-api"))
from app.core.vault import decrypt_secret_dict, encrypt_secret_dict

if __name__ == "__main__":
    secret = {"access_token": "EAAB_live_secret_123", "app_secret": "meta_secret_xyz"}
    blob = encrypt_secret_dict(secret)
    assert "EAAB_live_secret_123" not in blob
    roundtrip = decrypt_secret_dict(blob)
    assert roundtrip == secret
    print("Encrypted blob preview:", blob[:48] + "...")
    print("Lab 06 PASS.")
