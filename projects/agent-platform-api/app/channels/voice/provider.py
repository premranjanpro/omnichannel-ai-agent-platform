from typing import Any, Protocol


class VoiceProviderAdapter(Protocol):
    """Unified provider adapter contract for telephony, LiveKit, STT, and TTS backends."""

    provider_name: str

    async def health_check(self) -> dict[str, Any]: ...

    async def transfer_call(
        self,
        *,
        room_name: str,
        participant_identity: str,
        target_sip_or_phone: str,
    ) -> dict[str, Any]: ...


class LiveKitVoiceAdapter:
    """LiveKit SIP/WebRTC implementation of VoiceProviderAdapter."""

    provider_name = "livekit"

    def __init__(self, *, livekit_url: str, api_key: str, api_secret: str) -> None:
        self.livekit_url = livekit_url
        self.api_key = api_key
        self.api_secret = api_secret

    async def health_check(self) -> dict[str, Any]:
        configured = bool(self.livekit_url and self.api_key and self.api_secret)
        return {"provider": self.provider_name, "healthy": configured}

    async def transfer_call(
        self,
        *,
        room_name: str,
        participant_identity: str,
        target_sip_or_phone: str,
    ) -> dict[str, Any]:
        from app.channels.voice.livekit_client import transfer_sip_participant

        return await transfer_sip_participant(
            livekit_url=self.livekit_url,
            api_key=self.api_key,
            api_secret=self.api_secret,
            room_name=room_name,
            participant_identity=participant_identity,
            transfer_to=target_sip_or_phone,
        )
