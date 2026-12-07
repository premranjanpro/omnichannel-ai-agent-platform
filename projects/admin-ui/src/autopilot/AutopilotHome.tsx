import { useEffect, useState } from 'react';
import {
  AutopilotHomeResponse,
  CapabilityMatrixItem,
  PlanPreviewResponse,
  answerSetupQuestion,
  applySetupPlan,
  createAutopilotBlueprint,
  getAutopilotHome,
  getCapabilityMatrix,
  getPlanPreview,
  goLiveAutopilotAgent,
  resumeSetupPlan,
  rollbackSetupPlan,
  runAutopilotSimulation,
  undoSetupAction,
  updateAutopilotSettings,
} from '../autopilotApi';
import CapabilityMatrix from './CapabilityMatrix';
import PlanPreview from './PlanPreview';
import SetupChat from './SetupChat';

interface Props {
  token: string;
  onNavigate: (tab: string) => void;
  onNotice: (msg: string) => void;
  onUiModeChanged?: (mode: 'simple' | 'advanced') => void;
}

export default function AutopilotHome({ token, onNavigate, onNotice, onUiModeChanged }: Props) {
  const [home, setHome] = useState<AutopilotHomeResponse | null>(null);
  const [matrix, setMatrix] = useState<CapabilityMatrixItem[]>([]);
  const [activePlan, setActivePlan] = useState<PlanPreviewResponse | null>(null);
  const [simResult, setSimResult] = useState<Record<string, { pass_rate: number; passed: boolean; honesty_failures: number }>>({});
  const [busy, setBusy] = useState(false);

  async function refresh() {
    const [h, m] = await Promise.all([getAutopilotHome(token), getCapabilityMatrix(token)]);
    setHome(h);
    setMatrix(m);
    if (h.latest_plan_id && (!activePlan || activePlan.plan_id !== h.latest_plan_id)) {
      const latest = await getPlanPreview(h.latest_plan_id, token).catch(() => null);
      if (latest) setActivePlan(latest);
    }
  }

  useEffect(() => {
    void refresh().catch(() => {});
  }, [token]);

  async function handleCreateBlueprint(payload: {
    text: string;
    api_name?: string;
    api_base_url?: string;
    swagger_url?: string;
    swagger_spec?: Record<string, unknown>;
    doc_texts?: Array<{ title: string; text: string }>;
    allow_private_network?: boolean;
  }) {
    setBusy(true);
    try {
      const res = await createAutopilotBlueprint(payload, token);
      const preview = await getPlanPreview(res.plan_id, token);
      setActivePlan(preview);
      setMatrix(res.capability_matrix);
      await refresh();
      onNotice(`Generated Blueprint v${res.version} and Setup Plan v${res.plan_version}.`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Blueprint generation failed');
    } finally {
      setBusy(false);
    }
  }

  async function handleApply(approveRisky: boolean) {
    if (!activePlan) return;
    setBusy(true);
    try {
      const res =
        activePlan.status === 'waiting_approval' || activePlan.status === 'failed'
          ? await resumeSetupPlan(activePlan.plan_id, { approve_risky: approveRisky }, token)
          : await applySetupPlan(activePlan.plan_id, { approve_risky: approveRisky }, token);
      const updated = await getPlanPreview(activePlan.plan_id, token);
      setActivePlan(updated);
      await refresh();
      onNotice(`Plan status: ${res.status}`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to apply plan');
    } finally {
      setBusy(false);
    }
  }

  async function handleRollback() {
    if (!activePlan) return;
    setBusy(true);
    try {
      const res = await rollbackSetupPlan(activePlan.plan_id, token);
      const updated = await getPlanPreview(activePlan.plan_id, token);
      setActivePlan(updated);
      await refresh();
      onNotice(`Rolled back ${res.undone.length} action(s).`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Rollback failed');
    } finally {
      setBusy(false);
    }
  }

  async function handleUndo(actionId: string) {
    setBusy(true);
    try {
      const res = await undoSetupAction(actionId, token);
      if (activePlan) {
        setActivePlan(await getPlanPreview(activePlan.plan_id, token));
      }
      await refresh();
      onNotice(`Undone action: ${res.key}`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Undo failed');
    } finally {
      setBusy(false);
    }
  }

  async function handleAnswer(questionId: string, answer: string) {
    setBusy(true);
    try {
      await answerSetupQuestion(questionId, answer, token);
      await refresh();
      onNotice('Answer saved.');
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to save answer');
    } finally {
      setBusy(false);
    }
  }

  async function handleSettingChange(patch: {
    automation_level?: 'manual' | 'copilot' | 'autopilot';
    ui_mode?: 'simple' | 'advanced';
  }) {
    setBusy(true);
    try {
      const next = await updateAutopilotSettings(patch, token);
      setHome((prev) => (prev ? { ...prev, settings: next } : prev));
      if (patch.ui_mode && onUiModeChanged) onUiModeChanged(patch.ui_mode);
      onNotice('Autopilot settings updated.');
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to update settings');
    } finally {
      setBusy(false);
    }
  }

  async function handleSimulate(agentId: string) {
    setBusy(true);
    try {
      const res = await runAutopilotSimulation(agentId, token);
      setSimResult((prev) => ({
        ...prev,
        [agentId]: { pass_rate: res.pass_rate, passed: res.passed, honesty_failures: res.honesty_failures },
      }));
      onNotice(`Simulation ${res.passed ? 'PASSED' : 'FAILED'} (${Math.round(res.pass_rate * 100)}% pass, ${res.honesty_failures} honesty issue(s))`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Simulation failed');
    } finally {
      setBusy(false);
    }
  }

  async function handleGoLive(agentId: string) {
    setBusy(true);
    try {
      const res = await goLiveAutopilotAgent(agentId, token);
      await refresh();
      onNotice(`Agent is LIVE at /chat/${res.public_slug}`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Publish blocked — run simulation first');
    } finally {
      setBusy(false);
    }
  }

  const publicChatOrigin =
    (typeof window !== 'undefined' && window.location.hostname === 'localhost'
      ? 'http://localhost:5174'
      : typeof window !== 'undefined'
        ? `${window.location.protocol}//${window.location.hostname}:5174`
        : 'http://localhost:5174');

  return (
    <div style={{ display: 'grid', gap: 14 }}>
      <div className="page-header" style={{ marginBottom: 0 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 20 }}>AI Business Automation Engine</h2>
          <div style={{ fontSize: 12, color: '#64748b' }}>
            Describe your business once — AI builds, connects, verifies, and runs your agents. Manual controls remain 1 click away.
          </div>
        </div>
        {home && (
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            <select
              value={home.settings.automation_level}
              disabled={busy}
              onChange={(e) =>
                void handleSettingChange({
                  automation_level: e.target.value as 'manual' | 'copilot' | 'autopilot',
                })
              }
            >
              <option value="copilot">Mode: Copilot (Approve Plan)</option>
              <option value="autopilot">Mode: Autopilot (Auto-Apply Safe)</option>
              <option value="manual">Mode: Manual Only</option>
            </select>
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() =>
                void handleSettingChange({
                  ui_mode: home.settings.ui_mode === 'simple' ? 'advanced' : 'simple',
                })
              }
            >
              UI: {home.settings.ui_mode === 'simple' ? 'Simple (Switch to Advanced)' : 'Advanced (Switch to Simple)'}
            </button>
          </div>
        )}
      </div>

      {/* Active LLM Provider Readiness Bar */}
      {home && (
        <div
          className="card"
          style={{
            padding: '10px 14px',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 10,
            flexWrap: 'wrap',
            background: home.active_model && home.active_model.provider !== 'mock' ? '#f0fdf4' : '#fffbeb',
            borderColor: home.active_model && home.active_model.provider !== 'mock' ? '#bbf7d0' : '#fde68a',
          }}
        >
          <div style={{ fontSize: 12.5 }}>
            {home.active_model && home.active_model.provider !== 'mock' ? (
              <span style={{ color: '#166534' }}>
                <strong>Live LLM Ready:</strong> {home.active_model.display_name} (<code>{home.active_model.provider}/{home.active_model.model_id}</code> · {home.active_model.scope})
              </span>
            ) : (
              <span style={{ color: '#92400e' }}>
                <strong>Offline Mock LLM Mode:</strong> Configure a real OpenAI / Groq / Gemini API key in AI Model Studio before onboarding live businesses.
              </span>
            )}
          </div>
          <button type="button" className="btn" style={{ fontSize: 11.5 }} onClick={() => onNavigate('models')}>
            Configure AI Models →
          </button>
        </div>
      )}

      <SetupChat
        busy={busy}
        questions={home?.needs_attention.questions || []}
        onSubmitBusiness={handleCreateBlueprint}
        onAnswerQuestion={handleAnswer}
      />

      {activePlan && (
        <PlanPreview
          plan={activePlan}
          busy={busy}
          onApplySafe={() => void handleApply(false)}
          onApproveAll={() => void handleApply(true)}
          onRollback={() => void handleRollback()}
          onUndoAction={(id) => void handleUndo(id)}
        />
      )}

      {/* Go-Live Verification & Public Chat Launchpad */}
      {home?.agents && home.agents.length > 0 && (
        <div className="card" style={{ padding: 14, display: 'grid', gap: 10 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <strong style={{ fontSize: 14 }}>Go-Live Checklist &amp; Customer Chat Links ({home.agents.length})</strong>
            <button type="button" className="btn" style={{ fontSize: 11 }} onClick={() => onNavigate('flows')}>
              Open Flow Builder →
            </button>
          </div>
          <div style={{ display: 'grid', gap: 8 }}>
            {home.agents.map((ag) => {
              const sim = simResult[ag.id];
              const chatUrl = `${publicChatOrigin}/chat/${ag.public_slug}`;
              return (
                <div
                  key={ag.id}
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    gap: 10,
                    flexWrap: 'wrap',
                    padding: '10px 12px',
                    borderRadius: 8,
                    border: '1px solid #e2e8f0',
                    background: '#f8fafc',
                  }}
                >
                  <div>
                    <div style={{ fontSize: 13, fontWeight: 700 }}>
                      {ag.name}{' '}
                      <span className={`badge ${ag.is_public ? 'badge-ok' : 'badge-warn'}`} style={{ marginLeft: 6 }}>
                        {ag.is_public ? 'LIVE PUBLIC' : 'DRAFT'}
                      </span>
                    </div>
                    <div style={{ fontSize: 11, color: '#64748b' }}>
                      Model: <code>{ag.llm_provider}/{ag.llm_model}</code> · Public URL: <code>{chatUrl}</code>
                    </div>
                    {sim && (
                      <div style={{ fontSize: 11, marginTop: 2, color: sim.passed ? '#047857' : '#b91c1c', fontWeight: 600 }}>
                        Simulation: {sim.passed ? 'PASSED' : 'BLOCKED'} ({Math.round(sim.pass_rate * 100)}% pass, {sim.honesty_failures} honesty failures)
                      </div>
                    )}
                  </div>
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    <button type="button" className="btn" style={{ fontSize: 11.5 }} disabled={busy} onClick={() => void handleSimulate(ag.id)}>
                      Run Simulation
                    </button>
                    {!ag.is_public ? (
                      <button type="button" className="btn btn-primary" style={{ fontSize: 11.5 }} disabled={busy} onClick={() => void handleGoLive(ag.id)}>
                        Publish &amp; Go Live
                      </button>
                    ) : (
                      <a href={chatUrl} target="_blank" rel="noreferrer" className="btn btn-primary" style={{ fontSize: 11.5, textDecoration: 'none' }}>
                        Open Customer Chat ↗
                      </a>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', gap: 12 }}>
        <div className="card" style={{ padding: 14, display: 'grid', gap: 10 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <strong style={{ fontSize: 14 }}>Capability Matrix (Honesty Contract)</strong>
            <button type="button" className="btn" style={{ fontSize: 11 }} onClick={() => onNavigate('apis')}>
              Edit APIs Manually →
            </button>
          </div>
          <CapabilityMatrix items={matrix} />
        </div>

        <div className="card" style={{ padding: 14, display: 'grid', gap: 10, alignContent: 'start' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <strong style={{ fontSize: 14 }}>What AI Did ({home?.ai_did.length || 0})</strong>
            <button type="button" className="btn" style={{ fontSize: 11 }} onClick={() => onNavigate('agents')}>
              Manage Agents Manually →
            </button>
          </div>
          {!home || home.ai_did.length === 0 ? (
            <div style={{ fontSize: 12.5, color: '#64748b' }}>No autopilot actions applied yet.</div>
          ) : (
            home.ai_did.map((item) => (
              <div
                key={item.id}
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: 8,
                  padding: '8px 10px',
                  background: '#f8fafc',
                  borderRadius: 6,
                }}
              >
                <div style={{ fontSize: 12.5 }}>{item.title}</div>
                {item.reversibility === 'reversible' && (
                  <button
                    type="button"
                    className="btn"
                    style={{ fontSize: 11, padding: '2px 8px' }}
                    disabled={busy}
                    onClick={() => void handleUndo(item.id)}
                  >
                    Undo
                  </button>
                )}
              </div>
            ))
          )}

          {home && home.needs_attention.incidents.length > 0 && (
            <div style={{ borderTop: '1px solid #e2e8f0', paddingTop: 10, display: 'grid', gap: 6 }}>
              <strong style={{ fontSize: 13, color: '#b91c1c' }}>
                Open Incidents ({home.needs_attention.incidents.length})
              </strong>
              {home.needs_attention.incidents.map((inc) => (
                <div key={inc.id} style={{ fontSize: 12, padding: 8, background: '#fef2f2', borderRadius: 6 }}>
                  {inc.title}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
