import { FormEvent, useEffect, useState } from 'react';
import { apiRequest } from './api';

interface EmailConfigItem {
  id: string;
  label: string;
  provider: string;
  from_name: string;
  from_email: string;
  reply_to_email: string;
  smtp_host: string;
  smtp_port: number;
  smtp_username: string;
  use_tls: boolean;
  has_secret: boolean;
  admin_alert_emails: string[];
  is_active: boolean;
  is_default: boolean;
  verification_status: string;
  last_error: string;
  last_tested_at: string | null;
}

interface EmailLogItem {
  id: string;
  event_type: string;
  recipient_email: string;
  recipient_role: string;
  subject: string;
  provider_used: string;
  status: string;
  error_detail: string;
  created_at: string;
}

const PROVIDER_PRESETS: Record<
  string,
  { label: string; provider: string; smtp_host: string; smtp_port: number; use_tls: boolean; hint: string }
> = {
  zoho_smtp: {
    label: 'Zoho / Domain SMTP',
    provider: 'custom_smtp',
    smtp_host: 'smtp.zoho.in',
    smtp_port: 587,
    use_tls: true,
    hint: 'Enter your Zoho / cPanel / Office365 SMTP host, email & app password.',
  },
  workspace_smtp: {
    label: 'Google Workspace SMTP',
    provider: 'custom_smtp',
    smtp_host: 'smtp.gmail.com',
    smtp_port: 587,
    use_tls: true,
    hint: 'Use smtp.gmail.com with a Google App Password.',
  },
  resend: {
    label: 'Resend API',
    provider: 'resend',
    smtp_host: '',
    smtp_port: 587,
    use_tls: true,
    hint: '1-click transactional API — paste your Resend API Key (re_...) & verified from_email.',
  },
  sendgrid: {
    label: 'SendGrid API',
    provider: 'sendgrid',
    smtp_host: '',
    smtp_port: 587,
    use_tls: true,
    hint: 'Paste your SendGrid API key (SG....) & verified sender address.',
  },
  gmail_oauth: {
    label: 'Gmail OAuth Token',
    provider: 'gmail_oauth',
    smtp_host: '',
    smtp_port: 587,
    use_tls: true,
    hint: 'Paste Google OAuth access token with gmail.send scope.',
  },
  mailpit: {
    label: 'Dev Sandbox (Mailpit)',
    provider: 'mailpit',
    smtp_host: 'mailpit',
    smtp_port: 1025,
    use_tls: false,
    hint: 'Local Docker testing — sends to Mailpit inbox at http://localhost:8025.',
  },
};

