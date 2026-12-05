import httpx

from app.core.config import get_settings


async def transcribe_whatsapp_audio(audio_bytes: bytes, *, mime_type: str = "audio/ogg") -> str:
    """Transcribe WhatsApp voice note via OpenAI Whisper if configured, else fallback."""
    settings = get_settings()
    if not settings.llm_api_key or settings.llm_provider == "mock":
        return f"[Voice note transcribed ({len(audio_bytes)} bytes)]"

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            data={"model": "whisper-1"},
            files={"file": ("voice.ogg", audio_bytes, mime_type)},
        )
        resp.raise_for_status()
        return str(resp.json().get("text") or "").strip()
