import { FormEvent, useEffect, useRef, useState } from 'react';
import { API_BASE, apiRequest } from './api';

interface FeedbackBadge {
  rating: number | null;
  dismissed: boolean;
  prompt_question: string;
  selected_tags: string[];
  comment: string;
  topic_label: string;
  sentiment: string;
}

interface ConvItem {
  id: string;
  agent_id: string;
  agent_name?: string;
  channel: string;
  external_user_id?: string | null;
  customer_name?: string;
  title: string | null;
  status: string;
  session_number?: number;
  session_summary?: string;
  customer_session_count?: number;
  feedback_state?: string;
  feedback?: FeedbackBadge | null;
  created_at?: string;
}

interface CustomerJourneySession {
  conversation_id: string;
  session_number: number;
  agent_name: string;
  channel: string;
  status: string;
  session_summary: string;
  message_count: number;
  feedback?: FeedbackBadge | null;
  created_at: string;
}

interface CustomerJourney {
  external_user_id: string;
  customer_name: string;
  phone?: string | null;
  email?: string | null;
  total_sessions: number;
  average_rating: number | null;
  sessions: CustomerJourneySession[];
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

function ratingBadgeColors(rating: number): { bg: string; fg: string } {
  if (rating >= 4) return { bg: '#dcfce7', fg: '#166534' };
  if (rating === 3) return { bg: '#fef3c7', fg: '#92400e' };
  return { bg: '#fee2e2', fg: '#991b1b' };
}

export default function LiveInbox({ token, defaultChannelFilter = 'all' }: LiveInboxProps) {
  const [channelFilter, setChannelFilter] = useState(defaultChannelFilter);
  const [viewFilter, setViewFilter] = useState<'all' | 'attention' | 'rated' | 'low' | 'returning'>('all');
  const [conversations, setConversations] = useState<ConvItem[]>([]);
  const [selectedConvId, setSelectedConvId] = useState<string>('');
  const [messages, setMessages] = useState<MsgItem[]>([]);
  const [journey, setJourney] = useState<CustomerJourney | null>(null);
  const [rightTab, setRightTab] = useState<'journey' | 'inspect'>('journey');
  const [inspectedMsg, setInspectedMsg] = useState<MsgItem | null>(null);
  const [replyTo, setReplyTo] = useState<MsgItem | null>(null);
  const [opText, setOpText] = useState('');
  const [learnOpen, setLearnOpen] = useState(false);
  const [learnQ, setLearnQ] = useState('');
  const [learnA, setLearnA] = useState('');
  const [learnEval, setLearnEval] = useState(true);
  const [learnHandback, setLearnHandback] = useState(true);
  const [learnSaving, setLearnSaving] = useState(false);
  const [learnNotice, setLearnNotice] = useState('');
  const [resolutionSummary, setResolutionSummary] = useState('');
  const [resolvingHandoff, setResolvingHandoff] = useState(false);

  async function loadConversations() {
    const params = new URLSearchParams();
    if (viewFilter === 'attention') params.set('status_filter', 'needs_attention');
    if (viewFilter === 'rated') params.set('rating_filter', 'rated');
    if (viewFilter === 'low') params.set('rating_filter', 'low');
    if (viewFilter === 'returning') params.set('returning_only', 'true');
    const qs = params.toString() ? `?${params.toString()}` : '';
    const list = await apiRequest<ConvItem[]>(`/api/v1/conversations${qs}`, {}, token).catch(() => []);
    setConversations(list);
    if (list.length > 0 && !list.some((c) => c.id === selectedConvId)) {
      setSelectedConvId(list[0].id);
    }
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
  }, [token, viewFilter]);

  useEffect(() => {
    if (selectedConvId) void loadMessages(selectedConvId);
  }, [selectedConvId]);

  const activeConv = conversations.find((c) => c.id === selectedConvId) || null;

