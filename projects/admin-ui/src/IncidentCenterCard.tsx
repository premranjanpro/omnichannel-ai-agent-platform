import { useCallback, useEffect, useState } from 'react';
import { apiRequest } from './api';

interface IncidentItem {
  id: string;
  source: string;
  severity: 'critical' | 'warning';
  title: string;
  detail: string;
  target_page: string;
  occurrence_count: number;
  status: string;
  error_code?: string;
  fix_state?: string;
  diagnosis?: { summary?: string; auto_fixable?: boolean; verification_failed?: string } | null;
  last_seen_at: string;
}

export default function IncidentCenterCard({
  token,
  onNavigate,
}: {
  token: string;
  onNavigate: (page: 'agents' | 'inbox' | 'customers' | 'reports' | 'models' | 'rag' | 'flows' | 'wa') => void;
}) {
  const [incidents, setIncidents] = useState<IncidentItem[]>([]);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [feedbackById, setFeedbackById] = useState<Record<string, string>>({});

  const loadIncidents = useCallback(async () => {
    if (!token) return;
    try {
      const res = await apiRequest<IncidentItem[]>('/api/v1/incidents', {}, token);
      setIncidents(res);
    } catch {
      // ignore
    }
  }, [token]);

  useEffect(() => {
    void loadIncidents();
  }, [loadIncidents]);

  async function resolveIncident(id: string) {
    await apiRequest(`/api/v1/incidents/${id}/resolve`, { method: 'POST' }, token);
    setIncidents((prev) => prev.filter((i) => i.id !== id));
  }

  async function fixIncidentWithAi(id: string) {
    setBusyId(id);
    try {
      await apiRequest(`/api/v1/autopilot/incidents/${id}/diagnose`, { method: 'POST' }, token);
      const res = await apiRequest<{ verified: boolean; fix_state: string; detail: string }>(
        `/api/v1/autopilot/incidents/${id}/fix`,
        { method: 'POST' },
        token,
      );
      if (res.verified) {
        setIncidents((prev) => prev.filter((i) => i.id !== id));
      } else {
        setFeedbackById((prev) => ({ ...prev, [id]: `${res.fix_state}: ${res.detail}` }));
        await loadIncidents();
      }
    } catch (err) {
      setFeedbackById((prev) => ({
        ...prev,
        [id]: err instanceof Error ? err.message : 'AI fix failed',
      }));
    } finally {
      setBusyId(null);
    }
  }

  if (incidents.length === 0) {
    return (
      <div
        style={{
          padding: '8px 14px',
          borderRadius: 10,
          background: '#f0fdf4',
          border: '1px solid #bbf7d0',
          color: '#166534',
          fontSize: 12.5,
          fontWeight: 600,
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
        }}
      >
        <span>✓ System Health: 0 Active Incidents (Models, Agents, RAG, Channels &amp; Workers healthy)</span>
        <button type="button" style={{ fontSize: 11, padding: '3px 8px' }} onClick={() => void loadIncidents()}>
          Refresh
        </button>
      </div>
    );
  }

  return (
    <div className="card" style={{ borderColor: '#fecaca', background: '#fef2f2', display: 'grid', gap: 10 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <strong style={{ color: '#991b1b', fontSize: 14 }}>
          ⚠ Active Platform Incidents ({incidents.length}) — Deduplicated
        </strong>
        <button type="button" style={{ fontSize: 11, padding: '3px 8px' }} onClick={() => void loadIncidents()}>
          Refresh
        </button>
      </div>

      {incidents.map((inc) => (
        <div
          key={inc.id}
          style={{
            background: '#ffffff',
            border: '1px solid #fecaca',
            borderRadius: 8,
            padding: 10,
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 12,
            flexWrap: 'wrap',
          }}
        >
          <div style={{ flex: 1, minWidth: 240 }}>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginBottom: 3 }}>
              <span className="badge badge-warn" style={{ textTransform: 'uppercase', fontSize: 10 }}>
                {inc.source}
              </span>
              <span className="badge" style={{ fontSize: 10 }}>
                ×{inc.occurrence_count} occurrence{inc.occurrence_count > 1 ? 's' : ''}
              </span>
              <strong style={{ fontSize: 13, color: '#7f1d1d' }}>{inc.title}</strong>
            </div>
            {inc.detail && (
              <div style={{ fontSize: 12, color: '#475569', wordBreak: 'break-word' }}>
                {inc.detail.slice(0, 220)}
              </div>
            )}
            {feedbackById[inc.id] && (
              <div style={{ fontSize: 11.5, color: '#92400e', background: '#fef3c7', padding: '4px 8px', borderRadius: 6, marginTop: 4 }}>
                {feedbackById[inc.id]}
              </div>
            )}
            <div style={{ fontSize: 11, color: '#94a3b8', marginTop: 2 }}>
              Last seen: {new Date(inc.last_seen_at).toLocaleString()}
              {inc.fix_state ? ` • State: ${inc.fix_state}` : ''}
            </div>
          </div>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="btn btn-primary"
              style={{ padding: '5px 10px', fontSize: 12 }}
              disabled={busyId === inc.id}
              onClick={() => void fixIncidentWithAi(inc.id)}
            >
              {busyId === inc.id ? 'Fixing & Verifying...' : 'Fix it for me'}
            </button>
            <button
              type="button"
              className="btn"
              style={{ padding: '5px 10px', fontSize: 12 }}
              onClick={() =>
                onNavigate(
                  (['models', 'agents', 'rag', 'flows', 'wa', 'reports'].includes(inc.target_page)
                    ? inc.target_page
                    : 'agents') as 'agents'
                )
              }
            >
              Fix manually →
            </button>
            <button
              type="button"
              style={{ padding: '5px 10px', fontSize: 12 }}
              onClick={() => void resolveIncident(inc.id)}
            >
              Mark Resolved
            </button>
          </div>
        </div>
      ))}
    </div>
  );
}
