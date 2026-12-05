import pytest


@pytest.mark.asyncio
async def test_voice_livekit_sip_call_lifecycle_and_logs(client) -> None:
    # 1. Register tenant & create agent
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Metro Cab Fleet",
            "tenant_slug": "metro-cab",
            "full_name": "Fleet Manager",
            "email": "fleet@metrocab.com",
            "password": "Password123!",
        },
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "name": "Voice Dispatcher",
            "slug": "voice-dispatch",
            "industry": "cab",
            "system_prompt": "You are Metro Cab voice booking assistant.",
        },
    )
    agent_id = ag.json()["id"]

    # 2. Connect LiveKit + SIP Trunk
    vc_res = await client.post(
        "/api/v1/channels/voice/connect",
        headers=headers,
        json={
            "agent_id": agent_id,
            "provider": "livekit",
            "livekit_url": "wss://metrocab.livekit.cloud",
            "livekit_api_key": "LK_API_KEY_123",
            "livekit_api_secret": "LK_API_SECRET_SUPER_SECRET",
            "sip_trunk_uri": "sip:trunk.exotel.in:5060",
            "phone_did": "+911140001234",
            "stt_provider": "deepgram",
            "tts_provider": "elevenlabs",
        },
    )
    assert vc_res.status_code == 201
    assert vc_res.json()["webhook_base"] == "/webhooks/voice/metro-cab"
    voice_headers = {"X-Voice-Secret": vc_res.json()["webhook_secret"]}

    # 3. Call Start webhook
    start_res = await client.post(
        "/webhooks/voice/metro-cab/call-start",
        headers=voice_headers,
        json={
            "phone_did": "+911140001234",
            "room_name": "sip-room-9001",
            "caller_number": "+919888777666",
            "direction": "inbound",
        },
    )
    assert start_res.status_code == 201
    call_id = start_res.json()["call_id"]
    assert start_res.json()["stt_provider"] == "deepgram"

    # 4. Spoken caller turn -> AgentRuntime
    turn_res = await client.post(
        "/webhooks/voice/metro-cab/turn",
        headers=voice_headers,
        json={
            "call_id": call_id,
            "transcript": "I need a sedan cab from Airport to Connaught Place.",
        },
    )
    assert turn_res.status_code == 200
    assert "Airport to Connaught Place" in turn_res.json()["reply_text"]

    # 5. Call End webhook -> saves recording & summary
    end_res = await client.post(
        "/webhooks/voice/metro-cab/call-end",
        headers=voice_headers,
        json={
            "call_id": call_id,
            "duration_seconds": 48,
            "recording_url": "https://recordings.example.com/sip-room-9001.mp3",
            "transcript_summary": "Caller requested sedan from Airport to Connaught Place.",
            "status": "completed",
        },
    )
    assert end_res.status_code == 200
    assert end_res.json()["status"] == "completed"

    # 6. Verify call logs & conversation logs
    calls_res = await client.get("/api/v1/voice/calls", headers=headers)
    assert calls_res.status_code == 200
    assert len(calls_res.json()) == 1
    assert calls_res.json()[0]["duration_seconds"] == 48

    convs_res = await client.get("/api/v1/conversations", headers=headers)
    assert convs_res.status_code == 200
    assert convs_res.json()[0]["channel"] == "voice"
