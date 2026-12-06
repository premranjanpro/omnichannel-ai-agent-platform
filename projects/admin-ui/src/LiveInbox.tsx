import { FormEvent, useEffect, useRef, useState } from 'react';
import { API_BASE, apiRequest } from './api';

interface ConvItem {
  id: string;
  channel: string;
  title: string | null;
  status: string;
}

interface MsgItem {
  id: string;
  role: string;
  content: string;
  provider?: string | null;
  model?: string | null;
  input_tokens: number;
  output_tokens: number;
  latency_ms: number;
  reply_to_message_id?: string | null;
  metadata_json?: {
    model_scope?: string;
    reason_summary?: string;
    citations?: { filename: string; page_number: number }[];
    actions_performed?: { tool_name?: string; plugin_id?: string; status?: string; missing_fields?: string[] }[];
    rag_confidence?: number;
  } | null;
}

interface LiveInboxProps {
  token: string;
  defaultChannelFilter?: string;
}

export default function LiveInbox({ token, defaultChannelFilter = 'all' }: LiveInboxProps) {
  const [channelFilter, setChannelFilter] = useState(defaultChannelFilter);
  const [conversations, setConversations] = useState<ConvItem[]>([]);
  const [selectedConvId, setSelectedConvId] = useState<string>('');
  const [messages, setMessages] = useState<MsgItem[]>([]);
  const [inspectedMsg, setInspectedMsg] = useState<MsgItem | null>(null);
  const [replyTo, setReplyTo] = useState<MsgItem | null>(null);
  const [opText, setOpText] = useState('');

  async function loadConversations() {
    const list = await apiRequest<ConvItem[]>('/api/v1/conversations', {}, token).catch(() => []);
    setConversations(list);
    if (!selectedConvId && list[0]) setSelectedConvId(list[0].id);
  }

  async function loadMessages(convId: string) {
    if (!convId) return;
    const msgs = await apiRequest<MsgItem[]>(
      `/api/v1/conversations/${convId}/messages`,
      {},
      token
    ).catch(() => []);
    setMessages(msgs);
  }

  useEffect(() => {
    void loadConversations();
  }, [token]);

  useEffect(() => {
    if (selectedConvId) void loadMessages(selectedConvId);
  }, [selectedConvId]);

  const lastSeqRef = useRef(0);

  useEffect(() => {
    const afterSeqParam = lastSeqRef.current > 0 ? `&after_seq=${lastSeqRef.current}` : '';
    const wsUrl = API_BASE.replace(/^http/, 'ws') + `/ws/inbox?token=${encodeURIComponent(token)}${afterSeqParam}`;
    const ws = new WebSocket(wsUrl);
    ws.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data);
        if (typeof data.seq === 'number' && data.seq > lastSeqRef.current) {
          lastSeqRef.current = data.seq;
        }
        if (data.event === 'new_message') {
          void loadConversations();
          if (data.conversation_id === selectedConvId) {
            void loadMessages(selectedConvId);
          }
        }
      } catch {
        // ignore malformed frames
      }
    };
    return () => ws.close();
  }, [token, selectedConvId]);

  const filtered = conversations.filter((c) =>
    channelFilter === 'all' ? true : c.channel === channelFilter
  );
  const activeConv = conversations.find((c) => c.id === selectedConvId) || null;

  async function toggleTakeover() {
    if (!activeConv) return;
    const action = activeConv.status === 'human_assigned' ? 'handback' : 'takeover';
    await apiRequest(`/api/v1/conversations/${activeConv.id}/${action}`, { method: 'POST' }, token);
    await loadConversations();
  }

  async function sendOperatorReply(e: FormEvent) {
    e.preventDefault();
    if (!activeConv || !opText.trim()) return;
    await apiRequest(
      `/api/v1/conversations/${activeConv.id}/operator-reply`,
      {
        method: 'POST',
        body: JSON.stringify({
          message: opText.trim(),
          reply_to_message_id: replyTo?.id || null,
        }),
      },
      token
    );
    setOpText('');
    setReplyTo(null);
    await loadMessages(activeConv.id);
    await loadConversations();
  }

  return (
    <div style={{ display: 'grid', gridTemplateColumns: '280px 1fr 300px', gap: 12, height: '72vh' }}>
      {/* Left: Conversations */}
      <div style={{ border: '1px solid #e5e7eb', borderRadius: 10, padding: 10, overflowY: 'auto', background: '#fff' }}>
        <div style={{ display: 'flex', gap: 4, marginBottom: 10, flexWrap: 'wrap' }}>
          {['all', 'web_public', 'whatsapp', 'voice'].map((ch) => (
            <button
              key={ch}
              onClick={() => setChannelFilter(ch)}
              style={{
                fontSize: 11,
                padding: '4px 8px',
                borderRadius: 6,
                border: '1px solid #d1d5db',
                background: channelFilter === ch ? '#4f46e5' : '#fff',
                color: channelFilter === ch ? '#fff' : '#374151',
                cursor: 'pointer',
              }}
            >
              {ch}
            </button>
          ))}
        </div>
        {filtered.map((c) => (
          <div
            key={c.id}
            onClick={() => setSelectedConvId(c.id)}
            style={{
              padding: 9,
              borderRadius: 8,
              marginBottom: 6,
              cursor: 'pointer',
              border: c.id === selectedConvId ? '1px solid #4f46e5' : '1px solid #f1f5f9',
              background: c.id === selectedConvId ? '#eef2ff' : '#fafafa',
            }}
          >
            <div style={{ fontSize: 12, fontWeight: 700 }}>
              [{c.channel}] {c.title || c.id.slice(0, 8)}
            </div>
            <div style={{ fontSize: 11, color: c.status === 'human_assigned' ? '#b45309' : '#059669' }}>
              {c.status === 'human_assigned' ? 'Human Takeover' : 'AI Active'}
            </div>
          </div>
        ))}
      </div>

      {/* Center: Real-time Chat Thread */}
      <div style={{ border: '1px solid #e5e7eb', borderRadius: 10, display: 'flex', flexDirection: 'column', background: '#fff' }}>
        <div style={{ padding: '10px 14px', borderBottom: '1px solid #e5e7eb', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <strong>{activeConv ? `${activeConv.channel.toUpperCase()} — ${activeConv.title || ''}` : 'Select a conversation'}</strong>
          {activeConv && (
            <button onClick={toggleTakeover} style={{ padding: '5px 10px', borderRadius: 6, border: '1px solid #d1d5db', cursor: 'pointer' }}>
              {activeConv.status === 'human_assigned' ? 'Hand Back to AI' : 'Take Over'}
            </button>
          )}
        </div>
        <div style={{ flex: 1, overflowY: 'auto', padding: 14, background: '#f9fafb' }}>
          {messages.map((m) => (
            <div key={m.id} style={{ marginBottom: 12, display: 'flex', flexDirection: 'column', alignItems: m.role === 'user' ? 'flex-start' : 'flex-end' }}>
              {m.reply_to_message_id && (
                <div style={{ fontSize: 11, color: '#6b7280', marginBottom: 2 }}>
                  Replying to #{m.reply_to_message_id.slice(0, 6)}
                </div>
              )}
              <div style={{
                maxWidth: '78%',
                padding: '8px 12px',
                borderRadius: 10,
                background: m.role === 'user' ? '#ffffff' : (m.provider === 'human_operator' ? '#fef3c7' : '#eef2ff'),
                border: '1px solid #e5e7eb',
              }}>
                <div style={{ fontSize: 13, whiteSpace: 'pre-wrap' }}>{m.content}</div>
                <div style={{ display: 'flex', gap: 8, marginTop: 4, fontSize: 11, color: '#6b7280' }}>
                  <span>{m.provider || m.role}{m.model ? `/${m.model}` : ''}</span>
                  <button type="button" onClick={() => setReplyTo(m)} style={{ fontSize: 10, cursor: 'pointer' }}>Reply</button>
                  {m.role === 'assistant' && (
                    <button type="button" onClick={() => setInspectedMsg(m)} style={{ fontSize: 10, cursor: 'pointer', color: '#4f46e5' }}>Why this reply?</button>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
        <form onSubmit={sendOperatorReply} style={{ padding: 10, borderTop: '1px solid #e5e7eb' }}>
          {replyTo && (
            <div style={{ fontSize: 11, background: '#f1f5f9', padding: '4px 8px', borderRadius: 6, marginBottom: 6, display: 'flex', justifyContent: 'space-between' }}>
              <span>Quoting: {replyTo.content.slice(0, 60)}...</span>
              <button type="button" onClick={() => setReplyTo(null)}>x</button>
            </div>
          )}
          <div style={{ display: 'flex', gap: 8 }}>
            <input value={opText} onChange={(e) => setOpText(e.target.value)} placeholder="Type human operator reply..." style={{ flex: 1, padding: 8, borderRadius: 6, border: '1px solid #d1d5db' }} />
            <button type="submit" style={{ padding: '8px 14px', borderRadius: 6, border: 'none', background: '#4f46e5', color: '#fff', fontWeight: 600 }}>Send</button>
          </div>
        </form>
      </div>

      {/* Right: Why This Reply? Inspector */}
      <div style={{ border: '1px solid #e5e7eb', borderRadius: 10, padding: 12, overflowY: 'auto', background: '#fff' }}>
        <h4 style={{ marginTop: 0 }}>Why This Reply? (Model Log)</h4>
        {!inspectedMsg ? (
          <p style={{ fontSize: 12, color: '#6b7280' }}>Click "Why this reply?" on any AI message to inspect model, scope, RAG sources, and tools.</p>
        ) : (
          <div style={{ fontSize: 12, display: 'grid', gap: 8 }}>
            <div><strong>Provider / Model:</strong> {inspectedMsg.provider} / {inspectedMsg.model}</div>
            <div><strong>Model Scope:</strong> <code>{inspectedMsg.metadata_json?.model_scope || 'default'}</code></div>
            <div><strong>Tokens:</strong> {inspectedMsg.input_tokens} in / {inspectedMsg.output_tokens} out</div>
            <div><strong>Latency:</strong> {inspectedMsg.latency_ms} ms</div>
            <div><strong>Reason Summary:</strong><div style={{ background: '#f8fafc', padding: 8, borderRadius: 6, marginTop: 4 }}>{inspectedMsg.metadata_json?.reason_summary || 'Standard LLM generation'}</div></div>
            {inspectedMsg.metadata_json?.citations && inspectedMsg.metadata_json.citations.length > 0 && (
              <div>
                <strong>RAG Sources ({typeof inspectedMsg.metadata_json.rag_confidence === 'number' ? `${Math.round(inspectedMsg.metadata_json.rag_confidence * 100)}% conf` : 'matched'}):</strong>
                {inspectedMsg.metadata_json.citations.map((c, i) => <div key={i}>• {c.filename} (p.{c.page_number})</div>)}
              </div>
            )}
            {inspectedMsg.metadata_json?.actions_performed && inspectedMsg.metadata_json.actions_performed.length > 0 && (
              <div>
                <strong>Execution Timeline (Tools):</strong>
                <div style={{ display: 'grid', gap: 4, marginTop: 4 }}>
                  {inspectedMsg.metadata_json.actions_performed.map((act, i) => (
                    <div key={i} style={{ background: '#f1f5f9', padding: '4px 8px', borderRadius: 6, fontSize: 11 }}>
                      <strong>{act.tool_name || act.plugin_id || 'tool'}</strong>{' '}
                      <span className="badge" style={{ fontSize: 10 }}>{act.status || 'executed'}</span>
                      {act.missing_fields && act.missing_fields.length > 0 && (
                        <div style={{ color: '#b45309' }}>Missing: {act.missing_fields.join(', ')}</div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
