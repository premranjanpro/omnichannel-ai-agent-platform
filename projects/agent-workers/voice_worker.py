"""LiveKit Real-Time Voice Worker bridging WebRTC/SIP calls to agent-platform-api."""

import os
import time

import httpx
from livekit.agents import AutoSubscribe, JobContext, WorkerOptions, cli
from livekit.agents.voice import VoicePipelineAgent
from livekit.plugins import deepgram, elevenlabs, silero

PLATFORM_API_URL = os.getenv("AGENT_PLATFORM_API_URL", "http://localhost:8000")


async def entrypoint(ctx: JobContext) -> None:
    """Attach to a LiveKit call room, stream STT -> AgentRuntime -> TTS with barge-in & call-end logging."""
    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
    started_at = time.monotonic()
    transcript_lines: list[str] = []

    tenant_slug = ctx.room.metadata or os.getenv("DEFAULT_TENANT_SLUG", "demo")
    async with httpx.AsyncClient(timeout=15.0) as http:
        start_resp = await http.post(
            f"{PLATFORM_API_URL}/webhooks/voice/{tenant_slug}/call-start",
            json={"room_name": ctx.room.name, "direction": "inbound"},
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
            turn_resp = await http.post(
                f"{PLATFORM_API_URL}/webhooks/voice/{tenant_slug}/turn",
                json={"call_id": call_id, "transcript": transcript},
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
            await http.post(
                f"{PLATFORM_API_URL}/webhooks/voice/{tenant_slug}/call-end",
                json={
                    "call_id": call_id,
                    "duration_seconds": duration,
                    "transcript_summary": "\n".join(transcript_lines),
                    "status": "completed",
                },
            )


if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint))
