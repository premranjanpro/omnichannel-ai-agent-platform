import { useCallback, useEffect, useState } from 'react';
import { apiRequest } from './api';

interface ReadinessCheck {
  key: string;
  label: string;
  status: string;
  ok: boolean;
  blocking: boolean;
  detail: string;
}

interface ReadinessReport {
  agent_id: string;
  agent_name: string;
  overall_status: string;
  can_activate: boolean;
  score_pct: number;
  blocking_issues: string[];
  warnings: string[];
  checks: ReadinessCheck[];
}

interface TestScenario {
  key: string;
  category: string;
  passed: boolean;
  detail: string;
}

interface TestLabResult {
  ran_at: string;
  version_id: string;
  version: number;
  total: number;
  passed: number;
  failed: number;
  passed_all: boolean;
  scenarios: TestScenario[];
}

interface AgentVersionRow {
  id: string;
  version: number;
  status: string;
  system_prompt: string;
  created_at: string;
  activated_at?: string | null;
}

interface TimelineEvent {
  kind: string;
  id: string;
  title: string;
  status: string;
  detail: string;
  timestamp: string;
}

export default function ReadinessAndOpsPanel({
  token,
  agentId,
  onNotice,
}: {
  token: string;
  agentId: string;
  onNotice: (msg: string) => void;
}) {
  const [subTab, setSubTab] = useState<'readiness' | 'testlab' | 'timeline'>('readiness');
  const [readiness, setReadiness] = useState<ReadinessReport | null>(null);
  const [testLab, setTestLab] = useState<TestLabResult | null>(null);
  const [versions, setVersions] = useState<AgentVersionRow[]>([]);
  const [timeline, setTimeline] = useState<TimelineEvent[]>([]);
  const [running, setRunning] = useState(false);

  const loadAll = useCallback(async () => {
    if (!agentId) return;
    const [r, v, tl] = await Promise.all([
      apiRequest<ReadinessReport>(`/api/v1/readiness/agents/${agentId}`, {}, token).catch(() => null),
      apiRequest<AgentVersionRow[]>(`/api/v1/commerce/agents/${agentId}/versions`, {}, token).catch(() => []),
      apiRequest<{ events: TimelineEvent[] }>('/api/v1/readiness/operations/timeline?limit=30', {}, token).catch(() => ({
        events: [],
      })),
    ]);
    setReadiness(r);
    setVersions(v);
    setTimeline(tl.events || []);
  }, [agentId, token]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function run15Scenarios() {
    if (!agentId) return;
    setRunning(true);
    try {
      const res = await apiRequest<TestLabResult>(
        `/api/v1/readiness/agents/${agentId}/test-lab/run`,
        { method: 'POST', body: JSON.stringify({}) },
        token
      );
      setTestLab(res);
      setSubTab('testlab');
      onNotice(`Test Lab completed: ${res.passed}/${res.total} scenarios passed for v${res.version}`);
      await loadAll();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Test Lab failed');
    } finally {
      setRunning(false);
    }
  }

  async function activateGated() {
    if (!agentId) return;
    try {
      const res = await apiRequest<{ version: number; readiness_score_pct: number }>(
        `/api/v1/readiness/agents/${agentId}/activate-gated`,
        { method: 'POST', body: JSON.stringify({}) },
        token
      );
      onNotice(`Activated Agent v${res.version} (Readiness ${res.readiness_score_pct}%)!`);
      await loadAll();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Readiness Gate blocked activation');
    }
  }

  async function rollbackVersion(versionId: string) {
    if (!agentId) return;
    const res = await apiRequest<{ restored_version: number }>(
      `/api/v1/readiness/agents/${agentId}/versions/${versionId}/rollback`,
      { method: 'POST' },
      token
    );
    onNotice(`Rolled back live agent to immutable snapshot v${res.restored_version}!`);
    await loadAll();
  }

  if (!agentId) return null;

  return (
    <div className="card" style={{ display: 'grid', gap: 14 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
        <div>
          <h3 style={{ margin: 0, fontSize: 16 }}>Production Readiness Gate, 15-Scenario Test Lab &amp; Operations Control</h3>
          <p style={{ margin: '4px 0 0', fontSize: 12, color: '#64748b' }}>
            Verify catalog, rules, payments, email, and 15 regression scenarios before live activation, and inspect or roll back any version in 1 click.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          <button type="button" className={`btn btn-sm ${subTab === 'readiness' ? 'btn-primary' : ''}`} onClick={() => setSubTab('readiness')}>
            Readiness Gate ({readiness?.score_pct ?? 0}%)
          </button>
          <button type="button" className={`btn btn-sm ${subTab === 'testlab' ? 'btn-primary' : ''}`} onClick={() => setSubTab('testlab')}>
            15-Scenario Test Lab
          </button>
          <button type="button" className={`btn btn-sm ${subTab === 'timeline' ? 'btn-primary' : ''}`} onClick={() => setSubTab('timeline')}>
            Operations Timeline &amp; Rollback
          </button>
        </div>
      </div>

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <button type="button" className="btn btn-primary" disabled={running} onClick={() => void run15Scenarios()}>
          {running ? 'Running 15 Scenarios...' : 'Run 15-Scenario Regression Suite'}
        </button>
        <button
          type="button"
          className="btn"
          onClick={() => void activateGated()}
          style={{ borderColor: readiness?.can_activate ? '#16a34a' : '#f59e0b' }}
        >
          {readiness?.can_activate ? 'Activate Live Version (Gate Passed)' : 'Check & Activate (Gated)'}
        </button>
      </div>

      {subTab === 'readiness' && readiness && (
        <div style={{ display: 'grid', gap: 8 }}>
          <div style={{ fontSize: 13, fontWeight: 700, color: readiness.can_activate ? '#15803d' : '#b45309' }}>
            Overall Status: {readiness.overall_status} ({readiness.score_pct}%)
          </div>
          {readiness.checks.map((c) => (
            <div
              key={c.key}
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                padding: '9px 12px',
                borderRadius: 8,
                border: '1px solid #e2e8f0',
                background: c.ok ? '#f0fdf4' : c.blocking ? '#fef2f2' : '#fffbeb',
              }}
            >
              <div>
                <div style={{ fontWeight: 600, fontSize: 13 }}>{c.label}</div>
                <div style={{ fontSize: 12, color: '#475569' }}>{c.detail}</div>
              </div>
              <span className="badge" style={{ fontSize: 11 }}>
                {c.status}
              </span>
            </div>
          ))}
        </div>
      )}

      {subTab === 'testlab' && (
        <div style={{ overflowX: 'auto' }}>
          {testLab ? (
            <table className="table">
              <thead>
                <tr>
                  <th>Scenario</th>
                  <th>Category</th>
                  <th>Result</th>
                  <th>Detail</th>
                </tr>
              </thead>
              <tbody>
                {testLab.scenarios.map((s) => (
                  <tr key={s.key}>
                    <td><code>{s.key}</code></td>
                    <td>{s.category}</td>
                    <td>
                      <span className="badge" style={{ background: s.passed ? '#dcfce7' : '#fee2e2', color: s.passed ? '#166534' : '#991b1b' }}>
                        {s.passed ? 'PASS' : 'FAIL'}
                      </span>
                    </td>
                    <td style={{ fontSize: 12 }}>{s.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <div style={{ fontSize: 13, color: '#64748b' }}>Click &quot;Run 15-Scenario Regression Suite&quot; to test this agent version.</div>
          )}
        </div>
      )}

      {subTab === 'timeline' && (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(260px, 1fr) 1.6fr', gap: 14 }}>
          <div style={{ border: '1px solid #e2e8f0', borderRadius: 10, padding: 10 }}>
            <strong style={{ fontSize: 13 }}>Immutable Versions &amp; 1-Click Rollback</strong>
            <div style={{ display: 'grid', gap: 6, marginTop: 8 }}>
              {versions.map((v) => (
                <div key={v.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: 8, borderRadius: 8, background: '#f8fafc' }}>
                  <div>
                    <div style={{ fontSize: 12, fontWeight: 700 }}>v{v.version} · {v.status}</div>
                    <div style={{ fontSize: 11, color: '#64748b' }}>{v.created_at.slice(0, 16).replace('T', ' ')}</div>
                  </div>
                  {v.status !== 'active' && (
                    <button type="button" className="btn btn-sm" onClick={() => void rollbackVersion(v.id)}>
                      Rollback
                    </button>
                  )}
                </div>
              ))}
              {versions.length === 0 && <div style={{ fontSize: 12, color: '#64748b' }}>No version snapshots yet.</div>}
            </div>
          </div>

          <div style={{ border: '1px solid #e2e8f0', borderRadius: 10, padding: 10, maxHeight: 320, overflowY: 'auto' }}>
            <strong style={{ fontSize: 13 }}>Unified Operations Timeline ({timeline.length})</strong>
            <div style={{ display: 'grid', gap: 6, marginTop: 8 }}>
              {timeline.map((ev) => (
                <div key={`${ev.kind}-${ev.id}`} style={{ padding: 8, borderRadius: 8, background: '#f8fafc', fontSize: 12 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <strong>[{ev.kind}] {ev.title}</strong>
                    <span className="badge">{ev.status}</span>
                  </div>
                  <div style={{ color: '#475569', marginTop: 2 }}>{ev.detail}</div>
                </div>
              ))}
              {timeline.length === 0 && <div style={{ fontSize: 12, color: '#64748b' }}>No live operations events yet.</div>}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
