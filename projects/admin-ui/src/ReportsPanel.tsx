import { useCallback, useEffect, useState } from 'react';
import { apiRequest } from './api';
import Modal from './Modal';
import RichChatBlocks from './RichChatBlocks';
import RunReplayPanel from './RunReplayPanel';

type ReportTab = 'requests' | 'logins' | 'audit';

interface TenantOption {
  id: string;
  name: string;
  slug: string;
}

interface RequestLogItem {
  id: string;
  tenant_slug: string;
  actor_email: string;
  method: string;
  path: string;
  status_code: number;
  ip_address: string;
  duration_ms: number;
  request_body: unknown;
  response_body: unknown;
  created_at: string;
}

interface LoginLogItem {
  id: string;
  tenant_slug: string;
  email: string;
  ip_address: string;
  user_agent: string;
  status: string;
  failure_reason: string;
  created_at: string;
}

interface AuditLogItem {
  id: string;
  tenant_slug?: string;
  action: string;
  target_type: string;
  target_id: string;
  actor_email: string;
  actor_name: string;
  details: Record<string, unknown>;
  created_at: string;
}

export default function ReportsPanel({
  token,
  isSuperadmin,
  hasTenantContext,
  tenants,
}: {
  token: string;
  isSuperadmin: boolean;
  hasTenantContext: boolean;
  tenants: TenantOption[];
}) {
  const [activeTab, setActiveTab] = useState<ReportTab>(() => {
    const parts = window.location.pathname.replace(/^\/+|\/+$/g, '').split('/').filter(Boolean);
    const seg = parts[0] === 'account' ? parts[2] : parts[1];
    return seg === 'logins' || seg === 'audit' ? seg : 'requests';
  });

  useEffect(() => {
    const targetPath = `/account/reports/${activeTab}`;
    if (window.location.pathname !== targetPath || window.location.search) {
      window.history.replaceState(null, '', targetPath);
    }
  }, [activeTab]);
  const [search, setSearch] = useState('');
  const [tenantFilter, setTenantFilter] = useState('');
  const [methodFilter, setMethodFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [ipFilter, setIpFilter] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');

  const [requestLogs, setRequestLogs] = useState<RequestLogItem[]>([]);
  const [loginLogs, setLoginLogs] = useState<LoginLogItem[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogItem[]>([]);
  const [inspectItem, setInspectItem] = useState<RequestLogItem | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const usePlatformScope = isSuperadmin && !hasTenantContext;

  const fetchLogs = useCallback(async () => {
    if (!usePlatformScope && !hasTenantContext) return;
    setLoading(true);
    setError('');
    try {
      const params = new URLSearchParams();
      if (search.trim()) params.set('q', search.trim());
      if (usePlatformScope && tenantFilter) params.set('tenant_id', tenantFilter);
      if (ipFilter.trim()) params.set('ip', ipFilter.trim());
      if (dateFrom) params.set('date_from', new Date(dateFrom).toISOString());
      if (dateTo) params.set('date_to', new Date(`${dateTo}T23:59:59`).toISOString());

      if (activeTab === 'requests') {
        if (methodFilter) params.set('method', methodFilter);
        if (statusFilter) params.set('status_code', statusFilter);
        const base = usePlatformScope
          ? '/api/v1/admin/reports/request-logs'
          : '/api/v1/tenants/me/reports/request-logs';
        const res = await apiRequest<RequestLogItem[]>(`${base}?${params.toString()}`, {}, token);
        setRequestLogs(res);
      } else if (activeTab === 'logins') {
        if (statusFilter) params.set('status', statusFilter);
        const base = usePlatformScope
          ? '/api/v1/admin/reports/login-logs'
          : '/api/v1/tenants/me/reports/login-logs';
        const res = await apiRequest<LoginLogItem[]>(`${base}?${params.toString()}`, {}, token);
        setLoginLogs(res);
      } else {
        const base = usePlatformScope
          ? '/api/v1/admin/reports/audit-logs'
          : '/api/v1/tenants/me/audit-logs';
        const res = await apiRequest<AuditLogItem[]>(`${base}?${params.toString()}`, {}, token);
        setAuditLogs(res);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load report logs');
    } finally {
      setLoading(false);
    }
  }, [
    activeTab,
    dateFrom,
    dateTo,
    hasTenantContext,
    ipFilter,
    methodFilter,
    search,
    statusFilter,
    tenantFilter,
    token,
    usePlatformScope,
  ]);

  useEffect(() => {
    void fetchLogs();
  }, [fetchLogs]);

  function clearFilters() {
    setSearch('');
    setTenantFilter('');
    setMethodFilter('');
    setStatusFilter('');
    setIpFilter('');
    setDateFrom('');
    setDateTo('');
  }

  function resetAll() {
    clearFilters();
    setInspectItem(null);
    setActiveTab('requests');
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h2 className="page-title">
            Reports &amp; Security Logs {usePlatformScope ? '(All Tenants)' : ''}
          </h2>
          <p className="page-subtitle">
            Unified API Request/Response logs, Login &amp; IP tracking, and Audit Trail with real-time filters.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button
            type="button"
            className={`btn ${activeTab === 'requests' ? 'btn-primary' : ''}`}
            onClick={() => { setActiveTab('requests'); setStatusFilter(''); }}
          >
            API Request / Response
          </button>
          <button
            type="button"
            className={`btn ${activeTab === 'logins' ? 'btn-primary' : ''}`}
            onClick={() => { setActiveTab('logins'); setStatusFilter(''); setMethodFilter(''); }}
          >
            Login &amp; IP Logs
          </button>
          <button
            type="button"
            className={`btn ${activeTab === 'audit' ? 'btn-primary' : ''}`}
            onClick={() => { setActiveTab('audit'); setStatusFilter(''); setMethodFilter(''); }}
          >
            Audit Trail
          </button>
        </div>
      </div>

      {/* Unified Filter Bar: Search, Tenant, Method/Status, IP, Dates, Clear Filter, Reset, Refresh */}
      <div className="card" style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginBottom: 14 }}>
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search email, path, action..."
          style={{ flex: 1, minWidth: 180 }}
        />

        {usePlatformScope && (
          <select value={tenantFilter} onChange={(e) => setTenantFilter(e.target.value)} style={{ minWidth: 150 }}>
            <option value="">All Tenants</option>
            {tenants.map((t) => (
              <option key={t.id} value={t.id}>{t.name} ({t.slug})</option>
            ))}
          </select>
        )}

        {activeTab === 'requests' && (
          <>
            <select value={methodFilter} onChange={(e) => setMethodFilter(e.target.value)} style={{ width: 110 }}>
              <option value="">All Methods</option>
              <option value="GET">GET</option>
              <option value="POST">POST</option>
              <option value="PATCH">PATCH</option>
              <option value="DELETE">DELETE</option>
            </select>
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} style={{ width: 120 }}>
              <option value="">All Status</option>
              <option value="200">200 OK</option>
              <option value="201">201 Created</option>
              <option value="401">401 Unauth</option>
              <option value="403">403 Forbidden</option>
              <option value="404">404 Not Found</option>
              <option value="500">500 Error</option>
            </select>
          </>
        )}

        {activeTab === 'logins' && (
          <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} style={{ width: 130 }}>
            <option value="">All Logins</option>
            <option value="success">Success</option>
            <option value="failed">Failed</option>
          </select>
        )}

        {activeTab !== 'audit' && (
          <>
            <input
              value={ipFilter}
              onChange={(e) => setIpFilter(e.target.value)}
              placeholder="Filter IP"
              style={{ width: 130 }}
            />
            <input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} title="From Date" style={{ width: 135 }} />
            <input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} title="To Date" style={{ width: 135 }} />
          </>
        )}

        <button type="button" className="btn" onClick={clearFilters}>Clear Filter</button>
        <button type="button" className="btn" onClick={resetAll}>Reset</button>
        <button type="button" className="btn btn-primary" onClick={() => void fetchLogs()} disabled={loading}>
          {loading ? 'Loading...' : 'Refresh'}
        </button>
      </div>

      {error && (
        <div style={{ padding: 10, marginBottom: 14, borderRadius: 8, background: '#fef2f2', color: '#991b1b', fontSize: 13 }}>
          {error}
        </div>
      )}

      {activeTab === 'requests' && requestLogs.length > 0 && (
        <div className="card" style={{ marginBottom: 14 }}>
          <RichChatBlocks
            blocks={[
              {
                type: 'chart',
                chart_type: 'bar',
                title: 'API Traffic by Status Code',
                series: [
                  { label: '2xx OK', value: requestLogs.filter((r) => r.status_code < 400).length, color: '#10b981' },
                  { label: '4xx Blocked', value: requestLogs.filter((r) => r.status_code >= 400 && r.status_code < 500).length, color: '#f59e0b' },
                  { label: '5xx Error', value: requestLogs.filter((r) => r.status_code >= 500).length, color: '#ef4444' },
                ],
              },
            ]}
          />
        </div>
      )}

      {activeTab === 'logins' && loginLogs.length > 0 && (
        <div className="card" style={{ marginBottom: 14 }}>
          <RichChatBlocks
            blocks={[
              {
                type: 'chart',
                chart_type: 'bar',
                title: 'Login Attempts (Success vs Failed)',
                series: [
                  { label: 'Success', value: loginLogs.filter((l) => l.status === 'success').length, color: '#10b981' },
                  { label: 'Failed', value: loginLogs.filter((l) => l.status !== 'success').length, color: '#ef4444' },
                ],
              },
            ]}
          />
        </div>
      )}

      {activeTab === 'requests' && (
        <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
          <table className="data-table" style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr>
                <th>Time</th>
                {usePlatformScope && <th>Tenant</th>}
                <th>Method</th>
                <th>Path</th>
                <th>Status</th>
                <th>Actor</th>
                <th>IP</th>
                <th>Latency</th>
                <th>Payload</th>
              </tr>
            </thead>
            <tbody>
              {requestLogs.map((r) => (
                <>
                  <tr key={r.id}>
                    <td style={{ fontSize: 11, whiteSpace: 'nowrap', color: '#64748b' }}>
                      {new Date(r.created_at).toLocaleString()}
                    </td>
                    {usePlatformScope && <td><span className="badge">{r.tenant_slug}</span></td>}
                    <td><code>{r.method}</code></td>
                    <td style={{ fontSize: 12 }}><code>{r.path}</code></td>
                    <td>
                      <span className={`badge ${r.status_code >= 400 ? 'badge-warn' : 'badge-success'}`}>
                        {r.status_code}
                      </span>
                    </td>
                    <td style={{ fontSize: 12 }}>{r.actor_email || 'anonymous'}</td>
                    <td style={{ fontSize: 12 }}><code>{r.ip_address}</code></td>
                    <td style={{ fontSize: 12 }}>{r.duration_ms}ms</td>
                    <td>
                      <button
                        type="button"
                        className="btn"
                        style={{ padding: '4px 8px', fontSize: 11 }}
                        onClick={() => setInspectItem(r)}
                      >
                        Inspect
                      </button>
                    </td>
                  </tr>
                </>
              ))}
              {requestLogs.length === 0 && !loading && (
                <tr>
                  <td colSpan={usePlatformScope ? 9 : 8} style={{ textAlign: 'center', color: '#64748b', padding: 24 }}>
                    No API request logs match the current filters.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {activeTab === 'logins' && (
        <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
          <table className="data-table" style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr>
                <th>Time</th>
                {usePlatformScope && <th>Tenant</th>}
                <th>Email</th>
                <th>IP Address</th>
                <th>Status</th>
                <th>Reason</th>
                <th>User-Agent</th>
              </tr>
            </thead>
            <tbody>
              {loginLogs.map((l) => (
                <tr key={l.id}>
                  <td style={{ fontSize: 11, whiteSpace: 'nowrap', color: '#64748b' }}>
                    {new Date(l.created_at).toLocaleString()}
                  </td>
                  {usePlatformScope && <td><span className="badge">{l.tenant_slug}</span></td>}
                  <td><strong>{l.email}</strong></td>
                  <td><code>{l.ip_address}</code></td>
                  <td>
                    <span className={`badge ${l.status === 'success' ? 'badge-success' : 'badge-warn'}`}>
                      {l.status}
                    </span>
                  </td>
                  <td style={{ fontSize: 12, color: '#64748b' }}>{l.failure_reason || '—'}</td>
                  <td style={{ fontSize: 11, color: '#64748b', maxWidth: 260, overflowWrap: 'anywhere' }}>
                    {l.user_agent}
                  </td>
                </tr>
              ))}
              {loginLogs.length === 0 && !loading && (
                <tr>
                  <td colSpan={usePlatformScope ? 7 : 6} style={{ textAlign: 'center', color: '#64748b', padding: 24 }}>
                    No login logs match the current filters.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {activeTab === 'audit' && (
        <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
          <table className="data-table" style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr>
                <th>Time</th>
                {usePlatformScope && <th>Tenant</th>}
                <th>Actor</th>
                <th>Action</th>
                <th>Target</th>
                <th>Details</th>
              </tr>
            </thead>
            <tbody>
              {auditLogs.map((a) => (
                <tr key={a.id}>
                  <td style={{ fontSize: 11, whiteSpace: 'nowrap', color: '#64748b' }}>
                    {new Date(a.created_at).toLocaleString()}
                  </td>
                  {usePlatformScope && <td><span className="badge">{a.tenant_slug || 'platform'}</span></td>}
                  <td>
                    <div style={{ fontWeight: 600, fontSize: 12 }}>{a.actor_name}</div>
                    <div style={{ fontSize: 11, color: '#64748b' }}>{a.actor_email}</div>
                  </td>
                  <td><span className="badge">{a.action}</span></td>
                  <td style={{ fontSize: 12 }}><code>{a.target_type}:{a.target_id}</code></td>
                  <td style={{ fontSize: 11, color: '#475569', maxWidth: 320, overflowWrap: 'anywhere' }}>
                    {JSON.stringify(a.details)}
                  </td>
                </tr>
              ))}
              {auditLogs.length === 0 && !loading && (
                <tr>
                  <td colSpan={usePlatformScope ? 6 : 5} style={{ textAlign: 'center', color: '#64748b', padding: 24 }}>
                    No audit entries match the current filters.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      <Modal
        title={inspectItem ? `Inspect Payload — ${inspectItem.method} ${inspectItem.path}` : 'Inspect Payload'}
        open={Boolean(inspectItem)}
        onClose={() => setInspectItem(null)}
      >
        {inspectItem && (
          <div style={{ display: 'grid', gap: 12, maxHeight: '75vh', overflowY: 'auto' }}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8, fontSize: 12, background: '#f8fafc', padding: 10, borderRadius: 8 }}>
              <div><strong>Status:</strong> {inspectItem.status_code}</div>
              <div><strong>Latency:</strong> {inspectItem.duration_ms}ms</div>
              <div><strong>IP:</strong> <code>{inspectItem.ip_address}</code></div>
              <div><strong>Actor:</strong> {inspectItem.actor_email || 'anonymous'}</div>
              <div><strong>Tenant:</strong> <code>{inspectItem.tenant_slug}</code></div>
              <div><strong>Time:</strong> {new Date(inspectItem.created_at).toLocaleString()}</div>
            </div>
            <div>
              <strong style={{ fontSize: 12 }}>Request Body (Masked):</strong>
              <pre style={{ fontSize: 11, background: '#0f172a', color: '#e2e8f0', padding: 10, borderRadius: 8, overflowX: 'auto', margin: '6px 0 0' }}>
                {JSON.stringify(inspectItem.request_body, null, 2)}
              </pre>
            </div>
            <div>
              <strong style={{ fontSize: 12 }}>Response Body (Masked):</strong>
              <pre style={{ fontSize: 11, background: '#0f172a', color: '#e2e8f0', padding: 10, borderRadius: 8, overflowX: 'auto', margin: '6px 0 0' }}>
                {JSON.stringify(inspectItem.response_body, null, 2)}
              </pre>
            </div>
          </div>
        )}
      </Modal>

      <RunReplayPanel token={token} />
    </div>
  );
}