  useEffect(() => {
    const extId = activeConv?.external_user_id;
    if (!extId) {
      setJourney(null);
      return;
    }
    void apiRequest<CustomerJourney>(
      `/api/v1/feedback/customers/${encodeURIComponent(extId)}/sessions`,
      {},
      token
    )
      .then(setJourney)
      .catch(() => setJourney(null));
  }, [activeConv?.external_user_id, selectedConvId, token]);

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

  async function handleResolveAndResume() {
    if (!activeConv) return;
    setResolvingHandoff(true);
    try {
      await apiRequest(
        `/api/v1/conversations/${activeConv.id}/resolve-handoff`,
        {
          method: 'POST',
          body: JSON.stringify({
            resolution_summary: resolutionSummary.trim() || 'Resolved by human operator in Live Inbox.',
            resume_ai: true,
          }),
        },
        token
      );
      setResolutionSummary('');
      setLearnNotice('Human Resolution Checkpoint saved — AI cleanly resumed!');
      await loadConversations();
      await loadMessages(activeConv.id);
    } catch (err) {
      setLearnNotice(err instanceof Error ? err.message : 'Failed to resolve handoff');
    } finally {
      setResolvingHandoff(false);
    }
  }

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

  function openQuickLearn(customAnswer?: string) {
    const lastUser = [...messages].reverse().find((m) => m.role === 'user');
    const lastOp = customAnswer ?? ([...messages].reverse().find((m) => m.provider === 'human_operator')?.content || opText);
    setLearnQ(lastUser?.content || '');
    setLearnA(lastOp || '');
    setLearnNotice('');
    setLearnOpen(true);
  }

  async function handleSaveFixToKb(e: FormEvent) {
    e.preventDefault();
    if (!activeConv || !learnQ.trim() || !learnA.trim()) return;
    setLearnSaving(true);
    setLearnNotice('');
    try {
      const res = await apiRequest<{ eval_case_added: boolean; status: string }>(
        `/api/v1/conversations/${activeConv.id}/save-fix-to-kb`,
        {
          method: 'POST',
          body: JSON.stringify({
            question_text: learnQ.trim(),
            answer_text: learnA.trim(),
            add_eval_case: learnEval,
            handback_to_ai: learnHandback,
          }),
        },
        token,
      );
      setLearnOpen(false);
      setLearnNotice(
        `Saved to Agent KB${res.eval_case_added ? ' & Eval Regression Suite' : ''}${res.status === 'ai_active' ? ' • Handed back to AI' : ''}`,
      );
      await loadConversations();
    } catch (err) {
      setLearnNotice(err instanceof Error ? err.message : 'Failed to save fix');
    } finally {
      setLearnSaving(false);
    }
  }

