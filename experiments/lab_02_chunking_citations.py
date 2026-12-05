"""Lab 02: Page-Aware Chunking & Citation Tracking."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "projects" / "agent-platform-api"))
from app.rag.chunker import chunk_pages

if __name__ == "__main__":
    pages = [
        (1, "Class 2 admission fee is INR 25,000 per year. School hours are 8:00 AM to 2:00 PM."),
        (2, "Optional bus transport charges are INR 2,500 per month depending on route distance."),
    ]
    chunks = chunk_pages(pages, max_chars=90, overlap_chars=15)
    for c in chunks:
        print(f"[p.{c.page_number} #{c.chunk_index}] ({c.token_count} tok): {c.content}")
    assert len(chunks) >= 2
    print("Lab 02 PASS: generated", len(chunks), "page-tracked chunks.")
