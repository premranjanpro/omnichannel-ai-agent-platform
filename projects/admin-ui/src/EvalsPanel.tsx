import { FormEvent, useMemo, useState } from 'react';
import { apiRequest } from './api';
import ReadinessAndOpsPanel from './ReadinessAndOpsPanel';

interface ShadowItem {
  user_query?: string;
  original_reply?: string;
  shadow_reply?: string;
  latency_ms?: number;
}

const PROMPT_PRESETS = [
  {
    label: 'Concise & Sales-Focused',
    prompt: 'Be extra concise, highlight pricing clearly, capture the customer lead, and offer a booking or payment link.',
  },
  {
    label: 'Strict RAG Grounded (No Guessing)',
    prompt: 'Answer strictly from verified Knowledge Base excerpts. Never guess prices or policies. If unsure, offer human handoff.',
  },
  {
    label: 'Warm Multilingual Concierge',
    prompt: 'Reply warmly in the customer’s language (English/Hinglish), confirm all booking details in a structured summary, and schedule follow-up.',
  },
];

export default function EvalsPanel({
  token,
  agents,
  selectedAgentId,
  setSelectedAgentId,
  evalPrompt,
  setEvalPrompt,
  shadowResults,
  onRunReplay,
  onNotice,
}: {
  token: string;
  agents: { id: string; name: string; industry: string }[];
  selectedAgentId: string;
  setSelectedAgentId: (id: string) => void;
  evalPrompt: string;
  setEvalPrompt: (v: string) => void;
  shadowResults: string;
  onRunReplay: (e: FormEvent) => Promise<void>;
  onNotice: (msg: string) => void;
}) {
  const [applying, setApplying] = useState(false);

  const parsedItems: ShadowItem[] = useMemo(() => {
    if (!shadowResults) return [];
    try {
      const data = JSON.parse(shadowResults);
      if (Array.isArray(data)) return data;
      if (Array.isArray(data?.results)) return data.results;
      return [];
    } catch {
      return [];
    }
  }, [shadowResults]);

  async function applyPromptToLiveAgent() {
    const targetId = selectedAgentId || agents[0]?.id;
    if (!targetId || !evalPrompt.trim()) return;
    setApplying(true);
    try {
      await apiRequest(
        `/api/v1/agents/${targetId}`,
        { method: 'PATCH', body: JSON.stringify({ system_prompt: evalPrompt.trim() }) },
        token,
      );
      onNotice('Updated live AI Agent system prompt!');
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to update agent prompt');
    } finally {
      setApplying(false);
    }
  }

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="page-header">
        <div>
          <h2 className="page-title">AI Quality Evals &amp; Shadow Prompt Replay</h2>
          <p className="page-subtitle">
            Safely test a new AI instruction/prompt against your last 5 real customer chats side-by-side before pushing it to live users.
          </p>
        </div>
        {agents.length > 0 && (
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <select
              value={selectedAgentId || agents[0]?.id || ''}
              onChange={(e) => setSelectedAgentId(e.target.value)}
            >
              {agents.map((a) => (
                <option key={a.id} value={a.id}>{a.name} ({a.industry})</option>
              ))}
            </select>
            <button
              type="button"
              className="btn"
              disabled={applying}
              onClick={() => void applyPromptToLiveAgent()}
            >
              {applying ? 'Applying...' : 'Apply Prompt to Live Agent'}
            </button>
          </div>
        )}
      </div>

      {/* Phase 6: Readiness Gate, 15-Scenario Test Lab & Operations Timeline */}
      <ReadinessAndOpsPanel
        token={token}
        agentId={selectedAgentId || agents[0]?.id || ''}
        onNotice={onNotice}
      />

      {/* How It Works */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 12 }}>
        <div className="card">
          <div style={{ fontSize: 12, fontWeight: 700, color: '#4f46e5' }}>Step 1: Pick or Write Prompt</div>
          <div style={{ fontSize: 12, color: '#475569', marginTop: 4 }}>
            Choose a preset below or write a candidate instruction for your AI agent.
          </div>
        </div>
        <div className="card">
          <div style={{ fontSize: 12, fontWeight: 700, color: '#0ea5e9' }}>Step 2: Shadow Replay</div>
          <div style={{ fontSize: 12, color: '#475569', marginTop: 4 }}>
            Re-runs your last 5 real customer queries in sandbox mode without messaging customers.
          </div>
        </div>
        <div className="card">
          <div style={{ fontSize: 12, fontWeight: 700, color: '#10b981' }}>Step 3: Compare &amp; Deploy</div>
          <div style={{ fontSize: 12, color: '#475569', marginTop: 4 }}>
            Compare Old vs. New replies side-by-side, then click Apply Prompt to go live.
          </div>
        </div>
      </div>

      <form onSubmit={onRunReplay} className="card" style={{ display: 'grid', gap: 10 }}>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
          <span style={{ fontSize: 12, fontWeight: 600, color: '#64748b' }}>Quick Presets:</span>
          {PROMPT_PRESETS.map((p) => (
            <button
              key={p.label}
              type="button"
              className="btn"
              style={{ fontSize: 11, padding: '4px 10px' }}
              onClick={() => setEvalPrompt(p.prompt)}
            >
              {p.label}
            </button>
          ))}
        </div>
        <label style={{ fontSize: 13, fontWeight: 600 }}>Candidate System Prompt</label>
        <textarea
          rows={3}
          value={evalPrompt}
          onChange={(e) => setEvalPrompt(e.target.value)}
          placeholder="Describe how the AI should behave, greet, quote, and handle edge cases..."
        />
        <button type="submit" className="btn btn-primary" style={{ width: 'fit-content' }}>
          Run Shadow Replay (Last 5 Chats)
        </button>
      </form>

      {parsedItems.length > 0 ? (
        <div style={{ display: 'grid', gap: 12 }}>
          {parsedItems.map((it, idx) => (
            <div key={idx} className="card" style={{ display: 'grid', gap: 10 }}>
              <div style={{ fontSize: 13, fontWeight: 700 }}>
                Query #{idx + 1}: &ldquo;{it.user_query || 'Sample Query'}&rdquo;
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                <div style={{ background: '#f8fafc', padding: 10, borderRadius: 8, border: '1px solid #e2e8f0' }}>
                  <div style={{ fontSize: 11, fontWeight: 700, color: '#64748b', marginBottom: 4 }}>Previous Live Reply</div>
                  <div style={{ fontSize: 12, whiteSpace: 'pre-wrap' }}>{it.original_reply || '—'}</div>
                </div>
                <div style={{ background: '#eef2ff', padding: 10, borderRadius: 8, border: '1px solid #c7d2fe' }}>
                  <div style={{ fontSize: 11, fontWeight: 700, color: '#3730a3', marginBottom: 4 }}>New Shadow Reply</div>
                  <div style={{ fontSize: 12, whiteSpace: 'pre-wrap' }}>{it.shadow_reply || '—'}</div>
                </div>
              </div>
            </div>
          ))}
        </div>
      ) : shadowResults ? (
        <div className="card">
          <h4 style={{ marginTop: 0 }}>Replay Output</h4>
          <pre style={{ background: '#0f172a', color: '#e2e8f0', padding: 12, borderRadius: 8, overflowX: 'auto', margin: 0 }}>
            {shadowResults}
          </pre>
        </div>
      ) : null}
    </div>
  );
}
