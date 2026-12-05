import { FormEvent, useState } from 'react';
import { apiRequest } from './api';
import Modal from './Modal';

export interface StudioAgentItem {
  id: string;
  name: string;
  slug: string;
  public_slug: string;
  industry: string;
  system_prompt?: string;
  model_config_id?: string | null;
  is_public?: boolean;
  status?: string;
  persona_tone?: string;
  persona_goal?: string;
  guardrails?: string;
  fast_model_id?: string | null;
  deep_model_id?: string | null;
  short_query_max_words?: number;
  bg_enabled?: boolean;
  schedule_frequency?: string;
  active_start_time?: string;
  active_end_time?: string;
  bg_task_prompt?: string;
  is_running?: boolean;
  started_at?: string | null;
  last_run_at?: string | null;
  total_runs?: number;
  total_errors?: number;
  max_actions_per_run?: number;
  daily_cost_cap_inr?: number;
  heartbeat_interval_minutes?: number;
  runner_type?: string;
  external_webhook_url?: string;
}

interface ModelOption {
  id: string;
  scope: string;
  display_name: string;
  provider: string;
  model_id: string;
}

interface RunLogItem {
  id: string;
  trigger_type: string;
  status: string;
  duration_ms: number;
  actions_taken: string[];
  summary: string;
  error_detail: string;
  created_at: string;
}

