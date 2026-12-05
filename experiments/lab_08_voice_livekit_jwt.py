"""Lab 08: LiveKit SIP Admin JWT Generation for Outbound Calls & Warm Transfer."""
import sys
from pathlib import Path

import jwt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "projects" / "agent-platform-api"))
from app.channels.voice.livekit_client import _livekit_admin_jwt

if __name__ == "__main__":
    tok = _livekit_admin_jwt("lk_key_1", "lk_secret_1", "outbound-room-42")
    claims = jwt.decode(tok, "lk_secret_1", algorithms=["HS256"])
    assert claims["sip"]["call"] is True
    assert claims["video"]["room"] == "outbound-room-42"
    print("Decoded LiveKit SIP JWT:", claims)
    print("Lab 08 PASS.")