export default function EmailChannelsPanel() {
  const [configs, setConfigs] = useState<EmailConfigItem[]>([]);
  const [hasActiveDefault, setHasActiveDefault] = useState(false);
  const [logs, setLogs] = useState<EmailLogItem[]>([]);
  const [statusMsg, setStatusMsg] = useState('');
  const [errorMsg, setErrorMsg] = useState('');

  const [label, setLabel] = useState('Primary Business Email');
  const [provider, setProvider] = useState('custom_smtp');
  const [fromName, setFromName] = useState('');
  const [fromEmail, setFromEmail] = useState('');
  const [replyTo, setReplyTo] = useState('');
  const [smtpHost, setSmtpHost] = useState('smtp.zoho.in');
  const [smtpPort, setSmtpPort] = useState(587);
  const [smtpUser, setSmtpUser] = useState('');
  const [useTls, setUseTls] = useState(true);
  const [secret, setSecret] = useState('');
  const [alertEmailsRaw, setAlertEmailsRaw] = useState('');
  const [makeDefault, setMakeDefault] = useState(true);
  const [presetHint, setPresetHint] = useState(PROVIDER_PRESETS.zoho_smtp.hint);

  const token = localStorage.getItem('agentos_token') || '';

  async function refresh() {
    try {
      const [cfgRes, logRes] = await Promise.all([
        apiRequest<{ has_active_default: boolean; configs: EmailConfigItem[] }>(
          '/api/v1/tenants/me/email-configs',
          {},
          token,
        ),
        apiRequest<EmailLogItem[]>('/api/v1/tenants/me/email-configs/logs?limit=20', {}, token),
      ]);
      setConfigs(cfgRes.configs || []);
      setHasActiveDefault(Boolean(cfgRes.has_active_default));
      setLogs(logRes || []);
    } catch (err) {
      setErrorMsg((err as Error).message);
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  function applyPreset(key: string) {
    const p = PROVIDER_PRESETS[key];
    if (!p) return;
    setProvider(p.provider);
    setSmtpHost(p.smtp_host);
    setSmtpPort(p.smtp_port);
    setUseTls(p.use_tls);
    setLabel(p.label);
    setPresetHint(p.hint);
    if (key === 'mailpit') {
      setFromEmail((v) => v || 'bookings@demo-sandbox.local');
      setFromName((v) => v || 'Sandbox Mailer');
    }
  }

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    setErrorMsg('');
    setStatusMsg('');
    try {
      const alerts = alertEmailsRaw
        .split(',')
        .map((x) => x.trim())
        .filter((x) => x.includes('@'));
      await apiRequest(
        '/api/v1/tenants/me/email-configs',
        {
          method: 'POST',
          body: JSON.stringify({
            label,
            provider,
            from_name: fromName,
            from_email: fromEmail,
            reply_to_email: replyTo || fromEmail,
            smtp_host: smtpHost,
            smtp_port: Number(smtpPort),
            smtp_username: smtpUser,
            use_tls: useTls,
            secret,
            admin_alert_emails: alerts,
            is_active: true,
            is_default: makeDefault,
          }),
        },
        token,
      );
      setSecret('');
      setStatusMsg('Business Email sender saved cleanly.');
      await refresh();
    } catch (err) {
      setErrorMsg((err as Error).message);
    }
  }

  async function handleSetDefault(id: string) {
    setErrorMsg('');
    setStatusMsg('');
    try {
      await apiRequest(`/api/v1/tenants/me/email-configs/${id}/set-default`, { method: 'POST' }, token);
      setStatusMsg('Updated default active Business Email sender.');
      await refresh();
    } catch (err) {
      setErrorMsg((err as Error).message);
    }
  }

  async function handleToggleActive(cfg: EmailConfigItem) {
    setErrorMsg('');
    setStatusMsg('');
    try {
      await apiRequest(
        `/api/v1/tenants/me/email-configs/${cfg.id}`,
        { method: 'PATCH', body: JSON.stringify({ is_active: !cfg.is_active }) },
        token,
      );
      setStatusMsg(`${cfg.label} ${cfg.is_active ? 'deactivated' : 'activated'}.`);
      await refresh();
    } catch (err) {
      setErrorMsg((err as Error).message);
    }
  }

  async function handleTestSend(cfg: EmailConfigItem) {
    setErrorMsg('');
    setStatusMsg('');
    const target = window.prompt('Send test email to (leave empty for your signed-in admin email):', '') || '';
    try {
      const res = await apiRequest<{ test_result: { sent: boolean; message?: string; to?: string } }>(
        `/api/v1/tenants/me/email-configs/${cfg.id}/test`,
        { method: 'POST', body: JSON.stringify({ to_email: target }) },
        token,
      );
      if (res.test_result.sent) {
        setStatusMsg(`Test email sent to ${res.test_result.to}!`);
      } else {
        setErrorMsg(res.test_result.message || 'Test send failed');
      }
      await refresh();
    } catch (err) {
      setErrorMsg((err as Error).message);
    }
  }

  async function handleDelete(cfg: EmailConfigItem) {
    if (!window.confirm(`Delete email sender "${cfg.label}"?`)) return;
    setErrorMsg('');
    try {
      await apiRequest(`/api/v1/tenants/me/email-configs/${cfg.id}`, { method: 'DELETE' }, token);
      await refresh();
    } catch (err) {
      setErrorMsg((err as Error).message);
    }
  }

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      {!hasActiveDefault && (
        <div
          style={{
            padding: '12px 16px',
            borderRadius: 10,
            background: '#fffbeb',
            border: '1px solid #fcd34d',
            color: '#92400e',
            fontSize: 13,
          }}
        >
          <strong>Email Setup Required:</strong> No active default Business Email is configured yet.
          Add an SMTP, Resend, SendGrid, Gmail, or Dev Sandbox sender below so booking confirmations and admin digests can send cleanly.
        </div>
      )}

      {statusMsg && (
        <div style={{ padding: '10px 14px', borderRadius: 8, background: '#ecfdf5', color: '#065f46', fontSize: 13 }}>
          {statusMsg}
        </div>
      )}
      {errorMsg && (
        <div style={{ padding: '10px 14px', borderRadius: 8, background: '#fef2f2', color: '#b91c1c', fontSize: 13 }}>
          {errorMsg}
        </div>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        {/* Left: 1-Click Add Sender */}
        <form onSubmit={handleCreate} className="card" style={{ display: 'grid', gap: 10 }}>
          <h3 style={{ marginTop: 0 }}>Add Business Email Sender</h3>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            {Object.entries(PROVIDER_PRESETS).map(([k, p]) => (
              <button
                key={k}
                type="button"
                className="btn"
                style={{ fontSize: 11, padding: '4px 8px' }}
                onClick={() => applyPreset(k)}
              >
                {p.label}
              </button>
            ))}
          </div>
          <div style={{ fontSize: 12, color: '#475569' }}>{presetHint}</div>

          <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Label (e.g. Booking Desk)" required />
          <select value={provider} onChange={(e) => setProvider(e.target.value)}>
            <option value="custom_smtp">Custom SMTP (Zoho / M365 / Workspace / cPanel)</option>
            <option value="resend">Resend API</option>
            <option value="sendgrid">SendGrid API</option>
            <option value="gmail_oauth">Gmail OAuth Token</option>
            <option value="mailpit">Dev Sandbox (Mailpit :1025)</option>
          </select>

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
            <input value={fromName} onChange={(e) => setFromName(e.target.value)} placeholder="From Name (e.g. SwiftRide Cabs)" />
            <input value={fromEmail} onChange={(e) => setFromEmail(e.target.value)} placeholder="From Email (e.g. bookings@domain.in)" required />
          </div>
          <input value={replyTo} onChange={(e) => setReplyTo(e.target.value)} placeholder="Reply-To Email (optional)" />

          {(provider === 'custom_smtp' || provider === 'mailpit') && (
            <div style={{ display: 'grid', gridTemplateColumns: '2fr 1fr', gap: 8 }}>
              <input value={smtpHost} onChange={(e) => setSmtpHost(e.target.value)} placeholder="SMTP Host" />
              <input type="number" value={smtpPort} onChange={(e) => setSmtpPort(Number(e.target.value))} placeholder="Port" />
            </div>
          )}

          {provider === 'custom_smtp' && (
            <input value={smtpUser} onChange={(e) => setSmtpUser(e.target.value)} placeholder="SMTP Username" />
          )}

          {provider !== 'mailpit' && (
            <input
              type="password"
              value={secret}
              onChange={(e) => setSecret(e.target.value)}
              placeholder={
                provider === 'custom_smtp'
                  ? 'SMTP App Password (stored encrypted in Vault)'
                  : provider === 'gmail_oauth'
                  ? 'Gmail OAuth Access Token'
                  : 'Provider API Key (stored encrypted in Vault)'
              }
            />
          )}

          <input
            value={alertEmailsRaw}
            onChange={(e) => setAlertEmailsRaw(e.target.value)}
            placeholder="Admin Alert Emails (comma-separated, optional)"
          />

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12 }}>
            {provider === 'custom_smtp' ? (
              <label style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <input type="checkbox" checked={useTls} onChange={(e) => setUseTls(e.target.checked)} />
                Use STARTTLS
              </label>
            ) : (
              <span />
            )}
            <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 600 }}>
              <input type="checkbox" checked={makeDefault} onChange={(e) => setMakeDefault(e.target.checked)} />
              Set as Active Default
            </label>
          </div>

          <button type="submit" className="btn btn-primary">
            Save Email Sender
          </button>
        </form>

        {/* Right: Configured Senders + Delivery Logs */}
        <div style={{ display: 'grid', gap: 16 }}>
          <div className="card" style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ marginTop: 0 }}>Configured Email Senders ({configs.length})</h3>
            {configs.length === 0 ? (
              <p style={{ fontSize: 13, color: '#64748b', margin: 0 }}>No email senders added yet.</p>
            ) : (
              configs.map((c) => (
                <div
                  key={c.id}
                  style={{
                    padding: 10,
                    borderRadius: 8,
                    border: c.is_default ? '1px solid #4f46e5' : '1px solid #e2e8f0',
                    background: c.is_default ? '#eef2ff' : '#f8fafc',
                    display: 'grid',
                    gap: 6,
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                    <div>
                      <strong>{c.label}</strong>{' '}
                      <span style={{ fontSize: 11, color: '#475569' }}>
                        ({c.provider} · {c.from_email})
                      </span>
                    </div>
                    <div style={{ display: 'flex', gap: 4 }}>
                      {c.is_default && <span className="badge" style={{ background: '#4f46e5', color: '#fff' }}>DEFAULT · ACTIVE</span>}
                      {!c.is_default && (
                        <span className="badge">{c.is_active ? 'Active' : 'Inactive'}</span>
                      )}
                      <span className="badge">{c.verification_status}</span>
                    </div>
                  </div>
                  {c.last_error && (
                    <div style={{ fontSize: 11, color: '#b91c1c' }}>Last error: {c.last_error}</div>
                  )}
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    {!c.is_default && (
                      <button
                        type="button"
                        className="btn btn-primary"
                        style={{ fontSize: 11, padding: '4px 8px' }}
                        onClick={() => void handleSetDefault(c.id)}
                      >
                        Make Default (Active)
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn"
                      style={{ fontSize: 11, padding: '4px 8px' }}
                      onClick={() => void handleToggleActive(c)}
                    >
                      {c.is_active ? 'Deactivate' : 'Activate'}
                    </button>
                    <button
                      type="button"
                      className="btn"
                      style={{ fontSize: 11, padding: '4px 8px' }}
                      onClick={() => void handleTestSend(c)}
                    >
                      Test Send
                    </button>
                    <button
                      type="button"
                      className="btn"
                      style={{ fontSize: 11, padding: '4px 8px', color: '#dc2626' }}
                      onClick={() => void handleDelete(c)}
                    >
                      Delete
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>

          <div className="card" style={{ display: 'grid', gap: 8 }}>
            <h3 style={{ marginTop: 0 }}>Recent Email Delivery Ledger ({logs.length})</h3>
            {logs.length === 0 ? (
              <p style={{ fontSize: 13, color: '#64748b', margin: 0 }}>No email deliveries recorded yet.</p>
            ) : (
              <div style={{ display: 'grid', gap: 6, maxHeight: 240, overflowY: 'auto' }}>
                {logs.map((l) => (
                  <div
                    key={l.id}
                    style={{
                      fontSize: 12,
                      padding: '6px 10px',
                      borderRadius: 6,
                      background: '#f8fafc',
                      display: 'flex',
                      justifyContent: 'space-between',
                      gap: 8,
                    }}
                  >
                    <div>
                      <strong>{l.recipient_email || '-'}</strong> · {l.event_type} ({l.provider_used || 'none'})
                      <div style={{ color: '#64748b', fontSize: 11 }}>{l.subject}</div>
                    </div>
                    <span className="badge">{l.status}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
