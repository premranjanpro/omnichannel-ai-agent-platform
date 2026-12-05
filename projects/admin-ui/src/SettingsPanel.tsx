import { FormEvent, useEffect, useState } from 'react';
import { apiRequest } from './api';

const COLOR_SWATCHES = ['#4f46e5', '#0ea5e9', '#10b981', '#f59e0b', '#db2777', '#0f172a'];

export default function SettingsPanel({
  tenantSlug,
  defaultPublicSlug,
  brandColor,
  setBrandColor,
  brandLogoUrl,
  setBrandLogoUrl,
  customDomain,
  setCustomDomain,
  onSaveBranding,
  campName,
  setCampName,
  campTplId,
  setCampTplId,
  campPhones,
  setCampPhones,
  waTemplates,
  campaigns,
  onSendCampaign,
  csvFilename,
  setCsvFilename,
  csvHeaders,
  setCsvHeaders,
  csvRows,
  setCsvRows,
  filesList,
  onGenerateCsv,
  onGeneratePdf,
  onOpenProfile,
  onOpenPassword,
  onNavigate,
}: {
  tenantSlug: string | null;
  defaultPublicSlug: string;
  brandColor: string;
  setBrandColor: (v: string) => void;
  brandLogoUrl: string;
  setBrandLogoUrl: (v: string) => void;
  customDomain: string;
  setCustomDomain: (v: string) => void;
  onSaveBranding: (e: FormEvent) => Promise<void>;
  campName: string;
  setCampName: (v: string) => void;
  campTplId: string;
  setCampTplId: (v: string) => void;
  campPhones: string;
  setCampPhones: (v: string) => void;
  waTemplates: { id: string; name: string }[];
  campaigns: { id: string; name: string; sent_count: number; total_recipients: number; status: string }[];
  onSendCampaign: (e: FormEvent) => Promise<void>;
  csvFilename: string;
  setCsvFilename: (v: string) => void;
  csvHeaders: string;
  setCsvHeaders: (v: string) => void;
  csvRows: string;
  setCsvRows: (v: string) => void;
  filesList: { id: string; filename: string; download_url: string }[];
  onGenerateCsv: (e: FormEvent) => Promise<void>;
  onGeneratePdf: () => Promise<void>;
  onOpenProfile: () => void;
  onOpenPassword: () => void;
  onNavigate: (tab: 'models' | 'team' | 'plugins' | 'reports') => void;
}) {
  const [subTab, setSubTab] = useState<'branding' | 'workspace' | 'campaigns' | 'operations'>(() => {
    const parts = window.location.pathname.replace(/^\/+|\/+$/g, '').split('/').filter(Boolean);
    const seg = parts[0] === 'account' ? parts[2] : parts[1];
    return seg === 'workspace' || seg === 'campaigns' || seg === 'operations' ? seg : 'branding';
  });

  useEffect(() => {
    const targetPath = `/account/campaigns/${subTab}`;
    if (window.location.pathname !== targetPath || window.location.search) {
      window.history.replaceState(null, '', targetPath);
    }
  }, [subTab]);
  const [copied, setCopied] = useState(false);
  const [mfaSecret, setMfaSecret] = useState<string>('');
  const [mfaCode, setMfaCode] = useState<string>('');
  const [mfaMsg, setMfaMsg] = useState<string>('');
  const [healthData, setHealthData] = useState<Record<string, string> | null>(null);
  const [waLogs, setWaLogs] = useState<Array<{ id: string; channel: string; recipient: string; status: string; attempts: number; created_at: string }>>([]);

  useEffect(() => {
    if (subTab !== 'operations') return;
    const tok = localStorage.getItem('agentos_token') || '';
    apiRequest<Record<string, string>>('/health/ready', {}, tok).then(setHealthData).catch(() => setHealthData(null));
    apiRequest<Array<{ id: string; channel: string; recipient: string; status: string; attempts: number; created_at: string }>>('/api/v1/channels/whatsapp/logs?limit=25', {}, tok)
      .then(setWaLogs)
      .catch(() => setWaLogs([]));
  }, [subTab]);

  const widgetSnippet = `<script src="http://localhost:5174/widget.js" data-agent="${defaultPublicSlug || 'demo-agent'}" data-color="${brandColor}"></script>`;

  return (
    <div style={{ display: 'grid', gap: 18 }}>
      <div className="page-header">
        <div>
          <h2 className="page-title">Workspace Settings, Branding &amp; Campaigns</h2>
          <p className="page-subtitle">
            Customize your white-label chat widget, workspace preferences, WhatsApp broadcasts, and signed exports.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button
            type="button"
            className={`btn ${subTab === 'branding' ? 'btn-primary' : ''}`}
            onClick={() => setSubTab('branding')}
          >
            Branding &amp; Widget
          </button>
          <button
            type="button"
            className={`btn ${subTab === 'workspace' ? 'btn-primary' : ''}`}
            onClick={() => setSubTab('workspace')}
          >
            Workspace &amp; Security
          </button>
          <button
            type="button"
            className={`btn ${subTab === 'campaigns' ? 'btn-primary' : ''}`}
            onClick={() => setSubTab('campaigns')}
          >
            Campaigns &amp; Exports
          </button>
          <button
            type="button"
            className={`btn ${subTab === 'operations' ? 'btn-primary' : ''}`}
            onClick={() => setSubTab('operations')}
          >
            Operations &amp; Health
          </button>
        </div>
      </div>

      {subTab === 'branding' && (
        <div style={{ display: 'grid', gridTemplateColumns: '1.15fr 1fr', gap: 18, alignItems: 'start' }}>
          <form onSubmit={onSaveBranding} className="card" style={{ display: 'grid', gap: 14 }}>
            <h3 style={{ margin: 0 }}>White-Label Public Widget Branding</h3>

            <div>
              <label style={{ display: 'block', fontSize: 12, fontWeight: 600, marginBottom: 6 }}>
                Primary Brand Color
              </label>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <input
                  type="color"
                  value={brandColor}
                  onChange={(e) => setBrandColor(e.target.value)}
                  style={{ width: 48, height: 38, padding: 2, borderRadius: 8, cursor: 'pointer' }}
                />
                <code style={{ fontSize: 12, background: '#f1f5f9', padding: '5px 10px', borderRadius: 6 }}>
                  {brandColor}
                </code>
                <div style={{ display: 'flex', gap: 6 }}>
                  {COLOR_SWATCHES.map((c) => (
                    <button
                      key={c}
                      type="button"
                      onClick={() => setBrandColor(c)}
                      title={c}
                      style={{
                        width: 24,
                        height: 24,
                        borderRadius: 999,
                        background: c,
                        border: brandColor === c ? '2px solid #0f172a' : '2px solid #fff',
                        boxShadow: '0 0 0 1px #cbd5e1',
                        cursor: 'pointer',
                      }}
                    />
                  ))}
                </div>
              </div>
            </div>

            <div>
              <label style={{ display: 'block', fontSize: 12, fontWeight: 600, marginBottom: 6 }}>
                Logo URL (HTTPS)
              </label>
              <input
                value={brandLogoUrl}
                onChange={(e) => setBrandLogoUrl(e.target.value)}
                placeholder="https://yourcompany.com/logo.png"
              />
            </div>

            <div>
              <label style={{ display: 'block', fontSize: 12, fontWeight: 600, marginBottom: 6 }}>
                Custom White-Label Domain
              </label>
              <input
                value={customDomain}
                onChange={(e) => setCustomDomain(e.target.value)}
                placeholder="chat.yourcompany.com"
              />
            </div>

            <button type="submit" className="btn btn-primary" style={{ width: 'fit-content' }}>
              Save White-Label Branding
            </button>
          </form>

          {/* Live Widget Preview + Embed Snippet */}
          <div style={{ display: 'grid', gap: 14 }}>
            <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
              <div style={{ padding: '10px 14px', background: '#f8fafc', borderBottom: '1px solid #e2e8f0', fontSize: 12, fontWeight: 700, color: '#475569' }}>
                Live Public Chat Preview
              </div>
              <div style={{ padding: 14, display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderBottom: `2px solid ${brandColor}` }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  {brandLogoUrl ? (
                    <img src={brandLogoUrl} alt="Logo" style={{ width: 34, height: 34, borderRadius: 8, objectFit: 'cover' }} />
                  ) : (
                    <div style={{ width: 34, height: 34, borderRadius: 8, background: brandColor, color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 800 }}>
                      {(tenantSlug || 'P').slice(0, 1).toUpperCase()}
                    </div>
                  )}
                  <div>
                    <div style={{ fontWeight: 700, fontSize: 14 }}>{tenantSlug || 'Your Workspace'}</div>
                    <div style={{ fontSize: 11, color: '#64748b' }}>Puruva AI • Online</div>
                  </div>
                </div>
                <span style={{ background: brandColor, color: '#fff', padding: '5px 12px', borderRadius: 8, fontSize: 12, fontWeight: 600 }}>
                  Call AI
                </span>
              </div>
              <div style={{ padding: 14, background: '#f8fafc', display: 'grid', gap: 8 }}>
                <div style={{ alignSelf: 'start', background: '#fff', border: '1px solid #e2e8f0', padding: '8px 12px', borderRadius: 10, fontSize: 12, maxWidth: '82%' }}>
                  Hi! I am Puruva AI. How can I assist you today?
                </div>
                <div style={{ justifySelf: 'end', background: brandColor, color: '#fff', padding: '8px 12px', borderRadius: 10, fontSize: 12 }}>
                  Show pricing &amp; book now
                </div>
              </div>
            </div>

            <div className="card" style={{ display: 'grid', gap: 8 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <strong style={{ fontSize: 13 }}>Embed Widget on Website</strong>
                <button
                  type="button"
                  className="btn"
                  style={{ padding: '4px 10px', fontSize: 11 }}
                  onClick={() => {
                    void navigator.clipboard?.writeText(widgetSnippet);
                    setCopied(true);
                    setTimeout(() => setCopied(false), 1800);
                  }}
                >
                  {copied ? 'Copied!' : 'Copy Snippet'}
                </button>
              </div>
              <code style={{ fontSize: 11, background: '#f8fafc', padding: 10, borderRadius: 8, border: '1px solid #e2e8f0', overflowWrap: 'anywhere' }}>
                {widgetSnippet}
              </code>
            </div>
          </div>
        </div>
      )}

      {subTab === 'workspace' && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 14 }}>
          <div className="card" style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0 }}>Account &amp; Profile</h3>
            <p style={{ margin: 0, fontSize: 13, color: '#64748b' }}>
              Update your display name or rotate your login password.
            </p>
            <div style={{ display: 'flex', gap: 8 }}>
              <button type="button" className="btn" onClick={onOpenProfile}>Update Profile</button>
              <button type="button" className="btn btn-primary" onClick={onOpenPassword}>Change Password</button>
            </div>
          </div>

          <div className="card" style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0 }}>AI Model &amp; Keys</h3>
            <p style={{ margin: 0, fontSize: 13, color: '#64748b' }}>
              Configure Groq, OpenAI, Gemini, or local Ollama models and bind default LLM.
            </p>
            <button type="button" className="btn btn-primary" style={{ width: 'fit-content' }} onClick={() => onNavigate('models')}>
              Open AI Model Studio
            </button>
          </div>

          <div className="card" style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0 }}>Team RBAC &amp; IP Policy</h3>
            <p style={{ margin: 0, fontSize: 13, color: '#64748b' }}>
              Manage staff Read/Add/Edit permissions and configure Tenant IP Allowlist / Blocklist.
            </p>
            <button type="button" className="btn btn-primary" style={{ width: 'fit-content' }} onClick={() => onNavigate('team')}>
              Manage Team &amp; IPs
            </button>
          </div>

          <div className="card" style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0 }}>API Integrations &amp; Logs</h3>
            <p style={{ margin: 0, fontSize: 13, color: '#64748b' }}>
              Inspect API Request/Response logs, Login IPs, and Audit Trail.
            </p>
            <div style={{ display: 'flex', gap: 8 }}>
              <button type="button" className="btn" onClick={() => onNavigate('plugins')}>Role-Scoped APIs</button>
              <button type="button" className="btn" onClick={() => onNavigate('reports')}>Reports &amp; Logs</button>
            </div>
          </div>

          <div className="card" style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0 }}>Privileged MFA (TOTP)</h3>
            <p style={{ margin: 0, fontSize: 13, color: '#64748b' }}>
              Protect owner and superadmin logins with 6-digit TOTP authenticator verification.
            </p>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button
                type="button"
                className="btn"
                onClick={async () => {
                  const tok = localStorage.getItem('agentos_token') || '';
                  const res = await apiRequest<{ secret: string }>('/api/v1/auth/mfa/setup', { method: 'POST' }, tok);
                  setMfaSecret(res.secret);
                  setMfaMsg('Add this secret to your authenticator app, then verify a 6-digit code below.');
                }}
              >
                Setup TOTP MFA
              </button>
            </div>
            {mfaSecret && (
              <div style={{ display: 'grid', gap: 8 }}>
                <code style={{ fontSize: 12, padding: '6px 8px', background: '#f8fafc', borderRadius: 6 }}>{mfaSecret}</code>
                <div style={{ display: 'flex', gap: 8 }}>
                  <input value={mfaCode} onChange={(e) => setMfaCode(e.target.value)} placeholder="6-digit TOTP code" style={{ width: 150 }} />
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={async () => {
                      const tok = localStorage.getItem('agentos_token') || '';
                      await apiRequest('/api/v1/auth/mfa/verify', { method: 'POST', body: JSON.stringify({ code: mfaCode }) }, tok);
                      setMfaMsg('MFA enabled on your account.');
                      setMfaSecret('');
                      setMfaCode('');
                    }}
                  >
                    Verify &amp; Enable
                  </button>
                </div>
              </div>
            )}
            {mfaMsg && <span style={{ fontSize: 12, color: '#059669' }}>{mfaMsg}</span>}
          </div>
        </div>
      )}

      {subTab === 'campaigns' && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
          <form onSubmit={onSendCampaign} className="card" style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ marginTop: 0 }}>WhatsApp Broadcast Campaign</h3>
            <input value={campName} onChange={(e) => setCampName(e.target.value)} placeholder="Campaign Name (e.g. Diwali Offer)" required />
            <select value={campTplId} onChange={(e) => setCampTplId(e.target.value)} required>
              <option value="">-- Select Approved Meta Template --</option>
              {waTemplates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
            <textarea rows={2} value={campPhones} onChange={(e) => setCampPhones(e.target.value)} placeholder="+9198..., +9199..." />
            <button type="submit" className="btn btn-primary" style={{ width: 'fit-content' }}>Send Broadcast</button>
            {campaigns.length > 0 && (
              <div style={{ display: 'grid', gap: 6, marginTop: 6 }}>
                {campaigns.map((c) => (
                  <div key={c.id} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, padding: '6px 10px', background: '#f8fafc', borderRadius: 6 }}>
                    <strong>{c.name}</strong>
                    <span className="badge">{c.sent_count}/{c.total_recipients} ({c.status})</span>
                  </div>
                ))}
              </div>
            )}
          </form>

          <form onSubmit={onGenerateCsv} className="card" style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ marginTop: 0 }}>AI CSV &amp; PDF Report Generator ({filesList.length})</h3>
            <div style={{ display: 'flex', gap: 8 }}>
              <input value={csvFilename} onChange={(e) => setCsvFilename(e.target.value)} placeholder="report.csv" style={{ width: 170 }} />
              <input value={csvHeaders} onChange={(e) => setCsvHeaders(e.target.value)} placeholder="Col1,Col2,Col3" style={{ flex: 1 }} />
            </div>
            <textarea rows={2} value={csvRows} onChange={(e) => setCsvRows(e.target.value)} placeholder="Comma-separated rows..." />
            <div style={{ display: 'flex', gap: 8 }}>
              <button type="submit" className="btn btn-primary">Generate Signed CSV</button>
              <button type="button" className="btn" onClick={() => void onGeneratePdf()}>Generate Signed PDF</button>
            </div>
            {filesList.length > 0 && (
              <div style={{ display: 'grid', gap: 6, marginTop: 6 }}>
                {filesList.map((f) => (
                  <div key={f.id} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, padding: '6px 10px', background: '#f8fafc', borderRadius: 6 }}>
                    <strong>{f.filename}</strong>
                    <a href={f.download_url} target="_blank" rel="noreferrer">Download Signed Link</a>
                  </div>
                ))}
              </div>
            )}
          </form>

          <div className="card" style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ marginTop: 0 }}>Tenant Data Governance (GDPR Export &amp; Wipe)</h3>
            <p style={{ margin: 0, fontSize: 12.5, color: '#64748b' }}>
              Export all workspace metadata, agents, flows, tools, and customers (secrets excluded), or wipe customer conversation history.
            </p>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button
                type="button"
                className="btn btn-primary"
                onClick={async () => {
                  const tok = localStorage.getItem('agentos_token') || '';
                  const data = await apiRequest<Record<string, unknown>>('/api/v1/tenants/me/export', {}, tok);
                  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement('a');
                  a.href = url;
                  a.download = `${tenantSlug || 'tenant'}-export.json`;
                  a.click();
                  URL.revokeObjectURL(url);
                }}
              >
                Export Workspace JSON
              </button>
              <button
                type="button"
                className="btn"
                style={{ borderColor: '#ef4444', color: '#dc2626' }}
                onClick={async () => {
                  if (!window.confirm('Delete all customer conversations, messages, profiles, and tool logs for this tenant?')) return;
                  const tok = localStorage.getItem('agentos_token') || '';
                  await apiRequest('/api/v1/tenants/me/data?confirm=DELETE', { method: 'DELETE' }, tok);
                  window.alert('Tenant customer data deleted.');
                }}
              >
                Delete Customer Data (GDPR)
              </button>
            </div>
          </div>
        </div>
      )}

      {subTab === 'operations' && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
          <div className="card" style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ marginTop: 0 }}>Platform &amp; Integration Health</h3>
            {healthData ? (
              <div style={{ display: 'grid', gap: 6, fontSize: 13 }}>
                {Object.entries(healthData).map(([k, v]) => (
                  <div key={k} style={{ display: 'flex', justifyContent: 'space-between', padding: '6px 10px', background: '#f8fafc', borderRadius: 6 }}>
                    <strong>{k}</strong>
                    <span className="badge">{String(v)}</span>
                  </div>
                ))}
              </div>
            ) : (
              <p style={{ fontSize: 13, color: '#64748b', margin: 0 }}>Loading health readiness...</p>
            )}
            <h4 style={{ margin: '8px 0 0' }}>Tenant Onboarding Checklist</h4>
            <div style={{ display: 'grid', gap: 6, fontSize: 12.5 }}>
              <button type="button" className="btn" onClick={() => setSubTab('branding')}>1. Verify Custom Domain &amp; Branding</button>
              <button type="button" className="btn" onClick={() => onNavigate('plugins')}>2. Import OpenAPI / MCP &amp; Test Connection</button>
              <button type="button" className="btn" onClick={() => onNavigate('team')}>3. Review RBAC Permissions &amp; IP Policy</button>
            </div>
          </div>

          <div className="card" style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ marginTop: 0 }}>WhatsApp Delivery Logs ({waLogs.length})</h3>
            {waLogs.length === 0 ? (
              <p style={{ fontSize: 13, color: '#64748b', margin: 0 }}>No WhatsApp inbox/outbox delivery logs yet.</p>
            ) : (
              <div style={{ display: 'grid', gap: 6, maxHeight: 320, overflowY: 'auto' }}>
                {waLogs.map((l) => (
                  <div key={l.id} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, padding: '6px 10px', background: '#f8fafc', borderRadius: 6 }}>
                    <div>
                      <strong>{l.recipient}</strong> <span style={{ color: '#64748b' }}>({l.channel})</span>
                    </div>
                    <span className="badge">{l.status} · #{l.attempts}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
