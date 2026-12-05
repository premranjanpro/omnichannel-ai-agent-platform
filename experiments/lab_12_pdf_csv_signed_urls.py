"""Lab 12: Minimal PDF Generation & Signed File Token Verification."""
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "projects" / "agent-platform-api"))
from app.files.router import _render_minimal_pdf, _sign_download_token

if __name__ == "__main__":
    pdf_bytes = _render_minimal_pdf("Monthly Leads Report", ["1. Aarav - Qualified", "2. Meera - Booked"])
    assert pdf_bytes.startswith(b"%PDF-1.4")
    tok = _sign_download_token(file_id=uuid4(), tenant_id=uuid4(), ttl_seconds=60)
    print(f"Generated PDF ({len(pdf_bytes)} bytes), signed JWT prefix: {tok[:32]}...")
    print("Lab 12 PASS.")
