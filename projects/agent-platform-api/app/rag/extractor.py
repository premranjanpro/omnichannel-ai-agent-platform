from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader

_BLOCKED_MAGIC_PREFIXES = (
    b"MZ",       # Windows PE executable
    b"\x7fELF",  # Linux ELF binary
    b"\xca\xfe\xba\xbe",  # Mach-O
    b"#!/",      # Shell script
)


def validate_uploaded_file(filename: str, content: bytes) -> None:
    """Validate file magic bytes and block executable/malware payloads before ingestion."""
    if not content:
        raise ValueError("Uploaded file is empty")
    for magic in _BLOCKED_MAGIC_PREFIXES:
        if content.startswith(magic):
            raise ValueError("Blocked potentially unsafe executable file payload")

    ext = Path(filename).suffix.lower()
    if ext == ".pdf" and not content.lstrip().startswith(b"%PDF"):
        raise ValueError("Invalid PDF file signature (missing %PDF header)")
    if ext == ".docx" and not content.startswith(b"PK"):
        raise ValueError("Invalid DOCX file signature (missing ZIP/PK header)")


def _ocr_pdf_fallback(content: bytes) -> list["ExtractedPage"]:
    """Attempt OCR on scanned PDFs when pytesseract + pdf2image are installed."""
    try:
        import pytesseract  # type: ignore[import-not-found]
        from pdf2image import convert_from_bytes  # type: ignore[import-not-found]
    except ImportError:
        return []
    pages: list[ExtractedPage] = []
    images = convert_from_bytes(content)
    for idx, img in enumerate(images, start=1):
        txt = (pytesseract.image_to_string(img, lang="eng+hin") or "").strip()
        if txt:
            pages.append(ExtractedPage(page_number=idx, text=txt))
    return pages


@dataclass
class ExtractedPage:
    page_number: int
    text: str


def extract_pages(filename: str, content: bytes) -> list[ExtractedPage]:
    """Validate and extract text page-by-page from PDF (with OCR fallback), DOCX, TXT, MD, CSV, or JSON."""
    validate_uploaded_file(filename, content)
    ext = Path(filename).suffix.lower()

    if ext == ".pdf":
        reader = PdfReader(BytesIO(content))
        pages: list[ExtractedPage] = []
        for idx, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                pages.append(ExtractedPage(page_number=idx, text=text))
        if not pages:
            pages = _ocr_pdf_fallback(content)
        return pages

    if ext == ".docx":
        doc = DocxDocument(BytesIO(content))
        paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        joined = "\n".join(paragraphs)
        return [ExtractedPage(page_number=1, text=joined)] if joined else []

    if ext in {".txt", ".md", ".csv", ".json"}:
        text = content.decode("utf-8", errors="replace").strip()
        return [ExtractedPage(page_number=1, text=text)] if text else []

    raise ValueError(f"Unsupported document extension '{ext}'. Allowed: .pdf, .docx, .txt, .md, .csv, .json")
