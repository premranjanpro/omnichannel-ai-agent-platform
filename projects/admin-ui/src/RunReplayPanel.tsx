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

interface FlowRunSummary {
  flow_run_id: string;
  flow_id: string;
  flow_name: string;
  status: string;
  current_node_id: string | null;
  steps_count: number;
  last_error: string;
  created_at: string;
  updated_at: string;
}

interface FlowTraceStep {
  node_id: string;
  type: string;
  status: string;
  tool_name?: string;
  attempts?: number;
  matched?: boolean;
  branch_taken?: string;
  expression?: string;
  actual_preview?: string;
  output_preview?: string;
  outcome?: string;
  reply?: string;
  error?: string;
  duration_ms?: number;
}

interface FlowRunDetail {
  flow_run_id: string;
  flow_id: string;
  flow_name: string;
  status: string;
  current_node_id: string | null;
  nodes: { id: string; type?: string; data?: Record<string, unknown> }[];
  edges: { id?: string; source: string; target: string; label?: string }[];
  state: Record<string, unknown>;
  steps_trace: FlowTraceStep[];
  created_at: string;
  updated_at: string;
}

export default function RunReplayPanel({ token }: { token: string }) {
  const [replayMode, setReplayMode] = useState<'workflows' | 'orchestrator'>('workflows');

  // Orchestrator Run state
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [selected, setSelected] = useState<ReplayDetail | null>(null);

  // Workflow FlowRun Visual Step Replay state
  const [flowRuns, setFlowRuns] = useState<FlowRunSummary[]>([]);
  const [selectedFlowRun, setSelectedFlowRun] = useState<FlowRunDetail | null>(null);
  const [activeStepIdx, setActiveStepIdx] = useState<number>(0);

  const [loading, setLoading] = useState(false);

  async function loadRuns() {
    try {
      const [orchList, wfList] = await Promise.all([
        apiRequest<RunSummary[]>('/api/v1/orchestration/runs', {}, token).catch(() => []),
        apiRequest<FlowRunSummary[]>('/api/v1/workflows/runs', {}, token).catch(() => []),
      ]);
      setRuns(orchList);
      setFlowRuns(wfList);
      if (orchList.length > 0 && !selected) {
        await openReplay(orchList[0].run_id);
      }
      if (wfList.length > 0 && !selectedFlowRun) {
        await openFlowRun(wfList[0].flow_run_id);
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

  async function openFlowRun(flowRunId: string) {
    setLoading(true);
    try {
      const detail = await apiRequest<FlowRunDetail>(`/api/v1/workflows/runs/${flowRunId}`, {}, token);
      setSelectedFlowRun(detail);
      setActiveStepIdx(Math.max(0, (detail.steps_trace || []).length - 1));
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
        token,
      );
      setSelected(detail);
      await loadRuns();
    } finally {
      setLoading(false);
    }
  }

  async function handleResumeFlowRun(flowRunId: string) {
    setLoading(true);
    try {
      await apiRequest(`/api/v1/workflows/runs/${flowRunId}/resume`, { method: 'POST', body: JSON.stringify({ initial_state: {} }) }, token);
      await openFlowRun(flowRunId);
      await loadRuns();
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadRuns();
  }, [token]);

  const activeTraceStep = selectedFlowRun?.steps_trace?.[activeStepIdx] || null;
  const executedNodeMap = new Map<string, FlowTraceStep>();
  for (const s of selectedFlowRun?.steps_trace || []) {
    executedNodeMap.set(s.node_id, s);
  }

  return (
    <div className="card" style={{ display: 'grid', gap: 14 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
        <div>
          <h3 style={{ margin: 0 }}>Visual Step Replay &amp; Execution Debugger</h3>
          <div style={{ fontSize: 12, color: '#64748b' }}>
            Inspect every workflow branch decision, tool I/O, latency, error, and checkpoint across FlowRuns &amp; Orchestrator DAGs.
          </div>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <div style={{ display: 'inline-flex', background: '#f1f5f9', padding: 3, borderRadius: 8, border: '1px solid #e2e8f0' }}>
            <button
              type="button"
              onClick={() => setReplayMode('workflows')}
              style={{
                padding: '5px 12px',
                border: 'none',
                borderRadius: 6,
                background: replayMode === 'workflows' ? '#ffffff' : 'transparent',
                fontWeight: replayMode === 'workflows' ? 700 : 500,
              }}
            >
              Workflow FlowRuns ({flowRuns.length})
            </button>
            <button
              type="button"
              onClick={() => setReplayMode('orchestrator')}
              style={{
                padding: '5px 12px',
                border: 'none',
                borderRadius: 6,
                background: replayMode === 'orchestrator' ? '#ffffff' : 'transparent',
                fontWeight: replayMode === 'orchestrator' ? 700 : 500,
              }}
            >
              Orchestrator Runs ({runs.length})
            </button>
          </div>
          <button type="button" className="btn" onClick={() => void loadRuns()}>Refresh</button>
        </div>
      </div>

      {replayMode === 'workflows' ? (
        <div style={{ display: 'grid', gridTemplateColumns: '290px 1fr', gap: 14 }}>
          <div style={{ border: '1px solid #e2e8f0', borderRadius: 8, maxHeight: 440, overflowY: 'auto' }}>
            {flowRuns.length === 0 ? (
              <div style={{ padding: 16, fontSize: 12, color: '#64748b' }}>No workflow runs executed yet.</div>
            ) : (
              flowRuns.map((fr) => (
                <button
                  key={fr.flow_run_id}
                  type="button"
                  onClick={() => void openFlowRun(fr.flow_run_id)}
                  style={{
                    width: '100%',
                    textAlign: 'left',
                    padding: '10px 12px',
                    border: 'none',
                    borderBottom: '1px solid #f1f5f9',
                    background: selectedFlowRun?.flow_run_id === fr.flow_run_id ? '#eef2ff' : '#fff',
                    cursor: 'pointer',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, fontWeight: 700 }}>
                    <span>{fr.flow_name}</span>
                    <span className={`badge ${fr.status === 'completed' ? 'badge-ok' : 'badge-warn'}`}>{fr.status}</span>
                  </div>
                  <div style={{ fontSize: 11, color: '#475569', marginTop: 2 }}>
                    {fr.steps_count} step(s) {fr.current_node_id ? `· @ ${fr.current_node_id}` : ''}
                  </div>
                  {fr.last_error && (
                    <div style={{ fontSize: 11, color: '#dc2626', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {fr.last_error}
                    </div>
                  )}
                </button>
              ))
            )}
          </div>

          <div style={{ border: '1px solid #e2e8f0', borderRadius: 8, padding: 14, display: 'grid', gap: 12 }}>
            {!selectedFlowRun ? (
              <div style={{ fontSize: 12, color: '#64748b' }}>Select a FlowRun to replay its node graph step by step.</div>
            ) : (
              <>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                  <div>
                    <strong>{selectedFlowRun.flow_name}</strong> ·{' '}
                    <span className={`badge ${selectedFlowRun.status === 'completed' ? 'badge-ok' : 'badge-warn'}`}>
                      {selectedFlowRun.status}
                    </span>{' '}
                    <span style={{ fontSize: 11, color: '#64748b' }}>Run {selectedFlowRun.flow_run_id.slice(0, 8)}</span>
                  </div>
                  {['failed', 'waiting_approval', 'waiting_input', 'limit_exceeded'].includes(selectedFlowRun.status) && (
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={loading}
                      onClick={() => void handleResumeFlowRun(selectedFlowRun.flow_run_id)}
                    >
                      Resume Workflow
                    </button>
                  )}
                </div>

                {/* Visual Path Map across Flow Nodes */}
                <div>
                  <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 6, color: '#334155' }}>
                    Visual Node Graph &amp; Execution Path ({selectedFlowRun.nodes.length} nodes)
                  </div>
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                    {selectedFlowRun.nodes.map((node, idx) => {
                      const tr = executedNodeMap.get(node.id);
                      const isWaiting = selectedFlowRun.current_node_id === node.id && selectedFlowRun.status.startsWith('waiting');
                      const bg = !tr
                        ? '#f8fafc'
                        : tr.status === 'error'
                          ? '#fef2f2'
                          : isWaiting || tr.status.startsWith('waiting')
                            ? '#fffbeb'
                            : '#ecfdf5';
                      const border = !tr
                        ? '#e2e8f0'
                        : tr.status === 'error'
                          ? '#fca5a5'
                          : isWaiting || tr.status.startsWith('waiting')
                            ? '#fcd34d'
                            : '#6ee7b7';
                      const stepIdx = (selectedFlowRun.steps_trace || []).findIndex((s) => s.node_id === node.id);
                      return (
                        <div key={node.id} style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                          <button
                            type="button"
                            onClick={() => { if (stepIdx >= 0) setActiveStepIdx(stepIdx); }}
                            style={{
                              textAlign: 'left',
                              padding: '7px 10px',
                              borderRadius: 8,
                              border: `1.5px solid ${activeTraceStep?.node_id === node.id ? '#4f46e5' : border}`,
                              background: bg,
                              cursor: stepIdx >= 0 ? 'pointer' : 'default',
                              opacity: tr ? 1 : 0.55,
                            }}
                          >
                            <div style={{ fontSize: 11, fontWeight: 700 }}>
                              {node.id} <span style={{ color: '#64748b' }}>({node.type || 'node'})</span>
                            </div>
                            <div style={{ fontSize: 10.5, color: '#475569' }}>
                              {tr ? (
                                <>
                                  {tr.branch_taken ? `branch → ${tr.branch_taken.toUpperCase()}` : tr.status}
                                  {typeof tr.duration_ms === 'number' ? ` · ${tr.duration_ms}ms` : ''}
                                </>
                              ) : (
                                'not traversed'
                              )}
                            </div>
                          </button>
                          {idx < selectedFlowRun.nodes.length - 1 && <span style={{ color: '#94a3b8' }}>→</span>}
                        </div>
                      );
                    })}
                  </div>
                </div>

                {/* Interactive Step-by-Step Timeline Scrubber */}
                {selectedFlowRun.steps_trace.length > 0 && (
                  <div style={{ display: 'grid', gap: 8 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <strong style={{ fontSize: 12 }}>
                        Step Scrubber ({activeStepIdx + 1} / {selectedFlowRun.steps_trace.length})
                      </strong>
                      <div style={{ display: 'flex', gap: 6 }}>
                        <button
                          type="button"
                          className="btn"
                          style={{ padding: '3px 9px', fontSize: 11 }}
                          disabled={activeStepIdx <= 0}
                          onClick={() => setActiveStepIdx((i) => Math.max(0, i - 1))}
                        >
                          ◀ Prev Step
                        </button>
                        <button
                          type="button"
                          className="btn"
                          style={{ padding: '3px 9px', fontSize: 11 }}
                          disabled={activeStepIdx >= selectedFlowRun.steps_trace.length - 1}
                          onClick={() => setActiveStepIdx((i) => Math.min(selectedFlowRun.steps_trace.length - 1, i + 1))}
                        >
                          Next Step ▶
                        </button>
                      </div>
                    </div>

                    {activeTraceStep && (
                      <div style={{ padding: 12, borderRadius: 8, background: '#f8fafc', border: '1px solid #cbd5e1', display: 'grid', gap: 4, fontSize: 12 }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <strong>Node: <code>{activeTraceStep.node_id}</code> ({activeTraceStep.type})</strong>
                          <span className={`badge ${activeTraceStep.status === 'ok' || activeTraceStep.status === 'success' ? 'badge-ok' : 'badge-warn'}`}>
                            {activeTraceStep.status}
                          </span>
                        </div>
                        {activeTraceStep.expression && (
                          <div>Condition: <code>{activeTraceStep.expression}</code> → actual=<code>{activeTraceStep.actual_preview || '""'}</code> → <strong>branch={activeTraceStep.branch_taken?.toUpperCase()}</strong></div>
                        )}
                        {activeTraceStep.tool_name && (
                          <div>Tool: <code>{activeTraceStep.tool_name}</code> (attempts: {activeTraceStep.attempts || 1})</div>
                        )}
                        {activeTraceStep.output_preview && (
                          <div style={{ fontFamily: 'monospace', fontSize: 11, color: '#334155' }}>Output: {activeTraceStep.output_preview}</div>
                        )}
                        {activeTraceStep.reply && (
                          <div style={{ fontSize: 12, color: '#0f172a' }}>Reply: {activeTraceStep.reply}</div>
                        )}
                        {activeTraceStep.error && (
                          <div style={{ color: '#dc2626', fontWeight: 600 }}>Error: {activeTraceStep.error}</div>
                        )}
                      </div>
                    )}

                    <details>
                      <summary style={{ cursor: 'pointer', fontSize: 12, fontWeight: 600, color: '#475569' }}>
                        Inspect Saved Workflow State (Sensitive Fields Redacted)
                      </summary>
                      <pre style={{ marginTop: 6, background: '#0f172a', color: '#e2e8f0', padding: 10, borderRadius: 8, fontSize: 11, overflowX: 'auto' }}>
                        {JSON.stringify(selectedFlowRun.state, null, 2)}
                      </pre>
                    </details>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      ) : (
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
      )}
    </div>
  );
}
