import { FormEvent, useEffect, useState } from 'react';
import { apiRequest } from './api';
import Modal from './Modal';

interface VoiceCallItem {
  id: string;
  room_name: string;
  caller_number: string;
  direction: string;
  status: string;
  duration_seconds: number;
  transcript_summary: string;
}

export default function VoicePanel({
  token,
  selectedAgentId,
}: {
  token: string;
  selectedAgentId: string;
}) {
  const [calls, setCalls] = useState<VoiceCallItem[]>([]);
  const [notice, setNotice] = useState('');
  const [showConnect, setShowConnect] = useState(false);
  const [showOutbound, setShowOutbound] = useState(false);
  const [transferCall, setTransferCall] = useState<VoiceCallItem | null>(null);

  const [lkUrl, setLkUrl] = useState('wss://your-livekit.livekit.cloud');
  const [lkKey, setLkKey] = useState('');
  const [lkSecret, setLkSecret] = useState('');
  const [lkDid, setLkDid] = useState('');
  const [lastChannelId, setLastChannelId] = useState('');

  const [outChannelId, setOutChannelId] = useState('');
  const [outPhone, setOutPhone] = useState('+91');
  const [outText, setOutText] = useState('Hello, this is a friendly reminder about your appointment.');
  const [transferTarget, setTransferTarget] = useState('+91');
  const [transferNote, setTransferNote] = useState('Customer requested human support.');

  async function refreshCalls() {
    const list = await apiRequest<VoiceCallItem[]>('/api/v1/voice/calls', {}, token).catch(() => []);
    setCalls(list);
  }

  useEffect(() => {
    void refreshCalls();
  }, [token]);

  async function handleConnect(e: FormEvent) {
    e.preventDefault();
    if (!selectedAgentId) {
      setNotice('Please select or create an AI Agent first.');
      return;
    }
    const res = await apiRequest<{ voice_channel_id: string; webhook_base: string }>(
      '/api/v1/channels/voice/connect',
      {
        method: 'POST',
        body: JSON.stringify({
          agent_id: selectedAgentId,
          provider: 'livekit',
          livekit_url: lkUrl,
          livekit_api_key: lkKey,
          livekit_api_secret: lkSecret,
          phone_did: lkDid || null,
        }),
      },
      token
    );
    setLastChannelId(res.voice_channel_id);
    setOutChannelId(res.voice_channel_id);
    setShowConnect(false);
    setNotice(`LiveKit Voice connected! Channel ID: ${res.voice_channel_id}`);
  }

  async function handleOutbound(e: FormEvent) {
    e.preventDefault();
    const res = await apiRequest<{ call_id: string; room_name: string }>(
      '/api/v1/channels/voice/outbound',
      {
        method: 'POST',
        body: JSON.stringify({
          voice_channel_id: outChannelId || lastChannelId,
          to_number: outPhone,
          reminder_text: outText,
        }),
      },
      token
    );
    setShowOutbound(false);
    setNotice(`Outbound call started in room ${res.room_name}`);
    await refreshCalls();
  }

  async function handleWarmTransfer(e: FormEvent) {
    e.preventDefault();
    if (!transferCall) return;
    await apiRequest(
      `/api/v1/channels/voice/calls/${transferCall.id}/warm-transfer`,
      {
        method: 'POST',
        body: JSON.stringify({ target_sip_or_phone: transferTarget, whisper_summary: transferNote }),
      },
      token
    );
    setTransferCall(null);
    setNotice(`Call transferred to ${transferTarget}`);
    await refreshCalls();
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h2 style={{ margin: 0, fontSize: 20 }}>Voice, LiveKit &amp; SIP Calls ({calls.length})</h2>
          <div style={{ fontSize: 12, color: '#64748b' }}>Connect LiveKit WebRTC/SIP, launch outbound reminder calls &amp; warm-transfer to humans</div>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button onClick={() => setShowOutbound(true)}>+ Outbound Reminder Call</button>
          <button className="btn-primary" onClick={() => setShowConnect(true)}>+ Connect LiveKit / SIP</button>
        </div>
      </div>

      {notice && (
        <div style={{ padding: 10, marginBottom: 14, borderRadius: 10, background: '#eef2ff', color: '#3730a3', fontSize: 13 }}>
          {notice}
        </div>
      )}

      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <table className="data-table">
          <thead>
            <tr><th>Room</th><th>Caller / To</th><th>Direction</th><th>Status</th><th>Duration</th><th>Action</th></tr>
          </thead>
          <tbody>
            {calls.length === 0 ? (
              <tr><td colSpan={6} style={{ textAlign: 'center', color: '#64748b', padding: 24 }}>No voice calls logged yet. Test via Public Chat &quot;Call AI&quot; or connect LiveKit.</td></tr>
            ) : calls.map((c) => (
              <tr key={c.id}>
                <td><code>{c.room_name}</code></td>
                <td>{c.caller_number || '-'}</td>
                <td><span className="badge">{c.direction}</span></td>
                <td><span className={`badge ${c.status === 'completed' ? 'badge-ok' : 'badge-warn'}`}>{c.status}</span></td>
                <td>{c.duration_seconds}s</td>
                <td>
                  <button onClick={() => setTransferCall(c)}>Warm Transfer</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <Modal title="Connect LiveKit Voice & SIP Trunk" open={showConnect} onClose={() => setShowConnect(false)}>
        <form onSubmit={handleConnect} style={{ display: 'grid', gap: 10 }}>
          <input value={lkUrl} onChange={(e) => setLkUrl(e.target.value)} placeholder="LiveKit URL (wss://...)" required />
          <input value={lkKey} onChange={(e) => setLkKey(e.target.value)} placeholder="LiveKit API Key" required />
          <input type="password" value={lkSecret} onChange={(e) => setLkSecret(e.target.value)} placeholder="LiveKit API Secret" required />
          <input value={lkDid} onChange={(e) => setLkDid(e.target.value)} placeholder="SIP Phone DID (optional)" />
          <button type="submit" className="btn-primary">Save LiveKit Voice Channel</button>
        </form>
      </Modal>

      <Modal title="Start Outbound Reminder Call" open={showOutbound} onClose={() => setShowOutbound(false)}>
        <form onSubmit={handleOutbound} style={{ display: 'grid', gap: 10 }}>
          <input value={outChannelId} onChange={(e) => setOutChannelId(e.target.value)} placeholder="Voice Channel ID" required />
          <input value={outPhone} onChange={(e) => setOutPhone(e.target.value)} placeholder="Destination Phone (+91...)" required />
          <textarea rows={2} value={outText} onChange={(e) => setOutText(e.target.value)} placeholder="Reminder script" required />
          <button type="submit" className="btn-primary">Launch Outbound Call</button>
        </form>
      </Modal>

      <Modal title="Warm Transfer Call to Human" open={Boolean(transferCall)} onClose={() => setTransferCall(null)}>
        <form onSubmit={handleWarmTransfer} style={{ display: 'grid', gap: 10 }}>
          <input value={transferTarget} onChange={(e) => setTransferTarget(e.target.value)} placeholder="Agent Phone or SIP URI" required />
          <textarea rows={2} value={transferNote} onChange={(e) => setTransferNote(e.target.value)} placeholder="Whisper summary for human agent" />
          <button type="submit" className="btn-primary">Transfer Call</button>
        </form>
      </Modal>
    </div>
  );
}
