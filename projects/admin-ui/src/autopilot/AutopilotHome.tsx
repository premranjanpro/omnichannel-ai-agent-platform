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
  resumeSetupPlan,
  rollbackSetupPlan,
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
  const [busy, setBusy] = useState(false);

  async function refresh() {
    const [h, m] = await Promise.all([getAutopilotHome(token), getCapabilityMatrix(token)]);
    setHome(h);
    setMatrix(m);
  }

  useEffect(() => {
    void refresh().catch(() => {});
  }, [token]);

  async function handleCreateBlueprint(payload: {
    text: string;
    api_name?: string;
    swagger_spec?: Record<string, unknown>;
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