  return (
    <div style={{ display: 'grid', gridTemplateColumns: '310px 1fr 320px', gap: 12, height: '75vh' }}>
      {/* Left: Sessions List with Feedback & Returning Filters */}
      <div style={{ border: '1px solid #e5e7eb', borderRadius: 10, padding: 10, overflowY: 'auto', background: '#fff' }}>
        <div style={{ display: 'flex', gap: 4, marginBottom: 6, flexWrap: 'wrap' }}>
          {(['all', 'attention', 'rated', 'low', 'returning'] as const).map((vf) => (
            <button
              key={vf}
              onClick={() => setViewFilter(vf)}
              style={{
                fontSize: 11,
                padding: '4px 8px',
                borderRadius: 999,
                border: '1px solid #d1d5db',
                background: viewFilter === vf ? '#0f172a' : '#fff',
                color: viewFilter === vf ? '#fff' : '#334155',
                cursor: 'pointer',
                fontWeight: 600,
              }}
            >
              {vf === 'all' ? 'All Chats' : vf === 'attention' ? '🆘 Human Queue' : vf === 'rated' ? '★ Rated' : vf === 'low' ? '⚠ Low 1–2★' : '🔁 Returning'}
            </button>
          ))}
        </div>
        <div style={{ display: 'flex', gap: 4, marginBottom: 10, flexWrap: 'wrap' }}>
          {['all', 'web_public', 'whatsapp', 'voice'].map((ch) => (
            <button
              key={ch}
              onClick={() => setChannelFilter(ch)}
              style={{
                fontSize: 10,
                padding: '3px 7px',
                borderRadius: 6,
                border: '1px solid #e2e8f0',
                background: channelFilter === ch ? '#4f46e5' : '#f8fafc',
                color: channelFilter === ch ? '#fff' : '#475569',
                cursor: 'pointer',
              }}
            >
              {ch}
            </button>
          ))}
        </div>

        {filtered.length === 0 && (
          <div style={{ fontSize: 12, color: '#94a3b8', padding: 12, textAlign: 'center' }}>
            No sessions match this filter.
          </div>
        )}

        {filtered.map((c) => {
          const rating = c.feedback?.rating ?? null;
          const rc = rating ? ratingBadgeColors(rating) : null;
          return (
            <div
              key={c.id}
              onClick={() => setSelectedConvId(c.id)}
              style={{
                padding: 10,
                borderRadius: 8,
                marginBottom: 7,
                cursor: 'pointer',
                border: c.id === selectedConvId ? '1px solid #4f46e5' : '1px solid #e5e7eb',
                background: c.id === selectedConvId ? '#eef2ff' : '#fafafa',
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                <div style={{ fontSize: 12, fontWeight: 700, color: '#0f172a', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {c.customer_name || c.external_user_id || 'Guest'}
                </div>
                <div style={{ display: 'flex', gap: 4, flexShrink: 0 }}>
                  {(c.customer_session_count || 1) > 1 && (
                    <span style={{ fontSize: 10, padding: '1px 6px', borderRadius: 999, background: '#e0e7ff', color: '#3730a3', fontWeight: 700 }}>
                      #{c.session_number || 1} ({c.customer_session_count}x)
                    </span>
                  )}
                  {rating && rc && (
                    <span style={{ fontSize: 10, padding: '1px 6px', borderRadius: 999, background: rc.bg, color: rc.fg, fontWeight: 700 }}>
                      ★ {rating}
                    </span>
                  )}
                </div>
              </div>
              <div style={{ fontSize: 11, color: '#475569', marginTop: 3, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {c.session_summary || c.title || 'Chat session'}
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 4, fontSize: 10, color: '#64748b' }}>
                <span>{c.agent_name || c.channel}</span>
                <span style={{ color: c.status === 'human_assigned' ? '#b45309' : '#059669', fontWeight: 600 }}>
                  {c.status === 'human_assigned' ? 'Human' : 'AI'}
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {/* Center: Session Transcript + Contextual Feedback Summary */}
      <div style={{ border: '1px solid #e5e7eb', borderRadius: 10, display: 'flex', flexDirection: 'column', background: '#fff', overflow: 'hidden' }}>
        <div style={{ padding: '10px 14px', borderBottom: '1px solid #e5e7eb', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
          <div style={{ minWidth: 0 }}>
            <div style={{ fontWeight: 700, fontSize: 14, color: '#0f172a' }}>
              {activeConv
                ? `${activeConv.customer_name || activeConv.external_user_id || 'Guest'} • Session #${activeConv.session_number || 1}`
                : 'Select a chat session'}
            </div>
            {activeConv && (
              <div style={{ fontSize: 11, color: '#64748b' }}>
                {activeConv.agent_name || 'Agent'} • {activeConv.channel.toUpperCase()}
                {activeConv.created_at ? ` • ${new Date(activeConv.created_at).toLocaleString()}` : ''}
              </div>
            )}
          </div>
          {activeConv && (
            <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
              <button
                type="button"
                onClick={() => openQuickLearn()}
                style={{ padding: '5px 10px', borderRadius: 6, border: '1px solid #a5b4fc', background: '#eef2ff', color: '#3730a3', cursor: 'pointer', fontSize: 12, fontWeight: 600 }}
              >
                🧠 Save Fix → KB &amp; Eval
              </button>
              <button
                type="button"
                onClick={toggleTakeover}
                style={{
                  padding: '5px 10px',
                  borderRadius: 6,
                  border: `1px solid ${activeConv.status === 'human_assigned' ? '#f59e0b' : '#d1d5db'}`,
                  background: activeConv.status === 'human_assigned' ? '#fef3c7' : '#fff',
                  color: activeConv.status === 'human_assigned' ? '#92400e' : '#0f172a',
                  cursor: 'pointer',
                  fontSize: 12,
                  fontWeight: 600,
                }}
              >
                {activeConv.status === 'human_assigned' ? 'Hand Back to AI' : 'Take Over'}
              </button>
            </div>
          )}
        </div>

        {activeConv?.status === 'human_assigned' && (
          <div style={{ padding: '8px 14px', background: '#fef3c7', borderBottom: '1px solid #fde68a', fontSize: 12, color: '#92400e', display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center', justifyContent: 'space-between' }}>
            <span style={{ fontWeight: 600 }}>
              AI auto-replies paused — Human Handoff Active.
            </span>
            <div style={{ display: 'flex', gap: 6, alignItems: 'center', flex: '1 1 280px', maxWidth: 480 }}>
              <input
                value={resolutionSummary}
                onChange={(e) => setResolutionSummary(e.target.value)}
                placeholder="Resolution note (e.g. Approved 8% discount / updated slot)..."
                style={{ flex: 1, padding: '5px 8px', borderRadius: 6, border: '1px solid #f59e0b', fontSize: 12 }}
              />
              <button
                type="button"
                disabled={resolvingHandoff}
                onClick={() => void handleResolveAndResume()}
                style={{ padding: '5px 10px', borderRadius: 6, border: 'none', background: '#16a34a', color: '#fff', fontWeight: 700, fontSize: 12, cursor: 'pointer', whiteSpace: 'nowrap' }}
              >
                {resolvingHandoff ? 'Resuming...' : 'Resolve & Resume AI'}
              </button>
            </div>
          </div>
        )}
        {learnNotice && (
          <div style={{ padding: '6px 14px', background: '#ecfdf5', borderBottom: '1px solid #a7f3d0', fontSize: 12, color: '#065f46', fontWeight: 600 }}>
            ✓ {learnNotice}
          </div>
        )}

        {/* Contextual Customer Feedback Card */}
        {activeConv?.feedback && !activeConv.feedback.dismissed && activeConv.feedback.rating && (
          <div style={{ padding: '10px 14px', background: '#fffbeb', borderBottom: '1px solid #fde68a', fontSize: 12 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
              <div style={{ fontWeight: 700, color: '#92400e' }}>
                {'★'.repeat(activeConv.feedback.rating)}{'☆'.repeat(5 - activeConv.feedback.rating)}{' '}
                ({activeConv.feedback.rating}/5 • {activeConv.feedback.sentiment})
              </div>
              <span style={{ fontSize: 10, padding: '2px 7px', borderRadius: 999, background: '#fef3c7', color: '#78350f', fontWeight: 600 }}>
                {activeConv.feedback.topic_label}
              </span>
            </div>
            {activeConv.feedback.prompt_question && (
              <div style={{ fontSize: 11, color: '#78350f', marginTop: 3 }}>
                Prompt: <em>{activeConv.feedback.prompt_question}</em>
              </div>
            )}
            {activeConv.feedback.selected_tags.length > 0 && (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 5 }}>
                {activeConv.feedback.selected_tags.map((tag) => (
                  <span key={tag} style={{ fontSize: 11, padding: '2px 8px', borderRadius: 999, background: '#fff', border: '1px solid #fcd34d', color: '#92400e', fontWeight: 600 }}>
                    ✓ {tag}
                  </span>
                ))}
              </div>
            )}
            {activeConv.feedback.comment && (
              <div style={{ marginTop: 5, padding: '6px 9px', borderRadius: 6, background: '#fff', border: '1px solid #fde68a', color: '#0f172a' }}>
                "{activeConv.feedback.comment}"
              </div>
            )}
          </div>
        )}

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
                    <>
                      <button
                        type="button"
                        onClick={() => {
                          setInspectedMsg(m);
                          setRightTab('inspect');
                        }}
                        style={{ fontSize: 10, cursor: 'pointer', color: '#4f46e5' }}
                      >
                        Why this reply?
                      </button>
                      {m.provider === 'human_operator' && (
                        <button
                          type="button"
                          onClick={() => openQuickLearn(m.content)}
                          style={{ fontSize: 10, cursor: 'pointer', color: '#047857', fontWeight: 700 }}
                        >
                          Save as KB Fix
                        </button>
                      )}
                    </>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
        {learnOpen && activeConv && (
          <form onSubmit={handleSaveFixToKb} style={{ padding: 12, background: '#f8fafc', borderTop: '1px solid #cbd5e1', display: 'grid', gap: 8 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <strong style={{ fontSize: 12, color: '#1e1b4b' }}>1-Click Learn: Turn Human Fix into Permanent AI Knowledge &amp; Eval Case</strong>
              <button type="button" onClick={() => setLearnOpen(false)} style={{ fontSize: 11, background: 'none', border: 'none', cursor: 'pointer' }}>Close</button>
            </div>
            <input value={learnQ} onChange={(e) => setLearnQ(e.target.value)} placeholder="Customer Question" required style={{ padding: 7, borderRadius: 6, border: '1px solid #cbd5e1', fontSize: 12 }} />
            <textarea rows={2} value={learnA} onChange={(e) => setLearnA(e.target.value)} placeholder="Verified Answer / Policy" required style={{ padding: 7, borderRadius: 6, border: '1px solid #cbd5e1', fontSize: 12 }} />
            <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap', fontSize: 12 }}>
              <label style={{ display: 'flex', gap: 5, alignItems: 'center' }}>
                <input type="checkbox" checked={learnEval} onChange={(e) => setLearnEval(e.target.checked)} /> Add Eval Regression Case
              </label>
              <label style={{ display: 'flex', gap: 5, alignItems: 'center' }}>
                <input type="checkbox" checked={learnHandback} onChange={(e) => setLearnHandback(e.target.checked)} /> Hand Back to AI
              </label>
              <button type="submit" disabled={learnSaving} style={{ marginLeft: 'auto', padding: '6px 12px', borderRadius: 6, border: 'none', background: '#047857', color: '#fff', fontWeight: 700, cursor: 'pointer' }}>
                {learnSaving ? 'Saving...' : 'Save Fix → KB & Eval'}
              </button>
            </div>
          </form>
        )}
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

      {/* Right: Returning Customer Journey Timeline | Why This Reply? Inspector */}
      <div style={{ border: '1px solid #e5e7eb', borderRadius: 10, padding: 12, overflowY: 'auto', background: '#fff' }}>
        <div style={{ display: 'flex', gap: 6, marginBottom: 12 }}>
          <button
            type="button"
            onClick={() => setRightTab('journey')}
            style={{
              flex: 1,
              fontSize: 11,
              fontWeight: 700,
              padding: '6px 8px',
              borderRadius: 6,
              border: '1px solid #d1d5db',
              background: rightTab === 'journey' ? '#0f172a' : '#fff',
              color: rightTab === 'journey' ? '#fff' : '#334155',
              cursor: 'pointer',
            }}
          >
            Customer History ({journey?.total_sessions || 0})
          </button>
          <button
            type="button"
            onClick={() => setRightTab('inspect')}
            style={{
              flex: 1,
              fontSize: 11,
              fontWeight: 700,
              padding: '6px 8px',
              borderRadius: 6,
              border: '1px solid #d1d5db',
              background: rightTab === 'inspect' ? '#0f172a' : '#fff',
              color: rightTab === 'inspect' ? '#fff' : '#334155',
              cursor: 'pointer',
            }}
          >
            Why This Reply?
          </button>
        </div>

        {rightTab === 'journey' ? (
          !journey ? (
            <p style={{ fontSize: 12, color: '#6b7280' }}>
              Select a conversation to view this customer&apos;s full session history and ratings.
            </p>
          ) : (
            <div style={{ display: 'grid', gap: 10 }}>
              <div style={{ padding: 10, borderRadius: 8, background: '#f8fafc', border: '1px solid #e2e8f0' }}>
                <div style={{ fontWeight: 700, fontSize: 13, color: '#0f172a' }}>{journey.customer_name}</div>
                <div style={{ fontSize: 11, color: '#64748b', marginTop: 2 }}>
                  {journey.phone || journey.email || journey.external_user_id}
                </div>
                <div style={{ display: 'flex', gap: 8, marginTop: 6, fontSize: 11, fontWeight: 600 }}>
                  <span style={{ padding: '2px 7px', borderRadius: 999, background: '#e0e7ff', color: '#3730a3' }}>
                    {journey.total_sessions} {journey.total_sessions === 1 ? 'Session' : 'Sessions'}
                  </span>
                  {journey.average_rating !== null && (
                    <span style={{ padding: '2px 7px', borderRadius: 999, background: '#fef3c7', color: '#92400e' }}>
                      Avg ★ {journey.average_rating.toFixed(1)}
                    </span>
                  )}
                </div>
              </div>

              <div style={{ fontSize: 11, fontWeight: 700, color: '#475569', textTransform: 'uppercase' }}>
                All Sessions (Click to Inspect)
              </div>

              {journey.sessions.map((s) => {
                const isCurrent = s.conversation_id === selectedConvId;
                const rc = s.feedback?.rating ? ratingBadgeColors(s.feedback.rating) : null;
                return (
                  <button
                    key={s.conversation_id}
                    type="button"
                    onClick={() => setSelectedConvId(s.conversation_id)}
                    style={{
                      textAlign: 'left',
                      padding: 9,
                      borderRadius: 8,
                      border: isCurrent ? '1px solid #4f46e5' : '1px solid #e2e8f0',
                      background: isCurrent ? '#eef2ff' : '#fff',
                      cursor: 'pointer',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <strong style={{ fontSize: 12, color: '#0f172a' }}>
                        Session #{s.session_number}
                      </strong>
                      {s.feedback?.rating && rc ? (
                        <span style={{ fontSize: 10, padding: '1px 6px', borderRadius: 999, background: rc.bg, color: rc.fg, fontWeight: 700 }}>
                          ★ {s.feedback.rating}
                        </span>
                      ) : (
                        <span style={{ fontSize: 10, color: '#94a3b8' }}>{s.message_count} msgs</span>
                      )}
                    </div>
                    <div style={{ fontSize: 11, color: '#334155', marginTop: 3 }}>
                      {s.session_summary}
                    </div>
                    {s.feedback?.selected_tags && s.feedback.selected_tags.length > 0 && (
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 3, marginTop: 4 }}>
                        {s.feedback.selected_tags.slice(0, 3).map((t) => (
                          <span key={t} style={{ fontSize: 10, padding: '1px 6px', borderRadius: 999, background: '#f1f5f9', color: '#475569' }}>
                            {t}
                          </span>
                        ))}
                      </div>
                    )}
                    <div style={{ fontSize: 10, color: '#94a3b8', marginTop: 4 }}>
                      {s.agent_name} • {new Date(s.created_at).toLocaleString()}
                    </div>
                  </button>
                );
              })}
            </div>
          )
        ) : !inspectedMsg ? (
          <p style={{ fontSize: 12, color: '#6b7280' }}>
            Click &quot;Why this reply?&quot; on any AI message to inspect model, scope, RAG sources, and tools.
          </p>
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
