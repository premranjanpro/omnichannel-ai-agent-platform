import { FormEvent, useState } from 'react';
import { apiRequest } from '../api';
import { AdminLogItem, SystemHealthInfo, TenantItem } from '../types/admin';
import Modal from '../Modal';
import { DefaultQuotaModal, TenantQuotaModal } from '../SuperadminQuotaModal';
import SuperadminTemplatesPanel from '../SuperadminTemplatesPanel';

interface SuperadminConsolePageProps {
  token: string;
  sysHealth: SystemHealthInfo | null;
  tenants: TenantItem[];
  adminLogs: AdminLogItem[];
  onRefresh: () => Promise<void>;
  onImpersonate: (tenantId: string) => void;
  onNotice: (msg: string) => void;
}

export default function SuperadminConsolePage({
  token,
  sysHealth,
  tenants,
  adminLogs,
  onRefresh,
  onImpersonate,
  onNotice,
}: SuperadminConsolePageProps) {
  const [showDefaultQuotaModal, setShowDefaultQuotaModal] = useState(false);
  const [quotaModalTenant, setQuotaModalTenant] = useState<TenantItem | null>(null);
  const [govTenant, setGovTenant] = useState<TenantItem | null>(null);
  const [govStatus, setGovStatus] = useState('active');
  const [govBlockedUntil, setGovBlockedUntil] = useState('');
  const [govAllowIps, setGovAllowIps] = useState('');
  const [govBlockIps, setGovBlockIps] = useState('');

  async function saveGovernance(e: FormEvent) {
    e.preventDefault();
    if (!govTenant) return;
    try {
      await apiRequest(
        `/api/v1/admin/tenants/${govTenant.id}/governance`,
        {
          method: 'PATCH',
          body: JSON.stringify({
            status: govStatus,
            blocked_until: govBlockedUntil ? new Date(govBlockedUntil).toISOString() : null,
            superadmin_allowed_ips: govAllowIps.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean),
            superadmin_blocked_ips: govBlockIps.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean),
          }),
        },
        token,
      );
      setGovTenant(null);
      onNotice(`Updated governance & IP rules for ${govTenant.name}`);
      await onRefresh();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : 'Failed to update governance');
    }
  }

  return (
    <div>
      <div className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
          <h3 style={{ margin: 0 }}>Superadmin System Health Check</h3>
          <button className="btn" onClick={() => void onRefresh()}>Refresh Health</button>
        </div>
        {sysHealth && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 10 }}>
            <div style={{ padding: 10, border: '1px solid #e2e8f0', borderRadius: 8 }}>
              <div style={{ fontSize: 12, color: '#64748b' }}>Database ({sysHealth.database.dialect})</div>
              <strong>{sysHealth.database.ok ? 'HEALTHY' : 'DOWN'} ({sysHealth.database.latency_ms} ms)</strong>
            </div>
            <div style={{ padding: 10, border: '1px solid #e2e8f0', borderRadius: 8 }}>
              <div style={{ fontSize: 12, color: '#64748b' }}>Redis Cache / Rate Limit</div>
              <strong>{sysHealth.redis.status}</strong>
            </div>
            <div style={{ padding: 10, border: '1px solid #e2e8f0', borderRadius: 8 }}>
              <div style={{ fontSize: 12, color: '#64748b' }}>Storage &amp; Mailer</div>
              <strong>{sysHealth.storage.backend.toUpperCase()} / {sysHealth.mailer.mode}</strong>
            </div>
            <div style={{ padding: 10, border: '1px solid #e2e8f0', borderRadius: 8 }}>
              <div style={{ fontSize: 12, color: '#64748b' }}>Platform Totals</div>
              <strong>{sysHealth.totals.tenants} Tenants • {sysHealth.totals.customer_profiles} Profiles</strong>
            </div>
          </div>
        )}
      </div>

      <div className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 12 }}>
          <h3 style={{ margin: 0 }}>Superuser Tenant &amp; Quota Management ({tenants.length} Tenants)</h3>
          <button type="button" className="btn btn-primary" onClick={() => setShowDefaultQuotaModal(true)}>
            Platform Default Quota &amp; Controls
          </button>
        </div>
        <table className="data-table">
          <thead>
            <tr>
              <th>Name</th><th>Slug</th><th>Status</th><th>Plan</th><th>Assigned Quota &amp; Usage</th><th>Action</th>
            </tr>
          </thead>
          <tbody>
            {tenants.map((t) => {
              const qs = t.quota_summary;
              return (
                <tr key={t.id}>
                  <td>{t.name}</td>
                  <td><code>{t.slug}</code></td>
                  <td><span className={`badge ${t.status === 'active' ? 'badge-ok' : 'badge-warn'}`}>{t.status}</span></td>
                  <td>{qs?.plan || t.plan}</td>
                  <td style={{ fontSize: 12 }}>
                    {qs ? (
                      qs.is_unlimited ? (
                        <span><strong style={{ color: '#047857' }}>Unlimited</strong> • Used: {qs.tokens_used.toLocaleString()} mo / {qs.tokens_today.toLocaleString()} today • {qs.api_rpm_limit} RPM</span>
                      ) : (
                        <span><strong>{qs.tokens_used.toLocaleString()}</strong> / {qs.monthly_token_limit.toLocaleString()} mo • {qs.tokens_today.toLocaleString()} / {qs.daily_token_limit.toLocaleString()} today • {qs.api_rpm_limit} RPM</span>
                      )
                    ) : (
                      <span style={{ color: '#64748b' }}>Platform Default</span>
                    )}
                  </td>
                  <td style={{ display: 'flex', gap: 6 }}>
                    <button className="btn" onClick={() => onImpersonate(t.id)}>Silent Login</button>
                    <button className="btn btn-primary" onClick={() => setQuotaModalTenant(t)}>Quota &amp; Usage</button>
                    <button
                      className="btn"
                      onClick={() => {
                        setGovTenant(t);
                        setGovStatus(t.status);
                        setGovBlockedUntil(t.blocked_until ? t.blocked_until.slice(0, 16) : '');
                        setGovAllowIps((t.superadmin_allowed_ips || []).join('\n'));
                        setGovBlockIps((t.superadmin_blocked_ips || []).join('\n'));
                      }}
                    >
                      Governance &amp; IP
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <DefaultQuotaModal
        open={showDefaultQuotaModal}
        onClose={() => setShowDefaultQuotaModal(false)}
        token={token}
        onSaved={(msg) => {
          onNotice(msg);
          void onRefresh();
        }}
      />
      <TenantQuotaModal
        tenantId={quotaModalTenant?.id || null}
        tenantName={quotaModalTenant?.name || ''}
        onClose={() => setQuotaModalTenant(null)}
        token={token}
        onSaved={(msg) => {
          onNotice(msg);
          void onRefresh();
        }}
      />

      <SuperadminTemplatesPanel token={token} onNotice={onNotice} />

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Global Q&amp;A Audit Logs ({adminLogs.length})</h3>
        <table className="data-table">
          <thead>
            <tr><th>Tenant</th><th>Channel</th><th>Role</th><th>Model</th><th>Message</th></tr>
          </thead>
          <tbody>
            {adminLogs.map((l) => (
              <tr key={l.id}>
                <td><code>{l.tenant_id.slice(0, 8)}</code></td>
                <td>{l.channel}</td>
                <td>{l.role}</td>
                <td><code>{l.model_used || '-'}</code></td>
                <td>{l.content.slice(0, 120)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <Modal
        title={govTenant ? `Tenant Governance & IP — ${govTenant.name}` : 'Tenant Governance'}
        open={Boolean(govTenant)}
        onClose={() => setGovTenant(null)}
      >
        <form onSubmit={saveGovernance} style={{ display: 'grid', gap: 10 }}>
          <label style={{ fontSize: 12, fontWeight: 600 }}>Tenant Access Mode</label>
          <select value={govStatus} onChange={(e) => setGovStatus(e.target.value)}>
            <option value="active">Active (Full Access)</option>
            <option value="read_only">Read-Only (View Only, No Edits)</option>
            <option value="blocked">Blocked (Login &amp; API Disabled)</option>
            <option value="suspended">Suspended</option>
          </select>

          <label style={{ fontSize: 12, fontWeight: 600 }}>Timed Block Until (optional)</label>
          <div style={{ display: 'flex', gap: 8 }}>
            <input
              type="datetime-local"
              value={govBlockedUntil}
              onChange={(e) => setGovBlockedUntil(e.target.value)}
              style={{ flex: 1 }}
            />
            <button type="button" className="btn" onClick={() => setGovBlockedUntil('')}>Clear</button>
          </div>

          <label style={{ fontSize: 12, fontWeight: 600 }}>Superadmin IP Allowlist (empty = allow all)</label>
          <textarea rows={2} value={govAllowIps} onChange={(e) => setGovAllowIps(e.target.value)} placeholder="One IP/CIDR per line" />

          <label style={{ fontSize: 12, fontWeight: 600 }}>Superadmin IP Blocklist</label>
          <textarea rows={2} value={govBlockIps} onChange={(e) => setGovBlockIps(e.target.value)} placeholder="One IP/CIDR per line" />

          <button type="submit" className="btn btn-primary">Save Governance &amp; IP Rules</button>
        </form>
      </Modal>
    </div>
  );
}

