import { useCallback, useEffect, useState } from 'react';
import { apiRequest } from './api';

interface AuditItem {
  id: string;
  action: string;
  target_type: string;
  target_id: string;
  actor_email: string;
  actor_name: string;
  details: Record<string, unknown>;
  created_at: string;
}

const FILTER_CHIPS = [
  { label: 'All Events', q: '' },
  { label: 'Flows', q: 'flow' },
  { label: 'Permissions & Team', q: 'member' },
  { label: 'AI Models', q: 'model_config' },
  { label: 'Wallets', q: 'wallet' },
];

export default function AuditTrailPanel({
  token,
  hasTenantContext,
}: {
  token: string;
  hasTenantContext: boolean;
}) {
  const [logs, setLogs] = useState<AuditItem[]>([]);
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const loadLogs = useCallback(async (searchTerm: string) => {
    if (!hasTenantContext) return;
    setLoading(true);
    setError('');
    try {
      const qs = searchTerm.trim() ? `?q=${encodeURIComponent(searchTerm.trim())}` : '';
      const res = await apiRequest<AuditItem[]>(`/api/v1/tenants/me/audit-logs${qs}`, {}, token);
      setLogs(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load audit logs');
    } finally {
      setLoading(false);
    }
  }, [hasTenantContext, token]);

  useEffect(() => {
    void loadLogs(query);
  }, [loadLogs, query]);

  if (!hasTenantContext) {
    return (
      <div className="card">
        <p style={{ margin: 0, color: '#64748b' }}>
          Select or switch to a tenant to inspect its Audit Trail.
        </p>
      </div>
    );
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h2 className="page-title">Tenant Audit Trail ({logs.length})</h2>
          <p className="page-subtitle">
            Searchable security log of Flows, Staff Permissions, AI Model keys, and Customer Wallet changes.
          </p>
        </div>
        <button className="btn btn-primary" onClick={() => void loadLogs(query)} disabled={loading}>
          {loading ? 'Loading...' : 'Refresh Logs'}
        </button>
      </div>

      <div className="card" style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center', marginBottom: 14 }}>
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search by actor email, action, target ID, or details..."
          style={{ flex: 1, minWidth: 240 }}
        />
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          {FILTER_CHIPS.map((c) => (
            <button
              key={c.label}
              type="button"
              className={`btn ${query === c.q ? 'btn-primary' : ''}`}
              onClick={() => setQuery(c.q)}
            >
              {c.label}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div style={{ padding: 10, marginBottom: 14, borderRadius: 8, background: '#fef2f2', color: '#991b1b', fontSize: 13 }}>
          {error}
        </div>
      )}

      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <table className="data-table" style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead>
            <tr>
              <th>Time</th>
              <th>Actor</th>
              <th>Action</th>
              <th>Target</th>
              <th>Details</th>
            </tr>
          </thead>
          <tbody>
            {logs.map((log) => (
              <tr key={log.id}>
                <td style={{ fontSize: 12, whiteSpace: 'nowrap', color: '#64748b' }}>
                  {new Date(log.created_at).toLocaleString()}
                </td>
                <td>
                  <div style={{ fontWeight: 600, fontSize: 13 }}>{log.actor_name}</div>
                  <div style={{ fontSize: 11, color: '#64748b' }}>{log.actor_email}</div>
                </td>
                <td>
                  <span className="badge">{log.action}</span>
                </td>
                <td style={{ fontSize: 12 }}>
                  <code>{log.target_type}:{log.target_id}</code>
                </td>
                <td style={{ fontSize: 11, color: '#475569', maxWidth: 320, overflowWrap: 'anywhere' }}>
                  {JSON.stringify(log.details)}
                </td>
              </tr>
            ))}
            {logs.length === 0 && !loading && (
              <tr>
                <td colSpan={5} style={{ textAlign: 'center', color: '#64748b', padding: 24 }}>
                  No matching audit entries found.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