function formatUptime(startedAt?: string | null): string {
  if (!startedAt) return 'Not started';
  const diffMs = Date.now() - new Date(startedAt).getTime();
  if (diffMs < 0) return 'Just now';
  const mins = Math.floor(diffMs / 60000);
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ${mins % 60}m`;
  return `${Math.floor(hrs / 24)}d ${hrs % 24}h`;
}

export default function AgentsPage({
  token,
  agents,
  models,
  onSelectFlowBuilder,
  onRefresh,
  onNotice,
}: {
  token: string;
  agents: StudioAgentItem[];
  models: ModelOption[];
  onSelectFlowBuilder: (agentId: string) => void;
  onRefresh: () => Promise<void>;
  onNotice: (msg: string) => void;
}) {
  const [modalOpen, setModalOpen] = useState(false);
  const [modalTab, setModalTab] = useState<'persona' | 'models' | 'schedule'>('persona');
  const [editingAgent, setEditingAgent] = useState<StudioAgentItem | null>(null);
  const [saving, setSaving] = useState(false);

  // Form fields
  const [name, setName] = useState('');
  const [slug, setSlug] = useState('');
  const [industry, setIndustry] = useState('general');
  const [isPublic, setIsPublic] = useState(false);
  const [personaTone, setPersonaTone] = useState('problem_solver');
  const [personaGoal, setPersonaGoal] = useState('');
  const [guardrails, setGuardrails] = useState('');
  const [systemPrompt, setSystemPrompt] = useState('');

  const [fastModelId, setFastModelId] = useState('');
  const [deepModelId, setDeepModelId] = useState('');
  const [shortThreshold, setShortThreshold] = useState(15);

  const [bgEnabled, setBgEnabled] = useState(false);
  const [frequency, setFrequency] = useState('daily');
  const [startTime, setStartTime] = useState('15:00');
  const [endTime, setEndTime] = useState('17:00');
  const [bgTaskPrompt, setBgTaskPrompt] = useState('');
  const [dailyBudgetInr, setDailyBudgetInr] = useState(100);
  const [maxActions, setMaxActions] = useState(5);
  const [heartbeatMins, setHeartbeatMins] = useState(0);
  const [runnerType, setRunnerType] = useState('internal');
  const [externalWebhookUrl, setExternalWebhookUrl] = useState('');

  // Persona Analyzer state
  const [personaAnalysis, setPersonaAnalysis] = useState<{
    score: number;
    industry: string;
    pros: string[];
    cons: string[];
    industry_tips: string[];
    suggested_goal: string;
    suggested_guardrails: string;
    suggested_system_prompt: string;
  } | null>(null);
  const [analyzingPersona, setAnalyzingPersona] = useState(false);

  // Logs & Activity Modal
  const [logsAgent, setLogsAgent] = useState<StudioAgentItem | null>(null);
  const [runLogs, setRunLogs] = useState<RunLogItem[]>([]);
  const [loadingLogs, setLoadingLogs] = useState(false);

  function openCreate() {
    setEditingAgent(null);
    setModalTab('persona');
    setName('');
    setSlug('');
    setIndustry('general');
    setIsPublic(false);
    setPersonaTone('problem_solver');
    setPersonaGoal('Resolve user requests end-to-end using RAG + connected tools with zero fluff.');
    setGuardrails('Never fabricate pricing or policies. Escalate to human if unsure.');
    setSystemPrompt('You are an intelligent, proactive AI problem-solver.');
    setFastModelId('');
    setDeepModelId('');
    setShortThreshold(15);
    setBgEnabled(false);
    setFrequency('daily');
    setStartTime('15:00');
    setEndTime('17:00');
    setBgTaskPrompt('Scan today’s hot leads, send follow-up reminders, and flag pending approvals.');
    setDailyBudgetInr(100);
    setMaxActions(5);
    setHeartbeatMins(0);
    setRunnerType('internal');
    setExternalWebhookUrl('');
    setPersonaAnalysis(null);
    setModalOpen(true);
  }

  function openEdit(a: StudioAgentItem) {
    setEditingAgent(a);
    setModalTab('persona');
    setName(a.name);
    setSlug(a.slug);
    setIndustry(a.industry || 'general');
    setIsPublic(Boolean(a.is_public));
    setPersonaTone(a.persona_tone || 'problem_solver');
    setPersonaGoal(a.persona_goal || '');
    setGuardrails(a.guardrails || '');
    setSystemPrompt(a.system_prompt || '');
    setFastModelId(a.fast_model_id || '');
    setDeepModelId(a.deep_model_id || '');
    setShortThreshold(a.short_query_max_words || 15);
    setBgEnabled(Boolean(a.bg_enabled));
    setFrequency(a.schedule_frequency || 'daily');
    setStartTime(a.active_start_time || '15:00');
    setEndTime(a.active_end_time || '17:00');
    setBgTaskPrompt(a.bg_task_prompt || '');
    setDailyBudgetInr(a.daily_cost_cap_inr ?? 100);
    setMaxActions(a.max_actions_per_run ?? 5);
    setHeartbeatMins(a.heartbeat_interval_minutes ?? 0);
    setRunnerType(a.runner_type || 'internal');
    setExternalWebhookUrl(a.external_webhook_url || '');
    setPersonaAnalysis(null);
    setModalOpen(true);
  }

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setSaving(true);
    try {
      const payload = {
        name: name.trim(),
        industry,
        is_public: isPublic,
        system_prompt: systemPrompt.trim() || 'You are a smart AI problem-solver.',
        persona_tone: personaTone,
        persona_goal: personaGoal.trim(),
        guardrails: guardrails.trim(),
        fast_model_id: fastModelId || null,
        deep_model_id: deepModelId || null,
        short_query_max_words: shortThreshold,
        bg_enabled: bgEnabled,
        schedule_frequency: frequency,
        active_start_time: startTime,
        active_end_time: endTime,
        bg_task_prompt: bgTaskPrompt.trim(),
        daily_cost_cap_inr: dailyBudgetInr,
        max_actions_per_run: maxActions,
        heartbeat_interval_minutes: heartbeatMins,
        runner_type: runnerType,
        external_webhook_url: externalWebhookUrl.trim(),
      };
      if (editingAgent) {
        await apiRequest(`/api/v1/agents/${editingAgent.id}`, { method: 'PUT', body: JSON.stringify(payload) }, token);
        onNotice(`Updated agent "${name.trim()}"`);
      } else {
        await apiRequest(
          '/api/v1/agents',
          { method: 'POST', body: JSON.stringify({ ...payload, slug: slug.trim() }) },
          token
        );
        onNotice(`Created agent "${name.trim()}"`);
      }
      setModalOpen(false);
      await onRefresh();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to save agent');
    } finally {
      setSaving(false);
    }
  }

  async function runNow(a: StudioAgentItem) {
    try {
      const res = await apiRequest<{ summary: string }>(`/api/v1/agents/${a.id}/run-now`, { method: 'POST' }, token);
      onNotice(res.summary);
      await onRefresh();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Run failed');
    }
  }

  async function openLogs(a: StudioAgentItem) {
    setLogsAgent(a);
    setLoadingLogs(true);
    try {
      const logs = await apiRequest<RunLogItem[]>(`/api/v1/agents/${a.id}/logs`, {}, token);
      setRunLogs(logs);
    } finally {
      setLoadingLogs(false);
    }
  }

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="page-header">
        <div>
          <h2 className="page-title">AI Agents &amp; Autonomous Workers ({agents.length})</h2>
          <p className="page-subtitle">
            One public customer agent handles visitor chats; internal task agents run on custom schedules with dual-model cost routing.
          </p>
        </div>
        <button type="button" className="btn btn-primary" onClick={openCreate}>
          + Create Smart Agent
        </button>
      </div>

      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Agent &amp; Persona</th>
              <th>Mode</th>
              <th>Cost-Saving Models</th>
              <th>Background Schedule &amp; Uptime</th>
              <th>Runs / Errors</th>
              <th style={{ textAlign: 'right' }}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {agents.length === 0 ? (
              <tr>
                <td colSpan={6} style={{ textAlign: 'center', color: '#64748b', padding: 28 }}>
                  No agents yet. Click <strong>+ Create Smart Agent</strong>.
                </td>
              </tr>
            ) : (
              agents.map((a) => {
                const fastM = models.find((m) => m.id === a.fast_model_id);
                const deepM = models.find((m) => m.id === a.deep_model_id);
                return (
                  <tr key={a.id}>
                    <td>
                      <strong>{a.name}</strong>
                      <div style={{ fontSize: 11, color: '#64748b' }}>
                        {a.industry} • Tone: {a.persona_tone || 'problem_solver'}
                      </div>
                      {a.is_public && (
                        <div style={{ fontSize: 11 }}>
                          <a href={`http://localhost:5174/?agent=${a.public_slug}`} target="_blank" rel="noreferrer">
                            /chat/{a.public_slug}
                          </a>
                        </div>
                      )}
                    </td>
                    <td>
                      <span className={`badge ${a.is_public ? 'badge-ok' : ''}`}>
                        {a.is_public ? 'Public Customer' : 'Autonomous Task'}
                      </span>
                    </td>
                    <td style={{ fontSize: 11.5 }}>
                      <div>Fast: <strong>{fastM ? fastM.display_name : 'Default'}</strong></div>
                      <div>Deep: <strong>{deepM ? deepM.display_name : 'Default'}</strong></div>
                    </td>
                    <td style={{ fontSize: 11.5 }}>
                      {a.bg_enabled ? (
                        <>
                          <span className="badge badge-ok">{a.is_running ? 'Running' : 'Scheduled'}</span>
                          <div style={{ marginTop: 3 }}>
                            {a.schedule_frequency} • {a.active_start_time}–{a.active_end_time}
                          </div>
                          <div style={{ color: '#64748b' }}>Uptime: {formatUptime(a.started_at)}</div>
                        </>
                      ) : (
                        <span style={{ color: '#94a3b8' }}>Manual / On-Demand</span>
                      )}
                    </td>
                    <td style={{ fontSize: 12 }}>
                      <div>Runs: <strong>{a.total_runs || 0}</strong></div>
                      <div style={{ color: (a.total_errors || 0) > 0 ? '#dc2626' : '#64748b' }}>
                        Errors: <strong>{a.total_errors || 0}</strong>
                      </div>
                    </td>
                    <td style={{ textAlign: 'right' }}>
                      <div style={{ display: 'inline-flex', gap: 6, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                        <button type="button" className="btn btn-primary" style={{ padding: '4px 9px', fontSize: 12 }} onClick={() => void runNow(a)}>
                          Run Now
                        </button>
                        <button type="button" style={{ padding: '4px 9px', fontSize: 12 }} onClick={() => void openLogs(a)}>
                          Logs &amp; Errors
                        </button>
                        <button type="button" style={{ padding: '4px 9px', fontSize: 12 }} onClick={() => openEdit(a)}>
                          Edit
                        </button>
                        <button type="button" style={{ padding: '4px 9px', fontSize: 12 }} onClick={() => onSelectFlowBuilder(a.id)}>
                          Flow
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Rich Create / Edit Agent Studio Modal */}
      <Modal
        title={editingAgent ? `Configure Agent — ${editingAgent.name}` : 'Create Smart AI Agent'}
        open={modalOpen}
        onClose={() => setModalOpen(false)}
      >
        <form onSubmit={handleSave} style={{ display: 'grid', gap: 12, maxHeight: '78vh', overflowY: 'auto', paddingRight: 4 }}>
          <div style={{ display: 'flex', gap: 6 }}>
            <button type="button" className={`btn ${modalTab === 'persona' ? 'btn-primary' : ''}`} style={{ flex: 1 }} onClick={() => setModalTab('persona')}>
              1. Persona &amp; Brain
            </button>
            <button type="button" className={`btn ${modalTab === 'models' ? 'btn-primary' : ''}`} style={{ flex: 1 }} onClick={() => setModalTab('models')}>
              2. Cost-Saving Models
            </button>
            <button type="button" className={`btn ${modalTab === 'schedule' ? 'btn-primary' : ''}`} style={{ flex: 1 }} onClick={() => setModalTab('schedule')}>
              3. BG Schedule
            </button>
          </div>

          {modalTab === 'persona' && (
            <div style={{ display: 'grid', gap: 10 }}>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                <div>
                  <label style={{ fontSize: 12, fontWeight: 600 }}>Agent Name</label>
                  <input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Lead Qualifier Pro" required style={{ width: '100%' }} />
                </div>
                <div>
                  <label style={{ fontSize: 12, fontWeight: 600 }}>Slug</label>
                  <input value={slug} onChange={(e) => setSlug(e.target.value)} placeholder="lead-qualifier" disabled={Boolean(editingAgent)} required style={{ width: '100%' }} />
                </div>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                <div>
                  <label style={{ fontSize: 12, fontWeight: 600 }}>Agent Mode</label>
                  <select value={isPublic ? 'public' : 'internal'} onChange={(e) => setIsPublic(e.target.value === 'public')} style={{ width: '100%' }}>
                    <option value="internal">Internal Autonomous Task Agent</option>
                    <option value="public">Public Customer-Facing Agent</option>
                  </select>
                </div>
                <div>
                  <label style={{ fontSize: 12, fontWeight: 600 }}>Problem-Solving Tone</label>
                  <select value={personaTone} onChange={(e) => setPersonaTone(e.target.value)} style={{ width: '100%' }}>
                    <option value="problem_solver">Smart Problem Solver</option>
                    <option value="friendly_concierge">Friendly Concierge</option>
                    <option value="assertive_closer">Sales Closer</option>
                    <option value="empathetic_support">Empathetic Support</option>
                    <option value="analytical_ops">Analytical Operations</option>
                  </select>
                </div>
              </div>
              <div>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Primary Goal &amp; KPIs</label>
                <input value={personaGoal} onChange={(e) => setPersonaGoal(e.target.value)} placeholder="What success looks like for this agent..." style={{ width: '100%' }} />
              </div>
              <div>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Strict Guardrails (What NOT to do)</label>
                <input value={guardrails} onChange={(e) => setGuardrails(e.target.value)} placeholder="e.g. Never invent prices or leak internal data" style={{ width: '100%' }} />
              </div>
              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                  <label style={{ fontSize: 12, fontWeight: 600 }}>Full System Prompt &amp; Instructions</label>
                  <button
                    type="button"
                    style={{ fontSize: 11, padding: '3px 9px' }}
                    disabled={analyzingPersona}
                    onClick={async () => {
                      setAnalyzingPersona(true);
                      try {
                        const res = await apiRequest<NonNullable<typeof personaAnalysis>>(
                          '/api/v1/coach/analyze-persona',
                          {
                            method: 'POST',
                            body: JSON.stringify({
                              name,
                              industry,
                              persona_tone: personaTone,
                              persona_goal: personaGoal,
                              guardrails,
                              system_prompt: systemPrompt,
                            }),
                          },
                          token
                        );
                        setPersonaAnalysis(res);
                      } finally {
                        setAnalyzingPersona(false);
                      }
                    }}
                  >
                    {analyzingPersona ? 'Analyzing...' : 'Analyze Persona (Pros & Cons)'}
                  </button>
                </div>
                <textarea rows={4} value={systemPrompt} onChange={(e) => setSystemPrompt(e.target.value)} required style={{ width: '100%' }} />
              </div>

              {personaAnalysis && (
                <div style={{ background: '#f8fafc', border: '1px solid #cbd5e1', borderRadius: 8, padding: 10, display: 'grid', gap: 6, fontSize: 12 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <strong>Persona Readiness Score: {personaAnalysis.score}/100 ({personaAnalysis.industry})</strong>
                    <button
                      type="button"
                      className="btn-primary"
                      style={{ fontSize: 11, padding: '3px 8px' }}
                      onClick={() => {
                        setPersonaGoal(personaAnalysis.suggested_goal);
                        setGuardrails(personaAnalysis.suggested_guardrails);
                        setSystemPrompt(personaAnalysis.suggested_system_prompt);
                      }}
                    >
                      1-Click Apply Improved Persona
                    </button>
                  </div>
                  {personaAnalysis.pros.length > 0 && (
                    <div style={{ color: '#166534' }}>
                      <strong>Pros:</strong> {personaAnalysis.pros.join(' • ')}
                    </div>
                  )}
                  {personaAnalysis.cons.length > 0 && (
                    <div style={{ color: '#b45309' }}>
                      <strong>Cons / Missing:</strong> {personaAnalysis.cons.join(' • ')}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {modalTab === 'models' && (
            <div style={{ display: 'grid', gap: 10 }}>
              <div style={{ fontSize: 12, color: '#475569', background: '#f8fafc', padding: 10, borderRadius: 8 }}>
                Save up to 70% on LLM costs: short greetings/FAQs automatically route to your <strong>Fast / Cheap Model</strong>, while complex multi-step questions &amp; tool calls route to your <strong>Deep / Reasoning Model</strong>.
              </div>
              <div>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Fast / Low-Cost Model (Short Questions)</label>
                <select value={fastModelId} onChange={(e) => setFastModelId(e.target.value)} style={{ width: '100%' }}>
                  <option value="">Default Env / Mock Model</option>
                  {models.map((m) => (
                    <option key={m.id} value={m.id}>[{m.scope}] {m.display_name} ({m.model_id})</option>
                  ))}
                </select>
              </div>
              <div>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Deep / Reasoning Model (Long Answers &amp; Tools)</label>
                <select value={deepModelId} onChange={(e) => setDeepModelId(e.target.value)} style={{ width: '100%' }}>
                  <option value="">Default Env / Mock Model</option>
                  {models.map((m) => (
                    <option key={m.id} value={m.id}>[{m.scope}] {m.display_name} ({m.model_id})</option>
                  ))}
                </select>
              </div>
              <div>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Short-Query Threshold (Max Words for Fast Model)</label>
                <input type="number" min={3} max={100} value={shortThreshold} onChange={(e) => setShortThreshold(Number(e.target.value))} style={{ width: '100%' }} />
              </div>
            </div>
          )}

          {modalTab === 'schedule' && (
            <div style={{ display: 'grid', gap: 10 }}>
              <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13, fontWeight: 600 }}>
                <input type="checkbox" checked={bgEnabled} onChange={(e) => setBgEnabled(e.target.checked)} />
                Auto-Run in Background (Autonomous Worker)
              </label>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 8 }}>
                <div>
                  <label style={{ fontSize: 12, fontWeight: 600 }}>Frequency</label>
                  <select value={frequency} onChange={(e) => setFrequency(e.target.value)} style={{ width: '100%' }}>
                    <option value="hourly">Hourly</option>
                    <option value="daily">Daily</option>
                    <option value="weekly">Weekly</option>
                    <option value="manual">Manual Only</option>
                  </select>
                </div>
                <div>
                  <label style={{ fontSize: 12, fontWeight: 600 }}>Auto-Start Time</label>
                  <input type="time" value={startTime} onChange={(e) => setStartTime(e.target.value)} style={{ width: '100%' }} />
                </div>
                <div>
                  <label style={{ fontSize: 12, fontWeight: 600 }}>Auto-Stop Time</label>
                  <input type="time" value={endTime} onChange={(e) => setEndTime(e.target.value)} style={{ width: '100%' }} />
                </div>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                <div>
                  <label style={{ fontSize: 12, fontWeight: 600 }}>Daily Cost Budget Cap (₹ INR)</label>
                  <input type="number" min={0} step="10" value={dailyBudgetInr} onChange={(e) => setDailyBudgetInr(Number(e.target.value))} style={{ width: '100%' }} />
                </div>
                <div>
                  <label style={{ fontSize: 12, fontWeight: 600 }}>Max Tool Actions Per Run</label>
                  <input type="number" min={1} max={50} value={maxActions} onChange={(e) => setMaxActions(Number(e.target.value))} style={{ width: '100%' }} />
                </div>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                <div>
                  <label style={{ fontSize: 12, fontWeight: 600 }}>Optional Timer Heartbeat</label>
                  <select value={heartbeatMins} onChange={(e) => setHeartbeatMins(Number(e.target.value))} style={{ width: '100%' }}>
                    <option value={0}>Off (Wake on Assigned Work / Follow-Up only)</option>
                    <option value={5}>Every 5 Minutes</option>
                    <option value={15}>Every 15 Minutes</option>
                    <option value={30}>Every 30 Minutes</option>
                    <option value={60}>Every 60 Minutes</option>
                  </select>
                </div>
                <div>
                  <label style={{ fontSize: 12, fontWeight: 600 }}>Agent Execution Runner</label>
                  <select value={runnerType} onChange={(e) => setRunnerType(e.target.value)} style={{ width: '100%' }}>
                    <option value="internal">Internal AgentOS Runtime</option>
                    <option value="external_webhook">External Runner (OpenClaw / Webhook)</option>
                  </select>
                </div>
              </div>
              {runnerType === 'external_webhook' && (
                <div>
                  <label style={{ fontSize: 12, fontWeight: 600 }}>External Agent Webhook URL (e.g. OpenClaw /hooks/agent)</label>
                  <input
                    value={externalWebhookUrl}
                    onChange={(e) => setExternalWebhookUrl(e.target.value)}
                    placeholder="https://openclaw.yourdomain.com/hooks/agent"
                    style={{ width: '100%' }}
                  />
                </div>
              )}
              <div>
                <label style={{ fontSize: 12, fontWeight: 600 }}>Autonomous Background Task Directive</label>
                <textarea
                  rows={4}
                  value={bgTaskPrompt}
                  onChange={(e) => setBgTaskPrompt(e.target.value)}
                  placeholder="e.g. Between 3 PM and 5 PM daily, inspect hot leads, send follow-ups, and report errors."
                  style={{ width: '100%' }}
                />
              </div>
            </div>
          )}

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, paddingTop: 6 }}>
            <button type="button" onClick={() => setModalOpen(false)}>Cancel</button>
            <button type="submit" className="btn-primary" disabled={saving}>
              {saving ? 'Saving...' : editingAgent ? 'Save Agent Config' : 'Create Smart Agent'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Live Activity, Uptime & Error Logs Modal */}
      <Modal
        title={logsAgent ? `Activity & Error Logs — ${logsAgent.name}` : 'Agent Logs'}
        open={Boolean(logsAgent)}
        onClose={() => setLogsAgent(null)}
      >
        {logsAgent && (
          <div style={{ display: 'grid', gap: 12, maxHeight: '75vh', overflowY: 'auto' }}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8, background: '#f8fafc', padding: 10, borderRadius: 8, fontSize: 12 }}>
              <div><strong>Uptime:</strong> {formatUptime(logsAgent.started_at)}</div>
              <div><strong>Total Runs:</strong> {logsAgent.total_runs || 0}</div>
              <div style={{ color: (logsAgent.total_errors || 0) > 0 ? '#dc2626' : '#047857' }}>
                <strong>Errors:</strong> {logsAgent.total_errors || 0}
              </div>
            </div>
            {loadingLogs ? (
              <div style={{ fontSize: 13, color: '#64748b' }}>Loading execution logs...</div>
            ) : runLogs.length === 0 ? (
              <div style={{ fontSize: 13, color: '#64748b', padding: 16, textAlign: 'center', background: '#f8fafc', borderRadius: 8 }}>
                No background runs yet. Click <strong>Run Now</strong> to execute this agent and inspect what it did.
              </div>
            ) : (
              runLogs.map((l) => (
                <div key={l.id} style={{ border: '1px solid #e2e8f0', borderRadius: 8, padding: 10, background: '#fff' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 4 }}>
                    <span className={`badge ${l.status === 'error' ? 'badge-warn' : 'badge-ok'}`}>
                      {l.status.toUpperCase()} ({l.trigger_type}) • {l.duration_ms}ms
                    </span>
                    <span style={{ color: '#64748b' }}>{new Date(l.created_at).toLocaleString()}</span>
                  </div>
                  <div style={{ fontSize: 12.5, fontWeight: 600, marginBottom: 4 }}>{l.summary}</div>
                  {l.actions_taken?.length > 0 && (
                    <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: '#475569' }}>
                      {l.actions_taken.map((act, i) => <li key={i}>{act}</li>)}
                    </ul>
                  )}
                  {l.error_detail && (
                    <div style={{ marginTop: 6, fontSize: 12, color: '#dc2626', background: '#fef2f2', padding: 6, borderRadius: 6 }}>
                      Error: {l.error_detail}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        )}
      </Modal>
    </div>
  );
}
