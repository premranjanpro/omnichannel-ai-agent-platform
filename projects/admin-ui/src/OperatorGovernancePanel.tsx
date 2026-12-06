import { useEffect, useState } from 'react';
import { apiRequest } from './api';
import Modal from './Modal';

type ApiConn = { id: string; name: string; base_url: string; auth_type: string; status: string; has_credentials: boolean };
type McpServer = { id: string; name: string; transport_type: string; status: string; health_status: string; circuit_state: string };
type TimelineItem = { id: string; channel: string; title: string; status: string; timestamp: string };
type AuditRow = { id: string; action: string; target_type: string; created_at: string };

const ONBOARDING_STEPS: ReadonlyArray<{
  key: string;
  label: string;
  nav: 'branding' | 'models' | 'reports' | 'plugins' | 'team';
}> = [
  { key: 'workspace', label: '1. Create Workspace', nav: 'branding' },
  { key: 'domain', label: '2. Verify Domain & Branding', nav: 'branding' },
  { key: 'api', label: '3. Add API Connection', nav: 'plugins' },
  { key: 'openapi', label: '4. Import OpenAPI / Swagger', nav: 'plugins' },
  { key: 'creds', label: '5. Configure Credentials', nav: 'plugins' },
  { key: 'test', label: '6. Test API Connection', nav: 'plugins' },
  { key: 'rbac', label: '7. Review RBAC Permissions', nav: 'team' },
  { key: 'activate', label: '8. Activate Approved Tools', nav: 'plugins' },
];

