import { FormEvent, useState } from 'react';
import { apiRequest } from './api';
import RichChatBlocks, { UiBlock } from './RichChatBlocks';

interface CopilotMessage {
  role: 'user' | 'assistant';
  text: string;
  ui_blocks?: UiBlock[];
}

const QUICK_PROMPTS = [
  "How many leads came in today?",
  "Which leads are pending follow-up?",
  "Send follow-up email to hot leads",
  "Skip all cold leads",
  "Show tasks for every agent",
];

export default function AdminCopilotDrawer({
  token,
  open,
  onClose,
}: {
  token: string;
  open: boolean;
  onClose: () => void;
}) {
  const [messages, setMessages] = useState<CopilotMessage[]>([
    {
      role: 'assistant',
      text: 'Hi! I am Puruva Admin Copilot. Ask me about today’s leads, pending follow-ups, email outreach, skipping cold leads, or specialist agent tasks.',
      ui_blocks: [
        {
          type: 'action_chips',
          chips: QUICK_PROMPTS.map((q) => ({ label: q, message: q })),
        },
      ],
    },
  ]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);

  if (!open) return null;

  async function sendQuery(text: string) {
    if (!text.trim() || loading) return;
    setMessages((prev) => [...prev, { role: 'user', text }]);
    setLoading(true);
    try {
      const res = await apiRequest<{ reply: string; ui_blocks?: UiBlock[] }>(
        '/api/v1/tenants/me/admin-ai/chat',
        { method: 'POST', body: JSON.stringify({ message: text }) },
        token,
      );
      setMessages((prev) => [
        ...prev,
        { role: 'assistant', text: res.reply, ui_blocks: res.ui_blocks || [] },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        { role: 'assistant', text: err instanceof Error ? err.message : 'Copilot request failed' },
      ]);
    } finally {
      setLoading(false);
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const txt = input.trim();
    if (!txt) return;
    setInput('');
    await sendQuery(txt);
  }

  return (
    <div
      style={{
        position: 'fixed',
        right: 20,
        bottom: 20,
        width: 480,
        maxWidth: '94vw',
        height: 600,
        maxHeight: '85vh',
        background: '#ffffff',
        border: '1px solid #cbd5e1',
        borderRadius: 16,
        boxShadow: '0 20px 50px rgba(15, 23, 42, 0.22)',
        display: 'flex',
        flexDirection: 'column',
        zIndex: 200,
        overflow: 'hidden',
      }}
    >
      <div
        style={{
          padding: '12px 16px',
          background: 'linear-gradient(135deg, #4f46e5, #0ea5e9)',
          color: '#fff',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
        }}
      >
        <div>
          <div style={{ fontWeight: 700, fontSize: 14 }}>Puruva Admin AI Copilot</div>
          <div style={{ fontSize: 11, opacity: 0.9 }}>Live Leads, Follow-Ups, Bulk Email &amp; Agent Tasks</div>
        </div>
        <button
          type="button"
          onClick={onClose}
          style={{ background: 'rgba(255,255,255,0.2)', border: 'none', color: '#fff', borderRadius: 8, padding: '4px 10px', cursor: 'pointer', fontWeight: 700 }}
        >
          ✕
        </button>
      </div>

      <div style={{ flex: 1, overflowY: 'auto', padding: 14, background: '#f8fafc', display: 'flex', flexDirection: 'column', gap: 10 }}>
        {messages.map((m, idx) => (
          <div key={idx} style={{ alignSelf: m.role === 'user' ? 'flex-end' : 'flex-start', maxWidth: '92%' }}>
            <div
              style={{
                padding: '10px 13px',
                borderRadius: 12,
                background: m.role === 'user' ? '#4f46e5' : '#ffffff',
                color: m.role === 'user' ? '#ffffff' : '#0f172a',
                border: m.role === 'user' ? 'none' : '1px solid #e2e8f0',
                fontSize: 13,
              }}
            >
              <div style={{ whiteSpace: 'pre-wrap' }}>{m.text}</div>
              {m.role === 'assistant' && m.ui_blocks && (
                <RichChatBlocks
                  blocks={m.ui_blocks}
                  onAction={(msg) => void sendQuery(msg)}
                  onFormSubmit={(title, values) => {
                    const formatted = Object.entries(values).map(([k, v]) => `${k}: ${v}`).join(', ');
                    void sendQuery(`${title} — ${formatted}`);
                  }}
                />
              )}
            </div>
          </div>
        ))}
        {loading && <div style={{ fontSize: 12, color: '#64748b' }}>Analyzing live workspace data...</div>}
      </div>

      <form onSubmit={handleSubmit} style={{ display: 'flex', gap: 8, padding: 10, borderTop: '1px solid #e2e8f0', background: '#fff' }}>
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about leads, follow-ups, email, skip, agents..."
          style={{ flex: 1 }}
        />
        <button type="submit" className="btn btn-primary" disabled={loading}>Send</button>
      </form>
    </div>
  );
}
