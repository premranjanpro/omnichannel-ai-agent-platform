import { FormEvent, useEffect, useRef, useState } from 'react';

const API_BASE =
  (import.meta as unknown as { env?: { VITE_API_BASE_URL?: string } }).env?.VITE_API_BASE_URL ||
  'http://localhost:8000';

interface CallModalProps {
  publicSlug: string;
  agentName: string;
  sessionId: string;
  brandColor: string;
  onClose: () => void;
}

interface VoiceTurn {
  role: 'user' | 'assistant';
  text: string;
}

export default function CallModal({
  publicSlug,
  agentName,
  sessionId,
  brandColor,
  onClose,
}: CallModalProps) {
  const [status, setStatus] = useState<'connecting' | 'connected' | 'ended'>('connecting');
  const [callId, setCallId] = useState<string | null>(null);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [mode, setMode] = useState<string>('browser_voice');
  const [seconds, setSeconds] = useState(0);
  const [muted, setMuted] = useState(false);
  const [turns, setTurns] = useState<VoiceTurn[]>([]);
  const [draftSpeech, setDraftSpeech] = useState('');
  const [listening, setListening] = useState(false);
  const [busy, setBusy] = useState(false);

  const secondsRef = useRef(0);
  const callIdRef = useRef<string | null>(null);
  const recognitionRef = useRef<{ stop: () => void } | null>(null);

  useEffect(() => {
    secondsRef.current = seconds;
  }, [seconds]);

  useEffect(() => {
    let active = true;
    fetch(`${API_BASE}/api/v1/public/agents/${publicSlug}/call/start`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId }),
    })
      .then((r) => r.json())
      .then((data) => {
        if (!active) return;
        setCallId(data.call_id || null);
        callIdRef.current = data.call_id || null;
        setMode(data.mode || 'browser_voice');
        setStatus('connected');
        const greet = data.greeting || `Connected to ${agentName}.`;
        setTurns([{ role: 'assistant', text: greet }]);
        speakOut(greet);
      })
      .catch(() => {
        if (!active) return;
        setStatus('connected');
        setTurns([{ role: 'assistant', text: `Connected to ${agentName} (Browser Voice).` }]);
      });

    const timer = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => {
      active = false;
      window.clearInterval(timer);
      recognitionRef.current?.stop();
      if ('speechSynthesis' in window) window.speechSynthesis.cancel();
    };
  }, [publicSlug, sessionId, agentName]);

  function speakOut(text: string) {
    if (!('speechSynthesis' in window)) return;
    window.speechSynthesis.cancel();
    const utt = new SpeechSynthesisUtterance(text);
    utt.rate = 1.02;
    window.speechSynthesis.speak(utt);
  }

  function formatDuration(secs: number) {
    const m = Math.floor(secs / 60).toString().padStart(2, '0');
    const s = (secs % 60).toString().padStart(2, '0');
    return `${m}:${s}`;
  }

  async function sendVoiceTurn(text: string) {
    const clean = text.trim();
    if (!clean || busy) return;
    setBusy(true);
    setTurns((prev) => [...prev, { role: 'user', text: clean }]);
    try {
      const res = await fetch(`${API_BASE}/api/v1/public/agents/${publicSlug}/call/turn`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          transcript: clean,
          session_id: sessionId,
          call_id: callId,
          conversation_id: conversationId,
        }),
      });
      const data = await res.json();
      if (data.conversation_id) setConversationId(data.conversation_id);
      const reply = data.reply_text || 'Okay.';
      setTurns((prev) => [...prev, { role: 'assistant', text: reply }]);
      speakOut(reply);
    } finally {
      setBusy(false);
    }
  }

  function startMicCapture() {
    if (muted) return;
    const SpeechRec =
      (window as unknown as { SpeechRecognition?: new () => unknown; webkitSpeechRecognition?: new () => unknown })
        .SpeechRecognition ||
      (window as unknown as { webkitSpeechRecognition?: new () => unknown }).webkitSpeechRecognition;
    if (!SpeechRec) return;

    const rec = new SpeechRec() as {
      lang: string;
      interimResults: boolean;
      onresult: (ev: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
      onend: () => void;
      start: () => void;
      stop: () => void;
    };
    rec.lang = 'en-IN';
    rec.interimResults = false;
    rec.onresult = (ev) => {
      const said = ev.results?.[0]?.[0]?.transcript || '';
      if (said) void sendVoiceTurn(said);
    };
    rec.onend = () => setListening(false);
    recognitionRef.current = rec;
    setListening(true);
    rec.start();
  }

  async function handleHangUp() {
    setStatus('ended');
    recognitionRef.current?.stop();
    if ('speechSynthesis' in window) window.speechSynthesis.cancel();
    const summary = turns.map((t) => `${t.role}: ${t.text}`).join('\n');
    await fetch(`${API_BASE}/api/v1/public/agents/${publicSlug}/call/end`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        call_id: callIdRef.current,
        duration_seconds: secondsRef.current,
        transcript_summary: summary,
      }),
    }).catch(() => undefined);
    onClose();
  }

  async function handleManualSubmit(e: FormEvent) {
    e.preventDefault();
    if (!draftSpeech.trim()) return;
    const msg = draftSpeech;
    setDraftSpeech('');
    await sendVoiceTurn(msg);
  }

  return (
    <div style={{ position: 'fixed', inset: 0, background: 'rgba(15, 23, 42, 0.72)', zIndex: 100, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}>
      <div style={{ width: '100%', maxWidth: 440, background: '#0f172a', color: '#f8fafc', borderRadius: 18, padding: 20, boxShadow: '0 24px 60px rgba(0,0,0,0.45)', border: '1px solid #1e293b' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
          <div>
            <div style={{ fontWeight: 700, fontSize: 17 }}>{agentName}</div>
            <div style={{ fontSize: 12, color: '#94a3b8' }}>
              {status === 'connecting' ? 'Connecting...' : `Connected • ${formatDuration(seconds)}`} ({mode})
            </div>
          </div>
          <span style={{ fontSize: 11, padding: '3px 8px', borderRadius: 999, background: '#16a34a', color: '#fff', fontWeight: 600 }}>
            VOICE
          </span>
        </div>

        <div style={{ height: 220, overflowY: 'auto', background: '#1e293b', borderRadius: 12, padding: 12, marginBottom: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
          {turns.map((t, i) => (
            <div key={i} style={{ alignSelf: t.role === 'user' ? 'flex-end' : 'flex-start', maxWidth: '85%', padding: '7px 11px', borderRadius: 10, fontSize: 13, background: t.role === 'user' ? brandColor : '#334155' }}>
              {t.text}
            </div>
          ))}
        </div>

        <form onSubmit={handleManualSubmit} style={{ display: 'flex', gap: 6, marginBottom: 14 }}>
          <input
            value={draftSpeech}
            onChange={(e) => setDraftSpeech(e.target.value)}
            placeholder="Speak via mic or type a voice test..."
            style={{ flex: 1, padding: '8px 10px', borderRadius: 8, border: '1px solid #334155', background: '#0f172a', color: '#fff', fontSize: 13 }}
          />
          <button type="submit" disabled={busy} style={{ padding: '8px 12px', borderRadius: 8, border: 'none', background: brandColor, color: '#fff', fontWeight: 600, cursor: 'pointer' }}>
            Send
          </button>
        </form>

        <div style={{ display: 'flex', justifyContent: 'center', gap: 12 }}>
          <button
            type="button"
            onClick={() => setMuted((m) => !m)}
            style={{ padding: '10px 14px', borderRadius: 999, border: '1px solid #334155', background: muted ? '#f59e0b' : '#1e293b', color: '#fff', fontWeight: 600, cursor: 'pointer' }}
          >
            {muted ? 'Unmute Mic' : 'Mute Mic'}
          </button>
          <button
            type="button"
            onClick={startMicCapture}
            disabled={muted || listening}
            style={{ padding: '10px 14px', borderRadius: 999, border: 'none', background: listening ? '#16a34a' : brandColor, color: '#fff', fontWeight: 600, cursor: 'pointer' }}
          >
            {listening ? 'Listening...' : 'Push to Talk'}
          </button>
          <button
            type="button"
            onClick={() => void handleHangUp()}
            style={{ padding: '10px 16px', borderRadius: 999, border: 'none', background: '#dc2626', color: '#fff', fontWeight: 600, cursor: 'pointer' }}
          >
            End Call
          </button>
        </div>
      </div>
    </div>
  );
}