export default function OperatorGovernancePanel({
  onNavigate,
}: {
  onNavigate: (tab: 'models' | 'reports' | 'plugins' | 'team') => void;
}) {
  const [conns, setConns] = useState<ApiConn[]>([]);
  const [mcpServers, setMcpServers] = useState<McpServer[]>([]);
  const [timeline, setTimeline] = useState<TimelineItem[]>([]);
  const [costSummary, setCostSummary] = useState<Record<string, unknown> | null>(null);
  const [auditLogs, setAuditLogs] = useState<AuditRow[]>([]);
  const [rotateConnId, setRotateConnId] = useState<string>('');
  const [rotateSecret, setRotateSecret] = useState<string>('');
  const [rotateMsg, setRotateMsg] = useState<string>('');
  const [confirmAction, setConfirmAction] = useState<{
    title: string;
    detail: string;
    run: () => Promise<void>;
  } | null>(null);

  const loadAll = async () => {
    const tok = localStorage.getItem('agentos_token') || '';
    if (!tok) return;

    apiRequest<ApiConn[]>('/api/v1/tools/connections', {}, tok).then(setConns).catch(() => setConns([]));
    apiRequest<McpServer[]>('/api/v1/mcp/servers', {}, tok).then(setMcpServers).catch(() => setMcpServers([]));
    apiRequest<Record<string, unknown>>('/api/v1/cost-ledger/summary?days=30', {}, tok)
      .then(setCostSummary)
      .catch(() => setCostSummary(null));
    apiRequest<AuditRow[]>('/api/v1/tenants/me/audit-logs?limit=15', {}, tok)
      .then(setAuditLogs)
      .catch(() => setAuditLogs([]));

    const [convs, waLogs, voiceCalls] = await Promise.all([
      apiRequest<Array<{ id: string; channel?: string; status?: string; updated_at?: string; created_at?: string }>>('/api/v1/conversations', {}, tok).catch(() => []),
      apiRequest<Array<{ id: string; channel: string; recipient: string; status: string; created_at: string }>>('/api/v1/channels/whatsapp/logs?limit=15', {}, tok).catch(() => []),
      apiRequest<Array<{ id: string; caller_number?: string; room_name?: string; status: string; started_at?: string }>>('/api/v1/voice/calls?limit=15', {}, tok).catch(() => []),
    ]);
    const merged: TimelineItem[] = [
      ...convs.map((c) => ({
        id: `conv-${c.id}`,
        channel: c.channel || 'web',
        title: `Conversation ${c.id.slice(0, 8)}`,
        status: c.status || 'active',
        timestamp: c.updated_at || c.created_at || '',
      })),
      ...waLogs.map((w) => ({
        id: `wa-${w.id}`,
        channel: w.channel,
        title: `WhatsApp ${w.recipient}`,
        status: w.status,
        timestamp: w.created_at,
      })),
      ...voiceCalls.map((v) => ({
        id: `voice-${v.id}`,
        channel: 'voice',
        title: `Call ${v.caller_number || v.room_name || v.id.slice(0, 8)}`,
        status: v.status,
        timestamp: v.started_at || '',
      })),
    ].sort((a, b) => (b.timestamp || '').localeCompare(a.timestamp || ''));
    setTimeline(merged.slice(0, 30));
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const handleRotateCredentials = async () => {
    if (!rotateConnId || !rotateSecret.trim()) return;
    const tok = localStorage.getItem('agentos_token') || '';
    await apiRequest(
      `/api/v1/tools/connections/${rotateConnId}/credentials`,
      {
        method: 'POST',
        body: JSON.stringify({ auth_type: 'bearer', bearer_token: rotateSecret.trim() }),
      },
      tok,
    );
    setRotateSecret('');
    setRotateMsg('Credentials rotated securely (stored encrypted; never displayed).');
    await loadAll();
  };

  return (
    <div style={{ display: 'grid', gap: 16, marginTop: 16 }}>
      {/* 1. Tenant Onboarding Wizard */}
      <div className="card" style={{ display: 'grid', gap: 10 }}>
        <h3 style={{ margin: 0 }}>Tenant Onboarding Wizard (8 Steps)</h3>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: 8 }}>
          {ONBOARDING_STEPS.map((st) => (
            <button
              key={st.key}
              type="button"
              className="btn"
              style={{ justifyContent: 'flex-start', textAlign: 'left', fontSize: 12.5 }}
              onClick={() => {
                if (st.nav !== 'branding') onNavigate(st.nav);
              }}
            >
              {st.label}
            </button>
          ))}
        </div>
      </div>

      {/* 2. Safe Credential Rotation + Operator Controls */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        <div className="card" style={{ display: 'grid', gap: 10 }}>
          <h3 style={{ margin: 0 }}>Safe Credential Rotation &amp; API Controls</h3>
          <p style={{ margin: 0, fontSize: 12.5, color: '#64748b' }}>
            Rotate API connection tokens without revealing existing secrets, or disable/revoke compromised integrations.
          </p>
          <select value={rotateConnId} onChange={(e) => setRotateConnId(e.target.value)}>
            <option value="">-- Select API Connection --</option>
            {conns.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name} ({c.status})
              </option>
            ))}
          </select>
          <input
            type="password"
            value={rotateSecret}
            onChange={(e) => setRotateSecret(e.target.value)}
            placeholder="Enter new Bearer token (write-only)"
          />
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="btn btn-primary" onClick={() => void handleRotateCredentials()}>
              Rotate Secret
            </button>
            {rotateConnId && (
              <>
                <button
                  type="button"
                  className="btn"
                  onClick={() =>
                    setConfirmAction({
                      title: 'Disable API Connection',
                      detail: 'This will disable the selected API connection and all its tools immediately.',
                      run: async () => {
                        const tok = localStorage.getItem('agentos_token') || '';
                        await apiRequest(`/api/v1/tools/connections/${rotateConnId}/disable`, { method: 'POST' }, tok);
                        await loadAll();
                      },
                    })
                  }
                >
                  Disable Integration
                </button>
                <button
                  type="button"
                  className="btn"
                  style={{ borderColor: '#ef4444', color: '#dc2626' }}
                  onClick={() =>
                    setConfirmAction({
                      title: 'Revoke Stored Credentials',
                      detail: 'This permanently deletes the encrypted vault secret for this connection.',
                      run: async () => {
                        const tok = localStorage.getItem('agentos_token') || '';
                        await apiRequest(`/api/v1/tools/connections/${rotateConnId}/revoke-credentials`, { method: 'POST' }, tok);
                        await loadAll();
                      },
                    })
                  }
                >
                  Revoke Credentials
                </button>
              </>
            )}
          </div>
          {rotateMsg && <span style={{ fontSize: 12, color: '#059669' }}>{rotateMsg}</span>}
        </div>

        {/* MCP Operator Controls */}
        <div className="card" style={{ display: 'grid', gap: 10 }}>
          <h3 style={{ margin: 0 }}>MCP Server Governance ({mcpServers.length})</h3>
          {mcpServers.length === 0 ? (
            <p style={{ margin: 0, fontSize: 12.5, color: '#64748b' }}>No MCP servers registered.</p>
          ) : (
            <div style={{ display: 'grid', gap: 6, maxHeight: 220, overflowY: 'auto' }}>
              {mcpServers.map((s) => (
                <div key={s.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12, padding: '6px 10px', background: '#f8fafc', borderRadius: 6 }}>
                  <div>
                    <strong>{s.name}</strong> <span className="badge">{s.status} · {s.circuit_state}</span>
                  </div>
                  {s.status === 'quarantined' ? (
                    <button
                      type="button"
                      className="btn"
                      onClick={() =>
                        setConfirmAction({
                          title: `Restore MCP Server (${s.name})`,
                          detail: 'Restore this quarantined MCP server to active and reset its circuit breaker?',
                          run: async () => {
                            const tok = localStorage.getItem('agentos_token') || '';
                            await apiRequest(`/api/v1/mcp/servers/${s.id}/restore`, { method: 'POST' }, tok);
                            await loadAll();
                          },
                        })
                      }
                    >
                      Restore
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="btn"
                      style={{ borderColor: '#ef4444', color: '#dc2626' }}
                      onClick={() =>
                        setConfirmAction({
                          title: `Quarantine MCP Server (${s.name})`,
                          detail: 'Quarantining immediately blocks all tool/resource/prompt calls to this MCP server.',
                          run: async () => {
                            const tok = localStorage.getItem('agentos_token') || '';
                            await apiRequest(`/api/v1/mcp/servers/${s.id}/quarantine`, { method: 'POST' }, tok);
                            await loadAll();
                          },
                        })
                      }
                    >
                      Quarantine
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* 3. Unified Omnichannel Timeline + Consolidated Usage & Audit */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        <div className="card" style={{ display: 'grid', gap: 10 }}>
          <h3 style={{ margin: 0 }}>Unified Omnichannel Conversation Timeline ({timeline.length})</h3>
          {timeline.length === 0 ? (
            <p style={{ margin: 0, fontSize: 12.5, color: '#64748b' }}>No omnichannel activity yet.</p>
          ) : (
            <div style={{ display: 'grid', gap: 6, maxHeight: 260, overflowY: 'auto' }}>
              {timeline.map((item) => (
                <div key={item.id} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, padding: '6px 10px', background: '#f8fafc', borderRadius: 6 }}>
                  <div>
                    <span className="badge" style={{ marginRight: 6 }}>{item.channel}</span>
                    <strong>{item.title}</strong>
                  </div>
                  <span className="badge">{item.status}</span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card" style={{ display: 'grid', gap: 10 }}>
          <h3 style={{ margin: 0 }}>Tenant Usage, Billing &amp; Audit Summary</h3>
          {costSummary && (
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, fontSize: 12.5 }}>
              <div style={{ padding: '8px 10px', background: '#f8fafc', borderRadius: 6 }}>
                <strong>30d Actual Cost</strong>
                <div>₹{String(costSummary.total_actual_inr ?? 0)}</div>
              </div>
              <div style={{ padding: '8px 10px', background: '#f8fafc', borderRadius: 6 }}>
                <strong>30d Model Savings</strong>
                <div>₹{String(costSummary.total_saved_inr ?? 0)}</div>
              </div>
            </div>
          )}
          <div style={{ display: 'grid', gap: 6, maxHeight: 180, overflowY: 'auto' }}>
            {auditLogs.map((a) => (
              <div key={a.id} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, padding: '6px 10px', background: '#f8fafc', borderRadius: 6 }}>
                <strong>{a.action}</strong>
                <span className="badge">{a.target_type}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Explicit Confirmation Modal for Destructive / High-Impact Operator Actions */}
      <Modal
        open={confirmAction !== null}
        title={confirmAction?.title || 'Confirm Action'}
        onClose={() => setConfirmAction(null)}
      >
        <p style={{ marginTop: 0, fontSize: 13.5, color: '#334155' }}>{confirmAction?.detail}</p>
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 14 }}>
          <button type="button" className="btn" onClick={() => setConfirmAction(null)}>
            Cancel
          </button>
          <button
            type="button"
            className="btn btn-primary"
            style={{ background: '#dc2626', borderColor: '#dc2626' }}
            onClick={async () => {
              if (confirmAction) {
                await confirmAction.run();
              }
              setConfirmAction(null);
            }}
          >
            Confirm &amp; Execute
          </button>
        </div>
      </Modal>
    </div>
  );
}
