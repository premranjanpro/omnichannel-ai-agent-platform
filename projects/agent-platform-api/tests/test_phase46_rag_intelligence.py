from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest

from app.embeddings.factory import get_embedding_provider
from app.rag.extractor import extract_pages, validate_uploaded_file
from app.rag.retriever import _tokenize


def test_phase5_hindi_english_hinglish_tokenization():
    tokens = _tokenize("Patna airport से कल cab चाहिए rate क्या है?")
    assert "patna" in tokens
    assert "airport" in tokens
    assert "से" in tokens
    assert "कल" in tokens
    assert "cab" in tokens
    assert "चाहिए" in tokens


def test_phase5_reject_mock_embeddings_in_production():
    with patch("app.embeddings.factory.get_settings") as mock_settings:
        mock_settings.return_value = SimpleNamespace(
            app_env="production",
            embedding_provider="mock",
            llm_base_url="",
            llm_api_key="",
        )
        with pytest.raises(ValueError, match="disallowed in production"):
            get_embedding_provider("mock")


def test_phase5_file_malware_and_magic_byte_validation():
    with pytest.raises(ValueError, match="unsafe executable"):
        validate_uploaded_file("payload.txt", b"MZ\x90\x00evil")

    with pytest.raises(ValueError, match="Invalid PDF"):
        validate_uploaded_file("fake.pdf", b"not-a-pdf-header")

    pages = extract_pages("faq_hi.txt", "किराया ₹15 per km है।".encode("utf-8"))
    assert len(pages) == 1
    assert "किराया" in pages[0].text
