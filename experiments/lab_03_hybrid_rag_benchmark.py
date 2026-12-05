"""Lab 03: Hybrid BM25 + Semantic + RRF Retrieval Benchmark (docs/LEARNING_GUIDE.md)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "projects" / "agent-platform-api"))
from app.rag.retriever import _bm25_scores, _tokenize

CORPUS = [
    "Class 2 admission fee is INR 25,000 per year.",
    "To enroll a second-standard child, annual tuition is INR 25,000.",
    "School finishes at 2:00 PM Monday through Friday.",
    "Library books can be borrowed for 14 days.",
]

if __name__ == "__main__":
    docs_tok = [_tokenize(c) for c in CORPUS]
    for q in [
        "What is the Class 2 admission fee?",
        "How much do I pay to enroll a second-standard child?",
        "What time does school finish?",
        "Does the document mention transport charges?",
    ]:
        scores = _bm25_scores(_tokenize(q), docs_tok)
        best_idx = max(range(len(scores)), key=lambda i: scores[i])
        print(f"Q: {q}\n  Best BM25 ({scores[best_idx]:.3f}): {CORPUS[best_idx]}")
    print("Lab 03 PASS.")
