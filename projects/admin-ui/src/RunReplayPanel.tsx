import { useEffect, useState } from 'react';
import { apiRequest } from './api';

interface RunSummary {
  run_id: string;
  short_code: string;
  intent: string;
  channel: string;
  status: string;
  user_request: string;
  total_cost_inr: number;
  created_at: string;
}

interface ReplayTimelineItem {
  step_key: string;
  order: number;
  title: string;
  agent: string;
  tool: string;
  parallel_group: string | null;
  status: string;
  verification_status: string;
  latency_ms: number;
  input_summary: string;
  output_summary: string;
  error: string;
}

interface ReplayDetail extends RunSummary {
  timeline: ReplayTimelineItem[];
}

export default function RunReplayPanel({ token }: { token: string }) {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [selected, setSelected] = useState<ReplayDetail | null>(null);
  const [loading, setLoading] = useState(false);

  async function loadRuns() {
    try {
      const list = await apiRequest<RunSummary[]>('/api/v1/orchestration/runs', {}, token);
      setRuns(list);
      if (list.length > 0 && !selected) {
        await openReplay(list[0].run_id);
      }
    } catch {
      // ignore
    }
  }

  async function openReplay(runId: string) {
    setLoading(true);
    try {
      const detail = await apiRequest<ReplayDetail>(`/api/v1/orchestration/runs/${runId}/replay`, {}, token);
      setSelected(detail);
    } finally {
      setLoading(false);
    }
  }

  async function handleResume(runId: string, approveWaiting: boolean) {
    setLoading(true);
    try {
      const detail = await apiRequest<ReplayDetail>(
        `/api/v1/orchestration/runs/${runId}/resume`,
        { method: 'POST', body: JSON.stringify({ approve_waiting: approveWaiting }) },
        token
      );
      setSelected(detail);
      await loadRuns();
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadRuns();
  }, [token]);

  return (
    <div className="card" style={{ display: 'grid', gap: 14 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h3 style={{ margin: 0 }}>Agent Run Replay &amp; Durable Checkpoints</h3>
          <div style={{ fontSize: 12, color: '#64748b' }}>
            Inspect every step the AI planned, executed, verified, or compensated (sensitive fields redacted).
          </div>
        </div>
        <button type="button" className="btn" onClick={() => void loadRuns()}>Refresh Runs</button>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '300px 1fr', gap: 14 }}>
        <div style={{ border: '1px solid #e2e8f0', borderRadius: 8, maxHeight: 360, overflowY: 'auto' }}>
          {runs.length === 0 ? (
            <div style={{ padding: 16, fontSize: 12, color: '#64748b' }}>No orchestrated runs recorded yet.</div>
          ) : (
            runs.map((r) => (
              <button
                key={r.run_id}
                type="button"
                onClick={() => void openReplay(r.run_id)}
                style={{
                  width: '100%',
                  textAlign: 'left',
                  padding: '10px 12px',
                  border: 'none',
                  borderBottom: '1px solid #f1f5f9',
                  background: selected?.run_id === r.run_id ? '#eef2ff' : '#fff',
                  cursor: 'pointer',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, fontWeight: 700 }}>
                  <span>#{r.short_code}</span>
                  <span className={`badge ${r.status === 'COMPLETED' ? 'badge-ok' : 'badge-warn'}`}>{r.status}</span>
                </div>
                <div style={{ fontSize: 11, color: '#475569', marginTop: 2 }}>{r.intent} · {r.channel}</div>
                <div style={{ fontSize: 11, color: '#64748b', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.user_request}</div>
              </button>
            ))
          )}
        </div>

        <div style={{ border: '1px solid #e2e8f0', borderRadius: 8, padding: 12 }}>
          {!selected ? (
            <div style={{ fontSize: 12, color: '#64748b' }}>Select a run to inspect its execution replay.</div>
          ) : (
            <div style={{ display: 'grid', gap: 10 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                <div>
                  <strong>#{selected.short_code}</strong> · {selected.intent} · <span className="badge">{selected.status}</span>
                </div>
                <div style={{ display: 'flex', gap: 6 }}>
                  {selected.status === 'WAITING_APPROVAL' && (
                    <button type="button" className="btn btn-primary" disabled={loading} onClick={() => void handleResume(selected.run_id, true)}>
                      Approve &amp; Resume
                    </button>
                  )}
                  {(selected.status === 'FAILED' || selected.status === 'COMPENSATED') && (
                    <button type="button" className="btn btn-primary" disabled={loading} onClick={() => void handleResume(selected.run_id, false)}>
                      Resume from Checkpoint
                    </button>
                  )}
                </div>
              </div>
              <div style={{ display: 'grid', gap: 8 }}>
                {selected.timeline.map((step) => (
                  <div key={step.step_key} style={{ padding: 10, borderRadius: 8, background: '#f8fafc', border: '1px solid #e2e8f0' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }}>
                      <strong>{step.order}. {step.title}</strong>
                      <span>
                        <span className={`badge ${step.status === 'COMPLETED' ? 'badge-ok' : 'badge-warn'}`}>{step.status}</span>{' '}
                        {step.verification_status !== 'not_required' && (
                          <span className="badge">verify: {step.verification_status}</span>
                        )}{' '}
                        <span style={{ color: '#64748b' }}>{step.latency_ms}ms</span>
                      </span>
                    </div>
                    <div style={{ fontSize: 11, color: '#475569', marginTop: 4 }}>
                      Agent: <code>{step.agent}</code> {step.tool && <>· Tool: <code>{step.tool}</code></>} {step.parallel_group && <>· Parallel: <code>{step.parallel_group}</code></>}
                    </div>
                    {step.error && <div style={{ fontSize: 11, color: '#dc2626', marginTop: 4 }}>Error: {step.error}</div>}
                    <div style={{ fontSize: 11, color: '#64748b', marginTop: 4, fontFamily: 'monospace' }}>
                      Out: {step.output_summary}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
