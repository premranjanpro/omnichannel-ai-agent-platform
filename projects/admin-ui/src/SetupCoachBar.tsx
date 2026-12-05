import { useCallback, useEffect, useState } from 'react';
import { apiRequest } from './api';
import Modal from './Modal';

interface CheckItem {
  id: string;
  status: 'ok' | 'warning' | 'error' | 'tip';
  title: string;
  message: string;
  target_page: string;
  cta_label: string;
}

interface DiagnosticsPayload {
  readiness_score: number;
  passed_count: number;
  total_checks: number;
  next_recommended_step: CheckItem | null;
  checks: CheckItem[];
}

export default function SetupCoachBar({
  token,
  hasTenantContext,
  onNavigate,
}: {
  token: string;
  hasTenantContext: boolean;
  onNavigate: (page: string) => void;
}) {
  const [data, setData] = useState<DiagnosticsPayload | null>(null);
  const [modalOpen, setModalOpen] = useState(false);

  const loadDiagnostics = useCallback(async () => {
    if (!token || !hasTenantContext) return;
    try {
      const res = await apiRequest<DiagnosticsPayload>('/api/v1/coach/diagnostics', {}, token);
      setData(res);
    } catch {
      // ignore
    }
  }, [token, hasTenantContext]);

  useEffect(() => {
    void loadDiagnostics();
  }, [loadDiagnostics]);

  if (!hasTenantContext || !data) return null;

  const next = data.next_recommended_step;

  return (
    <>
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 12,
          flexWrap: 'wrap',
          padding: '8px 14px',
          marginBottom: 14,
          borderRadius: 10,
          background: data.readiness_score >= 85 ? '#f0fdf4' : '#fffbeb',
          border: `1px solid ${data.readiness_score >= 85 ? '#bbf7d0' : '#fde68a'}`,
          fontSize: 12.5,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <span
            className={`badge ${data.readiness_score >= 85 ? 'badge-ok' : 'badge-warn'}`}
            style={{ fontWeight: 700 }}
          >
            AI Setup Coach: {data.readiness_score}% Ready ({data.passed_count}/{data.total_checks})
          </span>
          {next && next.status !== 'ok' ? (
            <span style={{ color: '#334155' }}>
              <strong>Next step:</strong> {next.title} — {next.message}
            </span>
          ) : (
            <span style={{ color: '#166534' }}>
              All core AI modules are configured and ready for production.
            </span>
          )}
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          {next && next.status !== 'ok' && (
            <button
              type="button"
              className="btn btn-primary"
              style={{ padding: '4px 10px', fontSize: 12 }}
              onClick={() => onNavigate(next.target_page)}
            >
              {next.cta_label}
            </button>
          )}
          <button
            type="button"
            className="btn"
            style={{ padding: '4px 10px', fontSize: 12 }}
            onClick={() => {
              void loadDiagnostics();
              setModalOpen(true);
            }}
          >
            1-Click Setup Check
          </button>
        </div>
      </div>

      <Modal
        title={`Workspace Setup Coach (${data.readiness_score}% Ready)`}
        open={modalOpen}
        onClose={() => setModalOpen(false)}
      >
        <div style={{ display: 'grid', gap: 10, maxHeight: '75vh', overflowY: 'auto' }}>
          {data.checks.map((c) => (
            <div
              key={c.id}
              style={{
                border: '1px solid #e2e8f0',
                borderRadius: 10,
                padding: 12,
                background: c.status === 'ok' ? '#f8fafc' : '#fff',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                gap: 12,
              }}
            >
              <div>
                <div style={{ fontWeight: 700, fontSize: 13 }}>
                  {c.status === 'ok' ? '✅' : c.status === 'error' ? '❌' : c.status === 'warning' ? '⚠️' : '💡'}{' '}
                  {c.title}
                </div>
                <div style={{ fontSize: 12, color: '#475569', marginTop: 2 }}>{c.message}</div>
              </div>
              <button
                type="button"
                className={`btn ${c.status === 'ok' ? '' : 'btn-primary'}`}
                style={{ padding: '5px 10px', fontSize: 12, whiteSpace: 'nowrap' }}
                onClick={() => {
                  setModalOpen(false);
                  onNavigate(c.target_page);
                }}
              >
                {c.cta_label}
              </button>
            </div>
          ))}
        </div>
      </Modal>
    </>
  );
}
