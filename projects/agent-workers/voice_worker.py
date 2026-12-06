"""LiveKit Real-Time Voice Worker bridging WebRTC/SIP calls to agent-platform-api."""

import hashlib
import hmac
import json
import os
import time
from uuid import uuid4

import httpx
from livekit.agents import AutoSubscribe, JobContext, WorkerOptions, cli
from livekit.agents.voice import VoicePipelineAgent
from livekit.plugins import deepgram, elevenlabs, silero

PLATFORM_API_URL = os.getenv("AGENT_PLATFORM_API_URL", "http://localhost:8000")
VOICE_WEBHOOK_SECRET = os.getenv("VOICE_WEBHOOK_SECRET", "")


def build_signed_voice_headers(raw_body: bytes, secret: str | None = None) -> dict[str, str]:
    """Build fail-closed HMAC + replay-protection headers expected by /webhooks/voice/*."""
    sec = secret if secret is not None else VOICE_WEBHOOK_SECRET
    ts = str(int(time.time()))
    event_id = f"lk_{uuid4().hex}"
    headers = {
        "Content-Type": "application/json",
        "X-Voice-Timestamp": ts,
        "X-Voice-Event-Id": event_id,
    }
    if sec:
        sig = hmac.new(sec.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        headers["X-Voice-Secret"] = sec
        headers["X-Voice-Signature"] = f"sha256={sig}"
    return headers


async def _post_voice_webhook(http: httpx.AsyncClient, url: str, payload: dict) -> httpx.Response:
    raw = json.dumps(payload).encode("utf-8")
    return await http.post(url, content=raw, headers=build_signed_voice_headers(raw))


async def entrypoint(ctx: JobContext) -> None:
    """Attach to a LiveKit call room, stream STT -> AgentRuntime -> TTS with barge-in & call-end logging."""
    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
    started_at = time.monotonic()
    transcript_lines: list[str] = []

    tenant_slug = ctx.room.metadata or os.getenv("DEFAULT_TENANT_SLUG", "demo")
    async with httpx.AsyncClient(timeout=15.0) as http:
        start_resp = await _post_voice_webhook(
            http,
            f"{PLATFORM_API_URL}/webhooks/voice/{tenant_slug}/call-start",
            {"room_name": ctx.room.name, "direction": "inbound"},
        )
        start_resp.raise_for_status()
        call_id = start_resp.json()["call_id"]

    agent = VoicePipelineAgent(
        vad=silero.VAD.load(),
        stt=deepgram.STT(),
        tts=elevenlabs.TTS(),
    )
    agent.start(ctx.room)

    @agent.on("user_speech_committed")
    async def on_user_speech(transcript: str) -> None:
        transcript_lines.append(f"user: {transcript}")
        async with httpx.AsyncClient(timeout=20.0) as http:
            turn_resp = await _post_voice_webhook(
                http,
                f"{PLATFORM_API_URL}/webhooks/voice/{tenant_slug}/turn",
                {"call_id": call_id, "transcript": transcript},
            )
            if turn_resp.is_success:
                reply_text = turn_resp.json().get("reply_text", "")
                if reply_text:
                    transcript_lines.append(f"assistant: {reply_text}")
                    await agent.say(reply_text, allow_interruptions=True)

    @ctx.room.on("disconnected")
    async def on_room_disconnected() -> None:
        duration = max(0, int(time.monotonic() - started_at))
        async with httpx.AsyncClient(timeout=15.0) as http:
            await _post_voice_webhook(
                http,
                f"{PLATFORM_API_URL}/webhooks/voice/{tenant_slug}/call-end",
                {
                    "call_id": call_id,
                    "duration_seconds": duration,
                    "transcript_summary": "\n".join(transcript_lines),
                    "status": "completed",
                },
            )


if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint))
