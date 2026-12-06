from dataclasses import dataclass

from app.rag.extractor import ExtractedPage


@dataclass
class TextChunk:
    chunk_index: int
    page_number: int
    content: str
    token_count: int
    section_title: str = ""
    paragraph_index: int = 0


def _detect_section_title(text: str) -> str:
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("#"):
            return s.lstrip("#").strip()[:255]
        if 3 <= len(s) <= 80 and s.endswith(":"):
            return s[:-1].strip()[:255]
    return ""


def chunk_pages(
    pages: list[ExtractedPage],
    *,
    chunk_size_words: int = 180,
    overlap_words: int = 30,
) -> list[TextChunk]:
    """Deterministically split extracted pages into overlapping word chunks with section/paragraph metadata."""
    if chunk_size_words <= 0:
        raise ValueError("chunk_size_words must be positive")
    if overlap_words < 0 or overlap_words >= chunk_size_words:
        raise ValueError("overlap_words must be >= 0 and < chunk_size_words")

    chunks: list[TextChunk] = []
    chunk_index = 0
    step = chunk_size_words - overlap_words

    for page in pages:
        current_section = _detect_section_title(page.text)
        words = page.text.split()
        if not words:
            continue
        start = 0
        para_idx = 0
        while start < len(words):
            window = words[start : start + chunk_size_words]
            text = " ".join(window).strip()
            if text:
                chunks.append(
                    TextChunk(
                        chunk_index=chunk_index,
                        page_number=page.page_number,
                        content=text,
                        token_count=len(window),
                        section_title=current_section,
                        paragraph_index=para_idx,
                    )
                )
                chunk_index += 1
                para_idx += 1
            if start + chunk_size_words >= len(words):
                break
            start += step

    return chunks
