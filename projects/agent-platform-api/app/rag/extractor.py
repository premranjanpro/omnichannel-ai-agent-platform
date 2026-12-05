from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader


@dataclass
class ExtractedPage:
    page_number: int
    text: str


def extract_pages(filename: str, content: bytes) -> list[ExtractedPage]:
    """Extract text page-by-page from PDF, DOCX, TXT, MD, or CSV files."""
    ext = Path(filename).suffix.lower()

    if ext == ".pdf":
        reader = PdfReader(BytesIO(content))
        pages: list[ExtractedPage] = []
        for idx, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                pages.append(ExtractedPage(page_number=idx, text=text))
        return pages

    if ext == ".docx":
        doc = DocxDocument(BytesIO(content))
        paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        joined = "\n".join(paragraphs)
        return [ExtractedPage(page_number=1, text=joined)] if joined else []

    if ext in {".txt", ".md", ".csv", ".json"}:
        text = content.decode("utf-8", errors="replace").strip()
        return [ExtractedPage(page_number=1, text=text)] if text else []

    raise ValueError(f"Unsupported document extension '{ext}'. Allowed: .pdf, .docx, .txt, .md, .csv")
